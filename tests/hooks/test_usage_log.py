"""The usage log and the texts made from it have to be true.

The log read `tool_output`; Claude Code sends `tool_response`. So every search was logged as empty, and each
session began with "100% of searches return no results".
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import b12_health_report  # noqa: E402

FOUND = "Found 4 memories:\n\n[decision] We keep SQLite, no results needed: []"


def _log(hooks_dir, env, response, **payload):
    log = Path(env["B12_DATA_DIR"]) / "memory-logs" / "feedback.jsonl"
    before = log.read_text() if log.exists() else ""
    subprocess.run(["bash", str(hooks_dir / "memory-feedback.sh")], env=env, check=True, capture_output=True, text=True, timeout=30, input=json.dumps(
        {"tool_name": "mcp__B12__memory_search", "session_id": "log-1", "cwd": "/w/demo", "tool_input": {"query": "database"}, **response, **payload}))
    for _ in range(200):   # the hook writes in the background
        if log.exists() and log.read_text() != before and log.read_text().endswith("\n"):
            break
        time.sleep(0.05)
    return json.loads(log.read_text().splitlines()[-1])


@pytest.mark.parametrize("response, results", [
    ({"tool_response": json.dumps({"result": FOUND})}, 4),
    ({"tool_response": [{"type": "text", "text": FOUND}]}, 4),
    ({"tool_response": {"content": [{"type": "text", "text": FOUND}]}}, 4),
    ({"tool_output": FOUND}, 4),   # the former field, still used by some hosts
    ({"tool_response": json.dumps({"result": "No memories found."})}, 0),
    ({}, None),   # nothing known is not "empty"
])
def test_a_search_is_logged_with_its_results(response, results, hooks_dir, hook_env):
    assert _log(hooks_dir, hook_env, response).get("results") == results


def _digest(hooks_dir, env, entries):
    now = int(time.time())
    (Path(env["B12_DATA_DIR"]) / "memory-logs" / "feedback.jsonl").write_text("".join(json.dumps({"ts": now - n, **e}) + "\n" for n, e in enumerate(entries)))
    subprocess.run(["bash", str(hooks_dir / "memory-feedback-digest.sh"), "--quiet"], env=env, check=True, timeout=30)
    return (Path(env["B12_DATA_DIR"]) / "memory-logs" / "feedback-digest.md").read_text()


OLD = [{"action": "search", "session": f"s{n}", "query_text": f"q{n}", "result_count": 0, "empty_result": True} for n in range(9)]


def test_searches_with_an_unknown_count_raise_no_alarm(hooks_dir, hook_env):
    """What the former hook logged as empty may have had results."""
    assert "- No issues detected." in _digest(hooks_dir, hook_env, OLD)
    logs = str(Path(hook_env["B12_DATA_DIR"]) / "memory-logs")
    assert b12_health_report._section_retrieval_quality(logs)["empty_search_pct"] == 0


def test_many_empty_searches_still_raise_one(hooks_dir, hook_env):
    new = [{"action": "search", "session": f"n{n}", "query_text": f"q{n}", "results": 0 if n < 4 else 3} for n in range(6)]
    digest = _digest(hooks_dir, hook_env, OLD + new)
    assert "High empty search rate: 67% searches return no results" in digest and "- Searches: 15 (4 of 6 empty, avg 1.0 results)" in digest
    logs = str(Path(hook_env["B12_DATA_DIR"]) / "memory-logs")
    assert b12_health_report._section_retrieval_quality(logs)["empty_search_pct"] == 66.7


def _start_text(hooks_dir, env):
    r = subprocess.run(["bash", str(hooks_dir / "memory-session-start.sh")], env=env, check=True, capture_output=True, text=True, timeout=60,
                       input=json.dumps({"session_id": "digest", "source": "startup", "cwd": "/w/demo"}))
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def test_the_start_text_shows_the_alarms_of_this_version_only(hooks_dir, hook_env):
    """The digest is written once a week, so the false alarms of the former version would stay for days."""
    _digest(hooks_dir, hook_env, [{"action": "search", "session": "n", "query_text": "q", "results": 0} for _ in range(6)])
    assert "High empty search rate: 100%" in _start_text(hooks_dir, hook_env)
    (Path(hook_env["B12_DATA_DIR"]) / "memory-logs" / "feedback-digest.md").write_text("# Memory Usage Digest\n\n## Alerts\n- High empty search rate: 100%\n\n## Stats\n")
    assert "High empty search rate" not in _start_text(hooks_dir, hook_env)


def test_no_alarm_about_what_the_hooks_do_themselves(hooks_dir, hook_env):
    """The tag hook adds the project tag after the log has seen the call, and two searches in one session are two questions."""
    stores = [{"action": "store", "session": "s", "has_metadata": True, "has_tags": False, "has_proj_tag": False, "has_scope": True} for _ in range(9)]
    two = [{"action": "search", "session": f"n{n // 2}", "query_text": f"q{n}", "results": 3} for n in range(12)]
    assert "- No issues detected." in _digest(hooks_dir, hook_env, stores + two)
