# B12 in Grok

```bash
./install.sh --grok
```

This adds Grok to an installed B12. On a computer without B12, run `./install.sh --full --grok`.

Then start Grok again. `grok inspect` has to show `b12 (user, enabled)` under Plugins (`project` instead of `user` in
your home folder), `B12` under MCP Servers and `b12-memory` under Skills. In a terminal, Grok runs hooks only in a folder that you trust, and asks when you open a new
one. `grok -p` runs them without asking.

## What it sets up

| Part | Where |
|------|-------|
| MCP server with all tools (`B12__memory_search`, `B12__memory_store` and so on) | `[mcp_servers.B12]` in `~/.grok/config.toml` |
| Plugin `b12` with the hooks | `~/.grok/plugins/b12/`, switched on under `[plugins] enabled` in `~/.grok/config.toml` |
| Skill `b12-memory` | `~/.grok/skills/b12-memory/SKILL.md` |
| Memory policy | `~/.grok/AGENTS.md`, between the `B12-MEMORY` markers |

The plugin has to be named under `[plugins] enabled`. Grok finds a plugin in `~/.grok/plugins/` by itself, but loads
nothing from it before. The command `grok plugin enable` does not know plugins that were copied there. In Grok, open
`/plugins`, press Enter on User and Space on `b12`; that does the same. If the plugin stands under `disabled`, the
installer leaves it so and tells you.

In `config.toml` the installer changes only the table of its server and that one list. What you added to the table
stays, and a server that you switched off with `grok mcp disable B12` stays off. Where the installer cannot do this
without touching anything else, it leaves the file as it is and tells you what to add.

## What works by itself

When a session ends, and before a compaction, the plugin hands the transcript to `memory-session-end.sh`, the hook
that Claude Code and Antigravity use too. It writes

- the note for the next session in this project, in any tool that shows one at the start,
- the summary, and what was decided, fixed and learned, into the memory.

This happens in the background and takes a few seconds. Grok quits without waiting for it. After `/new` Grok ends all
sessions of the terminal together; each one gets its own summary, and the note tells of the one you spoke in last.
Turns that you took back with `/rewind` are left out; what a compaction or an earlier end had stored of them stays in
the memory. The session of a subagent writes nothing of its own. After "forget this session" nothing is written about
it.

## What Grok does not allow

A hook cannot add text to a session at its start, or to a prompt. So a session in Grok does not begin with the notes
of the last one, and no memories come up with a prompt. Grok searches the memory when a task needs something that is
missing, or when you ask for it.

## Together with the hooks of Claude Code

Unless `[compat.claude]` in `~/.grok/config.toml` switches it off, Grok also runs the hooks of Claude Code from
`~/.claude/settings.json`. With B12 in Claude Code, the end of a Grok session is then noted without the plugin too.
Having both does no harm: they write the same thing.

## When something is missing

`python3 ~/.B12/hooks/scripts/b12_health.py` says whether the server and the plugin can load. Captures are in the
memory a few seconds after the end of a session; errors go to `~/.B12/memory-logs/memory-errors.log`.

To remove B12 from Grok, delete `~/.grok/plugins/b12/` and `~/.grok/skills/b12-memory/`, the name `b12` under
`[plugins] enabled`, the `[mcp_servers.B12]` tables, and the block between the `B12-MEMORY` markers. If Claude Code has
B12, Grok still takes the server, the skill and the hooks from there. To stop that, set `mcps`, `skills` and `hooks` to
`false` under `[compat.claude]`. That switches off everything Grok takes from Claude Code in these three groups. For
Cursor it is `mcps` under `[compat.cursor]`. Grok also reads the skills in `~/.agents/skills/`, where the installer puts
the one for Codex: name it under `ignore` in `[skills]`. In the end, `grok inspect` has to show nothing of B12.
