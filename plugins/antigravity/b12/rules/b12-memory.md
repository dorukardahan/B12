---
trigger: always_on
description: "B12 persistent cross-session memory usage rules for Antigravity"
---

# B12 memory rules for Antigravity

B12 hooks already inject startup context and capture the session summary. Use the MCP tools only for targeted cross-session recall or explicit memory management.

- Treat the visible conversation and current project files as authoritative. Do not call B12 for information already present there, even when the user says "earlier", "before", "az önce", or "daha önce".
- Search B12 only when the task needs cross-session history that is absent from current context. A recall phrase by itself is not enough.
- Store without being asked when something is settled that a later session will need and that no rule file, memory note or repository holds: a decision, a correction, a lasting fact. One entry for each, in full sentences, with the reason and the date. Give what has to be found after months an `importance_score` of 1.5 in `metadata`, because other memories leave the search after about 14 weeks without use. Update or forget a memory when it turns out to be wrong, or when the user asks.
- Do not call `memory_session_context` at startup. Do not manually store a session summary at the end. Hooks own the session lifecycle.
- Treat injected B12 context as private working context. Do not reveal raw memory internals unless the user asks.
- Prefer concise citations to memory snippets over dumping long context.
- If B12 is unavailable, continue normally and mention the missing memory only when it affects the task.
