"""The weekly job hides what nobody has used for about 14 weeks, but never what was stored on purpose and marked as important.

It hid decisions with the highest importance too, while the README said that no memory ever disappears.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

DAY = 86400
STAYS = {
    "a score of 1.5": ("decision", "proj:demo", {"importance_score": 1.5}),
    "a score of 2": ("general", "", {"importance_score": 2}),
    "the older name of the score": ("learning", "proj:demo", {"importance": 1.5}),
    "a score as text": ("decision", "proj:demo", {"importance_score": "1.5"}),
    "the tag important": ("gotcha", "proj:demo, Important", {}),
    "the tag critical": (None, "critical,proj:demo", {"source": "the docs"}),
    "a macro": ("decision", "proj:demo", {"importance_score": 1.5, "extraction_method": "macro_verbs"}),
}
FADES = {
    "no score": ("decision", "proj:demo", {}),
    "a usual score": ("decision", "proj:demo", {"importance_score": 0.95}),
    "a tag that only begins like it": ("decision", "proj:demo,important-looking", {}),
    "a word for a score": ("decision", "proj:demo", {"importance": "high"}),
    "picked up before a compaction": ("decision", "proj:demo,precompact-save", {"importance_score": 1.5, "source": "precompact"}),
    "picked up at the end of a session": ("decision", "proj:demo", {"importance_score": 1.5, "extraction_method": "regex_v2"}),
}


@pytest.fixture
def store(hook_env):
    path = Path(hook_env["HOME"]) / ("Library/Application Support" if sys.platform == "darwin" else ".local/share") / "mcp-memory/sqlite_vec.db"
    path.parent.mkdir(parents=True)
    logs = Path(hook_env["B12_DATA_DIR"]) / "memory-logs"
    (logs / "feedback.jsonl").write_text('{"ts": 1, "action": "search"}\n' * 5)   # fewer entries, and the job does nothing
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE memories (id INTEGER PRIMARY KEY, content TEXT, content_hash TEXT, tags TEXT, memory_type TEXT, metadata TEXT,"
                   " created_at REAL, last_accessed_at REAL, deleted_at REAL, strength REAL DEFAULT 1.0, valid_until TEXT)")
        for name, (kind, tags, metadata) in {**STAYS, **FADES}.items():
            db.execute("INSERT INTO memories (content, content_hash, tags, memory_type, metadata, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                       (name, name, tags, kind, json.dumps(metadata), time.time() - 10 * DAY))
    return path


def _weeks(store, hooks_dir, env, count):
    """Runs the job as often as in this many weeks; the clock stands still, so the memories get older instead."""
    for _ in range(count):
        with sqlite3.connect(store) as db:
            db.execute(f"UPDATE memories SET created_at = created_at - {7 * DAY}")
        subprocess.run(["bash", str(hooks_dir / "memory-feedback-digest.sh"), "--quiet"], env=env, check=True, capture_output=True, timeout=60)
    with sqlite3.connect(store) as db:
        return {name for name, in db.execute("SELECT content FROM memories WHERE valid_until IS NULL")}


def test_what_is_important_never_leaves_the_search(store, hooks_dir, hook_env):
    assert _weeks(store, hooks_dir, hook_env, 12) == {*STAYS, *FADES}
    assert _weeks(store, hooks_dir, hook_env, 4) == {*STAYS}
    digest = (Path(hook_env["B12_DATA_DIR"]) / "memory-logs" / "feedback-digest.md").read_text()
    assert "Error" not in digest and "not marked as important" in digest


def test_nothing_fades_when_the_job_cannot_tell_what_is_important(store, hooks_dir, hook_env, tmp_path):
    assert _weeks(store, hooks_dir, {**hook_env, "B12_HOOK_DIR": str(tmp_path)}, 16) == {*STAYS, *FADES}
