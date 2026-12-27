#!/bin/bash
# B12 Memory System — SubagentStart Hook (v2)
# Shows a subagent the memories that belong to its task, before its first turn.
# What it finds is stored when it ends (memory-subagent-stop.sh).
#
# Fires on: SubagentStart (general-purpose, Explore, Plan, custom agents).
# Output: hookSpecificOutput.additionalContext with at most three memories, or
#         {} when the task is not known, when no memory belongs to it, or when
#         the embed daemon does not answer.
# Budget: <2.5s

set -o pipefail 2>/dev/null || true

_B12_HOOK_DIR="${B12_HOOK_DIR:-$HOME/.B12/hooks}"
# shellcheck disable=SC1091
. "$_B12_HOOK_DIR/_b12_common.sh" 2>/dev/null || true

( sleep 5 && kill -TERM $$ 2>/dev/null ) </dev/null >/dev/null 2>&1 &
_WATCHDOG=$!
trap "kill $_WATCHDOG 2>/dev/null; wait $_WATCHDOG 2>/dev/null" EXIT

INPUT=$(cat)
AGENT_TYPE=$(printf '%s' "$INPUT" | jq -r '.agent_type // ""' 2>/dev/null)
AGENT_ID=$(printf '%s' "$INPUT" | jq -r '.agent_id // ""' 2>/dev/null)
TRANSCRIPT=$(printf '%s' "$INPUT" | jq -r '.transcript_path // ""' 2>/dev/null)
SESSION_ID=$(printf '%s' "$INPUT" | jq -r '.session_id // ""' 2>/dev/null)
CWD=$(printf '%s' "$INPUT" | jq -r '.cwd // ""' 2>/dev/null)

# The payload does not tell the task, the transcript of the parent does. Claude Code notes there what it has started, with
# the id of the agent and its task, a moment after this hook begins. The memories of another task would only mislead, so
# nothing is shown when the task cannot be found, as for the agents of a workflow or of another agent.
TASK=""
if [ -r "$TRANSCRIPT" ] && [ "$AGENT_TYPE" != "workflow-subagent" ]; then
  TASK=$(python3 - "$TRANSCRIPT" "$AGENT_ID" "$AGENT_TYPE" "${B12_DATA_DIR:-$HOME/.B12}/state/session-agents-${SESSION_ID:0:12}.txt" 2>/dev/null << 'PYEOF'
import json, os, sys, time
transcript, agent, kind, calls_used = sys.argv[1:5]

def entries(only=""):
    """The last lines of the transcript. A screenshot takes some 300 KB, and the first and the last line can be cut."""
    with open(transcript, "rb") as f:
        f.seek(max(0, os.path.getsize(transcript) - 3_000_000))
        text = f.read().decode("utf-8", "replace")
    for line in text.split("\n") if only in text else ():
        try:
            entry = json.loads(line) if only in line else None
        except ValueError:
            continue
        if isinstance(entry, dict):
            yield entry

def task(given):
    return "\n".join(text for text in (given.get("description"), given.get("prompt")) if isinstance(text, str))

until = time.time() + 0.5
while agent and time.time() < until:
    for entry in entries(only=agent):
        note = entry.get("toolUseResult")
        if isinstance(note, dict) and note.get("agentId") == agent:
            print(task(note))
            sys.exit()
    time.sleep(0.05)

# A session that waits for its agent has no such note, only the call. Of two calls for one type nobody can tell which it is.
calls, answered = {}, set()
for entry in entries():
    content = entry["message"].get("content") if isinstance(entry.get("message"), dict) else None
    for block in content if isinstance(content, list) else ():
        if isinstance(block, dict) and block.get("type") == "tool_result":
            answered.add(block.get("tool_use_id"))
        elif isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") in ("Agent", "Task"):
            calls[block.get("id")] = block.get("input")
waiting = [call for call, given in calls.items() if call not in answered and isinstance(given, dict) and (given.get("subagent_type") or kind) == kind]
# The call stays open while its agent works, and an agent that this one starts has no call there, so each counts once.
if len(waiting) == 1:
    os.makedirs(os.path.dirname(calls_used), exist_ok=True)
    with open(calls_used, "a+") as f:
        f.seek(0)
        if waiting[0] not in f.read().split():
            f.write(f"{waiting[0]}\n")
            print(task(calls[waiting[0]]))
PYEOF
)
fi
SOCK="${B12_EMBED_RUNTIME_DIR:-/tmp}/b12-embed-$(id -u 2>/dev/null || echo $$).sock"
if [ -z "$TASK" ] || [ ! -S "$SOCK" ]; then
  echo '{}'
  exit 0
fi

# The same question as for a prompt (scripts/prompt_recall.py): it answers with nothing when nothing belongs to the task.
jq -nc --arg db "$(b12_resolve_db_path)" --arg proj "$(basename "$CWD")" --arg task "$TASK" \
    '{op: "prompt_recall", prompt: $task, db_path: $db, project: $proj, limit: 3}' \
  | nc -w2 -U "$SOCK" 2>/dev/null \
  | jq -c 'if (.results // []) == [] then {} else {hookSpecificOutput: {hookEventName: "SubagentStart", additionalContext:
      ("B12 memories for this task:\n" + (.results | map("- [\(.type)|\(.date // "?")] \(.text)") | join("\n")))}} end' 2>/dev/null \
  | grep . || echo '{}'
