#!/bin/bash
# B12 Memory System - UserPromptSubmit Memory Retrieval Hook (v7)
# Shows the memories that belong to the prompt, and nothing when none does.
#
# The embed daemon decides (op `prompt_recall`, scripts/prompt_recall.py): a memory
# has to share a name with the prompt and mean something similar. Without the
# daemon the hook stays silent. Keywords alone picked mostly unrelated memories,
# and the agent can still call memory_search.
#
# Fires on: every user prompt
# Output: additionalContext with at most three memories

# Shared helpers (b12_sync_watchdog, b12_ensure_embed_daemon, b12_get_db_path).
_B12_HOOK_DIR="${B12_HOOK_DIR:-$HOME/.B12/hooks}"
# shellcheck disable=SC1091
. "$_B12_HOOK_DIR/_b12_common.sh"

# Hard cap: past it the hook emits `{}` and logs to sync-cap-hits.jsonl instead of
# holding up the prompt. B12_SYNC_CAP_S overrides it for benchmarks.
b12_sync_watchdog "${B12_SYNC_CAP_S:-1.5}" memory-retrieval

INPUT=$(cat)
PROMPT=$(echo "$INPUT" | jq -r '.prompt // ""')
CWD=$(echo "$INPUT" | jq -r '.cwd // ""')
SESSION_ID=$(echo "$INPUT" | jq -r '.session_id // ""')
SESSION_ID12="${SESSION_ID:0:12}"
_START_MS=$(perl -MTime::HiRes=time -e 'printf "%d", time()*1000' 2>/dev/null || echo 0)

# ── Token / dedup state (T1 + T2 + T3) ───────────────────────
# Lockstep with scripts/b12_token_budget.py — same session id truncation,
# same state-dir layout. Defaults: 800-token per-turn cap, 80K cumulative,
# 500-entry LRU dedup ledger.
B12_BASE_FOR_STATE="${B12_DATA_DIR:-$HOME/.B12}"
B12_STATE_DIR="$B12_BASE_FOR_STATE/state"
B12_TOK_STATE="$B12_STATE_DIR/session-tok-${SESSION_ID12}.txt"
B12_DEDUP_LEDGER="$B12_STATE_DIR/session-injected-${SESSION_ID12}.txt"
B12_TOK_PER_TURN="${B12_MAX_INJECT_TOKENS:-800}"   # T1
B12_TOK_SESSION_MAX="${B12_MAX_SESSION_TOKENS:-80000}"  # T2
B12_TOK_PER_TURN_CHARS=$(( B12_TOK_PER_TURN * 4 ))  # char proxy
mkdir -p "$B12_STATE_DIR" 2>/dev/null

# T2 pre-check — skip retrieval entirely if cumulative budget exhausted.
_TOK_USED=0
if [ -f "$B12_TOK_STATE" ]; then
  _TOK_USED=$(cat "$B12_TOK_STATE" 2>/dev/null | tr -cd '0-9')
  [ -z "$_TOK_USED" ] && _TOK_USED=0
fi
if [ "$_TOK_USED" -ge "$B12_TOK_SESSION_MAX" ]; then
  # Best-effort log line — never blocks
  echo "{\"ts\":$(date +%s),\"session_id\":\"${SESSION_ID12}\",\"reason\":\"cumulative_cap\",\"used\":${_TOK_USED},\"ceiling\":${B12_TOK_SESSION_MAX}}" \
    >> "$B12_BASE_FOR_STATE/memory-logs/token-budget-skips.jsonl" 2>/dev/null
  exit 0
fi

# Too short to name anything
if [ "${#PROMPT}" -lt 15 ]; then
  exit 0
fi

# Skip slash commands (e.g., /commit, /help — but NOT file paths like /Users/...)
if [[ "$PROMPT" =~ ^/[a-zA-Z][a-zA-Z0-9_-]*($|[[:space:]]) ]]; then
  exit 0
fi

# Skip host notifications such as Claude Code's <task-notification>, sent as a
# prompt when a background task finishes. They are not the user's words; a search
# on their task ids and file paths injected unrelated memories (on one install,
# 18% of all retrievals) and spent the session's token budget.
case "$PROMPT" in
  "<task-notification>"*) exit 0 ;;
esac

DB_PATH="$(b12_get_db_path)"   # P3: cached resolver (avoids a python3 spawn every prompt)
if [ ! -f "$DB_PATH" ]; then
  exit 0
fi

# ── Ask the daemon ───────────────────────────────────────────
# Hardcode /tmp/ — macOS TMPDIR varies per session, causing mismatch with daemon
EMBED_SOCK="${B12_EMBED_RUNTIME_DIR:-/tmp}/b12-embed-$(id -u 2>/dev/null || echo $$).sock"
PROJECT_NAME=$(basename "$CWD" 2>/dev/null)
_SEEN=$(cat "$B12_DEDUP_LEDGER" 2>/dev/null)   # T3: shown earlier in this session
b12_ensure_embed_daemon 2>/dev/null || true
_RESP=$(printf '%s' "$INPUT" | jq -c --arg db "$DB_PATH" --arg proj "$PROJECT_NAME" --arg seen "$_SEEN" \
  '{op: "prompt_recall", prompt: .prompt[0:200000], db_path: $db, project: $proj, limit: 3,
    skip_ids: [$seen | splits("[^0-9]+") | select(. != "") | tonumber]}' | nc -U "$EMBED_SOCK" -w 1 2>/dev/null)
_RESP="${_RESP:-null}"   # no daemon, or it is busy or still loading the model
# A daemon of an older version, or one that some job started with another model, cannot
# answer. Once it is gone, the next prompt starts the right one. At most once in ten minutes.
_RESET_MARK="$B12_STATE_DIR/daemon-reset"
case "$_RESP" in *'"unknown_op'* | *'"Dimension mismatch'*)
  if [ -z "$(find "$_RESET_MARK" -mmin -10 2>/dev/null)" ]; then
    : > "$_RESET_MARK"
    (echo '{"op": "shutdown"}' | nc -U "$EMBED_SOCK" -w 1) </dev/null >/dev/null 2>&1 &
  fi ;;
esac

# The ids in the first line, then the text: as many whole memories as fit the per-turn cap (T1).
_OUT=$(printf '%s' "$_RESP" | jq -r --argjson cap "$B12_TOK_PER_TURN_CHARS" '
  def shown: "Memory retrieval (auto, shared names: \([.[].names[]] | unique | join(", "))):" + (map(
    "\n[\(.type)|src:\(.source_session | if . == "" then "?" else . end)|imp:\(.importance)|proj:\(.project | if . == "" then "?" else . end)] \(.text)") | join(""));
  reduce (.results // [])[] as $r ([]; if (. + [$r] | shown | length) <= $cap then . + [$r] else . end)
  | (map(.id | tostring) | join(",")), shown' 2>/dev/null)
RESULT_IDS="${_OUT%%$'\n'*}"
_CONTEXT="${_OUT#*$'\n'}"
RESULT_COUNT=$(printf '%s' "$RESULT_IDS" | tr ',' '\n' | grep -c .)

# ── Feedback logging ───────────────────────────────────────────
FEEDBACK_DIR="$B12_BASE_FOR_STATE/memory-logs"
if ! b12_session_forgotten "$SESSION_ID" && mkdir -p "$FEEDBACK_DIR" 2>/dev/null; then
  _END_MS=$(perl -MTime::HiRes=time -e 'printf "%d", time()*1000' 2>/dev/null || echo 0)
  _LATENCY_MS=0
  [ "$_START_MS" -gt 0 ] && [ "$_END_MS" -gt 0 ] && _LATENCY_MS=$((_END_MS - _START_MS))
  printf '%s' "$_RESP" | jq -c \
    --arg q "$(echo "$PROMPT" | head -c 100)" --argjson rc "$RESULT_COUNT" --argjson lat "$_LATENCY_MS" --arg proj "$PROJECT_NAME" --arg sid "$SESSION_ID" \
    '{ts: (now|floor), type: "hook_retrieval", session_id: $sid, query: $q, result_count: $rc, latency_ms: $lat, project: $proj,
      search_source: (if .ok then "prompt_recall" else "none: " + (.error // "daemon not ready") end)}' \
    >> "$FEEDBACK_DIR/feedback.jsonl" 2>/dev/null
fi

[ "$RESULT_COUNT" -gt 0 ] || exit 0

# ── Contradiction warnings (Phase 2) ─────────────────────────
CONTRADICTION_WARN=""
_CONTRA_IDS="$RESULT_IDS"
# Surface threshold: legacy 0.71-0.79 edges (pre-v12.3) over-emit
# cross-domain false positives like SQLite vs PostgreSQL. Default 0.85.
# Codex review PR #57 P2: coerce + validate the env var BEFORE
# interpolating into SQL. Malformed values (e.g. "abc", "0,85") cause
# sqlite3 parse failures that, with stderr suppressed, silently kill
# the contradiction warning. Fall back to default on any parse error.
_CONTRA_SURFACE_RAW="${B12_CONTRA_SURFACE_THRESHOLD:-0.85}"
_CONTRA_SURFACE_THRESHOLD=$(awk -v v="$_CONTRA_SURFACE_RAW" 'BEGIN{
  if (v+0 == v && v+0 >= 0 && v+0 <= 1) { printf("%.4f", v+0) } else { print "0.85" }
}')
_CONTRA_HITS=$(sqlite3 "$DB_PATH" "
  SELECT DISTINCT m.id || ' ' || m2.id
  FROM memory_graph mg
  JOIN memories m ON m.content_hash = mg.source_hash
  JOIN memories m2 ON m2.content_hash = mg.target_hash
  WHERE m.id IN (${_CONTRA_IDS})
    AND mg.relationship_type = 'contradicts'
    AND mg.similarity >= ${_CONTRA_SURFACE_THRESHOLD}
    AND m2.deleted_at IS NULL
  LIMIT 3
" 2>/dev/null)
if [ -n "$_CONTRA_HITS" ]; then
  CONTRADICTION_WARN=$'\n[Note: Potential contradictions detected — verify which is current]'
  while read -r _src_id _tgt_id; do
    [ -n "$_src_id" ] && [ -n "$_tgt_id" ] && \
      CONTRADICTION_WARN="${CONTRADICTION_WARN}"$'\n'"  Memory #${_src_id} may conflict with #${_tgt_id}"
  done <<< "$_CONTRA_HITS"
fi

[ $(( ${#_CONTEXT} + ${#CONTRADICTION_WARN} )) -le "$B12_TOK_PER_TURN_CHARS" ] && _CONTEXT="${_CONTEXT}${CONTRADICTION_WARN}"

# ── T2 cumulative cap (~80K per session) ──────────────────────
# Char-based proxy: chars / 4 ≈ tokens (R10 — no real tokenizer in hooks).
_CAND_TOK=$(( (${#_CONTEXT} + 3) / 4 ))
_WOULD_BE=$(( _TOK_USED + _CAND_TOK ))
if [ "$_WOULD_BE" -gt "$B12_TOK_SESSION_MAX" ]; then
  echo "{\"ts\":$(date +%s),\"session_id\":\"${SESSION_ID12}\",\"reason\":\"would_exceed_cumulative\",\"requested_tokens\":${_CAND_TOK},\"used\":${_TOK_USED},\"ceiling\":${B12_TOK_SESSION_MAX}}" \
    >> "$B12_BASE_FOR_STATE/memory-logs/token-budget-skips.jsonl" 2>/dev/null
  exit 0
fi

# Update cumulative counter atomically (write-then-rename).
echo "$_WOULD_BE" > "${B12_TOK_STATE}.tmp" 2>/dev/null && mv "${B12_TOK_STATE}.tmp" "$B12_TOK_STATE" 2>/dev/null

# T3: remember what this session has seen, newest first, at most 500.
printf '%s\n%s\n' "$(echo "$RESULT_IDS" | tr ',' '\n')" "$_SEEN" | awk 'NF && !seen[$0]++' | head -500 \
  > "${B12_DEDUP_LEDGER}.tmp" 2>/dev/null && mv "${B12_DEDUP_LEDGER}.tmp" "$B12_DEDUP_LEDGER" 2>/dev/null

# ── Boost strength via FSRS (spaced repetition) ────────────────
# S3 (P-SPEED): backgrounded, the output does not wait for the DB update.
BOOST_IDS="$RESULT_IDS"
B12_SCRIPTS="$_B12_HOOK_DIR/scripts"
{
  python3 - "$DB_PATH" "$BOOST_IDS" "$B12_SCRIPTS" << 'FSRS_EOF' >/dev/null 2>&1
import sys, os, sqlite3, json
db_path, boost_ids_str, scripts_dir = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, scripts_dir)
try:
    from b12_scheduler import review_memory, FSRS_AVAILABLE
except ImportError:
    FSRS_AVAILABLE = False

ids = [int(x) for x in boost_ids_str.split(",") if x.strip().isdigit()]
if not ids:
    sys.exit(0)

conn = sqlite3.connect(db_path, timeout=10)
conn.execute("PRAGMA busy_timeout=10000")

for mid in ids:
    row = conn.execute(
        "SELECT strength, difficulty, due_date, metadata FROM memories WHERE id = ?", (mid,)
    ).fetchone()
    if not row:
        continue
    strength, difficulty, due_date, meta_str = row
    strength = strength or 1.0
    difficulty = difficulty or 5.0
    access_count = 0
    try:
        if meta_str and json.loads(meta_str):
            access_count = json.loads(meta_str).get("access_count", 0)
    except (json.JSONDecodeError, TypeError):
        pass

    if FSRS_AVAILABLE:
        result = review_memory(
            stability=strength, difficulty=difficulty,
            due_date=due_date, rating="good", access_count=access_count
        )
        new_strength = result["stability"]
        new_difficulty = result["difficulty"]
        new_due = result["due_date"]
    else:
        new_strength = min(strength + 0.2, 5.0)
        new_difficulty = difficulty
        new_due = due_date

    # Update memory with new FSRS values
    meta = {}
    try:
        meta = json.loads(meta_str) if meta_str else {}
    except (json.JSONDecodeError, TypeError):
        pass
    meta["access_count"] = access_count + 1

    conn.execute(
        """UPDATE memories
           SET strength = ?, difficulty = ?, due_date = ?,
               last_accessed_at = unixepoch('now'),
               metadata = ?
           WHERE id = ?""",
        (new_strength, new_difficulty, new_due, json.dumps(meta, ensure_ascii=False), mid)
    )

conn.commit()
conn.close()
FSRS_EOF
} >/dev/null 2>&1 &
disown

# Flag stdout as "primary output" so a late-firing sync-cap watchdog
# (b12_sync_watchdog at script top) doesn't append a `{}` and corrupt
# the JSON we're about to emit. See _b12_common.sh:_b12_sync_cap_handler.
b12_mark_output_emitted 2>/dev/null || _B12_OUTPUT_EMITTED=1

printf '%s' "$_CONTEXT" | \
  jq -Rs '{hookSpecificOutput:{hookEventName:"UserPromptSubmit",additionalContext:.}}'

exit 0
