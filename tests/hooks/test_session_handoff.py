"""What a new session is told about the last one: what the user asked, how it ended, what is open.

The hooks looked for transcript lines of the type `human`. Claude Code writes `user`, and uses that type for tool
results, notifications and compaction summaries too. So the notes said "0 user messages", and the list of open
work was guessed from common words such as "sonra" (after) and "kalan" (remaining).
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import shared_patterns as sp  # noqa: E402
import transcript_adapter  # noqa: E402

HUMAN = {"origin": {"kind": "human"}}


def user(text, **fields):
    return {"type": "user", "message": {"role": "user", "content": text}, **fields}


def reply(*texts):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": t} for t in texts]}}


def task(number, subject, day=20):
    return user([{"type": "tool_result", "tool_use_id": "t", "content": f"Task #{number} created successfully: {subject}"}],
                toolUseResult={"task": {"id": str(number), "subject": subject}}, timestamp=f"2026-01-{day:02}T10:00:00.000Z")


def task_state(number, state):
    return user([{"type": "tool_result", "tool_use_id": "t", "content": f"Updated task #{number} status"}],
                toolUseResult={"success": True, "taskId": str(number), "updatedFields": ["status"], "statusChange": {"from": "pending", "to": state}})


NOT_TYPED = [
    user([{"type": "tool_result", "tool_use_id": "t", "content": "Exit code 1"}], toolUseResult="Error: Exit code 1"),
    user("Base directory for this skill: /skills/review", isMeta=True, sourceToolUseID="t"),
    user("This session is being continued from a previous conversation.", isCompactSummary=True),
    user("Look into the parser.", isSidechain=True),
    user("<task-notification>\n<status>completed</status>", origin={"kind": "task-notification"}),
    user("Please send me your branch name.", origin={"kind": "peer", "from": "other"}),
    user("<local-command-stdout>Set effort level to high</local-command-stdout>"),
    user("<command-name>/effort</command-name>\n<command-message>effort</command-message>\n<command-args></command-args>"),
    user("<bash-input>git status</bash-input>"),
    user("[Request interrupted by user for tool use]"),
    {"type": "assistant", "message": {"content": "We keep SQLite."}},
    {"type": "system", "subtype": "compact_boundary"},
]
TYPED = [
    (user("Move the backup to the new disk.", **HUMAN), "Move the backup to the new disk."),
    (user("Yedeği yeni diske taşı."), "Yedeği yeni diske taşı."),   # versions without `origin`
    ({"type": "human", "message": {"content": "From an adapter."}}, "From an adapter."),
    (user([{"type": "image", "source": {}}, {"type": "text", "text": "[Image #2] Why is this red?"}], **HUMAN), "Why is this red?"),
    (user("<command-message>review is running…</command-message>\n<command-name>/review</command-name>\n<command-args>the new parser</command-args>", **HUMAN), "/review the new parser"),
    (user('Check this:\n<pasted_content id="1f">\nThe log ends here.\n</pasted_content id="1f">', **HUMAN), "Check this:\n\nThe log ends here."),
    (user("❯\u00a0continue with the second part", **HUMAN), "continue with the second part"),
]


@pytest.mark.parametrize("line", NOT_TYPED, ids=lambda line: str(line["message"]["content"])[:24] if "message" in line else line["type"])
def test_only_the_user_is_quoted_as_the_user(line, tmp_path):
    assert sp.typed_text(line) == ""


@pytest.mark.parametrize("line, text", TYPED, ids=[t[:20] for _, t in TYPED])
def test_typed_messages_are_read(line, text):
    assert sp.typed_text(line) == text


def test_the_transcript_adapter_reads_the_same(tmp_path):
    (tmp_path / "t.jsonl").write_text("".join(json.dumps(x) + "\n" for x in [TYPED[0][0], *NOT_TYPED[:-2], reply("We moved it.")]))
    _, messages = transcript_adapter.parse(str(tmp_path / "t.jsonl"))
    assert [(m.role, m.content) for m in messages] == [("user", TYPED[0][1]), ("assistant", "We moved it.")]


def _end(hooks_dir, env, tmp_path, *lines):
    """Run the session end hook; returns (handoff, summary)."""
    (tmp_path / "demo").mkdir(exist_ok=True)
    (tmp_path / "t.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines))
    r = subprocess.run(["bash", str(hooks_dir / "memory-session-end.sh")], env=env, capture_output=True, text=True, timeout=60, input=json.dumps(
        {"session_id": "handoff-1", "cwd": str(tmp_path / "demo"), "reason": "clear", "transcript_path": str(tmp_path / "t.jsonl")}))
    assert r.returncode == 0, r.stderr
    out = Path(env["B12_DATA_DIR"]) / "memory-summaries"
    return (out / "demo-handoff.md").read_text(), (out / "demo-latest.md").read_text()


def test_the_handoff_tells_how_the_session_ended(hooks_dir, hook_env, tmp_path):
    handoff, summary = _end(
        hooks_dir, hook_env, tmp_path,
        user("Set up the parser project.", **HUMAN), reply("We decided to use SQLite instead of Redis, because one machine needs no server."),
        task(4, "Rename the old folder", day=1),   # nobody touched it for weeks
        task(1, "Write the parser"), task(2, "Publish the package"), task(3, "Ask for the logo"), task_state(1, "in_progress"), task_state(1, "completed"),
        task_state(3, "deleted"), *NOT_TYPED,
        user("Yes", **HUMAN), user("Now test the parser\nand fix what fails.", **HUMAN), reply("After the tests I will publish the remaining 3 files."),
        {**reply("( 💊 B12 🧠 : saved to memory ✅ )\n\nThe parser passes all tests. The remaining 11 files are the same as before.\n\n| a | b |\n\n"
                 "The version is 1.4 now. The package has a new name. Shall I publish it today? I would."), "timestamp": "2026-01-28T10:00:00.000Z"})
    assert handoff.split("\n", 2)[2] == (
        "**Asked last**:\n  - Set up the parser project.\n  - Now test the parser and fix what fails.\n"
        "**Last reply**: The parser passes all tests. The remaining 11 files are the same as before. The version is 1.4 now. The package has a new name. I would.\n"
        "**Pending**:\n  - Publish the package\n"
        "**Open question**: The version is 1.4 now. The package has a new name. Shall I publish it today?")
    assert "- **User messages**: 3" in summary and "- Now test the parser and fix what fails." in summary


def test_a_long_note_stays_short(hooks_dir, hook_env, tmp_path):
    handoff, _ = _end(hooks_dir, hook_env, tmp_path, *[user(f"Request {n} " + "word " * 90, **HUMAN) for n in range(9)],
                      *[task(n, f"Task {n} " + "word " * 90) for n in range(9)], reply("It works on every machine. " * 40 + "\n\n" + "Do you agree with that " * 40 + "?"))
    lines = handoff.split("\n")
    assert "**Pending** (6 of 9):" in lines and len(lines) <= 20 and max(map(len, lines)) < 330   # the start text shows 20 lines
    assert lines[3].startswith("  - Request 6 word") and lines[3].endswith(" word …")


@pytest.mark.parametrize("text, state", [
    ("All done, I checked every step in a new session. Summary:\n\n**Updates**\n- **parser:** All four copies are on the last version.",
     "All done, I checked every step in a new session. Updates: parser: All four copies are on the last version"),
    ("Two notes came in, neither needs an answer:\n\n- " + "a very long entry, " * 17 + "\n- a short one", "Two notes came in, neither needs an answer. a short one"),
    ("```\nonly code\n```", None),
])
def test_the_opening_of_a_reply_with_a_list(text, state, hooks_dir, hook_env, tmp_path):
    handoff = _end(hooks_dir, hook_env, tmp_path, user("Check it.", **HUMAN), reply(text))[0]
    assert handoff.endswith(f"**Last reply**: {state}") if state else "Last reply" not in handoff


def test_a_question_at_the_end_of_a_very_long_reply_is_kept(hooks_dir, hook_env, tmp_path):
    handoff = _end(hooks_dir, hook_env, tmp_path, reply("The report is ready.\n\n" + "It has many lines.\n\n" * 400 + "Shall I send it to the team today?"))[0]
    assert handoff.endswith("**Last reply**: The report is ready. It has many lines.\n**Open question**: Shall I send it to the team today?")


@pytest.mark.parametrize("done", [
    "Depodaki değişikliği o sürüm kurulduktan sonra yaptım.", "Kalan 11.029 satır yedekle birebir aynı.", "The remaining rows are unchanged.",
    "Nothing is pending.", "Açık kalan iş yok.", "No next steps."])
def test_a_common_word_is_no_open_work(done, hooks_dir, hook_env, tmp_path):
    assert "Pending" not in _end(hooks_dir, hook_env, tmp_path, user("Do it.", **HUMAN), reply(done))[0]


@pytest.mark.parametrize("text, item", [
    ("All tests pass.\n\n**Next steps:**\n- Tag the release\n- Tell the team", "Next steps: Tag the release; Tell the team"),
    ("Testler geçiyor.\n\n**Kalan işler**\n1. Sürümü etiketle\n2. Ekibe haber ver", "Kalan işler: Sürümü etiketle; Ekibe haber ver"),
    ("TODO: rename the old folder before Friday.", "TODO: rename the old folder before Friday."),
    ("Sıradaki adım sunucuyu yeniden başlatmak.", "Sıradaki adım sunucuyu yeniden başlatmak."),
])
def test_open_work_the_last_reply_names_is_listed(text, item, hooks_dir, hook_env, tmp_path):
    old = reply("Next step: write the first test for the parser.")   # done by the time of the last reply
    assert _end(hooks_dir, hook_env, tmp_path, old, reply(text))[0].endswith(f"**Pending**:\n  - {item}")


def test_the_notes_for_a_compaction_hold_the_requests(hooks_dir, hook_env, tmp_path):
    (tmp_path / "t.jsonl").write_text("".join(json.dumps(x) + "\n" for x in [TYPED[0][0], *NOT_TYPED, reply("We moved it.")]))
    subprocess.run(["bash", str(hooks_dir / "memory-precompact.sh")], env=hook_env, check=True, capture_output=True, text=True, timeout=60,
                   input=json.dumps({"session_id": "handoff-pc", "cwd": str(tmp_path), "transcript_path": str(tmp_path / "t.jsonl")}))
    notes = (Path(hook_env["B12_DATA_DIR"]) / "memory-staging" / "precompact-handoff-pc.txt").read_text()
    assert "User messages: 1\n" in notes and f"USER REQUESTS:\n  - {TYPED[0][1]}\n\n" in notes


def test_a_compaction_gets_the_notes_of_its_own_session(hooks_dir, hook_env, tmp_path):
    staging = Path(hook_env["B12_DATA_DIR"]) / "memory-staging"
    (staging / "precompact-aaa-other.txt").write_text("Project: other\nUSER REQUESTS:\n  - Delete the old bucket.\n")
    (staging / "precompact-mine.txt").write_text("Project: demo\nUSER REQUESTS:\n  - Test the parser.\n")
    r = subprocess.run(["bash", str(hooks_dir / "memory-session-start.sh")], env=hook_env, check=True, capture_output=True, text=True, timeout=60,
                       input=json.dumps({"session_id": "mine", "source": "compact", "cwd": str(tmp_path)}))
    text = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "Test the parser." in text and "Delete the old bucket." not in text
    assert [f.name for f in staging.glob("*.txt")] == ["precompact-aaa-other.txt"]   # the other session still needs its own
