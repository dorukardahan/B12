# B12 Architecture

## Design principles

1. **Local-first**: All data stays on the user's machine. No cloud dependencies.
2. **Zero manual effort**: The user never needs to say "save this" or "search memory."
3. **Low overhead**: Hooks are fast shell scripts. Memory search adds minimal latency.
4. **Cross-project**: A single database serves all projects. Tags enable filtering.
5. **Recoverable**: After a compaction the session gets its last requests and the state of the work back.
6. **Session-aware**: Each session's summary carries forward to the next one.
7. **Self-improving**: Unused memories decay, frequently accessed ones strengthen.
8. **Secure**: User inputs in hook SQL queries are sanitized (keyword stripping, hex-only hashes, alphanumeric project names). The MCP server uses parameterized queries.

## System layers

### Layer 1: Native Auto Memory (built-in)

Claude Code's built-in memory system:
- `MEMORY.md` — first 200 lines loaded into every session's system prompt
- Topic files — referenced from MEMORY.md, loaded on demand
- Path: `~/.claude/projects/<project-hash>/memory/`
- Best for: Stable, high-level project knowledge (current state)

### Layer 2: B12 MCP Server (`b12_mcp_server.py`)

Custom MCPServer/FastMCP-compatible server providing 13 memory tools and 4 MCP resources on MCP Python SDK v1 and v2. Replaces the old `mcp-memory-service` (pipx) with a server that delegates ML operations to a background embed daemon via Unix socket.

- **Tools** (13): `memory_store`, `memory_search`, `memory_update`, `memory_delete`, `memory_forget`, `memory_quality`, `memory_session_context`, `memory_consolidate`, `memory_refine`, `memory_surface`, `memory_export`, `memory_import`, `memory_dashboard`
- **Resources**: `b12://context/project/{name}`, `b12://stats`, `b12://profile`, `b12://health`
- **Database**: SQLite + sqlite-vec (local file)
- **Embeddings**: BGE-M3 (BAAI/bge-m3, 1024-dim, multilingual, cls pooling) via `embed_daemon.py` (runs locally, no API). Override via `MCP_EMBEDDING_MODEL`. Opt-in Q8_0 / Q4_K_M GGUF: set `B12_EMBED_BACKEND=gguf` + `B12_EMBED_GGUF_PATH=...`.
- **Runtime self-heal**: both long-lived daemons periodically verify that `sys.executable` and the binary the OS reports for their own process (`/proc/<pid>/exe` on Linux, `proc_pidpath` on macOS) still exist. This catches Homebrew patch upgrades that delete the old versioned Cellar interpreter while processes continue running from memory. macOS cannot name a binary that was deleted after launch, so `process_executable_path()` then returns the last path it saw for its own process, or `/(deleted executable)` for another PID, instead of falling back to the venv launcher that is still on disk. MCP closes its listener, drains in-flight JSON-RPC requests, and exits for launchd `KeepAlive` respawn; embed exits after its current request and is restarted asynchronously by the next retrieval need. The health CLI also compares each running daemon's interpreter path/version with the B12 venv.
- **Search**: FTS5 hybrid — BM25 keyword + vector cosine + optional porter stemming. `memory_search` bounds only its wait for the serialized embed-daemon queue (`B12_MEMORY_SEARCH_DAEMON_QUEUE_TIMEOUT`, default 2s); on queue timeout hybrid mode immediately keeps its FTS results, while semantic-only mode fails soft. Store/embed operations retain the full queue wait and in-flight socket budget.
- **FTS5 tables**: `memory_fts` (unicode61, exact match), `memory_fts_stemmed` (porter unicode61, morphological), `memory_content_fts` (trigram, legacy)
- **Scoring**: Effective-stability decay-aware — combines retention, importance, relevance, and strength; importance and reinforcement flatten the aging curve
- **Dedup**: exact duplicates collapse by content_hash; semantic append-merge (cosine > 0.85) is opt-in via `B12_WRITE_TIME_MERGE=1`
- **Graph**: Association-based memory connections
- **Backup**: Daily WAL-safe backups with 7-day rotation
- **Location**: Database at `~/Library/Application Support/mcp-memory/sqlite_vec.db` (macOS)
- Best for: Detailed learnings, decisions, patterns that need semantic search

### Layer 3: Smart hooks (automation glue)

Shell scripts that fire at key lifecycle points:

```
Session lifecycle:

[SessionStart] ─── startup/resume ──> Inject: user profile
       |                                + last session summary
       |                                + scope instructions
       |                                + latest memories of the project
       |                                + feedback alerts
       v
[UserPromptSubmit] ─── every prompt ──> Memories that share a name with the
       |                                 prompt and mean something similar,
       |                                 or nothing
       v
[PreToolUse] ─── memory_store ────────> Auto-inject scope tags
       |                                 (proj:<name>, user:<setup>)
       v
[Claude works] ─── uses memory MCP ──> Stores/retrieves silently
       |            tools as needed
       v
[PostToolUse] ─── memory tools ───────> Log usage patterns (feedback)
       |       ─── file tools ────────> Track active/modified files
       v                                 (Working Memory)
[PreCompact] ──── auto/manual ────────> Store the best statements
       |                                 (decisions, errors, learnings)
       v
[SessionStart] ─── compact ───────────> Notes from the transcript
       |                                 + Working Memory (files, patterns)
       v
[SessionEnd] ──── any reason ─────────> Structured extraction:
                                          decisions, errors/fixes,
                                          learnings, preferences
                                        + micro-memory via write-time merge
                                        + background embedding
                                        + session metadata logging
```

### Layer 4: Session summaries (continuity bridge)

Per-project markdown files that bridge between sessions:
- `~/.B12/memory-summaries/{project}-latest.md` — last session's summary
- `~/.B12/memory-summaries/{project}-history.md` — rolling last 5 sessions
- Separated by `<!-- SESSION_BREAK -->` markers
- Loaded by SessionStart into the next session's context
- Best for: Short-term continuity ("what did we do last time?")

### Layer 5: User profile (persistent identity)

A markdown file in the project memory directory:
- `~/.B12/projects/<project-hash>/memory/user-profile.md`
- Contains: communication style, preferences, work context, learned patterns
- You maintain it; a preference that Claude learns becomes a memory with the tag `user:pref`
- Loaded by SessionStart if updated within last 7 days (lazy loading)
- Best for: Personal context that makes Claude feel like a consistent collaborator

### Layer 6: Working Memory (conversation momentum)

Tracks the files and patterns you're actively working with:
- `~/.B12/state/working-memory-<session>.json`, one for each session
- Populated by PostToolUse hook on Read/Edit/Write/Glob/Grep
- Loaded by SessionStart after context compaction
- Contains: active files (read), modified files (edited/written), search patterns. A file of the project stands there with its path in it. Files below `/tmp` and the `tool-results` folders of the host are left out
- Expires after 2 hours
- Best for: Maintaining context about "what was I just doing?" after compaction

## Hook design details

### SessionStart hook (v5)

**Purpose**: Prime Claude with full context — user identity, last session, memory instructions, and the latest memories of the project.

On `startup` or `resume`:
1. Detects setup context (personal vs work) from path patterns
2. Loads `user-profile.md` if recently updated (within 7 days)
3. Loads the note of the last session: `{project}-handoff.md` of the last 24 hours, or `{project}-latest.md` (or the last session of any project when this one has no notes). A session that is resumed is not told of itself, because its conversation is loaded again, and a summary that an old version wrote with "User messages: 0" is left out
4. Loads feedback digest alerts (if recent)
5. Adds up to five memories of this project (`scripts/start_memories.py`): what was stored on purpose, the newest first, each with its date and none twice. Sentences a hook picked up are left out, because without their context they read like work going on now. Blind readers compared this list with the former one (important memories that carry the tag or only mention the name of the project, and two for all projects) at 20 real starts: 17 votes to 2. The start hook of Codex and the OpenCode plugin show the same list. In a subfolder the memories of the project it belongs to count as well
6. Combines everything with the memory policy (`config/memory-policy.md`) and the tags of this project. After a compaction the same text comes again. `tests/test_memory_policy.py` checks that the hook, the skills, the templates of all tools and the MCP server state this policy word for word
7. Adds the optional parts in the order of their value: alerts, Cursor rules, these memories. One that would make the text longer than 6000 characters is left out as a whole
8. Outputs as `additionalContext` JSON

On `compact`:
1. Makes the notes of this session from its transcript (`scripts/session_note.py`): the last ten requests of the user, how the last reply opens, the work it names as open, the question it ends with, and the changed files that still exist. The latest three requests get most room (800, 500 and 400 characters), because a condition or the next step often stands at the end; older ones get 200, and all together 2,200. The middle of a request is never cut out: two halves read like one sentence the user never said, and two blind readers of 24 pairs found that form worse. This happens here and not in the PreCompact hook, because Claude Code may prepare a compaction long before it happens: in 10 of 222 real ones it did, up to 44 minutes, and 9 of these notes held an old reply
2. Loads Working Memory (active/modified files, search patterns)
3. If there are notes: injects them + Working Memory. When they do not fit into the 6000-char cap beside the instructions, whole lines are cut at their end. The most important lines stand first, the latest before older ones
4. Adds the memories of the project, if they fit
5. Empties the list of memories that the session has seen, and its token count: they went with the old context and may be shown again. When a subagent was compacted, the list stays

`memory-codex-session-start.sh` puts the same notes first when Codex has compacted a session, before a goal and the recent memories, because Codex takes only about 9,000 bytes. When the notes cannot be made, the reason is in `memory-errors.log` or `codex-hook-errors.log`.

**Performance**: a direct SQLite query for the memories (0.1 s on a store of 20,000 rows, no embedding model needed). The notes of a transcript of 173 MB take 0.4 seconds.

**Vector safety net**: a memory without a vector is found by keyword search only. That happens when a writer stores it while the embed daemon is down, or on a path that cannot embed: the checkpoint hook's `python3` has no sqlite-vec, so its flush hands the rows it inserted to the venv (`embedding_backfill.py --hashes`). SessionStart also starts `embedding_backfill.py --if-due 3600 --limit 200 --wait-daemon 120 --quiet` detached, with all stdio closed and in its own session. The run:
- skips if `$B12_DATA_DIR/.embedding-backfill.last` is less than an hour old, and never runs twice at once (non-blocking `flock` on `.embedding-backfill.last.lock`)
- waits up to 120 s for the daemon to answer a `health` request (a leftover socket file is not enough), and does not touch the stamp if it never does
- embeds at most 200 rows in at most 60 s, ten per daemon call, and stores a vector only if the row still has the content that was embedded

### UserPromptSubmit hook (v7)

**Purpose**: show Claude the memories that belong to the prompt before it answers, and nothing when none does.

The hook asks the embed daemon one question (op `prompt_recall`, `scripts/prompt_recall.py`):

1. **Names.** A word of the prompt counts as a name of a memory when most memories do not have it and this memory writes it like a name: with a capital letter inside a sentence, with digits, as code, or joined by `-`, `_`, `.` or `/`. Words are compared without accents and by their first five letters, so `izmirdeki` finds `İzmir`. A rare name (in at most 3% of the memories) is looked up in all of them, a more common one (at most 20%, or 100 memories) only among the 300 nearest to the prompt.
2. **Meaning.** The score is the cosine between the memory and the sentences of the prompt that carry a name. It gets a little more for a memory stored with `memory_store`, for the same project and for a rare name, and a little less with age and in a prompt with many names. It has to reach 0.62.
3. **Left out**: session summaries, progress notes, expired rows, raw tool failures, half sentences from older automatic captures, copies that read the same or were cut off, and what this session has seen already.

At most three memories are shown, as `[type|date|src:session|imp:importance|proj:project] text`, with the date they were stored, because an old state reads like the present one. A similar meaning alone is not enough: on a real store the nearest memory scored about the same whether it fitted or not. Judged by hand on 101 real prompts, 13% of what the former keyword search showed belonged to the prompt; with this rule it is 86%, and a memory that was needed is found about as often as before.

Without the daemon, or while it loads the model, the hook shows nothing and starts the daemon for the next prompt. A daemon of an older version, or one that a job started with another embedding model, cannot answer: the hook asks it to stop, at most once in ten minutes, and the next prompt starts the right one. `./install.sh --health` asks the same question and warns. It skips prompts under 15 characters, slash commands, host notifications (`<task-notification>`) and the reports of subagents and teammates (`<agent-message>`, `<teammate-message>`), reads only the first and last 1,500 characters of a long one, and waits at most one second for the daemon. Further limits:

- **T1 per-turn cap** (~800 tokens, header included): only whole memories, as many as fit
- **T2 cumulative cap** (~80K tokens per session): logs to `memory-logs/token-budget-skips.jsonl` and shows nothing more
- **T3 dedup ledger** (`state/session-injected-<sid>.txt`): a memory, or a copy that reads the same, is shown once per session, and again after a compaction

Every lookup is logged as `hook_retrieval` in `memory-logs/feedback.jsonl`. Shown memories get an FSRS review in the background.

### PreToolUse hook (v1)

**Purpose**: Ensure every `memory_store` call has proper scope tags.

Process:
1. Intercepts `mcp__B12__memory_store` calls
2. Derives project name from CWD
3. Detects setup context (personal/work)
4. Puts all tags into `metadata.tags`, the only place where the server reads them, and adds `proj:<name>` and `user:<setup>` if missing. A list, a comma-separated text and the JSON text of a list all work; the server repairs older rows that hold such JSON text when it starts
5. Returns modified tool input

### PreCompact hook (v3)

**Purpose**: Store what the session settled before its details are lost to compaction.

Process:
1. Reads the replies in the last 3000 lines of the transcript
2. Takes the strongest matching statement of each reply, in whole sentences (see [Whole statements](#whole-statements)), and ranks them by category (decisions > errors > learnings, preferences)
3. Stores the latest five as memories. They are not shown after the compaction: read after 40 real ones, one in six was out of date, and so was one in five of the openings of earlier replies that stood there before
4. Skips a subagent. Claude Code has the `SubagentStop` hook for it; in Codex only what the main session takes over into its replies is stored
5. Logs errors to `memory-logs/memory-errors.log`

**Reading a transcript** (`scripts/session_note.py`): `read_transcript()` gives the last 3000 lines in full, and from the lines before them only what the user typed (after a long run the last request lies there). `typed_text()` and `reply_blocks()` tell the words of the user and of the agent from everything else. Claude Code writes tool results, notifications, loaded skills, messages of other agents and compaction summaries as lines of the type `user` too, messages typed while the agent works as `attachment`, and reached limits as replies. Codex writes `AGENTS.md`, the environment and loaded skills as messages of the user and names the kind of each part beside it, puts an answer to a question of the agent into JSON, and with a model of another provider writes the summary of a compaction like a reply. `entries()` turns `updates.jsonl` of Grok, where a reply comes in pieces, into the form of Claude Code; what was taken back with `/rewind` or cut off in the middle of a sentence is left out. Typed text is scrubbed before it is cut, because half a key looks like no key any more. The PreCompact and SessionEnd hooks, the notes and `transcript_adapter.py` all use these functions.

### SessionEnd hook (v5)

**Purpose**: Extract a comprehensive session summary and persist micro-memories.

Process:
1. Parses the transcript JSONL file (see "Reading a transcript" above)
2. Extracts structured categories in whole sentences: decisions, errors/fixes, learnings, preferences
3. Scores items by category-specific heuristics
4. Writes to `{project}-latest.md` and `{project}-handoff.md`, the note the next session starts with. These stay when a session stands there that worked later (`Last activity`): the last window to be closed is not always the one that worked last
5. Appends to `{project}-history.md` (rolling, separated by `<!-- SESSION_BREAK -->`)
6. Logs session metadata to `sessions.jsonl`
7. In the background: stores what the other hooks have left in the buffer of the session (below), the summary, and the best sentences of each section as single memories, with their vectors. A sentence that the store has already, under whatever label, is left out
8. Lets the progress notes of the project expire in 14 days, counted from the first end of a session after they were stored

**Sessions that end together** (several windows, or all sessions of a terminal after `/new` in Grok): one writes the notes at a time, with a lock on `~/.B12/.notes.lock`, which `memory_forget` takes too. The store does not read these shared notes. Each run hands its summary over in a file of its own, `memory-logs/summary-*.md`, which is removed when it is stored. The store is locked for each single write only, never while the model works. When it stays busy, the run tries again for about five minutes. A summary that could not be stored even then, or because the computer was switched off, is stored at the end of another session within the next 14 days.

**Handoff note** (`scripts/session_note.py`): the last three requests of the user, how the last reply opens, open work, and the question the session ended with. Open work is what the last reply names as open ("Next steps:", "Kalan işler:") and what the task list of the agent says (entries that are not done and changed in the last three weeks). Earlier replies are not read for it, because what they planned is usually done by the end. The note quotes a list with its heading and its check marks: without "Not done:" it would say the opposite. On 117 real sessions the former list, made from words such as "remaining" and "sonra" in the last ten replies, was right in 18% of its entries.

**Background embedding**: A Python subprocess generates embeddings after the main hook completes. Uses WAL mode + busy_timeout for safe concurrent DB access.

**Write-time merge**: Imports `merge_or_insert` from `scripts/write_time_merge.py`. Falls back to direct INSERT if the script is unavailable (graceful degradation).

**Session-summary identity**: `metadata.session_id` identifies a
`session_summary`. `upsert_session_summary()` takes `BEGIN IMMEDIATE`, updates the
newest active row in place while preserving `created_at` and refreshing
`updated_at`, and inserts only when none exists. An intentionally non-unique JSON
index supports legacy databases that already contain duplicates. Session-salted
content hashes, graph endpoints, external-content FTS tables, and sqlite-vec are
updated in the same transaction; existing duplicates and summaries without a
session ID are untouched.

Historical cleanup is explicit and dry-run-first via `scripts/b12_dedupe_session_summaries.py`.
It reuses the runtime selector, reports exact row IDs and platform totals, and executes in one
`BEGIN IMMEDIATE` only with `--execute`. Cleanup stamps only `deleted_at`; content, metadata,
hashes, graph edges, vectors, and summaries without a usable session ID remain untouched.

Summaries without a usable ID are not one undifferentiated backlog. The read-only
`scripts/b12_audit_session_summaries.py` tool classifies every active unbound row as
intentionally unbound, recoverable legacy, or ambiguous legacy and inventories its
producer/platform/project/tag shape and age without returning content or candidate IDs.
Current writers must emit either a stable full ID or an explicit unbound marker with
producer and platform. Retention, structured-only recovery, backup/rollback, collision,
and project-context continuity gates are defined in the
[session-summary identity and retention policy](session-summary-identity-policy.md).

**Codex lifecycle split**: `Stop` captures only cheap per-turn goal progress.
`SessionEnd` owns detached summary extraction after rollout flush because upstream
caps teardown hooks at three seconds. The retired legacy `notify` path was a
turn-complete callback with a 120-second debounce, not a session-end signal.
Claude Code keeps the equivalent turn/session split.

**Write-side importance scoring** (`scripts/b12_importance.py`): before a row is stored, content is scored into a fractional `[0, 0.95]` importance band with **no manual tagging**. Five bands (trivial 0.30 / baseline 0.50 / fact 0.70 / decision 0.75 / memorable 0.90, max-wins) are floored by a language-agnostic **signal taxonomy** layered on the original remember/decision/fact tokens: explicit save-cues, commitment/obligation verbs (negation-aware), deadlines/dates, `@handle`/email person mentions, numeric-with-context values, and identifiers (PR#/git-SHA/host-path). Detectors cover **11 languages** (en, tr, zh, hi, es, fr, ar, ru, pt, id, de): the
six signal detectors plus native remember/decision/trivial lexicons per language,
matched script-aware — word-boundary for spaced scripts, NFKC-normalized substring
for CJK/Devanagari/Arabic (Arabic also tashkeel-stripped). The language is detected
by script presence (an optional `lang_code` overrides it); trivial cues only floor
when they are the whole memory. A read-only audit (`scripts/audit_importance_gap.py`,
`mode=ro`) measures the "importance gap" — how many high-value memories the heuristic
would only score at baseline — to decide whether a future ML classifier is worth it
(it reports the gap %, band distribution, scrubbed samples, the typed/untyped
split by `memory_type`, and excludes secret-suppressed rows; full design in
[docs/DESIGN-Phase2-Importance.md](DESIGN-Phase2-Importance.md)). A credential-shaped string (detected via the shared `b12_pii_scrubber` patterns) is **held at baseline** by the scorer, so writers that store its output unmodified do not amplify it; other writers bypass the cap and PII-scrubbing coverage varies by writer (the OpenCode plugin now scrubs + caps on its native TypeScript write path — PR #124). The exact per-writer cap/leak status and the recommended centralized fix are covered in the [design doc §4](DESIGN-Phase2-Importance.md) — see it for the authoritative treatment. Regex scans are bounded with linear (non-backtracking) patterns so a large pasted blob cannot stall the synchronous store. This value flows into `metadata.importance_score` and the effective-stability aging below; the read-side normalization is unchanged (see RET-3).

### PostToolUse hooks

**Feedback hook** (v3): Logs every memory store/search/update/quality call to `feedback.jsonl`. Tracks: action, query text, result count, session sequence number, scope compliance. A search whose answer the host does not send is logged without a count and does not enter the rate of empty searches. Used by the weekly feedback digest.

<a id="whole-statements"></a>**Whole statements** (`shared_patterns.extract_statements()`): the capture patterns match on a word such as "because", "since", "yerine" or "çünkü". A match therefore begins wherever that word stands, and the hooks used to store the match itself or a fixed window around it: on a sample of real sessions 91% of the captures were half sentences. Now a pattern only picks a sentence.

- Code blocks, tables, quoted lines and front matter are skipped, and the lines of a paragraph are joined.
- Words in quotation marks do not count for a match, but stay in the stored sentence: they are somebody else's or an example. In 45 days of real replies 97 of 2,138 captures rested on such words alone, and almost none of them was a statement of its own.
- A sentence counts when it starts and ends like one and leaves no quote or bracket open. At the edge of a paragraph or list item it may also start in lower case (`npm`, `iOS`) or lack the period, unless a code block touches it there.
- A sentence that points at the one before it ("This ...", "Bu yüzden ...") is stored together with it, or not at all when nothing stands before it. A heading or a line that ends in a colon is stored with the list under it when the whole list fits.
- Questions, the agent's next steps ("I'll ...", "Şimdi ...", and in Turkish a verb at the end such as "bakıyorum" or "deneyeceğim") and statements over 450 characters are left out. Recommendations ("öneriyorum") and what the agent cannot do ("kuramıyorum") stay.
- The `Stop` and `SubagentStop` hooks fill their few slots from the end of the reply, where the conclusion stands. A subagent without a type is one of Claude Code's own helpers, for example the one that writes the summary of a compaction, and is not stored.

The checkpoint, `Stop`, `SubagentStop`, PreCompact and SessionEnd hooks, `codex_session_end.py` and the OpenCode plugin all use it. Grok ends a session with the same SessionEnd hook. The plugin is TypeScript: after every turn and before a compaction it sends the replies it has not sent yet, the latest first and up to 150,000 characters, in one call to `scripts/opencode_extract.py`, and keeps the results in memory until OpenCode ends. It stores up to 20 statements after a turn and 5 before a compaction, by weight, and the latest first among those of equal weight. When the call fails or takes longer than 10 seconds, nothing from these replies is stored, the reason goes to `memory-logs/memory-errors.log`, and the next turn sends them again. Not covered: the rows for goals are raw excerpts of a fixed length. A whole statement carries `"whole": true` in its metadata. The prompt hook does not show an automatic capture that opens in lower case without this mark, because older captures were often half a sentence.

**Checkpoint hook**: every 15 tool calls or 10 minutes, scans the first 4,000 characters of written prose (`.md`, `.txt` and similar, not code files) for statements that match the shared patterns. The output of tools, the shell command, the search pattern and the file path are not scanned, and a statement that `shared_patterns.looks_like_code()` flags (shell plumbing such as `2>&1 | tail`, several CLI flags, brace or quote runs, fewer than four words) is dropped. The reasoning pattern does not match inside a word or a flag, so `--since 2026-07-16` is not a reason. Before this, command pieces such as `since 2026-07-16 --full 2>&1 | tail -8` made up 11% of the active memories on one install.

**The buffer** (`scripts/capture_buffer.py`): the `Stop`, `SubagentStop`, goal and checkpoint hooks add what they pick up to `memory-staging/checkpoint/.buffer-<session>.jsonl`, with keys covered. Three things empty it: the checkpoint hook when there are three entries, the end of the session with any number, and for a session that never ends the checkpoint hook or the end of any other one a day later. When the store is busy, the file stays for the next time. A sentence that the store has already, under whatever label, is not stored again, and one that was deleted does not come back.

**Working Context hook** (v1): Fires on Read/Edit/Write/Glob/Grep. Extracts the file path or search pattern. Persists to `state/working-memory-<session>.json` with atomic writes (tmp + rename).

## Decay model (FSRS effective stability)

Every memory has a `strength` field (0.3–5.0, default 1.0):

- **Retrieval boost**: +0.2 per access (capped at 5.0)
- **Weekly decay**: -0.05 for memories not accessed in 7 days (floor at 0.3) _(legacy background process; superseded by the FSRS curve below for retrieval scoring)_
- **Leaving the search**: the same weekly job (`hooks/memory-feedback-digest.sh`) sets `valid_until` for a memory at the floor that nobody has used for 60 days. That is about 14 weeks after a memory was stored and never used, and later for one that was used often. `memory_search`, the prompt hook and the start text leave such a memory out. It stays in the store. Storing the same text again brings it back, or `memory_update` with `{"valid_until": null}`, which counts as use
- **Important memories stay**: the job never touches what was stored on purpose and has an `importance_score` (or the older `importance`) of 1.5 or more, or the tag `important` or `critical` (`IS_IMPORTANT` in `scripts/shared_patterns.py`). A sentence that a hook picked up is not among them, whatever score the hook gave it. When the nightly job finds two copies, it keeps the marked one
- **Progress notes** (type `progress`) are the exception: they leave the search 14 days after the end of a session of their project, also when they are marked
- **Combined scoring**: `0.25 × decay + 0.25 × importance + 0.40 × relevance + 0.10 × strength_score`, where:
  - `decay = max(1 / (1 + age_days / (9 · eff_stability)), 0.01)` — FSRS power-forgetting curve (floor at 0.01). For a memory that is marked as important the floor is 0.7. Before that, one that was the best match by meaning could stand at place 80 after half a year, behind everything newer. Measured on 45 real searches, 12 of 450 places in the first ten changed
  - `eff_stability = strength × (1 + 4 × importance)` — both explicit importance and reinforcement (strength) flatten the aging curve; old-but-valuable memories fade slowly, trivial untouched ones decay quickly
  - `strength_score = min(strength / 5, 1)` — normalized access count
  - `importance` normalizes `importance_score` across the **two write-side scales** that coexist in the data — fractional `[0, 0.95]` (`b12_importance.py`) and level multipliers `[0.7, 2.0]` (critical 2.0 / important 1.5 / normal 1.0 / temporary 0.7). A value `≥ 1.0` is a level multiplier and is divided by 2 (2.0→1.0, 1.5→0.75, 1.0→0.5); a fractional value `< 1.0` passes through unchanged; missing / null / non-numeric defaults to the `0.50` baseline; the result is clamped to `[0, 1]` (see RET-3)

This creates natural selection: memories that are used or marked as important stay in the search and get easier to find, and the rest leaves it.

## FTS5 hybrid search

The database has three FTS5 virtual tables:

- **`memory_fts`** (B12): `unicode61` tokenizer, synced via 4 triggers. Used by B12 hooks for word-boundary keyword matching
- **`memory_fts_stemmed`** (B12, v11.7): `porter unicode61` tokenizer, synced via 4 triggers. Enables morphological matching — "running" matches "run", "configured" matches "config". Activated via `--stemmed` flag in `memory_search`
- **`memory_content_fts`** (legacy, originally from mcp-memory-service v10.13.0): `trigram` tokenizer, synced via 3 triggers. Kept for backward compatibility

`memory_search` combines:

- **BM25 keyword score** (FTS5 rank via `memory_fts`): Fast exact-match and phrase search
- **Vector cosine similarity** (sqlite-vec): Semantic meaning match
- **Combined scoring**: `0.25 * decay + 0.25 * importance + 0.40 * relevance + 0.10 * strength_score`

The hybrid approach handles both precise technical queries ("FTS5 trigger") and semantic queries ("how to search memories").

The hooks do not go through the MCP server: they query the database directly, and the prompt hook asks the embed daemon (see "UserPromptSubmit hook").

## Write-time semantic merge

Off by default; `B12_WRITE_TIME_MERGE=1` turns it on. When a new memory is stored via SessionEnd:
1. Generate embedding for the new content
2. Query existing memories with `vec_distance_cosine`
3. If similarity > 0.85: merge content into existing memory, update metadata, rewrite graph hashes
4. If similarity < 0.85: INSERT as new memory
5. Handles vec0 table upsert (sqlite-vec requires DELETE+INSERT, not UPDATE)

This prevents the "thousand similar memories" problem that accumulates over months of use.

## Scope system

4 scopes organize memories for multi-project, multi-setup use:

| Scope | Tag | When to use |
|-------|-----|-------------|
| **project** | `proj:<name>` | Architecture decisions, project-specific bugs, conventions |
| **universal** | `user:universal` | Cross-project patterns, CLI tricks, general lessons |
| **preference** | `user:pref` | User preferences (always global) |
| **setup** | `user:<setup>` | Team/workflow specific to a particular setup |

The PreToolUse tag enforcement hook automatically injects `proj:` and `user:` tags on every `memory_store` call. The retrieval hook gives memories of the current project a small advantage.

## Security

### SQL injection protection

Hooks that interpolate user input into SQLite queries apply character-level sanitization. The MCP server (`b12_mcp_server.py`) uses parameterized queries exclusively. Coverage details:
- **Prompts** (UserPromptSubmit): go to the embed daemon as JSON, which uses parameterized queries
- **Hash prefixes** (browse): Allow only hex characters `[a-fA-F0-9]`
- **Project names** (browse): Allow only `[a-zA-Z0-9_-]`

### Data isolation

- All data stays local (no cloud, no API calls for embeddings)
- Database is SQLite in user's home directory
- No secrets or credentials in hook scripts
- MCP server config uses `env: {}` (no environment secrets needed)

### Private memories (`memory_forget`)

- `privatize` hides a memory as `memory_delete` does (`deleted_at`, which every reader respects) and marks it in its metadata: `b12_private` says what hid it (`memory`, or `session:<id>`) and whether it was deleted before. The trigger `b12_private_stays_hidden` ignores each update that would bring such a row back. So no writer has to know about it: storing the same text again, an import, a hook, a plugin. The clean-ups leave it in the store, with its vector and its graph edges. The answer names visible memories that hold the same text, because hooks store a sentence again with a label before it
- `forget_session` does this with the rows of a session. Every hook writes the whole id (`metadata.session_id`). Rows of versions before v11.88 hold its first twelve characters (`source_session`, `session` or `session_id`), and those from checkpoints, compactions and Codex hold nothing. The twelve characters count only if the store knows no other session that begins with them: ids of Codex begin with the time, so sessions that start together share them. Ids of Claude Code are random
- It also removes what the hooks noted outside the store (the summary files, the checkpoint buffer, goals, working memory, the lines of the session in `memory-logs/`) and lists the session in `forgotten-sessions` beside the store, by its id or exactly the first twelve characters of it. Each hook that notes something about a session looks there first (`b12_session_forgotten` in `_b12_common.sh`, `session_forgotten()` in `shared_patterns.py`). Only counters go on: how much memory text the session was shown, and which memories. A session is mostly forgotten while it runs, and its hooks would write it all down again
- Nothing comes in late from a hook that was waiting for the model or for a lock at that moment. The store has the same list as a table, and two triggers (`b12_forgotten_sessions_...`) refuse each new row of such a session and each update that would bring one back, whoever makes it. A hook that writes a file in the background looks at the list again afterwards and takes its file back
- The start text of Claude Code, Codex and OpenCode names the session, so that an agent can forget the one it is in
- What does not name its session stays, and the answer says so: memories stored with `memory_store`, the server's own log of searches (`[Progress] Searched: ...`), and what hooks stored or logged before v11.88. So do the daily backups of the last week, the transcript of the host, notes in another `B12_DATA_DIR` than that of the server (no session starts with them, but the files stay), and a fork of the session, which has an id of its own. The server does not know in which session it runs. So after any `forget_session` it does not store the log of its own searches
- `restore` brings back what one call hid. A memory that was made private on its own stays private when its session is restored, one that was deleted before stays deleted, and notes outside the store do not come back
- `hard_delete`, like `memory_delete` with `hard`, erases a row, hidden or not, its vector and its edges: an edge of two memories that contradict quotes the first words of one. SQLite leaves the text of a deleted row in the file, also wherever the row stood before it was moved. So the text indexes are filled anew, the whole file is written anew (`VACUUM`) and the journal is emptied. That takes two to three seconds with 20,000 memories. If another program reads the store at that moment, the answer says that the text can still be in the file, and the same call later finishes the work. The answer also names other memories that hold the text, hidden ones too. Nothing remembers what was erased: if the session that said it goes on, its hooks store it again. `forget_session` first prevents that

## Proactive surfacing engine

`scripts/surfacing_engine.py` — finds past memories for a file, an error or a topic. The tool `memory_surface` calls it. `hooks/memory-proactive-surface.sh` asks the embed daemon by itself before a file is read or edited (PreToolUse), at the same pace, but from a similarity of 0.55 on and without a limit for strength or age.

- **Triggers**: `file` (file path → keywords), `error` (error message), `topic` (keywords)
- **Pipeline**: Rate limit check → build query → daemon semantic search → filter (similarity > 0.80, strength > 0.5, age > 24h, not already surfaced) → format as `additionalContext`
- **Rate limiting**: Max once per 5 tool calls, 60s cooldown between surfacings
- **Batch optimization**: Single DB connection for all candidate lookups (N+1 → 1 query)
- **State**: `~/.B12/surfacing-state.json` tracks surfaced IDs, cooldowns, tool call counts

## Search result collapsing

`memory_search` draws a candidate pool of `3 × limit` from each source (exact or FTS, and twice that from semantic search), ranks the hits, then reads the vectors of the top `6 × limit` and walks them in rank order. A hit whose cosine to an already kept hit of the same `memory_type` and the same `proj:` tags is ≥ 0.95 is folded into it, and the kept hit lists the folded ids. Hits without a vector are always kept. Storage is unchanged; near-identical rows remain separate rows (write-time merge is opt-in), and this keeps them from crowding distinct memories out of the results. If folding leaves fewer than `limit` hits and the pool was full, the search runs once more with a pool of `10 × limit` (at most 300), so the freed slots go to distinct memories. This happens when near-identical rows fill the whole pool: for example, templated session summaries matched by FTS while the embed daemon is still starting and semantic search returns nothing. If the daemon did not answer the first pass, the second pass does not wait for it again. First-pass hits that the second pass does not find again (its semantic call can fail) are kept at their first-pass score. `B12_SEARCH_COLLAPSE=0` disables it.

## Consolidation engine

`scripts/consolidation_engine.py` — scheduled analysis that identifies duplicate groups, merge candidates, and contradictions across all memories.

- **Dedup only by default**: a pair is deduplicated only if both rows have the same allowed type (`learning`, `knowledge`, `gotcha`, `error_fix`), the same `proj:` tag, cosine ≥ 0.97, a length ratio ≥ 0.5 and token Jaccard ≥ 0.7. When only one of the two is still in the search, that one is kept; otherwise one that is marked as important, or else the older one. It takes over the tags of the other, which is soft-deleted with `metadata.duplicate_of`, and whose graph edges move to the kept row.
- **Limits**: a run applies at most 100 dedups and leaves the rest for the next run. If more than 1,000 candidates turn up, it changes nothing and the nightly script exits 1, so the failure shows in launchd and `b12_health.py`.
- **Dry run** (`memory_consolidate` default, or the nightly script without `--auto`): walks the same pairs, per-run limit and breaker without writing, so its counts are those of a real run (long chains of copies with a mark can differ by one): rows removed (a pair with a row that is already removed is skipped), dedups deferred, and whether the run would abort. The report still lists every pair.
- **Merging is opt-in** (`consolidate(allow_merge=True)`) and applies only to pairs that NLI actually checked (no verdict, e.g. short text or past the daemon's 20-pair batch cap, means report only). Otherwise similar pairs (cosine 0.80-0.97) are only counted as merge candidates. Merging concatenated distinct memories and lost their timeline; one dry run proposed 10,200 merges.
- **Contradiction detection**: ONNX NLI model via embed daemon (`nli_check` op)
- **Output**: Candidates written to `~/.B12/memory-logs/consolidation-*.json` for review

## Export/import

`scripts/export_import.py` — portable `.b12` format for backup, migration, or sharing memory snapshots.

- **Export**: Filters by tags, memory type, date range. Includes content hash for integrity
- **Import**: Merges into existing database, skips duplicates by content hash
- **Path security**: Export paths restricted to `~/.B12/exports/` (traversal protection)

## Web dashboard

`scripts/dashboard_server.py` (Flask) + `dashboard/dashboard.html` (Cytoscape.js) — visual memory browser.

- **API endpoints**: `/api/memories`, `/api/graph`, `/api/stats`, `/api/memory/<id>`, SSE events
- **Graph visualization**: Interactive Cytoscape.js graph of memory associations
- **Real-time stats**: Memory counts by type, graph edge counts, strength distribution

## Health report

`scripts/b12_health_report.py` — comprehensive health assessment combining quality audit, feedback digest, and session logs.

- **8 sections**: Executive summary, DB metrics, growth trends, retrieval performance (p50/p95/p99), retrieval quality, memory lifecycle, top issues, recommendations
- **Health score**: 0–100, formula: `100 - stale%×30 - orphan%×20 - dup%×20 - latency_penalty - empty_search_penalty`
- **Output**: Markdown or JSON to `~/.B12/memory-logs/health-report-YYYY-MM-DD.{md|json}`
- **CLI**: `python3 scripts/b12_health_report.py --db-path DB --format md|json`

## Health checks

`scripts/b12_health.py` (`./install.sh --health`, `--json` for machine output) checks the installation itself. Two checks cover failures that are recorded but otherwise silent:

- **Vector coverage**: active memories with no row in `memory_embeddings`. Such a memory is found by keyword search only. The check warns below 98% coverage, or when more than 50 rows still lack a vector an hour after they were written. `embedding_backfill.py` fills the gap; SessionStart runs it hourly as a safety net.
- **launchd jobs** (macOS): every installed `com.b12.*` LaunchAgent. A KeepAlive job must be running (an old kill that it recovered from is ignored); a scheduled job's last run must have exited cleanly (no non-zero exit code, terminating signal or exit reason such as a launch-constraint kill); every job must be loaded. Jobs disabled with `launchctl disable` are listed with the command that re-enables them, not flagged.

Two other checks judge only what B12 owns. The Claude setup check counts a hook command as B12's when it points into a `.B12` directory or runs a script that B12 deploys; other tools' hooks in the same `settings.json` are ignored. The Antigravity probe runs `agy plugin list --json` (agy 1.5 prints text otherwise, and its JSON is a list), falls back to the older default output, and fails when a second enabled plugin also declares the B12 MCP server, because B12's hooks and server would then load twice.

Nobody runs a health check by hand, so when the snapshot is an hour old SessionStart starts a detached `b12_health.py --snapshot ~/.B12/health-snapshot.json`, which writes the open issues of these two checks. The next SessionStart reads that file and adds one `[B12 HEALTH]` line to the context with up to three issues, marked with their age when the snapshot is more than two hours old. The snapshot only refreshes when a session starts, so its age alone is not a fault. If a writer started more than 10 minutes earlier left no newer snapshot, the line says that instead and the writer is retried; the marker `~/.B12/.health-snapshot.spawned` keeps the time of the first attempt until a snapshot is written, so frequent sessions cannot postpone the warning. Each writer replaces the snapshot through its own temporary file.

## Antigravity and Gemini CLI integrations

`plugins/antigravity/b12/` is the native Antigravity package template. `install.sh --antigravity` stages it to `~/.B12/antigravity-plugin/b12/` with runtime absolute paths, installs that bundle through `agy plugin install`, and registers B12's stdio MCP server in Antigravity's global `~/.gemini/config/mcp_config.json` shape:

- **`plugin.json`**: plugin metadata.
- **`hooks.json`**: Antigravity-native `PreInvocation`, `PostToolUse`, and `Stop` commands.
- **`rules/`**: B12 memory-use guidance for Antigravity (`trigger: always_on`).

The `B12` stdio MCP server is registered once in `~/.gemini/config/mcp_config.json` (not duplicated inside the plugin bundle) so Antigravity exposes a single `B12` server rather than both `B12` and `b12_B12`.

`scripts/antigravity_hook_adapter.py` implements Antigravity's hook contracts directly, not by renaming Gemini adapters:

- **PreInvocation** calls `memory-session-start.sh` and returns `{"injectSteps":[{"ephemeralMessage":"..."}]}`. A conversation guard injects on the documented first invocation (`invocationNum=1`) and avoids repeated full context injection in the same conversation.
- **PostToolUse** consumes the documented payload safely, logs only a compact stderr receipt, and returns `{}` because Antigravity's documented fields do not reliably provide enough tool-result evidence for B12 retrieval/checkpoint semantics.
- **Stop** runs session-end only when `fullyIdle=true`, converts Antigravity's `USER_INPUT`/`PLANNER_RESPONSE` trajectory JSONL into B12's session-end transcript shape (including normalization of documented file-edit tool names and paths) in a private temporary staging file, adapts `conversationId`, `workspacePaths`, `transcriptPath`, and `terminationReason`, and returns a non-continuation decision. The shared session-end hook removes that temporary file after synchronous extraction, or after the optional background LLM extractor has consumed it.

Provider detection outside Antigravity hooks is intentionally not guessed from undocumented environment variables; hook payload metadata is authoritative. Repository validation is limited to local schema/help/plugin checks until a real authenticated Antigravity run proves MCP tools and hooks end-to-end.

`hooks/gemini/` remains the legacy Gemini CLI integration for Standard/Enterprise/Cloud or paid API-key users:

- **`b12-gemini-session-start.sh`**: Converts Gemini `SessionStart` to Claude Code format, calls `memory-session-start.sh`
- **`b12-gemini-session-end.sh`**: Converts Gemini session transcript (JSON → JSONL), calls `memory-session-end.sh` in background
- **`b12-gemini-tool-call.sh`**: Triggers memory retrieval on built-in Gemini tool calls (read_file, search_files, run_shell_command)
- **Installation**: `install.sh --gemini` registers hooks in `~/.gemini/settings.json`; it is not repointed to Antigravity.

## MCP resources

Four read-only resources registered via `@server.resource()` decorator, accessible via `b12://` URIs:

| URI | Returns |
|-----|---------|
| `b12://context/project/{name}` | Pre-fetched project context (top memories, last summary, instructions) |
| `b12://stats` | Memory statistics (counts by type, graph edges, embedding coverage) |
| `b12://profile` | User profile from `user-profile.md` |
| `b12://health` | Quick health check (stale count, embedding %, recent growth) |

Resources complement tools by providing passive, cacheable content that any MCP client can read without triggering side effects.

## SubagentStart per-agent recall (v11.48+)

Three cooperating hooks (Codex review PR #49 noted the split — earlier draft attributed all responsibilities to `memory-subagent-start.sh` alone, which was wrong):

- **`hooks/memory-team-create.sh`** — PostToolUse hook matching the `TeamCreate` tool. Writes `~/.B12/state/team-<team_id>.json` capturing the team roster (per-member `agent_id`, `agent_type`, `name`) plus the caller session_id for re-entry lookups.
- **`hooks/memory-subagent-start.sh`** — fires when a teammate Claude actually starts up. The payload does not tell the task. Claude Code notes in the transcript of the parent which agent it has started, with its id and its task, about 50 ms after the hook begins, so the hook waits up to half a second for that note. For an agent the session waits for there is only the call, and it counts when it is the only open one for this type of agent. It counts once (`state/session-agents-<session>.txt`), since it stays open while its agent works and starts agents of its own. Then the hook asks the daemon the same question as for a prompt (`prompt_recall`) and shows up to three memories. It shows nothing when the task cannot be found (the agents of a workflow, or of another agent), when nothing belongs to it, or without the daemon.
- **`hooks/memory-session-start.sh`** — when launched as a teammate, matches the runtime `CLAUDE_CODE_AGENT_ID` env against `.members[].agent_id` in any recent `team-*.json` file. On hit, injects a `TEAMMATES` block listing co-spawned agents as `additionalContext`. (The team-roster lookup is here, not in subagent-start, because SessionStart fires for every Claude launch including teammates.)

Cross-platform DB-path resolution uses a `case "$(uname -s)"` switch (Darwin / Linux / MINGW / CYGWIN) inline. Future cleanup: extract into a shared `b12_resolve_db_path()` helper in `hooks/_b12_common.sh`.

## Cursor MDC surfacing (v11.49+)

SessionStart surfaces the Cursor rules of the project as **`CURSOR RULES`**. `scripts/cursor_mdc.py` parses `.cursor/rules/*.mdc` YAML frontmatter (stdlib-only) and emits the rule body for every Auto-Attached rule whose `globs` pattern matches at least one file in the current Working Memory. Globs use `fnmatch`-style matching; multiple globs OR together per rule.

The block is token-budgeted within the SessionStart 6000-char cap.

## Memory self-guard of the daemons

Long-lived daemons (`embed_daemon.py`, `b12_mcp_daemon.py`) carry a `getrusage(ru_maxrss)`-based RSS self-guard (`shared_patterns.rss_exceeds`): above `B12_EMBED_MAX_RSS_MB` / `B12_MCP_MAX_RSS_MB` they log and exit cleanly so the host respawns a fresh process. `getrusage` is a pure read, so the guard works on macOS — unlike `RLIMIT_AS` / `ulimit -v`, which Darwin does not enforce.

## Exact-KNN recall over memory_embeddings (v11.49+; default-on since 2026-06-19)

When `[recall.ann]` is enabled and the embeddings table is at least `threshold_count` rows, `_semantic_search` and `_recall` in `embed_daemon.py` use sqlite-vec's KNN MATCH:

```sql
SELECT rowid FROM memory_embeddings
WHERE content_embedding MATCH ? AND k = ?
```

This bypasses the `ORDER BY m.id DESC LIMIT 500` full-scan cap that silently hides older memories at production scale. The candidate set is oversampled 30× (capped at 150) so the three downstream attrition layers — active-memory filter, skip_ids ledger, similarity threshold — have headroom before triggering a fall-through to the existing full-scan path. ANN errors at any stage fall through transparently; an empty `MATCH` result is logged (likely sqlite-vec failure or empty vec table) and `threshold_count` is clamped to `[100, 1e6]`.

**Default-on (`enabled = true`, `threshold_count = 500`).** `MATCH` is *exact* brute-force KNN over normalized vectors, not an approximate index, so it reproduces the full-table cosine ranking exactly. The 2026-06-19 A/B (`benchmarks/ann_ab_test.py`, 300 real-vector probes) measured `overlap@5(MATCH, exact) = 1.00`, while the legacy LIMIT-500 path matched the true ranking only ~15% of the time (87% of queries had their true nearest neighbour beyond the 500 newest rows). `threshold_count` is set to the cap boundary (500): at/below it the full-scan already sees every row, so MATCH adds nothing; above it MATCH is the only path that doesn't drop older memories. The flag/threshold are read once per process (`b12_config._load` is `@lru_cache`), so changing them requires an embed-daemon restart.

## MCP daemon maintenance: connection reaping + WAL checkpoint (P2/P7)

`scripts/b12_mcp_daemon.py` runs two background asyncio tasks for the lifetime of the shared daemon:

- **Idle-connection reaper — DISABLED by default (`B12_MCP_IDLE_TIMEOUT=0`, since 2026-06-27).** Each accepted connection is tracked with a last-activity timestamp (bumped on every inbound JSON-RPC line), and the reaper *can* cancel connections idle beyond `B12_MCP_IDLE_TIMEOUT`; a `B12_MCP_MAX_CONN` cap (default 256) is retained as an emergency backstop that evicts the most-idle connection under pressure. **The reaper is off because reaping a live connection is NOT client-invisible.** The original design assumed "the host proxy sees the socket close and the host respawns it on next use" — but Claude Code does *not* auto-respawn an exited stdio MCP server; it marks B12 "disconnected" until a manual `/mcp` reconnect. So reaping a live-but-idle session (no B12 tool call for the timeout window — a routine coding stretch) dropped B12 mid-session, and reconnecting merely reset the idle clock so it dropped again. Reaping is also unnecessary for cleanup: a closed tab, a crashed host, and a SIGKILL'd proxy all deliver socket EOF to the daemon (`handle_client` completes normally and the connection is removed), so connections track open editors 1:1 and self-clean. **Caveat (now absorbed by Fix C):** the `MAX_CONN` cap evictor, the RSS self-guard's `os._exit`, a launchd restart, and a daemon redeploy each close the socket the same way and used to surface as a one-time client-visible drop. **Fix C (shipped 2026-06-27) makes the proxy reconnect transparently:** on socket EOF *while stdin is still open*, `_proxy_session` re-dials the daemon with capped backoff (requests wait for `B12_MCP_RECONNECT_BUDGET`, default 45s, which outlasts launchd's 30-second respawn throttle plus a cold start), replays the cached `initialize` request (swallowing the new response after a protocol/capability-drift check) and `notifications/initialized`, synthesizes a retryable JSON-RPC error (`-32001`) for each in-flight request so the host fails fast instead of hanging, and resumes piping — so the host never sees the break. **When the budget is over the proxy stays:** it dials again every 3 seconds for as long as stdin is open, and answers each request at once with a JSON-RPC error (`-32010`) that says B12 is away, because no host starts an exited proxy again. A daemon that accepts the connection but leaves the replayed `initialize` unanswered counts as away. The proxy exits ("disconnected until manual `/mcp`"), with the reason on stderr, only if the negotiated session materially drifts, if stdout is closed, or on any socket EOF with `B12_MCP_PROXY_RECONNECT=0`. One line of the protocol may have 16 MiB on every stream of proxy and daemon (`STREAM_LINE_LIMIT`; the asyncio default of 64 KiB is less than one large `memory_search` answer). See `b12_mcp_daemon.py:_reap_idle_connections` / `b12_mcp_server.py:_proxy_session` (+ `_observe_client_line`/`_observe_server_line`/`_init_responses_compatible`).
- **WAL checkpoint timer.** Every `B12_MCP_WAL_CHECKPOINT_INTERVAL` (default 300s) the daemon runs `PRAGMA wal_checkpoint(TRUNCATE)` **off the event loop** (`asyncio.to_thread`) on a dedicated short-lived connection with a short `busy_timeout` — *not* synchronously on the loop. A TRUNCATE checkpoint can wait on a contending reader up to `busy_timeout`, so running it synchronously on the single event-loop thread would freeze every MCP client for that window; the worker-thread connection keeps the daemon responsive and a contended cycle simply retries next interval. `PRAGMA wal_autocheckpoint=100` only fires on writes, so without this an idle daemon or long-lived legacy reader could let the WAL grow unbounded.

Every connection runs `PRAGMA synchronous=NORMAL` + `temp_store=MEMORY` (`b12_mcp_server.py:_configure_connection`): NORMAL is the corruption-safe WAL durability mode — committed transactions survive any app/process crash; only an OS crash or power loss can roll back the most-recent commit(s).

## MCP SQLite concurrency: per-connection reads + a single serialized writer (BB1)

The daemon serves every CLI tab on one event loop. Originally each DB-touching handler held a global `async with _db_lock: <sync _db.execute(...)>` on the loop thread, so all tabs serialized on that lock **and** a slow synchronous sqlite call blocked the whole loop — a contended write could stall every tab up to `busy_timeout` (30s). BB1 replaces that with a per-connection model in `b12_mcp_server.py`:

- **Reads** run off the event loop on a `ThreadPoolExecutor` (`B12_MCP_READ_POOL`, auto-sized to `max(4, min(8, cpu))`). Each worker thread owns its own connection (cached in `threading.local()`); WAL allows unlimited concurrent readers, so a slow read on one tab never blocks others. `_run_read` wraps each op in one `BEGIN`/`COMMIT` for a consistent snapshot.
- **All writes + SELECT-then-write transactional ops** go through ONE serialized writer thread (`max_workers=1`) with a single connection pinned to it. FIFO submission replaces the asyncio lock as the serialization mechanism, and `_run_write` wraps each op in `BEGIN IMMEDIATE` — so each logical op (e.g. dedup-then-insert) is atomic on one connection / one thread and two writes never interleave.
- **No connection is ever shared across threads** — this is why a naive `asyncio.to_thread(_db.execute)` was rejected: the shared `_db` is `check_same_thread=True` and the ~16 lock blocks are multi-statement transactions that must not be split across threads. The unit of offload is therefore a whole transactional op, dispatched via `await _read(op)` / `await _write(op)` (a nested `def op(db): ...` per former lock block — no fragile edits across the ~47 `db.execute` call sites).
- `memory_delete(hard=True)` embeds `b12_gc.collect_one`, which opens its **own** connection mid-op; it runs via `_write_raw` (autocommit on the writer thread, no held `BEGIN IMMEDIATE`) so the writer never deadlocks against `collect_one`'s connection.

Preserved across the rewrite: the stdio-proxy wire contract, legacy in-process mode, the per-session tracker ContextVar, the atexit flush, `_ensure_schema` / `_flush_session_tracker` signatures, and all pragmas. `scripts/tests/test_daemon_concurrency.py` proves no thread/`ProgrammingError`, dedup atomicity, concurrent-equals-serial final state, and that a slow read/write never blocks the other pool.

## Codex cloud_exec / cloud_apply ingestion (v11.52+)

`scripts/codex_session_end.py:_extract_cloud_tasks(info)` pairs `cloud_exec` events with `cloud_apply` events by `cloud_task_id` and emits structured task rows: `{cloud_task_id, task, status, files, branch}`. The rows are appended to the session summary's `## Cloud Tasks` block (one bullet per task) and the whole summary is stored as a single `memory_type='session_summary'` row — there is **no** separate `cloud_task` memory_type. Cloud signal lives inside the per-project session summary file and is searchable via FTS5 / semantic search on the summary content. Gated on `B12_CODEX_CLOUD_INGEST=true` (default off) — cloud sessions are rare and the matching is best-effort.

## Continue.dev + Cline platform glue (v11.50+, v11.51+)

`transcript_adapter._parse_continue()` reads `~/.continue/sessions/*.json` (single-file JSON, not JSONL) and yields normalized turn records. `install.sh --continue` writes `~/.continue/mcpServers/b12.yaml` (MCP entry) + `~/.continue/rules/b12-memory.md` (rules) + `~/.continue/settings.json` (lifecycle hooks, v11.58+). Continue CLI's `extensions/cli/src/hooks/hookConfig.ts` reads `~/.continue/settings.json` with the Claude Code hook schema verbatim, so the install writes the same `.hooks` block as `config/settings-template.json` and merges non-hook keys (theme, model overrides) without overwriting them.

`config/cline-hooks/{TaskStart,UserPromptSubmit}` are deployed to `~/Documents/Cline/Hooks/` (authoritative location per `cline/cline:.clinerules/hooks/README.md`). Each shim normalizes Cline's nested JSON payload (`.workspaceRoots[0]` → `.cwd`, `.userPromptSubmit.prompt` → `.prompt`) before delegating to the corresponding B12 hook, and translates the response's `hookSpecificOutput.additionalContext` into Cline's `contextModification` wire key (camelCase, verified against `cline/cline:src/core/hooks/templates.ts`). There is no hook for a compaction or for the end of a task: Cline 4.1 does not call the first (`apps/vscode/src/sdk/hooks-adapter.ts`), and nothing reads its conversation files yet. So Cline gets memories, and stores only what the agent saves with `memory_store`.

## Classifier retraining recipe (PR15 — v11.x BGE-M3 1024-dim)

The shipped `models/classifier-head.pkl` is a sklearn `LogisticRegression`
fitted on 1024-dim BGE-M3 embeddings, mapping content to 7 canonical
memory types (`decision`, `error_fix`, `learning`, `preference`,
`observation`, `knowledge`, `session_summary`). The embed daemon loads
it at startup; on classify ops it encodes the input → predicts.

To regenerate the head against a different base model or with fresh
training data:

```bash
# 1. Build silver-label corpus from your live DB
#    (or substitute /tmp/b12-setfit-candidates.json with a hand-labeled file
#    of the same {content_preview, proposed_label, split} shape)
~/.local/b12-venv/bin/python3 scripts/build_classifier_corpus.py

# 2. Train head + save daemon-compatible pickle
~/.local/b12-venv/bin/python3 scripts/train_classifier_head_pkl.py

# 3. (optional) override base model
B12_TRAIN_MODEL=BAAI/bge-large-en-v1.5 \
  ~/.local/b12-venv/bin/python3 scripts/train_classifier_head_pkl.py

# 4. Restart the embed daemon — it lazy-loads from
#    ~/.B12/models/classifier-head.pkl on the next classify op
```

The training writes `~/.B12/models/classifier-head.pkl`. The repo
copy under `models/classifier-head.pkl` is the version shipped to new
installers (copied at install time).

**Silver-label corpus**: `scripts/build_classifier_corpus.py` reads
typed memories from the live DB and maps fine-grained types (`gotcha`,
`bugfix`, `architecture`, etc.) to the canonical 7-label schema. This
is a "trust the prior typing" approach — it works because most live
memories were typed either by Claude using `classify_by_prefix` or by
the user explicitly. For higher-quality training, run a TeamCreate
gold-label pass (Claude + Gemini + Codex cross-validation) and replace
the corpus.

**Baseline accuracy**: silver-label corpus (1797 items, 80/20 split) →
~69% test accuracy. Gold-validation typically lifts this to ~84% on
the same architecture.

**Embedding dim guard**: the daemon refuses to use a pickle whose
`head.n_features_in_` doesn't match its runtime `EXPECTED_DIM` (set
from the loaded model). Set `B12_CLASSIFIER_BACKEND=off` to silence
the per-call error while you regenerate.

## Limitations and future work

### Current limitations

1. **Embedding-quality vs disk**: BGE-M3 (1024-dim, 100+ languages) is the default since v11.34. FP32 weights are ~2.2GB on disk; users on tight disk budgets can switch to a Q8_0 or Q4_K_M GGUF via `B12_EMBED_BACKEND=gguf` after installing `llama-cpp-python`.

2. **Contradiction detection coverage**: `contradiction_resolver.py` provides ONNX NLI-based contradiction detection, but it runs as a scheduled task (graph enrichment), not inline at write time. Contradicting memories may coexist until the next enrichment cycle.

3. **Linear memory scan**: Write-time merge checks against all memories for similarity. As the database grows (10K+ memories), this may need index optimization.

### Planned improvements
- **Graph-based traversal**: Walk memory associations for context expansion during retrieval
- **Memory clustering**: Group related memories for batch review and consolidation
- **LLM-assisted extraction**: Use MCP sampling (when supported) for higher-quality session-end extraction
- **0G integration**: Decentralized storage + TEE-based embedding for privacy-preserving cloud memory
