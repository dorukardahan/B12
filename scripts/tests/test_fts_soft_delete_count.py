"""Hiding many rows must not break the ranking of the trigram index.

The installer replaced the server's update trigger by one that fires on a soft delete as well. Each hidden row
was then taken off the index twice, its row count fell too low, and bm25() returned NULL: memory_search swallows
the error and finds less, without a word.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import migrate_v10_13  # noqa: E402

server = pytest.importorskip("b12_mcp_server")


@pytest.fixture
def store(tmp_path):
    db = sqlite3.connect(tmp_path / "store.db")
    db.row_factory = sqlite3.Row
    server._ensure_schema(db)
    db.executemany("INSERT INTO memories (content_hash, content, tags, metadata, created_at) VALUES (?, ?, '', '{}', 1)",
                   [(str(i), f"note {i} about the router") for i in range(60)])
    db.commit()
    yield db
    db.close()


def _hide_some_and_rank(db):
    db.execute("UPDATE memories SET deleted_at = 1 WHERE id > 35")   # 25 of 60 rows
    return _ranks(db)


def _ranks(db):
    return [r[0] for r in db.execute("SELECT rank FROM memory_content_fts WHERE memory_content_fts MATCH 'router'")]


def test_an_upgrade_keeps_the_index_right(store):
    path = store.execute("PRAGMA database_list").fetchone()[2]
    migrate_v10_13.migrate(path)   # install.sh runs it every time
    server._ensure_schema(store)
    ranks = _hide_some_and_rank(store)
    assert len(ranks) == 35 and None not in ranks


@pytest.mark.parametrize("upgrade", ["before", "after"])
def test_erasing_what_is_hidden_keeps_the_index_right(upgrade, store):
    """The delete trigger of older versions took a hidden row off the index a second time. An upgrade repairs the index."""
    for index, trigger in (("memory_content_fts", "memories_fts_ad"), ("memory_fts", "memory_fts_delete")):
        columns = "content" if index == "memory_content_fts" else "content, tags"
        store.execute(f"DROP TRIGGER {trigger}")
        store.execute(f"""CREATE TRIGGER {trigger} AFTER DELETE ON memories BEGIN
            INSERT INTO {index}({index}, rowid, {columns}) VALUES('delete', old.id, {", ".join("old." + c for c in columns.split(", "))}); END""")
    if upgrade == "before":
        server._ensure_schema(store)
    assert None not in _hide_some_and_rank(store)
    store.execute("DELETE FROM memories WHERE deleted_at IS NOT NULL")
    if upgrade == "after":
        assert None in _ranks(store)
        server._ensure_schema(store)
    for index in ("memory_content_fts", "memory_fts", "memory_fts_stemmed"):
        ranks = [r[0] for r in store.execute(f"SELECT rank FROM {index} WHERE {index} MATCH 'router'")]
        assert len(ranks) == 35 and None not in ranks


def test_the_server_repairs_a_store_with_the_double_trigger(store):
    store.execute("DROP TRIGGER memories_fts_au")
    store.execute("""CREATE TRIGGER memories_fts_au AFTER UPDATE ON memories BEGIN
        INSERT INTO memory_content_fts(memory_content_fts, rowid, content) SELECT 'delete', old.id, old.content WHERE old.deleted_at IS NULL;
        INSERT INTO memory_content_fts(rowid, content) SELECT new.id, new.content WHERE new.deleted_at IS NULL;
    END""")
    assert None in _hide_some_and_rank(store)
    server._ensure_schema(store)
    ranks = _ranks(store)
    assert len(ranks) == 35 and None not in ranks
