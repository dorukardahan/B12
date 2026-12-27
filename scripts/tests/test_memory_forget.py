"""memory_forget does what it says: what it makes private is seen nowhere until somebody restores it.

Two of its modes only set the tag `private`, which nothing read. Every search still showed the memory, and a
session forgotten while it ran was written down again when it ended.
"""
from __future__ import annotations

import asyncio
import gzip
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import b12_cli  # noqa: E402
import b12_gc  # noqa: E402
import b12_health_report  # noqa: E402
import codex_session_end  # noqa: E402
import export_import  # noqa: E402
from shared_patterns import notes_lock  # noqa: E402
from write_time_merge import merge_or_insert, upsert_session_summary  # noqa: E402

server = pytest.importorskip("b12_mcp_server")
sqlite_vec = pytest.importorskip("sqlite_vec")

KEY = "The spare key lies under the blue pot."
SESSION = "session-of-the-blue-pot"


@pytest.fixture
def store(tmp_path, monkeypatch):
    """The tools of the server on a store of their own: call(tool, ...), rows(sql, ...), add(text, ...) -> hash."""
    path, notes, forgotten = tmp_path / "store.db", tmp_path / "data" / "memory-summaries", tmp_path / "forgotten-sessions"
    notes.mkdir(parents=True)
    monkeypatch.setenv("B12_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("B12_DISABLE_FRAGMENT_FILTER", "1")   # short sentences do for these tests
    monkeypatch.setattr(server, "DB_PATH", str(path))
    monkeypatch.setattr(server, "daemon_request", lambda *a, **k: None)

    def call(name, *args, **kwargs):
        tool = getattr(server, name)
        answer = asyncio.run(getattr(tool, "fn", tool)(*args, **kwargs))
        if name == "memory_forget" and forgotten.exists():   # the list for the store, and its copy for the hooks
            assert [r[0] for r in rows("SELECT id FROM b12_forgotten_sessions ORDER BY rowid")] == forgotten.read_text().split()
        return answer

    @contextmanager
    def opened():
        with closing(sqlite3.connect(path)) as db, db:
            db.enable_load_extension(True)
            sqlite_vec.load(db)
            yield db

    def rows(sql, *args):
        with opened() as db:
            return db.execute(sql, args).fetchall()

    def add(text, kind="decision", **metadata):
        call("memory_store", text, {"tags": ["proj:demo"], "type": kind, **metadata})
        return rows("SELECT content_hash FROM memories WHERE content = ?", text)[0][0]

    asyncio.run(server._init_db())
    yield SimpleNamespace(call=call, opened=opened, rows=rows, add=add, path=path, notes=notes, forgotten=forgotten,
                          live=lambda: [r[0] for r in rows("SELECT content FROM memories WHERE deleted_at IS NULL AND memory_type != 'system' ORDER BY id")])
    asyncio.run(server._shutdown_db())


def test_a_private_memory_is_seen_nowhere(store):
    digest = store.add(KEY)
    tyre = "The spare tyre lies in the cellar."
    store.add(tyre)
    answer = store.call("memory_forget", digest, reason="not for others")
    found = store.call("memory_search", query="spare")
    assert tyre in found and KEY not in found and KEY not in store.call("memory_session_context", "demo")
    assert store.live() == [tyre]
    assert digest in answer and "restore" in answer
    assert "others" not in store.call("memory_search", query="others")   # the reason tells what it is about
    export_import.export_memories(str(store.path), str(store.path.with_name("all.b12")))
    exported = gzip.decompress(store.path.with_name("all.b12").read_bytes()).decode()
    assert tyre in exported and KEY not in exported


WAYS_BACK = {
    "stored again": lambda s, digest: s.call("memory_store", KEY, {"tags": ["proj:demo"]}),
    "undeleted": lambda s, digest: s.call("memory_update", digest, {"deleted_at": None}),
    "imported": lambda s, digest: _import(s, "merge") and None,
    "imported in place of all": lambda s, digest: _import(s, "replace") and None,
}


def _import(store, mode, *more):
    """An archive with KEY, a memory that nobody has hidden, and `more`. Returns how many were imported."""
    records = [{"_type": "manifest", "count": 2 + len(more), "schema": 1}, *({"_type": "memory", "tags": "proj:demo", "memory_type": "decision", **r} for r in ({"content": KEY}, {"content": "The oven is new."}, *more))]
    with gzip.open(store.path.with_name("old.b12"), "wt") as archive:
        archive.write("\n".join(map(json.dumps, records)))
    done = export_import.import_memories(str(store.path), str(store.path.with_name("old.b12")), mode)
    assert not done.errors and "The oven is new." in store.live()
    store.call("memory_delete", store.rows("SELECT content_hash FROM memories WHERE content = 'The oven is new.'")[0][0])
    return done.memories_imported


@pytest.mark.parametrize("way", WAYS_BACK)
def test_only_restore_brings_it_back(way, store):
    digest = store.add(KEY)
    store.call("memory_forget", digest)
    answer = WAYS_BACK[way](store, digest)
    assert store.live() == []
    assert answer is None or "private" in answer and "restore" in answer   # it must not claim that it is stored now
    store.call("memory_forget", digest[:16], mode="restore")   # as the audit row shows it
    assert store.live() == [KEY] and KEY in store.call("memory_search", query="blue pot")
    tags, metadata = store.rows("SELECT tags, metadata FROM memories WHERE content = ?", KEY)[0]
    assert "private" not in tags and "private" not in metadata


def test_the_dashboard_shows_no_text_of_what_is_hidden(store, monkeypatch):
    """It tells an open page which cards to take away, and which one is back."""
    monkeypatch.setitem(sys.modules, "flask", MagicMock())
    monkeypatch.delitem(sys.modules, "dashboard_server", raising=False)
    import dashboard_server
    digest, events = store.add(KEY), []
    for mode in ("privatize", "restore"):
        with store.opened() as db:
            db.execute("UPDATE memories SET created_at = 1, updated_at = 1, deleted_at = deleted_at - 1000")
        store.call("memory_forget", digest, mode=mode)
        with store.opened() as db:
            db.row_factory = sqlite3.Row
            events += [(e["event"], e["preview"]) for e in dashboard_server._collect_changed_memory_events(db, time.time() - 60) if e["memory_type"] != "system"]
    monkeypatch.delitem(sys.modules, "dashboard_server")
    assert events == [("deleted", ""), ("updated", KEY)]


@pytest.mark.parametrize("private", [True, {"by": "me"}, "yes"])
def test_metadata_of_a_caller_is_no_mark(private, store):
    digest = store.add(KEY, private=private)
    assert "Private now" in store.call("memory_forget", digest) and store.live() == []
    store.call("memory_forget", digest, mode="restore")
    store.call("memory_delete", digest)
    store.call("memory_update", digest, {"deleted_at": None})
    assert store.live() == [KEY]


def test_an_update_leaves_a_private_memory_alone(store):
    digest = store.add(KEY)
    store.call("memory_forget", digest)
    assert "stays hidden" in store.call("memory_update", digest, {"deleted_at": 1, "metadata": {"b12_private": None}, "tags": ["proj:demo", "new"]})
    assert "stays hidden" in store.call("memory_forget", digest)
    store.call("memory_forget", digest, mode="restore")
    assert store.rows("SELECT tags FROM memories WHERE content = ?", KEY) == [("proj:demo",)]


@pytest.mark.parametrize("hide", ["memory_forget", "memory_delete"])
def test_a_hidden_sentence_does_not_cost_the_others(hide, store):
    """The end of a session stores all its sentences in one go. A hidden one among them raised an error."""
    store.call(hide, store.add(KEY))
    with store.opened() as db:
        done = [merge_or_insert(db, text, None, "proj:demo", "decision", {}, b"\0\0\x80?" + b"\0" * 4092, datetime.now(timezone.utc)).action for text in (KEY, "The gate is green.")]
    assert store.live() == ["The gate is green."] and done == ["noop_duplicate", "inserted"]


def test_codex_knows_a_private_text_too(store):
    """The hash of what Codex stores has a salt, so that the store does not see that it has the text."""
    store.call("memory_forget", store.add(KEY))
    for text in (KEY, "The gate is green."):
        codex_session_end.store_memory(str(store.path), text, "{}", "proj:demo", None, "decision", hash_salt="git:x")
    assert store.live() == ["The gate is green."]


def test_other_memories_with_the_same_text_are_named(store):
    """Hooks store a sentence again with a label before it, or in a summary."""
    digest, other = store.add(KEY), store.add(f"[decision] {KEY}")
    answer = store.call("memory_forget", digest)
    assert other in answer and digest not in answer.split("Still visible")[1].split(".")[0]


def _collect(store):
    b12_gc.collect(str(store.path), age_days=-1, dry_run=False, vacuum=False, logger=logging.getLogger("test"))


def _audit(store, days=100):
    """memory-quality-audit.sh --fix, that many days later"""
    script = (Path(server.__file__).parents[1] / "hooks" / "memory-quality-audit.sh").read_text()
    code = script.split("<< 'PYEOF'\n")[1].split("\nPYEOF")[0]
    home = store.path.parent / "home"
    for folder in ("Library/Application Support", ".local/share"):
        (home / folder / "mcp-memory").mkdir(parents=True)
        (home / folder / "mcp-memory" / "sqlite_vec.db").symlink_to(store.path)
    with store.opened() as db:
        db.execute("UPDATE memories SET deleted_at = deleted_at - ? * 86400", (days,))
    subprocess.run([sys.executable, "-", str(home / "report.md"), "true", "true"], input=code, env={**os.environ, "HOME": str(home)}, check=True, text=True, timeout=60)


def test_a_very_long_text_is_not_stored(store):
    """Such a text did not get through the connection before. Looking for keys in it would stop the server for all sessions."""
    assert "Not stored" in store.call("memory_store", "word " * 50_000)
    assert "Stored" in store.call("memory_store", "We keep the long list. " * 5_000)


@pytest.mark.parametrize("days, left", [(40, 1), (100, 0)])
def test_a_deleted_memory_can_be_restored_for_ninety_days(days, left, store):
    """The weekly job of B12 waits so long. The audit with --fix erased it after thirty days, and its vector after seven."""
    digest = store.add("The old key was thrown away.")
    with store.opened() as db:
        db.execute("INSERT INTO memory_embeddings (rowid, content_embedding) VALUES (1, ?)", (b"\0\0\x80?" + b"\0" * 4092,))
        db.execute("INSERT INTO memory_graph (source_hash, target_hash, similarity, relationship_type, created_at) VALUES (?, ?, 0.9, 'related', 1)", (digest, digest))
    store.call("memory_delete", digest)
    with closing(sqlite3.connect(store.path)) as db:   # what the health report wants to have cleaned up
        db.execute("UPDATE memories SET deleted_at = deleted_at - ? * 86400", (days,))
        assert b12_health_report._section_top_issues(db)["orphaned_edges"] == 1 - left
    _audit(store, days)
    counts = [store.rows(f"SELECT COUNT(*) FROM {what}")[0][0] for what in ("memories WHERE memory_type != 'system'", "memory_embeddings", "memory_graph")]
    assert counts == [left] * 3


@pytest.mark.parametrize("clean_up", [_collect, _audit])
def test_a_clean_up_keeps_what_is_private(clean_up, store):
    digest, other = store.add(KEY), store.add("The old key was thrown away.")
    with store.opened() as db:
        for n in (1, 2):
            db.execute("INSERT INTO memory_embeddings (rowid, content_embedding) VALUES (?, ?)", (n, b"\0\0\x80?" + b"\0" * 4092))
        db.execute("INSERT INTO memory_graph (source_hash, target_hash, similarity, relationship_type, created_at) VALUES (?, ?, 0.9, 'related', 1)", (digest, digest))
    store.call("memory_forget", digest)
    store.call("memory_delete", other)
    clean_up(store)
    assert store.rows("SELECT content FROM memories WHERE memory_type != 'system'") == [(KEY,)]
    assert store.rows("SELECT rowid FROM memory_embeddings") == [(1,)] and store.rows("SELECT COUNT(*) FROM memory_graph") == [(1,)]


ERASE = [("memory_forget", {"mode": "hard_delete"}), ("memory_delete", {"hard": True})]


@pytest.mark.parametrize("tool, options", ERASE)
@pytest.mark.parametrize("before", [None, "memory_forget", "memory_delete"], ids=["visible", "private", "deleted"])
def test_what_is_erased_is_out_of_the_file(before, tool, options, store):
    """SQLite leaves a text where it was deleted and wherever the row stood before it was moved, and a text index does so too."""
    word = "Zq{:03d}xwortel".format
    digests = [store.add(f"Fact {word(n)} about topic {n % 9} in the house, " + "with some more words " * (n % 7)) for n in range(120)]
    for n in range(0, 120, 7):
        store.call("memory_search", query=f"topic {n % 9}")
        store.call("memory_update", digests[n], {"tags": ["proj:demo", "seen-" * 40], "metadata": {"note": "x" * 700}})
    with store.opened() as db:   # an edge of two memories that contradict quotes one of them. It can also have a hash from before an update
        texts = [r[0] for r in db.execute("SELECT content FROM memories WHERE memory_type = 'decision' ORDER BY id")]
        db.executemany("INSERT INTO memory_graph (source_hash, target_hash, similarity, relationship_type, created_at, metadata) VALUES (?, ?, 0.9, 'contradicts', 1, ?)",
                       [(digests[1], digest, json.dumps({"snippet": text[:60]})) for text, digest in zip(texts, [*digests[:63], "an-older-hash", *digests[64:]])]
                       + [(digests[2], digests[4], json.dumps({"snippet": ""})), (digests[4], digests[5], "")])
    files = lambda: b"".join(p.read_bytes() for p in store.path.parent.glob("store.db*"))
    for n in (3, 50, 63, 119):
        assert word(n).encode() in files()
        if before:
            store.call(before, digests[n])
        assert "rased" in (answer := store.call(tool, digests[n], **options)) or "Hard-deleted" in answer
        assert word(n).encode() not in files() and word(n).lower().encode() not in files()
    assert len(store.live()) == 116 and word(64) in store.call("memory_search", query=word(64)) and store.rows("SELECT COUNT(*) FROM memory_graph") == [(118,)]


@pytest.mark.parametrize("tool, options", ERASE)
def test_a_reader_can_keep_an_erased_text_in_the_file(tool, options, store, monkeypatch):
    """Then the answer says so, and the same call later finishes the work."""
    monkeypatch.setattr(server, "_WIPE_WAITS_MS", 50)
    digest = store.add("The captured key is zqxjkvbwpfg.")
    files = lambda: b"".join(p.read_bytes() for p in store.path.parent.glob("store.db*"))
    with closing(sqlite3.connect(store.path)) as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT COUNT(*) FROM memories").fetchone()
        answer = store.call(tool, digest, **options)
        assert b"zqxjkvbwpfg" in files() and "can still be in it" in answer
    again = store.call("memory_forget", digest, mode="hard_delete")
    assert b"zqxjkvbwpfg" not in files() and "out of the file" in again


@pytest.mark.parametrize("tool, options", ERASE)
def test_an_erased_memory_leaves_no_vector_and_names_its_copies(tool, options, store):
    """sqlite-vec only marks the place of a deleted vector as free, and a vector tells what the text was about."""
    digest, copy = store.add(KEY, session_id=SESSION), store.add(f"[Decision] {KEY}")
    store.call("memory_forget", copy)
    vector = sqlite_vec.serialize_float32([0.123 + n / 7919 for n in range(1024)])
    with store.opened() as db:
        db.execute("DELETE FROM memory_embeddings")
        db.execute("INSERT INTO memory_embeddings (rowid, content_embedding) SELECT id, ? FROM memories WHERE content_hash = ?", (vector, digest))
    files = lambda: b"".join(p.read_bytes() for p in store.path.parent.glob("store.db*"))
    assert vector[:64] in files()
    answer = store.call(tool, digest, **options)
    assert f"also stands in {copy}" in answer   # a hidden one: no search finds it
    assert f"It came from session {SESSION}." in answer and "forget_session prevents that" in answer   # its hooks can store it again
    assert vector[:64] not in files() and store.rows("SELECT COUNT(*) FROM memory_embeddings") == [(0,)]


@pytest.mark.parametrize("before", [[], ["memory_forget"], ["memory_delete"]], ids=["visible", "private", "deleted"])
def test_hard_delete_erases_also_what_is_hidden(before, store):
    digest = store.add(KEY)
    others = [f"Key number {n} lies in the drawer." for n in range(3)]
    for text in others:
        store.add(text)
    for tool in before:
        store.call(tool, digest)
    copy = store.add(f"[Decision] {KEY}")
    store.call("memory_delete", copy)
    answer = store.call("memory_forget", digest, mode="hard_delete")
    assert "forget_session prevents that" in answer and f"also stands in {copy}" in answer   # its session can say it again
    store.call("memory_forget", copy, mode="hard_delete")
    assert store.rows("SELECT COUNT(*) FROM memories WHERE content = ?", KEY) == [(0,)] and store.live() == others
    for index in ("memory_fts", "memory_fts_stemmed", "memory_content_fts"):   # taken off the index twice, its ranks turn NULL
        assert None not in [r[0] for r in store.rows(f"SELECT rank FROM {index} WHERE {index} MATCH 'key'")]


def _session_rows(store):
    """What hooks leave: the summary with the whole id, sentences with its first twelve characters, others by a tag."""
    with store.opened() as db:
        upsert_session_summary(db, session_id=SESSION, content="Summary: the pot was painted.", tags="proj:demo", metadata={}, embedding_bytes=None, now=1.0)
    store.add("The pot was painted blue.", source_session=SESSION[:12])
    store.add("The pot was painted twice.", session=SESSION[:12])   # as the hooks for Grok did
    store.call("memory_store", "The paint is in the shed.", {"tags": ["proj:demo", f"session:{SESSION}"]})
    store.add("The roof is new.", source_session="another-session"[:12])
    store.call("memory_delete", store.add("The pot was painted red.", source_session=SESSION[:12]))   # wrong, and deleted


def test_every_kind_of_file_that_is_named_after_a_session_is_known():
    """The hooks build these names. A new kind has to be in _FILE_OF_A_SESSION, or memory_forget leaves it."""
    root = Path(server.__file__).resolve().parents[1]
    sources = [*(root / "hooks").glob("*.sh"), *(root / "scripts").glob("*.py"), *(root / "plugins" / "opencode" / "src").rglob("*.ts")]
    names = {name for path in sources for name in re.findall(
        r"""([.\w-]+-(?:[$][$]-)?)[$]?\{(?:SESSION_ID(?:12)?(?::0:12)?|SID|sid|sessionId|_sid12\(session_id\))\}([.\w]*)""", path.read_text(encoding="utf-8"))}
    assert len(names) > 12
    for before, after in names:
        for session in (SESSION, "ses_1.b:c-2", f"my-{SESSION}"):
            match = server._FILE_OF_A_SESSION.fullmatch(f"{before.replace('$$', '4711')}{session}{after}")   # $$: the number of a process
            assert match and match[1] == session, before


def test_a_name_that_is_no_session_removes_nothing(store):
    """An agent can mix up a session with a project, or with a file."""
    data = store.notes.parent
    kept = {data / "memory-staging" / "a-project-of-mine" / "ses_1" / "feedback.jsonl", data / "memory-logs" / "feedback.jsonl", data / "memory-staging" / "working-memory.json"}
    for path in kept:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"session_id": "ses_1"}\n')
    for name in ("a-project-of-mine", "feedback.jsonl", "working-memory.json"):
        store.call("memory_forget", name, mode="forget_session")
    assert all(path.read_text() for path in kept)


@pytest.mark.parametrize("name", [SESSION, SESSION[:12]], ids=["whole id", "as the summary shows it"])
def test_a_forgotten_session(name, store):
    _session_rows(store)
    others = ["another-session", f"my-{SESSION}", f"{SESSION}.2", f"{SESSION}:b"]   # whose names hold the same words
    line = f"- **Session**: {SESSION[:12]}"
    for file, text in {"demo-latest.md": line, "demo-handoff.md": "**Asked last**: paint the pot", "demo-exec.md": "The pot.", "global-latest.md": line,
                       "shop-latest.md": f"- **Session**: another-sess\nIt went on with the work of Session: {SESSION}.", "shop-handoff.md": "**Asked last**: the roof",
                       "code-latest.md": f"# Session Summary (2026-01-01)\nProject: code | Session: {SESSION}\n",   # as OpenCode writes it
                       "demo-history.md": f"# First\n- **Session**: another-sess\n\n<!-- SESSION_BREAK -->\n\n# Second\n{line}"}.items():
        (store.notes / file).write_text(text)
    data = store.notes.parent
    for file, session in {"memory-staging/checkpoint/.buffer-{}.jsonl": SESSION[:12], "memory-staging/precompact-{}.txt": SESSION, "state/active-goal-{}.txt": SESSION[:12],
                          "state/codex-goal-progress-{}.log": SESSION, "memory-staging/checkpoint/.buffer-{}2.jsonl": "another-sess",
                          "memory-staging/demo/{}/feedback.jsonl": SESSION,   # of OpenCode
                          "memory-logs/.search-seq-{}": SESSION, "state/session-tok-{}.lock": SESSION[:12]}.items():
        (data / file.format(session)).parent.mkdir(parents=True, exist_ok=True)
        (data / file.format(session)).write_text("The pot was painted.")
    kept = {f"precompact-{o}.txt" for o in others} | {f"codex-goal-progress-{o}.log" for o in others}
    for file in kept:
        (data / "state" / file).write_text("The roof is new.")
    (data / "memory-staging" / "working-memory.json").write_text(json.dumps({"session_id": SESSION, "active_files": ["pot.md"]}))
    for number, other in enumerate(others):
        (data / "state" / f"team-{number}.json").write_text(json.dumps({"caller_session_id": other}))
    (data / "state" / "team-of-it.json").write_text(json.dumps({"caller_session_id": SESSION}))
    log = "".join(json.dumps({"session_id": s, "query": q}, ensure_ascii=False) + "\n" for s, q in ((SESSION, "blue\u2028pot"), *((o, "new roof") for o in others), (SESSION[:12], "pot")))
    entry = "[1798300000] sid={} shell cmd=cat > plan.md <<'X'\nPaint the roof.\n{{}}\nX\n".format   # older versions kept the line breaks of a command
    (data / "memory-logs" / "codex-post-tool.log").write_text("".join(entry(s) for s in (SESSION, *others, SESSION)))
    logs = [data / "memory-logs" / "feedback.jsonl", data / "memory-staging" / "feedback.jsonl"]   # the second one is of OpenCode
    for path in logs:
        path.write_text(log)
    (data / "memory-logs" / "feedback-digest.md").write_text("Searches without a result: blue pot")   # made from the log once a week
    everything = store.live()
    answer = store.call("memory_forget", name, mode="forget_session")
    assert store.live() == ["The roof is new."] and "restore" in answer
    assert sorted(p.name for p in store.notes.iterdir()) == ["demo-history.md", "shop-handoff.md", "shop-latest.md"]
    assert (store.notes / "demo-history.md").read_text() == "# First\n- **Session**: another-sess"
    assert {p.name for folder in ("memory-staging", "state", "memory-logs") for p in (data / folder).rglob("*")} == kept | {
        ".buffer-another-sess2.jsonl", "checkpoint", "demo", "feedback.jsonl", "codex-post-tool.log", *(f"team-{number}.json" for number in range(len(others)))}
    assert [path.read_text() for path in logs] == ["".join(line + "\n" for line in log.split("\n")[1:-2])] * 2
    assert (data / "memory-logs" / "codex-post-tool.log").read_text() == "".join(entry(o) for o in others)
    assert store.forgotten.read_text().split() == [SESSION]   # the hooks read this
    store.call("memory_forget", name, mode="restore")
    assert store.live() == everything and store.forgotten.read_text() == ""   # what was deleted before stays deleted


def test_sessions_that_begin_alike(store):
    """The ids of Codex begin with the time. Sessions that start together share the first twelve characters."""
    one, two = "01900000-0001-7000-aaaa-000000000001", "01900000-0002-7000-bbbb-000000000002"
    for name, thing in ((one, "pot"), (two, "roof")):
        with store.opened() as db:
            upsert_session_summary(db, session_id=name, content=f"Summary: the {thing} was painted.", tags="proj:demo", metadata={}, embedding_bytes=None, now=1.0)
        store.add(f"The {thing} is blue.", session_id=name, source_session=name[:12])
        (store.notes / f"{thing}-latest.md").write_text(f"- **Session**: {name}")
    store.add("The gate is green.", source_session=one[:12])   # of an older version: one of the two
    everything = store.live()
    answer = store.call("memory_forget", one[:12], mode="forget_session")
    assert one in answer and two in answer and store.live() == everything and not store.forgotten.exists()
    for name in (one, two):
        store.call("memory_forget", name, mode="forget_session")
        assert store.live() == [text for text in everything if name == one and "pot" not in text or "gate" in text]
    assert store.forgotten.read_text().split() == [one, two] and not list(store.notes.iterdir())
    assert "Nothing done" in store.call("memory_forget", one[:12], mode="restore")
    store.call("memory_forget", two, mode="restore")
    assert store.live() == [text for text in everything if "pot" not in text] and store.forgotten.read_text().split() == [one]


@pytest.mark.parametrize("known", ["by its rows", "by an older row", "by a tag", "by the list"])
def test_twelve_characters_are_not_enough_for_two(known, store):
    """A row or a file that names a session only by them can be of the other one."""
    one, two = "01900000-0001-7000-aaaa-000000000001", "01900000-0002-7000-bbbb-000000000002"
    store.add("The pot is blue.", session_id=one)
    store.add("The gate is green.", source_session=one[:12])
    if known in ("by its rows", "by an older row"):
        store.add("The roof is red.", **{"session_id" if known == "by its rows" else "session": two})
    elif known == "by a tag":
        store.call("memory_store", "The roof is red.", {"tags": ["proj:demo", f"session:{two}"]})
    else:
        store.call("memory_forget", two, mode="forget_session")
        store.add("The gate is still green.", source_session=one[:12])
    state = store.notes.parent / "state" / f"active-goal-{one[:12]}.txt"
    state.parent.mkdir(exist_ok=True)
    state.write_text("Paint the roof.")
    before = store.live()
    answer = store.call("memory_forget", one, mode="forget_session")
    assert store.live() == [text for text in before if "pot" not in text] and state.exists() and "were left" in answer


def test_the_short_name_of_a_session_is_not_a_second_one(store):
    """Some rows of older versions have the first twelve characters as session_id."""
    everything = [text for n, name in enumerate((SESSION, SESSION[:12])) if store.add(text := f"Row {n} of the pot.", session_id=name)]
    assert "2 memories private" in store.call("memory_forget", SESSION[:12], mode="forget_session")
    assert store.live() == [] and store.forgotten.read_text().split() == [SESSION]
    assert "2 memories" in store.call("memory_forget", SESSION[:12], mode="restore") and store.live() == everything


@pytest.mark.parametrize("known, stored", [([], False), ([("The gate.", SESSION[:12] + "-b")], True), ([("Summary: the pot is old.", SESSION)], True)],
                         ids=["nobody else", "another session", "its own summary"])
def test_an_old_private_summary_with_a_short_name(known, stored, store):
    """It stops the next summary of its session, but not that of another one that begins like it."""
    def tell(session, text):
        with store.opened() as db:
            upsert_session_summary(db, session_id=session, content=text, tags="proj:demo", metadata={}, embedding_bytes=None, now=1.0)

    tell(SESSION[:12], "Summary: painted by an older version.")
    store.call("memory_forget", store.rows("SELECT content_hash FROM memories")[0][0])
    with store.opened() as db:   # as if they had been there before
        db.executemany("INSERT INTO memories (content, content_hash, memory_type, metadata) VALUES (?1, ?1, iif(?1 LIKE 'Summary%', 'session_summary', 'decision'), ?2)",
                       [(text, json.dumps({"session_id": name})) for text, name in known])
    tell(SESSION, "Summary: the pot is new.")
    assert ("Summary: the pot is new." in store.live()) == stored and "Summary: painted by an older version." not in store.live()


def test_a_session_is_listed_before_its_notes_go(store, monkeypatch):
    """A hook that asks in between would note something again."""
    listed = []
    monkeypatch.setattr(server, "_drop_notes_of", lambda *args: listed.append(store.forgotten.read_text()))
    store.call("memory_forget", SESSION, mode="forget_session")
    assert listed == [SESSION + "\n"]


def test_restoring_a_session_leaves_what_was_hidden_before(store):
    _session_rows(store)
    painted = store.rows("SELECT content_hash FROM memories WHERE content = 'The pot was painted blue.'")[0][0]
    deleted = store.rows("SELECT content_hash FROM memories WHERE content = 'The pot was painted red.'")[0][0]
    for digest in (painted, deleted):
        store.call("memory_forget", digest)
    before = store.live()
    store.call("memory_forget", SESSION, mode="forget_session")
    store.call("memory_forget", SESSION, mode="restore")
    assert store.live() == before
    answers = [store.call("memory_forget", digest, mode="restore") for digest in (painted, deleted)]
    assert sorted(store.live()) == sorted([*before, "The pot was painted blue."])   # the other one was deleted
    assert "Restored: 1 memory." in answers[0] and "Restored: 0 memories." in answers[1] and "stay deleted" in answers[1]


def test_what_was_made_private_after_its_session_stays_private(store):
    _session_rows(store)
    painted = store.rows("SELECT content_hash FROM memories WHERE content = 'The pot was painted blue.'")[0][0]
    everything = store.live()
    store.call("memory_forget", SESSION, mode="forget_session")
    assert "Private now" in store.call("memory_forget", painted)
    store.call("memory_forget", SESSION, mode="restore")
    assert store.live() == [text for text in everything if text != "The pot was painted blue."]
    store.call("memory_forget", painted, mode="restore")
    assert store.live() == everything


def test_an_id_that_only_begins_like_another(store):
    """Ids and tags that somebody chose. The hooks read the list in the same way (test_forgotten_session.py)."""
    for name in ("release-notes", "release-notes-2"):
        store.call("memory_store", f"Tag: written in {name}.", {"tags": ["proj:demo", f"session:{name}", "text"]})
        store.add(f"Id: written in {name}.", session_id=name)
    store.add("A number as id.", session_id=20261227101500)
    store.call("memory_forget", "release-notes", mode="forget_session")
    assert store.live() == ["Tag: written in release-notes-2.", "Id: written in release-notes-2.", "A number as id."]
    assert store.forgotten.read_text().split() == ["release-notes"]
    assert "Nothing private" in store.call("memory_forget", "some-session", mode="restore")   # it compares the first 12 characters of all ids
    assert "1 memory private" in store.call("memory_forget", "20261227101500", mode="forget_session")


@pytest.mark.parametrize("part", ["0aa0b0c0-1111", "0aa0b0c0-1111-4222-8333", "0aa0b0c0-1111-4222-8333-44445555666"])
def test_a_part_of_an_id_is_no_id(part, store):
    """The hooks would not know the session by it."""
    answer = store.call("memory_forget", part, mode="forget_session")
    assert "Nothing done" in answer and not store.forgotten.exists()


@pytest.mark.parametrize("name", ["20261227-101500", "0aa0b0c0-1111-4222-8333-444455556666"])
def test_a_whole_id_is_taken(name, store):
    store.add("The gate is green.", session_id=name)
    store.call("memory_forget", name, mode="forget_session")
    assert store.live() == [] and store.forgotten.read_text().split() == [name]


def test_an_id_of_twelve_characters_and_a_longer_one(store):
    for name in ("release-note", "release-note-2"):
        store.call("memory_store", f"Written in {name}.", {"tags": ["proj:demo", f"session:{name}"]})
    answer = store.call("memory_forget", "release-note", mode="forget_session")
    assert "Nothing done" in answer and "release-note, release-note-2" in answer and len(store.live()) == 2
    goal = store.notes.parent / "state" / "active-goal-release-note.txt"
    goal.parent.mkdir(exist_ok=True)
    goal.write_text("Write it.")
    store.call("memory_forget", "release-note-2", mode="forget_session")   # nothing of the other one goes with it
    store.add("Written later.", session_id="release-note")
    assert store.live() == ["Written in release-note.", "Written later."] and goal.exists()


def test_a_delete_of_a_private_memory_says_that_it_is_private(store):
    digest = store.add(KEY)
    store.call("memory_forget", digest)
    assert "stays hidden" in store.call("memory_delete", digest)


def test_a_session_can_be_forgotten_before_anything_is_stored(store):
    answer = store.call("memory_forget", SESSION, mode="forget_session")
    assert store.forgotten.read_text().split() == [SESSION] and "0 memories" in answer
    store.call("memory_forget", "another-session", mode="forget_session")
    store.call("memory_forget", SESSION, mode="restore")
    assert store.forgotten.read_text().split() == ["another-session"]


@pytest.mark.parametrize("forget", [False, True])
def test_the_log_of_searches_goes_too(forget, store):
    """The server writes down what a connection searched for when it ends. In the daemon each connection has a log of its own."""
    async def connection():
        server._session_tracker_var.set(log := server._new_session_tracker())
        for _ in range(3):
            await server.memory_search(query="blue pot")
        if forget:
            await server.memory_forget(SESSION, mode="forget_session")
        return log
    log = asyncio.run(connection())
    with store.opened() as db:
        server._flush_session_tracker(db, log)
    assert bool([text for text in store.live() if "blue pot" in text]) is not forget


@pytest.mark.parametrize("name", ["", "short", "%" * 12, "../../etc/passwd"])
def test_no_session_is_named_by_accident(name, store):
    _session_rows(store)
    before = store.live()
    store.call("memory_forget", name, mode="forget_session")
    assert store.live() == before and not store.forgotten.exists()


def test_the_history_in_its_old_form(store):
    (store.notes / "demo-history.md").write_text(f"# One\n- **Session**: another-sess\nTable\n---\nof One\n\n---\n\n# Two\n- **Session**: {SESSION[:12]}\nTable\n---\nof Two\n\n---\n\n# Three\n- **Session**: a-third-one-")
    store.call("memory_forget", SESSION, mode="forget_session")
    history = (store.notes / "demo-history.md").read_text()
    assert "# One" in history and "of One" in history and "# Three" in history and "Two" not in history


def test_a_private_summary_is_not_written_again(store):
    """The hooks write the summary of a session anew each time it ends, and into files from which the next one starts."""
    _session_rows(store)
    (store.notes / "demo-latest.md").write_text(f"- **Session**: {SESSION}\nThe pot was painted.")
    digest = store.rows("SELECT content_hash FROM memories WHERE memory_type = 'session_summary'")[0][0]
    store.call("memory_forget", digest)
    assert not list(store.notes.iterdir())
    answer = store.call("memory_store", "Summary: the pot is dry.", {"type": "session_summary", "session_id": SESSION})
    assert "stays hidden" in answer
    with store.opened() as db:
        upsert_session_summary(db, session_id=SESSION, content="Summary: the pot was painted. It is dry.", tags="proj:demo", metadata={}, embedding_bytes=None, now=2.0)
    assert not [text for text in store.live() if text.startswith("Summary")]


@pytest.mark.parametrize("mode, target", [("privatize", "hash"), ("forget_session", SESSION)])
def test_what_the_former_version_marked_is_hidden(mode, target, store):
    """It set the tag and wrote an audit row. A tag `private` that somebody chose is no request to hide the memory."""
    marked, chosen = store.add(KEY), store.add("The door of the shed is private.")
    target = marked if target == "hash" else target
    with store.opened() as db:
        db.execute("UPDATE memories SET tags = 'proj:demo, private, key' WHERE content_hash IN (?, ?)", (marked, chosen))
        done = [db.execute("SELECT id FROM memories WHERE content_hash = ?", (marked,)).fetchone()[0]]
        db.execute("INSERT INTO memories (content, content_hash, tags, memory_type, metadata) VALUES (?, 'audit', 'forget-audit,system', 'system', ?)",
                   (f"[forget-audit] mode={mode}", json.dumps({"mode": mode, "target": target, "affected_ids": done, "session_id_short" if mode == "forget_session" else "target_hash_short": target[:16]})))
        server._ensure_schema(db)
    assert store.live() == ["The door of the shed is private."]
    store.call("memory_forget", target, mode="restore")
    assert store.rows("SELECT tags FROM memories WHERE content = ?", KEY) == [("proj:demo,key",)]
    store.call("memory_update", marked, {"tags": ["private"]})
    with store.opened() as db:
        server._ensure_schema(db)   # the next start
    assert KEY in store.live()


def test_a_start_does_not_wait_for_a_writer(store):
    """The upgrade took the write lock at every start, also when there was nothing to do."""
    with closing(sqlite3.connect(store.path)) as writer, closing(sqlite3.connect(store.path, timeout=0)) as db:
        writer.execute("BEGIN IMMEDIATE")
        db.enable_load_extension(True)
        sqlite_vec.load(db)
        asked = []
        db.set_trace_callback(asked.append)
        db.execute("PRAGMA busy_timeout=0")
        server._ensure_schema(db)
        assert not [sql for sql in asked if sql.lstrip().startswith("UPDATE")]


@pytest.mark.parametrize("listed", [SESSION, SESSION[:12]])
def test_the_store_refuses_late_rows_of_a_forgotten_session(listed, store):
    """From a hook that waited for the model, from a plugin, from an import."""
    store.call("memory_forget", listed, mode="forget_session")
    insert = "INSERT {} INTO memories (content, content_hash, metadata) VALUES ('The pot is blue.', 'h1', ?)"
    row = json.dumps({"session_id": SESSION})
    with store.opened() as db:
        with pytest.raises(sqlite3.IntegrityError, match="told to forget"):
            db.execute(insert.format(""), (row,))
        with pytest.raises(sqlite3.IntegrityError, match="told to forget"):
            upsert_session_summary(db, session_id=SESSION, content="The pot was painted.", tags="", metadata={}, embedding_bytes=None, now=1.0)
    assert _import(store, "merge", {"content": "The pot was imported.", "metadata": {"session_id": SESSION}}) == 2 and store.live() == [KEY]
    with store.opened() as db:   # an old row of another session does not become one of it either
        db.execute("INSERT INTO memories (content, content_hash, metadata, valid_until) VALUES ('The roof leaks.', 'h2', '{\"session_id\": \"another-session\"}', '2020-01-01')")
        db.commit()
        with pytest.raises(sqlite3.IntegrityError, match="told to forget"):
            merge_or_insert(db, "The roof leaks.", "h2", "", "decision", json.loads(row), b"\0\0\x80?" + b"\0" * 4092, datetime.now(timezone.utc))
    with pytest.raises(Exception, match="told to forget"):
        store.add("The pot is mine.", session_id=SESSION)
    store.call("memory_forget", listed, mode="restore")
    with store.opened() as db:
        db.execute(insert.format("OR IGNORE"), (row,))
    assert "The pot is blue." in [r[0] for r in store.rows("SELECT content FROM memories WHERE deleted_at IS NULL")]


def test_what_was_deleted_of_a_forgotten_session_does_not_come_back(store):
    """It is not private, so that it is erased a month later like all that is deleted. Until then nothing brings it back."""
    def tell():
        with store.opened() as db:
            upsert_session_summary(db, session_id=SESSION, content="The pot was painted.", tags="", metadata={}, embedding_bytes=None, now=1.0)

    tell()
    summary, old, blue = store.rows("SELECT content_hash FROM memories")[0][0], *(store.add(f"The pot is {word}.", session_id=SESSION) for word in ("old", "blue"))
    for digest in (summary, old):
        store.call("memory_delete", digest)
    store.call("memory_forget", SESSION, mode="forget_session")
    for bring_back in (tell, lambda: store.call("memory_update", old, {"deleted_at": None})):
        with pytest.raises(Exception, match="told to forget"):
            bring_back()
    assert _import(store, "merge", {"content": "The pot is old."}) == 2 and store.live() == [KEY]
    store.call("memory_forget", blue, mode="restore")   # one of its memories, while the session stays forgotten
    assert sorted(store.live()) == ["The pot is blue.", KEY] and store.forgotten.read_text().split() == [SESSION]
    store.call("memory_forget", "another-session", mode="forget_session")   # which does not hide it again
    assert sorted(store.live()) == ["The pot is blue.", KEY]
    store.call("memory_forget", "another-session", mode="restore")
    assert "Nothing private" in store.call("memory_forget", blue, mode="restore")
    assert "Nothing private" in store.call("memory_forget", "f" * 64, mode="restore") and store.forgotten.read_text().split() == [SESSION]


@pytest.mark.parametrize("ids, hidden", [
    (["abcdefabcdef-one", "zyxwvutsrqpo-one"], [5, 5]),
    (["abcdefabcdef-one", "abcdefabcdef-two", "zyxwvutsrqpo-one", "zyxwvutsrqpo"], [3, 3, 3, 0]),   # the last one fits two sessions
], ids=["apart", "alike"])
def test_what_is_hidden_is_what_the_store_refuses(ids, hidden, store):
    """Whichever way a row names its session. Short names count only where they are clear."""
    rows = [(json.dumps(metadata), tags) for i in ids for metadata, tags in (
        ({"session_id": i}, ""), ({"session_id": i[:12]}, ""), ({"source_session": i[:12]}, ""), ({"session": i}, ""), ({}, f"proj:demo, session:{i}"), ({"note": i}, f"about:{i}"))]
    insert = "INSERT INTO memories (content, content_hash, metadata, tags) VALUES (?, ?, ?, ?)"
    with store.opened() as db:
        db.executemany(insert, [(f"Row {n}.", f"h{n}", *row) for n, row in enumerate(rows)])

    def refuses(db, n):
        try:
            db.execute(insert, (KEY, f"p{n}", *rows[n]))
        except sqlite3.IntegrityError:
            return 1
        return db.execute("DELETE FROM memories WHERE content = ?", (KEY,)).rowcount - 1

    for session, count in zip(ids, hidden):
        store.call("memory_forget", session, mode="forget_session")
        now = [r[0] for r in store.rows("SELECT deleted_at IS NOT NULL FROM memories WHERE content LIKE 'Row %' ORDER BY id")]
        with store.opened() as db:
            assert now == [refuses(db, n) for n in range(len(rows))] and sum(now) == count, session
        store.call("memory_forget", session, mode="restore")
        assert len(store.live()) == len(rows)


@pytest.mark.parametrize("listed", [SESSION, SESSION[:12]])
def test_every_way_to_name_a_session_counts(listed, store):
    """An archive of another machine has rows of older versions: their session stands in a tag, or as its first twelve characters."""
    store.add("A row that is there already.", session_id=SESSION[:12])
    store.call("memory_forget", listed, mode="forget_session")
    metadata, tags = lambda **m: {"metadata": m}, lambda *t: {"tags": ",".join(t)}
    of_it = [metadata(session_id=SESSION), metadata(session_id=SESSION[:12]), metadata(source_session=SESSION[:12]), metadata(session=SESSION), tags("proj:demo", f"session:{SESSION}"), tags(f" session:{SESSION} ")]
    others = [metadata(session_id=SESSION[:12] + "-b") if listed == SESSION else {}, metadata(session_id="another-session", note=SESSION), tags(f"session:my-{SESSION}"),
              tags(f"session:{SESSION}-2") if listed == SESSION else {}, tags(f"about:session:{SESSION}"), {"metadata": {}}, tags("")]
    rows = [{"content": f"Row {n} {'of it' if row in of_it else 'of another one'}.", **row} for n, row in enumerate(of_it + others)]
    assert _import(store, "merge", *rows) == 2 + len(others)
    assert [text for text in store.live() if text != KEY] == [r["content"] for r in rows if "another" in r["content"]]


@pytest.mark.parametrize("session, merged", [(SESSION, False), ("another-session", True)])
def test_a_forgotten_session_adds_nothing_to_a_memory_of_another_one(session, merged, store, monkeypatch):
    """B12_WRITE_TIME_MERGE=1 puts a sentence into the memory that is most like it."""
    store.call("memory_forget", SESSION, mode="forget_session")
    store.add("The roof was mended in May.", session_id="another-session")
    same = b"\0\0\x80?" + b"\0" * 4092
    monkeypatch.setenv("B12_WRITE_TIME_MERGE", "1")
    monkeypatch.setattr("write_time_merge._encode_embedding_bytes", lambda *a, **k: same)
    with store.opened() as db:
        db.execute("DELETE FROM memory_embeddings")
        db.execute("INSERT INTO memory_embeddings (rowid, content_embedding) SELECT id, ? FROM memories WHERE content LIKE 'The roof%'", (same,))
        db.commit()
        merge_or_insert(db, "The roof was mended by the painter of the pot.", None, "proj:demo", "decision", {"session_id": session}, same, datetime.now(timezone.utc))
    assert [("painter" in text) for text in store.live()] == [merged]


def test_the_import_of_the_command_line_skips_a_forgotten_session(store, monkeypatch, capsys):
    monkeypatch.setattr(b12_cli, "get_db", lambda: sqlite3.connect(store.path))
    store.call("memory_forget", SESSION, mode="forget_session")
    path = store.path.with_name("all.json")
    path.write_text(json.dumps([{"content": KEY, "metadata": json.dumps({"session_id": SESSION})}, {"content": "The gate is green."}]))
    b12_cli.cmd_import(SimpleNamespace(file=str(path)))
    assert store.live() == ["The gate is green."] and "Imported 1 memories, skipped 1" in capsys.readouterr().out


def test_a_count_of_what_was_imported_leaves_out_what_stays_hidden(store):
    store.call("memory_forget", store.add(KEY))
    assert [_import(store, mode) for mode in ("merge", "replace")] == [1, 1] and store.live() == []


@pytest.mark.parametrize("step", ["_flag_contradiction", "_apply_dedup", "_apply_merge"])
@pytest.mark.parametrize("hidden", [0, 1])
def test_a_nightly_run_with_an_old_copy(hidden, step, store, monkeypatch):
    """It read the memories before one was hidden. Nothing of that one comes back, and the other one is not lost."""
    engine = pytest.importorskip("consolidation_engine")
    monkeypatch.setattr(engine, "_daemon_alive", lambda: False)
    texts = [KEY, "The spare key lies under the red pot."]
    digests = [store.add(text) for text in texts]
    records = [engine.MemoryRecord(id=n, content_hash=h, content=t, tags="", memory_type="decision", metadata_str="{}", strength=1.0, embedding=None)
               for n, (h, t) in enumerate(zip(digests, texts), 1)]
    store.call("memory_forget", digests[hidden])
    with store.opened() as db:
        getattr(engine, step)(db, *([records] if step == "_apply_merge" else records))
    assert store.live() == [texts[1 - hidden]]
    store.call("memory_forget", digests[hidden], mode="restore")
    assert store.live() == texts


def test_a_note_that_is_a_dead_link_does_not_keep_the_others(store):
    for name in ("aaa-latest.md", "aaa-history.md"):
        (store.notes / name).symlink_to(store.notes / "gone.md")
    for name in ("shop-latest.md", "shop-history.md"):
        (store.notes / name).write_text(f"- **Session**: {SESSION}\n")
    server._drop_notes_of([SESSION])
    assert not (store.notes / "shop-latest.md").exists() and SESSION not in (store.notes / "shop-history.md").read_text()


def test_a_session_that_ends_now_does_not_write_the_notes_back(store):
    """The hook holds the lock while it writes. The notes go when it is done, so what it writes goes too."""
    late = store.notes / "shop-latest.md"
    with notes_lock(store.notes.parent):
        forget = threading.Thread(target=server._drop_notes_of, args=([SESSION],))
        forget.start()
        time.sleep(0.3)
        late.write_text(f"- **Session**: {SESSION}\n")
    forget.join(timeout=20)
    assert not late.exists()


def test_a_data_folder_that_begins_with_a_tilde_is_the_one_in_the_home_folder(tmp_path):
    """Grok hands the environment of a server on as it stands in its config. The notes to forget were looked for in a folder "~"."""
    code = "import b12_mcp_server, os; print(os.environ['B12_DATA_DIR'])"
    env = {**{k: v for k, v in os.environ.items() if k in ("PATH", "LANG")}, "HOME": str(tmp_path), "B12_DATA_DIR": "~/.B12", "PYTHONPATH": str(Path(server.__file__).parent)}
    r = subprocess.run([sys.executable, "-c", code], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == f"{tmp_path}/.B12", r.stderr[-500:]
