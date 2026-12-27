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
#   2. Extract text from tool_result + tool_input
#   3. Pick the whole sentences that match a shared_patterns.py pattern
#   4. Score ≥ 6 → add to batch buffer
#   5. Buffer ≥ 3 items → batch INSERT to DB
#   Fallback: DB contention or daemon down → skip silently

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
  rm -f "$BUFFER_FILE"   # a hook that was still at work may have written into it
  echo '{}'
  exit 0
fi

COUNTER_FILE="$CHECKPOINT_DIR/.call-counter-${SESSION_ID:0:12}"
LAST_FLUSH="$CHECKPOINT_DIR/.last-flush-${SESSION_ID:0:12}"

# (Stale-file cleanup runs inside the backgrounded worker below, collapsed into
# a single `find` — see the comment there.)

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
# Written prose (not code files) and the tool result, the first 4000 chars. The shell
# command, search pattern and file path are left out: they are never sentences,
# and the prose patterns cut pieces such as `since 2026-07-16 --full 2>&1 | tail -8`
# out of them (`--since`) and stored those as memories.
SCAN_TEXT=$(echo "$INPUT" | jq -r '
  [
    (.tool_input | if type == "object" then
      if (.file_path // .path // "README" | test("(^|/)(README|NOTES|TODO|CHANGELOG)$|\\.(md|mdx|mdc|markdown|txt|rst|adoc|asciidoc|org|qmd|rmd|tex|textile)$"; "i"))
      then (.content // "") else "" end
    else . end),
    (.tool_result // "")
  ] | map(select(. != null and . != "")) | join("\n") | tostring | .[:20000]
' 2>/dev/null)

# Skip if there is nothing to scan and no batch of three in the buffer. The Stop,
# SubagentStop and goal hooks fill it, and only this hook stores it. Raw output of
# failed commands, left there by an older version, does not count and is not stored.
WAITING=$(grep -vc '"source": "tool_failure"' "$BUFFER_FILE" 2>/dev/null)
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
# Stale-file cleanup. Collapsed from 4 separate `find` forks (which ran on every
# PostToolUse before the rate-limit early-exit) into ONE `find` inside this
# backgrounded worker, so cleanup never blocks the hot path. The 1-day sweep
# excludes `*.lock` — the fcntl.flock sidecars on the buffer file
# (`.buffer-<sid>.jsonl.lock`) must not be deleted while a concurrent worker
# holds flock on the inode (the next worker would create a new inode under the
# same name and race the writers). Lock sidecars are 0 bytes and get a separate
# 7-day sweep so they don't accumulate forever either. The combined predicate
# deletes the exact same set as the original four (verified).
find "$CHECKPOINT_DIR" \( \
    \( \( -name '.call-counter-*' -o -name '.buffer-*' -o -name '.last-flush-*' \) ! -name '*.lock' -mtime +1 \) \
    -o \( -name '*.lock' -mtime +7 \) \
  \) -delete 2>/dev/null || true

python3 - "$SCAN_TEXT" "$BUFFER_FILE" "$B12_SCRIPTS" "$PROJECT_NAME" "$NOW" "$LAST_FLUSH" "$_Q5_TELEMETRY_LOG" "$_Q5_SESSION_ID12" "$TOOL_NAME" "$SESSION_ID" << 'PYEOF'
import sys
import os
import json

scan_text = sys.argv[1]
buffer_file = sys.argv[2]
scripts_dir = sys.argv[3]
project_name = sys.argv[4]
now = int(sys.argv[5])
last_flush_file = sys.argv[6]

# ── Concurrency lock (PR #28 P1) ─────────────────────
# S1 backgrounding means multiple checkpoint hooks can overlap on the
# same per-session BUFFER_FILE + LAST_FLUSH. fcntl.flock on a sidecar
# `.lock` file serializes the critical sections (append-to-buffer,
# read-buffer, batch-insert, remove-buffer, write-last-flush). The
# lock is released when this Python process exits — even on hard kill —
# so a crashed worker won't deadlock the next fire.
import fcntl as _b12_fcntl
_b12_lock_path = buffer_file + ".lock"
_b12_lock_fh = open(_b12_lock_path, "a+")
try:
    _b12_fcntl.flock(_b12_lock_fh.fileno(), _b12_fcntl.LOCK_EX)
except OSError:
    # Locks unsupported (rare — e.g. NFS without flock) — proceed unlocked.
    pass

# ── Q5 (P-RECALL) telemetry plumbing ───────────────────────
# We're inside a backgrounded subshell — write our own JSONL line so the
# parent doesn't need to wait. (Latency tracking was removed: it required a
# perl Time::HiRes fork — $EPOCHREALTIME is empty on bash 3.2.57 — and
# checkpoint-telemetry.jsonl has no consumer for the field.)
import time as _q5_time
_q5_log_path = sys.argv[7] if len(sys.argv) > 7 else ""
_q5_sid12 = sys.argv[8] if len(sys.argv) > 8 else ""
_q5_tool = sys.argv[9] if len(sys.argv) > 9 else ""

def _q5_log(phase, captured=0, dropped_dedup=0, inserted=0, dropped_constraint=0, error=None):
    if not _q5_log_path:
        return
    import json as _json
    rec = {
        "ts": int(_q5_time.time()),
        "session_id": _q5_sid12,
        "tool": _q5_tool,
        "phase": phase,
        "captured": int(captured),
        "dropped_dedup": int(dropped_dedup),
        "inserted": int(inserted),
        "dropped_constraint": int(dropped_constraint),
    }
    if error:
        rec["error"] = str(error)[:120]
    try:
        with open(_q5_log_path, "a") as f:
            f.write(_json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass

# Q5 final-line bookkeeping — log no matter how we exit unless explicit phase=flush already wrote.
_q5_final_phase = "scan_only"
_q5_final_stats = {"captured": 0, "dropped_dedup": 0, "inserted": 0}

import atexit as _q5_atexit
def _q5_finalize():
    if _q5_final_phase != "logged":
        _q5_log(_q5_final_phase, **_q5_final_stats)
_q5_atexit.register(_q5_finalize)

# Import shared patterns
sys.path.insert(0, scripts_dir)
try:
    from shared_patterns import (
        DECISION_RE, ERROR_RE, LEARNING_RE, PREFERENCE_RE,
        TOOL_PREF_RE, ARCH_RE, WORKFLOW_RE, CORRECTION_RE,
        IMPLICIT_DECISION_RE, REASON_RE, BLOCKER_RE,
        DB_PATH, content_hash, validate_metadata,
        summary_filter, classify_by_prefix, clip, extract_statements, leading_sentences,
        session_forgotten,
    )
except ImportError:
    # shared_patterns not available — skip silently
    _q5_final_phase = "import_fail"
    sys.exit(0)

def _stop_if_forgotten():
    """The classifier can take seconds, and memory_forget may have come in between."""
    if session_forgotten(sys.argv[10]):
        if os.path.exists(buffer_file):
            os.remove(buffer_file)
        sys.exit(0)

# Scrub secrets BEFORE buffering: items are appended to .buffer-*.jsonl under
# memory-staging and can sit there across invocations (until >=3 accumulate or
# the flush fires), so redact at capture, not just at the DB flush.
try:
    from b12_pii_scrubber import scrub as _pii_scrub
except ImportError:
    def _pii_scrub(_s):
        return _s

scan_text = clip(scan_text, 4000)

# ── Layer 0: Skip session summary recitations ───────────────
if summary_filter(scan_text):
    scan_text = ""

# ── Layer 1: Check for [Label] prefix auto-classification ───
prefix_classified = False
prefix_result = classify_by_prefix(scan_text)
prefix_text = leading_sentences(scan_text) if prefix_result else ""
if prefix_text:
    h = content_hash(prefix_text)
    _stop_if_forgotten()
    with open(buffer_file, "a") as f:
        f.write(json.dumps({
            "content": _pii_scrub(prefix_text),
            "whole": True,
            "category": prefix_result["type"],
            "score": 9,
            "hash": h,
        }, ensure_ascii=False) + "\n")
    prefix_classified = True
    # Skip regex — prefix is deterministic, jump to flush check

# ── Layer 2: Scan for patterns (regex) — skip if prefix handled ─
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

if not prefix_classified:
    matches = [{"content": text, "whole": True, "category": "general", "score": score, "hash": content_hash(text)}
               for text, _, score in extract_statements(scan_text, PATTERNS)]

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

    # Try to classify each match — fallback to "general"
    if os.path.exists(_daemon_sock):
        for m in matches:
            classified = _daemon_classify(m["content"])
            if classified:
                m["category"] = classified

    # ── Append regex matches to buffer ───────────────────────────
    _stop_if_forgotten()
    with open(buffer_file, "a") as f:
        for m in matches:
            m["content"] = _pii_scrub(m.get("content", ""))
            f.write(json.dumps(m, ensure_ascii=False) + "\n")

# ── Check buffer size — flush if ≥ 3 items ──────────────────
buffer_items = []
if os.path.exists(buffer_file):
    with open(buffer_file, "r") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if item.get("source") != "tool_failure":
                    buffer_items.append(item)

if len(buffer_items) < 3:
    sys.exit(0)

# ── Batch INSERT to DB ───────────────────────────────────────
import sqlite3

if not os.path.exists(DB_PATH):
    sys.exit(0)

# Cleared to True only after a clean flush; gates buffer removal so a transient
# DB error retains the buffer for retry instead of silently dropping captures
# (2026-06-27 audit M2).
_q5_flush_ok = False
_inserted_hashes = []

try:
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("BEGIN IMMEDIATE")   # memory_forget holds this lock while it lists a session
    _stop_if_forgotten()

    # PII / secret scrub before store (parity with write_time_merge & session-end).
    # scripts_dir is already on sys.path (see above); honors B12_DISABLE_PII_SCRUB=1.
    try:
        from b12_pii_scrubber import scrub as _pii_scrub
    except ImportError:
        def _pii_scrub(_s):
            return _s

    try:
        import b12_importance as _b12imp

        def _resolve_importance(_content):
            # Single chokepoint: 0.70 (the prior checkpoint floor) is passed as the
            # supplied value. finalize_importance caps a credential-bearing item at
            # baseline (never floored to 0.70) and otherwise returns the strongest
            # of {content score, 0.70} — bit-identical to the prior
            # max(score, 0.70) since no memory_type floor is applied here.
            return _b12imp.finalize_importance(_content, supplied=0.70)
    except ImportError:
        def _resolve_importance(_content):
            return 0.7   # prior checkpoint floor if the scorer is unavailable

    # Deduplicate against existing memories (by content_hash)
    existing_hashes = set()
    try:
        rows = conn.execute(
            "SELECT content_hash FROM memories WHERE content_hash IS NOT NULL"
        ).fetchall()
        existing_hashes = {r[0] for r in rows if r[0]}
    except Exception:
        pass

    import datetime as _dt
    now_iso = _dt.datetime.fromtimestamp(now, _dt.timezone.utc).isoformat()
    inserted = 0
    _inserted_hashes = []
    dropped_dedup = 0
    dropped_constraint = 0
    _q5_constraint_err = None
    for item in buffer_items:
        if item["hash"] in existing_hashes:
            dropped_dedup += 1
            continue

        tags = f"proj:{project_name},checkpoint,{item['category']}"
        # Floor at 0.7 (the prior checkpoint constant): checkpoint only buffers
        # content already flagged high-signal by the regex categories (decision /
        # error / learning / preference / tool_pref / correction / blocker, base
        # score >= 6) or a [Label] prefix, so a category-flagged capture stays at
        # >= 0.7 even when b12_importance's content tokens don't fire (e.g.
        # "user prefers tabs over spaces"). Content heuristics can only RAISE it
        # (a date/decision/"remember" -> up to 0.95). Without the floor, importance
        # now also shortens the aging half-life, so these would age faster than before.
        # Secret cap first (a credential-bearing checkpoint item is held at
        # baseline, never floored to 0.7), then the checkpoint's own high-signal
        # floor for everything else — both via the shared chokepoint.
        importance_score = _resolve_importance(item["content"])
        metadata = validate_metadata({
            "type": item["category"],
            "source": "checkpoint",
            "session_id": sys.argv[10],
            "source_session": _q5_sid12,
            "whole": bool(item.get("whole")),   # a sentence, not a raw excerpt (see prompt_recall.py)
            "importance_score": importance_score,
            "project": project_name,
            "content_hash": item["hash"],
        })

        # 2026-06-27 audit P0 (#1 + #21): the prior INSERT omitted content_hash,
        # but the live schema is `content_hash TEXT UNIQUE NOT NULL` (upstream
        # mcp-memory-service), so EVERY insert raised IntegrityError and was
        # swallowed as a dedup drop — the checkpoint feature stored nothing for
        # 40+ days. Fix: supply content_hash + memory_type + NUMERIC epoch
        # timestamps (datetime('now') is TEXT into REAL columns and NULLs the
        # unixepoch recency score), INSERT OR IGNORE so a genuine concurrent dup
        # is a silent no-op (rowcount 0), and treat any remaining IntegrityError
        # as a REAL constraint error (logged, never mislabeled as dedup) so a
        # dead-insert regression can't hide silently again.
        try:
            # ON CONFLICT(content_hash) DO NOTHING — NOT `INSERT OR IGNORE`.
            # OR IGNORE suppresses EVERY constraint class (NOT NULL / CHECK /
            # trigger-RAISE), so it would silently bucket a real failure as a
            # dedup (rowcount 0) — reincarnating the very hide-error-as-dedup bug
            # this PR kills. The targeted ON CONFLICT makes rowcount 0 mean ONLY
            # a content_hash dup; any other violation raises IntegrityError.
            cur = conn.execute(
                """INSERT INTO memories
                   (content_hash, content, memory_type, metadata, tags,
                    strength, created_at, created_at_iso, updated_at, updated_at_iso)
                   VALUES (?, ?, ?, ?, ?, 1.0, ?, ?, ?, ?)
                   ON CONFLICT(content_hash) DO NOTHING""",
                (item["hash"], _pii_scrub(item["content"]), item["category"],
                 metadata, tags, now, now_iso, now, now_iso)
            )
            if cur.rowcount > 0:
                inserted += 1
                _inserted_hashes.append(item["hash"])
            else:
                # rowcount 0 == content_hash already present == genuine dedup.
                dropped_dedup += 1
            existing_hashes.add(item["hash"])
        except sqlite3.IntegrityError as _ie:
            # Scoped ON CONFLICT means this is a REAL constraint failure (schema
            # drift / NOT NULL / CHECK / metadata JSON trigger), never a dup.
            # Surface count + message; do NOT call it dedup.
            dropped_constraint += 1
            _q5_constraint_err = str(_ie)

    if inserted > 0:
        conn.commit()

    conn.close()
    # A constraint error means a real schema/validation bug, not dedup — flag the
    # phase so it can't hide (the P0 hid for 40 days behind a dedup label). The
    # flush still counts as "ok" (DB reachable; retrying a constraint-failing item
    # won't help and would spam), so the buffer is cleared below.
    _flush_phase = "flush_constraint_error" if dropped_constraint else "flush"
    _q5_log(_flush_phase, captured=len(buffer_items),
            dropped_dedup=dropped_dedup, inserted=inserted,
            dropped_constraint=dropped_constraint, error=_q5_constraint_err)
    _q5_final_phase = "logged"
    _q5_flush_ok = True
except (sqlite3.OperationalError, sqlite3.DatabaseError) as _q5_err:
    # DB locked/unavailable. A TRANSIENT error (locked) should retain the buffer
    # for retry (M2). But a PERMANENT one (no such column / readonly / malformed)
    # would otherwise retry every fire forever and grow the buffer; a
    # consecutive-failure counter quarantines after 5 tries so it can't spin
    # (audit review #3/#7). (The buffer glob is also swept after 1 day.)
    _fail_file = buffer_file + ".fails"
    try:
        with open(_fail_file) as _ff:
            _fails = int(_ff.read().strip() or "0")
    except (OSError, ValueError):
        _fails = 0
    _fails += 1
    if _fails >= 5:
        _q5_log("flush_giveup", captured=len(buffer_items),
                error=f"gave up after {_fails} failed flushes: {_q5_err}")
        _q5_flush_ok = True  # quarantine: clear the poison buffer below
        try:
            os.remove(_fail_file)
        except OSError:
            pass
    else:
        try:
            with open(_fail_file, "w") as _ff:
                _ff.write(str(_fails))
        except OSError:
            pass
        _q5_log("db_error", captured=len(buffer_items), error=_q5_err)
    _q5_final_phase = "logged"

# Clear buffer + advance flush ONLY on a clean flush (or a quarantine give-up).
# A transient DB error keeps the buffer (and the old last-flush time) so the next
# checkpoint retries; a clean flush also resets the failure counter.
if _q5_flush_ok:
    for _stale in (buffer_file, buffer_file + ".fails"):
        try:
            os.remove(_stale)
        except OSError:
            pass
    with open(last_flush_file, "w") as f:
        f.write(str(now))

# Embed the rows this flush inserted. Without a vector a memory is reachable by
# FTS only, never by semantic search; this path skipped vectors entirely and
# left thousands of checkpoint rows FTS-only. Storing a vector needs sqlite-vec,
# which this python3 does not have, so the B12 venv does it. Best effort and
# outside the buffer lock: a miss (daemon down, timeout) is filled by the
# SessionStart safety net.
_venv_python = os.path.expanduser("~/.local/b12-venv/bin/python3")
if _inserted_hashes and os.access(_venv_python, os.X_OK):
    try:
        _b12_fcntl.flock(_b12_lock_fh.fileno(), _b12_fcntl.LOCK_UN)
    except (OSError, NameError):
        pass
    try:
        import subprocess as _sp
        _sp.run([_venv_python, os.path.join(scripts_dir, "embedding_backfill.py"),
                 "--hashes", ",".join(_inserted_hashes), "--quiet"],
                stdin=_sp.DEVNULL, stdout=_sp.DEVNULL, stderr=_sp.DEVNULL, timeout=90)
    except Exception:
        pass

PYEOF
} >/dev/null 2>&1 &
disown

echo '{}'
exit 0
