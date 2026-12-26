"""A session start clears away hook processes that hang. It has to leave the ones at work alone.

Many hooks do their work in the background and return at once. Such a job has lost its parent, so it looked like
a leftover: a session that started at that moment killed it, and what it wanted to store was gone.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest


def _start(hooks_dir, env, tmp_path, ages):
    """Run the session start with stand-ins for `pgrep`, `ps` and `kill`; returns the killed process ids."""
    stubs, killed = tmp_path / "stubs", tmp_path / "killed"
    stubs.mkdir()
    (stubs / "pgrep").write_text("#!/bin/sh\n[ \"$1 $2\" = '-f memory-.*\\.sh' ] && printf '%s\\n' " + " ".join(ages) + "\nexit 0\n")
    (stubs / "ps").write_text('#!/bin/sh\ncase "$*" in\n' + "".join(f'  *{pid}*etime*) echo "{line}" ;;\n  *{pid}*) echo "{line.split()[0]}" ;;\n' for pid, line in ages.items()) + "esac\n")
    for stub in stubs.iterdir():
        stub.chmod(0o755)
    script = tmp_path / "start.sh"   # `kill` is built into bash, so a function takes its place
    text = (hooks_dir / "memory-session-start.sh").read_text()
    script.write_text(text.replace("#!/bin/bash\n", f'#!/bin/bash\nkill() {{ if [ "$1" = 900001 ]; then echo "$1" >> "{killed}"; else builtin kill "$@"; fi; }}\n', 1))
    subprocess.run(["bash", str(script)], env={**env, "PATH": f"{stubs}{os.pathsep}{env['PATH']}"}, check=True, capture_output=True, text=True, timeout=60,
                   input='{"session_id": "orphans", "source": "startup", "cwd": "%s"}' % tmp_path)
    return killed.read_text().split() if killed.exists() else []


@pytest.mark.parametrize("parent, age, gone", [
    ("1", "00:01", False), ("1", "09:59", False), ("  1", "   00:00", False),   # at work in the background
    ("1", "10:00", True), ("1", "59:59", True), ("1", "01:00:00", True), ("  1", " 2-03:04:05", True),   # no hook runs that long
    ("4711", "02:00:00", False),   # has a parent: not ours to judge
])
def test_only_what_hangs_is_cleared_away(parent, age, gone, hooks_dir, hook_env, tmp_path):
    assert _start(hooks_dir, hook_env, tmp_path, {"900001": f"{parent} {age}"}) == (["900001"] if gone else [])
