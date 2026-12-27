#!/bin/bash
# B12 Memory System - SessionEnd Hook (v5 — MCP Store + Thinking Filter)
# Extracts decisions, errors/fixes, preferences, learnings with contextual regex + scoring
# Produces: project summary, global summary, executive summary (5-line), rolling history
# Fires on: clear, logout, prompt_input_exit, other
#
# v4 changes:
# - Contextual multi-word regex patterns (reduce noise ~80%)
# - Scoring filter for extraction quality
# - Setup/scope metadata in summaries
# - Executive summary (5-line) for next session's compact loading
# - B12_DATA_DIR support for multi-setup

set -o pipefail 2>/dev/null || true
export PYTHONUTF8=1   # the notes hold letters that not every locale can write
# shellcheck disable=SC1091
. "${B12_HOOK_DIR:-$HOME/.B12/hooks}/_b12_common.sh"

# ── Self-timeout watchdog ─────────────────────────────────────
# Kills this script if it exceeds max runtime. Prevents orphan processes.
( sleep 30 && kill -TERM $$ 2>/dev/null ) </dev/null >/dev/null 2>&1 &
_WATCHDOG=$!
trap "kill $_WATCHDOG 2>/dev/null; wait $_WATCHDOG 2>/dev/null" EXIT

INPUT=$(cat)
SESSION_ID=$(echo "$INPUT" | jq -r '.session_id // "unknown"')
REASON=$(echo "$INPUT" | jq -r '.reason // "other"')
CWD=$(echo "$INPUT" | jq -r '.cwd // ""')
TRANSCRIPT_PATH=$(echo "$INPUT" | jq -r '.transcript_path // ""')
CLEANUP_TRANSCRIPT=$(echo "$INPUT" | jq -r '.cleanup_transcript // false')

# Grok ends the session of a subagent like any other. Its work is told in the session that started it.
if [ -n "$(echo "$INPUT" | jq -r '.subagentType // ""')" ]; then
  echo '{}'
  exit 0
fi

# Central data directory — override with B12_DATA_DIR env var for custom setups
B12_BASE="${B12_DATA_DIR:-$HOME/.B12}"

# Antigravity asks this shared hook to remove only the private transcript that
# its adapter staged for this invocation. Treat the request as untrusted: a
# normal SessionEnd caller controls stdin and must not be able to turn the hook
# into an arbitrary-file deletion primitive.
cleanup_antigravity_transcript() {
  [ "$CLEANUP_TRANSCRIPT" = "true" ] || return 0
  python3 - "$TRANSCRIPT_PATH" "$B12_BASE/memory-staging" << 'PYEOF' 2>/dev/null || true
import os
import re
import stat
import sys

requested, staging = sys.argv[1:3]
name = os.path.basename(requested)

# The adapter passes an absolute, direct child path from mkstemp. Reject path
# normalization tricks, unexpected names, missing files, and all link types.
if not os.path.isabs(requested) or os.path.abspath(requested) != requested:
    raise SystemExit(0)
if not re.fullmatch(r"antigravity-transcript-[A-Za-z0-9_-]+\.jsonl", name):
    raise SystemExit(0)

staging_real = os.path.realpath(staging)
if os.path.islink(staging):
    raise SystemExit(0)
if os.path.realpath(os.path.dirname(requested)) != staging_real:
    raise SystemExit(0)
if os.path.realpath(requested) != os.path.join(staging_real, name):
    raise SystemExit(0)

flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
directory_fd = os.open(staging_real, flags)
try:
    info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):
        raise SystemExit(0)
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1:
        raise SystemExit(0)
    os.unlink(name, dir_fd=directory_fd)
finally:
    os.close(directory_fd)
PYEOF
}

PROJECT_NAME=$(basename "$CWD" 2>/dev/null || echo "unknown")
SUMMARY_DIR="$B12_BASE/memory-summaries"
STAGING_DIR="$B12_BASE/memory-staging"
LOG_DIR="$B12_BASE/memory-logs"
mkdir -p "$SUMMARY_DIR" "$LOG_DIR"

# Setup detection (set B12_WORK_PATTERN env var to match your work dirs)
_WORK_PAT="${B12_WORK_PATTERN:-}"
_WORK_PAT_LOWER=$(echo "$_WORK_PAT" | tr '[:upper:]' '[:lower:]')
if [ -n "$_WORK_PAT" ] && { [[ "$B12_BASE" == *"$_WORK_PAT"* ]] || [[ "$CWD" == *"/$_WORK_PAT"* ]] || [[ "$CWD" == *"/${_WORK_PAT_LOWER}"* ]]; }; then
  SETUP_CONTEXT="work"
else
  SETUP_CONTEXT="personal"
fi

# Clean up staging files for this session
rm -f "$STAGING_DIR/precompact-${SESSION_ID}.txt" 2>/dev/null
# and the counters and lists that the hooks keep for each session, a month after their last use
find "$B12_BASE/state" -maxdepth 1 -type f \( -name 'instr-loaded-dedup-*' -o -name 'session-*' -o -name 'topicshift-*' -o -name 'working-memory-*' -o -name 'pagerank-*' \) -mtime +30 -delete 2>/dev/null
# and what only older versions used: one list of files for all sessions, and an index of topics
rm -f "$STAGING_DIR/working-memory.json" "$STAGING_DIR/working-memory.json.lock" "$SUMMARY_DIR/cross-project-index.json"

if b12_session_forgotten "$SESSION_ID"; then
  cleanup_antigravity_transcript
  echo '{}'
  exit 0
fi

# What the Stop and SubagentStop hooks have picked up and no tool call has brought to the store yet.
store_what_waits() {
  python3 "$_B12_HOOK_DIR/scripts/capture_buffer.py" store "$STAGING_DIR/checkpoint/.buffer-${SESSION_ID:0:12}.jsonl" "$PROJECT_NAME" "$SESSION_ID"
}

# ── Idle-timeout heuristic (v6, 2026-05-19) ─────────────────────
# Claude Code emits SessionEnd with .reason ∈ {clear, logout,
# prompt_input_exit, other}. The first three are explicit user
# intent. "other" is the catch-all — terminal close, parent kill,
# inactivity timeout — and gets noisy when the user just walked
# away mid-session. Half-finished transcripts then promote weak
# signal into long-term memory.
#
# Heuristic: when REASON is not an explicit-exit reason AND the
# transcript file hasn't been touched for longer than
# B12_IDLE_TIMEOUT_SECONDS (default 1800 = 30min), treat the
# event as an idle walk-away and skip the heavy extraction.
# Staging is still cleaned, a log line is still written, and the
# hook still exits 0. What the other hooks have picked up from finished
# replies is stored all the same.
#
# Disable with B12_IDLE_TIMEOUT_SECONDS=0.
B12_IDLE_TIMEOUT_SECONDS="${B12_IDLE_TIMEOUT_SECONDS:-1800}"
_idle_skip="false"
_idle_seconds=0
case "$REASON" in
  clear|logout|prompt_input_exit) : ;;
  shutdown) : ;;   # the only reason Grok gives, also for /quit
  *)
    if [ "$B12_IDLE_TIMEOUT_SECONDS" -gt 0 ] && [ -f "$TRANSCRIPT_PATH" ]; then
      _now=$(date +%s)
      # `stat -f` on BSD/macOS = format; on GNU/Linux = filesystem status
      # (prints non-numeric text to stdout AND exits non-zero, so a naive
      # `stat -f ... || stat -c ...` chain concatenates both outputs and
      # breaks arithmetic). Branch on uname -s instead.
      case "$(uname -s 2>/dev/null)" in
        Darwin|FreeBSD|NetBSD|OpenBSD|DragonFly)
          _mtime=$(stat -f %m "$TRANSCRIPT_PATH" 2>/dev/null) ;;
        *)
          _mtime=$(stat -c %Y "$TRANSCRIPT_PATH" 2>/dev/null) ;;
      esac
      case "$_mtime" in ''|*[!0-9]*) _mtime="$_now" ;; esac
      _idle_seconds=$(( _now - _mtime ))
      if [ "$_idle_seconds" -gt "$B12_IDLE_TIMEOUT_SECONDS" ]; then
        _idle_skip="true"
      fi
    fi
    ;;
esac

if [ "$_idle_skip" = "true" ]; then
  store_what_waits </dev/null >/dev/null 2>&1 &
  disown
  echo "{\"session\":\"$SESSION_ID\",\"project\":\"$PROJECT_NAME\",\"setup\":\"$SETUP_CONTEXT\",\"reason\":\"$REASON\",\"idle_skip\":true,\"idle_seconds\":$_idle_seconds,\"threshold\":$B12_IDLE_TIMEOUT_SECONDS,\"time\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}" >> "$LOG_DIR/sessions.jsonl" 2>/dev/null
  # Mirror end-of-script log pruning so idle-heavy envs don't grow unbounded.
  if [ -f "$LOG_DIR/sessions.jsonl" ]; then
    _ll=$(wc -l < "$LOG_DIR/sessions.jsonl" 2>/dev/null || echo 0)
    if [ "$_ll" -gt 1000 ]; then
      tail -500 "$LOG_DIR/sessions.jsonl" > "$LOG_DIR/sessions.jsonl.tmp" 2>/dev/null && mv "$LOG_DIR/sessions.jsonl.tmp" "$LOG_DIR/sessions.jsonl" 2>/dev/null
    fi
  fi
  cleanup_antigravity_transcript
  echo '{}'
  exit 0
fi

# The store gets its summary from a file of this run. The notes of the project are shared: sessions can end in
# the same moment (after /new in Grok, or with several windows), and then they hold the text of another one.
OWN_SUMMARY="$LOG_DIR/summary-$$-${SESSION_ID}.md"

# Extract structured session summary from transcript
if [ -f "$TRANSCRIPT_PATH" ]; then
  python3 - "$TRANSCRIPT_PATH" "$PROJECT_NAME" "$SESSION_ID" "$SUMMARY_DIR" "$CWD" "$SETUP_CONTEXT" "$OWN_SUMMARY" << 'PYEOF'
import sys, json, os, re, signal
from datetime import datetime, timezone

# Transcript parse must complete within 25s (leaves 5s for embed launch)
signal.alarm(25)

# Import shared patterns (DRY — same patterns used in precompact.sh)
# B12_HOOK_DIR controls code location; B12_DATA_DIR controls data only
_hook_dir = os.environ.get('B12_HOOK_DIR', os.path.expanduser('~/.B12/hooks'))
sys.path.insert(0, os.path.join(_hook_dir, 'scripts'))
from shared_patterns import (DECISION_RE, ERROR_RE, LEARNING_RE, PREFERENCE_RE,
                             TOOL_PREF_RE, ARCH_RE, WORKFLOW_RE, FILE_CONV_RE,
                             INFRA_RE, CONTENT_RE, drop_notes, is_usable_session_id, notes_lock, session_forgotten,
                             summary_filter, clip, extract_statements)
from session_note import closing_question, entries, last_requests, open_work, opening, reply_blocks, scrub, shorten, typed_text

transcript_path = sys.argv[1]
project_name = sys.argv[2]
session_id = sys.argv[3]
summary_dir = sys.argv[4]
cwd = sys.argv[5]
setup_context = sys.argv[6]
own_summary = sys.argv[7]

# Guard against empty setup_context (causes "user:," in tags)
if not setup_context or setup_context.strip() == '':
    setup_context = 'personal'

user_messages = []
assistant_messages = []
last_reply = ''
waiting = 0   # messages of the user since the agent last said something
tasks = {}   # the agent's own task list: id -> [subject, state, time of the last change]
stamp = active_at = ''   # the time of the last entry, and of the last one in which somebody said or did something
tools_used = set()
files_modified = set()
memory_stores = 0
memory_searches = 0

decisions = []
errors_fixes = []
preferences = []
learnings = []
tool_prefs = []
arch_decisions = []
workflows = []
file_conventions = []
infra_items = []
content_items = []

BUCKETS = [(decisions, DECISION_RE), (errors_fixes, ERROR_RE), (preferences, PREFERENCE_RE), (learnings, LEARNING_RE),
           (tool_prefs, TOOL_PREF_RE), (arch_decisions, ARCH_RE), (workflows, WORKFLOW_RE),
           (file_conventions, FILE_CONV_RE), (infra_items, INFRA_RE), (content_items, CONTENT_RE)]

host_version = ''
all_taken_back = False

try:
    with open(transcript_path, 'r', errors='replace') as f:
        for obj in entries(f):
            try:
                # Extract host version from early transcript entries (v12 — F8)
                if not host_version and 'version' in obj:
                    host_version = str(obj['version'])
                elif not host_version:
                    # Try nested locations
                    for key in ('metadata', 'session', 'info'):
                        if isinstance(obj.get(key), dict) and 'version' in obj[key]:
                            host_version = str(obj[key]['version'])
                            break

                msg_type = obj.get('type', '')
                all_taken_back = all_taken_back or msg_type == 'all-taken-back'

                typed = scrub(typed_text(obj))
                if typed:
                    waiting += 1
                    user_messages.append(' '.join(typed.split())[:1000])
                    active_at = obj.get('timestamp') or active_at

                stamp = obj.get('timestamp') or stamp
                result = obj.get('toolUseResult')
                if isinstance(result, dict):
                    task, change = result.get('task'), result.get('statusChange')
                    if isinstance(task, dict) and isinstance(task.get('subject'), str):
                        if tasks.get(str(task.get('id')), [None])[0] != task['subject']:   # numbers may start again
                            tasks[str(task.get('id'))] = [task['subject'], task.get('status') or 'pending', stamp]
                    elif isinstance(change, dict) and str(result.get('taskId')) in tasks:
                        tasks[str(result['taskId'])][1:] = [change.get('to'), stamp]

                for block in reply_blocks(obj):
                    active_at = obj.get('timestamp') or active_at
                    if block.get('type') == 'text' and block.get('text', '').strip():
                        text = block['text']
                        # Strip thinking blocks before processing
                        text = re.sub(r'<(?:antml:)?thinking>.*?</(?:antml:)?thinking>', '', text, flags=re.DOTALL).strip()
                        if not text:
                            continue
                        # Pattern matching on the assistant text (the first 4000 chars)
                        scan_text = clip(text, 4000)
                        assistant_messages.append(scan_text)
                        last_reply, waiting = text, 0

                        # Layer 0: Skip session summary recitations (v12.2)
                        if summary_filter(scan_text):
                            continue

                        for bucket, regex in BUCKETS:
                            bucket += [c for c, _, _ in extract_statements(scan_text, [(regex, '', 0)], limit=1)]

                    elif block.get('type') == 'tool_use':
                        tool_name = block.get('name', '')
                        tools_used.add(tool_name)
                        inp = block.get('input', {})
                        if tool_name in ('Edit', 'Write') and 'file_path' in inp:
                            files_modified.add(os.path.normpath(os.path.join(cwd, inp['file_path'])))   # Grok may name it relative
                        if tool_name in ('mcp__B12__memory_store', 'mcp__memory__memory_store', 'mcp__memory__store_memory'):
                            memory_stores += 1
                        elif tool_name in ('mcp__B12__memory_search', 'mcp__memory__memory_search', 'mcp__memory__retrieve_memory'):
                            memory_searches += 1

            except (KeyError, TypeError, AttributeError):
                continue
except Exception as e:
    import traceback
    sys.stderr.write(f"SessionEnd transcript parse error: {e}\n{traceback.format_exc()}\n")

# Nothing was said or done, or the host has a form of transcript that is not known here.
# The notes of the session before are worth more than empty ones.
if not (user_messages or assistant_messages or tools_used):
    if all_taken_back and is_usable_session_id(session_id):   # and so are its own notes, from a compaction or an earlier end
        drop_notes(os.path.dirname(summary_dir), [session_id])
    raise SystemExit

# ═══════════════════════════════════════════════════════════════
# v4 SCORING FILTER — quality gate for extracted items
# ═══════════════════════════════════════════════════════════════

def score_extraction(text, category):
    """Score how likely a text snippet is to be a genuine extraction."""
    score = 0
    text_lower = text.lower()

    if category == 'decision':
        if any(w in text_lower for w in ['instead of', 'over', 'rather than', 'because', 'tradeoff',
                                          'yerine', 'çünkü', 'sebebiyle', 'nedeniyle']):
            score += 2
        if any(w in text_lower for w in ['chose', 'decided', 'selected', 'opted',
                                          'karar', 'seçtik', 'tercih', 'gidelim']):
            score += 1

    elif category == 'error':
        has_problem = any(w in text_lower for w in ['error', 'bug', 'crash', 'fail', 'broke',
                                                     'hata', 'sorun', 'çöktü', 'bozuldu'])
        has_resolution = any(w in text_lower for w in ['fixed', 'resolved', 'solved', 'workaround', 'caused by', 'root cause',
                                                        'düzelttik', 'çözdük', 'giderdik', 'sebebi', 'nedeni'])
        if has_problem and has_resolution:
            score += 3
        elif has_resolution:
            score += 1  # "The root cause was X" stands on its own

    elif category == 'learning':
        if any(w in text_lower for w in ['turns out', 'gotcha', 'pitfall', 'caveat', 'important to note',
                                          'meğer', 'meğerse', 'anlaşılan', 'dikkat', 'önemli']):
            score += 2
        if any(w in text_lower for w in ['because', 'so that', 'çünkü', 'dolayı']):
            score += 1

    elif category == 'preference':
        if any(w in text_lower for w in ['always', 'never', 'prefer', 'convention',
                                          'her zaman', 'asla', 'hiçbir zaman', 'tercih']):
            score += 1
        if any(w in text_lower for w in ['user', '[user]', 'kullanıcı']):
            score += 2

    elif category == 'tool_pref':
        if any(w in text_lower for w in ['always', 'never', 'prefer', 'better', 'works better',
                                          'hep', 'asla', 'tercih', 'daha iyi']):
            score += 2
        if any(w in text_lower for w in ['because', 'instead of', 'over', 'çünkü', 'yerine']):
            score += 1

    elif category == 'arch':
        if any(w in text_lower for w in ['architecture', 'pattern', 'design', 'structure', 'layer',
                                          'mimari', 'tasarım', 'yapı', 'katman']):
            score += 1
        if any(w in text_lower for w in ['because', 'so that', 'enables', 'çünkü', 'sağlar']):
            score += 1

    elif category == 'workflow':
        if any(w in text_lower for w in ['first', 'then', 'before', 'after', 'step', 'pipeline',
                                          'önce', 'sonra', 'adım', 'sırasıyla']):
            score += 2

    elif category == 'file_conv':
        if any(w in text_lower for w in ['directory', 'folder', 'path', 'naming', 'convention',
                                          'dizin', 'klasör', 'dosya', 'isimlendirme']):
            score += 2

    elif category == 'infra':
        if re.search(r'(?:\d{1,3}\.){3}\d{1,3}', text):  # IP address
            score += 2
        if re.search(r'port\s+\d{2,5}', text_lower):
            score += 1
        if re.search(r'v?\d+\.\d+', text):
            score += 1
        if any(w in text_lower for w in ['trying', 'test', 'debug', 'attempt']):
            score -= 2

    elif category == 'content':
        if any(w in text_lower for w in ['approved', 'published', 'onaylandı', 'yayınlandı']):
            score += 2
        if any(w in text_lower for w in ['never', 'always', 'asla', 'her zaman']):
            score += 1

    # Penalty for very short text
    if len(text) < 40:
        score -= 1

    # Universal specificity bonus: concrete values are more useful
    if re.search(r'[/\\][\w.-]+\.\w+', text):  # file paths
        score += 1
    if re.search(r'v?\d+\.\d+', text):  # version numbers
        score += 1
    if re.search(r'(?:npm|pip|brew|cargo|go|docker|git|kubectl|yarn|bun)\s', text_lower):  # tool names
        score += 1

    return score

def latest(items, category, max_count=5):
    """What says enough, each once, the last ones in the order of the session: a later decision replaces an earlier one."""
    result = {}
    for item in reversed(items):
        if len(result) < max_count and score_extraction(item, category) >= 1:
            result.setdefault(item[:80], item)
    return list(result.values())[::-1]

decisions = latest(decisions, 'decision')
errors_fixes = latest(errors_fixes, 'error')
learnings = latest(learnings, 'learning')
preferences = latest(preferences, 'preference')
tool_prefs = latest(tool_prefs, 'tool_pref')
arch_decisions = latest(arch_decisions, 'arch')
workflows = latest(workflows, 'workflow')
file_conventions = latest(file_conventions, 'file_conv')
infra_items = latest(infra_items, 'infra')
content_items = latest(content_items, 'content')

# ═══════════════════════════════════════════════════════════════
# BUILD FULL SUMMARY
# ═══════════════════════════════════════════════════════════════

now = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
TIME_FORMAT = '%Y-%m-%d %H:%M:%S UTC'   # sorts as text
right_now = datetime.now(timezone.utc).strftime(TIME_FORMAT)
try:
    last_activity = datetime.fromisoformat(active_at.replace('Z', '+00:00')).astimezone(timezone.utc).strftime(TIME_FORMAT)
except (ValueError, TypeError, AttributeError, OverflowError):   # the host writes no times
    last_activity = right_now
lines = []
lines.append(f"# Session Summary: {project_name}")
lines.append(f"- **Date**: {now}")
lines.append(f"- **Last activity**: {last_activity}")
lines.append(f"- **Directory**: {cwd}")
lines.append(f"- **Setup**: {setup_context}")
lines.append(f"- **Session**: {session_id}")
lines.append(f"- **User messages**: {len(user_messages)}")
lines.append(f"- **Tools used**: {', '.join(sorted(tools_used)[:15]) if tools_used else 'none'}")
lines.append(f"- **Memory ops**: {memory_stores} stores, {memory_searches} searches")
lines.append(f"- **Scope tags**: proj:{project_name}, user:{setup_context}")
lines.append("")

# What was done (always populated if files were modified or tools used)
key_actions = []
if files_modified:
    key_actions.append(f"Modified {len(files_modified)} files")
if tools_used:
    key_tools = [t for t in sorted(tools_used) if t not in ('Read', 'Glob', 'Grep', 'LS')][:8]
    if key_tools:
        key_actions.append(f"Used: {', '.join(key_tools)}")
if memory_stores > 0:
    key_actions.append(f"Stored {memory_stores} memories")
if key_actions:
    lines.append("## What Was Done")
    for a in key_actions:
        lines.append(f"- {a}")
    lines.append("")

# Structured sections
if decisions:
    lines.append("## Decisions Made")
    for d in decisions:
        lines.append(f"- {d}")
    lines.append("")

if errors_fixes:
    lines.append("## Errors & Fixes")
    for e in errors_fixes:
        lines.append(f"- {e}")
    lines.append("")

if learnings:
    lines.append("## Key Learnings")
    for l in learnings:
        lines.append(f"- {l}")
    lines.append("")

if preferences:
    lines.append("## User Preferences Observed")
    for p in preferences:
        lines.append(f"- {p}")
    lines.append("")

if tool_prefs:
    lines.append("## Tool Preferences")
    for t in tool_prefs:
        lines.append(f"- {t}")
    lines.append("")

if arch_decisions:
    lines.append("## Architecture Decisions")
    for a in arch_decisions:
        lines.append(f"- {a}")
    lines.append("")

if workflows:
    lines.append("## Workflow Patterns")
    for w in workflows:
        lines.append(f"- {w}")
    lines.append("")

if file_conventions:
    lines.append("## File Conventions")
    for fc in file_conventions:
        lines.append(f"- {fc}")
    lines.append("")

if infra_items:
    lines.append("## Infrastructure")
    for ii in infra_items:
        lines.append(f"- {ii}")
    lines.append("")

if content_items:
    lines.append("## Content Decisions")
    for ci in content_items:
        lines.append(f"- {ci}")
    lines.append("")

# User requests (first 8, deduplicated)
if user_messages:
    lines.append("## What the user asked")
    seen = set()
    count = 0
    for msg in user_messages:
        short = msg[:150].strip()
        if short and short not in seen and count < 8:
            lines.append(f"- {short}")
            seen.add(short)
            count += 1
    lines.append("")

# Files modified
if files_modified:
    lines.append("## Files modified")
    for f in sorted(files_modified)[:20]:
        lines.append(f"- {f}")
    lines.append("")

summary_text = '\n'.join(lines)

# ═══════════════════════════════════════════════════════════════
# EXECUTIVE SUMMARY — compact 5-line version for next session
# ═══════════════════════════════════════════════════════════════

exec_lines = []
exec_lines.append(f"[{now}] {project_name} ({setup_context})")

# What user asked (first 2)
if user_messages:
    for msg in user_messages[:2]:
        exec_lines.append(f"  Asked: {msg[:100]}")

# Key outcomes
if decisions:
    exec_lines.append(f"  Decision: {decisions[0]}")
if errors_fixes:
    exec_lines.append(f"  Fixed: {errors_fixes[0]}")
if learnings:
    exec_lines.append(f"  Learned: {learnings[0]}")

# Files (count only)
if files_modified:
    exec_lines.append(f"  Modified {len(files_modified)} files")

executive_summary = '\n'.join(exec_lines[:6])

# ═══════════════════════════════════════════════════════════════
# SPRINT HANDOFF — compact state for next session (v12)
# ═══════════════════════════════════════════════════════════════

handoff_lines = []
handoff_lines.append(f"## Sprint Handoff: {project_name}")
handoff_lines.append(f"**Date**: {now}")

asked = last_requests(user_messages, waiting, (400, 160, 160))
if asked:
    handoff_lines.append("**Asked last**:")
    handoff_lines += [f"  - {m}" for m in reversed(asked)]

# The last reply says how things stand. What an earlier one planned may be done by now.
last_reply = scrub(last_reply)
stand = opening(last_reply)
if stand:
    handoff_lines.append(f"**Last reply** (its opening): {stand}")

def days_before_the_end(when):
    try:
        return (datetime.fromisoformat(stamp.replace('Z', '+00:00')) - datetime.fromisoformat(when.replace('Z', '+00:00'))).days
    except (ValueError, TypeError, AttributeError):   # no time, or one in another form
        return 0

# Open work: what the last reply names as open, and the open entries of the task list, the latest first.
# A long session keeps entries nobody has touched for weeks; those tell nothing about its end.
pending = open_work(last_reply) + [
    shorten(scrub(subject), 160) for subject, state, when in sorted(tasks.values(), key=lambda t: str(t[2]), reverse=True)
    if state in ('pending', 'in_progress') and days_before_the_end(when) < 21]
if pending:
    handoff_lines.append(f"**Pending**{f' (6 of {len(pending)})' if len(pending) > 6 else ''}:")
    handoff_lines += [f"  - {p}" for p in pending[:6]]

question = closing_question(last_reply)
if question:
    handoff_lines.append(f"**Question to the user**: {shorten(question, 300)}")

# Active files (last 5 modified)
if files_modified:
    active = sorted(files_modified)[-5:]
    handoff_lines.append(f"**Active files**: {', '.join(os.path.basename(f) for f in active)}")

handoff_text = '\n'.join(handoff_lines)

# Scrub secrets from the on-disk summary artifacts before writing them. These
# .md files (latest / global / exec / handoff / rolling history) live under
# ~/.B12 and may be backed up or synced, so a pasted secret must be redacted
# here too — the DB write is scrubbed separately in the embed step.
# (scripts/ is already on sys.path above for the shared_patterns import.)
summary_text = scrub(summary_text)
executive_summary = scrub(executive_summary)
handoff_text = scrub(handoff_text)

# ═══════════════════════════════════════════════════════════════
# WRITE OUTPUT FILES
# ═══════════════════════════════════════════════════════════════
if session_forgotten(session_id):   # while the transcript was read
    raise SystemExit

def write(folder, name, text):
    with open(os.path.join(folder, name), 'w') as f:
        f.write(text)

# For the store, first of all: nothing that goes wrong with the shared notes may keep it from there.
try:
    write(*os.path.split(own_summary), summary_text)
except OSError as e:
    sys.stderr.write(f"SessionEnd: no summary for the memory store: {e}\n")

lock = notes_lock(os.path.dirname(summary_dir))   # one session at a time, until this process ends
if session_forgotten(session_id):   # while it waited; the store refuses its summary by itself
    raise SystemExit

def is_the_latest(name):
    """No note stands there of another conversation that went on longer. The last session to end is not always it."""
    path = os.path.join(summary_dir, name)
    try:
        with open(path, errors='replace') as f:
            head = f.read(4000)
        other = re.search(r'^- \*\*Last activity\*\*: (.+)$', head, re.MULTILINE)   # notes of OpenCode have none
        other = other[1] if other else datetime.fromtimestamp(os.path.getmtime(path), timezone.utc).strftime(TIME_FORMAT)
    except OSError:
        return True
    same = is_usable_session_id(session_id) and f"- **Session**: {session_id}\n" in head
    return same or other <= last_activity or other > right_now   # the clock was wrong then

# Full project-specific summary, the compact one for fast SessionStart loading, and the Sprint handoff (v12)
if is_the_latest(f"{project_name}-latest.md"):
    write(summary_dir, f"{project_name}-latest.md", summary_text)
    write(summary_dir, f"{project_name}-exec.md", executive_summary)
    write(summary_dir, f"{project_name}-handoff.md", handoff_text)

# The most recent session of any project
if is_the_latest("global-latest.md"):
    write(summary_dir, "global-latest.md", summary_text)
    write(summary_dir, "global-exec.md", executive_summary)

# Host version state file (v12 — F8)
if host_version:
    b12_base = os.environ.get('B12_DATA_DIR', os.path.expanduser('~/.B12'))
    state_dir = os.path.join(b12_base, 'memory-state')
    os.makedirs(state_dir, exist_ok=True)
    with open(os.path.join(state_dir, 'host-version.txt'), 'w') as f:
        f.write(host_version)

# Append to rolling history (last 5 sessions)
history_file = os.path.join(summary_dir, f"{project_name}-history.md")
separator = "\n\n<!-- SESSION_BREAK -->\n\n"

existing = ""
if os.path.exists(history_file):
    with open(history_file, 'r', errors='replace') as f:
        existing = f.read()

# Support both old (---) and new separators for backwards compat
if "<!-- SESSION_BREAK -->" in existing:
    sessions = existing.split("<!-- SESSION_BREAK -->")
else:
    sessions = existing.split("---")
sessions = [s.strip() for s in sessions if s.strip()]
if is_usable_session_id(session_id):   # it may have ended before, and gone on
    sessions = [s for s in sessions if f"- **Session**: {session_id}\n" not in s]
write(summary_dir, f"{project_name}-history.md", separator.join([*sessions[-4:], summary_text]))
PYEOF
fi

# ═══════════════════════════════════════════════════════════════
# STORE SESSION SUMMARY TO MCP MEMORY (v5 addition)
# Uses venv Python with SentenceTransformer + sqlite-vec
# Only stores sessions with meaningful content (decisions/errors/learnings)
# ═══════════════════════════════════════════════════════════════

VENV_PYTHON="$HOME/.local/b12-venv/bin/python3"

if [ -s "$OWN_SUMMARY" ] && [ -x "$VENV_PYTHON" ]; then
  # Clean up what earlier sessions left behind when their background work was cut off. Their summaries are stored below.
  find "$LOG_DIR" \( -name "embed-*.py" -mmin +30 -o -name "summary-*.md" -mtime +14 \) -delete 2>/dev/null

  # Write embed script to LOG_DIR (not /tmp/ — system cleanup could race)
  # Avoids 9.4s blocking (import: 4.9s + model load: 4.5s + encode: 0.01s)
  EMBED_SCRIPT="$LOG_DIR/embed-$$-${SESSION_ID}.py"
  cat > "$EMBED_SCRIPT" << 'MEMPYEOF'
import sys, os, json, hashlib, sqlite3, warnings, socket as _sock, base64
warnings.filterwarnings('ignore')
os.environ['TOKENIZERS_PARALLELISM'] = 'false'

summary_file = sys.argv[1]
with open(summary_file, 'r', errors='replace') as f:
    content = f.read().strip()

# Its head names what it belongs to; it can be the summary of another session, which could not be stored then
import re as _re
def _head(line, default):
    found = _re.search(rf'^{line}(.+)$', content, _re.MULTILINE)
    return found[1].strip() if found else default
project_name = _head('# Session Summary: ', 'unknown')
setup_context = _head(r'- \*\*Setup\*\*: ', 'personal')
session_id = _head(r'- \*\*Session\*\*: ', '')

# PII / secret scrub before hash+embed+insert (parity with write_time_merge & codex).
# Honors B12_DISABLE_PII_SCRUB=1 (handled inside scrub()).
_hook_dir = os.environ.get('B12_HOOK_DIR', os.path.expanduser('~/.B12/hooks'))
sys.path.insert(0, os.path.join(_hook_dir, 'scripts'))
try:
    from shared_patterns import is_usable_session_id, session_forgotten, statement_is_known, without_label
except ImportError:
    # Identity validation is mandatory for canonical SessionEnd summaries.
    # Keep the on-disk summary, but fail closed before embedding or DB writes.
    sys.exit(0)
if not is_usable_session_id(session_id):
    sys.exit(0)
try:
    from b12_pii_scrubber import scrub as _pii_scrub
    content = _pii_scrub(content)
except ImportError:
    pass

# Skip trivial sessions (too short or no insights)
if len(content) < 100:
    sys.exit(0)

# Store any non-trivial session (removed strict has_insights gate)
# Sessions with structured sections get higher importance
INSIGHT_SECTIONS = ['## Decisions Made', '## Errors & Fixes', '## Key Learnings',
                    '## User Preferences Observed', '## What Was Done',
                    '## Tool Preferences', '## Architecture Decisions',
                    '## Workflow Patterns', '## File Conventions']
has_insights = any(s in content for s in INSIGHT_SECTIONS)

content_hash = hashlib.sha256(content.strip().lower().encode('utf-8')).hexdigest()
import sys as _sys
_home = os.path.expanduser("~")
if _sys.platform == "darwin":
    DB_PATH = os.path.join(_home, "Library", "Application Support", "mcp-memory", "sqlite_vec.db")
elif _sys.platform == "win32":
    DB_PATH = os.path.join(_home, "AppData", "Local", "mcp-memory", "sqlite_vec.db")
else:
    DB_PATH = os.path.join(_home, ".local", "share", "mcp-memory", "sqlite_vec.db")
if not os.path.exists(DB_PATH):
    sys.exit(0)

# ─── Daemon-first embedding (Phase 1) ────────────────────────
# Try embedding daemon before loading SentenceTransformer (~4.5s savings)
_uid = os.getuid() if hasattr(os, 'getuid') else os.getpid()
# Hardcode /tmp/ — macOS TMPDIR varies per session
_DAEMON_SOCK = os.path.join(os.environ.get("B12_EMBED_RUNTIME_DIR", "/tmp"), f"b12-embed-{_uid}.sock")
_DAEMON_PID = os.path.join(os.environ.get("B12_EMBED_RUNTIME_DIR", "/tmp"), f"b12-embed-{_uid}.pid")
_USE_DAEMON = False

if os.path.exists(_DAEMON_SOCK) and os.path.exists(_DAEMON_PID):
    try:
        _pid = int(open(_DAEMON_PID).read().strip())
        os.kill(_pid, 0)  # Check if process is alive
        _USE_DAEMON = True
    except (ValueError, ProcessLookupError, PermissionError, FileNotFoundError):
        pass

def _daemon_encode(texts):
    """Encode texts via daemon socket, return list of float32 bytes or None."""
    try:
        s = _sock.socket(_sock.AF_UNIX, _sock.SOCK_STREAM)
        s.settimeout(15)  # generous timeout for batch encoding
        s.connect(_DAEMON_SOCK)
        req = json.dumps({'op': 'encode_batch', 'texts': texts}) + '\n'
        s.sendall(req.encode())
        data = b''
        while True:
            chunk = s.recv(1048576)  # 1MB buffer
            if not chunk:
                break
            data += chunk
            if b'\n' in data:
                break
        s.close()
        resp = json.loads(data.decode().strip())
        if resp.get('ok'):
            return [base64.b64decode(e) for e in resp['embeddings']]
    except Exception:
        pass
    return None

# Embedding helper: daemon-first with model fallback
_model = [None]  # Lazy-loaded

def encode_texts(texts):
    """Return list of float32 bytes for each text."""
    import numpy as np
    if _USE_DAEMON:
        result = _daemon_encode(texts)
        if result:
            return result
    # Cold fallback: load model locally
    if _model[0] is None:
        from sentence_transformers import SentenceTransformer
        model_name = os.environ.get('MCP_EMBEDDING_MODEL', 'BAAI/bge-m3')
        _model[0] = SentenceTransformer(model_name, device='cpu')
    embeddings = _model[0].encode(texts, convert_to_numpy=True)
    return [emb.astype(np.float32).tobytes() for emb in embeddings]

def store():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    try:
        store_with(conn)
    finally:
        conn.close()   # a try that failed in the middle would keep its lock, and nobody could store anything any more

def store_with(conn):
    """Can be repeated: each step finds what an earlier try has stored. No step asks the model while it holds the store."""
    import sqlite_vec
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.enable_load_extension(False)

    from datetime import datetime, timezone, timedelta
    import numpy as np

    embedding_bytes = encode_texts([content])[0]

    now = datetime.fromtimestamp(os.path.getmtime(summary_file), timezone.utc)   # when the session ended
    tags = f"proj:{project_name},user:{setup_context},session-summary,{now.strftime('%Y-%m')}"

    # Importance scoring based on content richness
    importance = 1.0
    for section in INSIGHT_SECTIONS:
        if section in content:
            importance += 0.25
    importance = min(importance, 2.0)

    # Phase-2 secret cap: a credential-bearing summary is held at baseline (content
    # is PII-scrubbed above, so is_secret sees the [REDACTED:...] marker). The
    # richness-based level (1.0-2.0) is the summary's DELIBERATE, context-assigned
    # importance, so it is preserved for non-secret summaries — finalize_importance's
    # content heuristic / type floor are intentionally NOT applied here: they would
    # override the context level. Same lesson as PreCompact.
    try:
        import b12_importance as _b12imp
        if _b12imp.is_secret(content):
            importance = _b12imp.IMPORTANCE_BASELINE
    except Exception:
        pass  # keep the richness score if the scorer is unavailable

    metadata = json.dumps({
        "project": project_name,
        "setup": setup_context,
        "scope": "project",
        "type": "session-summary",
        "session_id": session_id,
        "ended_at": now.timestamp(),
        "importance_score": importance,
        "extraction_method": "regex_v2"
    })

    from write_time_merge import merge_or_insert, upsert_session_summary
    # An end of this session that came later may have been faster, or this is what an earlier one has left. It keeps the store's newer summary.
    conn.execute("BEGIN IMMEDIATE")   # nobody comes in between the question and the answer
    # One that was deleted since counts too. Older versions did not write when the session ended.
    if not conn.execute("SELECT 1 FROM memories WHERE memory_type = 'session_summary' AND json_valid(metadata) AND json_extract(metadata, '$.session_id') = ?"
                        " AND COALESCE(json_extract(metadata, '$.ended_at'), updated_at) > ?", (session_id, now.timestamp())).fetchone():
        row_id = upsert_session_summary(
            conn,
            session_id=session_id,
            content=content,
            tags=tags,
            metadata=metadata,
            embedding_bytes=embedding_bytes,
            now=now,
        )
        content_hash = conn.execute(
            "SELECT content_hash FROM memories WHERE id = ?", (row_id,)
        ).fetchone()[0]

        # Link to previous session summary for this project (temporal chain)
        prev = conn.execute("""
            SELECT content_hash FROM memories
            WHERE memory_type = 'session_summary'
              AND tags LIKE ?
              AND content_hash != ?
            ORDER BY COALESCE(updated_at, created_at) DESC LIMIT 1
        """, (f'%proj:{project_name}%', content_hash)).fetchone()

        if prev:
            conn.execute("""
                INSERT OR IGNORE INTO memory_graph
                (source_hash, target_hash, similarity, connection_types, metadata, created_at, relationship_type)
                VALUES (?, ?, 0.5, '["temporal","session_sequence"]', ?, ?, 'follows')
            """, (content_hash, prev[0], json.dumps({"project": project_name}), now.timestamp()))
    conn.commit()

    # ─── Micro-memory extraction (v5.2) ──────────────────────
    # Store individual decisions/errors/learnings as separate searchable memories. "What Was Done" only counts
    # tools and files, so it stays in the summary.
    MICRO_SECTIONS = {
        '## Decisions Made': ('decision', 1.5),
        '## Decisions': ('decision', 1.5),
        '## Errors & Fixes': ('error_fix', 1.5),
        '## Problems Fixed': ('error_fix', 1.5),
        '## Bugs Fixed': ('error_fix', 1.5),
        '## Key Learnings': ('learning', 1.0),
        '## Learned': ('learning', 1.0),
        '## Takeaways': ('learning', 1.0),
        '## Tool Preferences': ('general', 1.2),
        '## Architecture Decisions': ('general', 1.3),
        '## Workflow Patterns': ('general', 1.1),
        '## File Conventions': ('general', 1.1),
        '## Infrastructure': ('infra', 1.5),
        '## Content Decisions': ('content_decision', 1.3),
    }
    micro_texts = []
    micro_meta = []
    taken = set()   # a sentence can tell of a decision and of an error at once, and it stands in both sections then

    for section_hdr, (mem_type, imp) in MICRO_SECTIONS.items():
        if section_hdr not in content:
            continue
        # Extract bullets from section
        match = _re.search(
            rf'^{_re.escape(section_hdr)}\n(.*?)(?=\n## |\Z)',
            content, _re.MULTILINE | _re.DOTALL
        )
        if not match:
            continue
        raw_bullets = match.group(1).strip().split('\n')
        bullets = []
        for b in raw_bullets:
            b = b.strip()
            if not b.startswith('- '):
                continue
            # Strip markdown bold prefix: "- **label**: text" → "label: text"
            clean = _re.sub(r'^\*\*(.+?)\*\*:\s*', r'\1: ', b.lstrip('- '))
            if not clean:
                clean = b.lstrip('- ')
            if len(clean) > 15:
                bullets.append(clean)

        # Quality filter: reject conversation fragments, keep actionable knowledge
        def is_actionable(text):
            tl = text.lower().strip()
            # Skip conversation fragments and formatting
            SKIP = ['tamam', 'ok,', 'evet', 'hayır', 'anladım', 'güzel', 'merhaba',
                    'hey ', 'hi ', 'şimdi', 'peki', 'hadi', '`★', '─────',
                    'tüm ', 'bekliyoruz', 'haklısın', 'seni duyuyorum']
            if any(tl.startswith(s.lower()) for s in SKIP):
                return False
            if tl.startswith('|') or tl.startswith('#'):
                return False
            # Minimum word count — very short items are usually noise
            if len(tl.split()) < 5:
                return False
            # Require technical/actionable signals
            # Removed overly generic: 'used', 'stored', 'created', 'modified',
            # 'deleted', 'added', 'removed', 'updated'
            SIGNALS = ['file', 'error', 'bug', 'fix', 'api', 'config', 'hook',
                       'script', 'sql', 'python', 'bash', 'git', 'docker',
                       '.py', '.sh', '.json', '.md', 'command', 'function',
                       'import', 'install', 'deploy', 'test', 'memory', 'tag',
                       'embed', 'query', 'switched', 'decided', 'chose',
                       'configured', 'migrat', 'resolved',
                       'ip', 'port', 'ssh', 'version', 'server', 'host',
                       'blog', 'article', 'publish', 'editorial', 'content',
                       'correction', 'actually', 'infrastructure']
            return any(sig in tl for sig in SIGNALS)

        prefix_map = {'decision': 'Decision', 'error_fix': 'Error Fix',
                      'learning': 'Learning',
                      'infra': 'Infrastructure', 'content_decision': 'Content Decision',
                      'general': section_hdr.lstrip('# ')}
        for bullet in bullets[:5]:
            sentence = without_label(bullet).lower()
            if sentence in taken or not is_actionable(bullet) or statement_is_known(conn, bullet, project_name):   # other hooks pick up the same ones
                continue
            taken.add(sentence)
            prefixed = f"[{prefix_map.get(mem_type, mem_type)}] {bullet}"
            micro_texts.append(prefixed)
            micro_meta.append((mem_type, imp, section_hdr))
    conn.commit()   # statement_is_known may have written a tag

    if micro_texts:
        micro_emb_bytes = encode_texts(micro_texts)
        for i, text in enumerate(micro_texts):
            mem_type, imp, _section_hdr = micro_meta[i]
            m_hash = hashlib.sha256(text.strip().lower().encode('utf-8')).hexdigest()
            m_tags = f"proj:{project_name},user:{setup_context},{mem_type},{now.strftime('%Y-%m')}"
            m_metadata = json.dumps({
                "project": project_name, "setup": setup_context,
                "scope": "project", "type": mem_type,
                "session_id": session_id, "source_session": session_id[:12],
                "importance_score": imp,
                "extraction_method": "regex_v2", "whole": True,
                "extraction_patterns": [_section_hdr.lstrip('# ')]
            })
            m_emb = micro_emb_bytes[i]

            result = merge_or_insert(
                conn, content=text, content_hash=m_hash,
                tags=m_tags, memory_type=mem_type,
                metadata=m_metadata, embedding_bytes=m_emb, now=now,
                db_path=DB_PATH
            )
            # Log contradictions as graph edges (Phase 2)
            for c in result.contradictions or ():
                conn.execute("""
                    INSERT OR REPLACE INTO memory_graph
                    (source_hash, target_hash, similarity, connection_types,
                     metadata, created_at, relationship_type)
                    VALUES (?, ?, ?, '["nli","store_time"]', ?, ?, 'contradicts')
                """, (m_hash, c['hash'], c['score'],
                      json.dumps({"detected_by": "session_end_nli",
                                  "snippet": c.get('snippet', '')[:60]}),
                      now.timestamp()))
            conn.commit()

    # (Identity-correction cascade removed 2026-06: it was dead code — `user_messages`
    # was never defined in this embed script, so the whole block raised NameError into
    # the swallowing `except` and never ran. Its destructive content-rewrite (regex over
    # user messages → string-replace across existing memories) was untested in practice
    # and risked false-positive corruption, so it was deleted rather than revived. A
    # properly designed + tested version can be reintroduced if the feature is wanted.)

    # ─── Progress memory TTL: expire progress entries after 14 days ───
    # Counted from the first end of a session after one was stored; the next ends do not put it off.
    try:
        _ttl_cutoff = (datetime.now(timezone.utc) + timedelta(days=14)).isoformat()
        conn.execute("""
            UPDATE memories SET valid_until = ?
            WHERE memory_type = 'progress'
              AND valid_until IS NULL
              AND deleted_at IS NULL
              AND tags LIKE ?
        """, (_ttl_cutoff, f'%proj:{project_name}%'))
    except Exception:
        pass  # Non-critical

    # SessionEnd is a writer, not a retention executor. Identity-aware retention
    # requires a fresh audit, a reviewed plan, and a verified backup; applying a
    # rank-only cap here can hide recent, ambiguous, or intentionally-unbound rows.
    # Keep retention audit-only in this lifecycle path.

    conn.commit()

# Several sessions can end together, or another program holds the store: about five minutes of tries, each of which waits
# ten seconds by itself. When the file is gone, a later end of this session has stored a newer summary.
import time
tries = 20
while os.path.exists(summary_file) and not session_forgotten(session_id):
    try:
        store()
        break
    except Exception as e:
        if session_forgotten(session_id):   # meanwhile, and so the store refused it
            break
        tries -= 1
        # An IntegrityError: another end of the session has stored the same sentence between a question and its answer.
        if not (tries and (isinstance(e, sqlite3.IntegrityError) or isinstance(e, sqlite3.OperationalError) and 'locked' in str(e))):
            import traceback
            log_dir = os.path.join(os.environ.get('B12_DATA_DIR', os.path.expanduser('~/.B12')), 'memory-logs')
            os.makedirs(log_dir, exist_ok=True)
            with open(os.path.join(log_dir, "memory-errors.log"), 'a') as ef:
                ef.write(f"[{__import__('datetime').datetime.now().isoformat()}] SessionEnd embed error: {e}\n")
                ef.write(traceback.format_exc() + "\n")
            sys.exit(1)
    time.sleep(5)

MEMPYEOF
  # In the background. A summary goes when it is stored, and with it any older one of this session. One that could not be
  # stored, because the store was busy for minutes or the computer was switched off, is stored at the end of another session.
  (
    store_what_waits
    "$VENV_PYTHON" "$EMBED_SCRIPT" "$OWN_SUMMARY" && find "$LOG_DIR" -name "summary-*-$SESSION_ID.md" ! -newer "$OWN_SUMMARY" -delete
    find "$LOG_DIR" -name "summary-*.md" -mmin +30 | head -5 | while IFS= read -r _left; do
      "$VENV_PYTHON" "$EMBED_SCRIPT" "$_left" </dev/null && rm -f "$_left"
    done
    rm -f "$EMBED_SCRIPT"
    # Daemon stays alive for concurrent sessions — relies on IDLE_TIMEOUT (2h)
  ) </dev/null > /dev/null 2>&1 &
  disown 2>/dev/null
else
  rm -f "$OWN_SUMMARY"
  store_what_waits </dev/null >/dev/null 2>&1 &
  disown 2>/dev/null
fi

# ── LLM extraction (background, opt-in) ─────────────────────────────
# Default-off: gated on B12_LLM_PROVIDER != "none". When opted in,
# extractor runs detached with its own timeout — the hook is already
# exit-0 by the time the LLM call returns. See
# the LLM-extraction design notes "Why SessionEnd only".
_llm_extraction_started=false
if [ "${B12_LLM_PROVIDER:-none}" != "none" ] && [ -f "$TRANSCRIPT_PATH" ]; then
  _B12_HOOK_DIR="${B12_HOOK_DIR:-$HOME/.B12/hooks}"
  LLM_EXTRACTOR="$_B12_HOOK_DIR/scripts/b12_llm_extractor.py"
  if [ -f "$LLM_EXTRACTOR" ] && [ -x "$VENV_PYTHON" ]; then
    (
      "$VENV_PYTHON" "$LLM_EXTRACTOR" \
        --transcript "$TRANSCRIPT_PATH" \
        --session "$SESSION_ID" \
        --project "$PROJECT_NAME" \
        --setup "$SETUP_CONTEXT" \
        --event session_end \
        >> "$LOG_DIR/llm-extraction.log" 2>&1 || true
      cleanup_antigravity_transcript
    ) </dev/null >/dev/null 2>&1 &
    _llm_extraction_started=true
    disown 2>/dev/null
  fi
fi
if [ "$CLEANUP_TRANSCRIPT" = "true" ] && [ "$_llm_extraction_started" != "true" ]; then
  cleanup_antigravity_transcript
fi

# Log session end
echo "{\"session\":\"$SESSION_ID\",\"project\":\"$PROJECT_NAME\",\"setup\":\"$SETUP_CONTEXT\",\"reason\":\"$REASON\",\"time\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}" >> "$LOG_DIR/sessions.jsonl"
b12_take_back "$SESSION_ID" "$LOG_DIR/sessions.jsonl"

# Keep log reasonable
if [ -f "$LOG_DIR/sessions.jsonl" ]; then
  LINE_COUNT=$(wc -l < "$LOG_DIR/sessions.jsonl")
  if [ "$LINE_COUNT" -gt 1000 ]; then
    tail -500 "$LOG_DIR/sessions.jsonl" > "$LOG_DIR/sessions.jsonl.tmp"
    mv "$LOG_DIR/sessions.jsonl.tmp" "$LOG_DIR/sessions.jsonl"
  fi
fi

exit 0
