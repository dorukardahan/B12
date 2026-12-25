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
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RULES = [line[2:] for line in (ROOT / "config" / "memory-policy.md").read_text().splitlines()]
LIFECYCLE = "Hooks own the session lifecycle."
WITH_HOOKS = [
    "skills/b12-memory/SKILL.md", "config/codex-agents-template.md", "config/codex-skills/b12-memory/SKILL.md",
    "config/gemini-instructions-template.md", "config/opencode-instructions-template.md", "config/cline-rules-template.md",
    "config/continue-instructions-template.md", "plugins/antigravity/b12/rules/b12-memory.md", "install.sh"]
TEXTS = sorted({*WITH_HOOKS, "AGENTS.md", "scripts/b12_mcp_server.py", ".grok/skills/b12-memory/SKILL.md",
                ".grok/plugins-available/b12/skills/b12-memory/SKILL.md",
                *(str(p.relative_to(ROOT)) for p in (ROOT / "config").glob("*-template.md"))})
# What the old texts said instead.
OLD = re.compile(
    r"FIRST action|Call this FIRST|CALL `?memory_|search(?:ed)? first\b|recall verb|before answering|at (?:the )?(?:session )?start"
    r"|(?:on|at) startup with|store key|before session end|during the session|use (?:it|them) proactively|Ritual|silently when", re.IGNORECASE)


def _flat(text: str) -> str:
    return " ".join(text.split())


def _older_instructions(text: str) -> list[str]:
    text = _flat(text)
    for rule in RULES:
        text = text.replace(rule, "")
    return OLD.findall(text)


def _start_text(source: str, tmp_path: Path) -> str:
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "B12_DATA_DIR": str(tmp_path / ".B12"),
           "B12_HOOK_DIR": str(ROOT / "hooks"), "B12_EMBED_RUNTIME_DIR": str(tmp_path), "LANG": "en_US.UTF-8"}
    r = subprocess.run(["bash", str(ROOT / "hooks" / "memory-session-start.sh")], env=env, capture_output=True, text=True, timeout=60,
                       input=json.dumps({"source": source, "cwd": "/work/demo", "session_id": "policy-1"}))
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
