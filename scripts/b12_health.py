#!/usr/bin/env python3
"""
B12 Health Check CLI — standalone diagnostic tool for verifying B12 installation.

Checks hook files, Python modules, SQLite schema, embed daemon, launchd plists,
Claude setup consistency, and MCP server configuration.

Usage:
    python3 scripts/b12_health.py
    python3 scripts/b12_health.py --json
    python3 scripts/b12_health.py --fix
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
try:
    import tomllib
except ImportError:  # pragma: no cover - Python < 3.11
    tomllib = None
from pathlib import Path

try:
    from shared_patterns import process_executable_path
except ImportError:  # pragma: no cover - standalone partial install
    process_executable_path = None

# ── Constants ────────────────────────────────────────────────────────

VERSION = "11.89.0"  # keep in sync with package.json / plugin.json / B12_VERSION (see docs/releasing.md)

_HOME = Path.home()
_B12_DIR = Path(os.environ.get("B12_DATA_DIR", _HOME / ".B12"))
_HOOK_DIR = Path(os.environ.get("B12_HOOK_DIR", str(_B12_DIR / "hooks")))
_SCRIPT_DIR = _HOOK_DIR / "scripts"
_VENV_PATH = _HOME / ".local" / "b12-venv"

REQUIRED_HOOKS = [
    "memory-session-start.sh",
    "memory-session-end.sh",
    "memory-precompact.sh",
]

REQUIRED_PYTHON_MODULES = [
    "shared_patterns.py",
    "session_note.py",
    "embed_daemon.py",
    "prompt_recall.py",
    "write_time_merge.py",
]

REQUIRED_TABLES = ["memories", "memory_embeddings", "memory_fts"]

_UID = os.getuid() if hasattr(os, "getuid") else os.getpid()
SOCK_PATH = os.path.join(os.environ.get("B12_EMBED_RUNTIME_DIR", "/tmp"), f"b12-embed-{_UID}.sock")

CLAUDE_JSON_PATH = _HOME / ".claude.json"

# Platform-aware DB path
if sys.platform == "darwin":
    DB_PATH = _HOME / "Library" / "Application Support" / "mcp-memory" / "sqlite_vec.db"
elif sys.platform == "win32":
    DB_PATH = _HOME / "AppData" / "Local" / "mcp-memory" / "sqlite_vec.db"
else:
    DB_PATH = _HOME / ".local" / "share" / "mcp-memory" / "sqlite_vec.db"


# ── Result types ─────────────────────────────────────────────────────

class Status:
    OK = "OK"
    WARN = "WARN"
    FAIL = "FAIL"


class CheckResult:
    __slots__ = ("status", "label", "detail")

    def __init__(self, status: str, label: str, detail: str = ""):
        self.status = status
        self.label = label
        self.detail = detail

    def to_dict(self) -> dict:
        d = {"status": self.status, "label": self.label}
        if self.detail:
            d["detail"] = self.detail
        return d


# ── Color output helpers ─────────────────────────────────────────────

_COLORS = {
    Status.OK: "\033[0;32m",    # green
    Status.WARN: "\033[1;33m",  # yellow
    Status.FAIL: "\033[0;31m",  # red
    "reset": "\033[0m",
    "dim": "\033[2m",
    "bold": "\033[1m",
}


def _color(text: str, code: str) -> str:
    return f"{code}{text}{_COLORS['reset']}"


def _format_result(r: CheckResult, use_color: bool = True) -> str:
    tag = f"[{r.status}]"
    if use_color:
        tag = _color(tag.ljust(6), _COLORS.get(r.status, ""))
    else:
        tag = tag.ljust(6)
    line = f"{tag} {r.label}"
    if r.detail:
        detail_text = f"  {r.detail}" if use_color else f"  {r.detail}"
        if use_color:
            line += "\n" + _color(f"       {r.detail}", _COLORS["dim"])
        else:
            line += f" ({r.detail})"
    return line


# ── Individual checks ────────────────────────────────────────────────

def check_hook_directory(fix: bool = False) -> CheckResult:
    """Check that ~/.B12/hooks/ exists."""
    if _HOOK_DIR.is_dir():
        return CheckResult(Status.OK, "Hook directory exists")
    if fix:
        _HOOK_DIR.mkdir(parents=True, exist_ok=True)
        return CheckResult(Status.OK, "Hook directory created", str(_HOOK_DIR))
    return CheckResult(Status.FAIL, "Hook directory missing", str(_HOOK_DIR))


def check_hook_files() -> CheckResult:
    """Check required hook shell scripts are present."""
    found = []
    missing = []
    for name in REQUIRED_HOOKS:
        path = _HOOK_DIR / name
        if path.is_file():
            found.append(name)
        else:
            missing.append(name)
    total = len(REQUIRED_HOOKS)
    if not missing:
        return CheckResult(Status.OK, f"Hook files present ({total}/{total})")
    if found:
        return CheckResult(
            Status.WARN,
            f"Hook files partial ({len(found)}/{total})",
            f"Missing: {', '.join(missing)}",
        )
    return CheckResult(
        Status.FAIL,
        f"Hook files missing (0/{total})",
        f"Missing: {', '.join(missing)}",
    )


def check_python_modules() -> CheckResult:
    """Check required Python support modules are present."""
    found = []
    missing = []
    for name in REQUIRED_PYTHON_MODULES:
        path = _SCRIPT_DIR / name
        if path.is_file():
            found.append(name)
        else:
            missing.append(name)
    total = len(REQUIRED_PYTHON_MODULES)
    if not missing:
        return CheckResult(Status.OK, f"Python modules present ({total}/{total})")
    if found:
        return CheckResult(
            Status.WARN,
            f"Python modules partial ({len(found)}/{total})",
            f"Missing: {', '.join(missing)}",
        )
    return CheckResult(
        Status.FAIL,
        f"Python modules missing (0/{total})",
        f"Missing: {', '.join(missing)}",
    )


def check_sqlite_database() -> CheckResult:
    """Check SQLite database is accessible and has required tables."""
    if not DB_PATH.is_file():
        return CheckResult(Status.FAIL, "SQLite database not found", str(DB_PATH))
    try:
        conn = sqlite3.connect(str(DB_PATH), timeout=5)
        conn.execute("PRAGMA busy_timeout=5000")
        # Get all table names (including virtual tables)
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'virtual table')"
        ).fetchall()
        tables = {r[0] for r in rows}
        conn.close()
    except sqlite3.Error as e:
        return CheckResult(Status.FAIL, "SQLite database error", str(e))

    found = []
    missing = []
    for t in REQUIRED_TABLES:
        if t in tables:
            found.append(t)
        else:
            missing.append(t)

    if not missing:
        return CheckResult(Status.OK, "SQLite database accessible", f"Tables: {', '.join(found)}")
    if found:
        return CheckResult(
            Status.WARN,
            f"SQLite schema incomplete ({len(found)}/{len(REQUIRED_TABLES)} tables)",
            f"Missing: {', '.join(missing)}",
        )
    return CheckResult(
        Status.FAIL,
        "SQLite schema missing all required tables",
        f"Missing: {', '.join(missing)}",
    )


VECTOR_COVERAGE_MIN = 0.98
VECTOR_STALE_MAX = 50  # rows still without a vector an hour after they were written


def check_vector_coverage() -> CheckResult:
    """Warn when active memories lack a vector (reachable by FTS only).

    Every writer is supposed to store a vector, but a write during a daemon
    outage, or a path that never embedded, leaves the row out of semantic search
    without any error. This went unnoticed for months, so measure it directly."""
    if not DB_PATH.is_file():
        return CheckResult(Status.WARN, "Vector coverage: database not found")
    try:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=5)
        try:
            active = conn.execute(
                "SELECT COUNT(*) FROM memories WHERE deleted_at IS NULL"
            ).fetchone()[0]
            missing_sql = ("FROM memories WHERE deleted_at IS NULL "
                           "AND id NOT IN (SELECT rowid FROM memory_embeddings_rowids)")
            missing = conn.execute(f"SELECT COUNT(*) {missing_sql}").fetchone()[0]
            stale = conn.execute(
                f"SELECT COUNT(*) {missing_sql} AND created_at < ?", (time.time() - 3600,)
            ).fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error as e:
        return CheckResult(Status.WARN, "Vector coverage: could not measure", str(e))
    if not active:
        return CheckResult(Status.OK, "Vector coverage (no memories yet)")
    coverage = 1 - missing / active
    label = f"Vector coverage {coverage:.1%} ({active - missing}/{active}), {stale} waiting over 1h"
    # A percentage alone hides hundreds of rows in a large store, so the count of
    # rows the safety net should already have filled is checked too.
    if coverage >= VECTOR_COVERAGE_MIN and stale <= VECTOR_STALE_MAX:
        return CheckResult(Status.OK, label)
    return CheckResult(
        Status.WARN,
        label,
        f"{missing} active memories have no vector and are invisible to semantic search. "
        "Fill them with: ~/.local/b12-venv/bin/python3 ~/.B12/hooks/scripts/embedding_backfill.py",
    )


def _ask_embed_daemon(request: dict) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(3)
        sock.connect(SOCK_PATH)
        sock.sendall((json.dumps(request) + "\n").encode())
        with sock.makefile() as answer:
            return json.loads(answer.readline())


def check_embed_daemon() -> CheckResult:
    """Check if the embed daemon is alive and can answer what the prompt hook asks."""
    if not os.path.exists(SOCK_PATH):
        return CheckResult(Status.WARN, "Embed daemon not running", f"Socket not found: {SOCK_PATH}")
    try:
        data = _ask_embed_daemon({"op": "health"})
        if not data.get("ok"):
            return CheckResult(Status.WARN, "Embed daemon responded with error", str(data))
        recall = _ask_embed_daemon({"op": "prompt_recall", "prompt": "Where does SQLite keep the memories?", "db_path": str(DB_PATH)})
        if not recall.get("ok") and recall.get("error") != "model_not_loaded":
            return CheckResult(
                Status.WARN,
                "Embed daemon cannot answer the prompt hook, so no memories are shown with a prompt",
                str(recall.get("error")),
            )
        return CheckResult(
            Status.OK,
            "Embed daemon running",
            f"Uptime: {int(data.get('uptime', 0))}s, requests: {data.get('requests_served', 0)}",
        )
    except (json.JSONDecodeError, OSError) as e:
        return CheckResult(
            Status.WARN,
            "Embed daemon socket exists but not responsive",
            str(e),
        )


def _python_version(executable: str) -> str | None:
    """Read the on-disk interpreter version without importing B12 code."""
    if not executable or not os.path.exists(executable):
        return None
    try:
        result = subprocess.run(
            [executable, "-c", "import platform; print(platform.python_version())"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _venv_python_version() -> str | None:
    for candidate in (_VENV_PATH / "bin" / "python3", _VENV_PATH / "bin" / "python"):
        version = _python_version(str(candidate))
        if version:
            return version
    return None


def _daemon_pids() -> set[int]:
    """Discover live MCP/embed daemons from PID files plus process scan."""
    pids: set[int] = set()
    for path in (
        Path(os.path.splitext(os.environ.get("B12_MCP_DAEMON_SOCK", f"/tmp/b12-mcp-{_UID}.sock"))[0] + ".pid"),
        Path(os.path.join(os.environ.get("B12_EMBED_RUNTIME_DIR", "/tmp"), f"b12-embed-{_UID}.pid")),
    ):
        try:
            pids.add(int(path.read_text(encoding="utf-8").strip()))
        except (OSError, ValueError):
            pass
    try:
        result = subprocess.run(
            ["pgrep", "-u", str(_UID), "-f", "b12_mcp_daemon.py|embed_daemon.py"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if result.returncode in (0, 1):
            for raw in result.stdout.splitlines():
                try:
                    pids.add(int(raw.strip()))
                except ValueError:
                    pass
    except (OSError, subprocess.SubprocessError):
        pass
    return pids


def _process_command(pid: int) -> str:
    try:
        result = subprocess.run(
            ["ps", "-ww", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _process_executable(pid: int, command: str) -> str:
    """Resolve the binary backing a live PID, not merely its original argv[0].

    This distinction is the whole Homebrew failure signature: a venv argv path
    can remain stable while the mapped framework executable lives in a deleted
    versioned Cellar directory.
    """
    if process_executable_path is not None:
        try:
            executable = process_executable_path(pid)
            if executable:
                return executable
        except (OSError, ValueError):
            pass
    try:
        return shlex.split(command)[0]
    except (ValueError, IndexError):
        return command.split(maxsplit=1)[0] if command else ""


def _running_daemon_interpreters() -> list[dict]:
    """Return interpreter facts for each live long-running B12 daemon."""
    rows = []
    for pid in sorted(_daemon_pids()):
        command = _process_command(pid)
        if not command:
            continue
        if "b12_mcp_daemon.py" in command:
            name = "mcp"
            if sys.platform == "darwin":
                restart = f"launchctl kickstart -k gui/{_UID}/com.b12.mcp.daemon"
            else:
                restart = f"kill -TERM {pid}  # restart it with your process supervisor"
        elif "embed_daemon.py" in command:
            name = "embed"
            restart = f"kill -TERM {pid}  # hooks restart it on next embedding need"
        else:
            # Ignore a reused PID file that now belongs to another process.
            continue
        executable = _process_executable(pid, command)
        rows.append(
            {
                "name": name,
                "pid": pid,
                "executable": executable,
                "python_version": _python_version(executable),
                "restart": restart,
            }
        )
    return rows


def check_daemon_interpreters() -> CheckResult:
    """Warn when a live daemon is pinned to a deleted or old Python runtime."""
    venv_version = _venv_python_version()
    stale = []
    for row in _running_daemon_interpreters():
        executable = row["executable"]
        running_version = row.get("python_version")
        missing = not os.path.exists(executable)
        mismatch = bool(
            venv_version and running_version and running_version != venv_version
        )
        if not missing and not mismatch:
            continue
        reason = f"executable missing: {executable}" if missing else (
            f"running Python {running_version}, venv Python {venv_version}"
        )
        stale.append(
            f"{row['name']} PID {row['pid']}: {reason}; restart: {row['restart']}"
        )

    if stale:
        return CheckResult(
            Status.WARN,
            "Daemon interpreters: stale interpreter — restart needed",
            " | ".join(stale),
        )
    return CheckResult(Status.OK, "Daemon interpreters")


def check_launchd_plists() -> CheckResult:
    """Check launchd plist files point to correct B12 paths (macOS only)."""
    if sys.platform != "darwin":
        return CheckResult(Status.OK, "Launchd check skipped (not macOS)")

    launch_agents = _HOME / "Library" / "LaunchAgents"
    if not launch_agents.is_dir():
        return CheckResult(Status.WARN, "LaunchAgents directory not found")

    plist_files = sorted(launch_agents.glob("com.b12.*.plist"))
    if not plist_files:
        return CheckResult(Status.WARN, "No B12 launchd plists found")

    issues = []
    valid_count = 0
    for pf in plist_files:
        try:
            with open(pf, "rb") as f:
                plist = plistlib.load(f)
            # Check ProgramArguments for correct paths
            prog_args = plist.get("ProgramArguments", [])
            prog_str = " ".join(str(a) for a in prog_args)
            # Plists should reference ~/.B12/ paths, not old ~/.claude/ paths
            if "/.claude/" in prog_str:
                issues.append(f"{pf.name}: references old ~/.claude/ path")
            else:
                valid_count += 1
        except Exception as e:
            issues.append(f"{pf.name}: parse error ({e})")

    total = len(plist_files)
    if not issues:
        return CheckResult(Status.OK, f"Launchd plists configured ({total} plists)")
    return CheckResult(
        Status.WARN,
        f"Launchd plist issues ({valid_count}/{total} OK)",
        "; ".join(issues),
    )


def _launchctl(*args: str) -> str:
    try:
        result = subprocess.run(["launchctl", *args], capture_output=True, text=True,
                                timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout if result.returncode == 0 else ""


def check_launchd_jobs() -> CheckResult:
    """Report B12 launchd jobs that are not loaded or whose last run failed (macOS only).

    A wrong interpreter made the consolidation job fail every night for months,
    and a Homebrew Python upgrade got jobs killed by a launch constraint; launchd
    recorded both, but nothing read it. A KeepAlive job only needs to be running;
    a scheduled job needs a clean last exit. Jobs disabled with `launchctl
    disable` are listed, not flagged."""
    if sys.platform != "darwin":
        return CheckResult(Status.OK, "Launchd job check skipped (not macOS)")
    # README/docs/setup.md install the scheduled templates under their own file
    # names (launchd-*.plist); the label inside says whether a job is B12's.
    agents = _HOME / "Library" / "LaunchAgents"
    plists = sorted(set(agents.glob("com.b12.*.plist")) | set(agents.glob("launchd-*.plist")))
    disabled_out = _launchctl("print-disabled", f"gui/{_UID}")
    problems, disabled, healthy = [], [], 0
    for pf in plists:
        try:
            with open(pf, "rb") as f:
                spec = plistlib.load(f)
        except Exception as e:
            problems.append(f"{pf.name}: parse error ({e})")
            continue
        label = spec.get("Label") or pf.stem
        if not str(label).startswith("com.b12."):
            continue  # a launchd-*.plist from other software
        if re.search(rf'"{re.escape(label)}"\s*=>\s*(disabled|true)', disabled_out):
            disabled.append(label)
            continue
        out = _launchctl("print", f"gui/{_UID}/{label}")
        if not out:
            problems.append(f"{label}: not loaded")
            continue
        if spec.get("KeepAlive"):
            if not re.search(r"^\s*state = running", out, re.MULTILINE):
                problems.append(f"{label}: not running")
                continue
        else:
            reason = re.search(r"last exit reason = ([^\n]+)", out)
            code = re.search(r"last exit code = (-?\d+)", out)
            signal = re.search(r"last terminating signal = ([^\n]+)", out)
            if reason or signal or (code and code.group(1) != "0"):
                why = (reason or signal).group(1).strip() if (reason or signal) else f"exit code {code.group(1)}"
                problems.append(f"{label}: last run failed ({why})")
                continue
        healthy += 1
    if not (healthy or problems or disabled):
        return CheckResult(Status.OK, "No B12 launchd jobs installed")
    label = f"B12 launchd jobs: {healthy} healthy" + (f", {len(disabled)} disabled" if disabled else "")
    detail = "; ".join(problems + [f"{d}: disabled (launchctl enable gui/{_UID}/{d})" for d in disabled])
    if problems:
        return CheckResult(Status.WARN, label + f", {len(problems)} failing", detail)
    return CheckResult(Status.OK, label, detail)


def _is_b12_hook_command(cmd: str) -> bool:
    """A hook command is B12's if it points into a .B12 directory or runs a
    script whose name B12 deploys to ~/.B12/hooks/."""
    if ".B12/" in cmd:
        return True
    names = {p.name for p in _HOOK_DIR.iterdir() if p.is_file()} if _HOOK_DIR.is_dir() else set()
    return any(tok.strip("'\"").rsplit("/", 1)[-1] in names for tok in cmd.split())


def check_claude_setups() -> CheckResult:
    """Check all ~/.claude* setup directories have consistent hook paths."""
    setup_dirs = []
    for entry in _HOME.iterdir():
        if entry.is_dir() and entry.name.startswith(".claude"):
            settings = entry / "settings.json"
            if settings.is_file():
                setup_dirs.append(entry)

    if not setup_dirs:
        return CheckResult(Status.WARN, "No Claude setup directories found")

    consistent = []
    inconsistent = []
    expected_hook_prefix = str(_HOOK_DIR)
    # Also accept ~ notation
    expected_hook_prefix_tilde = "~/.B12/hooks/"

    for sd in sorted(setup_dirs):
        settings_path = sd / "settings.json"
        try:
            with open(settings_path) as f:
                settings = json.load(f)
        except (json.JSONDecodeError, OSError):
            inconsistent.append(f"{sd.name}: cannot read settings.json")
            continue

        hooks_config = settings.get("hooks", {})
        if not hooks_config:
            inconsistent.append(f"{sd.name}: no hooks configured")
            continue

        # Collect all command paths from hooks config
        commands = []
        for event_name, event_list in hooks_config.items():
            if not isinstance(event_list, list):
                continue
            for matcher_block in event_list:
                inner_hooks = matcher_block.get("hooks", [])
                for h in inner_hooks:
                    cmd = h.get("command", "")
                    if cmd:
                        commands.append(cmd)

        # Only B12's own hooks must live in ~/.B12/hooks/. Other tools' hooks in the
        # same settings.json are kept by install.sh and are not B12's to judge.
        commands = [c for c in commands if _is_b12_hook_command(c)]
        if not commands:
            inconsistent.append(f"{sd.name}: no B12 hook commands found")
            continue

        # Check all commands reference ~/.B12/hooks/
        bad_paths = []
        for cmd in commands:
            expanded = cmd.replace("~", str(_HOME))
            if not expanded.startswith(str(_HOOK_DIR)):
                bad_paths.append(cmd)

        if bad_paths:
            inconsistent.append(
                f"{sd.name}: {len(bad_paths)} hooks reference wrong path"
            )
        else:
            consistent.append(sd.name)

    total = len(setup_dirs)
    if not inconsistent:
        return CheckResult(
            Status.OK,
            f"Claude setups consistent ({total}/{total})",
        )
    detail = "; ".join(inconsistent)
    if consistent:
        return CheckResult(
            Status.WARN,
            f"Claude setups partially consistent ({len(consistent)}/{total})",
            detail,
        )
    return CheckResult(Status.FAIL, f"Claude setups inconsistent (0/{total})", detail)


def check_mcp_config() -> CheckResult:
    """Check MCP server config in ~/.claude.json has correct B12 path."""
    if not CLAUDE_JSON_PATH.is_file():
        return CheckResult(Status.WARN, "~/.claude.json not found")

    try:
        with open(CLAUDE_JSON_PATH) as f:
            config = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        return CheckResult(Status.FAIL, "Cannot parse ~/.claude.json", str(e))

    mcp_servers = config.get("mcpServers", {})
    if "B12" not in mcp_servers:
        return CheckResult(Status.FAIL, "MCP server 'B12' not configured in ~/.claude.json")

    b12_config = mcp_servers["B12"]
    command = b12_config.get("command", "")
    args = b12_config.get("args", [])

    issues = []

    # Check command points to venv python
    expected_venv_python = str(_VENV_PATH / "bin" / "python3")
    if sys.platform == "win32":
        expected_venv_python = str(_VENV_PATH / "Scripts" / "python.exe")

    if command != expected_venv_python:
        # Not necessarily wrong — just warn if venv python doesn't exist
        if not Path(command).is_file():
            issues.append(f"Python not found: {command}")

    # Check args point to b12_mcp_server.py
    if args:
        server_path = args[0]
        if not Path(server_path).is_file():
            issues.append(f"MCP server script not found: {server_path}")
        expected_server = str(_SCRIPT_DIR / "b12_mcp_server.py")
        if server_path != expected_server:
            # Warn but don't fail — path might be valid but different
            if not Path(server_path).is_file():
                issues.append(f"Expected server at: {expected_server}")
    else:
        issues.append("No args specified (missing server script path)")

    if not issues:
        return CheckResult(Status.OK, "MCP server configured")
    # FAIL if the python binary or server script doesn't exist; WARN otherwise
    severity = Status.FAIL if any("not found" in i for i in issues) else Status.WARN
    return CheckResult(severity, "MCP server config issues", "; ".join(issues))


# ── Host-side MCP plugin-load probe ──────────────────────────────────


# Per-host probe table:
#   name           — display name shown in the probe table
#   config_path    — absolute path to the host's MCP config file
#   detect_b12     — callable(config_dict, raw_text) → bool ("is B12 registered")
#   plugin_paths   — list of extra files (JS, Py) to verify exist+load on disk
_PluginCheck = tuple[str, callable, bool]


def _detect_b12_json(cfg: dict, _raw: str) -> bool:
    """Generic JSON config: look for B12 under common mcpServers shapes."""
    if not isinstance(cfg, dict):
        return False
    for key in ("mcpServers", "mcp_servers", "mcp"):
        v = cfg.get(key)
        if isinstance(v, dict) and "B12" in v:
            return True
    return False


def _detect_b12_opencode(cfg: dict, _raw: str) -> bool:
    if not isinstance(cfg, dict):
        return False
    # OpenCode uses a top-level "mcp" map keyed by server name.
    mcp = cfg.get("mcp")
    if isinstance(mcp, dict) and "B12" in mcp:
        return True
    return False


def _detect_b12_toml(_cfg: dict, raw: str) -> bool:
    return _b12_toml_entry(raw) is not None


def _b12_json_entry(cfg: dict) -> dict | None:
    if not isinstance(cfg, dict):
        return None
    for key in ("mcpServers", "mcp_servers", "mcp"):
        section = cfg.get(key)
        if isinstance(section, dict) and isinstance(section.get("B12"), dict):
            return section["B12"]
    return None


def _b12_toml_entry(raw: str) -> dict | None:
    if tomllib is not None:
        try:
            cfg = tomllib.loads(raw)
            section = cfg.get("mcp_servers") or cfg.get("mcpServers") or {}
            entry = section.get("B12") if isinstance(section, dict) else None
            return entry if isinstance(entry, dict) else None
        except Exception:
            pass
    # Python before 3.11 has no parser, and a damaged file cannot be parsed.
    if "[mcp_servers.B12]" not in raw and '[mcp_servers."B12"]' not in raw:
        return None
    entry: dict = {}
    in_b12 = False
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_b12 = stripped in ("[mcp_servers.B12]", '[mcp_servers."B12"]')
            continue
        if not in_b12 or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        key = key.strip()
        value = value.strip()
        if key == "command":
            entry["command"] = value.strip('"')
        elif key == "enabled":
            entry["enabled"] = value != "false"
        elif key == "args":
            try:
                entry["args"] = json.loads(value)
            except json.JSONDecodeError:
                entry["args"] = []
    return entry


def _probe_registered_server_config(name: str, cfg: dict, raw: str) -> tuple[bool, str]:
    entry = _b12_toml_entry(raw) if name in ("codex", "grok") else _b12_json_entry(cfg)
    if not entry:
        return False, "B12 config entry missing"
    if entry.get("enabled") is False:
        return False, "the B12 server is switched off in the config (enabled = false)"
    command = entry.get("command")
    args = entry.get("args", [])
    if isinstance(args, str):
        args = [args]
    if not isinstance(args, list):
        args = []

    if isinstance(command, str) and command:
        command_path = Path(os.path.expanduser(command))
        if (os.sep in command or command.startswith(".")) and not command_path.is_file():
            return False, f"configured command missing: {command}"
        if os.sep not in command and shutil.which(command) is None:
            return False, f"configured command not found on PATH: {command}"
    else:
        return False, "configured command missing"

    script_arg = next((str(arg) for arg in args if str(arg).endswith("b12_mcp_server.py")), "")
    if not script_arg:
        return False, "configured server script arg missing"
    script_path = Path(os.path.expanduser(script_arg))
    if not script_path.is_file():
        return False, f"configured server missing: {script_path}"
    return True, f"server: {script_path}"


def _load_json_safe(path: Path) -> tuple[dict | None, str, str | None]:
    """Read a JSON file. Returns (parsed | None, raw_text, error | None)."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as e:
        return None, "", f"read failed: {e}"
    try:
        return json.loads(raw), raw, None
    except json.JSONDecodeError as e:
        return None, raw, f"json parse error: {e}"


def _opencode_plugin_loadable(opencode_dir: Path) -> tuple[bool, str]:
    """For OpenCode, the B12 plugin lives in plugins/b12 (bundled).

    Returns (loadable, detail). "Loadable" here means the file OpenCode picks
    exists and is non-empty: the one that "main" in package.json names, or
    index.js. We can't actually `import` it without bun; file presence + size
    is the strongest signal a non-bun probe gets.
    """
    plugin_dir = opencode_dir / "plugins" / "b12"
    if not plugin_dir.is_dir():
        return False, f"plugin dir missing: {plugin_dir}"
    main = None
    if (plugin_dir / "package.json").is_file():
        package, _, error = _load_json_safe(plugin_dir / "package.json")
        if error or not isinstance(package, dict):
            return False, f"plugin package.json unreadable: {error or 'not an object'}"
        main = package.get("main")
    js_path = plugin_dir / (main if isinstance(main, str) and main.strip() else "index.js").strip()
    if not js_path.is_file():
        return False, f"plugin js missing: {js_path}; rerun ./install.sh --opencode"
    try:
        size = js_path.stat().st_size
    except OSError as e:
        return False, f"stat failed: {e}"
    if size == 0:
        return False, "plugin js is empty (build may have failed)"
    return True, f"{js_path.name} {size} bytes"


def _grok_plugin_loadable(grok_dir: Path, raw: str) -> tuple[bool, str]:
    """Grok finds a plugin in ~/.grok/plugins, but loads it only when [plugins].enabled names it."""
    hooks_file = grok_dir / "plugins" / "b12" / "hooks" / "hooks.json"
    if not hooks_file.is_file():
        return False, "B12 plugin missing, nothing is captured; run ./install.sh --grok"
    launcher = _SCRIPT_DIR / "run_detached.py"
    if "run_detached.py" not in hooks_file.read_text(encoding="utf-8") or not launcher.is_file():
        return False, "B12 plugin is of another version than the hooks; run ./install.sh --grok"
    try:
        from grok_config import loads, plugin_state, registered
    except ImportError:   # Python before 3.11, which has no parser for the config, cannot tell
        return True, f"plugin installed: {hooks_file.parent.parent}"
    try:
        config = loads(raw)
        if not registered(config):
            return False, "the B12 server is switched off; run: grok mcp enable B12"
        state = plugin_state(config, grok_dir / "plugins" / "b12")
    except (ValueError, AttributeError, TypeError) as e:
        return False, f"config.toml unreadable: {e}"
    if state == "off":
        return False, "B12 plugin is switched off ([plugins] disabled), nothing is captured; remove it there, or press Space on b12 under /plugins in Grok"
    if state == "missing":
        return False, "B12 plugin is not switched on ([plugins] enabled), nothing is captured; run ./install.sh --grok"
    return True, f"plugin installed: {hooks_file.parent.parent}"


def _antigravity_plugin_loadable() -> tuple[bool, str]:
    """Verify the staged Antigravity plugin is installed, not just its MCP entry."""
    stage_dir = _HOME / ".B12" / "antigravity-plugin" / "b12"
    required = ("plugin.json", "hooks.json")
    missing = [name for name in required if not (stage_dir / name).is_file()]
    if missing:
        return False, f"plugin structure incomplete: missing {', '.join(missing)}"

    agy = shutil.which("agy")
    if agy is None:
        return False, "agy command not found on PATH"
    # agy 1.5 prints text unless given --json, and its JSON is a list of plugins;
    # older releases printed {"imports": [...]} by default.
    payload, error = None, ""
    for args in (["--json"], []):
        try:
            result = subprocess.run([agy, "plugin", "list", *args], capture_output=True,
                                    text=True, timeout=5, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"agy plugin list failed: {exc}"
        if result.returncode != 0:
            error = f"agy plugin list exited {result.returncode}"
            continue
        try:
            payload = json.loads(result.stdout)
            break
        except json.JSONDecodeError as exc:
            error = f"agy plugin list returned invalid JSON: {exc}"
    if payload is None:
        return False, error
    items = payload if isinstance(payload, list) else (
        payload.get("imports", []) if isinstance(payload, dict) else [])
    items = [item for item in items if isinstance(item, dict)]
    if not any(item.get("name") == "b12" for item in items):
        return False, "B12 Antigravity plugin is not listed as installed"
    extra = [item.get("name") for item in items if item.get("name") != "b12"
             and item.get("enabled", True)
             and ("B12" in (item.get("mcpServers") or [])
                  or "b12-memory" in (item.get("hooks") or []))]
    if extra:
        return False, (f"B12 is also enabled as {', '.join(map(str, extra))}, so its hooks and MCP "
                       f"server load twice; remove the extra directory from ~/.gemini/config/plugins/")
    b12_item = next((item for item in items if item.get("name") == "b12"), {})
    if b12_item.get("enabled", True) and "B12" in (b12_item.get("mcpServers") or []):
        return False, ("b12 plugin also defines mcpServers.B12 while ~/.gemini/config/mcp_config.json "
                       "registers B12, causing duplicate B12 and b12_B12 servers; rerun ./install.sh --antigravity")
    return True, f"plugin installed: {stage_dir}"


def check_mcp_hosts() -> CheckResult:
    """Probe each known MCP host for B12 registration + plugin loadability.

    Builds a per-host table:
        host | registered | plugin loadable | last load error

    Returned as a single CheckResult whose `detail` carries the table.
    Status:
      OK   — every host directory present has B12 registered.
      WARN — at least one detected host directory is missing B12.
      FAIL — a B12-registered host references a plugin/server that
             doesn't exist on disk.
    """
    server_path = _SCRIPT_DIR / "b12_mcp_server.py"
    server_exists = server_path.is_file()

    hosts = [
        ("claude",       _HOME / ".claude.json",                             _detect_b12_json),
        ("codex",        _HOME / ".codex" / "config.toml",                   _detect_b12_toml),
        ("antigravity",  _HOME / ".gemini" / "config" / "mcp_config.json",   _detect_b12_json),
        ("gemini",       _HOME / ".gemini" / "settings.json",                _detect_b12_json),
        ("kimi",         _HOME / ".kimi" / "mcp.json",                       _detect_b12_json),
        ("cursor",       _HOME / ".cursor" / "mcp.json",                     _detect_b12_json),
        ("windsurf",     _HOME / ".codeium" / "windsurf" / "mcp_config.json", _detect_b12_json),
        ("opencode",     _HOME / ".config" / "opencode" / "opencode.json", _detect_b12_opencode),
        ("grok",         _HOME / ".grok" / "config.toml",                    _detect_b12_toml),
    ]

    rows: list[tuple[str, str, str, str]] = []
    any_warn = False
    any_fail = False

    for name, cfg_path, detect in hosts:
        # Detect "host present at all". For most hosts a parent-dir
        # check is correct, but ~/.claude.json's parent is $HOME which
        # always exists — that would surface Claude as "installed,
        # config missing" on every machine. Treat Claude as present
        # only when the config file itself exists.
        if name == "claude":
            if not cfg_path.is_file():
                continue
        elif name == "gemini":
            # ~/.gemini is shared with Antigravity. Do not infer that the
            # legacy Gemini CLI is installed from Antigravity's directory.
            if not cfg_path.is_file() and shutil.which("gemini") is None:
                continue
        elif name == "antigravity":
            if not cfg_path.is_file() and shutil.which("agy") is None:
                continue
        else:
            parent = cfg_path.parent
            if not parent.is_dir():
                continue  # Not installed; nothing to probe.

        registered = "no"
        plugin_loadable = "n/a"
        last_error = ""

        if not cfg_path.is_file():
            rows.append((name, "no", "n/a", "config file missing"))
            any_warn = True
            continue

        try:
            if name in ("codex", "grok"):
                raw = cfg_path.read_text(encoding="utf-8-sig")   # with or without a byte order mark
                cfg = {}
                is_registered = detect(cfg, raw)
            else:
                cfg, raw, parse_err = _load_json_safe(cfg_path)
                if cfg is None:
                    rows.append((name, "?", "n/a", parse_err or "parse failed"))
                    any_warn = True
                    continue
                is_registered = detect(cfg, raw)
        except OSError as e:
            rows.append((name, "?", "n/a", f"read failed: {e}"))
            any_warn = True
            continue

        registered = "yes" if is_registered else "no"
        if not is_registered:
            any_warn = True

        # Plugin/server loadability check
        if name == "antigravity":
            server_ok, server_detail = _probe_registered_server_config(name, cfg, raw)
            plugin_ok, plugin_detail = _antigravity_plugin_loadable()
            loadable = server_ok and plugin_ok
            plugin_loadable = "yes" if loadable else "no"
            if not server_ok:
                last_error = server_detail
            elif not plugin_ok:
                last_error = plugin_detail
            if registered == "yes" and not loadable:
                any_fail = True
        elif name == "opencode":
            loadable, detail = _opencode_plugin_loadable(cfg_path.parent)
            plugin_loadable = "yes" if loadable else "no"
            if registered == "yes" and not loadable:
                any_fail = True
                last_error = detail
            elif not loadable:
                last_error = detail
        elif name == "grok":
            loadable, detail = _probe_registered_server_config(name, cfg, raw)
            if loadable:
                loadable, detail = _grok_plugin_loadable(cfg_path.parent, raw)
            plugin_loadable = "yes" if loadable else "no"
            if registered == "yes" and not loadable:
                any_fail = True
                last_error = detail
        else:
            loadable, detail = _probe_registered_server_config(name, cfg, raw)
            if loadable:
                plugin_loadable = "yes"
            else:
                plugin_loadable = "no"
                if registered == "yes":
                    any_fail = True
                    last_error = detail
                elif not server_exists:
                    last_error = f"server missing: {server_path}"

        rows.append((name, registered, plugin_loadable, last_error))

    if not rows:
        return CheckResult(Status.WARN, "MCP hosts: no host directories detected")

    # Build table for detail.
    widths = (
        max(len("host"), max(len(r[0]) for r in rows)),
        max(len("registered"), max(len(r[1]) for r in rows)),
        max(len("plugin loadable"), max(len(r[2]) for r in rows)),
        max(len("last load error"), max(len(r[3]) for r in rows)),
    )
    sep = "  "
    header = sep.join((
        "host".ljust(widths[0]),
        "registered".ljust(widths[1]),
        "plugin loadable".ljust(widths[2]),
        "last load error".ljust(widths[3]),
    ))
    lines = [header, sep.join("-" * w for w in widths)]
    for r in rows:
        lines.append(sep.join((
            r[0].ljust(widths[0]),
            r[1].ljust(widths[1]),
            r[2].ljust(widths[2]),
            r[3].ljust(widths[3]),
        )))

    detail = "\n" + "\n".join(lines)

    if any_fail:
        return CheckResult(Status.FAIL, "MCP hosts: at least one registered host cannot load plugin", detail)
    if any_warn:
        return CheckResult(Status.WARN, "MCP hosts: at least one detected host missing B12", detail)
    return CheckResult(Status.OK, f"MCP hosts: {len(rows)}/{len(rows)} healthy", detail)


# ── Auto-fix helpers ─────────────────────────────────────────────────

def _apply_fixes() -> list[str]:
    """Apply safe auto-fixes. Returns list of actions taken."""
    actions = []

    # Create missing directories
    for d in [_B12_DIR, _HOOK_DIR, _SCRIPT_DIR]:
        if not d.is_dir():
            d.mkdir(parents=True, exist_ok=True)
            actions.append(f"Created directory: {d}")

    # Create memory-logs directory
    log_dir = _B12_DIR / "memory-logs"
    if not log_dir.is_dir():
        log_dir.mkdir(parents=True, exist_ok=True)
        actions.append(f"Created directory: {log_dir}")

    return actions


# ── Main runner ──────────────────────────────────────────────────────

def write_snapshot(path: Path, min_interval: int = 0) -> bool:
    """Write the checks that catch silent failures to a small JSON file that
    SessionStart reads, so problems show up without anyone running this tool.
    Skipped while the snapshot is younger than `min_interval` seconds."""
    try:
        if min_interval and time.time() - path.stat().st_mtime < min_interval:
            return False
    except OSError:
        pass
    issues = []
    for check in (check_vector_coverage, check_launchd_jobs):
        try:
            r = check()
        except Exception as e:  # a crashing check is itself an issue
            r = CheckResult(Status.WARN, f"{check.__name__} crashed", str(e))
        if r.status != Status.OK:
            issues.append(r.label + (f": {r.detail}" if r.detail else ""))
    path.parent.mkdir(parents=True, exist_ok=True)
    # A private temp file per writer: two sessions can start writers at once.
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump({"ts": int(time.time()), "issues": issues}, f)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return True


def run_health_check(fix: bool = False) -> list[CheckResult]:
    """Run all health checks and return results."""
    fix_actions = []
    if fix:
        fix_actions = _apply_fixes()

    results = [
        check_hook_directory(fix=fix),
        check_hook_files(),
        check_python_modules(),
        check_sqlite_database(),
        check_vector_coverage(),
        check_embed_daemon(),
        check_daemon_interpreters(),
        check_launchd_plists(),
        check_launchd_jobs(),
        check_claude_setups(),
        check_mcp_config(),
        check_mcp_hosts(),
    ]

    return results, fix_actions


def main():
    parser = argparse.ArgumentParser(
        description="B12 Health Check — verify B12 installation integrity",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Output results as JSON",
    )
    parser.add_argument(
        "--fix",
        action="store_true",
        help="Attempt auto-fixes for common issues (e.g., create missing dirs)",
    )
    parser.add_argument("--snapshot", metavar="PATH",
                        help="Write the silent-failure checks to PATH as JSON (for SessionStart)")
    parser.add_argument("--if-due", type=int, default=0, metavar="SECONDS",
                        help="With --snapshot: skip if PATH is younger than SECONDS")
    args = parser.parse_args()

    if args.snapshot:
        write_snapshot(Path(args.snapshot).expanduser(), args.if_due)
        return

    results, fix_actions = run_health_check(fix=args.fix)

    # Count statuses
    counts = {Status.OK: 0, Status.WARN: 0, Status.FAIL: 0}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1

    if args.json_output:
        output = {
            "version": VERSION,
            "checks": [r.to_dict() for r in results],
            "summary": counts,
        }
        if fix_actions:
            output["fixes_applied"] = fix_actions
        print(json.dumps(output, indent=2))
    else:
        # Header
        use_color = sys.stdout.isatty()
        header = f"B12 Health Check v{VERSION}"
        if use_color:
            header = _color(header, _COLORS["bold"])
        print(header)
        print("\u2500" * 35)

        # Results
        for r in results:
            print(_format_result(r, use_color=use_color))

        # Fix actions
        if fix_actions:
            print()
            fix_header = "Fixes applied:"
            if use_color:
                fix_header = _color(fix_header, _COLORS["bold"])
            print(fix_header)
            for a in fix_actions:
                prefix = _color("  +", _COLORS[Status.OK]) if use_color else "  +"
                print(f"{prefix} {a}")

        # Summary line
        print("\u2500" * 35)
        parts = []
        if counts[Status.OK]:
            s = f"{counts[Status.OK]} OK"
            parts.append(_color(s, _COLORS[Status.OK]) if use_color else s)
        if counts[Status.WARN]:
            s = f"{counts[Status.WARN]} WARN"
            parts.append(_color(s, _COLORS[Status.WARN]) if use_color else s)
        if counts[Status.FAIL]:
            s = f"{counts[Status.FAIL]} FAIL"
            parts.append(_color(s, _COLORS[Status.FAIL]) if use_color else s)
        print(f"Result: {', '.join(parts)}")

    # Exit code
    if counts[Status.FAIL] > 0:
        sys.exit(2)
    elif counts[Status.WARN] > 0:
        sys.exit(1)
    else:
        sys.exit(0)


if __name__ == "__main__":
    main()
