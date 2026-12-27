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
CWD=$(printf '%s' "$INPUT" | jq -r '.cwd // ""' 2>/dev/null)

# The payload does not tell the task, the transcript of the parent does. Claude Code notes there what it has started, with
# the id of the agent and its task, a moment after this hook begins. The memories of another task would only mislead, so
# nothing is shown when the task cannot be found, as for the agents of a workflow or of another agent.
TASK=""
_noted() { tail -n 200 "$TRANSCRIPT" 2>/dev/null | jq -Rnr --arg id "$AGENT_ID" --arg type "$AGENT_TYPE" "$1" 2>/dev/null; }   # a line can be half written
if [ -r "$TRANSCRIPT" ] && [ "$AGENT_TYPE" != "workflow-subagent" ]; then
  for _ in 1 2 3 4 5 6; do
    TASK=$(_noted 'first(inputs | fromjson? | objects | .toolUseResult | objects | select($id != "" and .agentId == $id))
      | [.description, .prompt] | map(strings) | join("\n")')
    [ -z "$TASK" ] || break
    sleep 0.1
  done
  # A session that waits for its agent has no such note, only the call. Of two calls for one type nobody can tell which it is.
  [ -n "$TASK" ] || TASK=$(_noted '
    [inputs | fromjson? | objects | .message | objects | .content | arrays | .[] | objects]
    | (map(select(.type == "tool_result") | {(.tool_use_id // ""): true}) | add // {}) as $answered
    | map(select(.type == "tool_use" and (.name == "Agent" or .name == "Task") and ($answered[.id // ""] | not))) | unique_by(.id)
    | map(.input | objects | select((.subagent_type // $type) == $type))
    | if length == 1 then .[0] | [.description, .prompt] | map(strings) | join("\n") else "" end')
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
