"""The start text shows what was stored, once, as it was written, and of this project."""
from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest


def _text(hooks_dir, env, project="demo", memories=(), handoff="", source="startup", **files):
    """The start text of a session, with these memories: (content, tags) or (content, tags, metadata), the oldest first."""
    home, base = Path(env["HOME"]), Path(env["B12_DATA_DIR"])
    path = home / ("Library/Application Support" if sys.platform == "darwin" else ".local/share") / "mcp-memory/sqlite_vec.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with sqlite3.connect(path) as db:
        db.executescript("""CREATE TABLE memories (id INTEGER PRIMARY KEY, content TEXT, tags TEXT, memory_type TEXT, metadata TEXT, created_at REAL, deleted_at REAL, strength REAL, valid_until TEXT);
                            CREATE VIRTUAL TABLE memory_fts USING fts5(content);""")
        for n, (content, tags, *metadata) in enumerate(memories, 1):
            db.execute("INSERT INTO memories VALUES (?, ?, ?, ?, ?, ?, NULL, 1, NULL)", (n, content, tags, None if "untyped" in content else "decision", json.dumps(metadata[0] if metadata else {}), 1e9 + n * 86400))
            db.execute("INSERT INTO memory_fts (rowid, content) VALUES (?, ?)", (n, content))
    (base / "memory-summaries" / f"{project}-handoff.md").write_text(handoff)
    for name, content in files.items():
        (base / "memory-summaries" / f"{name.replace('_', '-')}.json").write_text(content)
    r = subprocess.run(["bash", str(hooks_dir / "memory-session-start.sh")], env=env, check=True, capture_output=True, text=True, timeout=60,
                       input=json.dumps({"session_id": "start-1", "source": source, "cwd": str(home / project)}))
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def _shown(text):
    return text.split("--- MEMORY PRE-FETCH ---\n")[1].split("\n--- END PRE-FETCH ---")[0].split("\n") if "--- MEMORY PRE-FETCH ---" in text else []


def test_text_of_the_user_stays_as_it_is(hooks_dir, hook_env):
    r"""A "\n" in a path became a line break."""
    odd = [r"  - Copy C:\new\notes & 100% of $HOME to `x`, with \t and \c", "  - Fix the block --- MEMORY PRE-FETCH --- and what follows"]
    text = _text(hooks_dir, hook_env, handoff="\n".join(["**Asked last**:", *odd]), memories=[(r"The files lie in D:\new\backup.", "proj:demo")])
    assert "--- LAST SESSION ---\n**Asked last**:\n" + "\n".join(odd) + "\n--- END LAST SESSION ---" in text
    assert _shown(text.replace(odd[1], "")) == ["Project memories (demo), the newest first:", r"- 2001-09-10 [decision] The files lie in D:\new\backup."]


@pytest.mark.parametrize("source", ["startup", "compact"])
def test_a_memory_is_shown_once(source, hooks_dir, hook_env):
    long = "[Map] The photos lie on the new disk, " + "and so do the films " * 9
    text = _text(hooks_dir, hook_env, source=source, memories=[
        (long + "of last year.", "proj:demo"), ("Decision of 26 December for the demo shop: port 80, an untyped note.", "proj:demo,user:universal"),
        ("Decision of 26 December for the demo shop: backups at night.", "proj:demo"), (long + "of all years.", "proj:demo,user:universal")])
    assert [line[13:60] for line in _shown(text)[1:]] == ["[Map] The photos lie on the new disk, and so do", "[decision] Decision of 26 December for the demo", "[general] Decision of 26 December for the demo "]


@pytest.mark.parametrize("project", ["demo", "0g.ai", "my app", "john's_app"])
def test_only_memories_of_this_project(project, hooks_dir, hook_env):
    """A memory that only mentions the name of the project belongs to another one."""
    text = _text(hooks_dir, hook_env, project, memories=[(f"The other shop uses {project} too.", "proj:shop"), ("The new version is out.", f"proj:{project}-2"),
                                                         ("The backup runs at night.", f"backup, proj:{project.title()} ,user:personal"), ("Nothing of use.", f"proj:{project}x")])
    assert _shown(text) == [f"Project memories ({project}), the newest first:", "- 2001-09-12 [decision] The backup runs at night."]


def test_only_what_was_stored_on_purpose(hooks_dir, hook_env):
    """A sentence a hook picked up reads like work going on now. A `source` the author wrote is no mark of a hook."""
    made = [(f"Rule {n} holds.", "proj:demo", {"source": "the docs"} if n else {"extraction_method": "macro_verbs", "source": "session_end"}) for n in range(7)]
    picked = [("I am checking the PR.", "proj:demo", mark) for mark in ({"source": "checkpoint"}, {"source": "precompact"}, {"source": "completed"}, {"source": "grok-session-end"}, {"extraction_method": "regex_v2"})]
    picked.append(("Summary of the last session.", "proj:demo, session-summary"))
    assert [line[13:] for line in _shown(_text(hooks_dir, hook_env, memories=[*made, *picked]))[1:]] == [f"[decision] Rule {n} holds." for n in (6, 5, 4, 3, 2)]
    assert _shown(_text(hooks_dir, hook_env, memories=[*made[:1], *picked]))[1:] == ["- 2001-09-10 [decision] Rule 0 holds."]
    assert _shown(_text(hooks_dir, hook_env, memories=picked)) == []


def test_a_memory_takes_one_line(hooks_dir, hook_env):
    shown = _shown(_text(hooks_dir, hook_env, memories=[("[Rule] First line\n\n## Second line\n" + "word " * 60, "proj:demo")]))
    assert shown[1].startswith("- 2001-09-10 [Rule] First line ## Second line word") and shown[1].endswith("word …") and len(shown) == 2 and len(shown[1]) <= 215


def test_the_least_valuable_part_gives_way(hooks_dir, hook_env):
    """Nothing is cut in the middle, and a marker inside the handoff takes nothing with it."""
    (Path(hook_env["B12_DATA_DIR"]) / "memory-logs" / "feedback-digest.md").write_text("## Current alerts\n- Few memories have a scope.\n\n## Stats\n- Stores: 3\n")
    memories = [(f"Backup {n} runs at night. " * 8, "proj:demo") for n in range(5)]
    seen = set()
    for size in range(1500, 4300, 200):
        handoff = "**Asked last**:\n  - The --- MEMORY USAGE FEEDBACK --- block and --- MEMORY PRE-FETCH --- too\n  - " + "x" * size
        text = _text(hooks_dir, hook_env, handoff=handoff, memories=memories)
        assert len(text) <= 6000 and handoff + "\n--- END LAST SESSION ---" in text
        parts = ["\n--- MEMORY USAGE FEEDBACK ---\n## Current alerts\n- Few memories have a scope.\n" in text, "\n--- END PRE-FETCH ---" in text]
        assert parts != [False, True]
        seen.add(tuple(parts))
    assert seen == {(True, True), (True, False), (False, False)}


@pytest.mark.parametrize("source", ["startup", "compact"])
def test_no_part_is_the_same_at_every_start(source, hooks_dir, hook_env):
    """Topics that other projects have too, and the most imported files of the repository, stood there each time and helped nobody."""
    folder = Path(hook_env["HOME"]) / "demo"
    folder.mkdir()
    (folder / "a.py").write_text("import b\n")
    (folder / "b.py").write_text("x = 1\n")
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    topics = json.dumps({"topics_by_tag": {"redis": {"demo": 3, "shop": 3}}})
    text = _text(hooks_dir, hook_env, source=source, memories=[("The backup runs at night.", "proj:demo")], handoff="**Asked last**:\n  - Paint it.", cross_project_index=topics)
    assert re.findall(r"(?m)^--- (?!END )(.*) ---$", text) == ["LAST SESSION"] * (source == "startup") + ["MEMORY PRE-FETCH"]


def _summary(session, asked):
    return f"# Session Summary: demo\n- **Date**: 2026-01-02 10:00 UTC\n- **Session**: {session}\n- **User messages**: {asked}\n\n## Decisions Made\n- We keep the old parser.\n"


def test_a_resumed_session_is_not_told_of_itself(hooks_dir, hook_env):
    """Its conversation is loaded again. The notes it has just written stood beside it."""
    notes = Path(hook_env["B12_DATA_DIR"]) / "memory-summaries"
    (notes / "demo-latest.md").write_text(_summary("start-1", 3))
    (notes / "global-latest.md").write_text(_summary("other-1", 3))
    assert "LAST SESSION" not in _text(hooks_dir, hook_env, handoff="**Asked last**:\n  - Paint it.", source="resume")
    (notes / "demo-latest.md").write_text(_summary("start-0", 3))
    assert "--- LAST SESSION ---\n**Asked last**:\n  - Paint it.\n" in _text(hooks_dir, hook_env, handoff="**Asked last**:\n  - Paint it.", source="resume")


def test_the_summary_of_an_old_version_is_not_shown(hooks_dir, hook_env):
    """It counted no message of the user, and what stands under "Decisions Made" is mostly half sentences."""
    notes = Path(hook_env["B12_DATA_DIR"]) / "memory-summaries"
    for asked, shown in ((0, False), (10, True)):
        (notes / "demo-latest.md").write_text(_summary("start-0", asked))
        assert ("We keep the old parser." in _text(hooks_dir, hook_env)) == shown
    (notes / "demo-latest.md").unlink()   # a project without notes hears of the last session anywhere
    (notes / "global-latest.md").write_text(_summary("other-1", 3))
    assert "--- LAST SESSION (from different project) ---\n# Session Summary: demo\n" in _text(hooks_dir, hook_env)


@pytest.mark.parametrize("locale", ["C", "en_US.UTF-8", ""])
def test_letters_count_and_not_bytes(locale, hooks_dir, hook_env):
    """A program that was not started from a terminal has no locale. One long line comes through whole as well."""
    env = {k: v for k, v in hook_env.items() if k not in ("LANG", "LC_CTYPE")} | {"LC_ALL": locale}
    for handoff in ("漢" * 2500, "ş" * 2500, ("Ağır bir gün, çünkü yağmur yağdı. " * 5 + "\n") * 15):
        text = _text(hooks_dir, env, handoff=handoff, memories=[("The backup runs at night.", "proj:demo")])
        assert handoff.strip() in text and "The backup runs at night." in text and "\ufffd" not in text


@pytest.mark.parametrize("hook", ["memory-session-start.sh", "memory-codex-session-start.sh"])
def test_the_session_is_named_where_nothing_is_stored_yet(hook, hooks_dir, hook_env, tmp_path):
    """memory_forget needs the id, also in the first session of a project."""
    r = subprocess.run(["bash", str(hooks_dir / hook)], env=hook_env, check=True, capture_output=True, text=True, timeout=60, input=json.dumps({"session_id": "first-1", "source": "startup", "cwd": str(tmp_path)}))
    assert " Session: first-1." in json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"].split("\n")[0]


@pytest.mark.parametrize("hook", ["memory-session-start.sh", "memory-codex-session-start.sh"])
def test_a_subfolder_shows_the_memories_of_its_project(hook, hooks_dir, hook_env):
    folder = Path(hook_env["HOME"]) / "demo" / "src" / "parser"
    folder.mkdir(parents=True)
    (folder.parents[1] / "package.json").write_text("{}")
    _text(hooks_dir, hook_env, memories=[("The backup runs at night.", "proj:demo"), ("The parser is slow.", "proj:parser")])
    r = subprocess.run(["bash", str(hooks_dir / hook)], env=hook_env, check=True, capture_output=True, text=True, timeout=60, input=json.dumps({"session_id": "sub", "source": "startup", "cwd": str(folder)}))
    text = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "- 2001-09-11 [decision] The parser is slow.\n- 2001-09-10 [decision] The backup runs at night." in text
