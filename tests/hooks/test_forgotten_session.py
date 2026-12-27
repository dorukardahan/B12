"""No hook writes about a session that memory_forget was told to forget, and every row names its session.

A session is mostly forgotten while it runs. The hooks used to write it all down again when it ended, and
memory_forget could not find the sentences they had stored before.
"""
from __future__ import annotations

import base64
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from socketserver import StreamRequestHandler, UnixStreamServer

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import codex_session_end  # noqa: E402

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
    path.with_name("forgotten-sessions").write_text(f"some-other-session\n{FORGOTTEN[:12]}\n")
    return Path(hook_env["HOME"])


@pytest.fixture
def daemon(hook_env, tmp_path_factory):
    """Stands in for the embed daemon, without which the compaction hook stores nothing."""
    class Handler(StreamRequestHandler):
        def handle(self):
            vector = base64.b64encode(b"\0\0\x80?" + b"\0" * 4092).decode()
            texts = json.loads(self.rfile.readline())["texts"]
            self.wfile.write(json.dumps({"ok": True, "embeddings": [vector] * len(texts)}).encode() + b"\n")

    folder = Path(os.environ["B12_EMBED_RUNTIME_DIR"])   # short enough for a socket
    socket = folder / f"b12-embed-{os.getuid()}.sock"
    with UnixStreamServer(str(socket), Handler) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        python = Path(hook_env["HOME"]) / ".local" / "b12-venv" / "bin" / "python3"
        python.parent.mkdir(parents=True)
        python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        python.chmod(0o755)
        yield
        srv.shutdown()
    socket.unlink()


def _transcript(folder, thing):
    path = folder / f"{thing}.jsonl"
    rows = [{"type": "user", "message": {"role": "user", "content": f"Paint the {thing}."}, "origin": {"kind": "human"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": f"{_decision(thing)} {FILLER}"}]}}]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return str(path)


def _decision(thing):
    return f"We decided to paint the {thing} again, because the old paint came off last winter."


HOOKS = {
    "memory-turn-end.sh": lambda folder, thing: {"last_assistant_message": f"{FILLER}\n\n{_decision(thing)}"},
    "memory-subagent-stop.sh": lambda folder, thing: {"last_assistant_message": f"{FILLER}\n\n{_decision(thing)}", "agent_type": "Explore"},
    "memory-checkpoint.sh": lambda folder, thing: {"tool_name": "Write", "tool_input": {"file_path": "notes.md", "content": _decision(thing)}},
    "memory-precompact.sh": lambda folder, thing: {"transcript_path": _transcript(folder, thing)},
    "memory-session-end.sh": lambda folder, thing: {"transcript_path": _transcript(folder, thing), "reason": "clear"},
}


def _run(hooks_dir, env, hook, session, **payload):
    r = subprocess.run(["bash", str(hooks_dir / hook)], env=env, check=True, capture_output=True, text=True, timeout=60,
                       input=json.dumps({"session_id": session, "cwd": "/w/demo", **payload}))
    assert "not found" not in r.stderr, r.stderr


def _written(home):
    """Everything below the home folder: notes, buffers and the store."""
    return b"".join(p.read_bytes() for p in home.rglob("*") if p.is_file() and p.suffix != ".jsonl" or ".buffer-" in p.name)


@pytest.mark.parametrize("hook", HOOKS)
def test_nothing_is_written_about_a_forgotten_session(hook, home, daemon, hooks_dir, hook_env, tmp_path_factory):
    folder = tmp_path_factory.mktemp("transcripts")
    _run(hooks_dir, hook_env, hook, FORGOTTEN, **HOOKS[hook](folder, "shed"))
    _run(hooks_dir, hook_env, hook, KEPT, **HOOKS[hook](folder, "fence"))
    for _ in range(200):   # some of them work in the background
        if b"the fence" in _written(home):
            break
        time.sleep(0.05)
    assert b"the fence" in _written(home) and b"the shed" not in _written(home)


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


def test_nothing_is_written_about_a_forgotten_codex_session(codex, home):
    assert codex(FORGOTTEN, "shed")["status"] == "skip" and codex(KEPT, "fence")["status"] == "ok"
    assert b"the fence" in _written(home) and b"the shed" not in _written(home)


@pytest.mark.parametrize("hook", ["b12-session-end.py", "b12-precompact.py"])
def test_nothing_is_written_about_a_forgotten_grok_session(hook, home, hook_env):
    scripts = Path(__file__).resolve().parents[2] / ".grok/plugins-available/b12/hooks/scripts"
    for session, thing in ((FORGOTTEN, "shed"), (KEPT, "fence")):
        chat = home / ".grok" / "sessions" / "%2Fw%2Fdemo" / session / "chat_history.jsonl"
        chat.parent.mkdir(parents=True)
        chat.write_text(json.dumps({"type": "assistant", "content": _decision(thing)}) + "\n")
        subprocess.run([sys.executable, str(scripts / hook)], env=hook_env, check=True, capture_output=True, timeout=60, input=json.dumps({"session_id": session, "cwd": "/w/demo"}).encode())
    assert _sessions(home) == {KEPT[:12]} and b"the shed" not in _written(home)


def _sessions(home):
    path = next(home.rglob("sqlite_vec.db"))
    with sqlite3.connect(path) as db:
        rows = [(content, json.loads(metadata)) for content, metadata in db.execute("SELECT content, metadata FROM memories")]
    return {(m.get("session_id") or m.get("source_session") or "")[:12] for content, m in rows if "the fence" in content}


def test_every_row_names_its_session(codex, home, daemon, hooks_dir, hook_env, tmp_path_factory):
    folder = tmp_path_factory.mktemp("transcripts")
    _run(hooks_dir, hook_env, "memory-precompact.sh", KEPT, **HOOKS["memory-precompact.sh"](folder, "fence"))
    assert _sessions(home) == {KEPT[:12]}
    codex("codex-session-1", "fence")
    assert _sessions(home) == {KEPT[:12], "codex-sessio"}
