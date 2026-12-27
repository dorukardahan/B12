"""The log of Codex: one line for each tool call. A patch names the files it changed: Codex sends it as `command`, the hook looked for `input` and `patch`."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest


def _log(hooks_dir, hook_env, tool, tool_input):
    subprocess.run(["bash", str(hooks_dir / "memory-codex-post-tool.sh")], env=hook_env, check=True, capture_output=True, timeout=30, text=True,
                   input=json.dumps({"session_id": "s1", "tool_name": tool, "tool_input": tool_input}))
    log = Path(hook_env["B12_DATA_DIR"]) / "memory-logs" / "codex-post-tool.log"
    for _ in range(100):   # the hook writes it in the background
        if log.exists() and log.read_text().endswith("\n"):
            break
        time.sleep(0.05)
    return log.read_text()


@pytest.mark.parametrize("field", ["command", "input"])
def test_the_log_names_the_changed_files(field, hooks_dir, hook_env):
    patch = "*** Begin Patch\n*** Update File: src/parser.py\n@@\n-a\n+b\n*** Add File: notes.md\n+c\n*** End Patch"
    assert _log(hooks_dir, hook_env, "apply_patch", {field: patch}).rstrip("\n").endswith("sid=s1 apply_patch files=notes.md,src/parser.py")


def test_a_command_of_several_lines_is_one_line(hooks_dir, hook_env):
    """memory_forget finds what belongs to a session by the id in the line."""
    log = _log(hooks_dir, hook_env, "shell", {"command": ["bash", "-lc", "cat > plan.md <<'X'\nPaint the shed.\nX"]})
    assert log.count("\n") == 1 and log.endswith("sid=s1 shell cmd=bash -lc cat > plan.md <<'X' Paint the shed. X\n")
