"""The installer leaves a target alone that is a link, and says so.

Several tools can read one rule file or one skill through links (~/.codex/AGENTS.md -> ~/.claude/CLAUDE.md).
The installer used to write through such a link and changed the text for all of them.

install.sh is not run here: single functions of it are, in a temporary home.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "install.sh").read_text()
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
CODE_USER = "Library/Application Support/Code/User" if sys.platform == "darwin" else ".config/Code/User"
RULES = "# Rules for every tool\n\n<!-- B12-MEMORY-START -->\nmy own policy\n<!-- B12-MEMORY-END -->\n"
SKILL = "---\nname: shared\n---\n"
# function call -> (link in the home directory, content of the file it points to)
FILES = {
    "inject_codex_agents": (".codex/AGENTS.md", RULES),
    "inject_gemini_instructions": (".gemini/GEMINI.md", RULES),
    "inject_kimi_agents": (".kimi/AGENTS.md", RULES),
    "inject_windsurf_rules": (".codeium/windsurf/memories/global_rules.md", RULES),
    "inject_opencode_agents": (".config/opencode/AGENTS.md", RULES),
    "inject_cursor_rules": (".cursor/rules/b12-memory.mdc", RULES),
    "inject_cline_rules": ("Documents/Cline/Rules/b12-memory.md", RULES),
    "inject_cline_hooks": ("Documents/Cline/Hooks/TaskStart", "#!/bin/bash\n"),
    "inject_continue_rules": (".continue/rules/b12-memory.md", RULES),
    "install_claude_skill": (".claude/skills/b12-memory/SKILL.md", SKILL),
    "install_opencode_skill": (".config/opencode/skills/b12/SKILL.md", SKILL),
    "install_grok_skill": (".grok/skills/b12-memory/SKILL.md", SKILL),
    'install_to_setup "$HOME/.claude"': (".claude/settings.json", "{}\n"),
    "inject_mcp_config": (".claude.json", "{}\n"),
    "inject_codex_mcp_config": (".codex/config.toml", "model = 'x'\n"),
    "register_codex_hooks_json": (".codex/hooks.json", "{}\n"),
    "inject_gemini_mcp_config": (".gemini/settings.json", "{}\n"),
    "install_gemini_hooks": (".gemini/settings.json", "{}\n"),
    "inject_vscode_mcp_config": (f"{CODE_USER}/mcp.json", "{}\n"),
    "inject_cursor_mcp_config": (".cursor/mcp.json", "{}\n"),
    "inject_kimi_mcp_config": (".kimi/mcp.json", "{}\n"),
    "inject_windsurf_mcp_config": (".codeium/windsurf/mcp_config.json", "{}\n"),
    "inject_continue_mcp_config": (".continue/mcpServers/b12.yaml", "name: mine\n"),
    "inject_continue_hooks": (".continue/settings.json", "{}\n"),
    "inject_zed_mcp_config": (".config/zed/settings.json", "{}\n"),
    "inject_amp_mcp_config": (".config/amp/settings.json", "{}\n"),
    "inject_opencode_mcp_config": (".config/opencode/opencode.json", "{}\n"),
    "inject_opencode_plugin_config": (".config/opencode/opencode.json", "{}\n"),
    "inject_grok_mcp_config": (".grok/config.toml", "# mine\n"),
}
FOLDERS = {
    "install_claude_skill": (".claude/skills/b12-memory", ".claude/skills"),
    "install_codex_skill": (".agents/skills/b12-memory", ".agents/skills"),
    "install_opencode_skill": (".config/opencode/skills/b12", ".config/opencode/skills"),
    "install_grok_skill": (".grok/skills/b12-memory", ".grok/skills"),
}


@lru_cache(maxsize=None)
def _function(name: str) -> str:
    start = SOURCE.index(f"\n{name}() {{\n") + 1
    for end in re.finditer(r"^\}\n", SOURCE[start:], re.MULTILINE):   # the first one may stand inside a heredoc
        text = SOURCE[start:start + end.end()]
        if subprocess.run(["bash", "-n"], input=text, capture_output=True, text=True).returncode == 0:
            return text
    raise AssertionError(f"{name} not found")


def _run(home: Path, call: str, **env: str) -> str:
    helpers = [n for n in ("b12_is_link", "inject_b12_section", "b12_sha256", "b12_file_is_shipped", "b12_skill_is_installer_owned",
                           "is_claude_setup_dir") if f"\n{n}() {{\n" in SOURCE]
    script = "\n".join([
        'info() { echo "OK $1"; }; warn() { echo "WARN $1"; }; error() { echo "ERR $1"; exit 1; }',
        f'SCRIPT_DIR="{ROOT}"; SCRIPT_SOURCE="$SCRIPT_DIR/scripts"; SCRIPT_DEST="$SCRIPT_SOURCE"; HOOK_SOURCE="$SCRIPT_DIR/hooks"',
        f'HOOK_DEST="$HOME/.B12/hooks"; VENV_PYTHON="{sys.executable}"; mkdir -p "$HOOK_DEST"',
        *map(_function, [*helpers, call.split()[0]]), call])
    path = os.pathsep.join([os.path.dirname(sys.executable), "/usr/bin", "/bin"])
    r = subprocess.run(["bash", "-c", script], env={"HOME": str(home), "PATH": path, **env}, capture_output=True, text=True, timeout=60)
    return r.stdout + r.stderr


def _home(tmp_path: Path, target: str) -> Path:
    home = tmp_path / "home"
    (home / target).parent.mkdir(parents=True)
    for folder in (".claude", ".codex", ".grok"):   # what the functions take for an installed tool
        (home / folder).mkdir(exist_ok=True)
    (home / ".claude" / "projects").mkdir()
    shutil.copytree(ROOT / "hooks", home / ".B12" / "hooks", ignore=lambda d, names: [n for n in names if not n.startswith("memory-codex-")])
    return home


@pytest.mark.parametrize("call", FILES)
def test_a_linked_file_keeps_its_content(call, tmp_path):
    target, content = FILES[call]
    home, shared = _home(tmp_path, target), tmp_path / "shared"
    shared.write_text(content)
    (home / target).symlink_to(shared)
    out = _run(home, call)
    assert shared.read_text() == content, out
    assert (home / target).is_symlink()
    assert f"{home / target} is a link to {shared}" in out


@pytest.mark.parametrize("call", FILES)
def test_a_real_file_is_still_written(call, tmp_path):
    target, content = FILES[call]
    home = _home(tmp_path, target)
    (home / target).write_text(content)
    out = _run(home, call)
    assert (home / target).read_text() != content, out
    assert "is a link to" not in out


@pytest.mark.parametrize("call, folder", [(call, folder) for call, folders in FOLDERS.items() for folder in folders])
def test_a_skill_behind_a_linked_folder_is_left_alone(call, folder, tmp_path):
    home, shared = _home(tmp_path, folder), tmp_path / "shared"
    skill = shared / ("SKILL.md" if folder == FOLDERS[call][0] else f"{Path(FOLDERS[call][0]).name}/SKILL.md")
    skill.parent.mkdir(parents=True)
    skill.write_text((ROOT / "skills" / "b12-memory" / "SKILL.md").read_text())   # B12's own text is no reason to replace it
    (home / folder).symlink_to(shared)
    before = sorted((p.name, p.read_text()) for p in shared.rglob("*") if p.is_file())
    out = _run(home, call)
    assert sorted((p.name, p.read_text()) for p in shared.rglob("*") if p.is_file()) == before, out
    assert "is a link to" in out


def test_the_cleanup_of_old_codex_skills_does_not_delete_through_a_link(tmp_path):
    home = _home(tmp_path, ".codex/skills/b12-memory")
    shared = home / ".claude" / "skills" / "b12-memory" / "SKILL.md"
    shared.parent.mkdir(parents=True)
    shared.write_text((ROOT / "skills" / "b12-memory" / "SKILL.md").read_text())
    (home / ".codex" / "skills" / "b12-memory").symlink_to(shared.parent)
    out = _run(home, "install_codex_skill")
    assert shared.exists(), out
    assert (home / ".agents" / "skills" / "b12-memory" / "SKILL.md").exists()


def test_writing_through_a_link_can_be_asked_for(tmp_path):
    home, shared = _home(tmp_path, ".codex/AGENTS.md"), tmp_path / "shared"
    shared.write_text(RULES)
    (home / ".codex/AGENTS.md").symlink_to(shared)
    assert "is a link to" not in _run(home, "inject_codex_agents", B12_FOLLOW_LINKS="1")
    assert "my own policy" not in shared.read_text()
