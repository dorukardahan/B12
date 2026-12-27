"""The README sets a second data folder as "B12_DATA_DIR": "~/.B12-work", and Claude Code hands that on as it stands.

Each hook then made a folder with the name "~" in the project, and the notes of its sessions went there.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = json.loads((ROOT / "config" / "settings-template.json").read_text())["hooks"]
HOOKS = sorted({Path(hook["command"]).name for groups in TEMPLATE.values() for group in groups for hook in group["hooks"]}
               | {path.name for path in (ROOT / "hooks").glob("memory-codex-*.sh")} | {"memory-quality-audit.sh", "memory-feedback-digest.sh", "memory-backup.sh"})


@pytest.mark.parametrize("hook", HOOKS)
def test_every_hook_knows_the_home_folder(hook, hooks_dir, hook_env, tmp_path):
    project, transcript = tmp_path / "demo", tmp_path / "t.jsonl"
    project.mkdir()
    transcript.write_text("".join(json.dumps(row) + "\n" for row in (
        {"type": "user", "message": {"role": "user", "content": "Paint the door."}, "origin": {"kind": "human"}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "We decided to paint the door blue, because the red paint is gone. " + "It is dry now. " * 20}]}})))
    payload = {"session_id": "a-session-in-demo", "cwd": str(project), "transcript_path": str(transcript), "source": "startup", "reason": "clear", "prompt": "Which paint is on the door?",
               "last_assistant_message": "We decided to paint the door blue, because the red paint is gone. " * 9, "agent_type": "Explore", "command_name": "goal", "command_args": "paint the door before May",
               "file_path": "/w/CLAUDE.md", "tool_name": {"memory-feedback.sh": "mcp__B12__memory_search", "memory-team-create.sh": "TeamCreate"}.get(hook, "Write"),
               "hook_event_name": "PreToolUse", "tool_input": {"file_path": "/w/notes.md", "content": "We decided to paint the door blue, because the red paint is gone.", "query": "door"}}
    subprocess.run(["bash", str(hooks_dir / hook)], cwd=project, env={**hook_env, "B12_DATA_DIR": "~/.B12-work"}, input=json.dumps(payload),
                   check=hook not in ("memory-backup.sh", "memory-quality-audit.sh"), capture_output=True, text=True, timeout=60)   # these two miss their store
    subprocess.run(["sleep", "0.4"], check=True)   # some of them go on in the background
    assert list(project.iterdir()) == []
    if hook not in ("memory-session-start.sh", "memory-feedback-digest.sh", "memory-tag-enforce.sh", "memory-subagent-start.sh", "memory-proactive-surface.sh", "memory-retrieval.sh"):   # these write nothing here
        assert (Path(hook_env["HOME"]) / ".B12-work").is_dir()
