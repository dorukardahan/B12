"""memory-retrieval.sh shows what the daemon says belongs to the prompt, and nothing else.

The hook used to print the best keyword matches however weak they were, and after a
word such as "earlier" it told the agent to "surface these memories aggressively".
"""
from __future__ import annotations

import json
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

ROWS = [(1, "The report file was written after the check."), (2, "Please check the report again when the file is ready.")]


@pytest.fixture
def run(hooks_dir, hook_env):
    sockets = tempfile.TemporaryDirectory(prefix="b12-", dir="/tmp")   # a socket path has room for about 100 characters
    home = Path(hook_env["HOME"])
    db = home / ("Library/Application Support" if sys.platform == "darwin" else ".local/share") / "mcp-memory" / "sqlite_vec.db"
    db.parent.mkdir(parents=True)
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE memories (id INTEGER PRIMARY KEY, content TEXT, content_hash TEXT, tags TEXT, memory_type TEXT, metadata TEXT,"
        " created_at REAL, deleted_at REAL, strength REAL, difficulty REAL, due_date REAL, valid_until TEXT, last_accessed_at REAL);"
        "CREATE VIRTUAL TABLE memory_fts USING fts5(content, tags, content='memories', content_rowid='id');"
        "CREATE TABLE memory_graph (source_hash TEXT, target_hash TEXT, relationship_type TEXT, similarity REAL);")
    for mid, text in ROWS:
        conn.execute("INSERT INTO memories (id, content, content_hash, metadata, created_at) VALUES (?, ?, ?, '{}', 1)", (mid, text, f"h{mid}"))
        conn.execute("INSERT INTO memory_fts (rowid, content, tags) VALUES (?, ?, '')", (mid, text))
    conn.execute("INSERT INTO memory_graph VALUES ('h1', 'h2', 'contradicts', 0.99)")   # as the model that compared them saw it
    conn.commit()
    conn.close()
    env = {**hook_env, "B12_EMBED_RUNTIME_DIR": sockets.name, "B12_SYNC_CAP_S": "20"}
    asked = []

    def go(prompt, reply=None, sid="fits-session-1", delay=0, **more):
        """Run the hook; `reply` is what a stand-in daemon answers, None means no daemon."""
        path = Path(sockets.name) / f"b12-embed-{subprocess.check_output(['id', '-u'], text=True).strip()}.sock"
        path.unlink(missing_ok=True)
        if reply is not None:
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(str(path))
            server.listen(1)

            def answer():
                while True:
                    conn, _ = server.accept()
                    asked.append(json.loads(conn.makefile().readline()))
                    time.sleep(delay)
                    try:
                        conn.sendall((json.dumps(reply) + "\n").encode())
                    except OSError:   # the hook has stopped waiting
                        pass
                    conn.close()
            threading.Thread(target=answer, daemon=True).start()
        r = subprocess.run(["bash", str(hooks_dir / "memory-retrieval.sh")], env={**env, **more}, capture_output=True, text=True, timeout=60,
                           input=json.dumps({"prompt": prompt, "cwd": "/work/demo", "session_id": sid}))
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout.strip() else ""

    go.asked, go.data = asked, Path(hook_env["B12_DATA_DIR"])
    yield go
    sockets.cleanup()


def _hit(mid, text, **more):
    return {"id": mid, "score": 0.7, "type": "decision", "text": text, "project": "demo", "source_session": "", "importance": 0.8,
            "names": ["sqlite"], **more}


def test_a_word_like_earlier_brings_no_order_and_no_guess(run):
    prompt = "earlier you said the report file is ready, please check it again"
    assert run(prompt) == ""                                          # no daemon
    assert run(prompt, {"ok": True, "results": []}) == ""             # nothing fits
    assert run(prompt, {"ok": False, "error": "unknown_op: prompt_recall"}) == ""   # daemon from an older version


def test_nothing_is_said_about_contradictions(run):
    """Most of the pairs that the model had marked did not contradict each other. LC_ALL: where a comma stands before the
    decimals, the query of the old warning was no SQL, and this test would not see it come back."""
    reply = {"ok": True, "results": [_hit(1, "We keep SQLite."), _hit(2, "SQLite runs in WAL mode.")]}
    shown = run("why did we keep SQLite in this service?", reply, LC_ALL="C")
    assert "WAL mode." in shown and "ontradict" not in shown and "may conflict" not in shown


def test_fitting_memories_are_shown_once_per_session(run):
    reply = {"ok": True, "results": [_hit(1, "We keep SQLite.", date="2026-01-02"), _hit(2, "SQLite runs in WAL mode.", project="", source_session="abc")]}
    assert run("why did we keep SQLite in this service?", reply) == (
        "Memory retrieval (auto, shared names: sqlite):\n[decision|2026-01-02|src:?|imp:0.8|proj:demo] We keep SQLite.\n"
        "[decision|?|src:abc|imp:0.8|proj:?] SQLite runs in WAL mode.")
    run("and how is SQLite set up here?", {"ok": True, "results": []})
    first, second = run.asked
    assert (first["op"], first["project"], first["skip_ids"]) == ("prompt_recall", "demo", [])
    assert second["skip_ids"] == [1, 2]
    log = [json.loads(line) for line in (run.data / "memory-logs" / "feedback.jsonl").read_text().splitlines()]
    assert [e["result_count"] for e in log if e["type"] == "hook_retrieval"] == [2, 0]


@pytest.mark.parametrize("error", ["unknown_op: prompt_recall", "Dimension mismatch for query vector. Expected 1024 dimensions but received 384."])
def test_a_daemon_that_cannot_answer_is_asked_to_stop_once(run, error):
    """An older version, or one that a job started with another model. The next prompt starts the right one."""
    assert run("why did we keep SQLite in this service?", {"ok": False, "error": error}) == ""
    for _ in range(60):
        if len(run.asked) == 2:
            break
        time.sleep(0.05)
    assert run.asked[-1] == {"op": "shutdown"}
    run("why did we keep SQLite in this service?", {"ok": False, "error": error})   # no endless restarts
    time.sleep(0.5)
    assert [a["op"] for a in run.asked] == ["prompt_recall", "shutdown", "prompt_recall"]


def test_a_busy_daemon_does_not_hold_up_the_prompt(run):
    start = time.monotonic()
    assert run("why did we keep SQLite in this service?", {"ok": True, "results": [_hit(1, "We keep SQLite.")]}, delay=4) == ""
    assert time.monotonic() - start < 3


def test_a_long_paste_is_sent_with_the_question_below_it(run):
    run("<pasted_content>" + "x " * 20000 + "</pasted_content> why did we keep SQLite?", {"ok": True, "results": []})
    assert run.asked[-1]["prompt"].endswith("why did we keep SQLite?")


def test_the_cap_drops_whole_memories(run):
    reply = {"ok": True, "results": [_hit(1, "We keep SQLite. " * 9), _hit(2, "SQLite runs in WAL mode.")]}
    shown = run("why did we keep SQLite in this service?", reply, B12_MAX_INJECT_TOKENS="30")
    assert "WAL mode." in shown and "We keep" not in shown and len(shown) <= 30 * 4
    assert run("why did we keep SQLite in this service?", reply, sid="fits-session-2", B12_MAX_INJECT_TOKENS="20") == ""   # the header counts
    run("and how is SQLite set up here?", {"ok": True, "results": []})
    assert run.asked[-1]["skip_ids"] == [2]
