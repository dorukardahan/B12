"""Codex sessions get the notes of a compaction as well.

Codex calls the PreCompact hook and, after the compaction, the start hook with the source "compact". The first one read
only lines in the form of Claude Code, the second one never looked for notes.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import session_note as sn  # noqa: E402
import transcript_adapter  # noqa: E402


def message(role, *parts, kinds=None):
    payload = {"type": "message", "id": "m", "role": role, "content": [{"type": "output_text" if role == "assistant" else "input_text", "text": t} for t in parts]}
    if kinds:
        payload["internal_chat_message_metadata_passthrough"] = {"turn_id": "t", "content_item_kinds": kinds}
    return {"timestamp": "2026-01-05T10:00:00.000Z", "type": "response_item", "payload": payload}


def typed(*parts):
    return message("user", *parts, kinds=["user.text"] * len(parts))


RULES, PLACE = "# AGENTS.md instructions for /w\n\nUse tabs.", "<environment_context>\n  <cwd>/w</cwd>\n</environment_context>"
ASKED = "<send_user_message_question_reply>\n%s\n</send_user_message_question_reply>\n"
SKILL = "<skill>\n<name>review</name>\nRead the diff first.\n</skill>"


@pytest.mark.parametrize("line, text", [
    (typed("Move the backup to the new disk."), "Move the backup to the new disk."),
    (message("user", RULES, PLACE, kinds=["agents_md.instructions", "environments.environment_context"]), ""),
    (message("user", SKILL, kinds=["skills.selected_skill_instructions"]), ""),
    (message("user", PLACE, "Test the parser.", kinds=["environments.environment_context", "user.text"]), "Test the parser."),
    (typed('<image name=[Image #1] path="a.png">', "</image>", "Use this one."), "Use this one."),
    (typed('<image name=[Image #1] path="a.png">\n</image>\nUse this one.'), "Use this one."),
    (typed("\n# Files mentioned by the user:\n\n## a.png: /w/a.png\nImage attachment: true\n\n## My request:\nWhy is this red?"), "Why is this red?"),
    (typed("Read it with [$review](/w/skills/review/SKILL.md) and [the guide](/w/guide.md)."), "Read it with $review and [the guide](/w/guide.md)."),
    # Answers to questions of the agent: each stands before its question, a long one would push it out of the line
    (typed(ASKED % '[{"questionItemId": "1", "question": "The old disk is full. Which disk do you want? Do not send a key.", "answer": "The new one"}]'), "The new one (asked: Which disk do you want?)"),
    (typed(ASKED % '[{"question": "Which disk?", "answer": "The new one"}, {"question": "Name the day.", "answer": "Now"}]'), "The new one (asked: Which disk?); Now (asked: Name the day.)"),
    (typed(ASKED % ('[{"question": "Is it' + " right" * 90 + '?", "answer": "Yes"}]')), "Yes (asked: Is it" + " right" * 9 + " …" + " right" * 5 + "?)"),
    (typed(ASKED % '[{"question": "Which disk?"'), (ASKED % '[{"question": "Which disk?"').strip()),
    (typed(ASKED % '[{"question": "Which disk?", "answer": null}, {"question": "Now?", "answer": "Yes"}]'), "Yes (asked: Now?)"),
    # Only the kind counts where there is one
    (message("user", "Remember the disk.", kinds=["memories.instructions"]), ""), (typed("<skill> tags are broken, fix the parser."), "<skill> tags are broken, fix the parser."),
    # Older versions do not name the kinds
    (message("user", "<turn_aborted>\nThe user stopped the turn.\n</turn_aborted>"), ""), (message("user", "<user_instructions>\nUse tabs.\n</user_instructions>"), ""),
    (message("user", RULES), ""), (message("user", PLACE), ""), (message("user", SKILL), ""), (message("user", "Tag the release."), "Tag the release."),
    (message("developer", "Permissions: read only."), ""), (message("assistant", "Done."), ""),
    # The same message once more, as an event
    ({"type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "UserMessage", "content": [{"type": "text", "text": "Tag it."}]}}}, ""),
    ({"type": "response_item", "payload": None}, ""), ({"type": "response_item"}, ""), ({"type": "response_item", "payload": {"type": "message", "role": "user", "content": "text"}}, ""),
])
def test_what_the_user_typed_in_codex(line, text):
    assert sn.typed_text(line) == text


def changed(*paths, status="completed", **more):
    return {"type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "FileChange", "id": "x", "status": status, "changes": {p: {"type": "update", **more} for p in paths}}}}


SESSION = [{"type": "session_meta", "payload": {"id": "c-1", "cwd": "/w/demo"}}, message("user", RULES, PLACE, kinds=["agents_md.instructions", "environments.environment_context"]),
           typed("Test the parser."), message("user", SKILL, kinds=["skills.selected_skill_instructions"]), {"type": "response_item", "payload": {"type": "reasoning", "summary": []}},
           message("assistant", "We decided to test it on the new disk, because the old one is full."), changed(__file__, "/w/demo/deleted-again.py"), changed("/w/demo/old.py", move_path=sn.__file__), changed(sys.executable, status="declined"), {"type": "compacted", "payload": {"message": ""}},
           message("assistant", "All tests are green.\n\nShall I publish it?"), typed("Leave the docs alone.")]
NOTES = f"""USER REQUESTS: (latest first, the older ones may be done)
  - Leave the docs alone. (no reply yet)
  - Test the parser.

LAST REPLY (its opening): All tests are green.
QUESTION TO THE USER: Shall I publish it?

FILES MODIFIED:
  - {sn.__file__}
  - {__file__}"""


def _write(tmp_path, lines=SESSION):
    (tmp_path / "rollout.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    return tmp_path / "rollout.jsonl"


def _database(env):
    path = Path(env["HOME"]) / ("Library/Application Support" if sys.platform == "darwin" else ".local/share") / "mcp-memory/sqlite_vec.db"
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE memories (content TEXT, tags TEXT, memory_type TEXT, metadata TEXT, created_at REAL, deleted_at REAL, valid_until TEXT)")
        db.execute("INSERT INTO memories VALUES ('The backup runs at night.', 'proj:demo', 'decision', '{}', 1e9, NULL, NULL)")


def _start(hooks_dir, env, source, **payload):
    r = subprocess.run(["bash", str(hooks_dir / "memory-codex-session-start.sh")], env=env, check=True, capture_output=True, text=True, timeout=60,
                       input=json.dumps({"session_id": "c-1", "cwd": "/w/demo", "source": source, **payload}))
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout.strip() else ""


def test_a_codex_session_gets_its_notes_back(hooks_dir, hook_env, tmp_path):
    path = _write(tmp_path)
    assert sn.notes(str(path)) == NOTES
    assert _start(hooks_dir, hook_env, "compact", transcript_path=str(path)).startswith("B12 memory. Session: c-1.\n\n🗒 Where this session stood before the compaction:\n" + NOTES + "\n\n---")
    for source, more in (("startup", {"transcript_path": str(path)}), ("compact", {"transcript_path": None}), ("compact", {"transcript_path": str(tmp_path / "gone")})):
        assert "Where this session stood" not in _start(hooks_dir, hook_env, source, **more)


def test_the_notes_stand_before_what_may_be_cut(hooks_dir, hook_env, tmp_path):
    """Codex takes about 9,000 bytes. A long goal or old memories must not push the state of the work out."""
    _database(hook_env)
    goal = Path(hook_env["B12_DATA_DIR"]) / "state" / "active-codex-goal-c-1.txt"
    goal.parent.mkdir()
    goal.write_text("Rebuild the parser.\n" * 600)
    text = _start(hooks_dir, hook_env, "compact", transcript_path=str(_write(tmp_path)))
    assert text.startswith("B12 memory. Session: c-1.\n\n🗒 Where this session stood before the compaction:\n" + NOTES) and "Rebuild the parser." in text
    whole = Path(hook_env["B12_DATA_DIR"]) / "staging" / "spillover-c-1.md"
    assert "Rebuild the parser." in whole.read_text() and str(whole) in text
    whole.unlink()
    next(Path(hook_env["HOME"]).rglob("sqlite_vec.db")).with_name("forgotten-sessions").write_text("c-1\n")   # by memory_forget: no file about it any more
    text = _start(hooks_dir, hook_env, "compact", transcript_path=str(_write(tmp_path)))
    assert NOTES in text and str(whole) not in text and len(text.encode()) < 9_300 and not whole.exists()
    goal.unlink()
    text = _start(hooks_dir, hook_env, "compact", transcript_path=str(_write(tmp_path)))
    assert 0 < text.index("QUESTION TO THE USER") < text.index("📚 Project memories (demo), the newest first:\n- 2001-09-09 [decision] The backup runs at night.")


@pytest.mark.parametrize("hook", ["session-start", "pre-compact"])
def test_a_broken_reader_leaves_a_trace(hook, hooks_dir, hook_env, tmp_path):
    """What failed inside the hook never reached its log: the name was set too late."""
    broken = tmp_path / "hooks"
    shutil.copytree(hooks_dir, broken, ignore=shutil.ignore_patterns("scripts"))
    (broken / "scripts").mkdir()
    (broken / "scripts" / "session_note.py").write_text("raise RuntimeError('no reader')\n")
    r = subprocess.run(["bash", str(broken / f"memory-codex-{hook}.sh")], env={**hook_env, "B12_HOOK_DIR": str(broken)}, capture_output=True, text=True, timeout=60,
                       input=json.dumps({"session_id": "c-1", "cwd": "/w/demo", "source": "compact", "transcript_path": str(_write(tmp_path))}))
    logs = Path(hook_env["B12_DATA_DIR"]) / "memory-logs"
    assert (r.returncode, r.stderr) == (0, "") and "Where this session stood" not in r.stdout and any("rror" in f.read_text() for f in logs.glob("codex-hook-errors.log"))


def test_the_summary_of_a_compaction_is_no_reply(stored, tmp_path):
    """With a model of another provider Codex writes the summary like a reply, and the same text into the line "compacted"."""
    def compacted(text):
        return [message("assistant", text), {"type": "event_msg", "payload": {"type": "token_count"}}, {"type": "compacted", "payload": {"message": f"Another model wrote this summary:\n{text}"}}]
    lines = [typed("Test the parser."), message("assistant", "The tests are running."), *compacted("We decided to test the parser on the new disk, because the old one is full.")]
    assert sn.notes(str(_write(tmp_path, lines))) == "USER REQUESTS: (latest first, the older ones may be done)\n  - Test the parser.\n\nLAST REPLY (its opening): The tests are running."
    assert stored(tmp_path / "rollout.jsonl") == []
    lines[-1]["payload"]["message"] = ""   # the summary of OpenAI's own models is not in the transcript
    assert "LAST REPLY (its opening): We decided" in sn.notes(str(_write(tmp_path, lines)))


def test_the_statements_of_a_codex_session_are_stored(stored, tmp_path):
    want = ["  [decision] We decided to test it on the new disk, because the old one is full."]
    assert stored(_write(tmp_path), hook="memory-codex-pre-compact.sh") == want
    assert stored(_write(tmp_path), hook="memory-codex-pre-compact.sh", agent_id="a1", agent_type="worker") is None


def test_the_summary_of_a_codex_session_counts_only_typed_messages(tmp_path):
    info, messages = transcript_adapter.parse(str(_write(tmp_path)))
    assert info.platform == "codex" and [m.content for m in messages if m.role == "user"] == ["Test the parser.", "Leave the docs alone."]
    assert transcript_adapter.extract_files_modified(messages) == {__file__, sn.__file__, "/w/demo/deleted-again.py"}


def test_a_key_pasted_into_codex_leaves_no_piece(tmp_path, monkeypatch):
    """The message was cut to a line before the scrubber saw it. A key without its last line looks like no key any more."""
    monkeypatch.setenv("B12_DATA_DIR", str(tmp_path))
    import codex_session_end
    key = "-----BEGIN " + "PRIVATE KEY-----\n" + "MC4CAQAwBQYDK2VwBCIEIFakeFakeFake\n" * 12 + "-----END " + "PRIVATE KEY-----"
    summaries = []
    monkeypatch.setattr(codex_session_end, "get_db_path", lambda: str(_write(tmp_path)))
    monkeypatch.setattr(codex_session_end, "get_embedding", lambda text: None)
    monkeypatch.setattr(codex_session_end, "store_memory", lambda db, content, *args, **more: summaries.append(content) or 1)
    codex_session_end.process_rollout(str(_write(tmp_path, [*SESSION, typed(f"Use this one: {key}")])), force=True)
    assert "Use this one" in summaries[0] and "FakeFake" not in summaries[0]
    # Statements the user marked, with a key that goes on behind the place where the line is cut
    monkeypatch.setenv("B12_OPENCODE_MACRO_INGEST", "true")
    summaries.clear()
    codex_session_end.process_rollout(str(_write(tmp_path, [*SESSION, typed("[M#decision] Use the new key. " + "It is long. " * 28 + "gh" + "p_" + "a1B2c3D4e5" * 4)])), force=True)
    assert any(s.startswith("Use the new key.") and len(s) <= 400 for s in summaries) and not any("a1B2" in s for s in summaries)


def test_the_address_of_a_repository_is_stored_without_its_password(tmp_path):
    for url, kept in (("https://bob:Sesame77@git.example.com/o/r.git", "https://git.example.com/o/r.git"), ("ssh://git@github.com/o/r.git",) * 2, ("git@github.com:o/r.git",) * 2):
        assert transcript_adapter.parse(str(_write(tmp_path, [{"type": "session_meta", "payload": {"id": "c-1", "git": {"repository_url": url}}}])))[0].git_repo_url == kept


def test_an_odd_line_does_not_cost_the_summary(tmp_path):
    odd = [[], 7, {"type": "response_item", "payload": None}, {"type": "event_msg", "payload": []}, {"type": "session_meta"},
           {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": None}]}}]
    assert len(transcript_adapter.parse(str(_write(tmp_path, [SESSION[0], *odd, *SESSION[1:]])))[1]) == len(transcript_adapter.parse(str(_write(tmp_path)))[1]) == 4
