"""The memories a session starts with: what was stored on purpose for this project, the newest first.

usage: start_memories.py DATABASE PROJECT [PARENT]

The former list held important memories that carry the tag of the project or only mention its name, the same three at
every start, and two for all projects. Blind readers compared both at 20 real starts: 17 votes for this one, 2 for
the former, the rest even. A sentence a hook picked up reads like work going on now ("I am checking the PR"), an old
state without its date reads like the present one, and the lines for all projects helped once in 40 readings.
"""
from __future__ import annotations

import sqlite3
import sys
from contextlib import closing

from shared_patterns import exact_tag_param, exact_tag_predicate

_MARKS = "CASE WHEN json_valid(metadata) THEN COALESCE(json_extract(metadata, '$.{}'), '') ELSE '' END"
_QUERY = f"""
    SELECT date(created_at, 'unixepoch', 'localtime'), COALESCE(memory_type, 'general'), content FROM memories
    WHERE deleted_at IS NULL AND (valid_until IS NULL OR valid_until > datetime('now'))
      AND COALESCE(memory_type, '') NOT IN ('session_summary', 'system') AND NOT {exact_tag_predicate()}
      AND {_MARKS.format('source')} NOT IN ('checkpoint', 'completed', 'mcp_session_tracker', 'precompact', 'grok-precompact', 'grok-session-end')
      AND {_MARKS.format('extraction_method')} IN ('', 'macro_verbs')
      AND ({exact_tag_predicate()} OR {exact_tag_predicate()})
    ORDER BY created_at DESC LIMIT 40"""


def start_memories(path: str, project: str, parent: str = "", limit: int = 5) -> list:
    """One line for each memory, and one for all that look the same in it."""
    with closing(sqlite3.connect(path, timeout=2)) as db:
        db.text_factory = lambda raw: raw.decode("utf-8", "replace")
        rows = db.execute(_QUERY, [exact_tag_param(tag) for tag in ("session-summary", f"proj:{project}", f"proj:{parent or project}")]).fetchall()
    lines = {}
    for day, kind, content in rows:
        text = " ".join(content.split())
        if len(text) > 200:
            text = text[:text.rfind(" ", 160, 200) if " " in text[160:200] else 200] + " …"
        if text:
            lines.setdefault(text, f"- {day} {'' if text.startswith('[') else f'[{kind}] '}{text}")
    return list(lines.values())[:limit]


if __name__ == "__main__":
    found = start_memories(*sys.argv[1:4])
    if found:
        print(f"Project memories ({sys.argv[2]}), the newest first:", *found, sep="\n")
