"""The tag hook reads every form of a tag list, and the start text names the topics a project shares with others.

The first eight topics of the alphabet used to stand there, with pieces of JSON text among them.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize("tags", [["a", "b"], "a, b", '["a", "b"]'])
def test_the_tag_hook_reads_every_form(tags, hooks_dir, hook_env):
    r = subprocess.run(["bash", str(hooks_dir / "memory-tag-enforce.sh")], env=hook_env, check=True, capture_output=True, text=True, timeout=30, input=json.dumps(
        {"tool_name": "mcp__B12__memory_store", "cwd": "/w/demo", "tool_input": {"content": "x", "metadata": {"tags": tags}}}))
    assert json.loads(r.stdout)["hookSpecificOutput"]["updatedInput"]["metadata"]["tags"] == ["a", "b", "proj:demo", "user:personal"]


def _start(hooks_dir, env, project, memories, monkeypatch):
    spec = importlib.util.spec_from_file_location("consolidate_index", hooks_dir / "memory-consolidate.py")
    consolidate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(consolidate)
    monkeypatch.setenv("B12_DATA_DIR", env["B12_DATA_DIR"])
    consolidate.generate_cross_project_index([{"content": "We test the api with git.", "tags": t, "memory_type": "decision"} for t in memories])
    return _start_line(hooks_dir, env, project)


def _start_line(hooks_dir, env, project):
    r = subprocess.run(["bash", str(hooks_dir / "memory-session-start.sh")], env=env, check=True, capture_output=True, text=True, timeout=60,
                       input=json.dumps({"session_id": "topics", "source": "startup", "cwd": f"/w/{project}"}))
    text = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
    return text.split("--- CROSS-PROJECT ---\n")[1].split("\n")[0] if "--- CROSS-PROJECT ---" in text else None


HOUSEKEEPING = "decision,Checkpoint,CRITICAL,session-end,2026-12,2026-12-26,source:mcp,type:decision,session-summary,user:work"


def test_the_start_text_names_topics_this_project_shares(hooks_dir, hook_env, monkeypatch):
    line = _start(hooks_dir, hook_env, "demo", [
        f"proj:demo,redis,launchd,{HOUSEKEEPING}", f"proj:shop,Redis,{HOUSEKEEPING}", "proj:shop,redis,aws", "proj:blog,redis,launchd", "proj:blog,1password"], monkeypatch)
    assert line == "redis (in: shop, blog); launchd (in: blog)"


def test_nothing_shared_nothing_shown(hooks_dir, hook_env, monkeypatch):
    assert _start(hooks_dir, hook_env, "demo", [f"proj:demo,redis,{HOUSEKEEPING}", f"proj:shop,aws,{HOUSEKEEPING}"], monkeypatch) is None


def test_the_index_of_a_former_version_is_not_shown(hooks_dir, hook_env):
    (Path(hook_env["B12_DATA_DIR"]) / "memory-summaries" / "cross-project-index.json").write_text(json.dumps({"topics": {'"critical"\n]': {"demo": 1, "shop": 1}}}))
    assert _start_line(hooks_dir, hook_env, "demo") is None
