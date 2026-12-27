"""A subagent is shown the memories that belong to its task, and nothing when nobody can tell its task.

The hook searched for "agent:workflow-subagent" when it found no task, and showed each of these agents the same four
lines about the setup of subagents. Two agents started in one message both got the memories for the task of the last one.
"""
from __future__ import annotations

import json
import socket
import subprocess
import tempfile
import threading
from pathlib import Path

import pytest

HIT = {"id": 7, "score": 0.7, "type": "decision", "date": "2026-01-02", "text": "The invoices lie in the Zebra ledger.", "names": ["Zebra"]}


def call(number, task, kind="general-purpose", name="Agent"):
    given = {"description": task, "prompt": f"{task}, and look into the Zebra ledger."} | ({"subagent_type": kind} if kind else {})
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"toolu_{number}", "name": name, "input": given}]}}


def started(number, task, agent):
    """What Claude Code notes at once when the agent works in the background."""
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"toolu_{number}", "content": "Async agent launched."}]},
            "toolUseResult": {"status": "async_launched", "agentId": agent, "description": task, "prompt": f"{task}, and look into the Zebra ledger."}}


def answer(number):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"toolu_{number}", "content": "Done."}]}}


INVOICES, FAQ = "Check the invoices", "Translate the FAQ"
WORKFLOW = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "toolu_9", "name": "Workflow", "input": {"script": "x"}}]}}


@pytest.fixture
def start(hooks_dir, hook_env, tmp_path):
    folder = tempfile.TemporaryDirectory(prefix="b12-", dir="/tmp")   # a socket path has room for about 100 characters
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(f"{folder.name}/b12-embed-{subprocess.check_output(['id', '-u'], text=True).strip()}.sock")
    server.listen(4)
    asked = []

    def serve():
        while True:
            conn, _ = server.accept()
            asked.append(json.loads(conn.makefile().readline()))
            conn.sendall((json.dumps(go.reply) + "\n").encode())
            conn.close()
    threading.Thread(target=serve, daemon=True).start()

    def go(lines, kind="general-purpose", agent="a1"):
        """What the hook shows, and the tasks it asked the daemon about."""
        asked.clear()
        path = tmp_path / "t.jsonl"
        path.write_text("\n".join(line if isinstance(line, str) else json.dumps(line) for line in lines))
        r = subprocess.run(["bash", str(hooks_dir / "memory-subagent-start.sh")], env={**hook_env, "B12_EMBED_RUNTIME_DIR": folder.name}, check=True, capture_output=True,
                           text=True, timeout=60, input=json.dumps({"session_id": "s", "agent_id": agent, "agent_type": kind, "cwd": "/w/demo", "transcript_path": str(path)}))
        return json.loads(r.stdout), [(a["op"], a["prompt"].split("\n")[0], a["project"]) for a in asked]

    go.reply = {"ok": True, "results": [HIT]}
    yield go
    folder.cleanup()


@pytest.mark.parametrize("lines, kind, task", [
    ([call(1, INVOICES), started(1, INVOICES, "a1"), call(2, FAQ), started(2, FAQ, "a2")], "general-purpose", INVOICES),   # two at once, of the same type
    ([call(1, FAQ), started(1, FAQ, "a2"), call(2, INVOICES)], "general-purpose", INVOICES),
    ([call(1, INVOICES)], "general-purpose", INVOICES),
    ([call(1, INVOICES, None)], "opus-default", INVOICES),                              # the type of the setup is taken
    ([call(1, FAQ), answer(1), call(2, INVOICES, name="Task")], "general-purpose", INVOICES),
    ([call(1, INVOICES, "Explore"), call(2, FAQ, "Plan")], "Explore", INVOICES),        # two at once, of different types
    ([call(1, INVOICES), '{"type": "assistant", "message": {"content": [{"ty'], "general-purpose", INVOICES),   # still being written
    ([call(1, INVOICES), call(2, FAQ)], "general-purpose", None),                        # and the session waits for both
    ([call(1, FAQ), answer(1), WORKFLOW], "workflow-subagent", None),
    ([call(1, FAQ), answer(1)], "general-purpose", None),                                # started by another subagent
    ([], "general-purpose", None),
])
def test_only_the_memories_for_its_own_task(lines, kind, task, start):
    shown, asked = start(lines, kind)
    assert asked == ([("prompt_recall", task, "demo")] if task else [])
    assert shown == ({"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext":
                      "B12 memories for this task:\n- [decision|2026-01-02] The invoices lie in the Zebra ledger."}} if task else {})


@pytest.mark.parametrize("kind", ["general-purpose", "Explore"])
def test_the_helper_of_an_agent_does_not_get_its_task(kind, start):
    """While the session waits for an agent, the call that started it stays open, and it is the only one."""
    waits = [call(1, INVOICES, None)]
    assert start(waits)[1] == [("prompt_recall", INVOICES, "demo")]
    assert start(waits, kind, "a2") == ({}, [])
    assert start([*waits, answer(1), call(2, FAQ, None)], kind, "a3")[1] == [("prompt_recall", FAQ, "demo")]


def test_a_long_transcript_with_pictures(start):
    picture = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_0", "content": "A" * 300_000}]}}
    for end in ([call(1, INVOICES), started(1, INVOICES, "a1")], [call(1, INVOICES)]):
        assert start([picture] * 40 + end)[1] == [("prompt_recall", INVOICES, "demo")]


def test_the_note_can_come_a_moment_later(start, tmp_path):
    threading.Timer(0.25, lambda: (tmp_path / "t.jsonl").write_text(json.dumps(started(1, INVOICES, "a1")))).start()
    assert start([])[1] == [("prompt_recall", INVOICES, "demo")]


@pytest.mark.parametrize("reply", [{"ok": True, "results": []}, {"ok": False, "error": "unknown_op: prompt_recall"}, "?"])
def test_nothing_is_shown_when_nothing_fits(reply, start):
    start.reply = reply
    assert start([call(1, INVOICES)])[0] == {}


def test_without_the_daemon_nothing_is_shown(hooks_dir, hook_env, tmp_path):
    (tmp_path / "t.jsonl").write_text(json.dumps(call(1, INVOICES)))
    r = subprocess.run(["bash", str(hooks_dir / "memory-subagent-start.sh")], env={**hook_env, "B12_EMBED_RUNTIME_DIR": str(tmp_path)}, check=True, capture_output=True, text=True,
                       timeout=60, input=json.dumps({"agent_type": "general-purpose", "cwd": "/w/demo", "transcript_path": str(tmp_path / "t.jsonl")}))
    assert json.loads(r.stdout) == {} and not r.stderr and not list(Path(hook_env["B12_DATA_DIR"]).rglob("*.sock"))
