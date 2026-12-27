---
name: b12-memory
description: >
  B12 cross-session memory for Grok. Use when a task needs a fact from an earlier session that is absent from the visible conversation and project files, when something is settled that a later session will need, or when the user asks to remember, correct, or forget something. Not for current-chat recall, routine work, or session start and end.
short-description: Persistent memory via B12 (MCP + embeddings + Ebbinghaus decay + consolidation)
when-to-use: "a fact from an earlier session is missing, a decision, correction or lasting fact is settled, the user asks to remember, correct or forget"
allowed-tools: "B12__memory_search, B12__memory_store, B12__memory_update, B12__memory_delete, B12__memory_forget, B12__memory_session_context, B12__memory_surface, B12__memory_consolidate, B12__memory_refine, B12__memory_quality, B12__memory_dashboard, B12__memory_export, B12__memory_import, spawn_subagent"
---

# B12 Memory for Grok

The B12 plugin captures the session summary. Use the MCP tools only for targeted cross-session recall or explicit memory management.

- Treat the visible conversation and current project files as authoritative. Do not call B12 for information already present there, even when the user says "earlier", "before", "az önce", or "daha önce".
- Search B12 only when the task needs cross-session history that is absent from current context. A recall phrase by itself is not enough.
- Store without being asked when something is settled that a later session will need and that no rule file, memory note or repository holds: a decision, a correction, a lasting fact. One entry for each, in full sentences, with the reason and the date. Give what has to be found after months an `importance_score` of 1.5 in `metadata`, because other memories leave the search after about 14 weeks without use. Update or forget a memory when it turns out to be wrong, or when the user asks.
- Do not call `memory_session_context` at startup. Do not manually store a session summary at the end.

Asked "What did we decide in the previous session about authentication?", search. Asked "What did I say two messages ago?", or for a routine task that the project files answer, do not. Session start or session end is no reason either. An explicit request always counts: "Remember this for future sessions", "Correct the saved preference", "Forget that saved memory".

## Tool Selection

| Need | Tool |
|------|------|
| Missing cross-session fact | `B12__memory_search` with a focused query |
| Broad history of a project, when the task needs it | `B12__memory_session_context` |
| Keep something that is settled | `B12__memory_store` with `content` and `metadata` |
| Change tags, type, metadata or strength | `B12__memory_update` with `content_hash` |
| Remove one memory | `B12__memory_delete`, soft and reversible by default |
| Hide a memory for good, also when its text turns up again | `B12__memory_forget` with the `content_hash` |
| Forget a whole session, also the running one | `B12__memory_forget` with mode `forget_session` and the id of the session; then each memory you stored in it by its hash |
| Take that back | `B12__memory_forget` with mode `restore` |
| Remove a captured secret for good | `B12__memory_forget` with mode `hard_delete` |

To correct a text, find the old memory, soft-delete it, then store the corrected version. Delete for good only when the user explicitly requires it or a captured secret must go.

## Searching

- Begin with a hybrid search and the tag of the current project (`proj:<name>`). With fewer than three results, drop the tag filter. For general knowledge search with `user:universal` alone: a memory has to have every tag you give.
- For a rough date ("two days ago", "last week"), set `after` and `before` to ISO dates (2026-01-15), one day wider for days and two days wider for weeks.

## Storing

- Everything but the text goes into `metadata`: `tags` (`proj:<project>` and `user:<setup>`), `project`, `setup` and `scope`: `project` (this codebase), `universal` (holds everywhere, tag `user:universal`), `preference` (of the user, tag `user:pref`) or `setup` (this team or workflow).
- `importance_score` only for what is critical (2.0) or important (1.5).
- Never store credentials or secrets.

## Grok Specifics

- Tool names are namespaced: `B12__memory_search`, `B12__memory_store` and so on.
- For a large audit of the memory, start a subagent (`spawn_subagent`) instead of reading everything yourself.
- `grok inspect` shows the loaded MCP server, skills and plugins.
