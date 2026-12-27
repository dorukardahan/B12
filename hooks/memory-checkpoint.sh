#!/bin/bash
# B12 Memory System — Checkpoint Hook (v1)
# Mid-session memory capture via PostToolUse — zero-token, regex-based
#
# Fires on: PostToolUse (all tools, rate-limited)
# Rate limit: every 15 tool calls OR 10 minutes since last checkpoint
# Budget: <500ms
# Output: empty JSON (side-effect only — writes to DB via batch)
#
# Flow:
#   1. Increment call counter, check rate limit
#   2. Take the prose out of tool_input
#   3. Pick the whole sentences that match a shared_patterns.py pattern
#   4. Score ≥ 6 → add to the buffer, where the Stop, SubagentStop and goal hooks add theirs
#   5. Buffer ≥ 3 items → to the store (scripts/capture_buffer.py; the end of the session stores fewer too)

# Shared helpers (b12_async_fork, b12_sync_watchdog, b12_should_skip_trivial).
_B12_HOOK_DIR="${B12_HOOK_DIR:-$HOME/.B12/hooks}"
# shellcheck disable=SC1091
. "$_B12_HOOK_DIR/_b12_common.sh"

# ── Self-timeout watchdog (3s — this hook MUST be fast) ──────
( sleep 3 && kill -TERM $$ 2>/dev/null ) </dev/null >/dev/null 2>&1 &
_WATCHDOG=$!
trap "kill $_WATCHDOG 2>/dev/null; wait $_WATCHDOG 2>/dev/null" EXIT

INPUT=$(cat)
TOOL_NAME=$(echo "$INPUT" | jq -r '.tool_name // ""')
SESSION_ID=$(echo "$INPUT" | jq -r '.session_id // ""')

# Q5 (P-RECALL) telemetry — session id + log path. (The latency field was
# removed: measuring it required a per-hook `perl -MTime::HiRes` fork on this
# machine's /bin/bash 3.2.57 where $EPOCHREALTIME is empty, and
# checkpoint-telemetry.jsonl has no consumer for the field.)
_Q5_SESSION_ID12="${SESSION_ID:0:12}"
_Q5_TELEMETRY_LOG="${B12_DATA_DIR:-$HOME/.B12}/memory-logs/checkpoint-telemetry.jsonl"

# Skip if essential tools — don't slow down critical paths
case "$TOOL_NAME" in
  mcp__B12__memory_store|mcp__B12__memory_search|mcp__B12__memory_update)
    echo '{}'
    exit 0
    ;;
esac

B12_BASE="${B12_DATA_DIR:-$HOME/.B12}"
STAGING_DIR="$B12_BASE/memory-staging"
CHECKPOINT_DIR="$STAGING_DIR/checkpoint"
mkdir -p "$CHECKPOINT_DIR" 2>/dev/null

BUFFER_FILE="$CHECKPOINT_DIR/.buffer-${SESSION_ID:0:12}.jsonl"
if b12_session_forgotten "$SESSION_ID"; then
  echo '{}'
  exit 0
fi

COUNTER_FILE="$CHECKPOINT_DIR/.call-counter-${SESSION_ID:0:12}"
LAST_FLUSH="$CHECKPOINT_DIR/.last-flush-${SESSION_ID:0:12}"

NOW=$(date +%s)

# ── Rate limit check ─────────────────────────────────────────
# Increment counter
COUNT=0
if [ -f "$COUNTER_FILE" ]; then
  COUNT=$(cat "$COUNTER_FILE" 2>/dev/null || echo 0)
fi
COUNT=$((COUNT + 1))
echo "$COUNT" > "$COUNTER_FILE"

# Check time since last flush
LAST_FLUSH_TIME=0
if [ -f "$LAST_FLUSH" ]; then
  LAST_FLUSH_TIME=$(cat "$LAST_FLUSH" 2>/dev/null || echo 0)
fi
ELAPSED=$(( NOW - LAST_FLUSH_TIME ))

# Not time yet? Exit early (every 15 calls or 600 seconds).
# Q5: log the early-skip so we can tell "no opportunity to capture" apart
# from "captured but found nothing" in the daily checkpoint audit.
if [ "$COUNT" -lt 15 ] && [ "$ELAPSED" -lt 600 ]; then
  echo "{\"ts\":$(date +%s),\"session_id\":\"${_Q5_SESSION_ID12}\",\"tool\":\"${TOOL_NAME}\",\"phase\":\"rate_limit_skip\",\"counter\":${COUNT},\"elapsed_s\":${ELAPSED}}" \
    >> "$_Q5_TELEMETRY_LOG" 2>/dev/null
  echo '{}'
  exit 0
fi

# Reset counter (we're processing now)
echo "0" > "$COUNTER_FILE"

# ── Extract scannable text ───────────────────────────────────
# Written prose, not code files. The shell command, search pattern and file path are
# left out: they are never sentences, and the prose patterns cut pieces such as
# `since 2026-07-16 --full 2>&1 | tail -8` out of them (`--since`) and stored those as
# memories. What a tool returns is left out too: nobody has said it.
SCAN_TEXT=$(echo "$INPUT" | jq -r '
  .tool_input | if type == "object" then
    if (.file_path // .path // "README" | test("(^|/)(README|NOTES|TODO|CHANGELOG)$|\\.(md|mdx|mdc|markdown|txt|rst|adoc|asciidoc|org|qmd|rmd|tex|textile)$"; "i"))
    then (.content // "") else "" end
  else . // "" end | tostring | .[:20000]
' 2>/dev/null)

# Skip if there is nothing to scan and no batch of three in the buffer. What hooks of
# older versions left there (capture_buffer.py) does not count and is not stored.
WAITING=$(grep -vcE '"source": "(tool_failure|file_changed:)' "$BUFFER_FILE" 2>/dev/null)
if [ ${#SCAN_TEXT} -lt 20 ] && [ "${WAITING:-0}" -lt 3 ]; then
  echo '{}'
  exit 0
fi

# ── Pattern matching via Python ──────────────────────────────
B12_SCRIPTS="${B12_HOOK_DIR:-$HOME/.B12/hooks}/scripts"

# Detect project name from the session CWD (stdin .cwd), matching session-end /
# retrieval hooks — NOT the hook's own $PWD, which can differ from the session
# directory and write a proj: tag that disagrees with every other hook,
# fragmenting project-scoped recall (2026-06-27 audit #17). Falls back to $PWD
# then "unknown".
CWD=$(echo "$INPUT" | jq -r '.cwd // ""')
PROJECT_NAME=$(basename "${CWD:-${PWD:-/tmp}}" 2>/dev/null || echo "unknown")

# S1 (P-SPEED): run the regex + classifier + DB write entirely in
# background. This hook fires on EVERY PostToolUse and emits no
# additionalContext — there is zero reason to block the tool flow on
# the ~50-200ms Python heredoc. The main script falls through to the
# `echo '{}'` immediately, the child process finishes the work,
# disown'd so a parent exit cannot SIGHUP it.
{
python3 - "$SCAN_TEXT" "$BUFFER_FILE" "$B12_SCRIPTS" "$PROJECT_NAME" "$NOW" "$LAST_FLUSH" "$SESSION_ID" << 'PYEOF'
import json, os, sys
scan_text, buffer_file, scripts_dir, project_name, now, last_flush_file, session_id = sys.argv[1:8]
sys.path.insert(0, scripts_dir)
from capture_buffer import add, log, store, store_old
from shared_patterns import (
    DECISION_RE, ERROR_RE, LEARNING_RE, PREFERENCE_RE,
    TOOL_PREF_RE, ARCH_RE, WORKFLOW_RE, CORRECTION_RE,
    IMPLICIT_DECISION_RE, REASON_RE, BLOCKER_RE,
    summary_filter, classify_by_prefix, clip, extract_statements, leading_sentences,
)

scan_text = clip(scan_text, 4000)

# ── Layer 0: Skip session summary recitations ───────────────
if summary_filter(scan_text):
    scan_text = ""

PATTERNS = [
    (DECISION_RE,          "decision",          8),
    (IMPLICIT_DECISION_RE, "implicit_decision", 7),
    (ERROR_RE,             "error",             8),
    (LEARNING_RE,          "learning",          7),
    (PREFERENCE_RE,        "preference",        9),
    (TOOL_PREF_RE,         "tool_pref",         7),
    (ARCH_RE,              "architecture",       7),
    (WORKFLOW_RE,          "workflow",           6),
    (CORRECTION_RE,        "correction",         8),
    (REASON_RE,            "reasoning",          6),
    (BLOCKER_RE,           "blocker",            8),
]

# ── ML classify via daemon (LogReg head over embeddings) ─────
import socket as _sock
_uid = os.getuid() if hasattr(os, 'getuid') else os.getpid()
_daemon_sock = os.path.join(os.environ.get("B12_EMBED_RUNTIME_DIR", "/tmp"), f"b12-embed-{_uid}.sock")

def _daemon_classify(text):
    """Call daemon classify op. Returns type str or None."""
    try:
        s = _sock.socket(_sock.AF_UNIX, _sock.SOCK_STREAM)
        s.settimeout(2)
        s.connect(_daemon_sock)
        req = json.dumps({"op": "classify", "text": text}) + "\n"
        s.sendall(req.encode())
        data = b""
        while b"\n" not in data:
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
        s.close()
        resp = json.loads(data.decode().strip())
        if resp.get("ok") and resp.get("type"):
            return resp["type"]
    except Exception:
        pass
    return None

# ── Layer 1: a [Label] at the beginning says the type; without one the patterns pick (layer 2) ───
label = classify_by_prefix(scan_text)
labelled = leading_sentences(scan_text) if label else ""
if labelled:
    found = [{"content": labelled, "whole": True, "category": label["type"], "score": 9}]
else:
    found = [{"content": text, "whole": True, "category": _daemon_classify(text) or "general", "score": score}
             for text, _, score in extract_statements(scan_text, PATTERNS)]
add(buffer_file, found, project_name, session_id)

if store(buffer_file, project_name, session_id, at_least=3):
    with open(last_flush_file, "w") as f:
        f.write(now)
else:
    log(buffer_file, "scan_only", captured=len(found))
store_old(os.path.dirname(buffer_file))
PYEOF
b12_session_forgotten "$SESSION_ID" && rm -f "$BUFFER_FILE"   # it may have waited for the lock, or for the model
# Counters go after a day. A buffer goes when it is stored; one that could not be stored for a month is given up. The locks
# are swept by capture_buffer.py, which knows whether a hook holds one.
find "$CHECKPOINT_DIR" \( \
    \( \( -name '.call-counter-*' -o -name '.last-flush-*' \) -mtime +1 \) -o \( -name '.buffer-*' ! -name '*.lock' -mtime +30 \) \
  \) -delete
} >/dev/null 2>&1 &
disown

echo '{}'
exit 0
