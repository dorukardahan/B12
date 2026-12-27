"""The end of a session stores its summary and its best sentences in the background, also when others do the same.

Sessions that ended together waited ten seconds for each other and then gave up, and what they had to store was deleted.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from test_forgotten_session import FILLER, daemon, home  # noqa: E402,F401

THINGS = ("door", "fence", "shed", "gate", "roof")


def _decision(session, thing):
    return f"We decided to paint the {thing} of house {session} again, because the old paint came off."


@pytest.fixture
def end(home, daemon, hooks_dir, hook_env, tmp_path):  # noqa: F811
    """Ends sessions, with waits that are at least ten times shorter."""
    hooks = shutil.copytree(hooks_dir, tmp_path / "hooks")
    hook = hooks / "memory-session-end.sh"
    text = hook.read_text()
    for long, short in (("sqlite3.connect(DB_PATH, timeout=10)", "sqlite3.connect(DB_PATH, timeout=1)"), ("busy_timeout=10000", "busy_timeout=1000"), ("time.sleep(5)", "time.sleep(0.1)"), ("tries = 20", "tries = 100")):
        assert long in text
        text = text.replace(long, short)
    hook.write_text(text)

    def go(*sessions, things=THINGS, said=_decision, hook="memory-session-end.sh", wait=True):
        running = []
        for session in sessions:
            path = tmp_path / f"{session}.jsonl"
            replies = [f"{said(session, thing)} {FILLER}" for thing in things]
            path.write_text("".join(json.dumps(row) + "\n" for row in (
                {"type": "user", "message": {"role": "user", "content": "Paint the house."}, "origin": {"kind": "human"}},
                *({"type": "assistant", "message": {"content": [{"type": "text", "text": reply}, {"type": "tool_use", "name": tool, "input": {"file_path": "/w/a.md"}}]}}
                  for reply, tool in zip(replies, ("Edit", "Bash", "WebFetch", "Agent", "Skill"))))))
            running.append(subprocess.Popen(["bash", str(hooks / hook)], env={**hook_env, "B12_HOOK_DIR": str(hooks)}, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            running[-1].stdin.write(json.dumps({"session_id": session, "cwd": "/w/demo", "reason": "clear", "transcript_path": str(path)}).encode())
            running[-1].stdin.close()
        assert [p.wait(timeout=60) for p in running] == [0] * len(running)
        until = time.time() + 60
        while wait and time.time() < until and [*logs.glob("embed-*"), *logs.glob("summary-*")]:
            time.sleep(0.05)
        return [*logs.glob("embed-*"), *logs.glob("summary-*")]

    logs = home / ".B12" / "memory-logs"
    return go


def _rows(home, where="1"):  # noqa: F811
    with closing(sqlite3.connect(next(home.rglob("sqlite_vec.db")))) as db:
        return db.execute(f"SELECT content, json_extract(metadata, '$.session_id'), memory_type, created_at, valid_until FROM memories WHERE {where} ORDER BY id").fetchall()


def _kept(home):  # noqa: F811
    kept = {}
    for content, session, kind, *_ in _rows(home):
        kept.setdefault(session, []).append("summary" if kind == "session_summary" else content.removeprefix("[Decision] "))
    return kept


def test_sessions_that_end_together_keep_everything(end, daemon, home):  # noqa: F811
    """While the model works on one sentence, the store is free for the others."""
    def slow():   # the stand-in for the daemon calls it with each request
        time.sleep(0.05)
        daemon.append(slow)
    daemon.append(slow)
    sessions = [f"session-{n}-that-ends" for n in range(6)]
    assert end(*sessions) == []
    assert _kept(home) == {s: ["summary", *(_decision(s, thing) for thing in THINGS)] for s in sessions}


def test_the_store_is_free_while_the_model_works(end, daemon, home):  # noqa: F811
    answers = []

    def look():
        with closing(sqlite3.connect(next(home.rglob("sqlite_vec.db")), timeout=0, isolation_level=None)) as db:
            try:
                answers.append(db.execute("BEGIN IMMEDIATE") and "free")
            except sqlite3.OperationalError as e:
                answers.append(str(e))
        daemon.append(look)
    daemon.append(look)
    end("session-1-that-ends")
    assert len(answers) > len(THINGS) and set(answers) == {"free"}


def test_a_store_that_is_busy_for_long(end, home):  # noqa: F811
    with closing(sqlite3.connect(next(home.rglob("sqlite_vec.db")), isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        end("session-1-that-ends", wait=False)
        time.sleep(1.5)
        assert _rows(home) == []
    assert end() == [] and _kept(home) == {"session-1-that-ends": ["summary", *(_decision("session-1-that-ends", thing) for thing in THINGS)]}


def test_a_failed_try_gives_the_store_back(end, home):  # noqa: F811
    """It kept its lock while it tried again, so nobody could store anything for minutes, not even itself."""
    with closing(sqlite3.connect(next(home.rglob("sqlite_vec.db")), timeout=4, isolation_level=None)) as db:
        db.execute("CREATE TRIGGER no BEFORE INSERT ON memories WHEN NEW.content LIKE '%fence%' AND NEW.memory_type != 'session_summary' BEGIN SELECT RAISE(ABORT, 'not now'); END")
        end("session-1-that-ends", wait=False)
        time.sleep(1.5)
        db.execute("BEGIN IMMEDIATE")
        db.execute("DROP TRIGGER no")
        db.execute("COMMIT")
    assert end() == [] and sorted(_kept(home)["session-1-that-ends"]) == sorted(["summary", *(_decision("session-1-that-ends", thing) for thing in THINGS)])


def test_a_summary_that_was_left_is_stored_later(end, home):  # noqa: F811
    """The computer was switched off, or the store was busy for minutes. It was deleted half an hour later."""
    left, damaged = home / ".B12/memory-logs/summary-7-session-0-was-cut-off.md", home / ".B12/memory-logs/summary-8-unknown.md"
    text = f"# Session Summary: shop\n- **Setup**: work\n- **Session**: session-0-was-cut-off\n\n## Decisions Made\n- {_decision('zero', 'door')}\n"
    left.write_text(text)
    damaged.write_text(text.replace("session-0-was-cut-off", "unknown"))
    for path in (left, damaged):
        os.utime(path, (1_798_000_000,) * 2)
    assert end("session-1-that-ends", things=()) == []
    rows = _rows(home, "tags LIKE 'proj:shop,user:work,%'")
    assert [(kind, session, created) for _, session, kind, created, _ in rows] == [(kind, "session-0-was-cut-off", 1_798_000_000) for kind in ("session_summary", "decision")]


def test_the_last_end_of_a_session_counts(end, home):  # noqa: F811
    """What an earlier end of the same session left does not replace the newer summary."""
    old = home / ".B12/memory-logs/summary-7-session-1-that-ends.md"
    old.write_text("# Session Summary: demo\n- **Session**: session-1-that-ends\n\nAn old summary of it. " + "It is long. " * 20)
    os.utime(old, (time.time() - 7200,) * 2)
    assert end("session-1-that-ends") == [] and "An old summary" not in _rows(home, "memory_type = 'session_summary'")[0][0]
    # and not when it is found only at the end of another one, also when the newer one was deleted since
    with closing(sqlite3.connect(next(home.rglob("sqlite_vec.db")))) as db, db:
        db.execute("UPDATE memories SET deleted_at = unixepoch() WHERE memory_type = 'session_summary'")
    old.write_text("# Session Summary: demo\n- **Session**: session-1-that-ends\n\nAn old summary of it. " + "It is long. " * 20)
    os.utime(old, (time.time() - 7200,) * 2)
    assert end("session-2-that-ends", things=()) == [] and "An old summary" not in str(_rows(home))


def test_a_session_that_ends_again_while_its_first_end_still_waits(end, home):  # noqa: F811
    """The first one deleted the newer summary, and the store kept the old one."""
    sessions = [f"session-{n}-that-ends" for n in range(5)]
    with closing(sqlite3.connect(next(home.rglob("sqlite_vec.db")), isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        for things in (THINGS[:1], THINGS[:3]):
            end(*sessions, things=things, wait=False)
            time.sleep(0.8)
    assert end() == []
    assert {s: sorted(kept) for s, kept in _kept(home).items()} == {s: sorted(["summary", *(_decision(s, thing) for thing in THINGS[:3])]) for s in sessions}
    assert sum("shed" in row[0] for row in _rows(home, "memory_type = 'session_summary'")) == 5


def test_a_sentence_that_fits_two_sections_is_one_memory(end, home):  # noqa: F811
    end("session-1-that-ends", things=THINGS[:2], said=lambda _, thing: f"Turns out the error in the {thing} was caused by the old config, so we decided to replace it.")
    assert [row[0].split("] ")[1].split(" was")[0] for row in _rows(home, "memory_type != 'session_summary'")] == ["Turns out the error in the door", "Turns out the error in the fence"]


def test_a_sentence_is_stored_once_whichever_hook_comes_first(end, home):  # noqa: F811
    """The compaction hook writes "[error_fix] ..." before it and the end of the session "[Error Fix] ..."."""
    session, fixed = "session-1-that-ends", lambda _, thing: f"The error in the {thing} was caused by a broken hinge."
    end(session, things=THINGS[:2], said=fixed, hook="memory-precompact.sh")
    end(session, things=THINGS[:3], said=fixed)
    end(session, things=THINGS[:3], said=fixed, hook="memory-precompact.sh")
    assert sorted(row[0] for row in _rows(home, "memory_type != 'session_summary'")) == sorted(
        ["[error_fix] The error in the door was caused by a broken hinge.", "[error_fix] The error in the fence was caused by a broken hinge.", "[Error Fix] The error in the shed was caused by a broken hinge."])


def test_a_sentence_that_had_left_the_search_comes_back_and_stays(end, home):  # noqa: F811
    """The next weekly job hid it again, because it did not count as used."""
    end("session-1-that-ends", things=THINGS[:1])
    with closing(sqlite3.connect(next(home.rglob("sqlite_vec.db")))) as db:
        with db:
            db.execute("UPDATE memories SET valid_until = '2026-01-01T03:00:00+00:00', last_accessed_at = 1 WHERE memory_type = 'decision'")
        end("session-1-that-ends", things=THINGS[:1])
        assert db.execute("SELECT valid_until, last_accessed_at > unixepoch() - 60 FROM memories WHERE memory_type = 'decision'").fetchall() == [(None, 1)]


def test_progress_notes_expire_and_lists_of_tools_are_none(end, home):  # noqa: F811
    """Each end of a session put the expiry off again, and added "Used: Edit" and "Modified 1 files"."""
    soon = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    with closing(sqlite3.connect(next(home.rglob("sqlite_vec.db")))) as db, db:
        for text, until in (("The door is half done.", soon), ("The gate is half done.", None)):
            db.execute("INSERT INTO memories (content, content_hash, tags, memory_type, metadata, valid_until) VALUES (?, ?, 'proj:demo', 'progress', '{}', ?)", (text, text, until))
    assert end("session-1-that-ends") == []
    (_, _, _, _, door), (_, _, _, _, gate) = _rows(home, "memory_type = 'progress'")
    assert door == soon and 13 < (datetime.fromisoformat(gate) - datetime.now(timezone.utc)).total_seconds() / 86400 < 14.1


def test_a_left_summary_does_not_expire_new_notes(end, home):  # noqa: F811
    left = home / ".B12/memory-logs/summary-7-session-0-was-cut-off.md"
    left.write_text("# Session Summary: demo\n- **Session**: session-0-was-cut-off\n\n" + "It is long. " * 20)
    os.utime(left, (time.time() - 13 * 86400,) * 2)
    with closing(sqlite3.connect(next(home.rglob("sqlite_vec.db")))) as db, db:
        db.execute("INSERT INTO memories (content, content_hash, tags, memory_type, metadata) VALUES ('The gate is half done.', 'h', 'proj:demo', 'progress', '{}')")
    end("session-1-that-ends", things=())
    assert _rows(home, "memory_type = 'progress'")[0][4] > (datetime.now(timezone.utc) + timedelta(days=13)).isoformat()
