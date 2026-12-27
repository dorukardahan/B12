"""B12 in Grok: the plugin loads, and the end of a session leaves the same notes as in Claude Code.

The installer copied the plugin and called it installed, but Grok loads nothing from a plugin that its config does
not name. The hooks behind it looked for the transcript themselves and stored single sentences, also those of
subagents. And where Grok ran the hooks of Claude Code, each session replaced the notes of the project by empty ones.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import session_note as sn  # noqa: E402
from test_forgotten_session import FORGOTTEN, KEPT, _list, _sessions, _written, daemon, home  # noqa: E402, F401
from test_installer_leaves_links import _function, _run  # noqa: E402

PLUGIN = ROOT / ".grok" / "plugins-available" / "b12"


# ── The transcript, as Grok 1.0 writes it to updates.jsonl ──

def line(kind, method="session/update", **update):
    return {"timestamp": 1798369015, "timestamp_us": 1798369015061423, "method": method,
            "params": {"sessionId": "g-1", "update": {"sessionUpdate": kind, **update}, "_meta": {"eventId": "g-1-4"}}}


def said(text, kind="agent_message_chunk"):
    return line(kind, content={"type": "text", "text": text})


def typed(text):
    return said(text, "user_message_chunk")


def tool(name, given, title=None):
    return line("tool_call", toolCallId="call_1", title=title or name, rawInput=given,
                _meta={"x.ai/tool": {"version": 1, "name": name, "kind": name, "namespace": "grok_build"}})


HOOK = line("hook_execution", "_x.ai/session/update", event_name="post_tool_use", runs=[{"name": "global/x", "status": {"status": "success"}}])
DONE = line("turn_completed", "_x.ai/session/update", stop_reason="end_turn", usage={"inputTokens": 100})
WOKEN = typed("<system-reminder>\nWhile you were idle, 1 background subagent completed:\nWe decided to paint the wall green.\n</system-reminder>")
SESSION = [
    HOOK, typed("Write the queue file, please."), said("I write the file"), said(" first."),
    tool("write", {"file_path": "/w/shop/queue.py", "content": "QUEUE = 1\n"}), HOOK,
    line("tool_call_update", toolCallId="call_1", status="completed"),
    tool("use_tool", {"tool_name": "B12__memory_store", "tool_input": {"content": "The queue lives in SQLite."}}),
    line("agent_thought_chunk", content={"type": "text", "text": "We decided to think about it."}),
    said("The tests are green. We decided to keep the queue in SQL"), HOOK, said("ite, because one machine needs no broker."), DONE,
    WOKEN, said("Nothing new.\n\nNot done yet:\n- the logs still have to be rotated\n\nShall I do the logs next?"), DONE]


def _texts(rows):
    return [(e["type"], [b.get("text") or (b["name"], b["input"]) for b in e["message"]["content"]]) for e in sn.entries(map(json.dumps, rows))]


def test_the_transcript_is_read_like_one_of_claude_code():
    assert _texts(SESSION) == [
        ("user", ["Write the queue file, please."]), ("assistant", ["I write the file first."]),
        ("assistant", [("Write", {"file_path": "/w/shop/queue.py", "content": "QUEUE = 1\n"})]),
        ("assistant", [("mcp__B12__memory_store", {"content": "The queue lives in SQLite."})]),
        ("assistant", ["The tests are green. We decided to keep the queue in SQLite, because one machine needs no broker."]),
        ("user", [WOKEN["params"]["update"]["content"]["text"]]),
        ("assistant", ["Nothing new.\n\nNot done yet:\n- the logs still have to be rotated\n\nShall I do the logs next?"])]
    assert [sn.typed_text(e) for e in sn.entries(map(json.dumps, SESSION)) if sn.typed_text(e)] == ["Write the queue file, please."]


def test_two_prompts_stay_two_when_the_first_was_stopped():
    rows = [typed("Move the backup."), DONE, typed("Stop, do not move it."), said("Nothing was moved."), DONE]
    assert [sn.typed_text(e) for e in sn.entries(map(json.dumps, rows)) if sn.typed_text(e)] == ["Move the backup.", "Stop, do not move it."]


def test_each_part_of_a_prompt_counts_for_itself():
    """Text beside a picture, and what Grok adds to a prompt."""
    rows = [typed("Look at this."), line("user_message_chunk", content={"type": "image", "data": "x"}), typed("<system-reminder>\nMCP server connected\n</system-reminder>"), said("Yes.")]
    assert [sn.typed_text(e) for e in sn.entries(map(json.dumps, rows))] == ["Look at this.", ""]


@pytest.mark.parametrize("row", [
    "", "not json", "[1]", "{}", '{"params": 1}', '{"params": {"update": 1}}', '{"params": {"update": {}}}', '{"params": {"update": {"sessionUpdate": 3}}}',
    json.dumps(line("agent_message_chunk")), json.dumps(line("agent_message_chunk", content="x")), json.dumps(line("tool_call")),
    json.dumps(line("tool_call", rawInput="x", _meta="y", title=3)), json.dumps(tool("use_tool", {"tool_input": 5})), *(json.dumps({**said("x"), "timestamp": t}) for t in ("soon", None, 1798369015061423, -1e300)), "[" * 100_000])
def test_a_damaged_line_costs_only_itself(row):
    rows = [json.dumps(typed("Move the backup.")), row, json.dumps(said("The backup is on the new disk.")), json.dumps(DONE)]
    found = list(sn.entries(rows))
    assert any("The backup is on the new disk." in str(e) for e in found) and any(sn.typed_text(e).startswith("Move the backup.") for e in found)
    assert all(isinstance(b["input"], dict) and isinstance(b["name"], str) for e in found for b in sn.reply_blocks(e) if b["type"] == "tool_use")


def test_lines_of_the_other_tools_pass_as_they_are():
    rows = [{"type": "user", "message": {"content": "Hi"}}, {"type": "response_item", "payload": {"type": "message"}}, {"type": "human", "message": {"content": "Hi"}}]
    assert list(sn.entries(map(json.dumps, rows))) == rows


# ── The end of a session ────────────────────────────────────

def _end(hook_env, folder, rows, session="g-1", **event):
    path = folder / f"{session}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    event = {"session_id": session, "cwd": "/w/shop", "reason": "shutdown", "transcript_path": str(path), **event}
    r = subprocess.run(["bash", str(ROOT / "hooks" / "memory-session-end.sh")], input=json.dumps(event), env=hook_env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.strip() in ("", "{}"), r
    end = time.time() + 20
    while time.time() < end and list((Path(hook_env["HOME"]) / ".B12" / "memory-logs").glob("embed-*.py")):
        time.sleep(0.05)


def _notes(home, kind="*"):
    return {p.name: p.read_text() for p in (home / ".B12" / "memory-summaries").glob(f"*-{kind}.md")}


def test_a_session_of_grok_leaves_the_notes_every_tool_reads(home, daemon, hook_env):  # noqa: F811
    _end(hook_env, home, SESSION)
    handoff, summary = _notes(home)["shop-handoff.md"], _notes(home)["shop-latest.md"]
    for words in ("Write the queue file, please.", "Nothing new.", "the logs still have to be rotated", "Shall I do the logs next?", "queue.py"):
        assert words in handoff
    assert "- We decided to keep the queue in SQLite, because one machine needs no broker." in summary
    assert "1 stores" in summary and "/w/shop/queue.py" in summary and "User messages**: 1" in summary
    assert "paint the wall" not in handoff + summary and "think about it" not in handoff + summary
    assert _sessions(home, "keep the queue in SQLite") == {"g-1"}


def test_a_session_that_goes_on_is_noted_once(home, daemon, hook_env):  # noqa: F811
    _end(hook_env, home, SESSION)
    _end(hook_env, home, [*SESSION, typed("And the logs?"), said("The logs are rotated. We decided to rotate them every night, because the disk was full twice."), DONE])
    history = _notes(home)["shop-history.md"]
    assert history.count("- **Session**: g-1") == 1 and "every night" in history
    _end(hook_env, home, SESSION, session="g-2")
    assert _notes(home)["shop-history.md"].count("- **Session**: ") == 2


EMPTY = {
    "a Grok session without a word": [HOOK],
    "a Claude Code session without a word": [{"type": "mode", "mode": "normal"}, {"type": "user", "isMeta": True, "message": {"content": "<local-command-caveat>x"}}],
    "a form that is not known": [{"kind": "message", "from": "agent", "words": "We decided to keep it."}],
}


@pytest.mark.parametrize("rows", EMPTY.values(), ids=EMPTY)
def test_a_session_without_a_word_leaves_the_notes_alone(rows, home, daemon, hook_env):  # noqa: F811
    _end(hook_env, home, SESSION, session="g-1")
    before, sessions = _notes(home), _sessions(home, "keep the queue in SQLite")
    _end(hook_env, home, rows, session="g-2")
    assert _notes(home) == before and _sessions(home, "") == sessions == {"g-1"}


def test_a_session_without_a_transcript_does_not_take_the_notes_of_another(home, daemon, hook_env):  # noqa: F811
    _end(hook_env, home, SESSION, session="g-1")
    _end(hook_env, home, [], session="g-2", transcript_path=str(home / "gone.jsonl"))
    assert _sessions(home, "") == {"g-1"}


def test_a_subagent_ends_without_a_note(home, daemon, hook_env):  # noqa: F811
    """Grok ends its session like any other. In the transcript of the main session its answer comes back."""
    _end(hook_env, home, SESSION, subagentType="general-purpose", agent_type="general-purpose")
    assert not _notes(home) and not _sessions(home, "")


def test_grok_left_open_for_an_hour_is_noted_all_the_same(home, daemon, hook_env):  # noqa: F811
    """`shutdown` is all that Grok says, also after /quit. "other" of Claude Code stays an idle session."""
    old = home / "old.jsonl"
    old.write_text("".join(json.dumps(r) + "\n" for r in SESSION))
    os.utime(old, (time.time() - 3700, time.time() - 3700))
    _end(hook_env, home, [], transcript_path=str(old), reason="other")
    assert not _notes(home)
    _end(hook_env, home, [], transcript_path=str(old))
    assert "Write the queue file, please." in _notes(home)["shop-handoff.md"]


def test_nothing_is_written_about_a_forgotten_grok_session(home, daemon, hook_env):  # noqa: F811
    _list(home, FORGOTTEN)
    for session, thing in ((FORGOTTEN, "shed"), (KEPT, "fence")):
        rows = [typed(f"Paint the {thing}."), said(f"We decided to paint the {thing} again, because the old paint came off last winter."), DONE]
        _end(hook_env, home, rows, session=session)
        (home / f"{session}.jsonl").unlink()
    assert _sessions(home, "") == {KEPT} and b"the shed" not in _written(home)


# ── The plugin ──────────────────────────────────────────────

def _commands():
    groups = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
    return {event: [h["command"] for group in groups for h in group["hooks"]] for event, groups in groups.items()}


@pytest.mark.parametrize("event", ["PreCompact", "SessionEnd"])
def test_the_plugin_starts_the_shared_hook_and_does_not_wait(event, tmp_path):
    """Grok stops a hook of a plugin after 1.5 seconds when it quits. The path has a space and an apostrophe."""
    home = tmp_path / "it's a home"
    hooks = home / ".B12" / "hooks"
    (hooks / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "run_detached.py", hooks / "scripts")
    (hooks / "memory-session-end.sh").write_text('#!/bin/bash\ncat > "$HOME/got.tmp"; python3 -c "import os; print(os.getsid(0))" > "$HOME/sid"\nsleep 2\nmv "$HOME/got.tmp" "$HOME/got"\n')
    [command] = _commands()[event]
    sent = {"session_id": "g-1", "text": "ğ" * 200_000}   # more than a pipe holds
    began = time.time()
    r = subprocess.run(["sh", "-c", command], input=json.dumps(sent), env={"HOME": str(home), "PATH": os.environ["PATH"]}, capture_output=True, text=True, timeout=30)
    assert time.time() - began < 1.4 and r.returncode == 0 and r.stdout.strip() == "{}", (time.time() - began, r)
    while not (home / "got").exists() and time.time() - began < 15:
        time.sleep(0.05)
    assert json.loads((home / "got").read_text()) == sent
    assert int((home / "sid").read_text()) != os.getsid(0)   # what ends the session of Grok does not reach it


def test_only_these_two_events_and_nothing_else_in_the_plugin():
    assert set(_commands()) == {"PreCompact", "SessionEnd"}
    assert sorted(str(p.relative_to(PLUGIN)) for p in PLUGIN.rglob("*") if p.is_file() and p.name != ".DS_Store") == ["README.md", "hooks/hooks.json"]


def test_a_hook_that_is_not_there_does_no_harm(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "run_detached.py"), "gone.sh"], input="{}", capture_output=True, text=True, timeout=20,
                       env={"HOME": str(tmp_path), "PATH": ""})
    assert r.returncode == 0 and r.stdout.strip() == "{}" and "gone.sh did not start" in r.stderr


# ── The installer ───────────────────────────────────────────

tomllib = pytest.importorskip("tomllib")
CONFIGS = {
    "empty": ("", '\n[plugins]\nenabled = ["b12"]\n'.lstrip()),
    "no table": ('[cli]\na = 1\n', '[cli]\na = 1\n\n[plugins]\nenabled = ["b12"]\n'),
    "no last line end": ('[cli]\na = 1', '[cli]\na = 1\n\n[plugins]\nenabled = ["b12"]\n'),
    "others": ('[plugins]\nenabled = ["x", "y"]   # mine\n\n[ui]\nyolo = true\n', '[plugins]\nenabled = ["b12", "x", "y"]   # mine\n\n[ui]\nyolo = true\n'),
    "none": ('[plugins]\nenabled = []\n', '[plugins]\nenabled = ["b12"]\n'),
    "over several lines": ('[plugins]   # all of them\nenabled = [\n  "x",   # keep\n]\n', '[plugins]   # all of them\nenabled = ["b12", \n  "x",   # keep\n]\n'),
    "no list yet": ('[plugins]\ndisabled = ["x"]\n[ui]\n', '[plugins]\nenabled = ["b12"]\ndisabled = ["x"]\n[ui]\n'),
    "at the end": ('[ui]\n[plugins]', '[ui]\n[plugins]\nenabled = ["b12"]\n'),
    "only a table below": ('[plugins.x]\na = 1\n', '[plugins.x]\na = 1\n\n[plugins]\nenabled = ["b12"]\n'),
    "the word in another table": ('[ui]\nenabled = ["x"]\n[plugins]\n[tools]\nenabled = [1]\n', '[ui]\nenabled = ["x"]\n[plugins]\nenabled = ["b12"]\n[tools]\nenabled = [1]\n'),
    "windows line ends": ('[plugins]\r\nenabled = ["x"]\r\n', '[plugins]\r\nenabled = ["b12", "x"]\r\n'),
}
LEFT = {
    "is on": ('[plugins]\nenabled = ["x", "b12"]\n', "is switched on"), "is on by its id": ('[plugins]\nenabled = ["user/a1b2/b12"]\n', "is switched on"),
    "switched off": ('[plugins]\nenabled = ["x"]\ndisabled = ["b12"]\n', "is switched off"), "both": ('[plugins]\nenabled = ["b12"]\ndisabled = ["user/a1b2/b12"]\n', "is switched off"),
    "on one line": ('plugins = { enabled = ["x"] }\n', "is not switched on"), "not toml": ('[plugins\nenabled = 1\n', "is not switched on"), "no list": ('[plugins]\nenabled = "all"\n', "is not switched on"),
}


def _config(tmp_path, text):
    path = tmp_path / ".grok" / "config.toml"
    path.parent.mkdir()
    path.write_bytes(text.encode())
    path.chmod(0o600)
    return path


@pytest.mark.parametrize("before, after", CONFIGS.values(), ids=CONFIGS)
def test_the_plugin_is_switched_on(before, after, tmp_path):
    path = _config(tmp_path, before)
    out = _run(tmp_path, "enable_grok_plugin")
    assert path.read_bytes().decode() == after and "is switched on" in out and "WARN" not in out, out
    assert path.stat().st_mode & 0o777 == 0o600 and [p.name for p in path.parent.iterdir()] == ["config.toml"]
    _run(tmp_path, "enable_grok_plugin")
    assert path.read_bytes().decode() == after   # and once is enough


@pytest.mark.parametrize("text, says", LEFT.values(), ids=LEFT)
def test_a_config_that_needs_no_change_or_cannot_take_it_stays(text, says, tmp_path):
    path = _config(tmp_path, text)
    out = _run(tmp_path, "enable_grok_plugin")
    assert path.read_text() == text and says in out and ("WARN" in out) == (says != "is switched on") and "Traceback" not in out, out


def test_looking_changes_nothing(tmp_path):
    path = _config(tmp_path, '[plugins]\nenabled = ["x"]\n')
    assert "off" in _run(tmp_path, "enable_grok_plugin look >/dev/null && echo on || echo off") and path.read_text() == '[plugins]\nenabled = ["x"]\n'


def test_the_installer_replaces_the_old_plugin_and_switches_it_on(tmp_path):
    path = _config(tmp_path, "")
    old = tmp_path / ".grok" / "plugins" / "b12" / "hooks" / "scripts" / "b12-session-end.py"
    old.parent.mkdir(parents=True)
    old.write_text("old\n")
    out = _run(tmp_path, "deploy_grok_plugin", first=_function("enable_grok_plugin"))
    files = {str(p.relative_to(tmp_path / ".grok" / "plugins" / "b12")) for p in (tmp_path / ".grok" / "plugins").rglob("*") if p.is_file() and p.name != ".DS_Store"}
    assert files == {"README.md", "hooks/hooks.json"} and tomllib.loads(path.read_text()) == {"plugins": {"enabled": ["b12"]}}, out


def test_the_policy_goes_to_the_file_grok_reads(tmp_path):
    """It went into AGENTS.md of the checkout, which Grok reads only there."""
    own = ROOT / "AGENTS.md"
    before = own.read_text()
    (tmp_path / ".grok").mkdir()
    rules = tmp_path / ".grok" / "AGENTS.md"
    rules.write_text("# My rules\n")
    for _ in range(2):
        _run(tmp_path, "inject_grok_agents")
    text = rules.read_text()
    assert text.startswith("# My rules\n") and text.count("B12-MEMORY-START") == text.count("B12-MEMORY-END") == text.count("Search B12 only when") == 1
    assert own.read_text() == before and "B12-MEMORY-START" not in before
