"""The installer changes only the server of B12 in ~/.codex/config.toml.

Codex writes into this file by itself: a [[skills.config]] for each skill that is switched off, an approval for a tool.
The installer took out everything from its own block to the next header with one bracket, and wrote the block anew.
"""
from __future__ import annotations

import os
import random
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import heal_embedding_model  # noqa: E402
from test_installer_leaves_links import _run  # noqa: E402

tomllib = pytest.importorskip("tomllib")
SERVER = f"{ROOT}/scripts/b12_mcp_server.py"
MODEL = "BAAI/bge-m3"
MINE = """[mcp_servers.B12]
command = "/old/python3"
args = ["/old/b12_mcp_server.py"]
enabled = false
startup_timeout_sec = 90
tool_timeout_sec = 12.5
enabled_tools = ["memory_search", "memory_store"]

[mcp_servers.B12.env]
MCP_EMBEDDING_MODEL = "an-old-one"
MCP_MAX_RESPONSE_CHARS = "9000"
HF_HOME = "/big/hf"

[mcp_servers.B12.tools.memory_store]
approval_mode = "prompt"

[mcp_servers.B12.tools.memory_delete]
approval_mode = "prompt"
"""
BELOW = """
# the drawing skill is too eager
[[skills.config]]
path = "/w/draw/SKILL.md"
enabled = false

[[hooks.PreToolUse]]
matcher = "Bash"

[[hooks.PreToolUse.hooks]]
type = "command"
command = "/w/guard.sh"

# trusted
[projects."/x/p"]
trust_level = "trusted"
"""


def _config(tmp_path, text):
    path = tmp_path / ".codex" / "config.toml"
    path.parent.mkdir()
    path.write_bytes(text.encode())
    path.chmod(0o600)
    return path


def _script(what, path, *more):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "codex_config.py"), what, str(path), *more], capture_output=True, text=True, timeout=60)


def _install(way, tmp_path, path):
    """Exit code and output of the function in install.sh, or of the script behind it."""
    if way == "installer":
        out = _run(tmp_path, "inject_codex_mcp_config && echo result=0 || echo result=$?")
        return int(out.split("result=")[1].split()[0]), out
    r = _script("register", path, sys.executable, SERVER)
    return r.returncode, r.stdout + r.stderr


def _parsed(text):
    return tomllib.loads(text.removeprefix("\ufeff"))


def _wanted(text):
    """What has to stand in the config: the program and the model are new, and a default is there where nothing was."""
    config = _parsed(text)
    entry = config.setdefault("mcp_servers", {}).setdefault("B12", {})
    entry.update(command=sys.executable, args=[SERVER])
    entry.setdefault("enabled", True)
    entry.setdefault("startup_timeout_sec", 30)
    entry.setdefault("env", {}).setdefault("MCP_MAX_RESPONSE_CHARS", "40000")
    entry["env"]["MCP_EMBEDDING_MODEL"] = MODEL
    entry.setdefault("tools", {}).setdefault("memory_store", {}).setdefault("approval_mode", "auto")
    return config


@pytest.mark.parametrize("way", ["installer", "script"])
def test_what_stands_below_and_what_the_user_set_stays(way, tmp_path):
    path = _config(tmp_path, 'model = "x"\n\n' + MINE + BELOW)
    result, out = _install(way, tmp_path, path)
    new = path.read_bytes().decode()
    assert new.startswith('model = "x"\n\n[mcp_servers.B12]\n') and new.endswith(BELOW), new
    was, entry = (_parsed(t)["mcp_servers"]["B12"] for t in (MINE, new))
    was.update(command=sys.executable, args=[SERVER])
    was["env"]["MCP_EMBEDDING_MODEL"] = MODEL
    assert entry == was and entry["enabled"] is False and entry["tools"]["memory_delete"] == {"approval_mode": "prompt"}
    assert '\n[mcp_servers.B12.tools.memory_store]\n' in new and '\n[mcp_servers.B12.tools.memory_delete]\n' in new   # Codex edits them there
    assert result == 3 and "configured in" not in out and "Traceback" not in out, out
    assert way == "script" or "WARN The B12 MCP server is switched off" in out


@pytest.mark.parametrize("text", ["", "# mine", 'model = "x"', '\ufeffmodel = "x"\n', '\ufeff', 'model = "x"\r\n\r\n[tui]\r\na = 1\r\n', '[mcp_servers.B12x]\ncommand = "a"\n'],
                         ids=["empty", "a comment", "no last line end", "a byte order mark", "nothing but the mark", "windows line ends", "a longer name"])
def test_a_config_without_b12_gets_what_the_template_shows(text, tmp_path):
    path = _config(tmp_path, text)
    result, out = _install("installer", tmp_path, path)
    new = path.read_bytes().decode()
    template = (ROOT / "config" / "codex-config-template.toml").read_text().replace("__VENV_PYTHON__", sys.executable).replace("__SCRIPT_PATH__", SERVER)
    assert result == 0 and "OK B12 MCP server configured in" in out and "WARN" not in out, out
    assert new.startswith(text) and _parsed(new)["mcp_servers"]["B12"] == _parsed(template)["mcp_servers"]["B12"] and _parsed(new) == _wanted(text)
    assert new.count("\n") == new.count("\r\n") or "\r" not in text


ONE = '[mcp_servers.B12]\ncommand = "/old"\n'
FORMS = {   # config -> what has to stand in it afterwards, word for word
    "in the middle": (f'[mcp_servers.a]\ncommand = "a"\n\n{ONE}\n# of c\n[mcp_servers.c]\ncommand = "c"\n', ['[mcp_servers.a]\ncommand = "a"\n\n[mcp_servers.B12]\n', '"auto"\n\n# of c\n[mcp_servers.c]\ncommand = "c"\n']),
    "in two places": (f'{ONE}[[x]]\na = 1\n\n[mcp_servers.B12.env]\nA = "b"\n# of y\n[y]\n', ["[[x]]\na = 1\n", "# of y\n[y]\n"]),
    "a name in quotes": ('[mcp_servers."B12"]\ncommand = "/old"\n[mcp_servers."B12".env]\nA = "b"\n[ui]\nb = 2\n', ["[ui]\nb = 2\n"]),
    "windows line ends": ((ONE + "\n# of ui\n[ui]\nb = 2\n").replace("\n", "\r\n"), ['"auto"\r\n\r\n# of ui\r\n[ui]\r\nb = 2\r\n']),
    "a byte order mark": (f"\ufeff[ui]\nb = 2\n{ONE}", ["\ufeff[ui]\nb = 2\n"]),
    "the mark before b12": (f"\ufeff{ONE}\n[ui]\nb = 2\n", ["\ufeff[mcp_servers.B12]\n", "\n[ui]\nb = 2\n"]),
    "tables on one line": ('[mcp_servers.B12]\ncommand = "/old"\nenv = { A = "b" }\ntools = { memory_delete = { approval_mode = "prompt" } }\n[ui]\nb = 2\n', ["\n[mcp_servers.B12.tools.memory_delete]\n", "[ui]\nb = 2\n"]),
    "keys not known here": ('[mcp_servers.B12]\ncommand = "/old"\nnew = [{ a = 1 }, { "b c" = [2.5, true] }]\n[mcp_servers.B12.more."d.e"]\nf = "\\u0001 \\"g\\""\n[[mcp_servers.B12.list]]\nh = 1\n', []),
}


@pytest.mark.parametrize("text, stays", FORMS.values(), ids=FORMS)
def test_only_the_server_changes_and_once_is_enough(text, stays, tmp_path):
    path = _config(tmp_path, text)
    result, out = _install("installer", tmp_path, path)
    new = path.read_bytes().decode()
    assert result == 0 and _parsed(new) == _wanted(text) and all(part in new for part in stays), out + new
    assert path.stat().st_mode & 0o777 == 0o600 and [p.name for p in path.parent.iterdir()] == ["config.toml"]
    file = path.stat().st_ino
    assert _install("installer", tmp_path, path)[0] == 0 and path.read_bytes().decode() == new and path.stat().st_ino == file   # not even written again
    assert heal_embedding_model.heal_codex(str(path), MODEL, False)[0] in ("ok", "skip") and path.read_bytes().decode() == new


def test_the_older_name_of_the_timeout_counts(tmp_path):
    """Codex takes startup_timeout_sec when both are there, so a default next to the older name would win."""
    path = _config(tmp_path, f"{ONE}startup_timeout_ms = 90000\n")
    assert _install("script", tmp_path, path)[0] == 0
    entry = _parsed(path.read_text())["mcp_servers"]["B12"]
    assert entry["startup_timeout_ms"] == 90000 and "startup_timeout_sec" not in entry


UNKNOWN = {
    "on one line": '[mcp_servers]\nB12 = { command = "/old" }\n', "with dots": '[mcp_servers]\nB12.command = "/old"\n', "all on one line": 'mcp_servers = { a = { command = "a" } }\n',
    "a header in a text": '[ui]\nnote = """\n[mcp_servers.B12]\nhello\n"""\n', "not toml": f"{ONE}[cli\na = 1\n",
    "a word": 'mcp_servers = "all"\n', "tools are a word": f'{ONE}tools = "all"\n', "over http": '[mcp_servers.B12]\nurl = "http://127.0.0.1:9/mcp"\n',
}


@pytest.mark.parametrize("text", UNKNOWN.values(), ids=UNKNOWN)
def test_a_config_in_another_form_stays_and_the_installer_says_so(text, tmp_path):
    path = _config(tmp_path, text)
    result, out = _install("installer", tmp_path, path)
    assert result == 1 and "WARN The B12 MCP server could not be written" in out and "OK" not in out and "Traceback" not in out, out
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "heal_embedding_model.py")], env={"HOME": str(tmp_path), "PATH": os.environ["PATH"]}, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and path.read_bytes().decode() == text, r.stdout + r.stderr   # the installer runs this one last


def test_the_repair_of_the_model_adds_an_approval_but_does_not_change_one(tmp_path):
    path = _config(tmp_path, MINE)
    assert heal_embedding_model.heal_codex(str(path), MODEL, False)[0] == "fixed"
    assert path.read_text() == MINE.replace("an-old-one", MODEL)
    path.write_text(ONE)
    heal_embedding_model.heal_codex(str(path), MODEL, False)
    assert _parsed(path.read_text())["mcp_servers"]["B12"]["tools"] == {"memory_store": {"approval_mode": "auto"}}


def test_an_approval_for_all_tools_counts_for_memory_store_too(tmp_path):
    """Codex takes the entry of a tool before it, so nobody was asked any more."""
    path = _config(tmp_path, f'{ONE}default_tools_approval_mode = "prompt"\nenv = {{ MCP_EMBEDDING_MODEL = "an-old-one" }}\n')
    for _ in range(2):
        assert heal_embedding_model.heal_codex(str(path), MODEL, False)[0] in ("drift", "ok")
        assert _install("script", tmp_path, path)[0] == 0
        entry = _parsed(path.read_text())["mcp_servers"]["B12"]
        assert "tools" not in entry and entry["default_tools_approval_mode"] == "prompt" and entry["env"]["MCP_EMBEDDING_MODEL"] == MODEL


@pytest.mark.parametrize("model, result", [(MODEL, "ok"), ("an-old-one", "drift")])
def test_the_repair_of_the_model_reads_other_forms_but_does_not_write_them(model, result, tmp_path):
    path = _config(tmp_path, f'{ONE}env = {{ "MCP_EMBEDDING_MODEL" = "{model}" }}\ntools.memory_store.approval_mode = "prompt"\n')
    before = path.read_bytes()
    assert heal_embedding_model.heal_codex(str(path), MODEL, False)[0] == result and path.read_bytes() == before


def test_the_repair_of_the_model_writes_nothing_that_it_cannot_check(tmp_path, monkeypatch):
    """Python 3.9 of macOS has no reader for TOML. It wrote a second env below one that stood on one line."""
    monkeypatch.setattr(heal_embedding_model, "tomllib", None)
    path = _config(tmp_path, f'{ONE}env = {{ MCP_EMBEDDING_MODEL = "{MODEL}" }}\n')
    before = path.read_bytes()
    assert heal_embedding_model.heal_codex(str(path), MODEL, False)[0] == "drift" and path.read_bytes() == before
    assert '"$_HEAL_PYTHON" "$SCRIPT_DIR/scripts/heal_embedding_model.py"' in (ROOT / "install.sh").read_text()


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="nothing is write-protected for root")
def test_a_config_that_is_write_protected_stays(tmp_path):
    path = _config(tmp_path, ONE)
    path.chmod(0o444)
    result, out = _install("installer", tmp_path, path)
    assert result == 1 and "write-protected" in out and "Traceback" not in out and path.read_text() == ONE, out


@pytest.mark.parametrize("text, there", [(ONE, True), (f"\ufeff{ONE}", True), ('[mcp_servers]\nB12 = { command = "/old" }\n', True), (MINE, False), ("", False), ("[cli\n", False), ("# [mcp_servers.B12]\n", False)])
def test_the_check_at_the_end_reads_the_config_as_codex_does(text, there, tmp_path):
    path = _config(tmp_path, text)
    assert _script("registered", path).returncode == (0 if there else 1)
    out = _run(tmp_path, "verify_codex", first="b12_verify_codex_skill() { :; }")
    assert ("OK Verify: B12 MCP server configured in" in out) is there and ("WARN Verify: B12 is missing or switched off in" in out) is not there, out


def _random_config(rnd):
    """Pieces that are not of B12, with tables of B12 in between."""
    def other(n):
        return rnd.choice([
            f"[t{n}]\na = {n}\n", f"[t{n}]   # [mcp_servers.B12]\nb = '[mcp_servers.B12]'\n\n", f"[[skills.config]]\npath = '/w/{n}'\nenabled = false\n",
            f"[[hooks.PreToolUse]]\nmatcher = '{n}'\n\n[[hooks.PreToolUse.hooks]]\ncommand = 'x'\n", f"# note {n} \u2028 ğ\n", "\n", "\n\n", f"  [mcp_servers.s{n}]\n  command = 'x'\n",
            f"[mcp_servers.B12x{n}.env]\nA = '1'\n", f'[projects."/x/{n}.B12"]\nlist = [\n  "a",   # [b]\n  "]",\n]\n', f'[t{n}]\ntext = """\n# no comment\n\n[t{n}]\n"""\n'])

    name = rnd.choice(["B12", '"B12"', "'B12'"])
    b12 = [f"[mcp_servers.{name}]\n" + "".join(rnd.sample(['command = "/old"\n', 'args = [\n  "/old",\n]\n', "enabled = false\n", "\n", "startup_timeout_sec = 7\n",
                                                         "tool_timeout_sec = 1.5\n", 'cwd = "/w"\n', "# mine\n", 'x = "a\\tb ğ"\n'], rnd.randint(0, 9)))]
    b12 += rnd.sample([f'[mcp_servers.{name}.env]\nHF_HOME = "/hf"\n', f'[ mcp_servers . {name} . tools . memory_store ]\napproval_mode = "prompt"\n',
                       f'[mcp_servers.{name}.tools.memory_delete]\napproval_mode = "prompt"\noutput_token_limit = 5\n', f'[mcp_servers.{name}.tools."a b"]\n', f"[[mcp_servers.{name}.more]]\ny = 1\n"], rnd.randint(0, 5))
    outside, text = [], ""
    for n in range(rnd.randint(0, 8)):
        if b12 and rnd.random() < 0.5:
            if outside and outside[-1][0] in "#\n":   # a comment between two tables of B12 would be a part of them
                outside.append(f"[u{n}]\n")
                text += outside[-1]
            text += b12.pop(0)
        outside.append(other(n))
        text += outside[-1]
    if text and rnd.random() < 0.2:
        text = text.rstrip("\n")
    if rnd.random() < 0.3:
        text, outside = text.replace("\n", "\r\n"), [part.replace("\n", "\r\n") for part in outside]
    return rnd.choice(["", "", "\ufeff"]) + text, outside


def test_thousands_of_configs_keep_everything_but_b12(tmp_path):
    import codex_config
    rnd, path, changed = random.Random(12), _config(tmp_path, ""), 0
    for _ in range(4000):
        text, outside = _random_config(rnd)
        path.write_bytes(text.encode())
        try:
            wanted = _wanted(text)
        except tomllib.TOMLDecodeError:   # what was put together says something twice
            assert codex_config.main("register", str(path), sys.executable, SERVER) == 1 and path.read_bytes().decode() == text
            continue
        assert codex_config.main("register", str(path), sys.executable, SERVER) == (0 if wanted["mcp_servers"]["B12"]["enabled"] else 3), text
        new = path.read_bytes().decode()
        assert _parsed(new) == wanted, text
        at = 0
        for part in outside:
            part = part.strip("\r\n")
            at = new.index(part, at) + len(part)
        assert new.startswith("\ufeff") == text.startswith("\ufeff") and (new.count("\n") == new.count("\r\n") or "\r" not in text)
        codex_config.main("register", str(path), sys.executable, SERVER)
        assert path.read_bytes().decode() == new
        assert heal_embedding_model.heal_codex(str(path), MODEL, False)[0] in ("ok", "skip") and path.read_bytes().decode() == new
        changed += 1
    assert changed > 3000
