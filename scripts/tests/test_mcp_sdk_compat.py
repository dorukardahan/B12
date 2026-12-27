"""Real startup coverage for every supported MCP SDK major.

CI installs this suite once with the latest supported v1 release and once with
v2. The tests exercise both B12 entry paths: direct stdio and the shared Unix
socket daemon used by the thin stdio proxy.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
from contextlib import contextmanager
from importlib.metadata import version as installed_version
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"

_INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "b12-sdk-compat-test", "version": "1.0"},
    },
}
_INITIALIZED = {
    "jsonrpc": "2.0",
    "method": "notifications/initialized",
}


@pytest.fixture(autouse=True)
def _short_runtime(monkeypatch):
    """A socket path may have 104 bytes on macOS, less than a pytest folder takes."""
    runtime = tempfile.mkdtemp(prefix="b12s-", dir="/tmp" if os.path.isdir("/tmp") else None)
    monkeypatch.setenv("B12_TEST_RUNTIME", runtime)
    yield
    shutil.rmtree(runtime, ignore_errors=True)


def _compat_env(tmp_path: Path) -> dict[str, str]:
    runtime = Path(os.environ["B12_TEST_RUNTIME"])
    data = tmp_path / "data"
    home = tmp_path / "home"
    data.mkdir()
    home.mkdir()
    return {
        **os.environ,
        "HOME": str(home),
        "B12_DATA_DIR": str(data),
        "B12_EMBED_RUNTIME_DIR": str(runtime),
        "B12_MCP_DAEMON_SOCK": str(runtime / "b12-mcp-test.sock"),
        "B12_MCP_FORCE_STDIO": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _assert_initialize_response(payload: dict) -> None:
    assert payload["jsonrpc"] == "2.0"
    assert payload["id"] == 1
    assert "error" not in payload
    assert payload["result"]["serverInfo"]["name"] == "B12"


def test_compat_env_isolates_home(tmp_path: Path) -> None:
    env = _compat_env(tmp_path)

    assert env["HOME"] == str(tmp_path / "home")
    assert Path(env["HOME"]).is_dir()


def test_manifest_accepts_installed_mcp_sdk() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    requirement = next(
        Requirement(item) for item in project["dependencies"] if Requirement(item).name == "mcp"
    )
    installed = Version(installed_version("mcp"))
    assert installed in requirement.specifier, (
        f"installed MCP SDK {installed} is outside the published requirement "
        f"{requirement.specifier}"
    )


def test_installer_mcp_bounds_match_manifest() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    requirement = next(
        Requirement(item) for item in project["dependencies"] if Requirement(item).name == "mcp"
    )
    installer = (ROOT / "install.sh").read_text(encoding="utf-8")
    installer_requirements = [
        Requirement(item)
        for item in re.findall(r'["\'](mcp(?=[<>=!~])[^"\']+)["\']', installer)
    ]

    assert installer_requirements, "installer does not declare an MCP SDK requirement"
    assert all(item.specifier == requirement.specifier for item in installer_requirements), (
        f"installer requirements {installer_requirements} do not match "
        f"the package requirement {requirement}"
    )


def test_real_stdio_server_initializes_with_installed_mcp_sdk(tmp_path: Path) -> None:
    env = _compat_env(tmp_path)
    wire = "\n".join((json.dumps(_INITIALIZE), json.dumps(_INITIALIZED), ""))
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "b12_mcp_server.py")],
        input=wire,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    responses = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
    assert len(responses) == 1, (responses, result.stderr)
    _assert_initialize_response(responses[0])


@contextmanager
def _daemon(env: dict[str, str]):
    """The real shared daemon; ends with the block."""
    socket_path = Path(env["B12_MCP_DAEMON_SOCK"])
    socket_path.unlink(missing_ok=True)
    proc = subprocess.Popen([sys.executable, str(SCRIPTS / "b12_mcp_daemon.py")], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and not socket_path.exists():
            assert proc.poll() is None, f"daemon exited before binding its socket (rc={proc.returncode}): {proc.communicate()}"
            time.sleep(0.02)
        assert socket_path.exists(), "daemon did not bind its socket"
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def test_real_shared_daemon_initializes_with_installed_mcp_sdk(tmp_path: Path) -> None:
    env = _compat_env(tmp_path)
    with _daemon(env), socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(10)
        client.connect(env["B12_MCP_DAEMON_SOCK"])
        client.sendall((json.dumps(_INITIALIZE) + "\n").encode())
        response = b""
        while b"\n" not in response:
            chunk = client.recv(65536)
            assert chunk, "daemon closed the connection before initialize response"
            response += chunk
        _assert_initialize_response(json.loads(response.splitlines()[0]))


def test_long_request_passes_the_proxy_and_the_daemon(tmp_path: Path) -> None:
    env = {**_compat_env(tmp_path), "B12_MCP_FORCE_STDIO": ""}
    call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "no_such_tool", "arguments": {"text": "x" * 1_000_000}}}
    ping = {"jsonrpc": "2.0", "id": 3, "method": "tools/list"}
    with _daemon(env):
        proxy = subprocess.Popen([sys.executable, str(SCRIPTS / "b12_mcp_server.py")], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            answers = []
            for messages in ((_INITIALIZE,), (_INITIALIZED, call), (ping,)):
                try:
                    proxy.stdin.write("".join(json.dumps(m) + "\n" for m in messages))
                    proxy.stdin.flush()
                except BrokenPipeError:
                    pass
                line = proxy.stdout.readline()
                assert line, f"the proxy ended after {answers}"
                answers.append(json.loads(line)["id"])
            assert answers == [1, 2, 3]
        finally:
            proxy.kill()
            proxy.communicate()


@pytest.mark.parametrize("mode, version", [("auto", "2026-07-28"), ("legacy", "2025-11-25")])
def test_a_client_of_either_protocol_uses_the_tools(mode: str, version: str, tmp_path: Path) -> None:
    """The client of SDK v2 asks `server/discover` first, as Claude Code does, and v2 answers in the new protocol.

    Alone, through the shared daemon, and after the daemon was killed: the proxy connects again.
    """
    client = pytest.importorskip("mcp.client.client", reason="the client for both protocols comes with SDK v2")
    from mcp.client.stdio import StdioServerParameters, stdio_client

    env = _compat_env(tmp_path)
    server = StdioServerParameters(command=sys.executable, args=[str(SCRIPTS / "b12_mcp_server.py")], env=env)
    through_the_daemon = server.model_copy(update={"env": {**env, "B12_MCP_FORCE_STDIO": ""}})

    async def store_and_find(c, word: str) -> None:
        tools = {t.name for t in (await c.list_tools()).tools}
        assert c.protocol_version == version and {"memory_store", "memory_search", "memory_update"} <= tools
        stored = await c.call_tool("memory_store", {"content": f"We decided to keep the {word} on the new disk, because the old one is full.", "metadata": {"tags": ["proj:demo"]}})
        found = await c.call_tool("memory_search", {"query": word})
        assert not stored.is_error and word in found.content[0].text
        assert (await c.call_tool("memory_search", {"query": word, "limit": "many"})).is_error

    async def talk() -> None:
        async with client.Client(stdio_client(server), mode=mode) as c:
            await store_and_find(c, "backup")
        with _daemon(env) as first:
            async with client.Client(stdio_client(through_the_daemon), mode=mode) as c:
                await store_and_find(c, "archive")
                first.kill()
                first.wait()
                with _daemon(env):
                    await store_and_find(c, "journal")

    asyncio.run(asyncio.wait_for(talk(), 60))
