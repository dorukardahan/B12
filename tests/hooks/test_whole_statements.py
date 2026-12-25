"""Automatic capture stores whole statements, never a piece of a sentence.

The capture patterns match on a word such as "because", "since", "yerine" or
"çünkü". The hooks stored the match itself (or a fixed window around it), so a
memory began wherever that word stood. These tests run the real hooks on made-up
text and compare every capture with the sentences of that text.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

# One paragraph per entry, one sentence per item. Every capture must be a run of
# neighbouring sentences from one paragraph.
EN = [
    ["The importer now reads every file in two passes and writes one report per folder.",
     "We kept the old parser instead of the new one because the new one drops comments.",
     "It was a close call, since both parsers pass the same tests.",
     "The release went out on the same day."],
    ["The nightly job failed for a week.",
     "The root cause was a lock file that the cleanup step never removed."],
]
TR = [
    ["Önbellek artık diskte duruyor ve her sabah kendini baştan kuruyor.",
     "Redis yerine SQLite kullanıyoruz, çünkü tek makinede ayrı bir sunucu istemiyor.",
     "Bu yüzden kurulumdan bir adım kalktı, çünkü ayrı servis yok.",
     "Sürüm aynı gün yayına çıktı."],
    ["Yedekleme her gece çalışıyor.",
     "Hatanın nedeni saat dilimiydi, çünkü sunucu UTC ile çalışıyor."],
]


def _text(paragraphs):
    return "\n\n".join(" ".join(p) for p in paragraphs)


def _runs(paragraphs):
    return {" ".join(p[i:j]) for p in paragraphs for i in range(len(p)) for j in range(i + 1, len(p) + 1)}


def _bare(capture):
    return re.sub(r"^\[[^\]]+\]\s*", "", capture)


def _run(hooks_dir, env, name, payload):
    r = subprocess.run(["bash", str(hooks_dir / name)], input=json.dumps(payload), env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr


def _buffer(env, sid):
    path = Path(env["B12_DATA_DIR"]) / "memory-staging" / "checkpoint" / f".buffer-{sid[:12]}.jsonl"
    deadline = time.time() + 15
    while time.time() < deadline:  # the scan runs in a detached worker
        if path.exists() and path.read_text().endswith("\n"):
            return [json.loads(line)["content"] for line in path.read_text().splitlines()]
        time.sleep(0.05)
    return []


HOOKS = {
    "memory-turn-end.sh": lambda t: {"last_assistant_message": t},
    "memory-subagent-stop.sh": lambda t: {"last_assistant_message": t, "agent_type": "Explore"},
    "memory-checkpoint.sh": lambda t: {"tool_name": "Write", "tool_input": {"file_path": "notes.md", "content": t}},
}


@pytest.mark.parametrize("paragraphs", [EN, TR], ids=["en", "tr"])
@pytest.mark.parametrize("hook", HOOKS)
def test_buffered_captures_are_whole_sentences(hook, paragraphs, hooks_dir, hook_env, tmp_path):
    sid = f"whole-{len(hook)}-{len(paragraphs[0][0])}"
    # Filler keeps the text above the hooks' minimum length without matching a pattern.
    text = _text(paragraphs + [["Nothing else happened today."] * 6])
    _run(hooks_dir, hook_env, hook, {"session_id": sid, "cwd": str(tmp_path), **HOOKS[hook](text)})
    got = [_bare(c) for c in _buffer(hook_env, sid)]
    assert got, "the hook captured nothing"
    assert not [c for c in got if c not in _runs(paragraphs)], got
    assert any(paragraphs[0][1] in c for c in got), got
    # A sentence that leans on the one before it is stored together with it.
    assert not [c for c in got if c.startswith(paragraphs[0][2][:6])], got


def _transcript(tmp_path, paragraphs):
    path = tmp_path / "transcript.jsonl"
    rows = [{"type": "assistant", "message": {"content": [{"type": "text", "text": _text(paragraphs)}]}}]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


@pytest.mark.parametrize("paragraphs", [EN, TR], ids=["en", "tr"])
def test_compaction_notes_are_whole_sentences(paragraphs, hooks_dir, hook_env, tmp_path):
    _run(hooks_dir, hook_env, "memory-precompact.sh", {
        "session_id": "whole-pc", "cwd": str(tmp_path), "transcript_path": str(_transcript(tmp_path, paragraphs))})
    notes = (Path(hook_env["B12_DATA_DIR"]) / "memory-staging" / "precompact-whole-pc.txt").read_text()
    work = [_bare(line.strip()) for line in notes.splitlines() if line.startswith("  [")]
    assert work and not [w for w in work if w not in _runs(paragraphs)], work


@pytest.mark.parametrize("paragraphs", [EN, TR], ids=["en", "tr"])
def test_session_summary_bullets_are_whole_sentences(paragraphs, hooks_dir, hook_env, tmp_path):
    cwd = tmp_path / "demo"
    cwd.mkdir()
    _run(hooks_dir, hook_env, "memory-session-end.sh", {
        "session_id": "whole-se", "cwd": str(cwd), "reason": "clear",
        "transcript_path": str(_transcript(tmp_path, paragraphs))})
    summary = (Path(hook_env["B12_DATA_DIR"]) / "memory-summaries" / "demo-latest.md").read_text()
    body = summary.split("- **Scope tags**", 1)[1].splitlines()[1:]
    bullets = [line[2:] for line in body if line.startswith("- ")]
    assert bullets and not [b for b in bullets if b not in _runs(paragraphs)], bullets


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import shared_patterns as sp  # noqa: E402

PATTERNS = [(sp.DECISION_RE, "decision", 8), (sp.ERROR_RE, "error", 8), (sp.REASON_RE, "reasoning", 6)]


@pytest.mark.parametrize("text, expected", [
    # Hard-wrapped lines are one sentence; a date like "25. Kasım" does not end one.
    ("Redis yerine SQLite kullanıyoruz, çünkü tek makinede ayrı bir sunucu istemiyor ve\n25. Kasım sürümü de böyle.",
     ["Redis yerine SQLite kullanıyoruz, çünkü tek makinede ayrı bir sunucu istemiyor ve 25. Kasım sürümü de böyle."]),
    # A sentence may open with a code name.
    ("- `build.sh` stops early, because the cache folder is missing.",
     ["`build.sh` stops early, because the cache folder is missing."]),
    # The match may run on into the next sentence; only its own sentence is stored.
    ("The new parser is fixed now. Old files still load.", ["The new parser is fixed now."]),
    # Decisions come first, whatever the order in the text.
    ("The job ran twice because the timer was doubled. We decided to keep a single timer.",
     ["We decided to keep a single timer.", "The job ran twice because the timer was doubled."]),
    # Nothing to store: quotes, code, open ends, questions, next steps, a lean on nothing.
    ("> We decided to move the service to another region.", []),
    ("```\nWe decided to move the service to another region.\n```", []),
    ("We decided to move three services, because of the cost:", []),
    ("Should we use Postgres instead of SQLite because of the load?", []),
    ("I'll use the review skill for this because the diff is large.", []),
    ("This is slower, because every row is read twice.", []),
    ("since the reboot the job has been stuck on the first step.", []),
])
def test_only_statements_that_stand_alone(text, expected):
    assert [s for s, _, _ in sp.extract_statements(text, PATTERNS)] == expected


@pytest.mark.parametrize("text", [
    "We kept the old parser because it still works. " * 4000,
    "1. " * 40000 + "because the list never ends.",
], ids=["one endless paragraph", "one endless row of numbers"])
def test_time_grows_with_the_text_only(text):
    """The Stop hook has a few seconds for the whole reply."""
    start = time.monotonic()
    sp.extract_statements(text, PATTERNS)
    assert time.monotonic() - start < 5
