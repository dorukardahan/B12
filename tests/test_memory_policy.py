"""Every text that B12 gives an agent states one policy: config/memory-policy.md, word for word.

The session-start text, the skills and the templates used to contradict each other ("CALL memory_search
BEFORE answering when the user uses a recall verb" here, "only when the task needs it" there), and agents
that read both ignored the memory.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RULES = [line[2:] for line in (ROOT / "config" / "memory-policy.md").read_text().splitlines()]
LIFECYCLE = "Hooks own the session lifecycle."
WITH_HOOKS = [
    "skills/b12-memory/SKILL.md", "config/codex-agents-template.md", "config/codex-skills/b12-memory/SKILL.md",
    "config/gemini-instructions-template.md", "config/opencode-instructions-template.md", "config/continue-instructions-template.md",
    "plugins/antigravity/b12/rules/b12-memory.md", "install.sh"]
TEXTS = sorted({*WITH_HOOKS, "AGENTS.md", "scripts/b12_mcp_server.py", ".grok/skills/b12-memory/SKILL.md",
                ".grok/plugins-available/b12/skills/b12-memory/SKILL.md",
                *(str(p.relative_to(ROOT)) for p in (ROOT / "config").glob("*-template.md"))})
# What the old texts said instead.
OLD = re.compile(
    r"FIRST action|Call this FIRST|CALL `?memory_|search(?:ed)? first\b|recall verb|before answering|at (?:the )?(?:session )?start"
    r"|(?:on|at) startup with|store key|before session end|during the session|use (?:it|them) proactively|Ritual|silently when"
    r"|0\.7\b", re.IGNORECASE)   # "temporary" is not a lasting fact, and a search ranked 0.7 above the ordinary 1.0
# Orders in everything else that reaches an agent: hook output, commands, plugins, tool descriptions, guides.
ORDER = re.compile(
    r"FIRST action|Call this FIRST|CALL `?memory_|recall verb|BEFORE answering|aggressively|auto-invokes|full ritual"
    r"|consider using `?memory_|Proactively (?:surface|store|search)|Proactive memory storage|context loading at the start")
FOR_AGENTS = sorted(str(p.relative_to(ROOT)) for pattern in (
    "hooks/*.sh", "hooks/gemini/*.sh", "config/*-hooks/*", "commands/*.md", ".grok/**/*.md", ".grok/**/*.json", "plugins/antigravity/**/*.md",
    "plugins/opencode/src/**/*.ts", "docs/grok-integration.md", "AGENTS.md", "install.sh", "scripts/b12_mcp_server.py")
    for p in ROOT.glob(pattern) if p.is_file() and p.name != "memory-retrieval.sh")   # its own test checks what it prints


def _flat(text: str) -> str:
    return " ".join(text.split())


def _older_instructions(text: str) -> list[str]:
    text = _flat(text)
    for rule in RULES:
        text = text.replace(rule, "")
    return OLD.findall(text)


def _start_text(source: str, tmp_path: Path, cwd: str = "/work/demo") -> str:
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "B12_DATA_DIR": str(tmp_path / ".B12"),
           "B12_HOOK_DIR": str(ROOT / "hooks"), "B12_EMBED_RUNTIME_DIR": str(tmp_path), "LANG": "en_US.UTF-8"}
    r = subprocess.run(["bash", str(ROOT / "hooks" / "memory-session-start.sh")], env=env, capture_output=True, text=True, timeout=60,
                       input=json.dumps({"source": source, "cwd": cwd, "session_id": "policy-1"}))
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize("path", TEXTS)
def test_every_text_states_the_policy(path):
    text = _flat((ROOT / path).read_text())
    assert [rule for rule in RULES if rule not in text] == []
    assert LIFECYCLE in text or path not in WITH_HOOKS


@pytest.mark.parametrize("source", ["startup", "resume", "compact"])
def test_the_session_start_text_states_the_policy_and_nothing_else(source, tmp_path):
    text = _start_text(source, tmp_path)
    assert [rule for rule in [*RULES, LIFECYCLE] if rule not in text] == []
    assert _older_instructions(text) == []
    assert "\\u" not in text   # Turkish words and the pill arrived as \u0131 and \ud83d


@pytest.mark.parametrize("path", [p for p in TEXTS if p.endswith(".md") and p != "AGENTS.md"])
def test_no_text_keeps_an_older_instruction(path):
    assert _older_instructions((ROOT / path).read_text()) == []


@pytest.mark.parametrize("path", FOR_AGENTS)
def test_nothing_else_orders_a_search(path):
    assert ORDER.findall((ROOT / path).read_text(errors="replace")) == []


@pytest.mark.parametrize("source", ["startup", "compact"])
def test_a_backslash_in_the_path_does_not_cut_the_text(source, tmp_path):
    text = _start_text(source, tmp_path, cwd="/work/c\\cut")   # printf '%b' takes \c for "stop here"
    assert [rule for rule in RULES if rule not in text] == []
    assert '"proj:c\\cut"' in text


def test_tags_are_described_where_the_server_reads_them(tmp_path):
    """memory_store has no argument `tags`: given as one, they are dropped without a word."""
    assert 'metadata {tags:["proj:demo", "user:' in _start_text("startup", tmp_path)
    for path in TEXTS:
        assert not re.search(r"(?i)with tags and metadata|include tags .{0,30}and metadata|^- Tags:", (ROOT / path).read_text(), re.MULTILINE), path


def test_the_usage_log_sees_tags_in_the_metadata(tmp_path):
    subprocess.run(["bash", str(ROOT / "hooks" / "memory-feedback.sh")], check=True, timeout=60, text=True, capture_output=True,
                   env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), "B12_DATA_DIR": str(tmp_path)},
                   input=json.dumps({"tool_name": "mcp__B12__memory_store", "cwd": "/work/demo", "session_id": "policy-1",
                                     "tool_input": {"content": "We keep SQLite.", "metadata": {"tags": ["proj:demo"], "scope": "project"}}}))
    log = tmp_path / "memory-logs" / "feedback.jsonl"
    for _ in range(100):   # the hook writes in the background
        if log.exists() and log.read_text().endswith("\n"):
            break
        time.sleep(0.05)
    assert json.loads(log.read_text())["has_proj_tag"] is True
