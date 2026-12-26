"""Tags given as the JSON text of a list, and the topics a project shares with others.

A former version of the tag hook stored the JSON text of the list itself. No search for one of these tags finds such a
memory, and the pieces of the text stood in the start text as "topics".
"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
server = pytest.importorskip("b12_mcp_server")

BROKEN = '[\n  "user:pref",\n  "casing, titles",\n  "critical"\n],proj:web, user:work'


@pytest.mark.parametrize("given, stored", [
    (["a", " b ", ""], "a,b"), ("a, b", "a, b"), (None, ""), ('["a", "b"]', "a,b"), (BROKEN, "user:pref,casing, titles,critical,proj:web,user:work"),
    ("[draft] note", "[draft] note"), ("[1, 2]", "1,2"), ('["a", "proj:x"],proj:x', "a,proj:x")])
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


@pytest.mark.parametrize("tags", [["a", "b"], "a, b", '["a", "b"]'])
def test_the_tag_hook_reads_every_form(tags, hooks_dir, hook_env):
    r = subprocess.run(["bash", str(hooks_dir / "memory-tag-enforce.sh")], env=hook_env, check=True, capture_output=True, text=True, timeout=30, input=json.dumps(
        {"tool_name": "mcp__B12__memory_store", "cwd": "/w/demo", "tool_input": {"content": "x", "metadata": {"tags": tags}}}))
    assert json.loads(r.stdout)["hookSpecificOutput"]["updatedInput"]["metadata"]["tags"] == ["a", "b", "proj:demo", "user:personal"]


def _start(hooks_dir, env, project, memories):
    spec = importlib.util.spec_from_file_location("consolidate_index", hooks_dir / "memory-consolidate.py")
    consolidate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(consolidate)
    index = consolidate.build_cross_project_index([{"content": "We test the api with git.", "tags": t, "memory_type": "decision"} for t in memories])
    (Path(env["B12_DATA_DIR"]) / "memory-summaries" / "cross-project-index.json").write_text(json.dumps({"topics": index}))
    r = subprocess.run(["bash", str(hooks_dir / "memory-session-start.sh")], env=env, check=True, capture_output=True, text=True, timeout=60,
                       input=json.dumps({"session_id": "topics", "source": "startup", "cwd": f"/w/{project}"}))
    text = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
    return text.split("--- CROSS-PROJECT ---\n")[1].split("\n")[0] if "--- CROSS-PROJECT ---" in text else None


HOUSEKEEPING = "decision,checkpoint,2026-12,2026-12-26,source:mcp,type:decision,session-summary,user:work"


def test_the_start_text_names_topics_this_project_shares(hooks_dir, hook_env):
    line = _start(hooks_dir, hook_env, "demo", [
        f"proj:demo,redis,launchd,{HOUSEKEEPING}", f"proj:shop,redis,{HOUSEKEEPING}", "proj:shop,redis,aws", "proj:blog,redis,launchd", "proj:blog,1password"])
    assert line == "redis (in: shop, blog); launchd (in: blog)"


def test_nothing_shared_nothing_shown(hooks_dir, hook_env):
    assert _start(hooks_dir, hook_env, "demo", [f"proj:demo,redis,{HOUSEKEEPING}", f"proj:shop,aws,{HOUSEKEEPING}"]) is None
