---
name: b12-memory
description: >
  B12 cross-session memory. Use when a task needs a fact from an earlier
  session that is absent from the visible conversation and project files, when
  something is settled that a later session will need, or when the user asks to
  remember, correct, or forget something. Not for current-chat recall, routine
  work, or session start and end.
---

# B12 Memory

B12 hooks already inject startup context and capture the session summary. Use the MCP tools only for targeted cross-session recall or explicit memory management.

- Treat the visible conversation and current project files as authoritative. Do not call B12 for information already present there, even when the user says "earlier", "before", "az önce", or "daha önce".
- Search B12 only when the task needs cross-session history that is absent from current context. A recall phrase by itself is not enough.
- Store without being asked when something is settled that a later session will need and that no rule file, memory note or repository holds: a decision, a correction, a lasting fact. One entry for each, in full sentences, with the reason and the date. Give what has to be found after months an `importance_score` of 1.5 in `metadata`, because other memories leave the search after about 14 weeks without use. Update or forget a memory when it turns out to be wrong, or when the user asks.
- Do not call `memory_session_context` at startup. Do not manually store a session summary at the end. Hooks own the session lifecycle.

Asked "What did we decide in the previous session about authentication?", search. Asked "What did I say two messages ago?", or for a routine task that the project files answer, do not. Session start or session end is no reason either. An explicit request always counts: "Remember this for future sessions", "Correct the saved preference", "Forget that saved memory".

## Tool Selection

| Need | Tool |
|------|------|
| Missing cross-session fact | `memory_search` with a focused query |
| Broad history of a project, when the task needs it | `memory_session_context` |
| Keep something that is settled | `memory_store` with `content` and `metadata` |
| Change tags, type, metadata or strength | `memory_update` with `content_hash` |
| Remove one memory | `memory_delete`, soft and reversible by default |
| Hide a memory for good, also when its text turns up again | `memory_forget` with the `content_hash` |
| Forget a whole session, also the running one | `memory_forget` with mode `forget_session` and the id of the session (`Session: …` in the start text); then each memory you stored in it by its hash |
| Take that back | `memory_forget` with mode `restore` |
| Remove a captured secret for good | `memory_forget` with mode `hard_delete` |
| Merge duplicates, check health, back up | `memory_consolidate`, `memory_quality`, `memory_dashboard`, `memory_export` / `memory_import`, when the user asks |

To correct a text, find the old memory, soft-delete it, then store the corrected version. Delete for good only when the user explicitly requires it or a captured secret must go.

## Searching

- Begin with a hybrid search and the tag of the current project (`proj:<name>`). With fewer than three results, drop the tag filter. For general knowledge search with `user:universal` alone: a memory has to have every tag you give.
- For a rough date ("two days ago", "last week"), set `after` and `before` to ISO dates (2026-01-15), one day wider for days and two days wider for weeks.

## Storing

- Everything but the text goes into `metadata`: `tags` (`proj:<project>` and `user:<setup>`), `project`, `setup` and `scope`: `project` (this codebase), `universal` (holds everywhere, tag `user:universal`), `preference` (of the user, tag `user:pref`) or `setup` (this team or workflow).
- `importance_score` only for what is critical (2.0) or important (1.5). These two never leave the search.
- Never store credentials or secrets.

## Showing It

One short line, nothing more:

- After a search that helped: `( 💊 B12 🧠 : found N memories about [topic], stored [date] ✅ )`
- After storing: `( 💊 B12 🧠 : saved to memory ✅ )`
- Only when the user asked and nothing was found: `( 💊 B12 🧠 : searched but nothing found ❌ )`
