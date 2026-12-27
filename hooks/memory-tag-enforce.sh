#!/bin/bash
# B12 Memory System - PreToolUse Tag Enforcement Hook (v1)
# Ensures every memory_store call has proper scope tags (proj:*, user:*)
# If missing, auto-injects based on CWD and setup detection
#
# Fires on: mcp__B12__memory_store (PreToolUse)
# Output: updatedInput with the tags in metadata, or silent allow if compliant

set -o pipefail 2>/dev/null || true

# ── Self-timeout watchdog ─────────────────────────────────────
( sleep 5 && kill -TERM $$ 2>/dev/null ) </dev/null >/dev/null 2>&1 &
_WATCHDOG=$!
trap "kill $_WATCHDOG 2>/dev/null; wait $_WATCHDOG 2>/dev/null" EXIT

INPUT=$(cat)
CWD=$(echo "$INPUT" | jq -r '.cwd // ""')

# Central data directory
case "${B12_DATA_DIR:-}" in "~" | "~/"*) export B12_DATA_DIR="$HOME${B12_DATA_DIR#"~"}" ;; esac   # as in _b12_common.sh
B12_BASE="${B12_DATA_DIR:-$HOME/.B12}"

PROJECT_NAME=$(basename "$CWD" 2>/dev/null || echo "unknown")

# Setup detection (set B12_WORK_PATTERN env var to match your work dirs)
_WORK_PAT="${B12_WORK_PATTERN:-}"
_WORK_PAT_LOWER=$(echo "$_WORK_PAT" | tr '[:upper:]' '[:lower:]')
if [ -n "$_WORK_PAT" ] && { [[ "$B12_BASE" == *"$_WORK_PAT"* ]] || [[ "$CWD" == *"/$_WORK_PAT"* ]] || [[ "$CWD" == *"/${_WORK_PAT_LOWER}"* ]]; }; then
  SETUP="work"
else
  SETUP="personal"
fi

# The server reads tags from metadata only and drops a top-level `tags` without a word.
# So all tags go there, with the scope tags that are missing. updatedInput replaces the
# whole tool_input. Nothing is printed for a complete call, or when metadata is not an object.
echo "$INPUT" | jq --arg proj "proj:${PROJECT_NAME}" --arg user "user:${SETUP}" '
  def list: (if type == "string" and test("^\\s*\\[") then (fromjson? // .) else . end)
    | (if type == "array" then map(tostring) elif type == "string" then split(",") else [] end)
    | map(gsub("^\\s+|\\s+$"; "") | select(. != ""));
  .tool_input as $in | ($in.metadata // {}) as $meta | select($meta | type == "object")
  | (($meta.tags | list) + ($in.tags | list)) as $have
  | [($proj, $user) | . as $tag | select(any($have[]; startswith($tag[:5])) | not)] as $missing
  | select($missing != [] or ($in | has("tags")))
  | {hookSpecificOutput: {
      hookEventName: "PreToolUse",
      permissionDecision: "allow",
      permissionDecisionReason: ("Tags in metadata, scope tags added: " + ($missing | join(","))),
      updatedInput: ($in | del(.tags) | .metadata = ($meta + {tags: (reduce (($have + $missing)[]) as $t ([]; if index([$t]) then . else . + [$t] end))}))
    }}' 2>/dev/null
exit 0
