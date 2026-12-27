"""prompt_recall returns a memory only when it names what the prompt names and means something similar."""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
sqlite_vec = pytest.importorskip("sqlite_vec")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import embed_daemon  # noqa: E402

BACKUP, LOGO, OTHER = np.eye(4, dtype=np.float32)[:3]
KEPT, HOOK = {"source_type": "user"}, {"source": "checkpoint"}
NOW = time.time()


class _Model:
    """Everything a prompt says is about backups."""

    def __init__(self):
        self.asked = []

    def encode(self, texts, normalize_embeddings=True):
        self.asked += texts
        return np.array([BACKUP] * len(texts))


@pytest.fixture
def recall(tmp_path):
    db = sqlite3.connect(tmp_path / "mem.db")
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.executescript(
        "CREATE TABLE memories (id INTEGER PRIMARY KEY, content TEXT, memory_type TEXT, tags TEXT, metadata TEXT, created_at REAL,"
        " deleted_at REAL, valid_until TEXT);"
        "CREATE VIRTUAL TABLE memory_fts USING fts5(content, tags, content='memories', content_rowid='id', tokenize='unicode61');"
        "CREATE VIRTUAL TABLE memory_embeddings USING vec0(content_embedding FLOAT[4] distance_metric=cosine);")

    def add(mid, content, vector=BACKUP, meta=KEPT, **columns):
        row = {"id": mid, "content": content, "memory_type": "decision", "tags": "proj:demo", "metadata": json.dumps(meta), "created_at": NOW, **columns}
        db.execute(f"INSERT INTO memories ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
        db.execute("INSERT INTO memory_fts (rowid, content, tags) VALUES (?, ?, ?)", (mid, content, row["tags"]))
        db.execute("INSERT INTO memory_embeddings (rowid, content_embedding) VALUES (?, ?)", (mid, np.asarray(vector, dtype=np.float32).tobytes()))

    for n in range(400):   # an ordinary store, in which a name is rare
        add(1000 + n, f"Ordinary note {n}: the Report was checked and the backup is fine.", OTHER)
    model = _Model()

    def go(prompt, **data):
        db.commit()
        reply = embed_daemon.handle_request(model, {
            "op": "prompt_recall", "prompt": prompt, "db_path": str(tmp_path / "mem.db"), "project": "demo", **data}, 0.0, 0)
        assert reply["ok"], reply
        return reply["results"]

    def empty():
        for table in ("memories", "memory_embeddings"):
            db.execute(f"DELETE FROM {table}")
        db.execute("INSERT INTO memory_fts (memory_fts) VALUES ('delete-all')")

    go.add, go.empty, go.asked, go.ids = add, empty, model.asked, lambda prompt, **data: [r["id"] for r in go(prompt, **data)]
    return go


def test_needs_a_shared_name_and_a_similar_meaning(recall):
    recall.add(1, "The backup of Polaris runs at two in the morning.")
    recall.add(2, "Polaris got a new logo.", LOGO)
    recall.add(3, "Every backup runs at two in the morning.")
    (hit,) = recall("when does the polaris backup run?")
    assert (hit["id"], hit["type"], hit["project"], hit["names"]) == (1, "decision", "", ["Polaris"])
    assert hit["date"] == time.strftime("%Y-%m-%d", time.localtime(NOW))   # an old state reads like the present one
    assert hit["text"] == "The backup of Polaris runs at two in the morning."


def test_the_only_memory_with_the_name_is_found_among_nearer_ones(recall):
    # SQLite turns "rowid IN (x)" into "rowid = x", which sqlite-vec does not apply to a nearest-neighbour search.
    for n in range(320):
        recall.add(5000 + n, f"Backup note {n} is fine.")
    recall.add(1, "The backup of Polaris runs at two in the morning.", [0.8, 0.6, 0, 0])
    assert recall.ids("when does the polaris backup run?") == [1]


@pytest.mark.parametrize("retired", [{"deleted_at": NOW}, {"memory_type": "session_summary"}, {"valid_until": "2020-01-01"}])
@pytest.mark.parametrize("named", [5, 60], ids=["rare", "common"])
def test_retired_memories_do_not_crowd_out_a_live_one(recall, retired, named):
    for n in range(320):
        recall.add(5000 + n, f"Backup note {n} {'of Polaris ' if n < named else ''}is done.", **retired)
    recall.add(1, "The backup of Polaris runs at two in the morning.", [0.9, 0.436, 0, 0])
    assert recall.ids("when does the polaris backup run?") == [1]


def test_deleted_memories_do_not_make_a_name_common(recall):
    for n in range(101):   # still in the word index, as in stores of older versions
        recall.add(5000 + n, f"Backup note {n} of Polaris is done.", OTHER, deleted_at=NOW)
    recall.add(1, "The backup of Polaris runs at two in the morning.")
    assert recall.ids("when does the polaris backup run?") == [1]


@pytest.mark.parametrize("named", [320, 60], ids=["rare", "common"])
def test_memories_seen_before_do_not_crowd_out_a_new_one(recall, named):
    if named == 320:
        for n in range(12000):   # so many memories that a name in 320 of them is still a rare one
            recall.add(20000 + n, "Another ordinary note.", OTHER)
    for n in range(320):
        recall.add(5000 + n, f"Backup note {n} {'of Polaris ' if n < named else ''}is done.")
    recall.add(1, "The backup of Polaris runs at two in the morning.", [0.9, 0.436, 0, 0])
    assert recall.ids("when does the polaris backup run?", skip_ids=list(range(5000, 5320))) == [1]


def test_a_copy_of_a_memory_seen_before_is_not_shown(recall):
    recall.add(1, "The backup of Polaris runs at two in the morning.")
    recall.add(2, "[Decision] the backup of Polaris runs at two in the morning")
    (first,) = recall.ids("when does the polaris backup run?")
    assert recall.ids("when does the polaris backup run?", skip_ids=[first]) == []


def test_only_what_reads_the_same_counts_as_a_copy(recall):
    start = "For the Polaris cluster the nightly backup job that runs on the first database server of the group keeps its files for "
    recall.add(1, start + "seven days.")
    recall.add(2, start + "thirty days.", [0.99, 0.141, 0, 0])
    recall.add(3, start, [0.98, 0.199, 0, 0])   # a copy that was cut off
    assert recall.ids("when does the polaris backup run?") == [1, 2]
    assert recall.ids("when does the polaris backup run?", skip_ids=[1]) == [2]


def test_an_ordinary_pair_of_words_is_no_name(recall):
    recall.add(1, "We follow up on the backup in the morning, one time and or two times.")
    recall.add(2, "The backup of the Codex CLI runs at two in the morning.")
    assert recall.ids("can you do a follow-up on the backup, is it a one-time thing and/or a job?") == []
    assert recall.ids("when does the codex-cli backup run?") == [2]


def test_a_whole_statement_may_open_in_lower_case(recall):
    recall.add(1, "nginx was replaced with Caddy for the backup.", meta={**HOOK, "whole": True})
    recall.add(2, "since Caddy runs the backup.", meta=HOOK)                                               # an older capture
    recall.add(3, "since Caddy runs the backup at two.", meta={**KEPT, "extraction_method": "plugin"})   # so is this one
    assert recall.ids("does Caddy run the backup?") == [1]


def test_the_first_word_of_a_merged_line_is_no_name(recall):
    recall.add(1, "The backup is fine.\n• Rounding follows the bank.\n• [Decision] Always check the backup.")
    assert recall.ids("is the rounding of the backup right, and did we always make a decision?") == []


def test_one_broken_memory_does_not_hide_the_others(recall):
    recall.add(1, "The backup of Polaris runs at two in the morning.")
    recall.add(2, "Polaris keeps its backup for a week.", created_at="2026-05-01T10:00:00Z")
    recall.add(3, "Polaris stores the backup in Izmir.", meta=[1])
    recall.add(4, "Polaris checks each backup twice.", metadata="{broken")
    assert sorted(recall.ids("when does the polaris backup run?", limit=9)) == [1, 2, 3, 4]


def test_a_question_below_a_long_paste_is_read(recall):
    recall.add(1, "The backup of Polaris runs at two in the morning.")
    recall.add(2, "The other Worker is fine.", OTHER)   # so every line of the paste has a name, too
    assert recall.ids("10:02 worker 7 is done\n" * 2000 + "when does the polaris backup run?") == [1]
    assert recall.asked[-1].endswith("when does the polaris backup run?")


def test_a_common_name_counts_for_the_nearest_memories(recall):
    for n in range(60):   # the project's own name stands in one memory out of eight
        recall.add(5000 + n, f"Note {n} says that Polaris is fine.", OTHER)
    recall.add(1, "The backup of Polaris runs at two in the morning.")
    assert recall.ids("when does the polaris backup run?") == [1]


def test_a_young_store_finds_its_only_project(recall):
    recall.empty()
    for n in range(10):
        recall.add(10 + n, f"Step {n} of the Polaris logo is done.", LOGO)
    recall.add(1, "The backup of Polaris runs at two in the morning.")
    assert recall.ids("when does the polaris backup run?") == [1]


def test_nothing_is_shown_and_nothing_embedded_without_a_name(recall):
    recall.add(1, "The backup of Polaris runs at two in the morning.")
    assert recall("earlier you said the backup is fine, please check the report again") == []
    assert recall.asked == []


@pytest.mark.parametrize("memory, prompt", [
    ("Yedekler artık İzmir sunucusunda.", "izmirdeki yedekleme ne zaman bitiyor?"),
    ("Yedekleme betiği IZMIR sunucusunda çalışıyor.", "İzmir'deki yedekleme betiği nerede?"),
    ("Yedekler artık Işık sunucusunda duruyor.", "ışık sunucusundaki yedekleri sil"),
    ("Yedekler artık Işık sunucusunda duruyor.", "isik sunucusundaki yedekleri sil"),
    ("The nightly job calls backup-bot twice.", "why does backup-bot run two times?"),
    ("Backups need `zstd` on the server.", "which zstd level do the backups use?"),
])
def test_names_match_across_spelling_and_endings(recall, memory, prompt):
    recall.add(1, memory)
    assert recall.ids(prompt) == [1]


def test_only_the_sentences_with_a_name_are_compared(recall):
    recall.add(1, "The backup of Polaris runs at two in the morning.")
    assert recall.ids("Thanks, that looks good. The Polaris backup failed again! What now?") == [1]
    assert recall.asked == ["demo: The Polaris backup failed again!"]


def test_leftovers_of_automatic_capture_are_not_shown(recall):
    recall.add(1, "because Polaris keeps the backup open.", meta=HOOK)
    recall.add(2, "[error] Bash failed in Polaris: the backup is locked.", meta=HOOK)
    recall.add(3, "polaris-cli: use it for every Polaris backup.")          # stored on purpose, so the start is meant
    recall.add(4, "Polaris is the only server with a backup, so Polaris stays up.", meta=HOOK)
    assert recall.ids("is there a polaris backup?") == [3, 4]


def test_seen_repeated_and_retired_memories_are_left_out(recall):
    recall.add(1, "The backup of Polaris runs at night.")
    recall.add(2, "[Decision] The backup of Polaris runs at night!")
    recall.add(3, "The backup of Polaris went to a new disk.")
    for mid, columns in enumerate(({"deleted_at": NOW}, {"valid_until": "2020-01-01"}, {"memory_type": "session_summary"}, {"tags": "session-summary"}), 4):
        recall.add(mid, f"Summary {mid} of the Polaris backup.", **columns)
    first = recall.ids("is there a polaris backup?")
    assert len(first) == 2 and 3 in first
    assert recall.ids("is there a polaris backup?", skip_ids=[1, 2]) == [3]
    assert recall.ids("is there a polaris backup?", limit=1) == first[:1]


def test_a_newer_memory_wins_and_an_untyped_one_has_a_type(recall):
    recall.add(1, "We keep ten backups on Polaris.", created_at=NOW - 300 * 86400)
    recall.add(2, "Polaris keeps three backups.", memory_type=None)   # a name, as the older memory shows
    assert [(r["id"], r["type"]) for r in recall("how many backups does polaris keep?")] == [(2, "general"), (1, "decision")]
