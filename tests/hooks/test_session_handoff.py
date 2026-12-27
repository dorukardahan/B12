"""What a new session is told about the last one: what the user asked, how it ended, what is open.

The hooks looked for transcript lines of the type `human`. Claude Code writes `user`, and uses that type for tool
results, notifications and compaction summaries too. So the notes said "0 user messages", and the list of open
work was guessed from common words such as "sonra" (after) and "kalan" (remaining).
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import session_note as sn  # noqa: E402
import transcript_adapter  # noqa: E402

HUMAN = {"origin": {"kind": "human"}}


def user(text, **fields):
    return {"type": "user", "message": {"role": "user", "content": text}, **fields}


def queued(text, **fields):
    """A message typed while the agent works."""
    return {"type": "attachment", "attachment": {"type": "queued_command", "prompt": text, "commandMode": "prompt", **HUMAN, **fields}}


def reply(*texts, **fields):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": t} for t in texts]}, **fields}


def task(number, subject, day=20):
    return user([{"type": "tool_result", "tool_use_id": "t", "content": f"Task #{number} created successfully: {subject}"}],
                toolUseResult={"task": {"id": str(number), "subject": subject}}, timestamp=f"2026-01-{day:02}T10:00:00.000Z")


def task_state(number, state):
    return user([{"type": "tool_result", "tool_use_id": "t", "content": f"Updated task #{number} status"}],
                toolUseResult={"success": True, "taskId": str(number), "updatedFields": ["status"], "statusChange": {"from": "pending", "to": state}})


# ── Who said it ─────────────────────────────────────────────

NOT_TYPED = [
    user([{"type": "tool_result", "tool_use_id": "t", "content": "Exit code 1"}], toolUseResult="Error: Exit code 1"),
    user("Base directory for this skill: /skills/review", isMeta=True, sourceToolUseID="t"),
    user("This session is being continued from a previous conversation.", isCompactSummary=True),
    user("Look into the parser.", isSidechain=True),
    user("<task-notification>\n<status>completed</status>", origin={"kind": "task-notification"}),
    user("Please send me your branch name.", origin={"kind": "peer", "from": "other"}),
    user('Another Claude session sent a message: <teammate-message id="x">Done.</teammate-message>'),   # versions without `origin`
    user("<local-command-stdout>Set effort level to high</local-command-stdout>"),
    user("<command-name>/effort</command-name>\n<command-message>effort</command-message>\n<command-args></command-args>"),
    user("<command-name>/model</command-name>\n<command-message>model</command-message>\n<command-args>opus high</command-args>"),
    user("<bash-input>git status</bash-input>"),
    user("[Request interrupted by user for tool use]"),
    queued("<task-notification>\n<status>completed</status>", commandMode="task-notification"),
    queued("Please send me your branch name.", origin={"kind": "peer"}, isMeta=True),
    {"type": "attachment", "attachment": {"type": "file", "content": "notes"}},
    {"type": "assistant", "message": {"content": "We keep SQLite."}},
    {"type": "system", "subtype": "compact_boundary"},
]
TYPED = [
    (user("Move the backup to the new disk.", **HUMAN), "Move the backup to the new disk."),
    (user("Yedeği yeni diske taşı."), "Yedeği yeni diske taşı."),
    ({"type": "human", "message": {"content": "From an adapter."}}, "From an adapter."),
    (queued("Stop, do not publish it before Friday."), "Stop, do not publish it before Friday."),
    (queued([{"type": "text", "text": "[Image #1] Use this one."}, {"type": "image", "source": {}}]), "Use this one."),
    (user([{"type": "image", "source": {}}, {"type": "text", "text": "[Image #2] Why is this red?"}], **HUMAN), "Why is this red?"),
    (user("<command-message>review is running…</command-message>\n<command-name>/review</command-name>\n<command-args>the new parser</command-args>", **HUMAN), "/review the new parser"),
    (user('Check this:\n<pasted_content id="1f">\nThe log ends here.\n</pasted_content id="1f">', **HUMAN), "Check this:\n\nThe log ends here."),
    (user("❯\u00a0continue with the second part", **HUMAN), "continue with the second part"),
    # What the host puts in front of the typed text, in its own block or in the same one
    (user([{"type": "text", "text": "<ide_opened_file>The user opened /w/a.py.</ide_opened_file>"}, {"type": "text", "text": "Rename the job."}]), "Rename the job."),
    (user("<system-reminder>Plan mode is off.</system-reminder>\nDelete the old job."), "Delete the old job."),
    (user("Why does the line hold <command-name>/effort</command-name> here?"), "Why does the line hold <command-name>/effort</command-name> here?"),
]


@pytest.mark.parametrize("line", NOT_TYPED, ids=lambda line: json.dumps(line)[-60:])
def test_only_the_user_is_quoted_as_the_user(line):
    assert sn.typed_text(line) == ""


@pytest.mark.parametrize("line, text", TYPED, ids=[t[:20] for _, t in TYPED])
def test_typed_messages_are_read(line, text):
    assert sn.typed_text(line) == text


def test_the_transcript_adapter_reads_the_same(tmp_path):
    (tmp_path / "t.jsonl").write_text("".join(json.dumps(x) + "\n" for x in [TYPED[0][0], *NOT_TYPED[:-2], TYPED[3][0], reply("We moved it.")]))
    _, messages = transcript_adapter.parse(str(tmp_path / "t.jsonl"))
    assert [(m.role, m.content) for m in messages] == [("user", TYPED[0][1]), ("user", TYPED[3][1]), ("assistant", "We moved it.")]


# ── The note as a whole ─────────────────────────────────────

def _end(hooks_dir, env, tmp_path, *lines):
    """Run the session end hook; returns (handoff, summary)."""
    (tmp_path / "demo").mkdir(exist_ok=True)
    (tmp_path / "t.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    r = subprocess.run(["bash", str(hooks_dir / "memory-session-end.sh")], env=env, capture_output=True, text=True, timeout=60, input=json.dumps(
        {"session_id": "handoff-1", "cwd": str(tmp_path / "demo"), "reason": "clear", "transcript_path": str(tmp_path / "t.jsonl")}))
    assert r.returncode == 0 and "rror" not in r.stderr, r.stderr
    out = Path(env["B12_DATA_DIR"]) / "memory-summaries"
    return (out / "demo-handoff.md").read_text().split("\n", 2)[-1], (out / "demo-latest.md").read_text()


def test_the_handoff_tells_how_the_session_ended(hooks_dir, hook_env, tmp_path):
    handoff, summary = _end(
        hooks_dir, hook_env, tmp_path,
        user("Set up the parser project.", **HUMAN), reply("We decided to use SQLite instead of Redis, because one machine needs no server."),
        task(4, "Rename the old folder", day=1),   # nobody touched it for weeks
        task(1, "Write the parser"), task(2, "Publish the package"), task(3, "Ask for the logo"), task_state(1, "in_progress"), task_state(1, "completed"),
        task_state(3, "deleted"), *NOT_TYPED,
        user("Yes", **HUMAN), user("Now test the parser\nand fix what fails.", **HUMAN), reply("After the tests I will publish the remaining 3 files."),
        queued("Leave the docs alone."),
        reply("( 💊 B12 🧠 : saved to memory ✅ )\n\nThe parser passes all tests. The remaining 11 files are the same as before.\n\n| a | b |\n\n"
              "The version is 1.4 now. Shall I publish it today? I would.", timestamp="2026-01-28T10:00:00.000Z"))
    assert handoff == (
        "**Asked last**:\n  - Set up the parser project.\n  - Now test the parser and fix what fails.\n  - Leave the docs alone.\n"
        "**Last reply** (its opening): The parser passes all tests. The remaining 11 files are the same as before. The version is 1.4 now.\n"
        "**Pending**:\n  - Publish the package\n"
        "**Question to the user**: The version is 1.4 now. Shall I publish it today?")
    assert "- **User messages**: 4" in summary and "- Leave the docs alone." in summary


def test_the_summary_keeps_what_was_decided_last(hooks_dir, hook_env, tmp_path):
    """It took the first five, and then threw out those that say too little. A long session showed how it began, or nothing."""
    said = "We decided to keep the notes on disk {}, because the old one is full."
    lines = [reply(f"The plan is to use disk number {n} for the notes of today.") for n in range(6)] + [reply(said.format(n)) for n in (1, 2, 3, 4, 5, 6, 7, 4)]
    _end(hooks_dir, hook_env, tmp_path, user("Where do the notes go?", **HUMAN), *lines)
    summary = (Path(hook_env["B12_DATA_DIR"]) / "memory-summaries" / "demo-latest.md").read_text()
    section = summary.split("## Decisions Made\n")[1].split("\n\n")[0].split("\n")
    assert section == [f"- {said.format(n)}" for n in (3, 5, 6, 7, 4)]


def test_a_sentence_about_a_key_file_costs_the_summary_nothing(hooks_dir, hook_env, tmp_path):
    """The name of its first line hid all that stood behind it, up to the end of the summary."""
    header = "-----BEGIN " + "PRIVATE KEY-----"
    decided, learned = f"We decided to refuse a file that has {header} as its only line, because it was cut off.", "It turns out that the reader stops at an empty line, because the loop ends there."
    handoff, summary = _end(hooks_dir, hook_env, tmp_path, user(f"What does the reader do after {header} today?", **HUMAN), reply(decided), user("Write the test for it too.", **HUMAN),
                            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t", "name": "Write", "input": {"file_path": "/w/demo/reader.py", "content": "x"}}]}},
                            reply(learned), reply(f"The reader looks for {header} now.\n\nNext step: publish the reader before Friday.\n\nShall I publish it today?"))
    hidden = "[REDACTED:pem_private_key]"
    for text in ("## Decisions Made\n- " + decided.replace(header, hidden), "- " + learned, "## What the user asked", f"What does the reader do after {hidden} today?", "Write the test for it too.", "## Files modified", "reader.py"):
        assert text in summary
    assert f"The reader looks for {hidden} now." in handoff and "publish the reader before Friday" in handoff and "**Question to the user**: Shall I publish it today?" in handoff


def test_a_token_with_many_digits_does_not_stop_the_end_of_a_session(hooks_dir, hook_env, tmp_path):
    """The scrubber never came back, the hook was stopped after 25 seconds, and no note of the session was written."""
    header, token = "-----BEGIN " + "PRIVATE KEY-----", "ZebraBackup" + "20261228012000123456" * 2 + "Z"
    start = time.monotonic()
    handoff, summary = _end(hooks_dir, hook_env, tmp_path, user(f"What does the reader do after {header} in {token}?", **HUMAN), reply(f"We decided to refuse a file with {header} as its only line, because {token} was cut off."))
    assert time.monotonic() - start < 20 and "We decided to refuse a file" in summary and "We decided to refuse a file" in handoff
    notes = Path(hook_env["B12_DATA_DIR"]) / "memory-summaries"
    assert sorted(f.name for f in notes.iterdir()) == ["demo-exec.md", "demo-handoff.md", "demo-history.md", "demo-latest.md", "global-exec.md", "global-latest.md"]


def test_an_answer_nobody_acted_on_is_shown(hooks_dir, hook_env, tmp_path):
    handoff = _end(hooks_dir, hook_env, tmp_path, user("Test the parser again.", **HUMAN), reply("It works. Shall I publish it?"), user("Yes", **HUMAN))[0]
    assert handoff == ("**Asked last**:\n  - Test the parser again.\n  - Yes (no reply yet)\n**Last reply** (its opening): It works.\n"
                       "**Question to the user**: It works. Shall I publish it?")


def test_a_short_answer_nobody_acted_on_is_shown_too(hooks_dir, hook_env, tmp_path):
    """Without it the question still looks open."""
    handoff = _end(hooks_dir, hook_env, tmp_path, user("Test the parser.", **HUMAN), user("ok", **HUMAN), reply("It works. Shall I publish it?"), user("evet", **HUMAN), queued("Leave the docs alone."))[0]
    assert handoff.startswith("**Asked last**:\n  - Test the parser.\n  - evet (no reply yet)\n  - Leave the docs alone. (no reply yet)\n")


@pytest.mark.parametrize("asked, shown", [
    (["Move the backup to the new disk.", "Testleri çalıştır", "evet", "Sürümü yayınla", "ok"], ["Testleri çalıştır", "Sürümü yayınla", "ok"]),
    (["把备份移动到新磁盘并检查日志", "是", "修复登录页面错误", "Fix lint"], ["把备份移动到新磁盘并检查日志", "修复登录页面错误", "Fix lint"]),
    # The long part of a link says nothing, and the latest request gets more room
    (["Read https://example.com/a?v=1 now.", "See https://example.com/b?thread=" + "9" * 40 + " and answer it."], ["Read https://example.com/a?v=1 now.", "See https://example.com/b?… and answer it."]),
    (["First" + " word" * 90, "Fix the login.", "Final" + " word" * 90], ["First" + " word" * 30 + " …", "Fix the login.", "Final" + " word" * 78 + " …"]),
    (["看看https://example.com/issues?id=5这个页面为什么打不开，请修复并且加上测试，然后提交一个新的拉取请求，谢谢你", "Fix lint"], ["看看https://example.com/issues?id=5这个页面为什么打不开，请修复并且加上测试，然后提交一个新的拉取请求，谢谢你", "Fix lint"]),
    # A repeated request counts where it was made last
    (["Go on with this.", "Test the parser.", "Test the writer.", "Test the cache.", "Go on with this."], ["Test the writer.", "Test the cache.", "Go on with this."]),
])
def test_the_last_requests(asked, shown, hooks_dir, hook_env, tmp_path):
    handoff = _end(hooks_dir, hook_env, tmp_path, *[x for a in asked for x in (user(a, **HUMAN), reply("Done with all of it."))])[0]
    assert handoff == "**Asked last**:\n" + "".join(f"  - {s}\n" for s in shown) + "**Last reply** (its opening): Done with all of it."


def test_the_newest_open_work_comes_first(hooks_dir, hook_env, tmp_path):
    handoff = _end(hooks_dir, hook_env, tmp_path, task(1, "Write the parser", day=20), task_state(1, "completed"), task(1, "Write the docs", day=20),
                   *[task(n, f"Old task {n}", day=21) for n in range(2, 8)], task(8, "Newest task", day=22), reply("The backup is moved.\n\nNext step: restart the server before Friday."))[0]
    assert "**Pending** (6 of 9):\n  - Next step: restart the server before Friday.\n  - Newest task\n  - Old task" in handoff
    assert "Write the parser" not in handoff


def test_a_long_note_stays_short(hooks_dir, hook_env, tmp_path):
    lines = _end(hooks_dir, hook_env, tmp_path, *[user(f"Request {n} " + "word " * 90, **HUMAN) for n in range(9)], *[task(n, f"Task {n} " + "word " * 90) for n in range(9)],
                 reply("It works on every machine. " * 400 + "\n\n**Next steps:**\n" + "- Restart the server on the second machine before the night run\n" * 12 + "\n" + "Do you agree with that " * 40 + "?"))[0].split("\n")
    assert "**Pending** (6 of 10):" in lines and len(lines) <= 18 and max(map(len, lines)) < 420   # the start text shows 20 lines
    assert lines[1].startswith("  - Request 6 word") and lines[1].endswith(" word …") and len(lines[1]) < 170 < len(lines[3]) and lines[-1].startswith("**Question to the user**: Do you agree")


def test_messages_of_the_host_are_no_reply(hooks_dir, hook_env, tmp_path):
    host = [{"type": "assistant", "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "You have hit your session limit, it resets at 3pm."}]}},
            reply("No response requested. The helpers were already stopped.")]
    handoff = _end(hooks_dir, hook_env, tmp_path, user("Test the parser.", **HUMAN), reply("The parser passes all tests."), *host,
                   reply("The connection to the server was lost.", isApiErrorMessage=True), reply("The helper read four files.", isSidechain=True))[0]
    assert handoff.endswith("**Last reply** (its opening): The parser passes all tests.")


# Put together here, so that no scanner takes the test for a leak
KEY = "-----BEGIN " + "PRIVATE KEY-----\n" + "MC4CAQAwBQYDK2VwBCIEIFakeFakeFake" * 3 + "\n-----END " + "PRIVATE KEY-----"
LONG_KEY = KEY.replace("Fake" * 3, "Fake" * 150)   # longer than every cut
TOKEN = "gh" + "p_" + "a1B2c3D4e5" * 4


@pytest.mark.parametrize("secret, piece", [(KEY, "FakeFake"), (LONG_KEY, "FakeFake"), ("x " * 54 + TOKEN, "a1B2c3"), ("word " * 10 + "postgres" + "://admin:Sesame77Open@db.example.com/x", "Sesame"),
                                           ("pass" + "word: `Sesame77Open99xx`", "Sesame"), ("**Şifre:** Sesame77Open99xx", "Sesame")], ids=["key", "long key", "token", "address", "code", "bold"])
def test_a_pasted_secret_leaves_no_piece(secret, piece, hooks_dir, hook_env, stored, tmp_path):
    """The texts are cut to a line. A key without its last line looks like no key any more."""
    lines = [user(f"Use this for the server: {secret}", **HUMAN), task(1, f"Install {secret} there"), reply(f"We decided to use {secret} for the server, because it is new.\n\nShall I send {secret} to the others?")]
    _end(hooks_dir, hook_env, tmp_path, *lines)
    texts = {f.name: f.read_text() for f in Path(hook_env["B12_DATA_DIR"]).rglob("*") if f.is_file() and f.suffix in (".md", ".txt")}
    texts["the store"], texts["the start text"] = "\n".join(stored(tmp_path / "t.jsonl")), _after_compaction(hooks_dir, hook_env, tmp_path, lines)[0]
    assert len(texts) >= 8 and "Use this for the server" in texts["the start text"] and "Use this for the server" in texts["demo-latest.md"]
    assert [name for name, text in texts.items() if piece in text] == []


ODD = [[], 7, None, "text", {}, {"type": None}, {"type": "user"}, {"type": "user", "message": "text"}, {"type": "user", "message": {"content": None}},
       {"type": "user", "message": {"content": [None, 7, {"type": "text"}, {"type": "text", "text": None}]}}, {"type": "assistant", "message": None},
       {"type": "assistant", "message": {"content": [None, {"type": "text", "text": None}]}}, {"type": "user", "origin": "x", "message": {"content": {}}},
       {"type": "attachment"}, {"type": "attachment", "attachment": {"type": "queued_command"}},
       {"type": "user", "timestamp": 1700000000, "toolUseResult": {"task": {"id": 5, "subject": 7}}},
       {"type": "user", "timestamp": 1700000000, "toolUseResult": {"task": {"id": 6, "subject": "Publish\nthe \ud83d package"}}},
       {"type": "user", "timestamp": "2026-01-01", "toolUseResult": {"task": {"id": 7, "subject": "Tell the team"}}}, {"type": "user", "toolUseResult": {"taskId": "6", "statusChange": {"to": None}}},
       {"type": "user", "timestamp": "2026-01-02T10:00:00.000Z", "message": {"content": "Look at \ud83d this thing"}}, {"type": "assistant", "message": {"content": [{"type": "text", "text": "Half an emoji: \ud83d here."}]}}]


def _write(tmp_path, lines):
    (tmp_path / "demo").mkdir(exist_ok=True)
    (tmp_path / "t.jsonl").write_text("\n".join(x if isinstance(x, str) else json.dumps(x, ensure_ascii="\\ud83d" in ascii(x)) for x in lines) + "\n", encoding="utf-8", errors="surrogateescape")
    return tmp_path / "t.jsonl"


ODD_AND_GOOD = [*ODD, "{broken", user("Test the parser again.", **HUMAN), reply("We decided to test it on every machine, because one was red.")]


def test_an_odd_line_does_not_end_the_reading(hooks_dir, hook_env, stored, tmp_path):
    path = _write(tmp_path, ODD_AND_GOOD)
    r = subprocess.run(["bash", str(hooks_dir / "memory-session-end.sh")], env=hook_env, capture_output=True, text=True, timeout=60, input=json.dumps(
        {"session_id": "odd-1", "cwd": str(tmp_path / "demo"), "reason": "clear", "transcript_path": str(path)}))
    assert r.returncode == 0 and "rror" not in r.stderr, r.stderr
    for note in ("demo-latest.md", "demo-handoff.md", "demo-history.md"):
        assert "Test the parser again." in (Path(hook_env["B12_DATA_DIR"]) / "memory-summaries" / note).read_text()
    assert stored(path) == ["  [decision] We decided to test it on every machine, because one was red."]
    notes = _after_compaction(hooks_dir, hook_env, tmp_path, ODD_AND_GOOD)[1]
    assert notes[1] == "  - Test the parser again." and notes[-1] == "LAST REPLY (its opening): We decided to test it on every machine, because one was red."


# ── After a compaction ──────────────────────────────────────

def _compact(hooks_dir, env, tmp_path, lines, **payload):
    r = subprocess.run(["bash", str(hooks_dir / "memory-session-start.sh")], env=env, check=True, capture_output=True, text=True, timeout=60,
                       input=json.dumps({"session_id": "s", "source": "compact", "cwd": str(tmp_path / "demo"), "transcript_path": str(_write(tmp_path, lines)), **payload}))
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def _after_compaction(hooks_dir, env, tmp_path, lines, **more):
    """The start text after a compaction, and the lines of the notes in it."""
    state = Path(env["B12_DATA_DIR"]) / "state"
    state.mkdir(exist_ok=True)
    (state / "working-memory-s.json").write_text(json.dumps({"modified_files": ["a.py", "b.py"], "active_files": ["c.py"]}))
    text = _compact(hooks_dir, {**env, **more}, tmp_path, lines)
    assert "MEMORY SYSTEM: Context compacted." in text and "Modified: a.py, b.py" in text and len(text) < 6100
    return text, text.split("--- PRE-COMPACTION SUMMARY ---\n")[1].split("\n--- END PRE-COMPACTION ---")[0].split("\n")


def edit_file(path, tool="Edit"):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": tool, "input": {"file_path": path}}]}}


DECISIONS = [reply(f"Disk {n}: we decided to keep the backup on it, because the old one is full.") for n in range(7)]
SESSION = [TYPED[0][0], *NOT_TYPED, reply("We moved it."), user("yes", **HUMAN), user("/compact", **HUMAN), *DECISIONS,
           reply("The tests of the parser are still running on the second machine, and I am waiting for the result before the next step."),
           user("Test the parser again.", **HUMAN), edit_file(__file__), edit_file("/w/deleted-again.py"),
           reply("The parser passes all tests.\n\n**Next steps:**\n- Tag the release\n\nShall I publish it?"), queued("Leave the docs alone."), queued("And tell the team.")]


def test_the_notes_after_a_compaction(hooks_dir, hook_env, stored, tmp_path):
    """The requests and where the work stands. An older "the tests are running" or a decision of last week would only mislead."""
    assert _after_compaction(hooks_dir, hook_env, tmp_path, SESSION)[1] == [
        "USER REQUESTS: (latest first, the older ones may be done)", "  - And tell the team. (no reply yet)", "  - Leave the docs alone. (no reply yet)", "  - Test the parser again.", f"  - {TYPED[0][1]}", "",
        "LAST REPLY (its opening): The parser passes all tests. Next steps: Tag the release",
        "QUESTION TO THE USER: Shall I publish it?", "",
        "FILES MODIFIED:", f"  - {__file__}"]
    # The latest five statements go to the store
    assert stored(tmp_path / "t.jsonl") == [f"  [decision] Disk {n}: we decided to keep the backup on it, because the old one is full." for n in (6, 5, 4, 3, 2)]
    assert stored(tmp_path / "t.jsonl", agent_id="a1") is None   # a subagent has its own hook


def _touch(hooks_dir, env, session, name, path, count, cwd="/w/demo"):
    """The hook for file tools; it writes in the background, so this waits until the session has `count` files."""
    subprocess.run(["bash", str(hooks_dir / "memory-working-context.sh")], env=env, check=True, capture_output=True, timeout=60, input=json.dumps(
        {"session_id": session, "cwd": str(cwd), "tool_name": name, "tool_input": {"file_path": str(path)}}).encode())
    file = Path(env["B12_DATA_DIR"]) / "state" / f"working-memory-{session[:12]}.json"
    for _ in range(200):
        if file.exists() and len(json.loads(file.read_text())["active_files"]) == count:
            return
        time.sleep(0.05)
    raise AssertionError(f"{file.name} has not {count} files")


def test_each_session_keeps_the_files_it_works_on(hooks_dir, hook_env, tmp_path):
    """All sessions shared one file, and each change of another one emptied it."""
    one, two, demo = "0aa0b0c0-1111-4222-8333-444455556666", "1bb1c1d1-1111-4222-8333-444455556666", tmp_path / "demo"
    for n, name in enumerate(("a1", "a2", "a3"), 1):
        _touch(hooks_dir, hook_env, one, "Edit", demo / f"src/{name}.py", n, cwd=demo)
    _touch(hooks_dir, hook_env, two, "Edit", demo / "b1.py", 1, cwd=demo)
    _touch(hooks_dir, hook_env, one, "Read", demo / "a4.py", 4, cwd=demo)
    _touch(hooks_dir, hook_env, one, "Edit", demo / "src/a1.py", 4, cwd=demo / "src")   # after a "cd" it is still the same file
    text = _compact(hooks_dir, hook_env, tmp_path, SESSION, session_id=one)
    assert "\n  Modified: src/a1.py, src/a3.py, src/a2.py\n  Active: src/a1.py, a4.py, src/a3.py, src/a2.py\n" in text
    assert "\n  Modified: b1.py\n  Active: b1.py\n" in _compact(hooks_dir, hook_env, tmp_path, SESSION, session_id=two)
    assert "WORKING MEMORY" not in _compact(hooks_dir, hook_env, tmp_path, SESSION, session_id="another")


def test_temporary_files_are_no_active_files(hooks_dir, hook_env, tmp_path):
    """In most texts the list held nothing but names such as "bkycfm009.txt", the output of a command."""
    session, home = "2cc2d2e2-1111-4222-8333-444455556666", hook_env["HOME"]
    for path in ("/private/tmp/x/out.txt", "/tmp/out.txt", f"{home}/.claude/projects/-w-demo/1/tool-results/b1.txt", "/w/demo/tool-results/b2.txt"):
        subprocess.run(["bash", str(hooks_dir / "memory-working-context.sh")], env=hook_env, check=True, capture_output=True, timeout=60, input=json.dumps(
            {"session_id": session, "cwd": "/w/demo", "tool_name": "Read", "tool_input": {"file_path": path}}).encode())
    time.sleep(0.3)
    _touch(hooks_dir, hook_env, session, "Read", f"{home}/notes/plan.md", 1)
    _touch(hooks_dir, hook_env, session, "Edit", "/srv/shared/style.css", 2)
    text = _compact(hooks_dir, hook_env, tmp_path, SESSION, session_id=session)
    assert "\n  Modified: /srv/shared/style.css\n  Active: /srv/shared/style.css, ~/notes/plan.md\n" in text


@pytest.mark.parametrize("payload, left", [({}, []), ({"agent_id": "a1"}, ["session-injected-s.txt", "session-tok-s.txt"]), ({"source": "resume"}, ["session-injected-s.txt", "session-tok-s.txt"])])
def test_what_was_shown_before_a_compaction_may_come_again(payload, left, hooks_dir, hook_env, tmp_path):
    """The list of shown memories outlived the context they stood in. That of the session is still there when a subagent is compacted."""
    state = Path(hook_env["B12_DATA_DIR"]) / "state"
    state.mkdir()
    for name in ("session-injected-s.txt", "session-tok-s.txt", "session-injected-other.txt"):
        (state / name).write_text("4711\n")
    _compact(hooks_dir, hook_env, tmp_path, SESSION, **payload)
    assert sorted(p.name for p in state.glob("session-*")) == sorted([*left, "session-injected-other.txt"])


def test_the_notes_name_open_work_and_new_files(hooks_dir, hook_env, tmp_path):
    """The open work of a long reply stands behind its opening. An empty text after the reply is no reply."""
    lines = [user("Test the parser.", **HUMAN), edit_file(__file__, "Write"), reply("The parser is fixed. " + "It reads every file in the folder. " * 20 + "\n\n## Next steps\n- Tag the release\n- Tell the team"), reply("\n\n")]
    notes = _after_compaction(hooks_dir, hook_env, tmp_path, lines)[1]
    assert notes[3].startswith("LAST REPLY (its opening): The parser is fixed. It reads") and notes[4:] == ["OPEN WORK: Next steps: Tag the release; Tell the team", "", "FILES MODIFIED:", f"  - {__file__}"]


def test_the_best_statements_are_stored(stored, tmp_path):
    """Decisions before errors before learnings, the latest first, each once and none that is too short to tell something."""
    learned = [reply(f"We learned that disk {n} is slower than the other ones, because it is old.") for n in range(5)]
    summary = reply("# Session Summary: demo\n\n## Decisions Made\n- We decided to use the third disk for all backups, because it is new.")
    assert stored(_write(tmp_path, [DECISIONS[0], reply("The error was a wrong path in the script, fixed by reading it from the settings."), *learned, learned[4], summary, reply("We decided to use SQLite.")])) == [
        "  [decision] Disk 0: we decided to keep the backup on it, because the old one is full.", "  [error_fix] The error was a wrong path in the script, fixed by reading it from the settings.",
        *(f"  [learning] We learned that disk {n} is slower than the other ones, because it is old." for n in (4, 3, 2))]


def test_no_cut_leaves_a_piece_of_a_key(tmp_path):
    """Wherever the key stands in a long message or reply."""
    for n in range(0, 1300, 50):
        text = "word " * (n // 5) + LONG_KEY + " word" * (260 - n // 5)
        assert "FakeFake" not in sn.notes(str(_write(tmp_path, [user(text, **HUMAN), reply(f"{text}\n\n**Next steps:**\n- {text}\n\nIs {text} right?")])))


def test_a_token_in_the_name_of_a_file_is_not_shown(hooks_dir, hook_env, tmp_path):
    (tmp_path / f"{TOKEN}.txt").touch()
    assert "a1B2c3" not in _after_compaction(hooks_dir, hook_env, tmp_path, [user("Test the parser.", **HUMAN), edit_file(str(tmp_path / f"{TOKEN}.txt")), reply("It works.")])[0]


def test_the_latest_requests_get_most_room(tmp_path):
    """The condition or the next step often stands at the end of a request. Older ones give way, they are done most of the time."""
    def lengths(*asked):
        lines = sn.notes(str(_write(tmp_path, [user(f"{n:02} " + "word " * (size // 5), **HUMAN) for n, size in enumerate(asked)]))).split("\n")[1:]
        assert lines == sorted(lines, reverse=True)   # the latest first
        return [len(line.removesuffix(" (no reply yet)")) - 4 for line in lines]
    assert lengths(*[100] * 12) == [102] * 10
    assert [round(n, -2) for n in lengths(*[2000] * 12)] == [800, 500, 400, 200, 200]   # about 2,200 letters in all
    assert [round(n, -2) for n in lengths(*[100] * 11, 2000)] == [800] + [100] * 9


def test_a_subagent_does_not_get_the_notes_of_the_main_session(hooks_dir, hook_env, tmp_path):
    assert "Test the parser again." in _compact(hooks_dir, hook_env, tmp_path, SESSION)
    assert "Test the parser again." not in _compact(hooks_dir, hook_env, tmp_path, SESSION, agent_id="a1")


def test_a_broken_reader_leaves_a_trace(hooks_dir, hook_env, tmp_path):
    """Without it the notes are simply missing, and nobody notices."""
    broken = tmp_path / "hooks"
    (broken / "scripts").mkdir(parents=True)
    (broken / "scripts" / "session_note.py").write_text("raise RuntimeError('no reader')\n")
    assert "Context compacted." in _compact(hooks_dir, {**hook_env, "B12_HOOK_DIR": str(broken)}, tmp_path, SESSION)
    assert "no reader" in (Path(hook_env["B12_DATA_DIR"]) / "memory-logs" / "memory-errors.log").read_text()


def test_the_notes_are_as_new_as_the_compaction(hooks_dir, hook_env, stored, tmp_path):
    """Claude Code may prepare a compaction half an hour before it happens. The notes were made at the preparation."""
    lines = [user("Test the parser.", **HUMAN), reply("The tests are running.")]
    stored(_write(tmp_path, lines))
    notes = _after_compaction(hooks_dir, hook_env, tmp_path, [*lines, reply("All tests are green."), user("Publish it.", **HUMAN)])[1]
    assert notes == ["USER REQUESTS: (latest first, the older ones may be done)", "  - Publish it. (no reply yet)", "  - Test the parser.", "", "LAST REPLY (its opening): All tests are green."]


def test_a_request_far_back_is_found(hooks_dir, hook_env, tmp_path):
    """After a long run the only request lies thousands of lines back, and the notes had none."""
    work = [task_state(n, "completed") for n in range(3100)]
    recent = [edit_file(__file__), reply("The backup is moved."), *work[:2900]]
    assert _after_compaction(hooks_dir, hook_env, tmp_path, [TYPED[0][0], queued("Leave the docs alone."), *work, *recent])[1] == [
        "USER REQUESTS: (latest first, the older ones may be done)", "  - Leave the docs alone.", f"  - {TYPED[0][1]}", "", "LAST REPLY (its opening): The backup is moved.", "", "FILES MODIFIED:", f"  - {__file__}"]
    request = ["USER REQUESTS: (latest first, the older ones may be done)", f"  - {TYPED[0][1]}"]
    assert _after_compaction(hooks_dir, hook_env, tmp_path, [TYPED[0][0], reply("An old plan."), *work, reply("The backup is moved.")])[1] == [*request, "", "LAST REPLY (its opening): The backup is moved."]
    assert _after_compaction(hooks_dir, hook_env, tmp_path, [TYPED[0][0], *work])[1] == request   # no claim about a reply nobody read


@pytest.mark.parametrize("locale", ["C", "en_US.ISO8859-1", "en_US.UTF-8"])
def test_a_damaged_or_odd_line_costs_only_itself(locale, hooks_dir, hook_env, tmp_path):
    """A line separator of Unicode inside a message, a byte that is no UTF-8, and a locale without "…"."""
    lines = [user("Test the parser\u2028again, " + "and check the log " * 50, **HUMAN), '{"type": "x", "v": "\udcff"}', "[" * 200000, reply("It works\u2028now.")]
    notes = _after_compaction(hooks_dir, hook_env, tmp_path, lines, LC_ALL=locale)[1]
    assert notes[1].startswith("  - Test the parser again, and check") and notes[1].endswith(" …") and notes[3] == "LAST REPLY (its opening): It works now."


LONG = [user(f"İstek {n}: yedeği yeni diske taşı ve " + "günlüğü kontrol et " * 12, **HUMAN) for n in range(10)]


def changed_files(tmp_path):
    folder = tmp_path / "a/very/long/path/to/the/files/that/were/changed/in/this/session/with/a/long/name/in/a/deep/folder"
    folder.mkdir(parents=True)
    for n in range(20):
        (folder / f"{n:02}.py").touch()
    return [edit_file(str(folder / f"{n:02}.py")) for n in range(20)]


def test_long_notes_are_cut_to_what_fits(hooks_dir, hook_env, tmp_path):
    """Most notes were longer than the limit of the start text, and then the whole section came out empty."""
    text, notes = _after_compaction(hooks_dir, hook_env, tmp_path, [*LONG, *changed_files(tmp_path), reply("It works on every machine. " * 40)])
    assert [n[4:11] for n in notes[1:11]] == [f"İstek {n}" for n in reversed(range(10))] and notes[12].startswith("LAST REPLY")
    assert notes[-1] == "  …" and notes[-2].endswith(".py") and 5700 < len(text)   # whole lines


@pytest.mark.parametrize("locale", ["C", "C.UTF-8", "en_US.UTF-8", "tr_TR.UTF-8"])
def test_notes_in_other_scripts_are_not_cut_early(locale, hooks_dir, hook_env, tmp_path):
    """One tool counted bytes and the other characters."""
    lines = [*[user(f"依頼{n}: " + "バックアップを新しいディスクに移動してください" * 7, **HUMAN) for n in range(10)], reply("Done with all of it.")]
    _, notes = _after_compaction(hooks_dir, hook_env, tmp_path, lines, LC_ALL=locale)
    assert notes[1].startswith("  - 依頼9")   # the latest one, whatever bash counts
    if subprocess.run(["bash", "-c", "x=ş; printf %s ${#x}"], env={**hook_env, "LC_ALL": locale}, capture_output=True, text=True).stdout == "1":   # the locale is installed
        assert [n[4:7] for n in notes[1:11]] == [f"依頼{n}" for n in reversed(range(10))] and notes[-1] == "LAST REPLY (its opening): Done with all of it."


def test_the_notes_are_shown_as_they_are(hooks_dir, hook_env, tmp_path):
    """A marker of the start text inside a request ended the notes, and a "\\n" in a path became a line break."""
    odd = ["Fix the --- CURSOR RULES --- block and the --- MEMORY PRE-FETCH --- block", r"Copy C:\new\notes & 100% of $HOME to `x`"]
    notes = _after_compaction(hooks_dir, hook_env, tmp_path, [*LONG, *[user(o, **HUMAN) for o in odd], *changed_files(tmp_path), reply("It works.")])[1]
    assert notes[1:3] == [f"  - {o}" for o in reversed(odd)]


# ── The lines taken from the last reply ─────────────────────

MODULE = "The parser module is published and tagged with the new version."


@pytest.mark.parametrize("text, state", [
    ("The parser works.\n\nIt has no server.\n```\ncode\n```\nand this is cut off", "The parser works. It has no server."),
    ("All done, I checked every step in a new session.\n\n**Updates**\n- **parser:** All four copies are on the last version.\n- The writer is next",
     "All done, I checked every step in a new session. Updates: parser: All four copies are on the last version; The writer is next"),
    ("Two notes came in, neither needs an answer:\n\n```\ntext\n```", "Two notes came in, neither needs an answer."),
    ("All four steps are done. Report:\n\n| a | b |\n\nThe package lies in the build folder.", "All four steps are done. The package lies in the build folder."),
    # The check marks and the lines above a list change what it says
    ("Here is the state of the release:\n\n- ✅ Parser published\n- ❌ Store migrated\n- [ ] Docs updated", "Here is the state of the release: ✅ Parser published; ❌ Store migrated; [ ] Docs updated"),
    ("The script works.\n\n**Not done:**\n- Parser published\n- Store migrated.\n\nThe rest is fine.", "The script works. Not done: Parser published; Store migrated. The rest is fine."),
    ("Betik çalışıyor.\n\n### Yapılmayanlar\n\n" + "- Parser modülü yayınlandı ve etiketlendi.\n" * 9,
     "Betik çalışıyor. Yapılmayanlar: " + "; ".join(["Parser modülü yayınlandı ve etiketlendi"] * 6) + "."),
    ("The review is over.\n\n## Rejected ideas\n\n### Storage\n\nWe move the store to Redis.\n\n## Kept\n\nThe parser stays.", "The review is over. Rejected ideas: Storage: We move the store to Redis. Kept: The parser stays."),
    ("These parts are not done yet:\n- Parser:\n  - The first step runs.\n  - The second step runs.", "These parts are not done yet: Parser: The first step runs; The second step runs."),
    ("## Not done\n\nIn short:\n\n```\nparser\n```\n\nThe parser module is published.", "Not done: The parser module is published."),
    ("I looked again.\n\n## Places with the old name\n\n| place |\n\n**Clean places:** the start page.", "I looked again."),   # the table is not read
    ("The script works. These parts are still missing:\n\n```\nparser\n```\n\nThe store is published.", "The script works. These parts are still missing. The store is published."),
    ("✅ Published:\n- `parser`\n\n⏳ **In progress**\n- Store migration\n\nNothing else changed.", "✅ Published: `parser`. ⏳ In progress: Store migration. Nothing else changed."),
    ("Deployed to staging.\n\n⏳ **Production is NOT deployed yet.** It waits for your OK.", "Deployed to staging. ⏳ Production is NOT deployed yet. It waits for your OK."),
    ("The state:\n\n- ⏸️ Docs paused\n- .env untouched\n- ❌ Logo missing", "The state: ⏸️ Docs paused; .env untouched; ❌ Logo missing"),
    # ... also without an empty line before the next label, or with a paragraph under it
    ("The release is out.\n\nPublished:\n- `parser`\n- `writer`\nNot published:\n- `store`\n- `docs`", "The release is out. Published: `parser`; `writer`. Not published: `store`; `docs`"),
    ("- The parser works.\nThe writer is next.\n- A long entry that\n  goes on here.", "The parser works. The writer is next. A long entry that goes on here."),
    ("The script works.\n\nNot done yet:\n\nThe store migration to the new server.", "The script works. Not done yet: The store migration to the new server."),
    ("I need two decisions before I go on:\n\n1. Should the old table be dropped?\n2. Do you want the new index now or later?", "I need two decisions before I go on."),
    # Up to a question, whose options are no report
    ("The backup is ready. Which disk do you want?\n1. The internal disk\n2. The external disk", "The backup is ready."),
    ("Why did it fail? Because the disk was full.", "Why did it fail? Because the disk was full."),
    # Long sentences are cut, short openings go on
    ("Done.\n\n" + "I read the whole transcript again and " * 12 + "found nothing new.", "Done. " + "I read the whole transcript again and " * 7 + "I read the whole …"),
    ("The backup works. " + MODULE + "\n\n" + "It took a long time and " * 20 + "it ended.", "The backup works. " + MODULE),
    ("```\nonly code\n```", ""), ("", ""),
])
def test_how_a_reply_opens(text, state):
    assert sn.opening(text) == state and len(state) <= 300


@pytest.mark.parametrize("text, question", [
    ("The backup is ready.\n\nWhich disk do you want?\n\n1. The internal disk\n2. The external disk\n3. The network disk\n\nI would take the first.", "Which disk do you want?"),
    ("Yedek hazır.\n\nHangi diske taşıyayım?\n- Dahili disk\n- Harici disk\n- Ağ diski", "Hangi diske taşıyayım?"),
    ("Karar senin: şimdi yayınlayayım mı? Önerim evet. İki dakika sürer.", "Karar senin: şimdi yayınlayayım mı?"),
    ("The package is ready. Did the first test run?\n\nIt has two parts.\n\n**Shall I publish it now?**", "Shall I publish it now?"),
    ("The report is ready.\n\n" + "It has many lines.\n\n" * 400 + "Shall I send it to the team today?", "Shall I send it to the team today?"),
    ("I need two decisions before I go on:\n\n1. Should the old table be dropped?\n2. Do you want the new index now or later?",
     "I need two decisions before I go on: Should the old table be dropped? Do you want the new index now or later?"),
    ("**Which disk do you want?**\n- Internal\n- External\n\nI would take the first.", "Which disk do you want?"),
    # Answered at once, also below a question in bold, only quoted, or long ago
    ("Yedek düzeldi.\n\n**Neden bozuldu?**\n\nDisk dolmuştu, eski yedekleri sildim.", ""),
    ("**Do you have to do anything?** No.", ""), ("**Senin bir şey yapman gerekiyor mu?**\n\nHayır, hepsi hazır.", ""),
    ("The backup works again. Why did it fail? Because the disk was full.", ""),
    ("Paket yayında. Linux'ta çalışıyor mu? Evet, orada da denedim.", ""),
    ("- **Canlıda mı?** Hayır, son sürüm daha eski.\n- **Testler:** Geçti.", ""),
    ('The delete button works again. The dialog now asks "Delete all files?"', ""),
    ("Shall I start?\n\nI started.\n\nThe first part is done.\n\nAll is done.", ""),
    # A list of questions counts when it speaks to the user, one of them or the line above, or when the reply ends with it
    ("I look into it while the tests run. The plan:\n- Which formats does the parser read?\n- Is there a second store?", ""),
    ("Sorunlar:\n- Neden yavaş?\n- Neden büyük?\n\nİkisine de bakıyorum.", ""),
    ("The importer reads both formats.\n\nBefore I go on, two things to decide:\n1. Postgres or SQLite?\n2. Keep the old API?", "Before I go on, two things to decide: Postgres or SQLite? Keep the old API?"),
    ("Testler geçti.\n\n**Sorular:**\n- Hangi disk?\n- Hangi biçim?\n\nCevabına göre devam ederim.", "Sorular: Hangi disk? Hangi biçim?"),
    ("The tests pass.\n\n1. Postgres or SQLite?\n2. Keep the old API?", "Postgres or SQLite? Keep the old API?"),
    ("The parser works. I need from you:\n- Which disk?\n- Which format?", "I need from you: Which disk? Which format?"),
    ("Bekleyenler:\n- Eski tabloyu sileyim mi?\n- Formda ne yazacak?", "Bekleyenler: Eski tabloyu sileyim mi? Formda ne yazacak?"),
])
def test_the_question_a_reply_ends_with(text, question):
    assert sn.closing_question(text) == question


@pytest.mark.parametrize("text, work", [
    ("All tests pass.\n\n**Next steps:**\n- Tag the release\n- Tell the team", ["Next steps: Tag the release; Tell the team"]),
    ("Testler geçiyor.\n\n**Kalan işler**\n1. Sürümü etiketle\n2. Ekibe haber ver.\n\nHepsi bu.", ["Kalan işler: Sürümü etiketle; Ekibe haber ver"]),
    ("## Next steps\n\nTag the release.", ["Next steps: Tag the release"]),
    ("TODO: rename the old folder before Friday.", ["TODO: rename the old folder before Friday."]),
    ("Sıradaki adım sunucuyu yeniden başlatmak.", ["Sıradaki adım sunucuyu yeniden başlatmak."]),
    ("All tests pass. Next step: tag the release and tell the team.", ["Next step: tag the release and tell the team."]),
    ("Next steps:\n\nTag the release and tell the team.", ["Next steps: Tag the release and tell the team"]),
    ("## Next steps\n\n### Today\n- Publish\n\n### Tomorrow\n- Write docs\n\n## Notes\n- It rains", ["Next steps: Publish; Write docs"]),
    ("Yapılacaklar:\n\n**Bugün**\n- Sürümü yayınla\n\n**Yarın**\n- Belgeleri yaz", ["Yapılacaklar: Sürümü yayınla; Belgeleri yaz"]),
    ("**Next steps:**\n- Tag the release once CI is done\n- Mark the ticket as completed\n- Verify nothing is broken", ["Next steps: Tag the release once CI is done; Mark the ticket as completed; Verify nothing is broken"]),
    ("Açık kalanlar:\n- README yok\n- Linux testi yok", ["Açık kalanlar: README yok; Linux testi yok"]),
    # What is done is left out, entry by entry
    ("**Next steps:**\n- [x] Tag the release\n- ✅ Publish the package\n- [ ] Tell the team\n- Write the notes: done", ["Next steps: [ ] Tell the team"]),
    ("**Next steps:**\n- Fix the login that no longer works\n- Delete the rows that have none of the tags", ["Next steps: Fix the login that no longer works; Delete the rows that have none of the tags"]),
    ("Kalan işler:\n- README yok, yazılacak\n- Sürümü etiketle", ["Kalan işler: README yok, yazılacak; Sürümü etiketle"]),
    ("Next step: find out why the parser returns nothing for empty files.", ["Next step: find out why the parser returns nothing for empty files."]),
    ("**Next steps:**\n" + "- Restart the server on the second machine and check that the queue is empty\n" * 9, ["Next steps: " + "Restart the server on the second machine and check that the queue is empty; " * 5 + "Restart …"]),
    *[(done, []) for done in (
        "Belgeyi sürümden sonra değiştirdim.", "Kalan 12 satır aynı kaldı.", "The remaining rows are unchanged.", "Nothing is pending.",
        "Açık kalan iş yok.", "No next steps.", "There is nothing left to do.", "No work is left to do.", "I completed what was left to do.", "Kalan iki iş de bitti.",
        "Kalan iki madde de düzeltildi.", "Sıradaki iş de yapıldı, her şey yayında.", "Remaining work: none at all.", "Remaining tasks: all done.", "Kalan işler:\n- Yok", "")],
])
def test_the_open_work_a_reply_names(text, work):
    assert sn.open_work(text) == work


def test_a_long_text_without_spaces_is_cut_all_the_same():
    assert sn.shorten("请 " + "把备份移动到新磁盘" * 30, 160) == ("请 " + "把备份移动到新磁盘" * 30)[:160] + " …"
    assert sn.shorten("two words\nin one line", 160) == "two words in one line"


def test_reading_stays_quick_on_odd_text():
    start = time.monotonic()
    for text in ("<command-name>x" * 20000, "<command-name>x</command-name>" + "<command-args>" * 20000, "<bash-input>" * 20000,
                 "<system-reminder>a</system-reminder>" * 9000, "<pasted_content" * 20000):
        sn.typed_text(user(text))
    for text in ("─" * 20000 + "x", "# a" + " " * 20000 + "b", "We kept it because it works. " * 9000, "1. " * 60000, "- a:\n" * 20000, "## b\n" * 20000, "why? " * 20000, "- why?\n" * 20000, "**" * 60000, "Next step: go on. " * 9000):
        sn.opening(text), sn.closing_question(text), sn.open_work(text)
    assert time.monotonic() - start < 15   # 1.5 s on a laptop, and hours when one of them is quadratic
