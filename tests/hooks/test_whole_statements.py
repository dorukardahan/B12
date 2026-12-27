"""Automatic capture stores whole statements, never a piece of a sentence.

The hooks stored the match of a word such as "because" or "çünkü", so a memory began wherever that
word stood. These tests run the real hooks on made-up text and compare every capture with its sentences.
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


def _transcript(tmp_path, *replies):
    path = tmp_path / "transcript.jsonl"
    rows = [{"type": "assistant", "message": {"content": [{"type": "text", "text": _text(paragraphs)}]}} for paragraphs in replies]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


@pytest.mark.parametrize("paragraphs", [EN, TR], ids=["en", "tr"])
def test_what_a_compaction_stores_are_whole_sentences(paragraphs, stored, tmp_path):
    work = [_bare(line.strip()) for line in stored(_transcript(tmp_path, paragraphs))]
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


FILLER = ["Nothing else happened today."] * 9


@pytest.mark.parametrize("hook", ["memory-turn-end.sh", "memory-subagent-stop.sh"])
def test_the_conclusion_at_the_end_of_a_reply_is_kept(hook, hooks_dir, hook_env, tmp_path):
    early = [[f"We went with the {part} module first and read its tests."] for part in ("parser", "writer", "cache", "timer", "report")]
    text = _text(early + [FILLER, ["We decided to ship the smaller importer in March."]])
    _run(hooks_dir, hook_env, hook, {"session_id": f"end-{len(hook)}", "cwd": str(tmp_path), **HOOKS[hook](text)})
    assert "We decided to ship the smaller importer in March." in map(_bare, _buffer(hook_env, f"end-{len(hook)}"))


@pytest.mark.parametrize("hook", ["memory-turn-end.sh", "memory-checkpoint.sh"])
def test_a_labelled_note_is_kept_once_and_whole(hook, hooks_dir, hook_env, tmp_path):
    text = _text([["[Decision] Use pnpm for every install, because one store serves all repositories"], FILLER])
    _run(hooks_dir, hook_env, hook, {"session_id": f"label-{len(hook)}", "cwd": str(tmp_path), **HOOKS[hook](text)})
    assert _buffer(hook_env, f"label-{len(hook)}") == [text.split("\n")[0]]


def test_the_checkpoint_hook_reads_prose_files_only(hooks_dir, hook_env, tmp_path):
    for path in ("/w/a.py", "/w/bin/deploy", "/w/notes.adoc"):
        _run(hooks_dir, hook_env, "memory-checkpoint.sh", {"session_id": "prose-only", "cwd": str(tmp_path), "tool_name": "Write", "tool_input": {
            "file_path": path, "content": f"We chose rsync instead of scp for {path}, because it resumes uploads."}})
    assert _buffer(hook_env, "prose-only") == ["We chose rsync instead of scp for /w/notes.adoc, because it resumes uploads."]


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import shared_patterns as sp  # noqa: E402

PATTERNS = [(sp.DECISION_RE, "decision", 8), (sp.ERROR_RE, "error", 8), (sp.LEARNING_RE, "learning", 7), (sp.REASON_RE, "reasoning", 6)]


@pytest.mark.parametrize("paragraphs", [EN, TR], ids=["en", "tr"])
def test_codex_returns_whole_sentences(paragraphs, tmp_path, monkeypatch):
    import codex_session_end as codex
    rows = [{"type": "session_meta", "payload": {"id": "whole-codex-1", "cwd": "/w/demo", "timestamp": "2026-01-01T00:00:00Z"}}] + [
        {"type": "response_item", "payload": {"type": "message", "role": role, "content": [{"type": "output_text", "text": _text(paragraphs)}]}}
        for role in ("assistant", "assistant", "assistant")]
    (tmp_path / "rollout.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    seen = []
    monkeypatch.setattr(codex, "_scrub_text", lambda t: seen.append(t) or t)
    codex.process_rollout(str(tmp_path / "rollout.jsonl"), force=True)
    summary = next(t for t in reversed(seen) if t.startswith("# Session Summary"))
    bullets = [line[2:] for line in summary.split("## ", 1)[1].splitlines() if line.startswith("- ")]
    assert bullets and not [c for c in bullets if c not in _runs(paragraphs)], bullets


WHOLE = [  # stored exactly as written
    "We moved to Node 22. The old one was slow.", "The client uses max. 3 retries, because the API bans faster callers.",
    "It turns out that the cache folder is wiped on every reboot.", "Because the new parser drops comments, we decided to keep the old one.",
    "Instead of Redis we decided to use SQLite, because one machine needs no server.", "%40 daha hızlı çalışıyor, çünkü önbellek bellekte duruyor.",
    "Bu projede npm yerine pnpm kullanıyoruz, çünkü kilit dosyası daha küçük.", "Redis yerine SQLite kullanmaya karar verdik.",
    "Bundan sonra yedek için kasa yerine bulut kullanacağız, çünkü disk doldu.", "Why SQLite? Because the app runs on one machine."]


@pytest.mark.parametrize("text, expected", [
    *[(text, [text]) for text in WHOLE[1:]],
    (WHOLE[0].replace("moved to", "switched to"), ["We switched to Node 22."]),
    # A list item and a paragraph end without a period, and may open with a product name.
    ("What changed:\n\n- npm was replaced with pnpm because installs took four minutes\n- ✅ Fixed the race in the timer\n\n**We decided to keep SQLite.** 🎉",
     ["We decided to keep SQLite.", "Fixed the race in the timer", "npm was replaced with pnpm because installs took four minutes"]),
    ("We went with two rules:\n- keep SQLite\n- drop the cache", ["We went with two rules: keep SQLite; drop the cache"]),
    # Hard-wrapped lines are one sentence; a date like "25. Kasım" does not end one.
    ("Redis yerine SQLite kullanıyoruz, çünkü tek makinede ayrı bir sunucu istemiyor ve\n25. Kasım sürümü de böyle.",
     ["Redis yerine SQLite kullanıyoruz, çünkü tek makinede ayrı bir sunucu istemiyor ve 25. Kasım sürümü de böyle."]),
    ("We decided to replace the cache with\nSQLite because Redis needs a separate server.", ["We decided to replace the cache with SQLite because Redis needs a separate server."]),
    ("- `build.sh` stops early, because the cache folder is missing.", ["`build.sh` stops early, because the cache folder is missing."]),
    # An open bracket does not swallow the sentences after it.
    ("The screen is 27\" wide. We decided to keep it. The rest is unchanged.", ["We decided to keep it."]),
    # Decisions come first, whatever the order in the text.
    ("The job ran twice because the timer was doubled. We decided to keep a single timer.",
     ["We decided to keep a single timer.", "The job ran twice because the timer was doubled."]),
    ("```make```\n\nWe decided to keep a single timer.", ["We decided to keep a single timer."]),
    # Nothing to store: quotes, code, front matter, open ends, questions, next steps, a lean on nothing.
    ("> We decided to move the service to another region.", []),
    ("```\nWe decided to move the service to another region.\n```", []),
    ("---\nname: note\ndescription: we decided to move the service because of the cost.\n---\n", []),
    ("We decided to move three services, because of the cost:", []),
    ("We changed the address in the settings because of\n```\nregion = 2\n```\nsince the old region closes in March.", []),
    ("Should we use Postgres instead of SQLite because of the load?", []),
    ("I'll use the review skill for this because the diff is large.", []),
    # In Turkish the verb at the end tells what the agent is about to do. A recommendation, or what it cannot do, has the same form.
    *[(text, []) for text in ("Kapının boyasında bir sorun kaldı, sebebini yarın arayacağım.", "Eski sunucu yerine yeni sunucuyu yarın deneyeceğim.", "Kopya bozuk çıktı, bu yedek yerine öbürünü kuruyorum…",
                              "Eski adı bırakmaya karar verdik ve belgeleri buna göre düzelteceğim.", "Bu yedek yerine öbürünü kurmayacağım.")],
    *[(text, [text]) for text in ("Bu sunucu yerine küçük olanı öneriyorum.", "Bu sunucu yerine küçük olanı tavsiye ediyorum.", "İzin eksik olduğu için eski sunucu yerine yenisini kuramıyorum.",
                                  "Bu sunucu yerine küçük olanı önermiyorum.", "Eski sürüm yerine yenisini kurmanı tavsiye etmiyorum.", "Yetkim olmadığı için eski anahtar yerine yenisini kuramayacağım.",
                                  "Eski sunucu yerine yenisini kurdum.", 'Metinde "yazıyorum" yerine "yazacağım" kullandık.')],
    ("This is slower, because every row is read twice.", []),
    # Somebody else's words and examples are no statement, own words around them are one.
    *[(text, []) for text in ('"We decided to use PostgreSQL instead of SQLite, because ..." is never found.', "The title says 'We decided to keep SQLite' in small letters.",
                              "Başlıkta “Redis yerine SQLite kullanıyoruz, çünkü tek makine var” yazıyor.", "Under the plan stands «we decided to wait because of the rain» in red.",
                              "The title says 'We don't use Redis because it is slow' in small letters.", "The title says ‘We don’t use Redis because it is slow’ in small letters.",
                              "Başlıktaki 'Redis yerine SQLite kullanıyoruz, çünkü tek makine var'ı sildim.", "The heading is _'We stay because of the rain'_ in red.")],
    *[(text, [text]) for text in ('We decided to call it "Compact", because the old name was taken.', "Klasöre 'yedek' adını verdik, çünkü eski ad doluydu.",
                                  "The hook turns it into `general`'s form, because an old daemon may still send `''` as the type.",
                                  "B12'nin testleri yavaştı, çünkü her biri 3'er sunucu açıyordu.",
                                  'The 27" screen was replaced because the 32" one shows two files side by side.',
                                  'The size is 27 " wide because the 32 " panel did not fit.',
                                  'We escape `"` in the title, because the shell reads `"` as the end of the text.',
                                  '`"` işaretini kaçırıyoruz, çünkü kabuk `"` işaretini metnin sonu sayıyor.')],
])
def test_only_statements_that_stand_alone(text, expected):
    assert [s for s, _, _ in sp.extract_statements(text, PATTERNS)] == expected


@pytest.mark.parametrize("title", ["`★ Insight ─────────────────────────────────────`", "── Not ──────────", "═══════════════"])
def test_a_line_drawn_around_a_title_ends_the_paragraph(title):
    text = f"{title}\nWe keep SQLite because one machine needs no broker. The rest stays.\n`─────────────────`\nÇünkü bu yarım."
    assert [s for s, *_ in sp.extract_statements(text, PATTERNS)] == ["We keep SQLite because one machine needs no broker."]


def test_clip_leaves_no_piece_of_a_sentence():
    text = "We keep max. 3 copies of config.toml, because\nit is read often. " * 9
    assert not [n for n in range(len(text)) if sp.clip(text, n).replace(text[:63], "").strip()]


@pytest.mark.parametrize("text", [
    "We kept the old parser because it still works. " * 4000,
    "1. " * 40000 + "because the list never ends.",
    "„a b " * 20000 + "because no mark is closed.",
], ids=["one endless paragraph", "one endless row of numbers", "marks that never close"])
def test_time_grows_with_the_text_only(text):
    """The Stop hook has a few seconds for the whole reply."""
    start = time.monotonic()
    sp.extract_statements(text, PATTERNS)
    assert time.monotonic() - start < 5


def test_claude_codes_own_helpers_are_not_quoted(hooks_dir, hook_env, tmp_path):
    """The agent that writes the summary of a compaction has no type. Its text repeats the session, half of it out of context."""
    for sentence, fields in (("We decided to keep SQLite in the second try.", {}), ("We decided to keep the old parser.", {"agent_type": "Explore"})):
        _run(hooks_dir, hook_env, "memory-subagent-stop.sh", {"session_id": "helpers", "cwd": str(tmp_path), "last_assistant_message": _text([[sentence], FILLER, FILLER]), **fields})
        time.sleep(0.5)   # the hook stores in the background; the second call shows that this is long enough
    assert _buffer(hook_env, "helpers") == ["[subagent:Explore] We decided to keep the old parser."]
