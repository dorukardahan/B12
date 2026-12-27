## B12 Memory System

B12 hooks inject startup context, but nothing is captured when a task ends: a later session finds only what you store. Use the MCP tools only for targeted cross-session recall or explicit memory management.

- Treat the visible conversation and current project files as authoritative. Do not call B12 for information already present there, even when the user says "earlier", "before", "az önce", or "daha önce".
- Search B12 only when the task needs cross-session history that is absent from current context. A recall phrase by itself is not enough.
- Store without being asked when something is settled that a later session will need and that no rule file, memory note or repository holds: a decision, a correction, a lasting fact. One entry for each, in full sentences, with the reason and the date. Give what has to be found after months an `importance_score` of 1.5 in `metadata`, because other memories leave the search after about 14 weeks without use. Update or forget a memory when it turns out to be wrong, or when the user asks.
- Do not call `memory_session_context` at startup. Do not manually store a session summary at the end.

**Storing** (`memory_store`): pass `metadata` as a dict with `tags` (`proj:<directory name>`, plus `user:pref` for a preference of the user or `user:universal` for something that holds in every project), a `type` (`decision`, `learning`, `gotcha`, `pattern`, `architecture` or `preference`) and, when it is not ordinary, an `importance_score` (2.0 critical, 1.5 important). Never store credentials.

**Searching** (`memory_search`): begin with `tags=["proj:<directory name>"]` and drop the filter when fewer than three results come back. For a rough date such as "last week", set `after` and `before` to ISO dates (2026-01-15), a day or two wider.

**Correcting**: remove the wrong memory with `memory_delete` (it can be restored) and store the right one. `memory_update` changes tags, type and metadata, not the text.

Cline calls a B12 tool like this:

```xml
<use_mcp_tool>
  <server_name>B12</server_name>
  <tool_name>memory_search</tool_name>
  <arguments>{"query": "why the API uses PostgreSQL", "tags": ["proj:myproject"]}</arguments>
</use_mcp_tool>
```
