# B12 OpenCode Plugin

OpenCode integration for the B12 memory system. The package is distributed as a
JavaScript Bun plugin and keeps `better-sqlite3` external so native bindings are
resolved by the host install.

The sentences worth keeping are picked by `scripts/opencode_extract.py` from the
B12 hook directory (`B12_HOOK_DIR`, default `~/.B12/hooks`), the same extraction
the other hooks use. Without it the plugin still works, but stores no statements
and writes the reason to `memory-logs/memory-errors.log` in the B12 data
directory.
