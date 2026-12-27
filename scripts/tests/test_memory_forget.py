"""memory_forget does what it says: what it makes private is seen nowhere until somebody restores it.

Two of its modes only set the tag `private`, which nothing read. Every search still showed the memory, and a
session forgotten while it ran was written down again when it ended.
"""
from __future__ import annotations

import asyncio
import gzip
import json
import logging
import sqlite3
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import b12_gc  # noqa: E402
import export_import  # noqa: E402
from write_time_merge import upsert_session_summary  # noqa: E402

server = pytest.importorskip("b12_mcp_server")
sqlite_vec = pytest.importorskip("sqlite_vec")

KEY = "The spare key lies under the blue pot."
SESSION = "session-of-the-blue-pot"


@pytest.fixture
def store(tmp_path, monkeypatch):
    """The tools of the server on a store of their own: call(tool, ...), rows(sql, ...), add(text, ...) -> hash."""
    path, notes = tmp_path / "store.db", tmp_path / "data" / "memory-summaries"
    notes.mkdir(parents=True)
    monkeypatch.setenv("B12_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("B12_DISABLE_FRAGMENT_FILTER", "1")   # short sentences do for these tests
    monkeypatch.setattr(server, "DB_PATH", str(path))
    monkeypatch.setattr(server, "daemon_request", lambda *a, **k: None)

    def call(tool, *args, **kwargs):
        tool = getattr(server, tool)
        return asyncio.run(getattr(tool, "fn", tool)(*args, **kwargs))

    @contextmanager
    def opened():
        with closing(sqlite3.connect(path)) as db, db:
            db.enable_load_extension(True)
            sqlite_vec.load(db)
            yield db

    def rows(sql, *args):
        with opened() as db:
            return db.execute(sql, args).fetchall()

    def add(text, kind="decision", **metadata):
        call("memory_store", text, {"tags": ["proj:demo"], "type": kind, **metadata})
        return rows("SELECT content_hash FROM memories WHERE content = ?", text)[0][0]

    asyncio.run(server._init_db())
    yield SimpleNamespace(call=call, opened=opened, rows=rows, add=add, path=path, notes=notes, forgotten=tmp_path / "forgotten-sessions",
                          live=lambda: [r[0] for r in rows("SELECT content FROM memories WHERE deleted_at IS NULL AND memory_type != 'system' ORDER BY id")])
    asyncio.run(server._shutdown_db())


def test_a_private_memory_is_seen_nowhere(store):
    digest = store.add(KEY)
    tyre = "The spare tyre lies in the cellar."
    store.add(tyre)
    answer = store.call("memory_forget", digest, reason="not for others")
    found = store.call("memory_search", query="spare")
    assert tyre in found and KEY not in found and KEY not in store.call("memory_session_context", "demo")
    assert store.live() == [tyre]
    assert digest in answer and "restore" in answer
    export_import.export_memories(str(store.path), str(store.path.with_name("all.b12")))
    exported = gzip.decompress(store.path.with_name("all.b12").read_bytes()).decode()
    assert tyre in exported and KEY not in exported


WAYS_BACK = {
    "stored again": lambda s, digest: s.call("memory_store", KEY, {"tags": ["proj:demo"]}),
    "undeleted": lambda s, digest: s.call("memory_update", digest, {"deleted_at": None}),
    "imported": lambda s, digest: _import(s, "merge"),
    "imported in place of all": lambda s, digest: _import(s, "replace"),
}


def _import(store, mode):
    archive = store.path.with_name("old.b12")
    archive.write_text("\n".join(json.dumps(r) for r in ({"_type": "manifest", "count": 1, "schema": 1}, {"_type": "memory", "content": KEY, "tags": "proj:demo", "memory_type": "decision"})))
    export_import.import_memories(str(store.path), str(archive), mode)


@pytest.mark.parametrize("way", WAYS_BACK)
def test_only_restore_brings_it_back(way, store):
    digest = store.add(KEY)
    store.call("memory_forget", digest)
    answer = WAYS_BACK[way](store, digest)
    assert store.live() == []
    assert answer is None or "private" in answer and "restore" in answer   # it must not claim that it is stored now
    store.call("memory_forget", digest[:16], mode="restore")   # as the audit row shows it
    assert store.live() == [KEY] and KEY in store.call("memory_search", query="blue pot")
    tags, metadata = store.rows("SELECT tags, metadata FROM memories WHERE content = ?", KEY)[0]
    assert "private" not in tags and "private" not in json.loads(metadata)


def test_a_clean_up_keeps_what_is_private(store):
    digest, other = store.add(KEY), store.add("The old key was thrown away.")
    store.call("memory_forget", digest)
    store.call("memory_delete", other)
    b12_gc.collect(str(store.path), age_days=-1, dry_run=False, vacuum=False, logger=logging.getLogger("test"))
    assert store.rows("SELECT content FROM memories WHERE memory_type != 'system'") == [(KEY,)]


@pytest.mark.parametrize("before", [[], ["memory_forget"], ["memory_delete"]], ids=["visible", "private", "deleted"])
def test_hard_delete_erases_also_what_is_hidden(before, store):
    digest = store.add(KEY)
    others = [f"Key number {n} lies in the drawer." for n in range(3)]
    for text in others:
        store.add(text)
    for tool in before:
        store.call(tool, digest)
    store.call("memory_forget", digest, mode="hard_delete")
    assert store.rows("SELECT COUNT(*) FROM memories WHERE content = ?", KEY) == [(0,)] and store.live() == others
    for index in ("memory_fts", "memory_fts_stemmed", "memory_content_fts"):   # taken off the index twice, its ranks turn NULL
        assert None not in [r[0] for r in store.rows(f"SELECT rank FROM {index} WHERE {index} MATCH 'key'")]


def _session_rows(store):
    """What hooks leave: the summary with the whole id, sentences with its first twelve characters, others by a tag."""
    with store.opened() as db:
        upsert_session_summary(db, session_id=SESSION, content="Summary: the pot was painted.", tags="proj:demo", metadata={}, embedding_bytes=None, now=1.0)
    store.add("The pot was painted blue.", source_session=SESSION[:12])
    store.call("memory_store", "The paint is in the shed.", {"tags": ["proj:demo", f"session:{SESSION}"]})
    store.add("The roof is new.", source_session="another-session"[:12])
    store.call("memory_delete", store.add("The pot was painted red.", source_session=SESSION[:12]))   # wrong, and deleted


@pytest.mark.parametrize("name", [SESSION, SESSION[:12]], ids=["whole id", "as the summary shows it"])
def test_a_forgotten_session(name, store):
    _session_rows(store)
    line = f"- **Session**: {SESSION[:12]}"
    for file, text in {"demo-latest.md": line, "demo-handoff.md": "**Asked last**: paint the pot", "demo-exec.md": "The pot.", "global-latest.md": line,
                       "shop-latest.md": f"- **Session**: another-sess\nIt went on with the work of {SESSION}.", "shop-handoff.md": "**Asked last**: the roof",
                       "demo-history.md": f"# First\n- **Session**: another-sess\n\n<!-- SESSION_BREAK -->\n\n# Second\n{line}"}.items():
        (store.notes / file).write_text(text)
    everything = store.live()
    answer = store.call("memory_forget", name, mode="forget_session")
    visible = [text for text in store.live() if "shed" not in text] if name != SESSION else store.live()   # the tag names the whole id
    assert visible == ["The roof is new."] and "restore" in answer
    assert sorted(p.name for p in store.notes.iterdir()) == ["demo-history.md", "shop-handoff.md", "shop-latest.md"]
    assert (store.notes / "demo-history.md").read_text() == "# First\n- **Session**: another-sess"
    assert store.forgotten.read_text().split() == [name]   # the hooks read this
    store.call("memory_forget", name, mode="restore")
    assert store.live() == everything and store.forgotten.read_text() == ""   # what was deleted before stays deleted


def test_a_session_can_be_forgotten_before_anything_is_stored(store):
    answer = store.call("memory_forget", SESSION, mode="forget_session")
    assert store.forgotten.read_text().split() == [SESSION] and "0 memories" in answer
    store.call("memory_forget", "another-session", mode="forget_session")
    store.call("memory_forget", SESSION, mode="restore")
    assert store.forgotten.read_text().split() == ["another-session"]


@pytest.mark.parametrize("forget", [False, True])
def test_the_log_of_searches_goes_too(forget, store):
    """The server writes down what a connection searched for when it ends. In the daemon each connection has a log of its own."""
    async def connection():
        server._session_tracker_var.set(log := server._new_session_tracker())
        for _ in range(3):
            await server.memory_search(query="blue pot")
        if forget:
            await server.memory_forget(SESSION, mode="forget_session")
        return log
    log = asyncio.run(connection())
    with store.opened() as db:
        server._flush_session_tracker(db, log)
    assert bool([text for text in store.live() if "blue pot" in text]) is not forget


@pytest.mark.parametrize("name", ["", "short", "%" * 12, "../../etc/passwd"])
def test_no_session_is_named_by_accident(name, store):
    _session_rows(store)
    before = store.live()
    store.call("memory_forget", name, mode="forget_session")
    assert store.live() == before and not store.forgotten.exists()


def test_a_private_summary_is_not_written_again(store):
    """The hooks write the summary of a session anew each time it ends."""
    _session_rows(store)
    digest = store.rows("SELECT content_hash FROM memories WHERE memory_type = 'session_summary'")[0][0]
    store.call("memory_forget", digest)
    with store.opened() as db:
        upsert_session_summary(db, session_id=SESSION, content="Summary: the pot was painted. It is dry.", tags="proj:demo", metadata={}, embedding_bytes=None, now=2.0)
    assert not [text for text in store.live() if text.startswith("Summary")]


def test_what_the_former_version_marked_is_hidden(store):
    """It set the tag and wrote an audit row. A tag `private` that somebody chose is no request to hide the memory."""
    marked, chosen = store.add(KEY), store.add("The door of the shed is private.")
    with store.opened() as db:
        db.execute("UPDATE memories SET tags = 'proj:demo,private' WHERE content_hash IN (?, ?)", (marked, chosen))
        done = [db.execute("SELECT id FROM memories WHERE content_hash = ?", (marked,)).fetchone()[0]]
        db.execute("INSERT INTO memories (content, content_hash, tags, memory_type, metadata) VALUES ('[forget-audit] mode=privatize', 'audit', 'forget-audit,system', 'system', ?)",
                   (json.dumps({"mode": "privatize", "affected_ids": done}),))
        server._ensure_schema(db)
    assert store.live() == ["The door of the shed is private."]
    store.call("memory_forget", marked, mode="restore")
    with store.opened() as db:
        server._ensure_schema(db)   # the next start
    assert KEY in store.live()
