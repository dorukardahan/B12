#!/bin/bash
# B12 Memory System - PostToolUse Working Memory Tracker (v1)
# Tracks active files and search patterns during conversation
# Persists to state/working-memory-<session>.json for use after compaction
#
# Fires on: Read, Edit, Write, Glob, Grep (PostToolUse)
# Output: empty JSON (side-effect only)
# Performance target: <50ms

set -o pipefail 2>/dev/null || true

# ── Self-timeout watchdog ─────────────────────────────────────
( sleep 5 && kill -TERM $$ 2>/dev/null ) </dev/null >/dev/null 2>&1 &
_WATCHDOG=$!
trap "kill $_WATCHDOG 2>/dev/null; wait $_WATCHDOG 2>/dev/null" EXIT

INPUT=$(cat)
# Single-pass scalar extraction: ONE jq fork instead of one per field. Fields
# are joined by U+001F (unit separator), not @tsv: TAB is IFS-whitespace so
# `IFS=$'\t' read` collapses runs and DROPS empty fields; U+001F is
# non-whitespace so read preserves every (possibly empty) field. Scalars only
# (tool_name/session_id/cwd + the two tool_input scalars used below).
IFS=$'\x1f' read -r TOOL_NAME SESSION_ID CWD FILE_PATH PATTERN \
  < <(printf '%s' "$INPUT" 2>/dev/null | jq -r '[.tool_name // "", .session_id // "", .cwd // "", (.tool_input.file_path // ""), (.tool_input.pattern // "")] | join("\u001f")' 2>/dev/null)

# shellcheck disable=SC1091
. "${B12_HOOK_DIR:-$HOME/.B12/hooks}/_b12_common.sh"
if b12_session_forgotten "$SESSION_ID"; then
  echo '{}'
  exit 0
fi

B12_BASE="${B12_DATA_DIR:-$HOME/.B12}"
WM_FILE="$B12_BASE/state/working-memory-${SESSION_ID:0:12}.json"
mkdir -p "$B12_BASE/state" 2>/dev/null

NOW=$(date +%s)

# Extract entity from tool input
ENTITY=""
ENTITY_TYPE="file"

case "$TOOL_NAME" in
  Read|Edit|Write)
    ENTITY="$FILE_PATH"  # from the single-pass read above
    [ "$TOOL_NAME" = "Edit" ] || [ "$TOOL_NAME" = "Write" ] && ENTITY_TYPE="modified"
    ;;
  Glob)
    ENTITY="$PATTERN"
    ENTITY_TYPE="search"
    ;;
  Grep)
    ENTITY="$PATTERN"
    ENTITY_TYPE="search"
    ;;
esac

# Skip if no entity extracted
if [ -z "$ENTITY" ] || [ "$ENTITY" = "null" ]; then
  echo '{}'
  exit 0
fi

# A file of the project by its path in it, any other by its whole path. Temporary files say nothing about the work.
if [ "$ENTITY_TYPE" != "search" ]; then
  case "$ENTITY" in
    */tool-results/*) ENTITY="" ;;
    "${CWD:-?}"/*) ENTITY="${ENTITY#"$CWD"/}" ;;
    "$HOME"/*) ENTITY="~/${ENTITY#"$HOME"/}" ;;
    /tmp/* | /private/tmp/* | /var/folders/* | /private/var/folders/*) ENTITY="" ;;
  esac
  if [ -z "$ENTITY" ]; then
    echo '{}'
    exit 0
  fi
fi

# Truncate search patterns
if [ "$ENTITY_TYPE" = "search" ]; then
  ENTITY=$(echo "$ENTITY" | head -c 80)
fi

# S1 (P-SPEED): the working-memory JSON update is side-effect only and the
# hook emits an empty `{}` either way. Run the Python heredoc in a backgrounded
# disown'd subshell so the foreground returns instantly.
{
python3 - "$WM_FILE" "$ENTITY" "$ENTITY_TYPE" "$SESSION_ID" "$NOW" << 'PYEOF'
import sys, json, os

wm_file = sys.argv[1]
entity = sys.argv[2]
entity_type = sys.argv[3]
session_id = sys.argv[4]
now = int(sys.argv[5])

# Concurrency lock (Codex PR #24 P2): backgrounded S1 fires can overlap on
# the same file; without serialization the read-modify-write
# can drop an entity. fcntl.flock on a sidecar `.lock` makes the read +
# transform + atomic-rename one logical unit.
import fcntl as _b12_fcntl
_b12_lock_fh = open(wm_file + ".lock", "a+")
try:
    _b12_fcntl.flock(_b12_lock_fh.fileno(), _b12_fcntl.LOCK_EX)
except OSError:
    pass

# Load or initialize
wm = {"active_files": [], "modified_files": [], "search_patterns": [], "session_id": "", "updated_at": 0}
if os.path.exists(wm_file):
    try:
        with open(wm_file, 'r') as f:
            wm = json.load(f)
    except (json.JSONDecodeError, IOError):
        pass

wm["session_id"] = session_id

# Add entity to appropriate list (dedup, keep most recent first)
if entity_type == "modified":
    lst = wm.get("modified_files", [])
    if entity in lst:
        lst.remove(entity)
    lst.insert(0, entity)
    wm["modified_files"] = lst[:15]
    # Also track in active_files
    af = wm.get("active_files", [])
    if entity in af:
        af.remove(entity)
    af.insert(0, entity)
    wm["active_files"] = af[:20]
elif entity_type == "file":
    lst = wm.get("active_files", [])
    if entity in lst:
        lst.remove(entity)
    lst.insert(0, entity)
    wm["active_files"] = lst[:20]
elif entity_type == "search":
    lst = wm.get("search_patterns", [])
    if entity in lst:
        lst.remove(entity)
    lst.insert(0, entity)
    wm["search_patterns"] = lst[:10]

wm["updated_at"] = now

# Write atomically (write to tmp then rename)
tmp = wm_file + ".tmp"
with open(tmp, 'w') as f:
    json.dump(wm, f)
os.rename(tmp, wm_file)
PYEOF
b12_session_forgotten "$SESSION_ID" && rm -f "$WM_FILE"   # it may have waited for the lock
} >/dev/null 2>&1 &
disown

echo '{}'
exit 0
