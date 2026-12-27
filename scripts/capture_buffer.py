#!/usr/bin/env python3
"""What the hooks pick up during a session waits in a file until it goes to the store.

The Stop, SubagentStop, goal and checkpoint hooks add lines to .buffer-<session>.jsonl. The checkpoint hook stores them
when three have come together, and the end of the session stores the rest. What a session leaves that never ends is
stored a day later, by the checkpoint hook of any other one.

    capture_buffer.py add BUFFER PROJECT SESSION     one item as JSON on stdin
    capture_buffer.py store BUFFER PROJECT SESSION   all that waits there, and what other sessions have left

The hooks run it with the python3 of the system, so it needs nothing but the standard library.
"""
import datetime
import fcntl
import glob
import json
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager

from b12_importance import finalize_importance
from b12_pii_scrubber import scrub
from shared_patterns import DB_PATH, content_hash, session_forgotten, statement_is_known, validate_metadata, without_label

DAY = 86400


@contextmanager
def _locked(buffer):
    """One process at a time: the hooks of a session run side by side. The lock ends with the process, also when it is killed.

    _sweep_locks goes by the time of the file, which does not change when a file is opened. Who waited for a lock file that
    is gone by now holds nothing: the next process would lock another one."""
    path = buffer + ".lock"
    for _ in range(20):
        lock = open(path, "a+")
        try:
            os.utime(path)
            fcntl.flock(lock, fcntl.LOCK_EX)
            if os.path.samestat(os.fstat(lock.fileno()), os.stat(path)):
                break
        except FileNotFoundError:
            pass
        except OSError:   # a file system without locks
            break
        lock.close()
    try:
        yield
    finally:
        lock.close()


def _sweep_locks(folder):
    """Deletes the lock files that nobody has used for a week, and only while it holds the lock itself."""
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        try:
            if name.endswith(".lock") and time.time() - os.path.getmtime(path) > 7 * DAY:
                with open(path, "a+") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    mine = os.fstat(lock.fileno())   # another sweep can have deleted it, and a hook made a new one
                    if time.time() - mine.st_mtime > 7 * DAY and os.path.samestat(mine, os.stat(path)):
                        os.remove(path)
        except OSError:   # another hook holds it, or has deleted it
            pass


def add(buffer, items, project, session_id):
    """Each item has a content, a category and a score. Keys are covered here already, since a line can wait for a day."""
    if not items:
        return
    with _locked(buffer), open(buffer, "a", encoding="utf-8", errors="replace") as f:
        for item in items:
            f.write(json.dumps({**item, "content": scrub(item["content"]), "project": project, "session_id": session_id, "at": time.time()},
                               ensure_ascii=False) + "\n")


def _waiting(buffer):
    items = []
    if os.path.exists(buffer):
        with open(buffer, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                # Hooks of older versions left the raw output of failed commands and the first lines of an edited CLAUDE.md.
                if isinstance(item, dict) and isinstance(item.get("content"), str) and not str(item.get("source")).startswith(("tool_failure", "file_changed:")):
                    items.append(item)
    return items


def _insert(items, project, session_id):
    """The hashes of the new memories, and what the store refused: a memory of a forgotten session, or a fault of its schema."""
    new, refused = [], []
    db = sqlite3.connect(DB_PATH, timeout=30)
    try:
        fresh = {}
        for item in items:
            text = scrub(item["content"]).encode("utf-8", "replace").decode().strip()   # half of an emoji is no text for SQLite
            if not statement_is_known(db, text, str(item.get("project") or project)):
                fresh.setdefault(without_label(text).lower(), {**item, "content": text})
        for item in fresh.values():
            text, category, session, folder = item["content"], *(str(item.get(key) or other) for key, other in (("category", "general"), ("session_id", session_id), ("project", project)))
            try:
                at = float(item.get("at") or time.time())
                iso = datetime.datetime.fromtimestamp(at, datetime.timezone.utc).isoformat()
            except (TypeError, ValueError, OverflowError, OSError):   # a line that something else has damaged
                at = time.time()
                iso = datetime.datetime.fromtimestamp(at, datetime.timezone.utc).isoformat()
            metadata = validate_metadata({
                "type": category, "source": "checkpoint", "session_id": session, "source_session": session[:12],
                "whole": bool(item.get("whole")),   # a sentence, not a raw excerpt (see prompt_recall.py)
                "importance_score": finalize_importance(text, supplied=0.70), "project": folder, "content_hash": content_hash(text)})
            try:
                # The same text can be there, gone from the search by its age: then it comes back. Not OR IGNORE, which would hide a
                # real fault of the schema as well. That once kept this hook from storing anything for weeks.
                row = db.execute(
                    "INSERT INTO memories (content_hash, content, memory_type, metadata, tags, strength, created_at, created_at_iso, updated_at, updated_at_iso)"
                    " VALUES (?, ?, ?, ?, ?, 1.0, ?, ?, ?, ?) ON CONFLICT(content_hash) DO UPDATE SET valid_until = NULL, last_accessed_at = excluded.updated_at,"
                    " updated_at = excluded.updated_at, updated_at_iso = excluded.updated_at_iso WHERE deleted_at IS NULL AND valid_until <= datetime('now')",
                    (content_hash(text), text, category, metadata, f"{f'proj:{folder},' if folder else ''}checkpoint,{category}", at, iso, at, iso))
                new += [content_hash(text)] * (row.rowcount > 0)
            except sqlite3.IntegrityError as e:
                refused.append(str(e))
        db.commit()
    finally:
        db.close()
    return new, refused


def _failed_too_often(buffer):
    """A damaged store must not let the file grow for ever."""
    count = buffer + ".fails"
    try:
        with open(count) as f:
            tries = int(f.read()) + 1
    except (OSError, ValueError):
        tries = 1
    with open(count, "w") as f:
        f.write(str(tries))
    return tries >= 5


def _embed(hashes):
    """Without a vector a memory is found by its words only. It needs sqlite-vec, which only the Python of B12 has. The next
    start of a session fills in what is missing here."""
    python = os.path.expanduser("~/.local/b12-venv/bin/python3")
    if hashes and os.access(python, os.X_OK):
        try:
            subprocess.run([python, os.path.join(os.path.dirname(os.path.abspath(__file__)), "embedding_backfill.py"), "--hashes", ",".join(hashes), "--quiet"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
        except (OSError, subprocess.SubprocessError):
            pass


def log(buffer, phase, **counts):
    try:
        with open(os.path.join(os.path.dirname(buffer), "..", "..", "memory-logs", "checkpoint-telemetry.jsonl"), "a") as f:
            f.write(json.dumps({"ts": int(time.time()), "session_id": os.path.basename(buffer)[8:-6], "phase": phase, **counts}) + "\n")
    except OSError:
        pass


def store(buffer, project="", session_id="", at_least=1):
    """True when what waited there is done with. The lines name their project and session; those of an older version do not."""
    new, done = [], False
    with _locked(buffer):
        items = _waiting(buffer)
        if len(items) >= at_least and os.path.exists(DB_PATH):
            try:
                new, refused = _insert(items, project, session_id)
                done = True
                log(buffer, "refused" if refused else "flush", captured=len(items), inserted=len(new), **({"error": refused[0][:120]} if refused else {}))
            except sqlite3.Error as e:   # when the store is only busy, everything waits for the next time
                done = "locked" not in str(e) and "busy" not in str(e) and _failed_too_often(buffer)
                log(buffer, "gave up" if done else "failed", captured=len(items), error=str(e)[:120])
        for path in (buffer, buffer + ".fails") if done or not items else ():
            if os.path.exists(path):
                os.remove(path)
    _embed(new)
    return done


def store_old(folder):
    """What sessions have left that nobody has touched for a day."""
    for buffer in glob.glob(os.path.join(folder, ".buffer-*.jsonl")):
        try:
            if time.time() - os.path.getmtime(buffer) > DAY:
                session = os.path.basename(buffer)[8:-6]
                if session_forgotten(session):
                    os.remove(buffer)
                else:
                    store(buffer, session_id=session)
        except Exception as e:   # another session was faster, or this file is damaged; the others can still be stored
            log(buffer, "failed", error=str(e)[:120])
    _sweep_locks(folder)


if __name__ == "__main__":
    command, path, name, session = sys.argv[1:5]
    if command == "add":
        add(path, [json.load(sys.stdin)], name, session)
    else:
        store(path, name, session)
        store_old(os.path.dirname(path))
