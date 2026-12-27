"""The log of a patch names the files it changed. Codex sends the patch as `command`; the hook looked for `input` and `patch`."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest


@pytest.mark.parametrize("field", ["command", "input"])
def test_the_log_names_the_changed_files(field, hooks_dir, hook_env):
    patch = "*** Begin Patch\n*** Update File: src/parser.py\n@@\n-a\n+b\n*** Add File: notes.md\n+c\n*** End Patch"
    subprocess.run(["bash", str(hooks_dir / "memory-codex-post-tool.sh")], env=hook_env, check=True, capture_output=True, timeout=30, text=True,
                   input=json.dumps({"session_id": "s1", "tool_name": "apply_patch", "tool_input": {field: patch}}))
    log = Path(hook_env["B12_DATA_DIR"]) / "memory-logs" / "codex-post-tool.log"
    for _ in range(100):   # the hook writes it in the background
        if log.exists() and log.read_text().endswith("\n"):
            break
        time.sleep(0.05)
    assert log.read_text().rstrip("\n").endswith("sid=s1 apply_patch files=notes.md,src/parser.py")
