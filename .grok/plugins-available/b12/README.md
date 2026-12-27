# B12 plugin for Grok

Two hooks. When a session ends, and before it is compacted, they hand its transcript to `memory-session-end.sh`,
the hook that all tools share. It writes the summary, the note for the next session, and what was decided and
learned, for Claude Code, Codex and the others too.

`./install.sh --grok` copies this folder to `~/.grok/plugins/b12/` and switches the plugin on (`[plugins] enabled`
in `~/.grok/config.toml`). Grok loads nothing from a plugin that is not switched on.

The hooks only start the work (`scripts/run_detached.py`), because Grok gives the hooks of a plugin 1.5 seconds
at the end of a session.

The MCP server, the skill and the policy do not belong to the plugin. The installer sets them up beside it: see
[docs/grok-integration.md](https://github.com/dorukardahan/B12/blob/main/docs/grok-integration.md).
