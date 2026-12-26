"""Tags given as the JSON text of a list.

A former version of the tag hook stored the text itself, and no search for one of these tags finds such a memory.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
server = pytest.importorskip("b12_mcp_server")

BROKEN = '[\n  "user:pref",\n  "casing, titles",\n  "critical"\n],proj:web, user:work'


@pytest.mark.parametrize("given, stored", [
    (["a", " b ", ""], "a,b"), ("a, b", "a, b"), (None, ""), ('["a", "b"]', "a,b"), (BROKEN, "user:pref,casing, titles,critical,proj:web,user:work"),
    ("[draft] note", "[draft] note"), ("[1] note,proj:x", "[1] note,proj:x"), ("[1, 2]", "1,2"), ('["a", "proj:x"],proj:x', "a,proj:x"),
    ([None, "a"], "a"), ("[null]", ""), (['["a"', '"b"]', "proj:x"], "a,b,proj:x"), ("[" * 200000, "[" * 200000)], ids=lambda v: str(v)[:30])
def test_a_list_given_as_text_becomes_tags(given, stored):
    assert server._normalize_tags(given) == stored


def test_the_server_repairs_rows_with_the_text_of_a_list(tmp_path):
    db = sqlite3.connect(tmp_path / "store.db")
    db.row_factory = sqlite3.Row
    server._ensure_schema(db)
    db.executemany("INSERT INTO memories (content_hash, content, tags, metadata, created_at, updated_at) VALUES (?, ?, ?, '{}', 1, 1)",
                   [("1", "Titles use sentence case.", BROKEN), ("2", "The port is 80.", "infra,proj:web"), ("3", "A draft.", "[draft],proj:web")])
    server._ensure_schema(db)
    assert [tuple(r) for r in db.execute("SELECT tags, updated_at FROM memories ORDER BY id")] == [
        ("user:pref,casing, titles,critical,proj:web,user:work", 1), ("infra,proj:web", 1), ("[draft],proj:web", 1)]
    assert [r[0] for r in db.execute("SELECT rowid FROM memory_fts WHERE memory_fts MATCH 'tags:critical'")] == [1]


def _store(tmp_path):
    db = sqlite3.connect(tmp_path / "store.db")
    db.row_factory = sqlite3.Row
    server._ensure_schema(db)
    db.execute("INSERT INTO memories (content_hash, content, tags, metadata, created_at) VALUES ('1', 'Titles use sentence case.', ?, '{}', 1)", (BROKEN,))
    db.commit()
    return db


def test_a_row_that_cannot_be_repaired_does_not_stop_the_server(tmp_path):
    db = _store(tmp_path)
    db.execute("DROP TABLE memory_fts_stemmed")   # a store from before this index: it is created empty over the old rows
    db.commit()
    server._ensure_schema(db)
    assert db.execute("SELECT count(*) FROM memories").fetchone()[0] == 1


def test_the_repair_does_not_undo_a_change_made_meanwhile(tmp_path, monkeypatch):
    db, normalize = _store(tmp_path), server._normalize_tags

    def meanwhile(tags):
        db.execute("UPDATE memories SET tags = 'private'")
        return normalize(tags)
    monkeypatch.setattr(server, "_normalize_tags", meanwhile)
    server._ensure_schema(db)
    assert db.execute("SELECT tags FROM memories").fetchone()[0] == "private"
