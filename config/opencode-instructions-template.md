## B12 Memory System

B12 hooks already inject startup context and capture the session summary. Use the MCP tools only for targeted cross-session recall or explicit memory management.

- Treat the visible conversation and current project files as authoritative. Do not call B12 for information already present there, even when the user says "earlier", "before", "az önce", or "daha önce".
- Search B12 only when the task needs cross-session history that is absent from current context. A recall phrase by itself is not enough.
- Store without being asked when something is settled that a later session will need and that no rule file, memory note or repository holds: a decision, a correction, a lasting fact. One entry for each, in full sentences, with the reason and the date. Give what has to be found after months an `importance_score` of 1.5 in `metadata`, because other memories leave the search after about 14 weeks without use. Update or forget a memory when it turns out to be wrong, or when the user asks.
- Do not call `memory_session_context` at startup. Do not manually store a session summary at the end. Hooks own the session lifecycle.

**Storing** (`memory_store`): pass `metadata` as a dict with `tags` (`proj:<directory name>`, plus `user:pref` for a preference of the user or `user:universal` for something that holds in every project), a `type` (`decision`, `learning`, `gotcha`, `pattern`, `architecture` or `preference`) and, when it is not ordinary, an `importance_score` (2.0 critical, 1.5 important). Never store credentials.

**Searching** (`memory_search`): begin with `tags=["proj:<directory name>"]` and drop the filter when fewer than three results come back. For a rough date such as "last week", set `after` and `before` to ISO dates (2026-01-15), a day or two wider.

**Correcting**: remove the wrong memory with `memory_delete` (it can be restored) and store the right one. `memory_update` changes tags, type and metadata, not the text.

### `[M#]` Macro Verbs (opt-in)

If `B12_OPENCODE_MACRO_INGEST=true` is set in the environment, any line in the session text matching the pattern `[M#<type>] <content>` (e.g. `[M#decision] Chose PostgreSQL over SQLite for concurrent writes.`) is auto-promoted to a memory at session end.

- **Supported types**: `decision`, `learning`, `gotcha`, `preference`, `architecture`, `pattern` (plus aliases: `dec`, `err` → `gotcha`, `learn`, `pref`, `arch`).
- **Importance override**: `[M#decision:2]` sets `importance_score=1.5` (1=1.0, 2=1.5, 3=2.0).
- **Dedup**: a session emits at most 20 macros, deduped by `(type, content[:120])`.
- **Why this exists**: the auto-extractor occasionally misses high-value facts the user knows are important. `[M#]` is an explicit nomination — no chance of getting filtered out by the regex pipeline.
