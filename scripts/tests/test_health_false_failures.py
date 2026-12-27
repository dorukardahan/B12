"""Guards for two b12_health checks that failed on a healthy install.

- check_claude_setups flagged every hook outside ~/.B12/hooks/, including other
  tools' hooks that install.sh deliberately keeps in the same settings.json.
- The Antigravity probe parsed `agy plugin list` as JSON, but agy 1.5 prints
  text unless given --json, and its JSON is a list.

And two that passed on a broken install: the OpenCode plugin whose package.json
names a file that is not there, and the Grok plugin that is not switched on.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import b12_health as H  # noqa: E402


@pytest.fixture
def home(tmp_path, monkeypatch):
    hooks = tmp_path / ".B12" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "memory-retrieval.sh").write_text("")
    monkeypatch.setattr(H, "_HOME", tmp_path)
    monkeypatch.setattr(H, "_HOOK_DIR", hooks)
    return tmp_path


def _setup(home, *commands):
    d = home / ".claude"
    d.mkdir(exist_ok=True)
    blocks = [{"hooks": [{"type": "command", "command": c}]} for c in commands]
    (d / "settings.json").write_text(json.dumps({"hooks": {"UserPromptSubmit": blocks}}))


def test_other_tools_hooks_do_not_fail_the_setup_check(home):
    _setup(home, f"{home}/.B12/hooks/memory-retrieval.sh", "/usr/local/bin/other-tool-approve")
    assert H.check_claude_setups().status == H.Status.OK


def test_b12_hook_outside_the_hook_dir_still_fails(home):
    _setup(home, "/old/checkout/hooks/memory-retrieval.sh", "/usr/local/bin/other-tool-approve")
    r = H.check_claude_setups()
    assert r.status != H.Status.OK and "1 hooks reference wrong path" in r.detail


def _agy(monkeypatch, home, outputs):
    stage = home / ".B12" / "antigravity-plugin" / "b12"
    stage.mkdir(parents=True)
    for name in ("plugin.json", "hooks.json"):
        (stage / name).write_text("{}")
    monkeypatch.setattr(H.shutil, "which", lambda name: "/bin/agy")
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        rc, out = outputs[" ".join(cmd[1:])]
        return subprocess.CompletedProcess(cmd, rc, out, "")

    monkeypatch.setattr(H.subprocess, "run", run)
    return calls


B12 = {"name": "b12", "enabled": True, "mcpServers": [], "hooks": ["b12-memory"]}


def test_agy_json_list_is_understood(home, monkeypatch):
    _agy(monkeypatch, home, {"plugin list --json": (0, json.dumps([B12]))})
    ok, detail = H._antigravity_plugin_loadable()
    assert ok, detail


def test_b12_plugin_with_duplicate_mcp_server_is_reported(home, monkeypatch):
    dup = dict(B12, mcpServers=["B12"])
    _agy(monkeypatch, home, {"plugin list --json": (0, json.dumps([dup]))})
    ok, detail = H._antigravity_plugin_loadable()
    assert not ok and "b12_B12" in detail


def test_a_second_enabled_b12_plugin_is_reported(home, monkeypatch):
    extra = dict(B12, name="b12.bak-preinstall")
    _agy(monkeypatch, home, {"plugin list --json": (0, json.dumps([B12, extra]))})
    ok, detail = H._antigravity_plugin_loadable()
    assert not ok and "b12.bak-preinstall" in detail and "twice" in detail


def test_older_agy_without_json_flag_still_works(home, monkeypatch):
    calls = _agy(monkeypatch, home, {"plugin list --json": (2, ""),
                                     "plugin list": (0, json.dumps({"imports": [{"name": "b12"}]}))})
    ok, detail = H._antigravity_plugin_loadable()
    assert ok, detail
    assert [c[1:] for c in calls] == [["plugin", "list", "--json"], ["plugin", "list"]]


@pytest.mark.parametrize("recall, status", [
    ({"ok": True, "results": []}, H.Status.OK),
    ({"ok": False, "error": "model_not_loaded"}, H.Status.OK),              # it has just started
    ({"ok": False, "error": "unknown_op: prompt_recall"}, H.Status.WARN),   # an older version: no memories with a prompt
])
def test_a_daemon_that_cannot_answer_the_prompt_hook_is_reported(monkeypatch, recall, status):
    monkeypatch.setattr(H.os.path, "exists", lambda path: True)
    monkeypatch.setattr(H, "_ask_embed_daemon", lambda request: {"ok": True} if request["op"] == "health" else recall)
    result = H.check_embed_daemon()
    assert result.status == status and (status == H.Status.OK or "unknown_op" in result.detail)


@pytest.mark.parametrize("package, js, loadable", [
    ('{"main": "./dist/index.js"}', "index.js", False),
    ('{"main": "./dist/index.js"}', "dist/index.js", True),
    ('{"main": "./index.js"}', "index.js", True),
    ('{"name": "b12"}', "index.js", True),
    ('{"main": ', "index.js", False),
    (None, "index.js", True),
])
def test_the_opencode_plugin_is_loadable_when_the_file_opencode_picks_is_there(package, js, loadable, tmp_path):
    folder = tmp_path / "plugins" / "b12"
    (folder / js).parent.mkdir(parents=True)
    (folder / js).write_text("export default 1\n")
    if package is not None:
        (folder / "package.json").write_text(package)
    assert H._opencode_plugin_loadable(tmp_path)[0] is loadable


@pytest.mark.parametrize("config, hooks, says", [
    ('[plugins]\nenabled = ["b12"]\n', "run_detached.py", ""),
    ('\ufeff[plugins]\nenabled = ["b12"]\n', "run_detached.py", ""),
    ('[plugins]\nenabled = ["project/a1b2c3d4/b12"]\n', "run_detached.py", "not switched on"),
    ('[plugins]\nenabled = ["x"]\n', "run_detached.py", "not switched on"),
    ("", "run_detached.py", "not switched on"),
    ('[plugins]\nenabled = ["b12"]\ndisabled = ["b12"]\n', "run_detached.py", "switched off"),
    ('[plugins]\nenabled = "all"\n', "run_detached.py", "not switched on"),
    ('[plugins]\nenabled = 3\n', "run_detached.py", "unreadable"),
    ('disabled_mcp_servers = ["B12"]\n[plugins]\nenabled = ["b12"]\n', "run_detached.py", "server is switched off"),
    ('[plugins]\nenabled = ["b12"]\n', "b12-session-end.py", "another version"),
    ('[plugins]\nenabled = ["b12"]\n', None, "plugin missing"),
])
def test_grok_captures_only_with_a_plugin_that_is_switched_on(config, hooks, says, home, monkeypatch):
    """The installer once copied the plugin without switching it on, and everything looked fine."""
    pytest.importorskip("tomllib")
    scripts = home / ".B12" / "hooks" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    for name in ("b12_mcp_server.py", "run_detached.py"):
        (scripts / name).write_text("")
    monkeypatch.setattr(H, "_SCRIPT_DIR", scripts)
    grok = home / ".grok"
    (grok / "plugins" / "b12" / "hooks").mkdir(parents=True)
    if hooks:
        (grok / "plugins" / "b12" / "hooks" / "hooks.json").write_text(f'{{"command": "python3 {hooks}"}}')
    (grok / "config.toml").write_text(f'{config}[mcp_servers.B12]\ncommand = "{sys.executable}"\nargs = ["{scripts}/b12_mcp_server.py"]\n')
    row = next(line for line in H.check_mcp_hosts().detail.splitlines() if line.startswith("grok"))
    assert row.split()[1:3] == ["yes", "no" if says else "yes"] and says in row, row


@pytest.mark.parametrize("server, registered, says", [
    ('[mcp_servers]\nB12 = {{ command = "{python}", args = ["{script}"] }}\n', "yes", ""),
    ('\ufeff[mcp_servers]\nB12 = {{ command = "{python}", args = ["{script}"] }}\n', "yes", ""),
    ('[mcp_servers.B12]\ncommand = "{python}"\nargs = ["{script}"]\nenabled = false\n', "yes", "switched off"),
    ('[ui]\nnote = """\n[mcp_servers.B12]\n"""\n', "no", ""),
])
def test_the_server_is_judged_as_the_host_reads_it(server, registered, says, home, monkeypatch):
    pytest.importorskip("tomllib")
    scripts = home / ".B12" / "hooks" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    (scripts / "b12_mcp_server.py").write_text("")
    monkeypatch.setattr(H, "_SCRIPT_DIR", scripts)
    (home / ".codex").mkdir()
    (home / ".codex" / "config.toml").write_text(server.format(python=sys.executable, script=scripts / "b12_mcp_server.py"))
    row = next(line for line in H.check_mcp_hosts().detail.splitlines() if line.startswith("codex"))
    assert row.split()[1] == registered and says in row and (row.split()[2] == "yes") == (registered == "yes" and not says), row
