# B12 OpenCode Plugin

OpenCode integration for the B12 memory system, for OpenCode 1 (tested with 1.19.5).
OpenCode 2 has another plugin interface and does not run plugins of version 1.

It is one bundled file, `dist/index.js`,
without dependencies of its own to install. `./install.sh --opencode` puts it into
`~/.config/opencode/plugins/b12/`, beside a `package.json` whose `main` names it, and
registers that folder in `opencode.json`. It uses the SQLite of the program that
loads it: `bun:sqlite` in OpenCode, `node:sqlite` under Node.
The first start after the installation needs network and can take a minute, because OpenCode
fetches its own package for plugins.

| Hook | What it does |
|------|--------------|
| `experimental.chat.system.transform` | adds the start text with the id of the session to every request but the one for the title: made once, so that the prompt stays the same |
| `chat.message` | adds up to five memories of the project that match the prompt; for the first prompt they also reach the request for the title |
| `tool.execute.before` | gives `memory_store` the tags of the project and of OpenCode |
| `tool.execute.after` | keeps the files at work, and after a `read` or an `edit` adds up to three memories about the file, under a heading of their own |
| `experimental.session.compacting` | adds the latest requests and statements, and stores the important ones |
| `event` (`session.idle`) | writes the summary files and stores the statements of the replies; those of a subagent under the session that started it, without files |
| `dispose` | lets the work after the last turn finish, for a second at most |

A hook never throws into OpenCode, and what it stores by itself never changes a memory that
is already there: one that you changed or forgot stays as it is.

Two things come from Python scripts in the B12 hook directory (`B12_HOOK_DIR`,
default `~/.B12/hooks`), so that OpenCode does the same as the other tools:

- `scripts/opencode_extract.py` picks the sentences worth keeping. The plugin
  sends it each reply once and keeps the result in memory until OpenCode ends. A
  session that is opened again gives its latest replies first.
  When a session has more statements than are stored at a time (20 after a turn,
  5 before a compaction), the latest of equal weight go first.
- `scripts/start_memories.py` lists the memories a session starts with: up to
  five that were stored on purpose for the project, the newest first. Only this list
  looks at the project above a subfolder, too. What a session in the subfolder stores, and
  the memories for a prompt or a file, belong to the subfolder.

When a script fails or the store cannot be opened, the plugin goes on without that
part and writes the reason to `memory-logs/memory-errors.log` in the B12 data
directory.

`bun run test` checks the types, builds `dist/index.js` (it is committed: commit it
with the source) and runs the unit tests. `scripts/tests/test_opencode_plugin_deployed.py`
loads the folder the installer makes, in Bun and in Node.
