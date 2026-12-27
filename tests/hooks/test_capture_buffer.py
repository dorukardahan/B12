"""What the Stop, SubagentStop, goal and checkpoint hooks pick up reaches the store, on every way a session can end.

The hooks add it to a file. Only a tool call with three entries emptied that, so the last reply of a session often
stayed there, and after a day the file was deleted. What a hook writes down holds no key.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import capture_buffer  # noqa: E402
from test_forgotten_session import daemon, home  # noqa: E402,F401

FILLER = "The tests of this part are green again and nothing else was touched. " * 5
BLUE, RED = "We decided to paint the door blue, because the red paint is gone.", "We decided to paint the fence red, because the blue paint is gone."
SESSION = "a-session-with-a-door"


def _run(hooks_dir, env, hook, session=SESSION, **payload):
    subprocess.run(["bash", str(hooks_dir / hook)], env=env, check=True, capture_output=True, text=True, timeout=60, input=json.dumps({"session_id": session, "cwd": "/w/demo", **payload}))


def _until(check):
    for _ in range(200):
        if check():
            return True
        time.sleep(0.05)
    return False


def _rows(home):  # noqa: F811
    with closing(sqlite3.connect(next(home.rglob("sqlite_vec.db")))) as db:
        return db.execute("SELECT content, tags, metadata, created_at, typeof(created_at), created_at_iso, memory_type, content_hash FROM memories WHERE memory_type != 'session_summary' ORDER BY id").fetchall()


@pytest.fixture
def folder(hook_env):
    path = Path(hook_env["B12_DATA_DIR"]) / "memory-staging" / "checkpoint"
    path.mkdir(parents=True)
    return path


def _buffer(folder, *texts, session=SESSION, days=0, **item):
    """As a hook of an older version wrote it, without project and session."""
    path = folder / f".buffer-{session[:12]}.jsonl"
    path.write_text("".join(json.dumps({"content": text, "whole": True, "category": "decision", "score": 8, "hash": "h", **item}) + "\n" for text in texts))
    os.utime(path, (time.time() - days * 86400,) * 2)
    return path


# ── Ways to the store ───────────────────────────────────────

@pytest.mark.parametrize("payload", [{"reason": "prompt_input_exit"}, {"reason": "other", "transcript_path": "idle"}, {"reason": "clear", "transcript_path": "missing"}], ids=["exit", "left alone", "no transcript"])
def test_the_end_of_a_session_stores_the_last_reply(payload, home, daemon, folder, hooks_dir, hook_env, tmp_path):  # noqa: F811
    _run(hooks_dir, hook_env, "memory-turn-end.sh", last_assistant_message=f"{FILLER}\n\n{BLUE}")
    assert _until(lambda: list(folder.glob(".buffer-*.jsonl")))
    if payload.get("transcript_path") == "idle":
        (tmp_path / "t.jsonl").write_text("{}\n")
        os.utime(tmp_path / "t.jsonl", (time.time() - 7200,) * 2)
        payload = {**payload, "transcript_path": str(tmp_path / "t.jsonl")}
    _run(hooks_dir, hook_env, "memory-session-end.sh", **payload)
    assert _until(lambda: _rows(home) and not list(folder.glob(".buffer-*.jsonl")))
    (row,) = _rows(home)
    assert row[0] == BLUE and row[1] == "proj:demo,checkpoint,decision" and json.loads(row[2])["session_id"] == SESSION


def test_what_an_older_session_left_is_stored_too(home, daemon, folder, hooks_dir, hook_env):  # noqa: F811
    """It was deleted after a day, unread."""
    old, new = _buffer(folder, BLUE, session="an-older-session", days=2, project="shop", at=1_798_000_000), _buffer(folder, RED, session="a-newer-session", days=0.5)
    _run(hooks_dir, hook_env, "memory-checkpoint.sh", tool_name="Write", tool_input={"file_path": "notes.md", "content": "Nothing here is a decision. " * 4})
    assert _until(lambda: _rows(home) and not old.exists()) and new.exists()
    (row,) = _rows(home)
    assert row[:2] == (BLUE, "proj:shop,checkpoint,decision") and row[3:] == (1_798_000_000, "real", "2026-12-23T04:26:40+00:00", "decision", capture_buffer.content_hash(BLUE))


@pytest.fixture
def store(home, monkeypatch):  # noqa: F811
    """capture_buffer on the store of the test, and nobody who computes vectors."""
    monkeypatch.setattr(capture_buffer, "DB_PATH", str(next(home.rglob("sqlite_vec.db"))))
    monkeypatch.setattr(capture_buffer, "_embed", lambda hashes: None)
    return capture_buffer.store


def test_a_busy_store_loses_nothing(home, folder, store, monkeypatch):  # noqa: F811
    path, connect = _buffer(folder, BLUE), sqlite3.connect
    monkeypatch.setattr(capture_buffer.sqlite3, "connect", lambda path, **_: connect(path, timeout=0.1))
    with closing(connect(capture_buffer.DB_PATH, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        for _ in range(6):   # it may take minutes; only a damaged store is given up
            assert store(str(path)) is False and path.exists()
    assert store(str(path)) is True and not path.exists() and [r[0] for r in _rows(home)] == [BLUE]


def test_a_damaged_store_does_not_let_the_file_grow_for_ever(home, folder, store):  # noqa: F811
    path = _buffer(folder, BLUE)
    Path(capture_buffer.DB_PATH).write_bytes(b"no database " * 99)
    assert [store(str(path)) for _ in range(5)] == [False] * 4 + [True] and not path.exists()


def test_what_the_store_refuses_is_logged(home, folder, store, hook_env):  # noqa: F811
    """A missing column once kept this hook from storing anything for weeks, and it was counted as a duplicate."""
    with closing(sqlite3.connect(capture_buffer.DB_PATH)) as db:
        db.execute("DROP TABLE memories")
        db.execute("CREATE TABLE memories (id INTEGER PRIMARY KEY, content TEXT CHECK (content NOT LIKE '%door%'), content_hash TEXT UNIQUE NOT NULL, memory_type TEXT, tags TEXT, metadata TEXT, strength REAL,"
                   " created_at REAL, updated_at REAL, created_at_iso TEXT, updated_at_iso TEXT, last_accessed_at REAL, deleted_at REAL, valid_until TEXT)")
    assert store(str(_buffer(folder, BLUE, RED))) is True and [r[0] for r in _rows(home)] == [RED]
    line = json.loads((Path(hook_env["B12_DATA_DIR"]) / "memory-logs" / "checkpoint-telemetry.jsonl").read_text())
    assert (line["phase"], line["captured"], line["inserted"], "CHECK" in line["error"]) == ("refused", 2, 1, True)


def test_the_same_sentence_is_stored_once(home, folder, store):  # noqa: F811
    """Whatever label a hook puts before it. What was deleted stays deleted, and what has left the search may come again."""
    with closing(sqlite3.connect(capture_buffer.DB_PATH)) as db, db:
        for text, column, value in ((f"[Decision] {BLUE}", "deleted_at", None), (f"[error_fix] {RED}", "deleted_at", 1.0), ("[decision] We keep the old gate.", "valid_until", "2026-01-01T03:00:00+00:00")):
            db.execute(f"INSERT INTO memories (content, content_hash, memory_type, metadata, {column}) VALUES (?, ?, 'decision', '{{}}', ?)", (text, text, value))
    store(str(_buffer(folder, BLUE, f"[subagent:Explore] {BLUE}", RED, "We keep the old gate.", "We keep the lamp.", "[subagent:Plan] We keep the lamp.")))
    assert [r[0] for r in _rows(home)][3:] == ["We keep the old gate.", "We keep the lamp."]


def test_the_same_sentence_in_another_project_is_found_there_too(home, folder, store):  # noqa: F811
    """It was thrown away, and a search in the second project did not find it."""
    with closing(sqlite3.connect(capture_buffer.DB_PATH)) as db, db:
        db.execute("INSERT INTO memories (content, content_hash, tags, created_at) VALUES (?, 'x', 'proj:other,git:main', 1)", (f"[decision] {BLUE}",))
    for _ in range(2):
        store(str(_buffer(folder, BLUE, project="demo")))
    with closing(sqlite3.connect(capture_buffer.DB_PATH)) as db:
        assert db.execute("SELECT tags FROM memories").fetchall() == [("proj:other,git:main,proj:demo",)]


def test_the_same_text_comes_back_when_it_had_left_the_search(home, folder, store):  # noqa: F811
    store(str(_buffer(folder, BLUE)))
    with closing(sqlite3.connect(capture_buffer.DB_PATH)) as db, db:
        db.execute("UPDATE memories SET valid_until = '2026-01-01T03:00:00+00:00', created_at = 1")
    store(str(_buffer(folder, BLUE)))
    with closing(sqlite3.connect(capture_buffer.DB_PATH)) as db:
        ((until, used),) = db.execute("SELECT valid_until, last_accessed_at FROM memories")
    assert until is None and used > time.time() - 60   # the next weekly job would hide it again


def test_a_damaged_file_does_not_stop_the_others(home, folder, store):  # noqa: F811
    bad = _buffer(folder, BLUE, session="damaged-file", days=2)
    odd = [{"at": "soon"}, {"at": float("inf")}, {"at": 1e18}, {"session_id": 5, "project": ["x"], "category": {"a": 1}}]
    bad.write_text('{"content": 5}\n["x"]\n{"content": "We keep\n' + json.dumps({"content": "We keep the lamp \ud83d."}) + "\n" + "".join(json.dumps({"content": f"We keep lamp {n}.", **more}) + "\n" for n, more in enumerate(odd)))
    os.utime(bad, (time.time() - 2 * 86400,) * 2)
    _buffer(folder, RED, session="another-file", days=2)
    capture_buffer.store_old(str(folder))
    assert sorted(r[0] for r in _rows(home)) == ["We decided to paint the fence red, because the blue paint is gone.", *(f"We keep lamp {n}." for n in range(4)), "We keep the lamp ?."] and not list(folder.glob(".buffer-*.jsonl"))


def test_new_memories_get_their_vectors(home, folder, monkeypatch):  # noqa: F811
    """From the Python of B12, since that of the system has no sqlite-vec, and when the other hooks can use the file again."""
    seen = []
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(capture_buffer, "DB_PATH", str(next(home.rglob("sqlite_vec.db"))))
    monkeypatch.setattr(capture_buffer.os, "access", lambda *_: True)

    def run(command, **_):
        seen.append(command)
        with open(f"{path}.lock") as f:
            capture_buffer.fcntl.flock(f, capture_buffer.fcntl.LOCK_EX | capture_buffer.fcntl.LOCK_NB)
    monkeypatch.setattr(capture_buffer.subprocess, "run", run)
    path = _buffer(folder, BLUE, RED)
    capture_buffer.store(str(path))
    capture_buffer.store(str(_buffer(folder, BLUE)))   # nothing new
    (python, script, *options), = seen
    assert python == str(home / ".local/b12-venv/bin/python3") and script.endswith("/scripts/embedding_backfill.py")
    assert options == ["--hashes", ",".join(row[7] for row in _rows(home)), "--quiet"]


def test_a_lock_in_use_is_not_swept_away(home, folder, hooks_dir, hook_env, tmp_path):  # noqa: F811
    """Locks are deleted after a week, and the time of the file was that of its creation. In a session that was older, a
    second hook then locked a new file, and what it wrote was deleted together with what the first had stored."""
    path, old = _buffer(folder, BLUE), time.time() - 8 * 86400
    lock, unused, counter = Path(f"{path}.lock"), folder / ".buffer-long-gone.jsonl.lock", folder / ".call-counter-long-gone"
    for file in (lock, unused, counter):
        file.write_text("")
        os.utime(file, (old, old))
    script = ("import os, sys, time; sys.path.insert(0, sys.argv[1]); import capture_buffer as cb; insert = cb._insert; cb._embed = lambda hashes: None; cb.DB_PATH = sys.argv[4]\n"
              "def slowly(*args):\n    done = insert(*args); open(sys.argv[3] + '/stored', 'w').close()\n"
              "    end = time.time() + 60\n    while not os.path.exists(sys.argv[3] + '/go on') and time.time() < end: time.sleep(0.02)\n    return done\n"
              "cb._insert = slowly; cb.store(sys.argv[2], 'demo', 's') if sys.argv[5] == 'store' else cb.add(sys.argv[2], [{'content': sys.argv[5]}], 'demo', 's')")
    start = lambda what: subprocess.Popen([sys.executable, "-c", script, str(Path(capture_buffer.__file__).parent), str(path), str(tmp_path), str(next(home.rglob("sqlite_vec.db"))), what])
    first = start("store")
    assert _until((tmp_path / "stored").exists)
    _run(hooks_dir, hook_env, "memory-checkpoint.sh", session="another-session", tool_name="Write", tool_input={"file_path": "notes.md", "content": "Nothing here is a decision. " * 4})
    assert _until(lambda: not counter.exists() and not unused.exists())   # it has swept
    kept, second = lock.exists(), start(RED)
    time.sleep(0.5)
    (tmp_path / "go on").touch()
    assert (first.wait(30), second.wait(30)) == (0, 0) and kept
    assert [json.loads(line)["content"] for line in path.read_text().splitlines()] == [RED] and [r[0] for r in _rows(home)] == [BLUE]


def test_the_sweep_leaves_a_lock_that_was_just_taken(folder, monkeypatch):
    """Between the look at its time and the deletion a hook can take it."""
    lock, old = folder / ".buffer-a.jsonl.lock", time.time() - 8 * 86400
    monkeypatch.setattr(capture_buffer.os.path, "getmtime", lambda path: old)   # the look
    with capture_buffer._locked(str(folder / ".buffer-a.jsonl")):
        assert time.time() - lock.stat().st_mtime < 60
        os.utime(lock, (old, old))
        capture_buffer._sweep_locks(str(folder))
        assert lock.exists()   # somebody holds it
    os.utime(lock)
    capture_buffer._sweep_locks(str(folder))
    assert lock.exists()   # it was used a moment ago
    os.utime(lock, (old, old))
    capture_buffer._sweep_locks(str(folder))
    assert not lock.exists()


def test_two_sweeps_do_not_delete_the_lock_of_a_hook(folder, monkeypatch):
    """The second one waits with the file that the first has deleted, and a hook has made a new one by then."""
    lock, old, flock = folder / ".buffer-a.jsonl.lock", time.time() - 8 * 86400, capture_buffer.fcntl.flock
    lock.write_text("")
    os.utime(lock, (old, old))

    def first_and_a_hook(file, how):
        monkeypatch.setattr(capture_buffer.fcntl, "flock", flock)
        capture_buffer._sweep_locks(str(folder))
        assert not lock.exists()
        lock.write_text("")
        flock(file, how)
    monkeypatch.setattr(capture_buffer.fcntl, "flock", first_and_a_hook)
    capture_buffer._sweep_locks(str(folder))
    assert lock.exists()


def test_a_lock_that_was_deleted_is_no_lock(folder):
    """A hook that waited for it would hold a file that no other hook can see."""
    path, entered = _buffer(folder, BLUE), []

    def wait():
        with capture_buffer._locked(str(path)):
            entered.append(os.stat(f"{path}.lock").st_ino)

    with capture_buffer._locked(str(path)):
        waiting = threading.Thread(target=wait)
        waiting.start()
        time.sleep(0.3)
        os.remove(f"{path}.lock")
        new = open(f"{path}.lock", "a+")
        capture_buffer.fcntl.flock(new, capture_buffer.fcntl.LOCK_EX)
    waiting.join(0.5)
    assert waiting.is_alive() and entered == []   # it waits for the new one
    new.close()
    waiting.join(10)
    assert entered == [os.stat(f"{path}.lock").st_ino]


def test_what_hooks_of_older_versions_left_is_dropped(home, folder, store):  # noqa: F811
    """The raw output of a failed command, and the first lines of a CLAUDE.md, which were not what somebody had changed."""
    path = _buffer(folder, "[user_edit:CLAUDE.md:change] # Rules", source="file_changed:CLAUDE.md")
    store(str(path))
    assert not path.exists() and _rows(home) == []
    path.write_text(json.dumps({"content": "[error] Bash failed: Exit code 1", "source": "tool_failure"}) + "\n{broken\n7\n" + json.dumps({"content": BLUE, "category": "decision"}) + "\n")
    store(str(path))
    assert [r[0] for r in _rows(home)] == [BLUE]


# ── No keys ─────────────────────────────────────────────────

KEY = "ghp_" + "a1B2c3D4e5" * 4


def _written(hook_env):
    return b"".join(p.read_bytes() for p in Path(hook_env["B12_DATA_DIR"]).rglob("*") if p.is_file())


@pytest.mark.parametrize("hook, payload", [
    ("memory-turn-end.sh", {"last_assistant_message": f"{FILLER}\n\nWe decided to use {KEY} for the door, because the other one is old."}),
    ("memory-subagent-stop.sh", {"agent_type": "Explore", "last_assistant_message": f"{FILLER}\n\nWe decided to use {KEY} for the door, because the other one is old."}),
    ("memory-prompt-expansion.sh", {"command_name": "goal", "command_args": f"open the door with {KEY} before May"}),
    ("memory-feedback.sh", {"tool_name": "mcp__B12__memory_search", "tool_input": {"query": f"the door and {KEY}" + " and more" * 30}}),
    ("memory-retrieval.sh", {"prompt": f"open the door with {KEY}", "cwd": "/w/the door"}),
    ("memory-working-context.sh", {"tool_name": "Grep", "tool_input": {"pattern": f"the door {KEY}"}}),   # looking for a key that has leaked
    ("memory-team-create.sh", {"tool_name": "TeamCreate", "tool_input": {"team_id": "t1", "members": [{"name": "painter", "task": f"open the door with {KEY}"}]}}),
    ("memory-codex-prompt-submit.sh", {"prompt": f"/goal open the door with {KEY}\nand then close it"}),
    ("memory-codex-stop.sh", {"last_assistant_message": f"The door is open, the key was {KEY}."}),
    ("memory-codex-post-tool.sh", {"tool_name": "shell", "tool_input": {"command": f"open the door --key {KEY}"}}),
])
def test_no_file_of_a_hook_holds_a_key(hook, payload, home, daemon, folder, hooks_dir, hook_env):  # noqa: F811
    """It was covered on its way into the store only. The files stay for hours, and the logs for months."""
    state = Path(hook_env["B12_DATA_DIR"]) / "state"
    state.mkdir(exist_ok=True)
    if hook == "memory-codex-stop.sh":
        (state / f"active-codex-goal-{SESSION}.txt").write_text("Open it.")
    _run(hooks_dir, hook_env, hook, **payload)
    assert _until(lambda: b"the door" in _written(hook_env) or b"The door" in _written(hook_env))
    time.sleep(0.3)
    assert b"a1B2c3" not in _written(hook_env)


def test_a_goal_reaches_the_store(home, daemon, folder, hooks_dir, hook_env):  # noqa: F811
    _run(hooks_dir, hook_env, "memory-prompt-expansion.sh", command_name="goal", command_args="open the door before May\nand close it in June")
    assert _until(lambda: list(folder.glob(".buffer-*.jsonl")))
    _run(hooks_dir, hook_env, "memory-prompt-expansion.sh", command_name="goal", command_args="clear")
    assert _until(lambda: len(next(folder.glob(".buffer-*.jsonl")).read_text().splitlines()) == 2)
    _run(hooks_dir, hook_env, "memory-session-end.sh", reason="clear")
    assert _until(lambda: len(_rows(home)) == 2)
    assert [r[0] for r in _rows(home)] == ["[goal-start] open the door before May", "[goal-end] Goal cleared via /goal clear: open the door before May\nand close it in June"]


def test_the_file_of_a_team_stays_json(home, hooks_dir, hook_env):
    """The start hook reads it with jq. A quote behind a password lost its backslash."""
    task = 'Use password="hunter2x" for the door, then paint it.'
    _run(hooks_dir, hook_env, "memory-team-create.sh", tool_name="TeamCreate", tool_input={"team_id": "t1", "members": [{"name": "painter", "task": task}]})
    text = json.dumps(json.loads((home / ".B12/state/team-t1.json").read_text()))
    assert "painter" in text and "then paint it" in text and "hunter2x" not in text
