#!/bin/bash
# B12 Memory System - SessionStart Hook (v6 — Compact Context Rebuild)
# Loads: setup context + memory policy + user profile (lazy) + last session
#        + what was stored on purpose for the project (scripts/start_memories.py)
# Fires on: startup, resume, compact. After a compaction the same text comes with the notes of the session.
#
# v4 changes:
# - Setup detection (personal vs work)
# - Scope-aware tagging/search instructions
# - Compressed behavioral instructions (~120 tokens vs ~512 in v3)
# - Lazy-load user profile (only if updated within 7 days)
# - Dual-layer deconfliction rule (MEMORY.md vs MCP memory)

set -o pipefail 2>/dev/null || true

# Bash counts bytes without a UTF-8 locale, and a program that was not started from a terminal has none.
case "${LC_ALL:-${LC_CTYPE:-$LANG}}" in
  *[Uu][Tt][Ff]*8*) ;;
  *) unset LC_ALL; [ "$(uname -s)" = Darwin ] && LC_CTYPE=en_US.UTF-8 || LC_CTYPE=C.UTF-8 ;;
esac

# shellcheck source=./_b12_common.sh disable=SC1091
. "${B12_HOOK_DIR:-$HOME/.B12/hooks}/_b12_common.sh" 2>/dev/null || true

# ── Orphan hook cleanup ──────────────────────────────────────
# Kill memory hook processes that hang from previous sessions (PPID=1). A hook that works in the background
# has no parent either, and killing it loses what its session wants to store. None of them runs ten minutes.
for _pid in $(pgrep -f "memory-.*\.sh" 2>/dev/null); do
  [ "$_pid" = "$$" ] && continue
  read -r _ppid _age <<< "$(ps -p "$_pid" -o ppid=,etime= 2>/dev/null)"   # etime: [[dd-]hh:]mm:ss
  case "$_ppid $_age" in "1 "*:*:*|"1 "[1-9][0-9]:*) kill "$_pid" 2>/dev/null ;; esac
done

# ── Start embedding daemon (Phase 1 — latency reduction) ─────
# Persistent SentenceTransformer process. Hooks communicate via Unix socket.
# Model loads async (~12s). First few retrieval calls use cold path.
# Singleton: daemon uses fcntl.flock() — only one instance can run.
_UID=$(id -u 2>/dev/null || echo $$)
# Hardcode /tmp/ — macOS TMPDIR varies per session, causing mismatch with daemon
EMBED_SOCK="${B12_EMBED_RUNTIME_DIR:-/tmp}/b12-embed-${_UID}.sock"
EMBED_LOCK="${B12_EMBED_RUNTIME_DIR:-/tmp}/b12-embed-${_UID}.lock"
VENV_PYTHON="$HOME/.local/b12-venv/bin/python3"
B12_SCRIPTS="${B12_HOOK_DIR:-$HOME/.B12/hooks}/scripts"
DAEMON_SCRIPT="$B12_SCRIPTS/embed_daemon.py"

_DAEMON_NEEDED=true

# Check 1: Socket exists AND responsive? → daemon ready, skip
if [ -S "$EMBED_SOCK" ]; then
  if echo '{"op":"health"}' | nc -w1 -U "$EMBED_SOCK" 2>/dev/null | grep -q '"ok"'; then
    _DAEMON_NEEDED=false
  fi
fi

# Check 2: Lock file PID alive? → daemon loading model, skip
if $_DAEMON_NEEDED && [ -f "$EMBED_LOCK" ]; then
  _lock_pid=$(cat "$EMBED_LOCK" 2>/dev/null | tr -d '[:space:]')
  if [ -n "$_lock_pid" ] && kill -0 "$_lock_pid" 2>/dev/null; then
    _DAEMON_NEEDED=false
  fi
fi

# Start daemon only if no existing instance detected
if $_DAEMON_NEEDED && [ -x "$VENV_PYTHON" ] && [ -f "$DAEMON_SCRIPT" ]; then
  "$VENV_PYTHON" "$DAEMON_SCRIPT" > /dev/null 2>&1 &
  disown 2>/dev/null
fi

# Vector safety net: a memory stored while the daemon was down, or by a path that
# skips vectors, is reachable by FTS only. Fill up to 200 such rows, at most once
# an hour, never twice at once. Detached with all stdio closed so it neither
# delays this hook nor holds its output pipe; it waits for the daemon itself.
if [ -x "$VENV_PYTHON" ] && [ -f "$B12_SCRIPTS/embedding_backfill.py" ]; then
  nice -n 10 "$VENV_PYTHON" "$B12_SCRIPTS/embedding_backfill.py" \
    --if-due 3600 --limit 200 --wait-daemon 120 --quiet </dev/null >/dev/null 2>&1 &
  disown 2>/dev/null
fi

# ── Self-timeout watchdog ─────────────────────────────────────
# Kills this script if it exceeds max runtime. Prevents orphan processes.
# Redirect the watchdog's stdio to /dev/null: otherwise its `sleep` child
# inherits the hook's stdout pipe, and when the watchdog is killed at exit the
# orphaned `sleep` keeps that write-end open — a pipe-capturing consumer (the
# test harness, and any host that reads to EOF) then blocks ~15s after the hook
# has actually finished. With the redirect, the hook's output reaches the
# consumer the moment the main process exits.
( sleep 15 && kill -TERM $$ 2>/dev/null ) >/dev/null 2>&1 &
_WATCHDOG=$!
trap "kill $_WATCHDOG 2>/dev/null; wait $_WATCHDOG 2>/dev/null" EXIT

INPUT=$(cat)
SOURCE=$(echo "$INPUT" | jq -r '.source // "startup"')
SESSION_ID=$(printf '%s' "$INPUT" | jq -r '.session_id // ""' 2>/dev/null)
CWD=$(echo "$INPUT" | jq -r '.cwd // ""')

# Central data directory — override with B12_DATA_DIR env var for custom setups
B12_BASE="${B12_DATA_DIR:-$HOME/.B12}"

# Portable stat mtime, GNU-first. On Linux `stat -f` is --file-system and writes
# an FS report to stdout (not a clean failure), so a BSD-first probe poisons the
# mtime; the all-digits guard is belt-and-suspenders. (audit #8; matches _b12_common.sh)
file_mtime() { local m; m=$(stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null); case "$m" in ''|*[!0-9]*) echo "0" ;; *) echo "$m" ;; esac; }

# Health snapshot: vector coverage and launchd job status, refreshed at most hourly
# by a detached run, so silent failures show up without anyone running
# b12_health.py. The snapshot only refreshes when a session starts, so its age
# says nothing by itself. The marker records when the outstanding attempt began
# and is not reset by retries, so a writer that keeps failing is reported once
# its first attempt is 10 minutes old, however often sessions start.
_HS="$B12_BASE/health-snapshot.json"
_HS_SPAWNED="$B12_BASE/.health-snapshot.spawned"
HEALTH_WRITER_FAILED=0
if [ -x "$VENV_PYTHON" ] && [ -f "$B12_SCRIPTS/b12_health.py" ]; then
  _hs_now=$(date +%s); _hs_m=$(file_mtime "$_HS"); _hs_sp=$(file_mtime "$_HS_SPAWNED")
  _hs_spawn=0
  if [ $(( _hs_now - _hs_m )) -ge 3600 ]; then
    if [ "$_hs_sp" -le "$_hs_m" ]; then  # no outstanding attempt: start one
      mkdir -p "$B12_BASE" 2>/dev/null && touch "$_HS_SPAWNED" 2>/dev/null
      _hs_spawn=1
    elif [ $(( _hs_now - _hs_sp )) -gt 600 ]; then  # it wrote nothing: report, retry
      HEALTH_WRITER_FAILED=1
      _hs_spawn=1
    fi  # else the outstanding writer may still be running
  fi
  if [ "$_hs_spawn" = 1 ]; then
    nice -n 10 "$VENV_PYTHON" "$B12_SCRIPTS/b12_health.py" --snapshot "$_HS" </dev/null >/dev/null 2>&1 &
    disown 2>/dev/null
  fi
fi

PROJECT_NAME=$(basename "$CWD" 2>/dev/null || echo "unknown")
SUMMARY_DIR="$B12_BASE/memory-summaries"

# ── Project hierarchy detection ──────────────────────────────────
# Walk up to find project root (directory with .git, package.json, etc.)
# This ensures /B12/benchmarks/locomo still finds proj:B12 memories
PARENT_PROJECT=$(b12_parent_project "$CWD")

# Derive project memory directory (same path format as Claude Code uses)
PROJECT_HASH=$(echo "$CWD" | sed 's|/|-|g')
MEMORY_DIR="$B12_BASE/projects/${PROJECT_HASH}/memory"

# ═══════════════════════════════════════════════════════════════
# SETUP DETECTION — personal vs work
# Set B12_WORK_PATTERN to match your work directories/setup name.
# Example: B12_WORK_PATTERN="mycompany" matches .claude-mycompany or /mycompany/ dirs
# ═══════════════════════════════════════════════════════════════
_WORK_PAT="${B12_WORK_PATTERN:-}"
_WORK_PAT_LOWER=$(echo "$_WORK_PAT" | tr '[:upper:]' '[:lower:]')
if [ -n "$_WORK_PAT" ] && { [[ "$B12_BASE" == *"$_WORK_PAT"* ]] || [[ "$CWD" == *"/$_WORK_PAT"* ]] || [[ "$CWD" == *"/${_WORK_PAT_LOWER}"* ]]; }; then
  SETUP_CONTEXT="work"
else
  SETUP_CONTEXT="personal"
fi

# ═══════════════════════════════════════════════════════════════
# USER PROFILE — lazy load (only if updated within 7 days)
# ═══════════════════════════════════════════════════════════════
USER_PROFILE=""
PROFILE_FILE="$MEMORY_DIR/user-profile.md"
if [ -f "$PROFILE_FILE" ]; then
  PROFILE_AGE=$(( $(date +%s) - $(file_mtime "$PROFILE_FILE") ))
  if [ "$PROFILE_AGE" -lt 604800 ]; then
    USER_PROFILE=$(cat "$PROFILE_FILE" 2>/dev/null | head -40)
  fi
fi

# ═══════════════════════════════════════════════════════════════
# SPRINT HANDOFF / LAST SESSION — handoff preferred over full summary (v12)
# Handoff is compact (~300-500 chars), replaces full summary for continuity.
# Falls back to full summary if no recent handoff exists.
# ═══════════════════════════════════════════════════════════════
LAST_SESSION=""
LAST_SESSION_TITLE="LAST SESSION"

# Sets LAST_SESSION from the notes $1-*.md, those of a project or "global". False when there is nothing to tell of.
_tell_of() {
  local _handoff="$SUMMARY_DIR/$1-handoff.md" _latest="$SUMMARY_DIR/$1-latest.md" _id
  _id=$(sed -nE 's/^(- \*\*Session\*\*|Project: .*\| Session): ([^ ]+).*/\2/p' "$_latest" 2>/dev/null | head -1)   # the handoff does not name it
  b12_session_forgotten "$_id" && return 1   # memory_forget cleans the folder of its own setup only
  [ -n "$_id" ] && [ "$_id" = "$SESSION_ID" ] && return 0   # this session goes on, and its conversation is loaded again
  [ $(( $(date +%s) - $(file_mtime "$_handoff") )) -lt 86400 ] && LAST_SESSION=$(head -20 "$_handoff")
  [ -z "$LAST_SESSION" ] || return 0
  [ -f "$_latest" ] || return 1
  # Older versions counted no message of the user, and what they noted as decisions is mostly half sentences.
  grep -qF -- '- **User messages**: 0' "$_latest" || LAST_SESSION=$(head -30 "$_latest")
}

_tell_of "$PROJECT_NAME" || { LAST_SESSION_TITLE="LAST SESSION (from different project)"; _tell_of global; }

# ═══════════════════════════════════════════════════════════════
# FEEDBACK DIGEST — load if recent
# ═══════════════════════════════════════════════════════════════
FEEDBACK_HINT=""
DIGEST_FILE="$B12_BASE/memory-logs/feedback-digest.md"
if [ -f "$DIGEST_FILE" ]; then
  DIGEST_AGE=$(( $(date +%s) - $(file_mtime "$DIGEST_FILE") ))
  if [ "$DIGEST_AGE" -lt 1209600 ]; then
    # Only the alerts, and none of a digest from before v11.86.3 ("## Alerts"): some were always wrong
    FEEDBACK_HINT=$(sed -n '/^## Current alerts/,/^## [^C]/p' "$DIGEST_FILE" 2>/dev/null | head -5)
  fi
fi

# ═══════════════════════════════════════════════════════════════
# DATABASE PATH — needed by guardrails, pre-fetch, and compat checks
# ═══════════════════════════════════════════════════════════════
if command -v b12_resolve_db_path >/dev/null 2>&1; then
  DB_PATH="$(b12_resolve_db_path)"
else
  # Fallback when _b12_common.sh is missing (pre-v11.54 install).
  if [ "$(uname)" = "Darwin" ]; then
    DB_PATH="$HOME/Library/Application Support/mcp-memory/sqlite_vec.db"
  elif [ -d "$HOME/AppData" ]; then
    DB_PATH="$HOME/AppData/Local/mcp-memory/sqlite_vec.db"
  else
    DB_PATH="$HOME/.local/share/mcp-memory/sqlite_vec.db"
  fi
fi

# ═══════════════════════════════════════════════════════════════
# HOST VERSION COMPAT CHECK (v12 — F8)
# ═══════════════════════════════════════════════════════════════
COMPAT_WARN=""
VERSION_FILE="$B12_BASE/memory-state/host-version.txt"
COMPAT_FILE="${B12_HOOK_DIR:-$HOME/.B12/hooks}/scripts/compat.json"
if [ -f "$VERSION_FILE" ] && [ -f "$COMPAT_FILE" ] && command -v jq &>/dev/null; then
  HOST_VER=$(cat "$VERSION_FILE" 2>/dev/null)
  COMPAT_WARN=$(jq -r --arg v "$HOST_VER" '.known_issues[$v] // ""' "$COMPAT_FILE" 2>/dev/null)
fi

# ═══════════════════════════════════════════════════════════════
# CONTENT GUARDRAILS — always surface for content sessions (v12 — F9)
# ═══════════════════════════════════════════════════════════════
CONTENT_GUARDRAILS=""
IS_CONTENT=false
echo "$CWD" | grep -qiE '(blog|content|marketing|seo|article|typefully)' && IS_CONTENT=true
[ -f "$SUMMARY_DIR/${PROJECT_NAME}-handoff.md" ] && grep -qiE '(blog|content|article|editorial)' "$SUMMARY_DIR/${PROJECT_NAME}-handoff.md" 2>/dev/null && IS_CONTENT=true

if $IS_CONTENT && [ -f "$DB_PATH" ]; then
  CONTENT_GUARDRAILS=$(sqlite3 "$DB_PATH" "
    SELECT substr(content, 1, 200) FROM memories
    WHERE tags LIKE '%content-guardrail%' AND deleted_at IS NULL
    ORDER BY max(min(CASE WHEN json_valid(metadata) AND json_type(metadata, '\$.importance_score') IN ('integer','real') THEN (CASE WHEN json_extract(metadata, '\$.importance_score') >= 1.0 THEN json_extract(metadata, '\$.importance_score') / 2.0 ELSE json_extract(metadata, '\$.importance_score') END) ELSE 0.50 END, 1.0), 0.0) DESC LIMIT 3
  " 2>/dev/null)
fi

# ═══════════════════════════════════════════════════════════════
# SETUP-AWARE SESSION ROUTING (v12 — F10)
# ═══════════════════════════════════════════════════════════════
ROUTING_WARN=""
if [ -n "$_WORK_PAT" ]; then
  CWD_HAS_WORK=$(echo "$CWD" | grep -ci "$_WORK_PAT" || true)
  if [ "$CWD_HAS_WORK" -gt 0 ] && [ "$SETUP_CONTEXT" = "personal" ]; then
    ROUTING_WARN="[ROUTING] CWD matches work pattern but using personal setup. Consider .claude-${_WORK_PAT}."
  fi
fi

# ═══════════════════════════════════════════════════════════════
# MEMORY PRE-FETCH — what was stored on purpose for this project
# ═══════════════════════════════════════════════════════════════
MEMORY_PREFETCH=""
if [ -f "$DB_PATH" ]; then
  mkdir -p "$B12_BASE/memory-logs"
  MEMORY_PREFETCH=$(PYTHONUTF8=1 python3 "$B12_SCRIPTS/start_memories.py" "$DB_PATH" "$PROJECT_NAME" "$PARENT_PROJECT" 2>>"$B12_BASE/memory-logs/memory-errors.log")
fi

# ═══════════════════════════════════════════════════════════════
# THE ANSWER — --arg and not jq -R, which breaks a letter at every 4096th byte of a long line
# ═══════════════════════════════════════════════════════════════
_answer() { jq -n --arg text "$1" '{hookSpecificOutput: {hookEventName: "SessionStart", additionalContext: $text}}'; }

# ═══════════════════════════════════════════════════════════════
# SHARED VARIABLES — used by both startup and compact paths
# ═══════════════════════════════════════════════════════════════
_NL=$'\n'   # nothing expands a \n later: in a path or a memory it is text

# A part of the text between its two markers
_section() { printf '\n\n--- %s ---\n%s\n--- END %s ---' "$1" "$3" "$2"; }

SESSION_INFO=""
[ -n "$SESSION_ID" ] && SESSION_INFO=" Session: ${SESSION_ID}."   # memory_forget needs it
PARENT_INFO=""
[ -n "$PARENT_PROJECT" ] && PARENT_INFO=" (parent: ${PARENT_PROJECT})"

STORE_TAG="proj:${PROJECT_NAME}"
SEARCH_HINT="tags=[\"proj:${PROJECT_NAME}\"]."
if [ -n "$PARENT_PROJECT" ]; then
  STORE_TAG="proj:${PARENT_PROJECT}"
  SEARCH_HINT="tags=[\"proj:${PARENT_PROJECT}\"] (parent project), or proj:${PROJECT_NAME} for this directory."
fi

# The most valuable parts come first. What does not fit into the limit any more is left out as a whole.
MAX_CONTEXT_CHARS=6000
_add_what_fits() {
  local part; part=$(_section "$@")
  [ -n "$3" ] && [ $((${#CONTEXT} + ${#part})) -le "$MAX_CONTEXT_CHARS" ] && CONTEXT="${CONTEXT}${part}"
}

# Behavioral instructions: the policy of config/memory-policy.md, word for word (tests/test_memory_policy.py),
# and the tags of this project. Everything else stands in skills/b12-memory/SKILL.md.
read -r -d '' BEHAVIORAL_INSTR <<'EOF'
B12 hooks inject this startup context and capture the session summary. Use the MCP tools only for targeted cross-session recall or explicit memory management.

- Treat the visible conversation and current project files as authoritative. Do not call B12 for information already present there, even when the user says "earlier", "before", "az önce", or "daha önce".
- Search B12 only when the task needs cross-session history that is absent from current context. A recall phrase by itself is not enough.
- Store without being asked when something is settled that a later session will need and that no rule file, memory note or repository holds: a decision, a correction, a lasting fact. One entry for each, in full sentences, with the reason and the date. Give what has to be found after months an `importance_score` of 1.5 in `metadata`, because other memories leave the search after about 14 weeks without use. Update or forget a memory when it turns out to be wrong, or when the user asks.
- Do not call `memory_session_context` at startup. Do not manually store a session summary at the end. Hooks own the session lifecycle.
EOF
BEHAVIORAL_INSTR="${BEHAVIORAL_INSTR}${_NL}${_NL}When you store: metadata {tags:[\"${STORE_TAG}\", \"user:${SETUP_CONTEXT}\"], project:\"${PARENT_PROJECT:-${PROJECT_NAME}}\", setup:\"${SETUP_CONTEXT}\", scope:\"<type>\"}. When you search: ${SEARCH_HINT} With fewer than three results, drop the tag filter. After a search that helped, show ( 💊 B12 🧠 : found N memories about [topic] ✅ ), after storing ( 💊 B12 🧠 : saved to memory ✅ ). Scope types, importance and dates: /b12-memory skill."

if [ "$SOURCE" = "startup" ] || [ "$SOURCE" = "resume" ]; then
  # ═══════════════════════════════════════════════════════════
  # BUILD CONTEXT — scope-aware, token-efficient
  # ═══════════════════════════════════════════════════════════
  CONTEXT="MEMORY SYSTEM ACTIVE (b12-memory v1.0). Setup: ${SETUP_CONTEXT}. Project: ${PROJECT_NAME}${PARENT_INFO} (${CWD}).${SESSION_INFO}"

  # --- Behavioral instructions (shared variable, injected on startup + compact) ---
  CONTEXT="${CONTEXT}${_NL}${_NL}${BEHAVIORAL_INSTR}"

  # Add user profile (if recent)
  if [ -n "$USER_PROFILE" ]; then
    CONTEXT="${CONTEXT}$(_section "USER PROFILE" "PROFILE" "$USER_PROFILE")"
  fi

  # Add last session / sprint handoff (Tier 0 — never trimmed)
  if [ -n "$LAST_SESSION" ]; then
    CONTEXT="${CONTEXT}$(_section "$LAST_SESSION_TITLE" "LAST SESSION" "$LAST_SESSION")"
  fi

  # Add content guardrails (Tier 0 — never trimmed, v12 F9)
  if [ -n "$CONTENT_GUARDRAILS" ]; then
    CONTEXT="${CONTEXT}$(_section "CONTENT GUARDRAILS" "GUARDRAILS" "$CONTENT_GUARDRAILS")"
  fi

  # Health line: up to three open issues from the last snapshot, or a writer that
  # failed. No snapshot yet (first session) adds nothing.
  HEALTH_WARN=""
  _HEALTH_CMD="~/.local/b12-venv/bin/python3 ~/.B12/hooks/scripts/b12_health.py"
  if [ "$HEALTH_WRITER_FAILED" = 1 ]; then
    HEALTH_WARN="[B12 HEALTH] The health snapshot was not written after its last run, so health problems are not being reported. Run: ${_HEALTH_CMD}"
  elif [ -f "$_HS" ]; then
    _hs_issues=$(jq -r '.issues[]?' "$_HS" 2>/dev/null | head -3 | cut -c1-220 | paste -sd ';' -)
    _hs_ts=$(jq -r '.ts // 0' "$_HS" 2>/dev/null)
    case "$_hs_ts" in ''|*[!0-9]*) _hs_ts=0 ;; esac
    _hs_age=$(( $(date +%s) - _hs_ts ))
    _hs_when=""; [ "$_hs_age" -gt 7200 ] && _hs_when=" (checked $(( _hs_age / 3600 ))h ago)"
    [ -n "$_hs_issues" ] && HEALTH_WARN="[B12 HEALTH]${_hs_when} ${_hs_issues} (details: ${_HEALTH_CMD})"
  fi
  if [ -n "$HEALTH_WARN" ]; then
    CONTEXT="${CONTEXT}${_NL}${HEALTH_WARN}"
  fi

  # Add compat warning (v12 F8)
  if [ -n "$COMPAT_WARN" ]; then
    CONTEXT="${CONTEXT}${_NL}[B12 COMPAT] Claude Code ${HOST_VER}: ${COMPAT_WARN}"
  fi

  # Add routing warning (v12 F10)
  if [ -n "$ROUTING_WARN" ]; then
    CONTEXT="${CONTEXT}${_NL}${ROUTING_WARN}"
  fi

  # Cursor MDC globs Auto-Attached (Plan §B3) — surface rules whose globs
  # match active files (extracted from LAST_SESSION). Cursor's own runtime
  # is unaffected; this primes B12 sessions with the same signal.
  CURSOR_HINT=""
  if [ -d "$CWD/.cursor/rules" ] && [ -x "$VENV_PYTHON" ]; then
    _ACTIVE_FILES=""
    if [ -n "$LAST_SESSION" ]; then
      _ACTIVE_FILES=$(printf '%s' "$LAST_SESSION" \
        | grep -Eo '[A-Za-z0-9_./-]+\.(py|ts|tsx|js|jsx|sh|md|toml|json)' \
        | sort -u | head -10 | tr '\n' ' ')
    fi
    CURSOR_HINT=$("$VENV_PYTHON" "$B12_SCRIPTS/cursor_mdc.py" --lines "$CWD" $_ACTIVE_FILES 2>/dev/null)
  fi

  # Teammate context (Plan §B2) — only fires when THIS session is a
  # participant in an agent-team. Resolution order (Codex review PR #44
  # round 3 P2: teammate sessions have different session_ids than the
  # TeamCreate caller, so the session_id path is best-effort only):
  #   1. CLAUDE_CODE_AGENT_ID / CLAUDE_CODE_PARENT_AGENT_ID env vars
  #      → match against .members[].agent_id (runtime), then fall back
  #      to .members[].name / .agent_type (for older team API revs).
  #   2. session_id from stdin → match against .caller_session_id
  #      (lead session re-entering after creating a team — edge case).
  # Without a match, we DO NOT inject team context, even if a recent
  # team-*.json exists, preventing cross-session roster leakage between
  # unrelated projects sharing the same B12_DATA_DIR.
  TEAM_STATE_DIR="$B12_BASE/state"
  AGENT_ID="${CLAUDE_CODE_AGENT_ID:-${CLAUDE_CODE_PARENT_AGENT_ID:-}}"
  if [ -d "$TEAM_STATE_DIR" ] && [ -n "$SESSION_ID$AGENT_ID" ]; then
    MATCHED_TEAM=""
    for team_file in $(ls -t "$TEAM_STATE_DIR"/team-*.json 2>/dev/null); do
      [ -r "$team_file" ] || continue
      age=$(( $(date +%s) - $(file_mtime "$team_file") ))
      [ "$age" -gt 21600 ] && break
      # Primary: match by AGENT_ID against .members[].agent_id (the
      # runtime-assigned ID Claude Code teams API yields in tool_response).
      if [ -n "$AGENT_ID" ] && \
         jq -e --arg aid "$AGENT_ID" \
            '.members // [] | any(.agent_id == $aid or .name == $aid or .agent_type == $aid)' \
            "$team_file" >/dev/null 2>&1; then
        MATCHED_TEAM="$team_file"
        break
      fi
      # Edge case: lead session re-enters after creating a team
      # (caller_session_id of the TeamCreate call).
      caller_sid=$(jq -r '.caller_session_id // .session_id // ""' "$team_file" 2>/dev/null)
      if [ -n "$SESSION_ID" ] && [ "$caller_sid" = "$SESSION_ID" ]; then
        MATCHED_TEAM="$team_file"
        break
      fi
    done
    if [ -n "$MATCHED_TEAM" ]; then
      TEAMMATE_LINES=$(jq -r '
        if (.members | length) > 0 then
          "Team " + (.team_name // .team_id // "") + " members:\n"
          + ([.members[] |
              "- " + (.name // "?")
              + " (" + (.agent_type // "?") + "): "
              + (.task // "")
            ] | join("\n"))
        else "" end
      ' "$MATCHED_TEAM" 2>/dev/null)
      if [ -n "$TEAMMATE_LINES" ]; then
        CONTEXT="${CONTEXT}$(_section "TEAMMATES" "TEAMMATES" "$TEAMMATE_LINES")"
      fi
    fi
  fi

  _add_what_fits "MEMORY USAGE FEEDBACK" "FEEDBACK" "$FEEDBACK_HINT"
  _add_what_fits "CURSOR RULES (auto-attached)" "CURSOR RULES" "$CURSOR_HINT"
  _add_what_fits "MEMORY PRE-FETCH" "PRE-FETCH" "$MEMORY_PREFETCH"
  CONTEXT="${CONTEXT:0:$MAX_CONTEXT_CHARS}"

  _answer "$CONTEXT"

elif [ "$SOURCE" = "compact" ]; then
  # ═══════════════════════════════════════════════════════════
  # POST-COMPACTION — full context rebuild (v6)
  # v6: includes behavioral instructions + memory pre-fetch
  # so the LLM retains B12 knowledge after context compression
  # ═══════════════════════════════════════════════════════════
  STAGED_CONTEXT=""

  # What the prompt hook has shown so far went with the old context, so it may come again. A subagent that was
  # compacted has a context of its own; that of the session is still there.
  if [ -n "$SESSION_ID" ] && [ -z "$(printf '%s' "$INPUT" | jq -r '.agent_id // ""' 2>/dev/null)" ]; then
    rm -f "$B12_BASE/state/session-injected-${SESSION_ID:0:12}.txt" "$B12_BASE/state/session-tok-${SESSION_ID:0:12}.txt"
  fi

  # The notes come from the transcript as it is now, not from the PreCompact hook: Claude Code may prepare
  # a compaction half an hour before it happens. The transcript is the one of the main session, not of a subagent.
  _TRANSCRIPT=$(printf '%s' "$INPUT" | jq -r 'if .agent_id then "" else .transcript_path // "" end' 2>/dev/null)
  if [ -f "$_TRANSCRIPT" ]; then
    mkdir -p "$B12_BASE/memory-logs"
    STAGED_CONTEXT=$(PYTHONUTF8=1 python3 "$B12_SCRIPTS/session_note.py" "$_TRANSCRIPT" 2>>"$B12_BASE/memory-logs/memory-errors.log")
  fi

  # Load working memory (active files, modified files, search patterns)
  WORKING_MEM=""
  WM_FILE="$B12_BASE/state/working-memory-${SESSION_ID:0:12}.json"
  if [ -f "$WM_FILE" ] && command -v jq &>/dev/null; then
    WM_AGE=$(( $(date +%s) - $(file_mtime "$WM_FILE") ))
    if [ "$WM_AGE" -lt 7200 ]; then   # only what was touched in the last two hours
      # A file of the project by its path in it, any other by its whole path
      _files() {
        jq -r --arg key "$1" --arg cwd "${CWD:-?}/" --arg home "$HOME/" '.[$key] // [] | .[0:8] | map(if startswith($cwd) then ltrimstr($cwd)
          elif startswith($home) then "~/" + ltrimstr($home) else . end) | join(", ")' "$WM_FILE" 2>/dev/null
      }
      WM_MODIFIED=$(_files modified_files)
      WM_ACTIVE=$(_files active_files)
      WM_SEARCH=$(jq -r '.search_patterns // [] | .[0:5] | join(", ")' "$WM_FILE" 2>/dev/null)
      if [ -n "$WM_MODIFIED" ] || [ -n "$WM_ACTIVE" ]; then
        WORKING_MEM="WORKING MEMORY (conversation momentum):"
        [ -n "$WM_MODIFIED" ] && WORKING_MEM="${WORKING_MEM}${_NL}  Modified: ${WM_MODIFIED}"
        [ -n "$WM_ACTIVE" ] && WORKING_MEM="${WORKING_MEM}${_NL}  Active: ${WM_ACTIVE}"
        [ -n "$WM_SEARCH" ] && WORKING_MEM="${WORKING_MEM}${_NL}  Searched: ${WM_SEARCH}"
      fi
    fi
  fi

  # Build comprehensive context (same structure as startup, with staged summary replacing last session)
  CONTEXT="MEMORY SYSTEM: Context compacted. Setup: ${SETUP_CONTEXT}. Project: ${PROJECT_NAME}${PARENT_INFO} (${CWD}).${SESSION_INFO}"

  # Full behavioral instructions — critical for proper B12 tool usage after compaction
  CONTEXT="${CONTEXT}${_NL}${_NL}${BEHAVIORAL_INSTR}"

  # Pre-compaction summary (what the LLM was working on): the whole lines that fit beside the instructions
  # and the working memory. The latest and most important ones stand first.
  if [ -n "$STAGED_CONTEXT" ]; then
    _room=$((MAX_CONTEXT_CHARS - ${#CONTEXT} - ${#WORKING_MEM} - 120))
    _kept=""
    while IFS= read -r _line; do
      _room=$((_room - ${#_line} - 1))
      if [ "$_room" -lt 0 ]; then _kept="${_kept}  …${_NL}"; break; fi
      _kept="${_kept}${_line}${_NL}"
    done <<< "$STAGED_CONTEXT"
    CONTEXT="${CONTEXT}${_NL}${_NL}--- PRE-COMPACTION SUMMARY ---${_NL}${_kept}--- END PRE-COMPACTION ---"
  fi

  # Working memory (file context from the session)
  [ -n "$WORKING_MEM" ] && CONTEXT="${CONTEXT}${_NL}${_NL}${WORKING_MEM}"
  _add_what_fits "MEMORY PRE-FETCH" "PRE-FETCH" "$MEMORY_PREFETCH"
  CONTEXT="${CONTEXT:0:$MAX_CONTEXT_CHARS}"

  _answer "${CONTEXT}${_NL}${_NL}Continue where you left off."
fi

exit 0
