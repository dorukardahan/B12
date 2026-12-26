"""The installer leaves a target alone that is a link or lies behind one, and says so.

Several tools can read one rule file or one skill through links (~/.codex/AGENTS.md -> ~/.claude/CLAUDE.md).
The installer used to change it for all of them. Only single functions of install.sh run here, in a temporary home.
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
SHIPPED = (ROOT / "skills" / "b12-memory" / "SKILL.md").read_text()   # the Codex installer replaces only what B12 wrote
# function call -> (file in the home directory, its content before the installer runs)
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
    "install_codex_skill": (".agents/skills/b12-memory/SKILL.md", SHIPPED),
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
    "deploy_grok_plugin": (".grok/plugins/b12/README.md", "mine\n"),
    "deploy_opencode_plugin": (".config/opencode/plugins/b12/index.js", "mine\n"),
}
# the file itself, its folder and the tool's own folder; a plugin folder is replaced as a whole
LINKS = [(call, "/".join(Path(target).parts[:n])) for call, (target, _) in FILES.items()
         for n in sorted({1, len(Path(target).parts) - 1, len(Path(target).parts)} - {0})
         if not (call.startswith("deploy_") and n == len(Path(target).parts))]


@lru_cache(maxsize=None)
def _function(name: str) -> str:
    start = SOURCE.index(f"\n{name}() {{\n") + 1
    for end in re.finditer(r"^\}\n", SOURCE[start:], re.MULTILINE):   # the first one may stand inside a heredoc
        text = SOURCE[start:start + end.end()]
        if subprocess.run(["bash", "-n"], input=text, capture_output=True, text=True).returncode == 0:
            return text
    raise AssertionError(f"{name} not found")


def _run(home: Path, call: str, first: str = "", **env: str) -> str:
    helpers = [n for n in ("b12_is_link", "b12_copy", "inject_b12_section", "b12_sha256", "b12_file_is_shipped", "b12_skill_is_installer_owned",
                           "is_claude_setup_dir") if f"\n{n}() {{\n" in SOURCE]
    script = "\n".join([
        'info() { echo "OK $1"; }; warn() { echo "WARN $1"; }; error() { echo "ERR $1"; exit 1; }; launchctl() { :; }; B12_LINKS_LEFT=0',
        f'SCRIPT_DIR="${{CHECKOUT:-{ROOT}}}"; SCRIPT_SOURCE="{ROOT}/scripts"; SCRIPT_DEST="$SCRIPT_SOURCE"; HOOK_SOURCE="{ROOT}/hooks"',
        f'HOOK_DEST="$HOME/.B12/hooks"; VENV_PYTHON="{sys.executable}"; mkdir -p "$HOOK_DEST"',
        *map(_function, [*helpers, call.split()[0]]), first, call, 'echo "links left alone: $B12_LINKS_LEFT"'])
    path = os.pathsep.join([os.path.dirname(sys.executable), "/usr/bin", "/bin"])
    r = subprocess.run(["bash", "-c", script], env={"HOME": str(home), "PATH": path, **env}, capture_output=True, text=True, timeout=60)
    return r.stdout + r.stderr


def _files(folder: Path) -> dict[str, str]:
    return {str(p.relative_to(folder)): p.read_text() for p in folder.rglob("*") if p.is_file()}


def _home(tmp_path: Path, target: str) -> Path:
    home = tmp_path / "home"
    (home / target).parent.mkdir(parents=True, exist_ok=True)
    built = tmp_path / "checkout" / "plugins" / "opencode" / "dist"   # the OpenCode plugin has to be built first
    built.mkdir(parents=True)
    (built / "index.js").write_text("built\n")
    for folder in (".claude", ".codex", ".grok"):   # what the functions take for an installed tool
        (home / folder).mkdir(exist_ok=True)
    (home / ".claude" / "projects").mkdir()
    shutil.copytree(ROOT / "hooks", home / ".B12" / "hooks", dirs_exist_ok=True, ignore=lambda d, names: [n for n in names if not n.startswith("memory-codex-")])
    return home


def _linked(tmp_path: Path, link: str, content: str) -> tuple[Path, Path]:
    home, shared = _home(tmp_path, link), tmp_path / "shared"
    shared.write_text(content)
    (home / link).symlink_to(shared)
    return home, shared


@pytest.mark.parametrize("call, link", LINKS)
def test_what_lies_behind_a_link_stays_as_it_is(call, link, tmp_path):
    target, content = FILES[call]
    home, shared = _home(tmp_path, target), tmp_path / "shared"
    shared.mkdir()
    (home / target).write_text(content)
    (home / link).rename(shared / "it")
    (home / link).symlink_to(shared / "it")
    before = _files(shared)
    out = _run(home, call, CHECKOUT=str(tmp_path / "checkout") if call == "deploy_opencode_plugin" else "")
    assert _files(shared) == before, out
    assert (home / link).is_symlink()
    assert f"{home / link} is a link to {shared / 'it'}" in out
    assert "links left alone: 0" not in out


@pytest.mark.parametrize("call", FILES)
def test_a_real_file_is_still_written(call, tmp_path):
    target, content = FILES[call]
    home = _home(tmp_path, target)
    (home / target).write_text(content)
    out = _run(home, call, CHECKOUT=str(tmp_path / "checkout") if call == "deploy_opencode_plugin" else "")
    assert not (home / target).exists() or (home / target).read_text() != content, out
    assert "links left alone: 0" in out


def test_the_cleanup_of_old_codex_skills_does_not_delete_through_a_link(tmp_path):
    home = _home(tmp_path, ".codex/skills/b12-memory")
    shared = home / ".claude" / "skills" / "b12-memory" / "SKILL.md"
    shared.parent.mkdir(parents=True)
    shared.write_text(SHIPPED)
    (home / ".codex" / "skills" / "b12-memory").symlink_to(shared.parent)
    out = _run(home, "install_codex_skill")
    assert shared.exists(), out
    assert (home / ".agents" / "skills" / "b12-memory" / "SKILL.md").exists()


def test_writing_through_a_link_can_be_asked_for(tmp_path):
    home, shared = _linked(tmp_path, ".codex/AGENTS.md", RULES)
    assert "is a link to" not in _run(home, "inject_codex_agents", B12_FOLLOW_LINKS="1")
    assert "my own policy" not in shared.read_text()


def test_a_skill_link_to_the_checkout_does_not_stop_the_installer(tmp_path):
    home = _home(tmp_path, ".claude/skills/x")
    (home / ".claude/skills/b12-memory").symlink_to(ROOT / "skills" / "b12-memory")
    out = _run(home, "install_claude_skill", first="set -e", B12_FOLLOW_LINKS="1")
    assert "links left alone: 0" in out, out


def test_a_linked_launchd_job_is_left_alone(tmp_path):
    before = f"<key>Label</key>\n<string>com.b12.backup</string>\n<string>{tmp_path / 'home'}/.claude/hooks/x.sh</string>\n"
    home, shared = _linked(tmp_path, "Library/LaunchAgents/com.b12.backup.plist", before)
    out = _run(home, "update_launchd_plists", first="set -e; uname() { echo Darwin; }")
    assert shared.read_text() == before and "links left alone: 1" in out, out


def test_a_linked_codex_config_with_the_old_adapter_gets_a_hint(tmp_path):
    home, _ = _linked(tmp_path, ".codex/config.toml", 'notify = ["/x/b12-codex-notify.sh"]\n')
    assert "Remove b12-codex-notify.sh from notify" in _run(home, "retire_codex_legacy_notify")


@pytest.mark.parametrize("follow", ["0", "1"])
def test_the_repair_of_the_embedding_model_follows_the_same_rule(follow, tmp_path):
    home, shared = _home(tmp_path, ".codex/x"), tmp_path / "shared"
    shared.mkdir()
    (shared / "claude").write_text('{"mcpServers": {"B12": {"env": {"MCP_EMBEDDING_MODEL": "other/model"}}}}')
    (shared / "codex").write_text('[mcp_servers.B12]\n[mcp_servers.B12.env]\nMCP_EMBEDDING_MODEL = "other/model"\n')
    (home / ".claude.json").symlink_to(shared / "claude")
    (home / ".codex/config.toml").symlink_to(shared / "codex")
    before = _files(shared)
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "heal_embedding_model.py")], capture_output=True, text=True, timeout=60,
                       env={"HOME": str(home), "PATH": "/usr/bin:/bin", "B12_FOLLOW_LINKS": follow})
    out = r.stdout + r.stderr
    assert (_files(shared) == before) == (follow == "0"), out
    assert ("~/.codex/config.toml is behind a link" in out) == (follow == "0"), out


def test_a_followed_antigravity_config_stays_a_link(tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    from antigravity_install import write_json
    home, shared = _linked(tmp_path, "mcp.json", "{}")
    write_json(home / "mcp.json", {"mcpServers": {"B12": {}}})
    assert (home / "mcp.json").is_symlink() and "B12" in shared.read_text()


def test_a_linked_daemon_job_is_restarted_but_not_rewritten(tmp_path):
    home, shared = _linked(tmp_path, "Library/LaunchAgents/com.b12.mcp.daemon.plist", "mine\n")
    out = _run(home, "install_mcp_daemon", B12_MCP_DAEMON_SOCK=str(tmp_path / "none.sock"), first=
               'uname() { echo Darwin; }; sleep() { :; }; launchctl() { echo "$*" >> "$HOME/calls"; echo com.b12.mcp.daemon; }')
    assert shared.read_text() == "mine\n" and "links left alone: 1" in out, out
    assert [line.split()[0] for line in (home / "calls").read_text().splitlines()] == ["list", "unload", "load"]


@pytest.mark.parametrize("call, name", [("copy_hooks", "memory-session-end.sh"), ("copy_scripts", "scripts/shared_patterns.py")])
def test_a_file_in_use_is_replaced_not_overwritten(call, name, tmp_path):
    """bash reads a script piece by piece: new text under a running hook ends in a syntax error."""
    home = _home(tmp_path, ".B12/hooks/scripts/x")
    target = home / ".B12/hooks" / name
    target.write_text("old text\n")
    with target.open() as running:
        out = _run(home, call, first='SCRIPT_DEST="$HOOK_DEST/scripts"')
        assert running.read() == "old text\n", out
    assert target.read_text() != "old text\n" and not list(target.parent.glob("*.b12new"))
    assert SOURCE.index("\ncopy_scripts\n") < SOURCE.index("\ncopy_hooks\n")   # the new hooks need the new scripts
