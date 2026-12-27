"""A key that a client puts into the tags, the metadata or a reason is covered, in whatever form it comes."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_memory_forget import server, store  # noqa: E402,F401

KEY, TEXT = "sk-ant-api03-" + "a1B2c3D4e5" * 5, "The gate is green, because the blue paint is gone."


def _everything(store):  # noqa: F811
    return str(store.rows("SELECT content, tags, metadata FROM memories"))


@pytest.mark.parametrize("metadata", [
    {"tags": ["proj:demo", KEY]}, {"tags": f"proj:demo, {KEY}"}, {"note": f"use {KEY}"}, {"notes": [f"use {KEY}"]}, {"login": {"keys": [{"first": KEY}]}},
    # A password looks like any other word, the name of its field tells
    {"password": "a1B2-Tr0ub4dor&3"}, {"env": {"DB_PASSWORD": "a1B2-Tr0ub4dor&3"}}, {"passwords": {"prod": ["a1B2-Tr0ub4dor&3"]}}, {"api_key": "a1B2c3D4e5F6g7H8"}, {KEY: "the old one"},
], ids=["list of tags", "tags as text", "text", "list", "nested", "password", "nested password", "list of passwords", "api key", "as a name"])
def test_metadata(metadata, store):  # noqa: F811
    store.call("memory_store", TEXT, {"type": "decision", **metadata})
    stored = _everything(store)
    assert "REDACTED" in stored and "a1B2" not in stored
    store.call("memory_update", store.rows("SELECT content_hash FROM memories")[0][0], {"tags": metadata.get("tags", ["proj:demo"]), "metadata": {**metadata, "count": 7, "done": None}})
    stored = _everything(store)
    assert "REDACTED" in stored and "a1B2" not in stored and '"count": 7, "done": null' in stored


@pytest.mark.parametrize("call", [
    lambda s, h: s.call("memory_delete", h, reason=f"It held {KEY}."),
    lambda s, h: s.call("memory_delete", h, hard=True, reason=f"It held {KEY}."),
    lambda s, h: s.call("memory_forget", h, mode="privatize", reason=f"It held {KEY}."),
    lambda s, h: s.call("memory_forget", h, mode="hard_delete", reason=f"It held {KEY}."),
    lambda s, h: s.call("memory_quality", "rate", h, "1", f"It held {KEY}."),
], ids=["delete", "hard delete", "forget", "erase", "rate"])
def test_reasons(call, store):  # noqa: F811
    """The reason for deleting a key can hold the key."""
    call(store, store.add(TEXT))
    assert "It held [REDACTED" in _everything(store) and "a1B2" not in _everything(store)


def test_the_log_of_searches(store):  # noqa: F811
    tracker = {**server._current_session_tracker(), "tool_calls": 3, "search_queries": [f"where is {KEY}"], "stored_count": 0, "start_time": 0, "project": "demo", "forgotten": False}
    with store.opened() as db:
        server._flush_session_tracker(db, tracker)
    assert "Searched: where is [REDACTED" in _everything(store) and "a1B2" not in _everything(store)
