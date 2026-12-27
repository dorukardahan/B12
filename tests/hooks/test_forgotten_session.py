"""No hook writes about a session that memory_forget was told to forget, and every row names its session.

A session is mostly forgotten while it runs. The hooks used to write it all down again when it ended, and
memory_forget could not find the sentences they had stored before.
"""
from __future__ import annotations

import asyncio
import base64
import fcntl
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path
from socketserver import StreamRequestHandler, UnixStreamServer

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import b12_llm_extractor  # noqa: E402
import b12_llm_providers  # noqa: E402
import codex_session_end  # noqa: E402
import shared_patterns  # noqa: E402

server = pytest.importorskip("b12_mcp_server")
sqlite_vec = pytest.importorskip("sqlite_vec")

FORGOTTEN, KEPT = "session-with-a-secret-1", "session-to-remember-1"
FILLER = "Nothing else happened today. " * 14


@pytest.fixture
def home(hook_env):
    """A store, and beside it the list that memory_forget writes, here with the beginning of an id."""
    path = Path(hook_env["HOME"]) / ("Library/Application Support" if sys.platform == "darwin" else ".local/share") / "mcp-memory" / "sqlite_vec.db"
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as db:
        db.enable_load_extension(True)
        sqlite_vec.load(db)
        db.row_factory = sqlite3.Row
        server._ensure_schema(db)
    _list(Path(hook_env["HOME"]), "some-other-session", FORGOTTEN[:12])
    return Path(hook_env["HOME"])


def _list(home, *sessions):
    """What memory_forget does: a table for the store, and a copy of it for the hooks."""
    path = next(home.rglob("sqlite_vec.db"))
    with closing(sqlite3.connect(path, timeout=20)) as db, db:
        db.execute("DELETE FROM b12_forgotten_sessions")
        db.executemany("INSERT INTO b12_forgotten_sessions (id) VALUES (?)", [(s,) for s in sessions])
        path.with_name("forgotten-sessions").write_text("".join(f"{s}\n" for s in sessions))


@pytest.fixture
def daemon(hook_env, tmp_path_factory):
    """Stands in for the embed daemon, without which the compaction hook stores nothing. Yields a list of functions, to be
    called while it works."""
    class Handler(StreamRequestHandler):
        def handle(self):
            vector = base64.b64encode(b"\0\0\x80?" + b"\0" * 4092).decode()
            request = json.loads(self.rfile.readline())
            texts = request.get("texts", [])
            meanwhile(texts or request.get("op") == "classify")
            self.wfile.write(json.dumps({"ok": True, "embeddings": [vector] * len(texts)}).encode() + b"\n")

    todo = []
    meanwhile = lambda texts: [todo.pop()() for _ in todo[:] if texts]
    folder = Path(os.environ["B12_EMBED_RUNTIME_DIR"])   # short enough for a socket
    socket = folder / f"b12-embed-{os.getuid()}.sock"
    with UnixStreamServer(str(socket), Handler) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        python = Path(hook_env["HOME"]) / ".local" / "b12-venv" / "bin" / "python3"
        python.parent.mkdir(parents=True)
        # The hook for prompts would start the real daemon, which loads its model and stays.
        python.write_text(f'#!/bin/sh\ncase "$*" in *embed_daemon.py*) exit 0 ;; esac\nexec "{sys.executable}" "$@"\n')
        python.chmod(0o755)
        socket.with_suffix(".pid").write_text(str(os.getpid()))
        yield todo
        srv.shutdown()
    socket.unlink()
    socket.with_suffix(".pid").unlink()


def _transcript(folder, thing):
    path = folder / f"{thing}.jsonl"
    rows = [{"type": "user", "message": {"role": "user", "content": f"Paint the {thing}."}, "origin": {"kind": "human"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": f"{_decision(thing)} {FILLER}"}]}}]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return str(path)


def _file(folder, thing):
    (folder / f"{thing}.md").write_text(f"Always paint the {thing} in blue.\n")
    return str(folder / f"{thing}.md")


def _decision(thing):
    return f"We decided to paint the {thing} again, because the old paint came off last winter."


HOOKS = {
    "memory-turn-end.sh": lambda folder, thing: {"last_assistant_message": f"{FILLER}\n\n{_decision(thing)}"},
    "memory-subagent-stop.sh": lambda folder, thing: {"last_assistant_message": f"{FILLER}\n\n{_decision(thing)}", "agent_type": "Explore"},
    "memory-checkpoint.sh": lambda folder, thing: {"tool_name": "Write", "tool_input": {"file_path": "notes.md", "content": _decision(thing)}},
    "memory-precompact.sh": lambda folder, thing: {"transcript_path": _transcript(folder, thing)},
    "memory-session-end.sh": lambda folder, thing: {"transcript_path": _transcript(folder, thing), "reason": "clear"},
    "memory-retrieval.sh": lambda folder, thing: {"prompt": f"Which paint did we choose for the {thing} last winter?"},
    "memory-feedback.sh": lambda folder, thing: {"tool_name": "mcp__B12__memory_search", "tool_input": {"query": f"paint for the {thing}"}},
    "memory-prompt-expansion.sh": lambda folder, thing: {"command_name": "goal", "command_args": f"paint the {thing} before May"},
    "memory-working-context.sh": lambda folder, thing: {"tool_name": "Grep", "tool_input": {"pattern": f"the {thing}"}},
    "memory-file-changed.sh": lambda folder, thing: {"file_path": _file(folder, thing), "change_type": "modified"},
    "memory-instructions-loaded.sh": lambda folder, thing: {"file_path": f"/w/the {thing}/CLAUDE.md", "load_reason": "session_start"},
    "memory-team-create.sh": lambda folder, thing: {"tool_name": "TeamCreate", "tool_input": {"team_id": f"team-{thing}", "members": [{"name": "painter", "task": f"paint the {thing}"}]}},
    "memory-codex-prompt-submit.sh": lambda folder, thing: {"prompt": f"/goal paint the {thing} before May"},
    "memory-codex-stop.sh": lambda folder, thing: {"last_assistant_message": f"I painted half of the {thing}."},
    "memory-codex-post-tool.sh": lambda folder, thing: {"tool_name": "shell", "tool_input": {"command": f"paint the {thing}"}},
}


def _run(hooks_dir, env, hook, session, **payload):
    r = subprocess.run(["bash", str(hooks_dir / hook)], env=env, check=True, capture_output=True, text=True, timeout=60,
                       input=json.dumps({"session_id": session, "cwd": "/w/demo", **payload}))
    assert "not found" not in r.stderr, r.stderr
    return r.stdout


def _written(home):
    """Everything below the home folder: the store, notes, buffers, logs. Not what the host itself writes."""
    return b"".join(p.read_bytes() for p in home.rglob("*") if p.is_file() and not p.name.startswith(("rollout-", "chat_history")))


def _wait_for(words, home):
    """Some hooks work in the background."""
    for _ in range(200):
        if words in _written(home):
            break
        time.sleep(0.05)
    assert words in _written(home)


@pytest.mark.parametrize("hook", HOOKS)
def test_nothing_is_written_about_a_forgotten_session(hook, home, daemon, hooks_dir, hook_env, tmp_path_factory):
    folder, state = tmp_path_factory.mktemp("transcripts"), Path(hook_env["B12_DATA_DIR"]) / "state"
    state.mkdir(exist_ok=True)
    for session in (FORGOTTEN, KEPT):   # the Stop hook of Codex notes the progress of a goal
        (state / f"active-codex-goal-{session}.txt").write_text("Paint it.")
    _run(hooks_dir, hook_env, hook, FORGOTTEN, **HOOKS[hook](folder, "shed"))
    _run(hooks_dir, hook_env, hook, KEPT, **HOOKS[hook](folder, "fence"))
    _wait_for(b"the fence", home)
    _run(hooks_dir, hook_env, hook, FORGOTTEN, **HOOKS[hook](folder, "shed"))   # some files hold only the last session
    time.sleep(0.2)
    assert b"the shed" not in _written(home) and b"the fence" in _written(home)


def _forget(home):
    _list(home, FORGOTTEN)


LOCKS = {"memory-turn-end.sh": "checkpoint/.buffer-{}.jsonl", "memory-subagent-stop.sh": "checkpoint/.buffer-{}.jsonl", "memory-checkpoint.sh": "checkpoint/.buffer-{}.jsonl",
         "memory-file-changed.sh": "checkpoint/.buffer-{}.jsonl", "memory-prompt-expansion.sh": "checkpoint/.buffer-{}.jsonl", "memory-working-context.sh": "working-memory.json"}


@pytest.mark.parametrize("hook", LOCKS)
def test_a_session_forgotten_while_a_hook_waits_for_its_file(hook, home, hooks_dir, hook_env, tmp_path_factory):
    """Another hook holds the lock. What this one writes afterwards, it takes back."""
    _list(home)
    folder, staging = tmp_path_factory.mktemp("transcripts"), Path(hook_env["B12_DATA_DIR"]) / "memory-staging"
    file = staging / LOCKS[hook].format(FORGOTTEN[:12])
    file.parent.mkdir(parents=True, exist_ok=True)
    with open(f"{file}.lock", "a+") as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        _run(hooks_dir, hook_env, hook, FORGOTTEN, **HOOKS[hook](folder, "shed"))
        time.sleep(0.4)
        _forget(home)
    time.sleep(0.5)
    left = b"".join(p.read_bytes() for p in staging.rglob("*") if p.is_file())
    _run(hooks_dir, hook_env, hook, KEPT, **HOOKS[hook](folder, "fence"))   # the hook does write
    _wait_for(b"the fence", home)
    assert b"the shed" not in left


@pytest.mark.parametrize("hook", ["memory-feedback.sh", "memory-codex-post-tool.sh", "memory-instructions-loaded.sh"])
def test_a_line_in_a_log_that_comes_late(hook, home, hooks_dir, hook_env, tmp_path_factory):
    """An agent searches and then forgets the session. The hook of the search is still at work in the background."""
    _list(home)
    folder, logs = tmp_path_factory.mktemp("slow"), Path(hook_env["B12_DATA_DIR"]) / "memory-logs"
    (folder / "python3").write_text(f'#!/bin/sh\nsleep 0.6\nexec "{sys.executable}" "$@"\n')
    (folder / "python3").chmod(0o755)
    env = {**hook_env, "PATH": f"{folder}:{hook_env['PATH']}"}
    at_work = threading.Thread(target=_run, args=(hooks_dir, env, hook, FORGOTTEN), kwargs=HOOKS[hook](folder, "shed"))
    at_work.start()
    time.sleep(0.3)
    _forget(home)
    at_work.join()
    _run(hooks_dir, env, hook, KEPT, **HOOKS[hook](folder, "fence"))   # the hook does write
    _wait_for(b"fence", home)
    time.sleep(0.3)
    left = b"".join(path.read_bytes() for path in logs.parent.rglob("*") if path.is_file())
    assert b"shed" not in left and not [path for path in logs.parent.rglob("*") if FORGOTTEN[:12] in path.name and path.suffix != ".lock"]


def test_a_session_forgotten_while_its_transcript_is_read(home, hooks_dir, hook_env, tmp_path_factory):
    """That takes a while with a long one, and then come the files from which the next session starts."""
    _list(home)
    folder = tmp_path_factory.mktemp("transcripts")
    hooks = shutil.copytree(hooks_dir, folder / "hooks")
    with open(hooks / "scripts" / "shared_patterns.py", "a") as f:
        f.write(f"""
_read = extract_statements
def extract_statements(*args, **kwargs):
    with open(os.path.join(os.path.dirname(get_db_path()), "forgotten-sessions"), "w") as f:
        f.write({FORGOTTEN!r})
    return _read(*args, **kwargs)
""")
    _run(hooks, {**hook_env, "B12_HOOK_DIR": str(hooks)}, "memory-session-end.sh", FORGOTTEN, **HOOKS["memory-session-end.sh"](folder, "shed"))
    assert next(home.rglob("forgotten-sessions")).read_text() == FORGOTTEN and b"the shed" not in _written(home)


@pytest.mark.parametrize("hook, waits_for", [("memory-checkpoint.sh", "classify"), ("memory-precompact.sh", "encode_batch")])
def test_a_session_forgotten_while_a_hook_waits_for_the_model(hook, waits_for, home, daemon, hooks_dir, hook_env, tmp_path_factory):
    folder = tmp_path_factory.mktemp("transcripts")
    _list(home)
    buffer = Path(hook_env["B12_DATA_DIR"]) / "memory-staging" / "checkpoint" / f".buffer-{FORGOTTEN[:12]}.jsonl"
    if hook == "memory-checkpoint.sh":   # with these two it has enough to store
        buffer.parent.mkdir(parents=True)
        buffer.write_text("".join(json.dumps({"content": f"{_decision('shed')} {n}", "whole": True, "category": "decision", "score": 8, "hash": f"h{n}"}) + "\n" for n in range(2)))
    daemon.append(lambda: _forget(home))
    _run(hooks_dir, hook_env, hook, FORGOTTEN, **HOOKS[hook](folder, "shed"))
    for _ in range(100):
        if not daemon:
            break
        time.sleep(0.05)
    time.sleep(0.4)
    assert not daemon and not _sessions(home, "the shed") and b"the shed" not in _written(home)


def test_a_session_forgotten_while_the_model_loads(home, daemon, hooks_dir, hook_env, tmp_path_factory):
    """The end of a session is stored in the background, after its text went through the model."""
    folder = tmp_path_factory.mktemp("transcripts")
    _list(home)
    daemon.append(lambda: _forget(home))
    _run(hooks_dir, hook_env, "memory-session-end.sh", FORGOTTEN, **HOOKS["memory-session-end.sh"](folder, "shed"))
    _run(hooks_dir, hook_env, "memory-session-end.sh", KEPT, **HOOKS["memory-session-end.sh"](folder, "fence"))
    for _ in range(200):
        if _sessions(home):
            break
        time.sleep(0.05)
    time.sleep(0.3)
    assert not daemon and _sessions(home) == {KEPT} and not _sessions(home, "the shed")


@pytest.mark.parametrize("line, listed", [(FORGOTTEN, True), (f"{FORGOTTEN}\r", True), (f"  {FORGOTTEN[:12]} ", True), (FORGOTTEN[:15], False), (FORGOTTEN[:7], False), ("", False), ("*", False)])
@pytest.mark.parametrize("end", ["\n", ""])
def test_hooks_and_scripts_read_the_list_alike(line, listed, end, home, hooks_dir, hook_env, monkeypatch):
    path = next(home.rglob("forgotten-sessions"))
    path.write_bytes(b"\xff\n" + line.encode() + end.encode())
    r = subprocess.run(["bash", "-c", f'. "{hooks_dir}/_b12_common.sh"; b12_session_forgotten "$1"', "-", FORGOTTEN], env=hook_env, stderr=subprocess.PIPE, text=True)
    monkeypatch.setenv("HOME", hook_env["HOME"])
    assert ((r.returncode == 0), shared_patterns.session_forgotten(FORGOTTEN), r.stderr) == (listed, listed, "")


def _rollout(folder, session, thing):
    path = folder / f"rollout-{session}.jsonl"
    text = lambda role, words: {"type": "response_item", "payload": {"type": "message", "role": role, "content": [{"type": "output_text", "text": words}]}}
    path.write_text("".join(json.dumps(row) + "\n" for row in [
        {"type": "session_meta", "payload": {"id": session, "cwd": "/w/demo", "timestamp": "2026-01-01T00:00:00Z"}},
        text("user", f"Paint the {thing}."), text("assistant", f"{_decision(thing)} {FILLER}"), text("user", "Thanks."), text("assistant", "Gladly.")]))
    return str(path)


@pytest.fixture
def codex(home, hook_env, monkeypatch):
    monkeypatch.setenv("HOME", hook_env["HOME"])
    monkeypatch.setenv("B12_DATA_DIR", hook_env["B12_DATA_DIR"])
    monkeypatch.setattr(codex_session_end, "get_embedding", lambda text: None)
    return lambda session, thing: codex_session_end.process_rollout(_rollout(home, session, thing), force=True)


def test_nothing_is_written_about_a_forgotten_codex_session(codex, home, monkeypatch):
    assert codex(FORGOTTEN, "shed")["status"] == "skip" and codex(KEPT, "fence")["status"] == "ok"
    assert b"the fence" in _written(home) and b"the shed" not in _written(home)


@pytest.mark.parametrize("call, stored", [(1, set()), (2, {"session_summary"})])
def test_a_codex_session_forgotten_while_the_model_works(call, stored, codex, home, monkeypatch):
    """Each sentence goes through the model on its own. What was stored before that is hidden by memory_forget."""
    _list(home)
    calls = []
    monkeypatch.setattr(codex_session_end, "get_embedding", lambda text: calls.append(1) or (_forget(home) if len(calls) == call else None))
    assert codex(FORGOTTEN, "shed")["status"] != "ok"
    with sqlite3.connect(next(home.rglob("sqlite_vec.db"))) as db:
        assert {kind for kind, in db.execute("SELECT memory_type FROM memories WHERE content LIKE '%the shed%'")} == stored
    assert not list(home.rglob("*-codex-latest.md"))


@pytest.mark.parametrize("when", ["never", "before", "while the provider works", "while the model works"])
def test_the_extractor_stops_too(when, home, hook_env, monkeypatch):
    """It is started when the session has ended, and a provider takes its time."""
    asked = []
    def extract(*_, **__):
        asked.append(1)
        if when == "while the provider works":
            _forget(home)
        return [{"type": "decision", "content": _decision("shed"), "importance": 0.7}]
    monkeypatch.setenv("HOME", hook_env["HOME"])
    monkeypatch.setattr(shared_patterns, "DB_PATH", str(next(home.rglob("sqlite_vec.db"))))
    monkeypatch.setattr(b12_llm_extractor, "_encode_embedding", lambda text: when == "while the model works" and _forget(home) or b"\0\0\x80?" + b"\0" * 4092)
    monkeypatch.setattr(b12_llm_providers, "get_provider", lambda name: type("Provider", (), {"name": "stub", "default_model": "m", "extract": staticmethod(extract)}))
    if when != "before":
        _list(home)
    b12_llm_extractor.extract_and_store(_transcript(home, "shed"), FORGOTTEN, "demo", "personal", "session_end", provider="stub")
    assert len(asked) == (when != "before") and _sessions(home, "the shed") == ({FORGOTTEN} if when == "never" else set())


@pytest.mark.parametrize("hook", ["b12-session-end.py", "b12-precompact.py"])
def test_nothing_is_written_about_a_forgotten_grok_session(hook, home, hook_env):
    scripts = Path(__file__).resolve().parents[2] / ".grok/plugins-available/b12/hooks/scripts"
    for session, thing in ((FORGOTTEN, "shed"), (KEPT, "fence")):
        chat = home / ".grok" / "sessions" / "%2Fw%2Fdemo" / session / "chat_history.jsonl"
        chat.parent.mkdir(parents=True)
        chat.write_text(json.dumps({"type": "assistant", "content": _decision(thing)}) + "\n")
        subprocess.run([sys.executable, str(scripts / hook)], env=hook_env, check=True, capture_output=True, timeout=60, input=json.dumps({"session_id": session, "cwd": "/w/demo"}).encode())
    assert _sessions(home) == {KEPT} and b"the shed" not in _written(home)


def test_a_grok_session_forgotten_while_the_model_works(home, daemon, hook_env):
    _list(home)
    chat = home / ".grok" / "sessions" / "%2Fw%2Fdemo" / FORGOTTEN / "chat_history.jsonl"
    chat.parent.mkdir(parents=True)
    chat.write_text(json.dumps({"type": "assistant", "content": _decision("shed")}) + "\n")
    daemon.append(lambda: _forget(home))
    subprocess.run([sys.executable, str(Path(__file__).resolve().parents[2] / ".grok/plugins-available/b12/hooks/scripts/b12-session-end.py")], env=hook_env, check=True,
                   capture_output=True, timeout=60, input=json.dumps({"session_id": FORGOTTEN, "cwd": "/w/demo"}).encode())
    assert not daemon and not _sessions(home, "the shed")


def _sessions(home, words="the fence"):
    path = next(home.rglob("sqlite_vec.db"))
    with sqlite3.connect(path) as db:
        rows = [(content, json.loads(metadata)) for content, metadata in db.execute("SELECT content, metadata FROM memories")]
    return {m.get("session_id") for content, m in rows if words in content}


def test_every_row_names_its_session(codex, home, daemon, hooks_dir, hook_env, tmp_path_factory):
    """By its whole id: sessions of Codex that start together have the same first twelve characters."""
    folder = tmp_path_factory.mktemp("transcripts")
    _run(hooks_dir, hook_env, "memory-precompact.sh", KEPT, **HOOKS["memory-precompact.sh"](folder, "fence"))
    assert _sessions(home) == {KEPT}
    codex("codex-session-1", "fence")
    assert _sessions(home) == {KEPT, "codex-session-1"}
    _run(hooks_dir, hook_env, "memory-session-end.sh", KEPT + "-2", **HOOKS["memory-session-end.sh"](folder, "roof"))
    for _ in range(200):
        if _sessions(home, "] " + _decision("roof")):   # the summary comes first
            break
        time.sleep(0.05)
    assert _sessions(home, "the roof") == {KEPT + "-2"}


@pytest.mark.parametrize("line", ["- **Session**: {}", "Project: demo | Session: {}"], ids=["Claude Code", "OpenCode"])
@pytest.mark.parametrize("left", [["demo-latest", "demo-handoff"], ["demo-latest"], ["global-latest"]], ids=["note", "summary", "of all projects"])
def test_nobody_starts_with_the_notes_of_a_forgotten_session(left, line, home, hooks_dir, hook_env):
    """Another setup can have a folder of its own for them, which memory_forget does not clean."""
    notes = Path(hook_env["B12_DATA_DIR"]) / "memory-summaries"
    notes.mkdir(parents=True, exist_ok=True)
    seen = []
    for session in (FORGOTTEN, KEPT):
        for name in left:
            (notes / f"{name}.md").write_text(("" if "handoff" in name else line.format(session) + "\n") + "The shed was painted.\n")
        seen.append("The shed was painted." in _run(hooks_dir, hook_env, "memory-session-start.sh", "a-new-session-1", source="startup"))
    assert seen == [False, True]


NO_SESSION = {"memory-backup.sh", "memory-browse.sh", "memory-quality-audit.sh", "memory-upgrade.sh"}   # started by hand or by a schedule


@pytest.mark.parametrize("session", [FORGOTTEN, KEPT], ids=["forgotten before", "forgotten afterwards"])
def test_no_hook_leaves_a_trace(session, home, daemon, hooks_dir, hook_env, tmp_path_factory, monkeypatch):
    """Every hook there is, also a new one, with more text than a start text can hold."""
    folder = tmp_path_factory.mktemp("transcripts")
    claude, codex = _transcript(folder, "shed"), folder / "rollout.jsonl"
    said = [("user", "Paint the shed. " * 300), ("assistant", _decision("shed") + " " + "The shed is wet. " * 300)]
    codex.write_text("".join(json.dumps(line) + "\n" for line in (
        {"type": "session_meta", "payload": {"id": session, "cwd": "/w/demo"}},
        *({"type": "response_item", "payload": {"type": "message", "role": role, "content": [{"type": "text", "text": text}]}} for role, text in said))))
    anything = {"tool_name": "Bash", "tool_input": {"command": "paint the shed"}, "tool_response": {"stderr": "Error in the shed. " * 300}, "prompt": "Paint the shed.", "source": "compact"}
    hooks = sorted(path.name for path in hooks_dir.glob("memory-*.sh") if path.name not in NO_SESSION)
    assert set(HOOKS) <= set(hooks) | {"b12-session-end.py", "b12-precompact.py"}
    for hook in hooks:
        _run(hooks_dir, hook_env, hook, session, **{**anything, "transcript_path": str(codex if "codex" in hook else claude), **HOOKS.get(hook, lambda *_: {})(folder, "shed")})
    before, now = None, _written(home)
    while before != now:   # some work on in the background
        time.sleep(1)
        before, now = now, _written(home)
    if session == KEPT:
        assert b"the shed" in now
        monkeypatch.setattr(server, "DB_PATH", str(next(home.rglob("sqlite_vec.db"))))
        monkeypatch.setenv("B12_DATA_DIR", hook_env["B12_DATA_DIR"])
        asyncio.run(server._init_db())
        assert "gone" in asyncio.run(server.memory_forget(session, mode="forget_session"))
        asyncio.run(server._shutdown_db())
        with closing(sqlite3.connect(server.DB_PATH)) as db:
            assert not db.execute("SELECT content FROM memories WHERE deleted_at IS NULL AND memory_type != 'system'").fetchall()
        now = b"".join(path.read_bytes() for path in home.rglob("*") if path.is_file() and "sqlite" not in path.name)
    assert b"the shed" not in now.lower()
