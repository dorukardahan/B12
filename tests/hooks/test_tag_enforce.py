"""memory_store reads tags only from `metadata`, so the tag hook has to leave them there, as a clean list."""
from __future__ import annotations

import json
import subprocess

import pytest

OWN = ["proj:demo", "user:personal"]


def _run(hooks_dir, hook_env, name, tool_input):
    r = subprocess.run(["bash", str(hooks_dir / name)], env=hook_env, capture_output=True, text=True, timeout=60, input=json.dumps(
        {"tool_name": "mcp__B12__memory_store", "cwd": "/work/demo", "tool_input": tool_input}))
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else None


@pytest.mark.parametrize("tool_input, tags", [
    ({"metadata": {"tags": ["proj:demo"], "type": "decision"}}, OWN),             # the list became one broken string
    ({}, OWN),                                                                    # added where the server does not look
    ({"metadata": {"type": "decision"}}, OWN),
    ({"tags": ["proj:demo", "user:pref"], "metadata": {"type": "decision"}}, ["proj:demo", "user:pref"]),
    ({"tags": "sqlite, proj:other", "metadata": {"tags": "sqlite"}}, ["sqlite", "proj:other", "user:personal"]),
])
def test_tags_end_up_in_the_metadata(tool_input, tags, hooks_dir, hook_env):
    out = _run(hooks_dir, hook_env, "memory-tag-enforce.sh", {"content": "We keep SQLite.", **tool_input})["updatedInput"]
    assert out["content"] == "We keep SQLite." and "tags" not in out
    assert out["metadata"] == {**tool_input.get("metadata", {}), "tags": tags}


@pytest.mark.parametrize("metadata", [{"tags": OWN}, {"tags": "proj:demo, user:pref"}, '{"tags": "proj:demo"}'])
def test_a_complete_call_is_left_alone(metadata, hooks_dir, hook_env):
    assert _run(hooks_dir, hook_env, "memory-tag-enforce.sh", {"content": "We keep SQLite.", "metadata": metadata}) is None


def test_codex_is_reminded_only_when_the_project_tag_is_missing(hooks_dir, hook_env):
    hook = "memory-codex-pre-tool.sh"
    assert _run(hooks_dir, hook_env, hook, {"content": "We keep SQLite.", "metadata": {"tags": ["proj:demo"]}}) is None
    assert '"tags": ["proj:demo"' in _run(hooks_dir, hook_env, hook, {"content": "We keep SQLite.", "tags": ["proj:demo"]})["additionalContext"]


@pytest.mark.parametrize("tags", [["a", "b"], "a, b", '["a", "b"]'])
def test_every_form_of_a_tag_list_is_read(tags, hooks_dir, hook_env):
    out = _run(hooks_dir, hook_env, "memory-tag-enforce.sh", {"content": "We keep SQLite.", "metadata": {"tags": tags}})
    assert out["updatedInput"]["metadata"]["tags"] == ["a", "b", *OWN]
