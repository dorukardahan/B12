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
    # What the host puts in front of the typed text, in its own block or in the same one
    (user([{"type": "text", "text": "<ide_opened_file>The user opened /w/a.py.</ide_opened_file>"}, {"type": "text", "text": "Rename the job."}]), "Rename the job."),
    (user("<system-reminder>Plan mode is off.</system-reminder>\nDelete the old job."), "Delete the old job."),
    (user("Why does the line hold <command-name>/effort</command-name> here?"), "Why does the line hold <command-name>/effort</command-name> here?"),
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


def test_typed_text_is_quick_on_odd_text():
    start = time.monotonic()
    for text in ("<command-name>x" * 20000, "<bash-input>" * 20000, "<system-reminder>a</system-reminder>" * 9000, "<pasted_content" * 20000):
        sp.typed_text(user(text))
    assert time.monotonic() - start < 2


def _end(hooks_dir, env, tmp_path, *lines):
    """Run the session end hook; returns (handoff, summary)."""
    (tmp_path / "demo").mkdir(exist_ok=True)
    (tmp_path / "t.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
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
        "**Last reply**: The parser passes all tests. The remaining 11 files are the same as before. The version is 1.4 now. The package has a new name.\n"
        "**Pending**:\n  - Publish the package\n"
        "**Question to the user**: The version is 1.4 now. The package has a new name. Shall I publish it today?")
    assert "- **User messages**: 3" in summary and "- Now test the parser and fix what fails." in summary


def test_an_answer_nobody_acted_on_is_shown(hooks_dir, hook_env, tmp_path):
    handoff = _end(hooks_dir, hook_env, tmp_path, user("Test the parser again.", **HUMAN), reply("It works. Shall I publish it?"), user("Yes", **HUMAN))[0]
    assert handoff.split("\n", 2)[2] == ("**Asked last**:\n  - Test the parser again.\n  - Yes (no reply yet)\n**Last reply**: It works.\n"
                                         "**Question to the user**: It works. Shall I publish it?")


@pytest.mark.parametrize("asked, shown", [
    (["Move the backup to the new disk.", "Testleri çalıştır", "evet", "Sürümü yayınla", "ok"], ["Testleri çalıştır", "Sürümü yayınla", "ok"]),
    (["把备份移动到新磁盘并检查日志", "是", "Fix lint"], ["把备份移动到新磁盘并检查日志", "Fix lint"]),
])
def test_short_requests_count_and_the_very_last_message_always(asked, shown, hooks_dir, hook_env, tmp_path):
    handoff = _end(hooks_dir, hook_env, tmp_path, *[user(a, **HUMAN) for a in asked], reply("Done with all of it."))[0]
    assert handoff.split("\n", 2)[2].startswith("**Asked last**:\n" + "".join(f"  - {s}\n" for s in shown) + "**Last reply**")


# Put together here, so that no scanner takes the test for a leak
KEY = "-----BEGIN " + "PRIVATE KEY-----\n" + "MC4CAQAwBQYDK2VwBCIEIFakeFakeFake" * 3 + "\n-----END " + "PRIVATE KEY-----"
TOKEN = "gh" + "p_" + "a1B2c3D4e5" * 4


@pytest.mark.parametrize("secret, piece", [(KEY, "FakeFake"), ("x " * 54 + TOKEN, "a1B2c3"), ("word " * 10 + "postgres" + "://admin:Sesame77Open@db.example.com/x", "Sesame")])
def test_a_pasted_secret_leaves_no_piece(secret, piece, hooks_dir, hook_env, tmp_path):
    """The texts are cut to a line. A key without its last line looks like no key any more."""
    (tmp_path / "demo").mkdir()
    (tmp_path / "t.jsonl").write_text("".join(json.dumps(x) + "\n" for x in [user(f"Use this for the server: {secret}", **HUMAN), reply(f"I will use {secret} for the server.")]))
    for hook in ("memory-session-end.sh", "memory-precompact.sh"):
        subprocess.run(["bash", str(hooks_dir / hook)], env=hook_env, check=True, capture_output=True, text=True, timeout=60, input=json.dumps(
            {"session_id": "secret-1", "cwd": str(tmp_path / "demo"), "reason": "clear", "transcript_path": str(tmp_path / "t.jsonl")}))
    files = [f for f in Path(hook_env["B12_DATA_DIR"]).rglob("*") if f.is_file() and f.suffix in (".md", ".txt")]
    assert len(files) >= 7 and any("Use this for the server" in f.read_text() for f in files)
    assert [f.name for f in files if piece in f.read_text()] == []


def test_messages_of_the_host_are_no_reply(hooks_dir, hook_env, tmp_path):
    limit = {"type": "assistant", "isApiErrorMessage": True, "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "You have hit your session limit, it resets at 3pm."}]}}
    handoff = _end(hooks_dir, hook_env, tmp_path, user("Test the parser.", **HUMAN), reply("The parser passes all tests."),
                   {**reply("No response requested."), "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "No response requested."}]}},
                   limit, {**reply("The helper read four files."), "isSidechain": True})[0]
    assert handoff.endswith("**Last reply**: The parser passes all tests.")


def test_a_lone_half_of_an_emoji_does_not_stop_the_writing(hooks_dir, hook_env, tmp_path):
    handoff, summary = _end(hooks_dir, hook_env, tmp_path, user("Look at \ud83d this thing please", **HUMAN), task(1, "Fix \ud83d it"), reply("I looked at \ud83d it today."))
    assert "this thing please" in handoff and "Fix" in handoff and "this thing please" in summary


def test_task_numbers_may_start_again_and_the_newest_come_first(hooks_dir, hook_env, tmp_path):
    handoff = _end(hooks_dir, hook_env, tmp_path, task(1, "Write the parser", day=20), task_state(1, "completed"), task(1, "Write the docs", day=20),
                   *[task(n, f"Old task {n}", day=21) for n in range(2, 8)], task(8, "Newest task", day=22), reply("The backup is moved.\n\nNext step: restart the server before Friday."))[0]
    assert "**Pending** (6 of 9):\n  - Next step: restart the server before Friday.\n  - Newest task\n  - Old task" in handoff
    assert "Write the parser" not in handoff


def test_a_repeated_request_counts_where_it_was_made_last(hooks_dir, hook_env, tmp_path):
    asked = ["Go on with the next one.", "Test the parser again.", "Test the writer again.", "Test the cache again.", "Go on with the next one."]
    handoff = _end(hooks_dir, hook_env, tmp_path, *[x for a in asked for x in (user(a, **HUMAN), reply("Done with this one."))])[0]
    assert "**Asked last**:\n" + "".join(f"  - {a}\n" for a in asked[2:]) in handoff


ODD = [[], 7, None, "text", {}, {"type": None}, {"type": "user"}, {"type": "user", "message": "text"}, {"type": "user", "message": {"content": None}},
       {"type": "user", "message": {"content": [None, 7, {"type": "text"}, {"type": "text", "text": None}]}}, {"type": "assistant", "message": None},
       {"type": "assistant", "message": {"content": [None, {"type": "text", "text": None}]}}, {"type": "user", "origin": "x", "message": {"content": {}}},
       {"type": "user", "timestamp": 1700000000, "toolUseResult": {"task": {"id": 5, "subject": 7}}},
       {"type": "user", "timestamp": 1700000000, "toolUseResult": {"task": {"id": 6, "subject": "Publish\nthe package"}}},
       {"type": "user", "toolUseResult": {"taskId": "6", "statusChange": {"to": None}}}, {"type": "user", "toolUseResult": {"task": {"id": 6, "subject": "Publish the package"}}}]


@pytest.mark.parametrize("hook, note", [("memory-session-end.sh", "memory-summaries/demo-latest.md"), ("memory-precompact.sh", "memory-staging/precompact-odd-1.txt")])
def test_an_odd_line_does_not_end_the_reading(hook, note, hooks_dir, hook_env, tmp_path):
    (tmp_path / "demo").mkdir()
    lines = [json.dumps(x) for x in ODD] + ["{broken", json.dumps(user("Test the parser again.", **HUMAN)), json.dumps(reply("It works on every machine."))]
    (tmp_path / "t.jsonl").write_text("\n".join(lines) + "\n")
    r = subprocess.run(["bash", str(hooks_dir / hook)], env=hook_env, capture_output=True, text=True, timeout=60, input=json.dumps(
        {"session_id": "odd-1", "cwd": str(tmp_path / "demo"), "reason": "clear", "transcript_path": str(tmp_path / "t.jsonl")}))
    assert r.returncode == 0 and "rror" not in r.stderr, r.stderr
    assert "Test the parser again." in (Path(hook_env["B12_DATA_DIR"]) / note).read_text()


@pytest.mark.parametrize("text, question", [
    ("The backup is ready.\n\nWhich disk do you want?\n\n1. The internal disk\n2. The external disk\n3. The network disk\n\nI would take the first.", "Which disk do you want?"),
    ("Yedek hazır.\n\nHangi diske taşıyayım?\n- Dahili disk\n- Harici disk\n- Ağ diski", "Hangi diske taşıyayım?"),
    ("Karar senin: şimdi yayınlayayım mı? Önerim evet. İki dakika sürer.", "Karar senin: şimdi yayınlayayım mı?"),
    ("The backup works again. Why did it fail? Because the disk was full.", None),
    ("Shall I start?\n\nI started.\n\nThe first part is done.\n\nThe second part is done.\n\nAll is done.", None),
])
def test_the_question_a_reply_ends_with(text, question):
    assert (sp.closing_question(text) or None) == question


def test_a_long_note_stays_short(hooks_dir, hook_env, tmp_path):
    handoff, _ = _end(hooks_dir, hook_env, tmp_path, *[user(f"Request {n} " + "word " * 90, **HUMAN) for n in range(9)],
                      *[task(n, f"Task {n} " + "word " * 90) for n in range(9)], reply("It works on every machine. " * 40 + "\n\n" + "Do you agree with that " * 40 + "?"))
    lines = handoff.split("\n")
    assert "**Pending** (6 of 9):" in lines and len(lines) <= 20 and max(map(len, lines)) < 330   # the start text shows 20 lines
    assert lines[3].startswith("  - Request 6 word") and lines[3].endswith(" word …") and lines[-1].endswith(" that …")


@pytest.mark.parametrize("text, state", [
    ("All done, I checked every step in a new session.\n\n**Updates**\n- **parser:** All four copies are on the last version.",
     "All done, I checked every step in a new session. Updates: parser: All four copies are on the last version"),
    ("Two notes came in, neither needs an answer:\n\n- " + "a very long entry, " * 17 + "\n- a short one", "Two notes came in, neither needs an answer: a short one"),
    # Without the line above it, a list would say the opposite
    ("The release script works.\n\n**Not done:**\n" + "- The parser module is published and tagged with the new version.\n" * 9,
     "The release script works. Not done: The parser module is published and tagged with the new version."),
    ("Betik çalışıyor.\n\n### Yapılmayanlar\n\n" + "- Parser modülü yayınlandı ve yeni sürümle etiketlendi.\n" * 9,
     "Betik çalışıyor. Yapılmayanlar: Parser modülü yayınlandı ve yeni sürümle etiketlendi."),
    # ... and the line above a list says nothing about the paragraph after the list
    ("The script works. These parts are still missing:\n\n```\nparser\n```\n\nThe store is published.",
     "The script works. These parts are still missing. The store is published."),
    ("All four steps are done. Report:\n\n| a | b |\n\nThe package lies in the build folder.", "All four steps are done. The package lies in the build folder."),
    ("Done.\n\n" + "I read the whole transcript again and " * 12 + "found nothing new.", "Done. " + "I read the whole transcript again and " * 7 + "I read the whole …"),
    ("## Not done\n\n" + "- The parser module is published and tagged with the new version.\n" * 9, "Not done: The parser module is published and tagged with the new version."),
    ("The backup works again. Why did it fail? Because the disk was full.", "The backup works again."),
    ("The backup of the " + "very " * 70 + "large store is on the new disk.", "The backup of the " + "very " * 56 + "…"),
    ("```\nonly code\n```", None),
])
def test_the_opening_of_a_reply_with_a_list(text, state, hooks_dir, hook_env, tmp_path):
    handoff = _end(hooks_dir, hook_env, tmp_path, user("Check it.", **HUMAN), reply(text))[0]
    assert handoff.endswith(f"**Last reply**: {state}") if state else "Last reply" not in handoff


def test_a_question_at_the_end_of_a_very_long_reply_is_kept(hooks_dir, hook_env, tmp_path):
    handoff = _end(hooks_dir, hook_env, tmp_path, reply("The report is ready.\n\n" + "It has many lines.\n\n" * 400 + "Shall I send it to the team today?"))[0]
    assert handoff.endswith("**Last reply**: The report is ready. It has many lines.\n**Question to the user**: Shall I send it to the team today?")


@pytest.mark.parametrize("done", [
    "Depodaki değişikliği o sürüm kurulduktan sonra yaptım.", "Kalan 11.029 satır yedekle birebir aynı.", "The remaining rows are unchanged.",
    "Nothing is pending.", "Açık kalan iş yok.", "No next steps.", "There is nothing left to do.", "Kalan iki iş de bitti.", "Remaining work: none at all."])
def test_a_common_word_is_no_open_work(done, hooks_dir, hook_env, tmp_path):
    assert "Pending" not in _end(hooks_dir, hook_env, tmp_path, user("Do it.", **HUMAN), reply(done))[0]


@pytest.mark.parametrize("text, item", [
    ("All tests pass.\n\n**Next steps:**\n- Tag the release\n- Tell the team", "Next steps: Tag the release; Tell the team"),
    ("Testler geçiyor.\n\n**Kalan işler**\n1. Sürümü etiketle\n2. Ekibe haber ver", "Kalan işler: Sürümü etiketle; Ekibe haber ver"),
    ("TODO: rename the old folder before Friday.", "TODO: rename the old folder before Friday."),
    ("Sıradaki adım sunucuyu yeniden başlatmak.", "Sıradaki adım sunucuyu yeniden başlatmak."),
    ("All tests pass. Next step: tag the release and tell the team.", "Next step: tag the release and tell the team."),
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
