"""What somebody has marked as important keeps its mark in the store, so that it never leaves the search.

The weekly job is told in tests/hooks/test_fading.py. Here it is about the ways on which a mark, or the memory, got lost.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import consolidation_engine as ce  # noqa: E402
from shared_patterns import IS_IMPORTANT  # noqa: E402
from test_memory_forget import server as b12_server, store  # noqa: E402,F401

PLAIN = "We keep PostgreSQL, because two programs write at once."


def _marked(store):  # noqa: F811
    return [text for text, in store.rows(f"SELECT content FROM memories WHERE deleted_at IS NULL AND {IS_IMPORTANT} ORDER BY id")]


@pytest.mark.parametrize("mark", [1.5, "1.5", 2])
@pytest.mark.parametrize("text", [PLAIN, "Remember that the release needs a signed tag, because the installer checks it.", "Bunu unutma: sürüm etiketi imzalı olmalı, çünkü kurulum onu denetliyor."])
def test_the_words_of_a_memory_do_not_take_its_mark(text, mark, store):  # noqa: F811
    """"Remember" and "unutma" are worth 0.9 by themselves, and that replaced a 1.5."""
    store.add(text, importance_score=mark)
    store.add(f"{text} Again.")   # and give none
    assert _marked(store) == [text]


def test_a_faded_memory_can_be_brought_back(store):  # noqa: F811
    content_hash = store.add(PLAIN)
    fade = "UPDATE memories SET strength = 0.3, last_accessed_at = 1, created_at = 1, valid_until = '2026-01-01T03:00:00+00:00'"
    faded = "SELECT count(*) FROM memories WHERE valid_until IS NOT NULL OR strength <= 0.3 AND COALESCE(last_accessed_at, created_at) < ?"
    with store.opened() as db:
        db.execute(fade)
    store.call("memory_update", content_hash, {"valid_until": None})
    assert store.rows(faded, time.time() - 60) == [(0,)]   # the next weekly job would have hidden it again
    with store.opened() as db:
        db.execute(fade)
    store.add(PLAIN, importance_score=1.5)   # said "Stored memory", and nobody found it
    assert store.rows(faded, time.time() - 60) == [(0,)] and _marked(store) == [PLAIN]


@pytest.mark.parametrize("marks, kept", [((None, None), 1), ((None, 1.5), 2), ((1.5, None), 1), ((1.5, 2), 1)])
def test_the_nightly_job_keeps_the_marked_one_of_two_copies(marks, kept, store):  # noqa: F811
    for n, mark in enumerate(marks, 1):
        store.add(f"{PLAIN} {n}", "learning", **({"importance_score": mark} if mark else {}))
    with store.opened() as db:
        pair = [ce.MemoryRecord(id=i, content_hash=h, content=c, tags=t, memory_type="learning", metadata_str=m, strength=1.0, embedding=None)
                for i, h, c, t, m in db.execute("SELECT id, content_hash, content, tags, metadata FROM memories ORDER BY id")]
        assert ce._apply_dedup(db, *pair) == pair[kept - 1].id
        assert db.execute("SELECT content FROM memories WHERE deleted_at IS NULL").fetchall() == [(f"{PLAIN} {kept}",)]


@pytest.mark.parametrize("daemon, how", [(True, {}), (True, {"mode": "semantic"}), (False, {}), (False, {"stemmed": True}), (False, {"mode": "exact"})])
def test_an_old_important_memory_is_found(daemon, how, store, monkeypatch):  # noqa: F811
    """It was the best match by meaning and stood behind everything that was newer."""
    store.add("The archive with the invoices lies in the bank.", importance_score=1.5)
    store.add("The archive with the other invoices lies in the attic.")
    for n in range(20):
        store.add(f"The gate was painted again on day {n}, and no invoices came.")
    with store.opened() as db:
        db.execute("UPDATE memories SET created_at = created_at - CASE WHEN content LIKE '%archive%' THEN 250 ELSE 30 END * 86400, last_accessed_at = NULL")
    hits = {"ok": True, "results": [{"id": i, "score": 0.75 if i == 1 else 0.45} for i in range(1, 23)]}
    monkeypatch.setattr(b12_server, "daemon_request", lambda op, *_, **__: hits if daemon and op == "semantic_search" else None)
    answer = store.call("memory_search", query="invoices", **how)
    assert "Found 10 memories" in answer and "in the bank" in answer and "in the attic" not in answer
