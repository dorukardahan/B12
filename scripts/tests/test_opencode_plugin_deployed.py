"""The OpenCode plugin as the installer lays it out, loaded the way OpenCode loads it, with a store of the real schema.

It never worked before: package.json beside index.js named a file that was not there, and the SQLite module was a
native one that nobody installed. The unit tests of the plugin replaced that module, so they saw neither.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_installer_leaves_links import ROOT, _run

sys.path.insert(0, str(ROOT / "scripts"))
import b12_health  # noqa: E402
import b12_mcp_server as server  # noqa: E402

PLUGIN = Path(".config/opencode/plugins/b12")
DECISION = "After the second test run we decided to keep the queue in SQLite, because one machine needs no broker."
DRIVER = """
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { pathToFileURL } from "node:url"
const [dir, reply] = process.argv.slice(2)
const { main } = JSON.parse(readFileSync(join(dir, "package.json"), "utf-8"))   // OpenCode: packages/opencode/src/plugin/shared.ts
const module = await import(pathToFileURL(join(dir, main)).href)
const messages = [{ info: { role: "assistant", id: "msg_2" }, parts: [{ type: "text", text: reply }] }]
const hooks = await module.default({ client: { session: { messages: async () => ({ data: messages }), get: async () => ({ data: {} }) } }, directory: "/work/demo" })
const system = ["You are a coding agent."]
await hooks["experimental.chat.system.transform"]({ sessionID: "ses_1" }, { system })
const parts = [{ id: "prt_1", messageID: "msg_1", type: "text", text: "When does the backup run?" }]
await hooks["chat.message"]({ sessionID: "ses_1" }, { message: { role: "user" }, parts })
await hooks.event({ event: { type: "session.idle", properties: { sessionID: "ses_1" } } })
await hooks.dispose()
console.log(JSON.stringify({ system, parts, exports: Object.values(module).map((value) => typeof value) }))
"""


def _has_sqlite(runtime: str) -> bool:
    module = "bun:sqlite" if runtime == "bun" else "node:sqlite"
    return shutil.which(runtime) is not None and subprocess.run([runtime, "-e", f"require('{module}')"], capture_output=True).returncode == 0


def _deploy(home: Path) -> Path:
    out = _run(home, "deploy_opencode_plugin")
    assert "OK B12 OpenCode plugin deployed" in out, out
    return home / PLUGIN


def _store(home: Path) -> Path:
    path = home / os.path.relpath(server.DB_PATH, Path.home())
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as db:
        db.row_factory = sqlite3.Row
        try:   # OpenCode's SQLite cannot load the module of this table, so the plugin has to get by with it in the store
            import sqlite_vec
            db.enable_load_extension(True)
            sqlite_vec.load(db)
        except (ImportError, AttributeError):
            pass
        server._ensure_schema(db)
        db.execute("INSERT INTO memories (content, content_hash, tags, memory_type, created_at) VALUES ('The backup of this shop runs at night.', 'h1', 'proj:demo', 'decision', 1e9)")
    return path


@pytest.mark.parametrize("runtime", ["bun", "node"])
def test_the_deployed_plugin_reads_and_stores(runtime, tmp_path):
    if not _has_sqlite(runtime):
        pytest.skip(f"no {runtime} with SQLite")
    folder, store, base = _deploy(tmp_path), _store(tmp_path), tmp_path / ".B12"
    (tmp_path / "driver.mjs").write_text(DRIVER)
    env = {"HOME": str(tmp_path), "PATH": os.pathsep.join([os.path.dirname(sys.executable), os.environ["PATH"]]), "B12_DATA_DIR": str(base),
           "B12_HOOK_DIR": str(ROOT / "hooks"), "B12_DISABLE_DAEMON": "1", "B12_EMBED_RUNTIME_DIR": str(tmp_path / "run")}
    r = subprocess.run([runtime, str(tmp_path / "driver.mjs"), str(folder), f"The tests are green. {DECISION} It is fast."],
                       env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    log = base / "memory-logs" / "memory-errors.log"
    assert not log.exists(), log.read_text()
    out = json.loads(r.stdout)
    assert out["exports"] and set(out["exports"]) == {"function"}   # OpenCode refuses a plugin that exports anything else
    [system] = out["system"]   # one message: some model servers refuse a second one
    assert system.startswith("You are a coding agent.") and "- 2001-09-09 [decision] The backup of this shop runs at night." in system
    assert [p["id"][:3] for p in out["parts"]] == ["prt", "prt"] and "The backup of this shop runs at night." in out["parts"][1]["text"]
    with sqlite3.connect(store) as db:
        assert db.execute("SELECT content, tags LIKE 'proj:demo,%' FROM memories WHERE id > 1").fetchall() == [(f"[decision] {DECISION}", 1)]
    assert DECISION in (base / "memory-summaries" / "demo-latest.md").read_text()


def test_the_installer_repairs_the_folder_of_an_older_version(tmp_path):
    folder = tmp_path / PLUGIN
    folder.mkdir(parents=True)
    (folder / "index.js").write_text("old\n")
    shutil.copy(ROOT / "plugins/opencode/package.json", folder)   # "main": "./dist/index.js"
    loadable, detail = b12_health._opencode_plugin_loadable(tmp_path / ".config/opencode")
    assert not loadable and "dist/index.js" in detail and "install.sh --opencode" in detail

    _deploy(tmp_path)

    package = json.loads((folder / "package.json").read_text())
    assert (folder / package["main"]).read_bytes() == (ROOT / "plugins/opencode/dist/index.js").read_bytes()
    assert b12_health._opencode_plugin_loadable(tmp_path / ".config/opencode")[0]


def test_the_installer_needs_no_bun(tmp_path):
    out = _run(tmp_path, "build_opencode_plugin", first="set -e; bun() { return 127; }; unset -f bun")
    assert "installed as it was built" in out and "links left alone" in out, out
