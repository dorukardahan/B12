# B12

**Local-first persistent memory for your AI coding assistant — across every tool you use.**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/dorukardahan/B12?sort=semver)](https://github.com/dorukardahan/B12/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/dorukardahan/B12/ci.yml?branch=main&label=ci)](https://github.com/dorukardahan/B12/actions)
[![Platforms](https://img.shields.io/badge/platforms-15-green)](#supported-platforms)

![B12 demo](assets/demo.gif)

> One local SQLite database. One MCP server. Lifecycle hooks/plugins where the
> host supports them. Memory you store in Claude Code, Codex, OpenCode, Cursor,
> or any MCP-capable assistant is searchable from the next tool you open — same
> project, same DB.

- **Cross-tool memory** — the same DB powers Claude Code, Codex CLI, Grok CLI, Google Antigravity, Cursor, Cline, Zed, Continue, Gemini, Kimi, Windsurf, OpenCode, VS Code/Copilot, Amp, JetBrains AI
- **Local by default at runtime** — memory data and BGE-M3 inference stay on-device with SQLite + sqlite-vec. With the default `B12_LLM_PROVIDER=none`, there are no cloud API calls, API keys, or telemetry after setup. Opt-in remote LLM extraction sends selected transcript content to the configured provider. Installing dependencies and acquiring model artifacts still use the network (see the first-run note below)
- **Hybrid retrieval** — FTS5 BM25 + 1024-dim BGE-M3 vector + importance- and reinforcement-weighted FSRS decay (important & frequently re-accessed memories rise, stale trivia fades)
- **Automatic importance scoring** — at write time, content is scored into importance bands with no manual tagging via a language-agnostic signal taxonomy (save-cues, commitments, deadlines, people, numeric values, identifiers) plus native remember/decision/trivial lexicons in **11 languages** (en, tr, zh, hi, es, fr, ar, ru, pt, id, de) with script-aware matching. Credential-bearing content is held at baseline so secrets are never amplified
- **Exact-duplicate collapse + NLI contradiction detection** — identical memories collapse at storage time; a nightly job links memories that may contradict each other
- **Hook automation** — session-end micro-extraction, sprint handoffs, working-memory restore through compaction, classifier-driven tagging
- **Comparison vs alternatives** — full matrix vs Mem0 / Letta / Cursor memory / Claude Projects / ChatGPT memory in [`docs/comparison.md`](docs/comparison.md)

### Install (one command)

```bash
git clone https://github.com/dorukardahan/B12.git && cd B12 && chmod +x install.sh && ./install.sh --full
```

> **One-time model download:** `./install.sh --full` installs the Python
> dependencies, but the default BGE-M3 weights are fetched on the first
> `SessionStart`. Keep network access and approximately 2.2 GB of disk space
> available for the model weights until this finishes. The memory database and
> embedding inference stay local afterward; opt-in remote LLM extraction is the
> exception described below. For an offline first session or a smaller
> download, prepare a GGUF model in advance; see the
> [embedding model setup guide](docs/setup.md#one-time-embedding-model-download).

Restart your AI tool, then follow the
[post-install verification steps for your host](docs/setup.md#post-install-verification-by-platform).
The `B12` server should be connected and expose its memory tools. `--full`
installs the venv, configures the MCP server, and deploys lifecycle hooks
where the platform supports them.
For a fresh install, plain `./install.sh` auto-promotes to full setup;
use `--minimal` only when you want the legacy hooks without the venv or
MCP server; no memories are shown with a prompt then.

**Jump to:** [Supported Platforms](#supported-platforms) · [Features](#features) · [Architecture](docs/architecture.md) · [Security](SECURITY.md) · [Comparison](docs/comparison.md) · [Releases](#releases)

For a deeper walkthrough of the demo above, see [`docs/demo.md`](docs/demo.md).

---

## How It Works

The diagram below shows Claude Code, which has the richest lifecycle hook surface. Codex, Gemini, OpenCode, Grok, Cline, and other hosts use adapters/plugins where available; MCP-only platforms still share the same server and database — see [Supported Platforms](#supported-platforms).

<details>
<summary>Architecture (click to expand)</summary>

```
Claude Code Session (full hook automation)
    │
    ├── SessionStart ──────────> Inject: sprint handoff / last session summary
    │                             + scope instructions + latest project memories
    │                             + feedback alerts
    │                             + content guardrails + version compat
    │                             + setup routing warnings
    │
    ├── UserPromptSubmit ──────> Memories that belong to the prompt, or nothing
    │                             (they share a name with it and mean something similar)
    │
    ├── PreToolUse ────────────> Auto-inject scope tags on memory_store
    │                             (proj:<name>, user:<setup>)
    │
    ├── [Claude works, uses B12 MCP tools silently]
    │
    ├── PostToolUse ───────────> Track memory usage patterns (feedback)
    │                             + Track active/modified files (Working Memory)
    │
    ├── PreCompact ────────────> Store the best statements of the session
    │                             (decisions, errors, learnings, preferences)
    │
    ├── SessionStart(compact) ─> Notes of this session (last requests, state of
    │                             the work) + Working Memory
    │
    └── SessionEnd ────────────> Extract session summary (latest + rolling)
                                  + micro-memory extraction via write-time merge
                                  + sprint handoff generation
                                  + infra/content pattern extraction
                                  + host version tracking
                                  + background embedding generation
                                  ▼
B12 MCP Server (b12_mcp_server.py)
    │
    ├── 13 tools: memory_store / memory_search / memory_update / memory_delete / memory_forget
    │             / memory_quality / memory_session_context / memory_consolidate / memory_refine
    │             / memory_surface / memory_export / memory_import / memory_dashboard
    ├── 4 resources: b12://context/project/{name} / b12://stats / b12://profile / b12://health
    ├── SQLite + sqlite-vec (local database, no cloud)
    ├── Embed daemon (sentence-transformers, Unix socket IPC)
    ├── FTS5 hybrid search (BM25 keyword + vector cosine + porter stemming)
    ├── Effective-stability decay (importance + reinforcement slow aging)
    ├── Exact-duplicate collapse (semantic merge opt-in: B12_WRITE_TIME_MERGE=1)
    └── Auto-backup (daily, 7-day rotation) + operator summary dedupe (dry-run; `--execute` applies)
```

</details>

## Benchmarks

Which way of storing and searching finds the right memory? LoCoMo10 (10 long
conversations, 1,986 questions), each storage form (rows) with each kind of
search (columns). Cells show `Recall@5 / Token-F1`.

| Storage \ Search | **keyword (BM25)** | **hybrid (BM25+vec)** | **vector (cosine)** |
|---|---|---|---|
| **observations** | 0.353 / 0.040 | 0.362 / 0.030 | **0.440 / 0.042** |
| **summaries**    | 0.340 / 0.009 | 0.298 / 0.006 | 0.338 / 0.009 |
| **dialogues**    | **0.489** / 0.003 | 0.345 / 0.002 | 0.456 / 0.003 |

<sub>Measured at v11.67.0 with BAAI/bge-m3 (1024 dimensions) on an M-series Mac. The benchmark has its own copy of the search (`benchmarks/locomo/eval_b12.py`, as it was in v8) and does not call the server. So the table compares the approaches and does not show how good the search of a later release is: a run at v11.88.0 gave the same numbers. Recall@5 answers "did we surface the right context?". Token-F1 is low because the expected answers are short (1-5 tokens) and the text that is found is long: it measures how much of the content overlaps, not how good an answer is. Raw numbers: [`results-v11.67.json`](benchmarks/locomo/results-v11.67.json). To run it, put `locomo10.json` from [snap-research/locomo](https://github.com/snap-research/locomo/tree/main/data) into `benchmarks/locomo/` and start `bash benchmarks/locomo/run_full_matrix.sh`.</sub>

## Prerequisites

- **Python 3.11+** — required for the MCP server and embedding model
- **Claude Code** or any supported AI coding assistant (see table below)
- **jq** — used by hooks for JSON processing (`brew install jq` on macOS)
- **sqlite3** — used for memory database operations (pre-installed on macOS)
- **nc** with Unix sockets (`nc -U`) — used for the memories shown with a prompt (pre-installed on macOS; `netcat-openbsd` on Debian and Ubuntu)

## Supported Platforms

B12's MCP server works with any tool that supports MCP stdio. The installer handles config for all of these:

**Capture** = how memories are captured: **Automatic** platforms run B12 lifecycle hooks (session-end and pre-compact extraction, working-memory tracking — no model action needed); **MCP-only** platforms capture memory just when the model proactively calls `memory_store` (the host has no lifecycle-hook API). All platforms share the same DB, so memories captured anywhere are searchable everywhere.

| Platform | Flag | Capture | MCP Config Location | Instructions File |
|----------|------|---------|--------------------|--------------------|
| Claude Code | (default) | **Automatic** (full hooks) | ~/.claude.json | Built-in |
| Codex CLI | `--codex` | **Automatic** (7 lifecycle hooks: SessionStart/SessionEnd/UserPromptSubmit/Stop/PreToolUse/PostToolUse/PreCompact) | ~/.codex/config.toml | ~/.codex/AGENTS.md |
| Antigravity CLI | `--antigravity` | **Automatic** (installed native plugin: PreInvocation/PostToolUse/Stop) | ~/.gemini/config/mcp_config.json + Antigravity plugin profile | AGENTS.md + plugin rules |
| Gemini CLI | `--gemini` | **Automatic** (legacy Gemini CLI hook adapters; enterprise/paid API-key users) | ~/.gemini/settings.json | ~/.gemini/GEMINI.md |
| Cline | `--cline` | **Automatic** (TaskStart/UserPromptSubmit) | VS Code globalStorage/.../cline_mcp_settings.json | ~/Documents/Cline/Rules/b12-memory.md + ~/Documents/Cline/Hooks/ |
| Continue.dev | `--continue` | **Automatic** (hooks) | ~/.continue/mcpServers/b12.yaml | ~/.continue/rules/b12-memory.md |
| OpenCode | `--opencode` | **Automatic** (TS plugin) | ~/.config/opencode/opencode.json | ~/.config/opencode/AGENTS.md + TypeScript plugin (auto-deployed) |
| Grok CLI | `--grok` | **Automatic** (PreCompact/SessionEnd plugin) | ~/.grok/config.toml + ~/.grok/plugins/b12/ | ~/.grok/AGENTS.md + skill (see [docs/grok-integration.md](docs/grok-integration.md)) |
| VS Code / Copilot | `--vscode` | MCP-only | ~/Library/.../Code/User/mcp.json | .github/copilot-instructions.md \* |
| Cursor | `--cursor` | MCP-only | ~/.cursor/mcp.json | ~/.cursor/rules/b12-memory.mdc |
| Kimi Code | `--kimi` | MCP-only | ~/.kimi/mcp.json | ~/.kimi/AGENTS.md |
| Windsurf | `--windsurf` | MCP-only | ~/.codeium/windsurf/mcp_config.json | ~/.codeium/.../global_rules.md |
| Zed | `--zed` | MCP-only | ~/.config/zed/settings.json (`context_servers`) | Built-in |
| JetBrains AI (PyCharm/IDEA/etc.) | *paste-only* | MCP-only | Settings → Tools → AI Assistant → MCP | `config/jetbrains-ai-mcp-template.json` (manual paste) \*\* |
| Amp | `--amp` | MCP-only | `${XDG_CONFIG_HOME:-~/.config}/amp/settings.json` | Built-in |

\* VS Code/Copilot instructions are per-project (`.github/copilot-instructions.md`). The installer creates a template in the B12 repo — copy it to each project where you want B12 active.

\*** JetBrains AI ships native MCP support since 2026.1, but it stores the
configuration as undocumented `options/*.xml` IDE state — there is no
disk file we can safely merge into. Workflow: open Settings → Tools →
AI Assistant → MCP, paste the entry from
[`config/jetbrains-ai-mcp-template.json`](config/jetbrains-ai-mcp-template.json)
(or click *Import from Claude Desktop* and point at the same template
file), and replace `<HOME>` with your absolute home path (macOS:
`/Users/<you>` · Linux: `/home/<you>` · Windows: `C:/Users/<you>`).
No install.sh wiring for
the same reason — automating it would mean writing to an unsupported
binary surface that the next IDE update could break.

\**** OpenCode also receives a TypeScript plugin (deployed to `~/.config/opencode/plugins/b12/`) for full lifecycle hooks (SessionStart, PreCompact, SessionEnd, tool tracking, memory retrieval). It runs in OpenCode itself, so Bun need not be installed. It is written for OpenCode 1: OpenCode 2 does not run plugins of version 1.

All platforms share the same SQLite database — memories stored in one session are searchable in all others.

## Setup via AI Assistant

If you're feeding this repo to Claude Code, Cursor, or another AI coding assistant to set it up for you, here's what the AI needs to do (v11.68+ — `./install.sh` no-flag detects first-run and auto-promotes to `--full --gc-cron --smoke-cron`; pass `--minimal` to skip venv/MCP setup and install legacy hooks only, or `--full` explicitly):

```bash
# 1. Clone and run full installer (one command does everything)
git clone https://github.com/dorukardahan/B12.git
cd B12 && chmod +x install.sh && ./install.sh --full

# 2. Restart Claude Code and verify
# Run /mcp in Claude Code — should show: B12 · connected (13 tools)
```

That's it. The `--full` flag creates the Python venv, installs all dependencies, deploys hooks, and configures the MCP server in `~/.claude.json` with correct absolute paths. The database and tables are created automatically on first use.

**Verification checklist for AI assistants:**
- `~/.local/b12-venv/bin/python3 -c "import mcp; print('OK')"` → should print OK
- `ls ~/.B12/hooks/memory-session-start.sh` → should exist
- `python3 -c "import json; c=json.load(open('$HOME/.claude.json')); print('B12' in c.get('mcpServers',{}))"` → should print True

## Features

- **Cross-session memory** — automatically captures decisions, errors, learnings, preferences at session end
- **Semantic + full-text search** — hybrid FTS5/vector retrieval finds memories by meaning or keywords
- **Effective-stability decay** — important and frequently used memories rank higher and age slowly. A memory that nobody has used for about 14 weeks leaves the search. What you store on purpose with an `importance_score` of 1.5 or more, or with the tag `important` or `critical`, stays for good. Only progress notes expire after 14 days in any case
- **Write-time dedup** — exact duplicates collapse at storage time; similar memories are stored separately and linked by graph-enrich (the old cosine > 0.85 append-merge is opt-in via `B12_WRITE_TIME_MERGE=1`)
- **Contradiction detection** — an ONNX NLI model links memories that may contradict each other, for the dashboard. Most of these links are wrong so far, so no session is shown them
- **Vector safety net** — every memory should be semantically searchable; SessionStart backfills up to 200 rows that have no vector (hourly, detached, waits for the embed daemon), and the checkpoint hook embeds what it stores
- **Near-duplicate folding in search** — near-identical hits (cosine ≥ 0.95, same type and project) are folded under the best-ranked one with their ids, instead of filling the result list
- **PII / secret scrubber** — regex sweep on **every write path** (all tools of the MCP server with their tags, metadata and reasons, every hook, write-time merge, Codex), and on what the hooks write into their own files and logs. It redacts keys of Anthropic, OpenAI, GitHub, GitLab, Slack, Telegram, AWS, Google, Stripe, xAI, Groq, Perplexity, Hugging Face, npm, OpenRouter, Kimi, ElevenLabs, SendGrid, Notion, Linear, DigitalOcean, Discord and Azure, Bearer/Basic/JWT, PEM private-key blocks, webhook addresses of Slack and Discord, addresses with a password in them, `curl -u name:password`, seed phrases, values after a name such as `password:`, `DB_PASS=`, `client_secret=` or `parola=`, and a password in a sentence like "the password of the server is ..." (EN + TR) before content hits SQLite or the embedding daemon. A value of letters only looks like any other word and stays. Escape hatch: `B12_DISABLE_PII_SCRUB=1`. See [SECURITY.md](SECURITY.md).
- **Whole-statement capture** — the hooks store complete sentences (EN + TR) that match a decision, fix, learning or reason pattern, never the piece around the matched word
- **Write-time fragment gate** — short / incomplete utterances (`ok.`, `evet.`, lowercase one-liners, unbalanced quotes) are rejected at `memory_store` and `merge_or_insert` before they pollute the corpus. Turkish-aware (casefold + `İŞÇÖÜĞ`). Escape hatch: `B12_DISABLE_FRAGMENT_FILTER=1`.
- **Memory graph** — related/follows/contradicts edges between memories
- **Scope system** — 4 scopes (project, universal, preference, setup) with automatic tagging
- **Working Memory** — tracks active files and search patterns, restored after context compaction
- **B12 pill notifications** — visible inline indicators when memories are stored or retrieved
- **Proactive surfacing** — automatically injects relevant past memories when you open files
- **Prompt recall that stays on the topic** — with each prompt the hook shows up to three memories that share a name with it (a project, a person, a tool) and mean something similar, and nothing when none fits
- **Token budget guardrails** — per-turn char-based cap (~800 tokens) + cumulative session cap (~80K tokens) with skip-event logging to `~/.B12/memory-logs/token-budget-skips.jsonl`
- **Smart consolidation + operator cleanup** — merge groups and NLI contradiction checks; the read-only session-summary identity audit classifies bound, intentionally unbound, recoverable legacy, and ambiguous legacy rows without exposing content or session IDs; legacy dedupe remains dry-run by default and soft-deletes only with explicit `--execute`
- **Export/import** — portable `.b12` format for backup, migration, or sharing memory snapshots
- **Web dashboard** — Flask + Cytoscape.js visual browser for memory graph and statistics
- **Health report** — comprehensive weekly report with health score, trends, and recommendations
- **Porter stemming search** — `memory_fts_stemmed` table matches word variants ("running" → "run")
- **MCP resources** — `b12://` URIs for protocol-standard context access (stats, profile, health)
- **Antigravity CLI plugin** — native plugin layout (`plugin.json`, `hooks.json`, `rules/`) with Antigravity-specific hook adapters for PreInvocation, PostToolUse, and Stop, paired with a single global `B12` MCP entry in `~/.gemini/config/mcp_config.json` (avoiding duplicate `b12_B12` server registration). Installer stages a runtime copy under `~/.B12/antigravity-plugin/b12/` so hook commands contain absolute executable paths without committing private paths, then installs it with `agy plugin install`.
- **Gemini CLI hooks** — legacy Gemini CLI adapter scripts remain available for Standard/Enterprise/Cloud or paid API-key Gemini CLI users; `--gemini` is not repointed to Antigravity.
- **LoCoMo benchmark** — compares ways to store and search memories with Recall@k, MRR and NDCG (what it does and does not show: [Benchmarks](#benchmarks))
- **Multi-setup support** — works across `.claude`, `.claude-work`, etc. with shared database
- **Multi-platform support** — Claude Code, Codex, Antigravity, Gemini, VS Code, Cursor, Kimi, Windsurf, Cline, OpenCode (with TypeScript plugin for full lifecycle automation)
- **Zero config after install** — hooks handle everything silently in the background
- **Local by default at runtime** — memory data and embedding inference stay on your machine. With the default `B12_LLM_PROVIDER=none`, network access is only used to install dependencies and acquire model artifacts; opt-in remote LLM extraction sends selected transcript content to the configured provider.

## Quick Start

### Option A: Claude Code Plugin (recommended for Claude Code users)

```bash
# 1. Add B12 marketplace
/plugin marketplace add dorukardahan/B12

# 2. Install the plugin
/plugin install b12-memory@b12-memory
```

This installs B12 as a Claude Code plugin with hooks, MCP server, skills, and slash commands — all auto-configured. You still need the Python venv for the MCP server:

```bash
git clone https://github.com/dorukardahan/B12.git
cd B12 && chmod +x install.sh && ./install.sh --full  # venv + deps (hooks/MCP config managed by the plugin)
```

After installation, you get:
- `/b12-search` — search your memory
- `/b12-store` — store a memory
- `/b12-status` — health check

For local plugin development: `claude --plugin-dir /path/to/B12`

### Option B: Script install (recommended for multi-platform)

```bash
git clone https://github.com/dorukardahan/B12.git
cd B12
chmod +x install.sh
./install.sh --full       # Creates venv, installs deps, deploys hooks, configures MCP
# or: ./install.sh --full --all           # Same, but for all ~/.claude* setups
# or: ./install.sh --full --antigravity --cursor  # Setup + Antigravity CLI + Cursor
```

This single command:
- Creates `~/.local/b12-venv` with all Python dependencies
- Deploys hooks and scripts to `~/.B12/hooks/`
- Adds the B12 MCP server to `~/.claude.json` (with correct absolute paths)
- Verifies the installation

### 2. Restart your AI assistant

Start a new Claude Code session. Run `/mcp` — you should see `B12 · connected` with 13 tools:
- `memory_store` — store a memory with metadata and tags
- `memory_search` — hybrid semantic + full-text search
- `memory_update` — update metadata, tags, or strength
- `memory_delete` — soft-delete (or hard-delete with `hard=True`) a memory by content hash
- `memory_forget` — make a memory or a whole session private, restore it, or erase a captured secret (privatize / forget_session / restore / hard_delete)
- `memory_quality` — rate, get, or analyze memory quality
- `memory_session_context` — get the broad context of a project (memories, last summary, policy), when a task needs it
- `memory_consolidate` — find near-duplicate memories (dry run by default); applies strict dedup only, merging is opt-in
- `memory_refine` — surface refine candidates (low-quality or stale)
- `memory_surface` — pull related memories from the graph
- `memory_export` — export memories to JSONL/Markdown
- `memory_import` — import memories from JSONL
- `memory_dashboard` — aggregate stats + health snapshot

**First run note:** If it is not already cached, the default BGE-M3 embedding model (~2.2 GB FP32 weights) downloads on the first `SessionStart`; later sessions reuse the local cache. Keep network access and enough disk space available until it finishes. For offline or smaller-footprint setup, prepare a Q4_K_M (~438 MB) or Q8_0 (~635 MB) GGUF in advance by following the [embedding model setup guide](docs/setup.md#one-time-embedding-model-download).

The database and all tables are created automatically on first use. After your first session ends, check `~/.B12/memory-summaries/` for the generated summary.

### 3. Manual setup (alternative)

If you prefer step-by-step control, see [docs/setup.md](docs/setup.md) for the full installation guide with individual steps.

**Important for manual MCP config:** Claude Code does NOT expand `~` in `~/.claude.json`. Use absolute paths:

```json
{
  "mcpServers": {
    "B12": {
      "command": "<HOME>/.local/b12-venv/bin/python3",
      "args": ["<HOME>/.B12/hooks/scripts/b12_mcp_server.py"],
      "env": {
        "MCP_EMBEDDING_MODEL": "BAAI/bge-m3",
        "MCP_MAX_RESPONSE_CHARS": "40000"
      }
    }
  }
}
```

Replace `<HOME>` with the absolute path printed by `echo $HOME`.

### Multi-Platform Support

B12 works with any MCP-compatible coding assistant. The same MCP server and SQLite database are shared — memories stored in one platform are searchable in all others.

```bash
# Install B12 for additional platforms (requires existing venv)
./install.sh --codex         # OpenAI Codex CLI (7 lifecycle hooks)
./install.sh --antigravity   # Google Antigravity CLI (current consumer successor)
./install.sh --gemini        # Google Gemini CLI (legacy enterprise/API-key integration)
./install.sh --vscode        # VS Code / GitHub Copilot
./install.sh --cursor        # Cursor
./install.sh --kimi          # Kimi Code
./install.sh --windsurf      # Windsurf (Codeium)
./install.sh --zed           # Zed
./install.sh --amp           # Amp
./install.sh --grok          # Grok CLI (PreCompact/SessionEnd plugin)
./install.sh --cline         # Cline (VS Code extension + TaskStart/UserPromptSubmit hooks)
./install.sh --continue      # Continue.dev (VS Code/JetBrains extension)
./install.sh --opencode      # OpenCode
./install.sh --smoke-cron    # Opt-in 24h smoke harness via crontab (memory-session-start + memory-retrieval)
./install.sh --gc-cron       # Default ON since v11.63 (weekly soft-delete GC + VACUUM); --no-gc-cron to opt out, --gc-cron-uninstall to remove existing schedule

# Or full setup from scratch with multiple platforms
./install.sh --full --codex --antigravity --cursor
```

Each flag configures the platform's MCP config and injects B12 memory instructions into the platform's instruction file. Restart the platform and check its MCP status to verify. A target that is a link or lies behind one in your home folder (a rule file or a skill that several tools share, a config from a dotfiles repository) is left unchanged, and the installer says which one; `B12_FOLLOW_LINKS=1 ./install.sh ...` writes through links.

**Codex CLI specifics:** Codex's `SessionEnd` event owns summary extraction after the rollout is flushed; the adapter detaches immediately to stay inside Codex's teardown timeout. The other six registered hooks split the remaining lifecycle: `SessionStart` injects context (spillover-safe) and, after a compaction, the notes of the session, `UserPromptSubmit` tracks `/goal` state, `Stop` captures turn-scoped progress, and `PreToolUse`/`PostToolUse`/`PreCompact` mirror their Claude Code counterparts. Re-running `./install.sh --codex` removes B12's legacy notify adapter while preserving any other notify argv, then reports B12 hooks that Codex's `/hooks` trust screen has explicitly disabled. Because the hooks own the session lifecycle, the B12 block in `~/.codex/AGENTS.md` and the Codex-specific B12 skill (installed to `~/.agents/skills/b12-memory`, the user skill root that both Codex CLI and the ChatGPT desktop app read; a `b12-memory` skill there that B12 did not write, or a B12 copy you edited, is left unchanged with a warning, so move it aside and re-run to install B12's) keep the model out of that lifecycle and state the same policy as every other tool (see [How Memory Works](#how-memory-works)): search only for missing cross-session context, store what is settled.

### 4. Optional — Automated tasks

Copy the launchd plists to enable daily backup, consolidation, and weekly audits:

```bash
cp config/launchd-*.plist config/com.b12.graph-enrich.plist ~/Library/LaunchAgents/
# Edit each plist to replace /path/to/home with your actual home directory
sed -i '' "s|/path/to/home|$HOME|g" ~/Library/LaunchAgents/launchd-*.plist ~/Library/LaunchAgents/com.b12.graph-enrich.plist
launchctl load ~/Library/LaunchAgents/launchd-*.plist ~/Library/LaunchAgents/com.b12.graph-enrich.plist
```

See `docs/setup.md` for the full installation guide.

## Project Structure

```
B12/
├── .claude-plugin/                 # Claude Code plugin metadata
│   ├── plugin.json                 #   Plugin manifest (name, version, keywords)
│   └── marketplace.json            #   Marketplace catalog for discovery
├── .mcp.json                       # Plugin MCP server config (auto-loaded)
├── commands/                       # Slash commands (auto-discovered by plugin)
│   ├── b12-search.md               #   /b12-search — search memories
│   ├── b12-store.md                #   /b12-store — store a memory
│   └── b12-status.md               #   /b12-status — health check
├── hooks/                          # Lifecycle hook scripts
│   ├── hooks.json                  #   Plugin hook definitions (auto-loaded)
│   ├── scripts -> ../scripts       #   Symlink to support scripts (for plugin cache)
│   ├── memory-session-start.sh     #   SessionStart — inject context
│   ├── memory-retrieval.sh         #   UserPromptSubmit — per-message retrieval
│   ├── memory-tag-enforce.sh       #   PreToolUse — auto-inject scope tags
│   ├── memory-feedback.sh          #   PostToolUse — track memory usage
│   ├── memory-working-context.sh   #   PostToolUse — track active files
│   ├── memory-precompact.sh        #   PreCompact — store the best statements
│   ├── memory-session-end.sh       #   SessionEnd — extract & persist memories
│   ├── memory-codex-session-start.sh # Codex SessionStart — inject context (spillover-safe)
│   ├── memory-codex-session-end.sh #   Codex SessionEnd — detached summary extraction
│   ├── memory-codex-prompt-submit.sh # Codex UserPromptSubmit — /goal lifecycle tracking
│   ├── memory-codex-stop.sh        #   Codex Stop — turn-scoped goal progress only
│   ├── memory-codex-pre-tool.sh    #   Codex PreToolUse — reminder when a memory has no project tag
│   ├── memory-codex-post-tool.sh   #   Codex PostToolUse — file-modification telemetry
│   ├── memory-codex-pre-compact.sh #   Codex PreCompact — store the best statements
│   ├── memory-proactive-surface.sh #   PreToolUse — memories about a file before it is read or edited
│   ├── memory-checkpoint.sh        #   PostToolUse — mid-session memory capture (rate-limited)
│   ├── memory-instructions-loaded.sh # InstructionsLoaded — CLAUDE.md / rules load telemetry
│   ├── memory-turn-end.sh          #   Stop — end-of-turn response scan
│   ├── memory-prompt-expansion.sh  #   UserPromptExpansion — /goal lifecycle + slash log
│   ├── memory-subagent-stop.sh     #   SubagentStop — capture subagent findings
│   ├── memory-backup.sh            #   Scheduled — daily WAL-safe backup
│   ├── memory-consolidate.py       #   Scheduled — dedup, stale detection
│   ├── memory-quality-audit.sh     #   Scheduled — weekly health score
│   ├── memory-feedback-digest.sh   #   Scheduled — weekly usage digest
│   ├── memory-browse.sh            #   Manual — CLI memory browser
│   └── gemini/                     #   Gemini CLI hook adapters
│       ├── b12-gemini-session-start.sh  # SessionStart adapter
│       ├── b12-gemini-session-end.sh    # SessionEnd adapter (transcript conversion)
│       └── b12-gemini-tool-call.sh      # AfterTool adapter (memory retrieval)
├── scripts/                        # Support modules
│   ├── b12_mcp_server.py           #   Custom FastMCP server (13 tools + 4 resources)
│   ├── b12_log_noise.py            #   Collapses known MCP SDK protocol-probe warnings in server stderr
│   ├── start-mcp.sh                #   MCP bootstrap (venv detection, used by plugin)
│   ├── embed_daemon.py             #   Background embedding daemon (Unix socket)
│   ├── write_time_merge.py         #   Semantic dedup at write time
│   ├── b12_audit_session_summaries.py # Read-only summary identity/retention audit
│   ├── b12_dedupe_session_summaries.py # Dry-run-first legacy summary cleanup
│   ├── b12_importance.py           #   Write-side importance scoring (11-language signal taxonomy)
│   ├── audit_importance_gap.py     #   Read-only importance-gap audit (ML-ROI gate, PR-2c)
│   ├── contradiction_resolver.py   #   ONNX NLI contradiction detection
│   ├── graph_enrich.py             #   Memory graph enrichment
│   ├── consolidation_engine.py     #   Smart consolidation (dedup, merge, contradictions)
│   ├── surfacing_engine.py         #   Proactive memory surfacing engine
│   ├── prompt_recall.py            #   Which memories belong to a prompt (UserPromptSubmit)
│   ├── capture_buffer.py           #   Brings what the hooks pick up during a session to the store
│   ├── b12_token_budget.py         #   T1/T2/T3 token budget guardrails (per-turn cap + cumulative + dedup ledger)
│   ├── b12_embed_quant_eval.py     #   S5 BGE-M3 quantization mini-bench (FP32 / Q8_0 / Q4_K_M)
│   ├── migrate_embed_to_bge_m3.py  #   384→1024 dim migration with .bak snapshot + WAL-safe rollback
│   ├── dashboard_server.py         #   Flask web dashboard backend
│   ├── export_import.py            #   Memory export/import (.b12 format)
│   ├── b12_health_report.py        #   Comprehensive health report generator
│   ├── b12_health.py               #   CLI health check (vector coverage, launchd job status, config); hourly snapshot for SessionStart
│   ├── release.sh                  #   Release helper (--check + cut: sync version touchpoints, CHANGELOG, tag, GitHub release)
│   ├── check_package_versions.py   #   CI guard for synchronized package metadata and latest CHANGELOG release
│   ├── check_readme_platforms.py   #   CI guard for README platform badge/list count drift
│   ├── compat.json                 #   Host version compatibility database (v12)
│   ├── shared_patterns.py          #   Shared regex patterns + content hash (EN + TR)
│   ├── start_memories.py           #   The memories a session starts with
│   ├── session_note.py             #   Handoff note and notes after a compaction, from the transcript (Claude + Codex)
│   ├── transcript_adapter.py       #   Unified transcript parser (Claude + Codex)
│   ├── codex_session_end.py        #   Codex session-end memory extraction
│   ├── opencode_extract.py         #   Whole statements for the OpenCode plugin (JSON in, JSON out)
│   ├── hook_adapter.py             #   Codex CLI hook adapter (translates Codex events to B12)
│   ├── antigravity_hook_adapter.py #   Antigravity hook adapter (PreInvocation/PostToolUse/Stop)
│   ├── run_detached.py            #   Starts a hook in the background, for hosts that stop hooks early (Grok)
│   ├── codex_config.py            #   Server in ~/.codex/config.toml, for the installer
│   ├── grok_config.py             #   Server and plugin in ~/.grok/config.toml, for the installer and the health check
│   ├── antigravity_install.py      #   Antigravity plugin staging/config helpers
│   ├── embedding_backfill.py       #   Backfills missing vectors (also an hourly SessionStart safety net)
│   ├── heal_embedding_model.py     #   Self-heals MCP_EMBEDDING_MODEL drift across deployed configs (DB-dim driven)
│   ├── query_aliases.json          #   Search query alias mappings
│   ├── migrate_ebbinghaus.py       #   Migration: add strength fields
│   ├── migrate_stemmed_fts.py      #   Migration: backfill porter-stemmed FTS5 table
│   ├── validate_mcp_templates.py   #   Cross-tool MCP config consistency guard
│   └── migrate_v10_13.py           #   Migration: create native FTS5 table
├── skills/                         # Agent skills
│   └── b12-memory/SKILL.md         #   B12 behavioral skill (plugin, comprehensive)
├── plugins/
│   ├── antigravity/b12/            #   Antigravity native plugin template
│   └── opencode/                   #   OpenCode plugin (TypeScript on Bun, bundled in dist/index.js)
├── config/                         # Template configuration files
│   ├── mcp-b12-template.json       #   MCP server config for ~/.claude.json
│   ├── settings-template.json      #   Hook config for settings.json
│   ├── codex-config-template.toml  #   MCP server config for Codex config.toml
│   ├── memory-policy.md            #   When to search and store; every text for an agent repeats it
│   ├── codex-agents-template.md    #   B12 instructions for Codex AGENTS.md
│   ├── codex-skills/b12-memory/    #   Codex-specific B12 skill (+ agents/openai.yaml)
│   ├── gemini-*-template.*         #   Gemini CLI config + instructions
│   ├── vscode-*-template.*         #   VS Code / Copilot config + instructions
│   ├── cursor-*-template.*         #   Cursor config + rules
│   ├── kimi-*-template.*           #   Kimi Code config + instructions
│   ├── windsurf-*-template.*       #   Windsurf config + rules
│   ├── cline-*-template.*          #   Cline config + rules
│   ├── opencode-*-template.*       #   OpenCode config + instructions
│   ├── launchd-*.plist             #   macOS scheduled task agents
│   └── com.b12.graph-enrich.plist  #   launchd plist for graph enrichment
├── templates/
│   └── user-profile.md             #   User profile template
├── dashboard/
│   └── dashboard.html              #   Web dashboard frontend (Cytoscape.js graph)
├── benchmarks/
│   └── locomo/                     #   LoCoMo: ways to store and search, compared
├── docs/
│   ├── architecture.md             #   Detailed architecture documentation
│   ├── session-summary-identity-policy.md # Summary identity, audit, retention, migration gates
│   └── setup.md                    #   Step-by-step installation guide
├── AGENTS.md                       #   Codex agent instructions (auto-deployed)
├── install.sh                      #   One-command installer
├── check.sh                        #   Pre-commit validation script
├── CHANGELOG.md                    #   Version history
├── package.json                    #   project metadata (private, not published)
└── package-lock.json               #   npm lockfile
```

## Configuration

### MCP Server (`~/.claude.json`)

The B12 MCP server is a custom MCPServer/FastMCP-compatible server (`b12_mcp_server.py`) that replaces the old `mcp-memory-service`. It supports MCP Python SDK v1 and v2 and runs in a dedicated Python venv at `~/.local/b12-venv/`.

Environment variables:
- `MCP_EMBEDDING_MODEL` — sentence-transformer model name (default: `BAAI/bge-m3`; 1024-dim multilingual cls-pooled)
- `B12_EMBED_BACKEND` — `sentence-transformers` (default) or `gguf` (requires `llama-cpp-python`)
- `B12_EMBED_GGUF_PATH` — absolute path to a BGE-M3 GGUF file when `B12_EMBED_BACKEND=gguf`
- `B12_MAX_INJECT_TOKENS` — per-turn injection cap (default `800`, char proxy)
- `B12_MAX_SESSION_TOKENS` — cumulative per-session injection cap (default `80000` = ~8% of 1M)
- `B12_MEMORY_SEARCH_DAEMON_QUEUE_TIMEOUT` — max seconds `memory_search` waits behind another embed-daemon operation before falling back to FTS (default: `2`)
- `MCP_MAX_RESPONSE_CHARS` — max chars in search results (default: `40000`)

### Hooks (Claude Code `settings.json`)

Ten lifecycle hook events and one for telemetry (InstructionsLoaded) are configured via `config/settings-template.json`. The installer merges this into your `settings.json` automatically: it replaces only B12's own hook entries and keeps hooks that other tools added. See `docs/setup.md` for manual configuration.

### Multi-setup

If you run multiple Claude Code setups (e.g., personal + work):
- **MCP server** is global (configured in `~/.claude.json`)
- **Hooks** are deployed to `~/.B12/hooks/` (shared location)
- **Database** is shared — memories from any project are available everywhere
- **Session summaries** are per-project, so they don't overwrite each other
- **Hook config** needs to be in each setup's `settings.json`
- **Install**: `./install.sh --all` handles all setups. It skips `~/.claude-*` folders that hold nothing Claude Code creates (for example a transcript archive).
- **Opt out**: an empty `.b12-ignore` file in a setup directory makes every install mode skip it, including the default `~/.claude` and an explicit target directory
- **Drift auto-fix**: `./install.sh --all --fix-drift` auto-registers B12 on any detected non-Claude platform (Codex/Gemini/Kimi/Cursor/Windsurf/OpenCode/Grok) whose MCP config is missing a B12 entry. Default behavior remains warn-only — `--fix-drift` is opt-in.

### Environment variables

| Variable | Controls | Default | Example |
|----------|----------|---------|---------|
| `B12_DATA_DIR` | Data/state: summaries, staging, logs | `~/.B12` | `~/.B12-work` |
| `B12_HOOK_DIR` | Hook code: script imports, embed daemon | `~/.B12/hooks` | (rarely needed) |
| `B12_WORK_PATTERN` | Work setup detection pattern | (none) | `mycompany` |
| `B12_IDLE_TIMEOUT_SECONDS` | SessionEnd idle-timeout skip threshold (seconds). When the SessionEnd `.reason` is not `clear` / `logout` / `prompt_input_exit` AND the transcript mtime is older than this, the hook short-circuits before heavy extraction — `idle_skip:true` is logged to `sessions.jsonl`. Set to `0` to disable. | `1800` (30min) | `3600` / `0` |
| `CONTINUE_GLOBAL_DIR` | Continue.dev settings directory override (Continue CLI honors this for `~/.continue/settings.json`). `install.sh --continue` writes hooks to `$CONTINUE_GLOBAL_DIR/settings.json` when set. | `~/.continue` | `~/.continue-work` |
| `B12_MCP_IDLE_TIMEOUT` | MCP daemon: cancel a client connection idle longer than this (seconds). **Disabled by default (`0`)**: closed and killed proxies clean up after themselves via socket EOF, and the proxy of a session that is only idle would connect again at once. | `0` (disabled) | `1800` |
| `B12_MCP_MAX_CONN` | MCP daemon: max concurrent client connections; evicts the most-idle one when exceeded. Emergency backstop only — eviction uses the same client-visible cancel path, so keep it well above realistic concurrency. `0` disables the cap. | `256` | `512` |
| `B12_MCP_PROXY_RECONNECT` | Stdio proxy: when the daemon socket drops mid-session (daemon restart/redeploy, RSS-guard `os._exit`, `MAX_CONN` eviction, crash) while the host is still alive, transparently re-dial the daemon and replay the cached `initialize` handshake so the host never sees a disconnect. While the daemon stays away the proxy keeps trying for as long as the session is open. It exits, with the reason on stderr, when the daemon comes back with another protocol version or other capabilities, or when one message of the host is longer than 16 MiB. `0` reverts to legacy exit-on-EOF. | `1` (enabled) | `0` |
| `B12_MCP_RECONNECT_BUDGET` | Stdio proxy: seconds that requests wait for the daemon to come back (capped backoff). After that each request gets an error at once that says B12 is away, and the proxy dials again every 3 seconds until the daemon answers. If the daemon is gone for good, connect B12 again (`/mcp` in Claude Code): it then runs in the session itself. Default outlasts one throttled launchd respawn (30s `ThrottleInterval`) plus a cold start. | `45` | `60` |
| `B12_INTERPRETER_CHECK_INTERVAL` | Long-lived MCP/embed daemons: seconds between checks that `sys.executable` still exists. If a Homebrew Python upgrade removes the running Cellar interpreter, daemons finish in-flight work and exit cleanly; launchd respawns MCP, while the next embedding need respawns embed. | `5` | `10` |
| `B12_MCP_WAL_CHECKPOINT_INTERVAL` | MCP daemon: seconds between `PRAGMA wal_checkpoint(TRUNCATE)` runs (keeps the WAL from growing unbounded on an idle daemon). `0` disables. | `300` (5min) | `600` |
| `B12_MCP_READ_POOL` | MCP server: number of worker threads (and thread-owned SQLite read connections) that serve reads off the event loop, so a slow query on one tab never blocks the others (WAL → concurrent readers). Writes always go through a single serialized writer thread (no knob). `0`/unset auto-sizes to `max(4, min(8, cpu_count))`. | `0` (auto) | `4` / `16` |
| `B12_MEMORY_SEARCH_DAEMON_QUEUE_TIMEOUT` | MCP `memory_search`: seconds to wait for the single embed-daemon queue before returning existing FTS results (hybrid) or a fail-soft empty result (semantic-only). This does not shorten an in-flight daemon request or affect store/embed operations. | `2` | `1` / `5` |
| `B12_SEARCH_COLLAPSE` | MCP `memory_search`: fold near-identical hits (cosine ≥ 0.95, same type and `proj:` tags) under the best-ranked one and list their ids, instead of showing each. `0` shows every hit separately. | `1` (enabled) | `0` |
| `B12_WRITE_TIME_MERGE` | Write-time semantic merge: append a new memory to its nearest same-type neighbour (cosine > 0.85) as a `• ...` line instead of storing it as its own row. Off by default because the rule ignored projects and lost each fact's date; exact duplicates still collapse by content hash. | unset (off) | `1` |

#### Memory-safety guards

These bound the long-lived daemons so that no leak can exhaust machine RAM (see [CHANGELOG](CHANGELOG.md) — the 2026-06 OOM fix). `getrusage`-based; effective on macOS, where `RLIMIT_AS` / `ulimit -v` are **not** enforced.

| Variable | Controls | Default | Example |
|----------|----------|---------|---------|
| `B12_EMBED_MAX_RSS_MB` | Embedding daemon: log + exit (cleanly; next session respawns) if peak RSS exceeds this. Generous — BGE-M3 resident is ~2-4 GB — so it trips only on a genuine leak. `0` disables. | `6144` | `8192` |
| `B12_MCP_MAX_RSS_MB` | MCP daemon: log + exit (launchd respawns) if peak RSS exceeds this. `0` disables. | `2048` | `4096` |

> **`ulimit -v` note:** on **Linux** a per-shell `ulimit -v 8388608` (≈8 GB) is a cheap belt-and-suspenders cap for any shell that launches B12. On **macOS** `ulimit -v` reports `unlimited` and is not enforced — the in-process `getrusage` guards are the effective protection there.

#### LLM extraction (opt-in, default off)

The LLM extraction subagent runs at SessionEnd in a detached background process and writes through the same `merge_or_insert` path as regex extraction. Default-off; set `B12_LLM_PROVIDER` to enable. Selecting a remote provider such as `anthropic` sends the configured transcript chunk to that provider; use `none` (the default) for no LLM calls, or a local `ollama` endpoint to keep extraction local.

| Variable | Controls | Default | Example |
|----------|----------|---------|---------|
| `B12_LLM_PROVIDER` | Provider selector. `none` disables LLM extraction entirely. | `none` | `anthropic` / `ollama` / `none` |
| `B12_LLM_MODEL` | Override provider's default model id. | provider default | `claude-haiku-4-5-20251001` / `qwen2.5:1.5b` |
| `ANTHROPIC_API_KEY` | Required when provider is `anthropic`. Never logged. | (unset) | `sk-ant-…` |
| `OLLAMA_HOST` | Ollama HTTP endpoint. Used when provider is `ollama`. | `http://127.0.0.1:11434` | `http://localhost:11434` |
| `B12_LLM_TIMEOUT_S` | Background per-call timeout. Hook is already done; this only protects the detached worker. | `60` | `90` |
| `B12_LLM_MAX_MEMORIES` | Hard cap on memories returned per call. | `10` | `5` |
| `B12_LLM_TRANSCRIPT_CAP_CHARS` | Transcript chunk sent to the LLM. Ollama auto-caps at 25K when this is unset. | `50000` (Anthropic) / `25000` (Ollama) | `30000` |
| `B12_LLM_MAX_TOKENS` | Output-token cap for the extraction call (floor 256). The default comfortably covers `B12_LLM_MAX_MEMORIES` × ~700 chars; raise it if the error log shows truncated JSONL (`stop_reason=max_tokens`). | `4096` | `8192` |

Failure modes are silent: API outage, rate limit, missing key, or malformed output all log to `~/.B12/memory-logs/llm-extraction-errors.log` and the hook still exits 0. LLM-written memories carry `tag:llm-extracted` and `metadata.extraction_method=llm-<provider>` for downstream filtering.

**Important:** `B12_DATA_DIR` and `B12_HOOK_DIR` are separate by design. Data can be per-setup while hook code stays shared. Set them in your setup's `settings.json`:
```json
{
  "env": {
    "B12_DATA_DIR": "~/.B12-work"
  }
}
```

### Context injection limits

SessionStart injects behavioral instructions + variable data (profile, session summary, project memories, etc.). A hard cap of **6000 characters** prevents context bloat. The optional parts are added in the order of their value (feedback digest, Cursor rules, project memories), and one that does not fit is left out as a whole.

## How Memory Works

**Session start** — the SessionStart hook loads your user profile, last session's summary, and the latest memories somebody stored on purpose for this project. All of this is injected as `additionalContext`.

**During conversation** — every user message triggers the retrieval hook. It shows memories that share a name with the message and mean something similar, and nothing when none fits; for anything else the assistant can call `memory_search`. The PreToolUse hook ensures every `memory_store` call has proper scope tags.

**One policy in every tool** — the session-start text, the skills, the templates for each tool and the MCP server give the assistant the same rules, word for word from `config/memory-policy.md`. It treats the conversation and the project files as authoritative and searches only for history that is in neither. It stores without being asked when something is settled that a later session will need and that no rule file, memory note or repository holds: a decision, a correction, a lasting fact, one entry each, with reason and date. There is no search at the start and no summary at the end of a session.

**Daemon self-heal** — long-lived daemons detect when a package-manager upgrade removes their on-disk Python executable. MCP stops accepting new work, drains active requests, exits, and is restarted by launchd; embed exits after its current request and the retrieval hook starts a replacement on demand. `b12 health` reports any running daemon pinned to a missing or version-mismatched interpreter with the exact restart command.

**Session end** — the SessionEnd hook parses the full transcript, extracts decisions/errors/learnings/preferences using regex patterns (English + Turkish), generates embeddings in the background, and stores micro-memories with write-time dedup.

**Between sessions** — scheduled tasks run daily backup, consolidation (strict near-duplicate dedup, at most 100 per run), and weekly quality audits. Unused memories decay in strength (-0.05/week), while frequently accessed ones strengthen (+0.2 per retrieval). After about 14 weeks without use a memory leaves the search and the texts that sessions are shown. It stays in the store, and memories marked as important never leave the search.

## Memory Layers

| Layer | What | Where | Best for |
|-------|------|-------|----------|
| **MEMORY.md** | Built-in auto-memory | `~/.claude/projects/*/memory/` | Stable project knowledge |
| **B12 MCP Server** | Semantic search DB | Platform app-data `mcp-memory/sqlite_vec.db` (see note below) | Detailed learnings, decisions |
| **Smart hooks** | Lifecycle automation | `~/.B12/hooks/` | Glue between all layers |
| **Session summaries** | Per-project latest + history | `~/.B12/memory-summaries/` | Short-term continuity |
| **User profile** | Persistent identity | `~/.B12/projects/*/memory/user-profile.md` | Personalization |
| **Working Memory** | Conversation momentum | `~/.B12/state/working-memory-<session>.json` | Post-compaction recovery |

> **Note:** The semantic SQLite DB is not controlled by `B12_DATA_DIR`; the MCP server uses the platform `mcp-memory/sqlite_vec.db` location (`~/Library/Application Support/mcp-memory/sqlite_vec.db` on macOS, `~/.local/share/mcp-memory/sqlite_vec.db` on Linux, `%USERPROFILE%/AppData/Local/mcp-memory/sqlite_vec.db` on Windows). `B12_DATA_DIR` controls summaries, staging, and logs.

## Releases

B12 uses manual, owner-gated releases via [`scripts/release.sh`](scripts/release.sh) and hand-curated notes in [`CHANGELOG.md`](CHANGELOG.md). There is no `semantic-release`, `release-please`, `changesets`, or auto-publish release bot. Conventional-commit-style prefixes are kept for human triage only; see [`docs/releasing.md`](docs/releasing.md).

Dependency update PRs are review-gated too: Dependabot can suggest updates, but nothing is auto-merged.

## Changelog (recent)

### v11.89.3 (2026-12-28)

- Values of more than about 16,000 characters without a blank stayed readable in the OpenCode plugin. Apart from rare ones with thousands of commas or quotes they are hidden now. With OpenCode, run the installer again with `--opencode`. See [CHANGELOG.md](CHANGELOG.md) for details.

### v11.89.2 (2026-12-28)

- Since v11.89.1 one kind of text could keep the scrubber busy for ever: the first line of a private key file together with a long row of digits. That is repaired, and a `0x` address after the name of a secret is covered again. Run the installer again soon, with the flags of the tools you use. See [CHANGELOG.md](CHANGELOG.md) for details.

### v11.89.1 (2026-12-28)

- Small gaps of v11.89.0: a sentence about the first line of a key file no longer cuts the summary of its session, a key in italics is covered, and the address of a contract stays readable. Of two copies of a memory the one that is still in the search is kept. Run the installer again; with OpenCode, add `--opencode`. See [CHANGELOG.md](CHANGELOG.md) for details.

### v11.89.0 (2026-12-27)

- What you mark as important stays in the search for good and is found when it is old; everything else leaves the search after about 14 weeks without use. What a session has worked out reaches the store also when several end together, and each sentence once. A session keeps B12 while its server starts anew. Run the installer again with the flags of the tools you use. See [CHANGELOG.md](CHANGELOG.md) for details.

### v11.88.1 (2026-12-27)

- B12 works in Grok now: run `./install.sh --grok` once. Sessions that end at the same time keep their own summaries, and the note for the next session is that of the session that worked last. More kinds of passwords and keys stay out of the memory; with OpenCode, run `./install.sh --opencode` once for that. See [CHANGELOG.md](CHANGELOG.md) for details.

### v11.88.0 (2026-12-27)

- `memory_forget` hides, forgets and erases what it says, also for the session you are in. The OpenCode plugin loads now and stores whole sentences: run `./install.sh --opencode` once. A session starts with what you stored on purpose for its project, and quoted words are no longer taken for your own. See [CHANGELOG.md](CHANGELOG.md) for details.

### v11.87.0 (2026-12-27)

- Codex sessions get their notes back after a compaction too, and in Claude Code these notes are as new as the compaction. A starting session no longer kills the background work of others, and version 2 of the MCP SDK works. See [CHANGELOG.md](CHANGELOG.md) for details.

### v11.86.4 (2026-12-26)

- After a compaction a session gets its own notes back: your last requests, how the last reply opens, open work and its question. Most of the time this section was empty. See [CHANGELOG.md](CHANGELOG.md) for details.

### v11.86.3 (2026-12-26)

- A new session is told what you asked last, how the last session ended and what is really open. The false alarms about empty searches are gone, and a password in Markdown or JSON is redacted. See [CHANGELOG.md](CHANGELOG.md) for details.

### v11.86.2 (2026-12-26)

- `memory_search` keeps its full results after many memories were hidden. See [CHANGELOG.md](CHANGELOG.md) for details.

### v11.86.1 (2026-12-26)

- The raw output of failed commands is no longer stored as a memory. The first sentence under a drawn title line is captured. See [CHANGELOG.md](CHANGELOG.md) for details.

### v11.86.0 (2026-12-26)

- The prompt hook shows only memories that belong to the prompt, and nothing when none does. It needs the embed daemon now.
- Automatic capture stores whole statements instead of the piece around a matched word.
- One memory policy in every tool: search only for history that is not at hand, store what is settled and recorded nowhere else.
- The installer leaves linked files alone (`B12_FOLLOW_LINKS=1` writes through links) and no longer breaks hooks that run during an upgrade. See [CHANGELOG.md](CHANGELOG.md) for details.

### v11.85.1 (2026-12-17)

- Antigravity CLI installs a single global `B12` MCP server while the `b12` plugin provides hooks and `trigger: always_on` rules, avoiding duplicate `B12` / `b12_B12` servers; health checks and `install.sh` now validate hooks-only plugins and `agy plugin list --json`. See [CHANGELOG.md](CHANGELOG.md) for full details.

### v11.85.0 (2026-12-14)

- Search groups near-identical results without deleting memories. Similar new memories stay separate by default.
- SessionStart reports health issues and can backfill missing embeddings in the background.
- Nightly consolidation limits deduplication and keeps memory text out of its automatic report.
- The installer and package now support Sentence Transformers 6. See [CHANGELOG.md](CHANGELOG.md) for details.

### v11.84.0 (2026-10-22)

- Codex searches B12 only for missing cross-session history or an explicit memory request; the hooks own session start and end.
- Codex has its own `b12-memory` skill in `~/.agents/skills`, limited to Codex.
- The installer leaves a `b12-memory` skill that B12 did not write, or one you changed, untouched.

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.83.1 (2026-10-21)

- Hook output reaches Claude Code again: watchdogs and background workers no longer hold the host's pipes open.
- Memories without a type show as `[general]` everywhere and are no longer dropped by type filters.
- `install.sh` keeps other tools' hooks and honors a `.b12-ignore` opt-out.

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.83.0 (2026-08-17)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.82.1 (2026-08-14)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.82.0 (2026-08-09)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.81.5 (2026-07-20)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.81.4 (2026-07-20)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.81.3 (2026-07-13)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.81.2 (2026-07-10)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.81.1 (2026-06-27)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.81.0 (2026-06-27)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.80.3 (2026-06-27)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.80.2 (2026-06-24)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.80.1 (2026-06-24)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.80.0 (2026-06-23)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.79.0 (2026-06-23)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.78.0 (2026-06-23)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.77.0 (2026-06-23)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.76.0 (2026-06-20)

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

### v11.75.0 (2026-06-20) — Public-release hardening + concurrency + smarter aging

- **Importance/reinforcement-modulated aging** — valuable old memories stay discoverable (importance + reuse slow the FSRS decay curve), consistently across MCP, the retrieval hook, and the OpenCode plugin (#113, #114).
- **BB1 per-connection SQLite** — concurrent reads + a single serialized writer thread; multi-tab contention and event-loop blocking eliminated (#108, #109).
- **Going-public hardening** — PII/secret scrub on every write path, internal-doc removal + privacy rules across all git surfaces, dependency-bound pinning, manual hand-curated releases (semantic-release removed) (#93, #97, #100, #105).
- See [CHANGELOG.md](CHANGELOG.md#v11750--2026-06-20) for the full v11.75.0 notes.

### v11.47–v11.52 (2026-05-19) — Polyglot Cleanup + Self-Improve

- **C13 — 24h smoke harness** (`scripts/b12_smoke.sh` + `install.sh --smoke-cron`): opt-in cron job drives `memory-session-start.sh` + `memory-retrieval.sh` against every detected `~/.claude*` setup, flagging damaged installs (all-setups-missing → exit 1). Crontab-only, fully reversible via `--smoke-cron-uninstall`.
- **C14 — exact-KNN recall over `memory_embeddings`** (`scripts/embed_daemon.py` + `[recall.ann]` in `~/.B12/config.toml`): `sqlite-vec` `MATCH` recall that bypasses the LIMIT-500 full-scan cap once `COUNT(*) FROM memory_embeddings >= threshold_count`. **Enabled by default** with `threshold_count = 500` since the 2026-06-19 A/B (`benchmarks/ann_ab_test.py`) — `MATCH` is exact brute-force KNN over normalized vectors, so it reproduces the full-table cosine ranking exactly (overlap@5 = 1.00) while the old LIMIT-500 path matched the true ranking only ~15% of the time. 30× oversample absorbs soft-delete + skip_ids + threshold attrition before falling through to full-scan.
- **SubagentStart per-agent recall** (`hooks/memory-subagent-start.sh` + `memory-team-create.sh` + `memory-session-start.sh`): `memory-team-create.sh` writes `~/.B12/state/team-<id>.json` on `TeamCreate` PostToolUse; `memory-session-start.sh` matches `CLAUDE_CODE_AGENT_ID` against `.members[]` and injects a TEAMMATES block when a teammate starts; `memory-subagent-start.sh` performs task-scoped recall with cold-daemon FTS5 fallback.
- **Cursor MDC + PageRank in SessionStart** (`scripts/cursor_mdc.py` + `scripts/file_pagerank.py`): SessionStart now surfaces `.cursor/rules/*.mdc` Auto-Attached rules whose `globs` match active files, plus the top-N files by PageRank over the project's `.py`/`.ts`/`.tsx`/`.js`/`.jsx` import graph (24h cache + git HEAD invalidation).
- **Continue.dev integration** (`install.sh --continue` + `config/continue-mcp-template.yaml` + `config/continue-instructions-template.md`): MCP server registration + behavioral rules + `transcript_adapter._parse_continue()` for single-file JSON sessions under `~/.continue/sessions/`.
- **Cline hooks** (`config/cline-hooks/{TaskStart,UserPromptSubmit,PreCompact}` → `~/Documents/Cline/Hooks/`): TaskStart ≡ Claude Code SessionStart(source=startup); UserPromptSubmit delegates to `memory-retrieval.sh`. Output `{cancel: false, contextModification: ...}` (camelCase wire key, verified against `cline/cline:src/core/hooks/templates.ts`). PreCompact is a passive placeholder until Cline upstream finalizes the `.transcript_path` shape.
- **Codex cloud_exec / cloud_apply ingestion** (`scripts/codex_session_end.py`): `_extract_cloud_tasks(info)` pairs `cloud_exec` with `cloud_apply` by `cloud_task_id` and emits `{cloud_task_id, task, status, files, branch}` rows. Gated on `B12_CODEX_CLOUD_INGEST` (default off).

### v11.42+ (2026-05-18) — Claude Code v2.1.139+ hook coverage

- **`UserPromptExpansion` hook** (`memory-prompt-expansion.sh`) —
  detects native `/goal <condition>` and `/goal clear|stop|off`
  expansions, persists active-goal text to
  `~/.B12/state/active-goal-<sid>.txt`, and writes goal-start /
  goal-end memories into the checkpoint buffer with score=9 (decision
  category). `/plan`, `/memory`, `/clear`, `/resume`, `/branch`
  expansions are logged to `~/.B12/memory-logs/slash-commands.jsonl`
  for future analysis.
- **`SubagentStop` hook** (`memory-subagent-stop.sh`) — captures
  subagent responses (Agent tool, `/batch`, Explore/Plan/general-purpose)
  as candidate memories before they vanish from parent context. Tags
  with `[subagent:<type>]` prefix so future retrieval can distinguish
  who said what. Caps at 4 candidates per subagent return. Claude Code's
  own helpers, which have no type, are not stored.
- **`Stop` hook** (`memory-turn-end.sh`) — scans the assistant's
  end-of-turn response text for decision / learning / error / preference
  / correction patterns and queues matches into the existing
  checkpoint buffer. Captures commentary that `PostToolUse` never sees.
- **`PostToolUseFailure` hook** (`memory-tool-failure.sh`) — records
  failed tool calls (Bash, Edit, Write, WebFetch, MCP) as high-importance
  error memories. Skips noise sources (Read / Glob / Grep failures).
  Removed in v11.86.1: raw command output is not a memory.

### v11.7 (2026-03-03) — Tier 3: Stemming, Health Report, Gemini Hooks, MCP Resources

- **Porter stemming FTS5** — `memory_fts_stemmed` table with `tokenize='porter unicode61'` for morphological matching
- **B12 Health Report** — `scripts/b12_health_report.py` with 8 sections, health score 0-100, and recommendations
- **Gemini CLI hooks** — adapter scripts in `hooks/gemini/` give Gemini CLI full B12 hook integration
- **MCP Resources** — 4 `b12://` resources for protocol-standard context access (stats, profile, health, project context)
- **Migration script** — `scripts/migrate_stemmed_fts.py` backfills stemmed FTS from existing memories

### v11.6 (2026-03-03) — LoCoMo Benchmark & Code Review

- **LoCoMo operationalization** — retrieval evaluation with MRR, NDCG, regression detection
- **17 code review fixes** — crash/data-loss, dashboard, correctness, and performance improvements
- **Content hash centralized** — `shared_patterns.content_hash()` eliminates hash mismatch across modules
- **N+1 query fix** — batch DB fetch in surfacing engine
- **Path traversal protection** — export paths restricted to `~/.B12/exports/`

### v11.5 (2026-03-03) — Web Dashboard

- **Web Dashboard** — Flask backend + Cytoscape.js frontend for visual memory graph browsing
- **Memory statistics** — real-time counts, type distribution, graph edges

### v11.1–v11.4 (2026-03-03) — Consolidation, Extraction, Surfacing, Export

- **Smart consolidation engine** — dedup groups, merge candidates, NLI contradiction detection
- **Enhanced session-end extraction** — 4 new memory patterns + `memory_refine` MCP tool
- **Proactive memory surfacing** — context-aware injection on file opens and errors
- **Memory export/import** — portable `.b12` format for backup and migration

### v11.0 (2026-02-28) — Audit, i18n & Cross-Platform Verification

- **BM25 scoring corrected** — MCP search results now rank correctly (was inverted)
- **Spaced repetition in MCP search** — strength boost works on all platforms, not just Claude Code hooks
- **`valid_until` + `deleted_at` support** in `memory_store` and `memory_update`
- **Ghost memory fix** — re-storing soft-deleted memories now works
- **i18n verified** — Turkish, Japanese, Chinese, Korean, Russian store + search
- **Cross-platform verified** — Claude → Gemini → Codex chain tested
- **40+ audit findings** fixed across 3 independent auditor rounds
- **Concurrent multi-CLI** — busy_timeout increased to 30s for parallel access

### v10.5 (2026-02-26) — Multi-Platform Support

- **7 new platform integrations**: Gemini CLI, VS Code/Copilot, Cursor, Kimi Code, Windsurf, Cline, OpenCode
- Each platform gets its own `--flag` for install.sh (`--gemini`, `--vscode`, `--cursor`, etc.)
- Shared `inject_b12_section()` helper eliminates duplicated marker-injection code
- All platforms share the same SQLite database — cross-platform memory
- 14 config templates in `config/` for MCP configs + instruction files
- Fixed Cursor tool naming bug (single → double underscore)

### v10.0 (2026-02-20) — Custom MCP Server & Documentation Overhaul

- **Replaced mcp-memory-service** with `b12_mcp_server.py` — custom FastMCP server, 400 lines vs 804MB pipx package
- **MCP server renamed** from `"memory"` to `"B12"` in all configs
- **Tool names**: `mcp__memory__*` → `mcp__B12__*`
- **Embed daemon** (`embed_daemon.py`) — background process handles all ML ops via Unix socket
- **B12 pill notifications** — visible inline indicators for memory operations
- **Documentation overhaul** — README, setup guide, and architecture docs fully updated
- See [CHANGELOG.md](CHANGELOG.md) for full history

### v9.1 (2026-02-16) — MCP SDK Validation Fix

- Patched intermittent `memory_store` validation error from MCP SDK

### v9.0 (2026-02-16) — mcp-memory-service v10.13.0 Migration

- B12 hooks fully independent of server-side code
- Native FTS5 migration for existing databases

See [CHANGELOG.md](CHANGELOG.md) for the complete version history (v1–v10.0).

## License

MIT
