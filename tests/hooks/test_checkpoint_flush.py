"""What the Stop hook finds has to reach the store, also in a session that writes only code files.

The Stop and SubagentStop hooks only fill a buffer. The checkpoint hook writes it to the store, and it
used to stop before that whenever its own tool call had no text to scan.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

FOUND = ["nginx was replaced with Caddy because the certificates renew by themselves.",
         "We decided to keep the queue in SQLite, because one machine needs no broker.",
         "Yedek için kasa yerine bulut kullanıyoruz, çünkü disk doldu."]
FILLER = "The tests of this part are green again and nothing else was touched. " * 4


@pytest.fixture
def store(hook_env):
    server = pytest.importorskip("b12_mcp_server")
    path = Path(hook_env["HOME"]) / ("Library/Application Support" if sys.platform == "darwin" else ".local/share") / "mcp-memory" / "sqlite_vec.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    server._ensure_schema(db)
    db.commit()
    yield db
    db.close()


@pytest.mark.parametrize("call", [
    {"tool_name": "Bash", "tool_input": {"command": "ls -la"}, "tool_response": {"stdout": "ok"}},
    {"tool_name": "Write", "tool_input": {"file_path": "/w/queue.py", "content": "import queue\n" * 9}},
    {"tool_name": "Write", "tool_input": {"file_path": "/w/notes.md", "content": "Nothing here is a decision. " * 4}},
], ids=["command", "code file", "text without a find"])
def test_replies_reach_the_store(call, store, hooks_dir, hook_env):
    def hook(name, **payload):
        r = subprocess.run(["bash", str(hooks_dir / name)], env=hook_env, capture_output=True, text=True, timeout=60,
                           input=json.dumps({"session_id": "flush-session-1", "cwd": "/work/demo", **payload}))
        assert r.returncode == 0, r.stderr

    buffer = Path(hook_env["B12_DATA_DIR"]) / "memory-staging" / "checkpoint" / ".buffer-flush-sessio.jsonl"
    for n, sentence in enumerate(FOUND, 1):
        hook("memory-turn-end.sh", last_assistant_message=f"{FILLER}\n\n{sentence}")
        for _ in range(100):   # the hooks work in the background
            if buffer.exists() and len(buffer.read_text().splitlines()) == n:
                break
            time.sleep(0.05)
    hook("memory-checkpoint.sh", **call)
    for _ in range(100):
        rows = store.execute("SELECT content, metadata FROM memories ORDER BY id").fetchall()
        if len(rows) == len(FOUND):
            break
        time.sleep(0.05)
    assert [r["content"] for r in rows] == FOUND
    assert all(json.loads(r["metadata"])["whole"] is True for r in rows)   # the lookup need not guess
    assert {json.loads(r["metadata"])["source_session"] for r in rows} == {"flush-sessio"}   # memory_forget finds them by it


def test_the_raw_output_of_failed_commands_is_not_stored(store, hooks_dir, hook_env):
    """A hook of an older version left it in the buffer. It says that something failed, not why."""
    buffer = Path(hook_env["B12_DATA_DIR"]) / "memory-staging" / "checkpoint" / ".buffer-failures-ses.jsonl"
    buffer.parent.mkdir(parents=True)
    failures = [{"content": f"[error] Bash failed: Exit code {n}", "category": "error", "score": 8, "hash": f"f{n}", "source": "tool_failure"} for n in range(4)]
    found = [{"content": text, "whole": True, "category": "decision", "score": 8, "hash": text[:9]} for text in FOUND]

    def flush(lines):
        buffer.write_text("".join(json.dumps(line) + "\n" for line in lines))
        subprocess.run(["bash", str(hooks_dir / "memory-checkpoint.sh")], env=hook_env, capture_output=True, timeout=60, check=True, text=True,
                       input=json.dumps({"session_id": "failures-session", "cwd": "/work/demo", "tool_name": "Bash", "tool_input": {"command": "ls"}}))
        time.sleep(1.5)
        return [r[0] for r in store.execute("SELECT content FROM memories ORDER BY id")]

    assert flush(failures) == []
    assert flush([failures[0], *found, failures[1]]) == FOUND
