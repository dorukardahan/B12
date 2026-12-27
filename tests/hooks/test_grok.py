"""B12 in Grok: the plugin loads, and the end of a session leaves the same notes as in Claude Code.

The installer copied the plugin and called it installed, but Grok loads nothing from a plugin that its config does
not name. The hooks behind it looked for the transcript themselves and stored single sentences, also those of
subagents. And where Grok ran the hooks of Claude Code, each session replaced the notes of the project by empty ones.
"""
from __future__ import annotations

import errno
import fcntl
import hashlib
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
import shared_patterns as sp  # noqa: E402
from test_forgotten_session import FORGOTTEN, KEPT, _list, _sessions, _written, daemon, home  # noqa: E402, F401
from test_installer_leaves_links import _function, _run  # noqa: E402

PLUGIN = ROOT / ".grok" / "plugins-available" / "b12"


# ── The transcript, as Grok 1.0 writes it to updates.jsonl ──

def line(kind, method="session/update", **update):
    return {"timestamp": 1798369015, "timestamp_us": 1798369015061423, "method": method,
            "params": {"sessionId": "g-1", "update": {"sessionUpdate": kind, **update}, "_meta": {"eventId": "g-1-4"}}}


def said(text, kind="agent_message_chunk"):
    return line(kind, content={"type": "text", "text": text})


def typed(text, number=None, **mark):
    row = said(text, "user_message_chunk")
    row["params"]["update"]["_meta"] = {"modelId": "m", **({} if number is None else {"promptIndex": number}), **mark}
    return row


def at(seconds, *rows):
    return [{**row, "timestamp": seconds} for row in rows]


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
        ("assistant", [("Write", {"file_path": "/w/shop/queue.py"})]), ("assistant", [("mcp__B12__memory_store", {})]),
        ("assistant", ["The tests are green. We decided to keep the queue in SQLite, because one machine needs no broker."]),
        ("user", [WOKEN["params"]["update"]["content"]["text"]]),
        ("assistant", ["Nothing new.\n\nNot done yet:\n- the logs still have to be rotated\n\nShall I do the logs next?"])]
    assert [sn.typed_text(e) for e in sn.entries(map(json.dumps, SESSION)) if sn.typed_text(e)] == ["Write the queue file, please."]


def _spoken(rows):
    return [text for _, texts in _texts(rows) for text in texts if isinstance(text, str)]


def _back(number):
    return line("rewind_marker", "_x.ai/session/update", target_prompt_index=number, created_at="2026-12-27T11:35:13+00:00")


BACK = _back(1)
APPLE, BANANA = [typed("Paint the apple.", 0), said("The apple is red."), DONE], [typed("Paint the banana.", 1), said("We decided to keep the banana bent."), DONE]


@pytest.mark.parametrize("rows, left", [
    ([*APPLE, *BANANA, BACK], ["Paint the apple.", "The apple is red."]),
    ([*APPLE, *BANANA, BACK, typed("Paint the cherry.", 1), said("The cherry is dark."), DONE], ["Paint the apple.", "The apple is red.", "Paint the cherry.", "The cherry is dark."]),
    ([*APPLE, *BANANA, typed("Go on.", 2), said("Done."), DONE, BACK], ["Paint the apple.", "The apple is red."]),
    ([*APPLE, *BANANA, typed("Go on.", 2), said("Done."), DONE, BACK, typed("Paint the cherry.", 1), said("First."), said("hm", "agent_thought_chunk"), said("Then."), DONE, typed("Stop.", 2), said("Yes."), DONE, _back(2)],
     ["Paint the apple.", "The apple is red.", "Paint the cherry.", "First.", "Then."]),
    ([*APPLE, typed("Paint the banana.", 1), said("The banana is bent. We decided to"), BACK], ["Paint the apple.", "The apple is red."]),
    ([*APPLE, *BANANA, _back(9)], ["Paint the apple.", "The apple is red.", "Paint the banana.", "We decided to keep the banana bent."]),
], ids=["the last turn", "and then another one", "two turns", "and again", "in the middle of a reply", "to a turn that is not there"])
def test_what_was_taken_back_with_rewind_was_never_said(rows, left):
    assert _spoken(rows) == left


def test_after_a_rewind_the_note_of_the_compaction_before_is_replaced(home, daemon, hook_env):  # noqa: F811
    """The conversation ends earlier then than the note says, but it is the same one."""
    rows = [*at(1_798_300_000, *APPLE), *at(1_798_300_600, *BANANA)]
    _end(hook_env, home, rows)
    assert "banana" in _notes(home)["shop-handoff.md"]
    _end(hook_env, home, [*rows, BACK])
    assert all("banana" not in text for text in _notes(home).values()) and "The apple is red." in _notes(home)["shop-handoff.md"]


def test_when_everything_was_taken_back_the_notes_of_the_session_go(home, daemon, hook_env):  # noqa: F811
    """A note from a compaction, or from before the session was resumed. Not that of another session, and not for a transcript that says nothing."""
    _end(hook_env, home, _about("apple", 1_798_300_000), session="g-0")
    rows = [*at(1_798_300_600, typed("Paint the banana.", 0), said("The banana is bent."), DONE)]
    _end(hook_env, home, rows)
    _end(hook_env, home, [HOOK])
    assert "banana" in _notes(home)["shop-handoff.md"] and "banana" in _notes(home)["shop-history.md"]
    _end(hook_env, home, [*rows, _back(0)], session="g-0")   # another one, that rewound: these are not its notes
    assert "banana" in _notes(home)["shop-handoff.md"]
    _end(hook_env, home, [*rows, _back(0)])
    assert set(_notes(home)) == {"shop-history.md"} and "banana" not in _notes(home)["shop-history.md"]


@pytest.mark.parametrize("reply, left", [
    ("The banana is bent. We decided to wait for the ship, because it brings the p", "The banana is bent."), ("We decided to wait", None),
    ('She said "stop." And th', 'She said "stop."'), ("It is done.", "It is done."), ("x" + "." * 200_000 + "y", None),
    ("It works. We decided to use a queue, e.g. SQLite or Red", "It works."), ("Bitti. Karar verdik, yayın 27. Aralık günü ol", "Bitti.")])
@pytest.mark.parametrize("end", [[line("turn_completed", "_x.ai/session/update", stop_reason="cancelled")], []], ids=["with Ctrl+C", "with the terminal"])
def test_a_reply_that_was_stopped_ends_with_a_whole_sentence(reply, left, end):
    assert _spoken([typed("Paint the banana.", 0), said(reply), *end]) == ["Paint the banana.", *([left] if left else [])]


def test_a_prompt_that_grok_took_back_before_it_answered_was_never_said():
    """Grok writes no line about it: the next prompt gets the same number. The parts of one prompt come in the same moment."""
    first, second = at(1_798_300_000, typed("Delete the apple.", 1)), at(1_798_300_004, typed("Paint the banana.", 1), typed("See b.txt.", 1), said("Done."), DONE)
    assert _texts([*at(1_798_299_000, *APPLE), *first, *second]) == _texts([*at(1_798_299_000, *APPLE), *second])
    assert _texts(second)[0] == ("user", ["Paint the banana.", "See b.txt."])


def test_what_grok_writes_in_the_name_of_the_user_is_not_typed():
    """The monitor tool reports each line that a command prints as a prompt. "!" runs a command."""
    shell = typed(" echo hi")
    shell["params"]["update"]["content"]["_meta"] = {"bash_command": " echo hi"}
    rows = [*APPLE, typed('<monitor-event task_id="1">\n[ticks] 1\n</monitor-event>', 1, syntheticPrompt=True, hideFromScrollback=True), said("I saw it."), DONE, shell, *BANANA]
    assert _spoken(rows) == ["Paint the apple.", "The apple is red.", "I saw it.", "Paint the banana.", "We decided to keep the banana bent."]


def test_a_tool_that_was_refused_changed_nothing():
    rows = [typed("Write it.", 0), tool("write", {"file_path": "/w/a.py"}), line("tool_call_update", toolCallId="call_1", status="failed"), said("It was refused."), DONE]
    assert [b for e in sn.entries(map(json.dumps, rows)) for b in sn.reply_blocks(e)] == [{"type": "text", "text": "It was refused."}]


def test_two_prompts_stay_two_when_the_first_was_stopped():
    rows = [typed("Move the backup."), DONE, typed("Stop, do not move it."), said("Nothing was moved."), DONE]
    assert [sn.typed_text(e) for e in sn.entries(map(json.dumps, rows)) if sn.typed_text(e)] == ["Move the backup.", "Stop, do not move it."]


def test_two_prompts_sent_into_a_turn_stay_two():
    assert [t for t in _texts([typed("Paint the apple.", 0), typed("And the banana.", 1), said("Both are done.")]) if t[0] == "user"] == [("user", ["Paint the apple."]), ("user", ["And the banana."])]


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


def test_the_optional_extraction_with_a_model_reads_it_too(tmp_path):
    import transcript_adapter
    (tmp_path / "updates.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [HOOK, *APPLE]))
    info, messages = transcript_adapter.parse(str(tmp_path / "updates.jsonl"))
    assert [(m.role, m.content) for m in messages] == [("user", "Paint the apple."), ("assistant", "The apple is red.")]


# ── The end of a session ────────────────────────────────────

def _end(hook_env, folder, rows, session="g-1", **event):
    path = folder / f"{session}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    event = {"session_id": session, "cwd": "/w/shop", "reason": "shutdown", "transcript_path": str(path), **event}
    r = subprocess.run(["bash", str(ROOT / "hooks" / "memory-session-end.sh")], input=json.dumps(event), env=hook_env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.strip() in ("", "{}"), r
    _wait(hook_env)


def _wait(hook_env):
    logs, end = Path(hook_env["HOME"]) / ".B12" / "memory-logs", time.time() + 20
    while time.time() < end and [*logs.glob("embed-*"), *logs.glob("summary-*")]:
        time.sleep(0.05)
    assert time.time() < end, "the work in the background did not end, or left its files"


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


def _start(hook_env, folder, session, rows):
    path = folder / f"{session}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    hook = subprocess.Popen(["bash", str(ROOT / "hooks" / "memory-session-end.sh")], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, env=hook_env, text=True)
    hook.stdin.write(json.dumps({"session_id": session, "cwd": "/w/shop", "reason": "shutdown", "transcript_path": str(path)}))
    hook.stdin.close()
    return hook


FRUIT = ("apple", "banana", "cherry", "date", "elderberry")


def _about(fruit, seconds):
    return at(seconds, typed(f"Tell me about the {fruit}.", 0), said(f"We decided to paint the {fruit}, because it looked pale."), DONE)


def test_sessions_that_end_together_do_not_mix(home, daemon, hook_env):  # noqa: F811
    """After /new in Grok all sessions of the terminal end in the same moment. The last conversation is the one to go on with."""
    hooks = [_start(hook_env, home, f"g-{fruit}", _about(fruit, 1_798_300_000 + 60 * n)) for n, fruit in reversed(list(enumerate(FRUIT)))]
    assert [hook.wait(timeout=60) for hook in hooks] == [0] * len(FRUIT)
    _wait(hook_env)
    for fruit in FRUIT:
        assert _sessions(home, f"paint the {fruit}") == {f"g-{fruit}"}
        assert _notes(home)["shop-history.md"].count(f"Tell me about the {fruit}.") == 1
    for name in ("shop-handoff.md", "shop-latest.md", "shop-exec.md", "global-latest.md", "global-exec.md"):
        assert "elderberry" in _notes(home)[name] and "apple" not in _notes(home)[name], name


def test_one_session_at_a_time_writes_the_shared_notes(home, daemon, hook_env):  # noqa: F811
    """Else the history loses one, and the text of two can stand in one file."""
    notes = home / ".B12" / "memory-summaries"
    with sp.notes_lock(home / ".B12"):
        hook, end = _start(hook_env, home, "g-apple", _about("apple", 1_798_300_000)), time.time() + 20
        while time.time() < end and not list((home / ".B12" / "memory-logs").glob("summary-*")):
            time.sleep(0.05)
        time.sleep(0.5)
        assert not list(notes.glob("*.md")) and hook.poll() is None
    assert hook.wait(timeout=30) == 0 and "apple" in _notes(home)["shop-history.md"]


def test_the_note_is_that_of_the_last_conversation_and_not_of_the_last_to_end(home, daemon, hook_env):  # noqa: F811
    """A window that was left open since the morning is closed last."""
    _end(hook_env, home, _about("banana", 1_798_300_600), session="g-2")
    _end(hook_env, home, _about("apple", 1_798_300_000), session="g-1")
    assert "banana" in _notes(home)["shop-handoff.md"] and "banana" in _notes(home)["global-latest.md"]
    assert _sessions(home, "paint the apple") == {"g-1"} and "apple" in _notes(home)["shop-history.md"]
    _end(hook_env, home, [*_about("apple", 1_798_300_000), *at(1_798_300_900, typed("And the pear?", 1), said("The pear is green."), DONE)], session="g-1")
    assert "And the pear?" in _notes(home)["shop-handoff.md"]


def test_work_counts_like_words(home, daemon, hook_env):  # noqa: F811
    """An hour of tool calls after the last sentence is later than a short question in another window."""
    work = [*at(1_798_300_000, typed("Move all files.", 0), said("I start.")), *at(1_798_303_600, tool("write", {"file_path": "/w/shop/a.py"}), DONE)]
    _end(hook_env, home, _about("banana", 1_798_300_600), session="g-2")
    _end(hook_env, home, work, session="g-1")
    assert "Move all files." in _notes(home)["shop-handoff.md"]


@pytest.mark.parametrize("note, stays", [
    ("# Session Summary: shop\n- **Last activity**: 2999-01-01 00:00:00 UTC\n- **Session**: s-0\n", False),   # the clock of the computer was wrong then
    ("# Session Summary: shop\n- **Session**: s-0\n", True)], ids=["from the future", "without a time, and newer than the session"])
def test_a_note_that_another_program_or_clock_wrote(note, stays, home, daemon, hook_env):  # noqa: F811
    latest = home / ".B12" / "memory-summaries" / "shop-latest.md"
    latest.write_text(note)
    _end(hook_env, home, _about("apple", int(time.time()) - 600), session="g-1")
    assert (latest.read_text() == note) is stays


def test_an_older_session_without_an_id_does_not_replace_a_newer_one(home, hook_env):  # noqa: F811
    for fruit, seconds in (("banana", 1_798_300_600), ("apple", 1_798_300_000)):
        _end(hook_env, home, _about(fruit, seconds), session_id=None)
    assert "banana" in _notes(home)["shop-handoff.md"]


def test_a_session_that_is_forgotten_while_it_waits_leaves_nothing(home, daemon, hook_env):  # noqa: F811
    notes, logs = home / ".B12" / "memory-summaries", home / ".B12" / "memory-logs"
    with sp.notes_lock(home / ".B12"):
        hook, end = _start(hook_env, home, "g-apple", _about("apple", 1_798_300_000)), time.time() + 20
        while time.time() < end and not list(logs.glob("summary-*")):
            time.sleep(0.05)
        _list(home, "g-apple")
    assert hook.wait(timeout=30) == 0
    _wait(hook_env)
    assert not list(notes.glob("*.md")) and not _sessions(home, "paint the apple")


def test_notes_are_written_where_there_are_no_locks_and_where_one_is_never_released(tmp_path, monkeypatch):
    start = time.monotonic()
    with sp.notes_lock(tmp_path), sp.notes_lock(tmp_path, seconds=0.2):
        assert 0.2 <= time.monotonic() - start < 2
    monkeypatch.setattr(fcntl, "flock", lambda *_: (_ for _ in ()).throw(OSError(errno.ENOTSUP, "no locks here")))
    with sp.notes_lock(tmp_path):
        pass
    monkeypatch.setitem(sys.modules, "fcntl", None)   # Windows
    with sp.notes_lock(tmp_path):
        assert time.monotonic() - start < 2
    monkeypatch.undo()
    (tmp_path / "a-file").write_text("")
    with sp.notes_lock(tmp_path / "a-file"):   # no lock can be made there
        assert time.monotonic() - start < 2


def test_a_clock_that_ran_ahead_does_not_keep_the_next_notes_out(home, daemon, hook_env):  # noqa: F811
    _end(hook_env, home, _about("apple", 4_000_000_000), session="g-1")
    time.sleep(1.1)
    _end(hook_env, home, _about("banana", int(time.time())), session="g-2")
    assert "banana" in _notes(home)["shop-handoff.md"]


def test_a_note_that_cannot_be_written_does_not_keep_the_summary_from_the_store(home, daemon, hook_env):  # noqa: F811
    """And a history that is cut in the middle of a letter is mended."""
    _end(hook_env, home, _about("apple", 1_798_300_000), session="g-1")
    history = home / ".B12" / "memory-summaries" / "shop-history.md"
    history.write_bytes(history.read_bytes() + b"\xc4")
    _end(hook_env, home, _about("banana", 1_798_300_600), session="g-2")
    assert _sessions(home, "paint the banana") == {"g-2"} and "banana" in history.read_text()
    history.unlink()
    history.mkdir()
    _end(hook_env, home, _about("cherry", 1_798_301_200), session="g-3")
    assert _sessions(home, "paint the cherry") == {"g-3"} and "cherry" in _notes(home, "handoff")["shop-handoff.md"]


def test_open_work_and_changed_files_of_grok(home, daemon, hook_env):  # noqa: F811
    plan = line("plan", entries=[{"content": "Paint the fence", "status": "completed"}, {"content": "Oil the garden gate", "status": "pending"}, {"content": "Order new hinges", "status": "in_progress"}])
    _end(hook_env, home, [typed("Paint the fence.", 0), line("plan", entries=[{"content": "An older plan", "status": "pending"}]), tool("write", {"file_path": "one.py"}),
                          tool("search_replace", {"file_path": "/w/shop/one.py"}), plan, said("The fence is painted."), DONE])
    handoff, summary = _notes(home)["shop-handoff.md"], _notes(home)["shop-latest.md"]
    assert "Oil the garden gate" in handoff and "Order new hinges" in handoff and "Paint the fence\n" not in handoff and "older plan" not in handoff
    assert "Modified 1 files" in summary and summary.count("one.py") == 1


def test_sessions_without_an_id_stay_apart_in_the_history(home, hook_env):  # noqa: F811
    for n, fruit in enumerate(FRUIT[:3]):
        _end(hook_env, home, _about(fruit, 1_798_300_000 + 60 * n), session_id=None)
    assert [_notes(home)["shop-history.md"].count(f"about the {fruit}.") for fruit in FRUIT[:3]] == [1, 1, 1]


def test_work_without_a_word_is_noted(home, daemon, hook_env):  # noqa: F811
    """A slash command alone is no request, but what was done after it counts."""
    rows = [{"type": "user", "message": {"content": "<command-name>/deploy</command-name>"}}, {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": "/w/shop/a.py"}}]}}]
    _end(hook_env, home, rows)
    assert "/w/shop/a.py" in _notes(home)["shop-latest.md"]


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


def test_what_goes_wrong_in_the_background_stands_in_the_error_log(tmp_path):
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    (hooks / "hook.sh").write_text("echo 'the disk is full' >&2\n")
    for _ in range(2):
        subprocess.run([sys.executable, str(ROOT / "scripts" / "run_detached.py"), "hook.sh"], input="{}", text=True, timeout=30, check=True,
                       env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), "B12_HOOK_DIR": str(hooks), "B12_DATA_DIR": str(tmp_path / "data")})
    log, end = tmp_path / "data" / "memory-logs" / "memory-errors.log", time.time() + 20
    while time.time() < end and (not log.exists() or log.read_text().count("\n") < 2):
        time.sleep(0.05)
    assert log.read_text() == "the disk is full\n" * 2


def test_a_hook_that_is_not_there_does_no_harm(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "run_detached.py"), "gone.sh"], input="{}", capture_output=True, text=True, timeout=20,
                       env={"HOME": str(tmp_path), "PATH": ""})
    assert r.returncode == 0 and r.stdout.strip() == "{}" and "gone.sh did not start" in r.stderr


# ── The installer ───────────────────────────────────────────

tomllib = pytest.importorskip("tomllib")
import grok_config  # noqa: E402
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
    "is on": ('[plugins]\nenabled = ["x", "b12"]\n', "is switched on"), "is on by its id": ('[plugins]\nenabled = ["ID"]\n', "is switched on"),
    "switched off": ('[plugins]\nenabled = ["x"]\ndisabled = ["b12"]\n', "is switched off"), "both": ('[plugins]\nenabled = ["b12"]\ndisabled = ["ID"]\n', "is switched off"),
    "on one line": ('plugins = { enabled = ["x"] }\n', "is not switched on"), "not toml": ('[plugins\nenabled = 1\n', "is not switched on"), "no list": ('[plugins]\nenabled = "all but b12"\n', "is not switched on"),
    "very deep": ("x = " + "[" * 3000 + "]" * 3000 + "\n", "is not switched on"),
}


def _id(tmp_path):
    """What Grok writes when the plugin is switched on or off under /plugins."""
    return f"user/{hashlib.sha256(os.path.realpath(tmp_path / '.grok' / 'plugins' / 'b12').encode()).hexdigest()[:8]}/b12"


def _config(tmp_path, text):
    path = tmp_path / ".grok" / "config.toml"
    path.parent.mkdir()
    path.write_bytes(text.replace('"ID"', f'"{_id(tmp_path)}"').encode())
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
    before = path.read_bytes()
    out = _run(tmp_path, "enable_grok_plugin")
    assert path.read_bytes() == before and says in out and ("WARN" in out) == (says != "is switched on") and "Traceback" not in out, out


@pytest.mark.parametrize("text, on", [
    ('[plugins]\nenabled = ["b12"]\n', True), ('\ufeff[plugins]\nenabled = ["b12"]\n', True), ('[plugins]\nenabled = ["ID"]\n', True),
    ('[plugins]\nenabled = ["project/9f8e7d6c/b12"]\n', False), ('[plugins]\nenabled = ["b12"]\ndisabled = ["project/9f8e7d6c/b12"]\n', True),
    ('[plugins]\nenabled = ["b12"]\ndisabled = ["ID"]\n', False), ("", False), ("[plugins\n", False), ("plugins = 3\n", False), ('[plugins]\nenabled = 3\n', False)])
def test_the_installer_says_that_the_plugin_is_on_only_when_grok_loads_it(text, on, tmp_path):
    """Also behind a link, which the installer reads but does not write. Another plugin can have the same name."""
    path = _config(tmp_path, text)
    real = tmp_path / "shared.toml"
    path.rename(real)
    path.symlink_to(real)
    hooks = tmp_path / ".grok" / "plugins" / "b12" / "hooks" / "hooks.json"
    hooks.parent.mkdir(parents=True)
    hooks.write_text("{}")
    before = real.read_bytes()
    out = _run(tmp_path, "verify_grok")
    assert ("and switched on" in out) is on and ("missing, or not switched on" in out) is not on and "links left alone: 0" in out, out
    assert real.read_bytes() == before and path.is_symlink()


MINE = '[mcp_servers.B12]   # mine\n# why\ncommand = "/old"\nargs = [\n  "a",\n]\nx = [\n  ["b"],\n]\n\n[mcp_servers.B12.env]\nB12_DATA_DIR = "~/.B12"\n'
SERVERS = {   # config -> what has to stand in it afterwards, word for word
    "empty": ("", ""), "no last line end": ("[cli]\na = 1", "[cli]\na = 1\n\n[mcp"), "a comment alone": ("# mine", "# mine\n\n[mcp"),
    "in the middle": (f'[cli]\na = 1\n\n{MINE}\n# of ui\n[ui]\nb = 2\n', '[cli]\na = 1\n\n[mcp_servers.B12]\n'), "and what stands below": (f"{MINE}\n# of ui\n[ui]\nb = 2\n", '"BAAI/bge-m3"\n\n# of ui\n[ui]\nb = 2\n'),
    "hooks below": (f'{MINE}\n[[hooks.PreToolUse]]\nmatcher = "Bash"\nhooks = [{{ type = "command", command = "/w/guard.sh" }}]\n', '[[hooks.PreToolUse]]\nmatcher = "Bash"\n'),
    "right below": (f"{MINE}[[marketplace.sources]]\nurl = 'x'\n[cli]\na = 1\n", "[[marketplace.sources]]\nurl = 'x'\n[cli]\na = 1\n"),
    "a name in quotes": ('[mcp_servers."B12"]\ncommand = "/old"\n[ui]\nb = 2\n', "[ui]\nb = 2\n"), "a name with blanks": ('[ mcp_servers . B12 ]\ncommand = "/old"\n[ui]\nb = 2\n', "[ui]\nb = 2\n"),
    "other servers": (f'[mcp_servers.a]\ncommand = "a"\n{MINE}[mcp_servers.c]\ncommand = "c"\n', '[mcp_servers.c]\ncommand = "c"\n'), "a server with a longer name": ('[mcp_servers.B12x]\ncommand = "a"\n', '[mcp_servers.B12x]\ncommand = "a"\n'),
    "a byte order mark": ("\ufeff[cli]\na = 1\n", "\ufeff[cli]\na = 1\n"), "windows line ends": ("[cli]\r\na = 1\r\n", '[cli]\r\na = 1\r\n\r\n[mcp_servers.B12]\r\n'),
    "a header in a list": ("[ui]\nx = [\n['mcp_servers.B12'],\n]\n", "x = [\n['mcp_servers.B12'],\n]\n"),
    "rare line breaks in a comment": (f"{MINE}\n# one\u2028two\x85three\n[ui]\nb = 2\n", "# one\u2028two\x85three\n[ui]\n"),
}
UNKNOWN = {
    "on one line": '[mcp_servers]\nB12 = { command = "/old" }\n', "with dots": '[mcp_servers]\nB12.command = "/old"\n', "all on one line": 'mcp_servers = { a = { command = "a" } }\n[ui]\nb = 2\n',
    "a header in a text": '[ui]\nnote = """\n[mcp_servers.B12]\nhello\n"""\n', "a date in the table": "[mcp_servers.B12]\nsince = 2026-12-27\n", "not toml": "[cli\na = 1\n", "a key twice": "[cli]\na = 1\na = 2\n", "servers are a word": 'mcp_servers = "all"\n',
}


@pytest.mark.parametrize("text, stays", SERVERS.values(), ids=SERVERS)
def test_only_the_server_of_b12_changes_in_the_config(text, stays, tmp_path):
    """The installer once took everything out that stood between its own block and the next [table], such as [[hooks.PreToolUse]]."""
    path = _config(tmp_path, text)
    out = _run(tmp_path, "inject_grok_mcp_config")
    new = path.read_bytes().decode()
    before, after = (tomllib.loads(t.removeprefix("\ufeff")) for t in (text, new))
    server = after["mcp_servers"].pop("B12")
    before.setdefault("mcp_servers", {}).pop("B12", None)
    assert after == before and stays in new and "registered" in out and "WARN" not in out, new
    assert server["command"] == sys.executable and server["args"] == [f"{ROOT}/scripts/b12_mcp_server.py"] and server["env"]["B12_DATA_DIR"] == f"{tmp_path}/.B12"
    assert path.stat().st_mode & 0o777 == 0o600 and [p.name for p in path.parent.iterdir()] == ["config.toml"]
    file = path.stat().st_ino
    _run(tmp_path, "inject_grok_mcp_config")
    assert path.read_bytes().decode() == new and path.stat().st_ino == file   # not even written again


@pytest.mark.parametrize("text", UNKNOWN.values(), ids=UNKNOWN)
def test_a_config_in_another_form_stays_and_the_installer_says_so(text, tmp_path):
    path = _config(tmp_path, text)
    out = _run(tmp_path, "inject_grok_mcp_config || echo not done")
    assert path.read_text() == text and "WARN The B12 MCP server could not be written" in out and "not done" in out and "Traceback" not in out, out
    assert ("at line" in out) == (text.startswith("[cli"))   # what is wrong with a file that cannot be read


def test_what_the_user_set_for_the_server_stays(tmp_path):
    path = _config(tmp_path, '[mcp_servers.B12]\ncommand = "/old"\nargs = ["/old"]\ntool_timeout_sec = 600\ntool_timeouts = { memory_refine = 1.5, "a b" = 2 }\n'
                             'env = { HF_HOME = "/big/hf", B12_DATA_DIR = "/big/B12", MCP_EMBEDDING_MODEL = "an-old-one" }\n')
    _run(tmp_path, "inject_grok_mcp_config")
    entry = tomllib.loads(path.read_text())["mcp_servers"]["B12"]
    assert entry["tool_timeouts"] == {"memory_refine": 1.5, "a b": 2} and entry["tool_timeout_sec"] == 600 and entry["command"] == sys.executable
    assert entry["env"] == {"HF_HOME": "/big/hf", "B12_DATA_DIR": "/big/B12", "MCP_EMBEDDING_MODEL": "BAAI/bge-m3", "MCP_MAX_RESPONSE_CHARS": "40000"}


@pytest.mark.parametrize("text", ['disabled_mcp_servers = ["B12"]\n\n[mcp_servers.B12]\ncommand = "/old"\nenabled = false\n', 'disabled_mcp_servers = ["x", "B12"]\n', '[mcp_servers.B12]\nenabled = false\n'],
                         ids=["with grok mcp disable", "before it was installed", "by hand"])
def test_a_server_that_the_user_switched_off_stays_off(text, tmp_path):
    path = _config(tmp_path, text)
    out = _run(tmp_path, "inject_grok_mcp_config || echo not on")
    config = tomllib.loads(path.read_text())
    assert "switched off" in out and "grok mcp enable B12" in out and "not on" in out and "registered in" not in out, out
    assert config.get("disabled_mcp_servers") == tomllib.loads(text).get("disabled_mcp_servers") and config["mcp_servers"]["B12"]["enabled"] is ("false" not in text)
    assert "missing or switched off" in _run(tmp_path, "verify_grok")


@pytest.mark.parametrize("problem", [KeyboardInterrupt, OSError])
def test_no_copy_of_the_config_stays_behind(problem, tmp_path, monkeypatch):
    path = _config(tmp_path, "[cli]\na = 1\n")
    monkeypatch.setattr(grok_config.os, "replace", lambda *_: (_ for _ in ()).throw(problem))
    with pytest.raises(problem):
        grok_config.switch_on(path, tmp_path)
    assert [p.name for p in path.parent.iterdir()] == ["config.toml"] and path.read_text() == "[cli]\na = 1\n"


def test_a_home_with_quotes_in_its_name(tmp_path):
    home_ = tmp_path / 'a "b" \\c\'s'
    home_.mkdir()
    path = _config(home_, "")
    _run(home_, "inject_grok_mcp_config")
    assert tomllib.loads(path.read_text())["mcp_servers"]["B12"]["env"]["B12_DATA_DIR"] == f"{home_}/.B12"


def test_a_link_is_written_through_when_the_user_asks_for_it(tmp_path):
    path = _config(tmp_path, '[plugins]\nenabled = ["x"]\n')
    real = tmp_path / "shared.toml"
    path.rename(real)
    path.symlink_to(real)
    for call in ("inject_grok_mcp_config", "enable_grok_plugin"):
        _run(tmp_path, call, B12_FOLLOW_LINKS="1")
    config = tomllib.loads(real.read_text())
    assert path.is_symlink() and config["plugins"]["enabled"] == ["b12", "x"] and "B12" in config["mcp_servers"]


def test_a_plugin_that_cannot_be_written_is_not_called_installed(tmp_path):
    _config(tmp_path, "")
    folder = tmp_path / ".grok" / "plugins"
    folder.mkdir()
    folder.chmod(0o500)
    out = _run(tmp_path, "deploy_grok_plugin || echo not done", first=_function("enable_grok_plugin"))
    folder.chmod(0o700)
    assert "WARN The B12 Grok plugin could not be written" in out and "not done" in out and "deployed" not in out and "switched on" not in out, out


def test_the_installer_replaces_the_old_plugin_and_switches_it_on(tmp_path):
    path = _config(tmp_path, "")
    old = tmp_path / ".grok" / "plugins" / "b12" / "hooks" / "scripts" / "b12-session-end.py"
    old.parent.mkdir(parents=True)
    old.write_text("old\n")
    checkout = tmp_path / "checkout"   # one that is old enough to have run the scripts of the old plugin
    shutil.copytree(PLUGIN, checkout / PLUGIN.relative_to(ROOT))
    left = checkout / PLUGIN.relative_to(ROOT) / "hooks" / "scripts" / "__pycache__" / "b12-session-end.cpython-314.pyc"
    left.parent.mkdir(parents=True)
    left.write_bytes(b"old")
    (checkout / "scripts").symlink_to(ROOT / "scripts")
    out = _run(tmp_path, "deploy_grok_plugin", first=_function("enable_grok_plugin"), CHECKOUT=str(checkout))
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
