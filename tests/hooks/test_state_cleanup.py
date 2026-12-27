"""The hooks keep small files for each session: counters, and what was shown already. They used to stay for ever."""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path


def test_files_of_old_sessions_go(hooks_dir, hook_env):
    state = Path(hook_env["B12_DATA_DIR"]) / "state"
    state.mkdir()
    kinds = ["instr-loaded-dedup-{}.txt", "instr-loaded-dedup-{}.txt.lock", "session-turn-counter-{}.txt", "session-tok-{}.txt", "session-injected-{}.txt", "topicshift-{}.txt",
             "working-memory-{}.json", "working-memory-{}.json.lock", "pagerank-{}.json"]
    kept = ["active-codex-goal-{}.txt", "db-path.cache"]
    for name in kinds + kept:
        for session, days in (("old", 40), ("new", 3)):
            file = state / name.format(session)
            file.write_text("1")
            os.utime(file, (time.time() - days * 86400,) * 2)
    unused = [state.parent / name for name in ("memory-staging/working-memory.json", "memory-staging/working-memory.json.lock", "memory-summaries/cross-project-index.json")]
    for file in unused:   # only older versions read these
        file.write_text("{}")
    subprocess.run(["bash", str(hooks_dir / "memory-session-end.sh")], env=hook_env, check=True, capture_output=True, timeout=60,
                   input=json.dumps({"session_id": "s", "cwd": "/w/demo", "reason": "clear"}).encode())
    assert {p.name for p in state.iterdir()} == {k.format("new") for k in kinds + kept} | {k.format("old") for k in kept}
    assert not [file for file in unused if file.exists()]
