# B12 OpenCode Plugin

OpenCode integration for the B12 memory system. The package is distributed as a
JavaScript Bun plugin and keeps `better-sqlite3` external so native bindings are
resolved by the host install.

Two things come from Python scripts in the B12 hook directory (`B12_HOOK_DIR`,
default `~/.B12/hooks`), so that OpenCode does the same as the other tools:

- `scripts/opencode_extract.py` picks the sentences worth keeping. The plugin
  sends it each reply once and keeps the result in memory until OpenCode ends.
  When a session has more statements than are stored at a time (20 after a turn,
  5 before a compaction), the latest of equal weight go first.
- `scripts/start_memories.py` lists the memories a session starts with: up to
  five that were stored on purpose for the project, the newest first.

When a script fails, or a project has no memories to start with, the plugin goes
on without that part and writes the reason to `memory-logs/memory-errors.log` in
the B12 data directory.
