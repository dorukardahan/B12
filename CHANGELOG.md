# Changelog

All notable changes to B12 are documented in this file.

## [v11.89.3] — 2026-12-28

Very long values stayed readable in the OpenCode plugin.

### Fixed
- The OpenCode plugin hides very long values. Bun gives a rule up when a value without blanks has more than about 16,000 characters (8,000 with many symbols), and then the value stayed readable, and after `secret=`, `token:` or an API key also the keys behind it. For `password=` the limit had been about 24,700 characters and went down to 16,400 in v11.89.2. A value of that length with thousands of commas, quotes or full stops can still stay readable. The Python scrubber never had this limit. (#283)

**With OpenCode, run the installer again with `--opencode`.** For the other tools nothing changes.

### Internal
- A test compares both scrubbers on values of up to 100,000 characters with a second key behind them. (#283)

## [v11.89.2] — 2026-12-28

One text could keep the scrubber busy for ever.

### Fixed
- The scrubber comes to an end on every text. Since v11.89.1 it ran on without end when a text held the first line of a private key file and a word with a long row of digits, such as a checksum in capitals or a file name with a time stamp. Then the end of a session wrote no notes, and the server that all open sessions share answered nobody. In the OpenCode plugin the rule was given up instead, and a key that was cut off could stay readable. (#282)
- A name with "secret", "private key" or "API key" in it hides `0x` and 40 hex characters again. A wallet key that was wrapped at that place could be read as a whole. The public address of a contract still shows behind names such as `Token:` or `token_address`. (#282)
- Rows of the same beginning (`pwd=pwd=pwd=...`, `eyJ-eyJ-eyJ-...`) and long field names in the metadata of a memory took the scrubber up to some seconds. Now the time only grows with the length of the text. (#282)

**Update from v11.89.1 soon: run the installer again with the flags of the tools you use**, with OpenCode also `--opencode`.

### Internal
- A test writes 3,000 texts from the structure of all rules, lets each place that can repeat do so and repeats their beginnings, in Python and in the plugin. It finds the fault of v11.89.1. (#282)

## [v11.89.1] — 2026-12-28

Small gaps of v11.89.0.

### Fixed
- A sentence that names the first line of a private key file (`-----BEGIN ... PRIVATE KEY-----`) no longer takes the rest of the text with it. One such decision cut the learnings, the requests and the list of files out of the summary of its session. A key that was cut off before its last line is covered up to its last part, also when the ends of its lines are written out as `\n` or when a quote, a listing or a log puts something around them. (#281)
- A key in Markdown italics is covered: ``Token: *key*``, ``Secret: *key*``, ``API key: *key*``. It was taken for an alias of YAML. (#281)
- The public address of a contract or an account (`0x` and exactly 40 hex characters) stays readable after a name such as `Token:`. The key of a wallet has 64 and is covered as before. (#281)
- When only one of two copies of a memory is still in the search, the nightly job keeps that one. It kept the older one, so a fact that had faded and was learned again was gone from the search. (#281)
- In a session that is older than a week, the cleanup of the checkpoint hook could delete a lock file that another hook was using, and a sentence that waited for the store could get lost. (#281)

The scrubber of the OpenCode plugin has the same rules: with OpenCode, run `./install.sh --opencode` once.

### Internal
- A test now notices when the note about possible contradictions, which v11.89.0 removed from the prompt hook, comes back. (#281)

## [v11.89.0] — 2026-12-27

Important memories stay findable, and what a session has worked out reaches the store.

### Changed
- A memory that is marked as important stays in the search for good: one that was stored on purpose with an `importance_score` (or the older `importance`) of 1.5 or more, or with the tag `important` or `critical`. The weekly job hid these too after about 14 weeks without use, while the README said that no memory ever disappears. Every other memory still leaves the search then, and progress notes expire after 14 days as before. The README, `docs/architecture.md` and the memory policy say so now. Important memories that were hidden before this version stay hidden. This brings them back (#278):
  ```bash
  cd ~/.B12/hooks/scripts && python3 - <<'EOF'
  import sqlite3
  from shared_patterns import DB_PATH, IS_IMPORTANT
  with sqlite3.connect(DB_PATH) as db:
      print(db.execute(f"""UPDATE memories SET valid_until = NULL WHERE deleted_at IS NULL AND strength <= 0.3
          AND valid_until < datetime('now') AND COALESCE(memory_type, '') != 'progress' AND {IS_IMPORTANT}""").rowcount, "memories are back")
  EOF
  ```
- The policy for the assistant has a new sentence: what has to be found after months gets an `importance_score` of 1.5. **Run the installer again with the flags of the tools you use, so that each of them gets it.** (#278)
- A subagent is shown the memories that belong to its own task, and nothing when its task cannot be told or nothing fits. Agents of a workflow all got the same four lines, and of two agents started together both could get those for the other one. (#278)
- What a tool returns is no longer scanned for sentences to store, since nobody of the session has said it, and no lookup follows a failed command. Neither ever worked in Claude Code, which sends the output under another name. (#279)
- The prompt hook no longer writes the first words of each prompt into its log (`memory-logs/feedback.jsonl`). (#279)
- The prompt hook shows with each memory the date it was stored. It no longer looks up the reports of subagents and teammates, which arrive like a prompt. (#278)

### Fixed
- An `importance_score` of 1.5 stays one when the text of the memory holds words such as "remember" or "unutma". They are worth 0.9 by themselves, and that replaced the 1.5. A score that a client sends as text counts too. (#278)
- `memory_search` finds an important memory when it is old, too. Its age pushed it behind everything newer, even when it was the best answer. (#279)
- Of two copies of a memory the nightly job keeps the one that is marked as important, also when it is the newer one. (#278)
- A memory that has left the search comes back when the same text is stored again. The answer was "Stored memory", and nobody could find it. One that `memory_update` brings back with `{"valid_until": null}` stays; the next weekly job hid it again. (#278)
- After a compaction the prompt hook can show a memory again that it had shown before. The list of what a session has seen, and its token count, outlived the context they belonged to. (#278)
- A resumed session is not told about itself as the last session. (#278)
- A summary that an old version wrote with "User messages: 0" is not shown at the start any more. What it lists as decisions is mostly half sentences. (#278)
- The files a session works on are kept for each session. All sessions shared one file, and each change of another one emptied it. Temporary files are left out, and a file of the project is named with its path. (#278)
- `memory_search` with a limit of 23 or more finds memories by their meaning again. It asked sqlite-vec for more neighbours than that can give, and got none. (#278)
- The end of a session stores what the Stop and SubagentStop hooks have picked up. Only a tool call with three such sentences did, so those of the last reply were often deleted a day later. What a session leaves that never ends is stored after a day too. (#279)
- Sessions that end together keep all their memories. Each kept the store locked while the model worked on its sentences, and the others gave up after ten seconds. Now the store is locked for each single write only, a busy one is tried again for minutes, and a summary that could not be stored is stored at the end of another session. When a session ends twice, the later summary counts, whichever is stored first. (#279)
- A sentence is stored once, also when several hooks pick it up. The compaction hook wrote it as "[error_fix] ..." and the end of the session as "[Error Fix] ...". (#279)
- In Turkish replies the announcement of a next step ("..., sebebini yarın arayacağım.") is no longer stored as a decision or an error. (#279)
- The end of a session no longer stores lists of used tools as memories. Progress notes expire 14 days after the first end of a session, as intended; each further end put that off again. (#279)
- The end of a Codex session stores its last decisions, not its first ones. (#279)
- Keys and passwords are covered in tags, in nested metadata, in `memory_update` and in the reasons for deleting a memory as well, and in the files and logs that the hooks keep. In the store itself the text of a memory was covered before. Logs of older versions keep what they hold; `feedback.jsonl`, `slash-commands.jsonl` and `codex-post-tool.log` in `~/.B12/memory-logs` can be deleted. (#279)
- The scrubber knows more shapes: a `SECRET_KEY` of Django and other keys and passwords with brackets and symbols, short values after `client_secret=`, `ACCESS_TOKEN=` and the like (from eight characters), `DB_PASS=` and `pwd=`, client secrets of Azure, keys of OpenRouter, Kimi, ElevenLabs, SendGrid, Notion, Linear, DigitalOcean and Discord, `sk-` keys of 32 characters, webhook addresses of Slack and Discord, `Authorization: Basic`, `curl -u name:password`, the private key of a wallet and a seed phrase, a private key that was cut off, and a password in a sentence ("the password of the server is ...", "şifresi ..."). A value of letters only still looks like any other word and stays, so does a short password without a symbol in the middle of a sentence, and what is stored already does not change. **With OpenCode, run `./install.sh --opencode` once,** because its plugin has its own copy of these rules. (#279)
- A session keeps B12 while its server is away. After 45 seconds the connection was given up, and Claude Code does not start it again by itself. Now the proxy keeps trying for as long as the session is open, and a request in the meantime gets an answer that says so. When the proxy does end, the reason stands on stderr. (#280)
- One long message no longer ends the connection. The limit was 64 KiB for one line, less than some answers of `memory_search`; now it is 16 MiB. A single memory can have 200,000 characters. (#280)
- `./install.sh --codex` changes only the entry of B12 in `~/.codex/config.toml`. It deleted entries such as `[[skills.config]]` and `[[hooks.PreToolUse]]` that stood below the tables of B12, switched a B12 on again that somebody had switched off, and dropped settings and approvals of the user. The check of the embedding model at the end of each installation no longer changes an approval, and writes nothing that it cannot check. (#280)
- A `B12_DATA_DIR` that begins with "~", as in the README, is the home folder in the hooks too. They made a folder named "~" in the project and put their files there. (#280)
- `memory-quality-audit.sh --fix` erases a deleted memory after 90 days, like the weekly clean-up, and its vector and links with it. It erased the memory after 30 days and the vector after 7, so it could not be restored in full. (#280)

### Removed
- The hook that stored edits of `CLAUDE.md` and `MEMORY.md` (`memory-file-changed.sh`). It stored the first lines of the file and not what was changed. The memories it has stored begin with `[user_edit:`; `memory_delete` removes them. (#279)
- The parts CROSS-PROJECT and LIKELY-NEXT FILES of the start text. They were the same at every start of a project and had little to do with the work. With them go `scripts/file_pagerank.py`, its settings `B12_PAGERANK_*`, and the index of topics that the nightly job wrote (`memory-consolidate.py --index`). (#278)
- The note about possible contradictions below a shown memory. Of 34 pairs that were checked by hand none was a contradiction. The nightly job still links such pairs for the dashboard. `B12_CONTRA_SURFACE_THRESHOLD` has no effect any more. (#278)

## [v11.88.1] — 2026-12-27

B12 works in Grok, and sessions that end at the same time keep their own summaries.

### Fixed
- The Grok plugin did not load: the installer copied it but did not switch it on, so nothing of a session was stored, and nothing said so. Now a session in Grok leaves the same notes and memories as one in Claude Code when it ends, and before a compaction. **Run `./install.sh --grok` once and start Grok again.** In a terminal, Grok asks whether you trust a folder, and runs hooks only where you do. (#275)
- When sessions of one project ended in the same moment, for example with several windows or after `/new` in Grok, the memory got the summary of one of them several times and lost the others. This happened in Claude Code, Antigravity and every other tool that ends a session with the same hook, but not in Codex. (#275)
- The note for the next session is that of the session that worked last. It was that of the last window to be closed. (#275)
- A session in which nobody said anything leaves the notes of the one before alone. It replaced them by empty ones, or stored the summary of the other session again under its own id. (#275)
- Where Grok runs the hooks of Claude Code, which is its default, each Grok session replaced the notes of the project by empty ones when it ended. The hook reads the transcript of Grok now. (#275)
- Passwords and keys that the scrubber let through no longer reach the notes and the memory: a password of six or more characters with a digit or a symbol in it (`password=…`), names with a prefix or an ending (`DB_PASSWORD=`, `ACCESS_TOKEN=`, `client_secret=`, `SECRET_KEY=`), keys of xAI, Groq, Perplexity, Hugging Face, npm, GitLab, Telegram and more kinds of GitHub, Slack and OpenAI, and `redis://:password@host`. A short password of letters only looks like any other word and stays. What is stored already does not change. **With OpenCode, run `./install.sh --opencode` once,** because its plugin has its own copy of these rules. (#274, #276)
- The installer could damage `~/.grok/config.toml`. Entries like `[[hooks.PreToolUse]]` that stood right below the tables of B12 were deleted, and some valid files could no longer be read afterwards. It now writes the file only when everything but B12 stays the same, and keeps what you added to the tables of B12. A server that you switched off stays off. (#275)
- The memory policy for Grok goes into `~/.grok/AGENTS.md`. It stood only in the `AGENTS.md` of the checkout, which Grok reads only in that folder. (#275)
- A session that was resumed stands once in the history of its project. A history file with a damaged letter takes new summaries again. (#275)
- The health check says so when the Grok plugin is missing or not switched on, and when the B12 server is switched off in the config of Codex or Grok. (#275)
- The README said that a CI job measures the LoCoMo table anew each month. It never did, and the table does not show how good the search of a later release is, because the benchmark has its own copy of the search. Both are written there now. (#273)
- `benchmarks/locomo/run_full_matrix.sh` without the data set wrote an empty result over the saved one and reported success. Now it stops with an error, and a new run gets a file with its own version in the name. (#273)

### Removed
- The LoCoMo job on GitHub. It had no data set, so it ended green without measuring, and left a comment on the pull request each time. (#273)

## [v11.88.0] — 2026-12-27

Forgetting works, the OpenCode plugin works, and a session starts with what you stored for its project.

### Added
- `memory_forget` can take back what it did: `mode="restore"` with the hash of a memory or the id of a session. (#266)
- The start text names the session, so that you can say "forget this session". (#266)

### Changed
- A session starts with up to five memories of its own project: what was stored on purpose, the newest first, each with its date. Before, it saw the same three "important" ones at every start, often old or of another project that only mentioned the name, and two for all projects. Blind readers preferred the new list at 20 real starts by 17 votes to 2. Codex and OpenCode show the same list. (#264)
- OpenCode stores whole sentences, picked the same way as in the other tools, and none from files and command output, which the agent never said. A session of any length keeps what was decided last. (#269)

### Fixed
- `memory_forget` does what it says. A private memory is seen nowhere: before, it only got a tag that nothing read, and every search still showed it. What you made private with an older version is hidden at the next start of the server. (#266)
- "Forget this session" works for the running session. The hooks wrote it all down again when it ended. Now they write nothing about it, and what they had stored and noted is hidden or gone. Part of what hooks stored before this version does not name its session: make such sentences private one by one. (#266)
- Erasing a memory for good takes its text out of the database file. It stayed readable there. Erasing also works when the memory is hidden already. (#266)
- The OpenCode plugin did not load: no memory came up in a session, nothing of it was stored, and nothing said so. Now it works in OpenCode 1, in the terminal and with `opencode run`; OpenCode 2 has another plugin interface and does not run it. **Run `./install.sh --opencode` once and start OpenCode again.** The MCP tools worked before too. (#269)
- The OpenCode plugin needs neither Bun nor a native module on your machine, writes to `memory-logs/memory-errors.log` when it cannot open the memory store, and leaves the thinking settings of Claude models alone. (#269)
- Words in quotation marks no longer count when B12 looks for decisions, preferences and lessons. A reply that quoted somebody else's sentence or gave an example such as "Always use pnpm." was stored as your own. In 45 days of real replies that was 97 of 2,138 captures. (#265)
- The summary of a session keeps what was decided, learned and solved last. It took the first five matches of each kind and then threw out those that say too little, so a long session showed how it began, or nothing. (#270)
- The start text no longer shows a memory twice. (#264)
- Projects with a dot, a space or an apostrophe in their name get their memories at the start, and so does Codex in a subfolder of a project. (#264)
- The limit of the start text counts letters again when the program that starts the session has no UTF-8 locale, as apps opened from the Dock. A long Turkish or Chinese handoff was cut early there, and other parts were lost. (#264)
- A `\n` in a path or a memory stays text in the start text, and a line that looks like one of its markers takes nothing with it. (#264)
- After a compaction, a session no longer gets the files that another session was working on. (#266)
- A sentence that you had deleted or made private and that turned up again cost the other sentences of that session. They are stored now. (#266)
- Erasing hidden memories, as the weekly audit does with `--fix`, no longer damages the ranking of the text search. The server fills the text indexes anew at its first start, which repairs a damaged one. (#266)
- Codex: the log of file changes names the files again. It said `files=` for every patch. (#267)
- Codex does not wait any more for the log entry that a hook writes after a tool call. The hook kept an output open until the entry was written. (#263)
- One very long word in a reply, such as an image written as text, no longer keeps a hook busy for a second or more. (#269)
- Small files that the hooks keep for each session are deleted a month after their last use. They used to stay for ever, 10,000 of them after seven months. (#267)
- The health check no longer calls an OpenCode plugin fine whose `package.json` names a file that is not there. (#269)

### Removed
- The Cline hook for a compaction. It left a copy of the whole conversation in `memory-staging` each time, which nothing read or deleted, and the current Cline does not call it. `install.sh --cline` removes the hook and the copies. (#267)

### Internal
- The tests run without the keys and passwords of whoever starts them, leave no folders in `/tmp`, and read a background job in a hook the way the shell does. (#263, #268)

## [v11.87.0] — 2026-12-27

A session knows where it stood after a compaction, in Codex too, and sessions that start no longer disturb the ones at work.

### Added
- B12 runs with version 2 of the MCP Python SDK as well as with version 1, on its own and through the shared daemon. CI starts both. (#207)
- Codex sessions get their notes back after a compaction too: your last requests, how the last reply opens, open work and its question. The start hook of Codex never looked for them, and the PreCompact hook could not read Codex transcripts, so it stored nothing from them either. (#261)

### Changed
- In the notes after a compaction your latest three requests get more room. A condition or the next step often stands at the end of a request, and it was cut off: in a month of real compactions the latest one was cut in 19% of them, now in 10%. (#261)
- The notes say that older requests may be done, and they leave out files that were deleted again. (#261)

### Fixed
- The notes after a compaction are as new as the compaction. Claude Code may prepare one long before it happens (in 10 of 222 real cases, up to 44 minutes), and the notes were made at the preparation. In 9 of these 10 the "last reply" was an old one. (#261)
- A session start no longer kills the work of other sessions. It cleared away every memory hook without a parent process, and a hook that works in the background looks just like that: in a test, 18 of 60 log entries were lost. Now only hooks that hang for ten minutes or more are ended. (#260)
- The summary of a Codex session no longer lists loaded skills and picture tags as your messages, shows your answers beside their questions, and names the changed files again. An odd line in the transcript no longer costs the whole summary. (#261)
- Codex sessions: a pasted key is removed before the message is cut to a line, and the address of a repository is stored without the password in it. (#261)
- When the notes cannot be made, a log says why, and the health check looks for the module that makes them. What failed inside five of the Codex hooks never reached their log. (#261)

### Internal
- `scripts/release.sh` takes only tags of the form `vX.Y.Z` as the last release. (#205)

## [v11.86.4] — 2026-12-26

After a compaction a session gets its own notes back, and they hold what still holds then.

### Changed
- After a compaction a session gets notes that still hold: the last ten requests of the user, how the last reply opens, the work it names as open, and its question. The openings of earlier replies and the extracted statements are gone from the text. Read after 40 real compactions, one in five and one in six of them were out of date ("the tests are running").
- A compaction still stores five statements, now the latest ones instead of the oldest.
- In these notes and in the handoff the latest request gets more room, every message without a reply is marked, and the long end of a link is left out.

### Fixed
- The notes are shown. They were longer than the limit of the start text most of the time, and then the whole section came out empty: in 196 of 221 real compactions. They are shorter now, and when there is no room, lines are cut at their end.
- After a long run the notes hold the request that started it. Only the last 3000 lines of a transcript were read, and the request could lie before them.
- A list of questions the agent asks itself is not shown as a question to the user.
- A marker of the start text or a `\n` inside the notes no longer damages the start text. A damaged line in the transcript costs only itself, and the notes are written in every locale.
- `/compact` typed as a message is not listed as a request.

## [v11.86.3] — 2026-12-26

A new session is told what the user asked last, how the last session ended and what is really open.

### Changed
- The note a new session starts with (sprint handoff) says what the user asked last, how the last reply opens, what is open, and the question the session ended with. Open work now comes from the task list of the agent and from what the last reply names as open. Before, it came from common words such as "remaining", "kalan" and "sonra" in the last ten replies: on 117 real sessions 18% of those entries were open work, the others were finished or no work at all.
- The cross-project line of the start text shows topics this project shares with others, the most frequent first. It used to show the first eight topics of the alphabet.

### Fixed
- In Claude Code the session summary, the handoff and the notes for a compaction contain what the user typed, also while the agent was working. The hooks looked for transcript lines of the type `human`, but Claude Code writes `user`, so every summary said "0 user messages". Tool results, notifications, loaded skills and messages of other agents, which have the same type, are left out, and so are the messages Claude Code writes in the name of the model, such as a reached limit.
- A key the user pasted leaves no piece in the summary files. The text was cut to one line before it was scrubbed, and half a key was not recognised as one (Antigravity, Gemini).
- The scrubber finds a password that is written in Markdown or JSON, such as ``Password: `...` `` or `"password": "..."`, also in the OpenCode plugin.
- The hooks that extract statements run with the Python 3.9 of macOS. Without a newer `python3` in the PATH they stopped at the import and stored nothing, without a message.
- After a compaction a session gets its own notes. With two sessions at work it could get those of the other one.
- Searches are logged with their real number of results. The hook read a field Claude Code does not send, so every search counted as empty and each session began with the alarm "100% of searches return no results". Entries of the former version count as unknown.
- The start text shows no alarm and no topic of files that a former version left behind.
- The summary Claude Code writes for a compaction is no longer stored in pieces as the words of an unknown subagent.
- Tags given as the JSON text of a list are stored as tags. The server repairs older rows of this kind when it starts; no search for one of their tags found them.

### Removed
- "Completed" and "Blockers" in the handoff: they showed the first decisions and errors of the session, not its end. None of the 11 blockers in 117 real sessions was one.
- Two alarms that were wrong by design: missing project tags, which a hook adds by itself, and "refined" searches, which counted every second search of a session.
- The extraction of preferences and corrections from the messages of the user at the end of a session. It never ran in Claude Code; on 9,000 real messages it found eight sentences, and seven of them were neither.

## [v11.86.2] — 2026-12-26

`memory_search` keeps its full results after many memories were hidden.

### Fixed
- Hiding memories no longer breaks the ranking of the trigram index. Every run of the installer replaced one of the server's triggers by an older form, and each hidden row was then taken off the index twice. Its row count fell too low, and `memory_search` lost the results of that index for frequent words, without a message; with very many hidden rows the change failed with "database disk image is malformed". The installer keeps the right trigger now, and the server repairs a store that has the old one on its next start, which takes about two seconds once.

## [v11.86.1] — 2026-12-26

The raw output of failed commands is no longer stored as a memory.

### Removed
- The hook that stored the output of every failed command (`memory-tool-failure.sh`, event `PostToolUseFailure`). The output says that something failed, not why, and on one store it made up two thirds of what the checkpoint hook wrote in ten days. The reply that explains a failure is still captured, as a whole statement. Run `./install.sh --all` to unregister the hook; until then the checkpoint hook skips what it leaves in the buffer. Rows that are already stored are not touched.

### Fixed
- The first sentence under a drawn title line, such as `★ Insight ─────`, is captured like the others. The line was taken for its beginning, and the sentence was dropped.

## [v11.86.0] — 2026-12-26

Memories that fit the prompt, captures that are whole sentences, and one policy for every tool.

### Added
- `./install.sh --health` checks that the embed daemon can answer the prompt hook.
- `B12_FOLLOW_LINKS=1` lets the installer write through links, for example into a dotfiles repository.

### Changed
- The prompt hook shows only memories that belong to the prompt, and nothing when none does. A memory has to share a name with the prompt and mean something similar. Judged by hand on 101 real prompts, 86% of the shown memories belonged to the prompt, against 13% before, and the ones that were needed are found about as often. A lookup takes about 0.3 s instead of 0.7 s.
- The prompt hook needs the embed daemon and `nc -U` now, and so the venv of `./install.sh --full`. With `--minimal`, and while the daemon loads its model, it shows nothing; `memory_search` works as before. `B12_AGING_ALPHA` and `B12_WEIGHT_*` affect `memory_search` only, and the `hook_retrieval` entries of the usage log have fewer fields.
- All texts that B12 gives an assistant state one policy, word for word: search only for history that is in neither the conversation nor the project files, and store without being asked when a decision, a correction or a lasting fact is settled that nothing else records. Before, some texts asked for a search on every recall word, others allowed storing only on request. Run `./install.sh --<tool>` again and restart the tool to get the new text.
- After a compaction the session-start text no longer asks the assistant to store key learnings, and the usage alerts no longer ask for more memories, updates or quality checks.
- The installer leaves a target alone that is a link or lies behind one in the home folder, and names it in a message. Before, it wrote through the link, so installing B12 for one tool changed the rule file of every tool that shares it.

### Removed
- The line that told the assistant to "surface these memories aggressively" after a word such as "earlier", and the filler results: graph neighbours, alias words, and keyword matches without the embed daemon.
- The periodic and topic-shift re-surfacing in long sessions, with `B12_RESURFACE_EVERY_N` and `B12_TOPICSHIFT_*`.

### Fixed
- Automatic capture stores whole statements instead of the piece around a matched word. On 477 real hook events the share of half sentences fell from 91% to 0. Quoted lines, code blocks, front matter and code files are no longer captured. Half sentences from older versions stay in the store: `memory_search` still finds them, the prompt hook skips them.
- What the `Stop`, `SubagentStop`, goal and tool-failure hooks find reaches the store in every session, not only in one that also writes prose.
- Tags of `memory_store` belong into `metadata`; the server drops them elsewhere without a word. The texts say so now, and the tag hook for Claude Code moves them there. It also no longer turns a list without a `user:` tag into one broken string.
- The session-start text shows Turkish letters and emoji instead of codes such as `\u0131`, and a backslash in a path or a memory no longer cuts it off. Lines of the session summary are no longer cut at 120 characters.
- The texts no longer suggest an importance that ranks a "temporary" memory above an ordinary one, say that `after` and `before` take ISO dates, and no longer promise that `memory_forget` hides a session. `/b12-status` calls `memory_quality` with an action that exists.
- `./install.sh --codex` no longer deletes a skill behind a link when it removes old copies from `~/.codex/skills`, and a linked launchd job no longer stops the installer.
- An embed daemon of an older version, or one that an old launchd job started with another model, is replaced instead of silencing the prompt hook. The installer corrects the model in such jobs.
- An upgrade replaces each hook file in one step. A hook that ran at that moment could stop with a syntax error, so a session that ended during an upgrade was not saved.

### Internal
- The capture hooks share one extraction (`extract_statements()` in `scripts/shared_patterns.py`), and a test compares every instruction text with `config/memory-policy.md`. The OpenCode plugin has its own lookup and capture; both are unchanged.

## [v11.85.1] — 2026-12-17

Cleaner Antigravity CLI installation with a single B12 MCP server and valid plugin rule frontmatter.

### Fixed
- `install.sh --antigravity` and `antigravity_install.py` no longer ship a duplicate `mcp_config.json` inside the staged `b12` plugin bundle. Antigravity now registers a single global `B12` MCP server in `~/.gemini/config/mcp_config.json` while the plugin provides `hooks.json` and `rules/`, eliminating duplicate `B12` and `b12_B12` server registration.
- `plugins/antigravity/b12/rules/b12-memory.md` now includes the required `trigger: always_on` YAML frontmatter so Antigravity loads the rule and `agy plugin validate` passes.
- `b12_health.py` accepts hooks-only Antigravity plugins, flags stale `b12` plugins that still declare a duplicate `mcpServers.B12` entry, and continues to catch duplicate `b12-memory` plugins.
- `install.sh` `verify_antigravity` parses `agy plugin list --json` (Antigravity CLI 1.5+ list output) with fallback to the legacy `agy plugin list` JSON shape.

## [v11.85.0] — 2026-12-14

More varied search results, safer memory storage, and health warnings at session start.

### Added
- `memory_search` groups near-identical results from the same project and memory type under the highest-ranked hit, with IDs for the others. If grouping leaves too few results, search tries a deeper pool. It never deletes records. Use `B12_SEARCH_COLLAPSE=0` to disable grouping.
- SessionStart shows up to three outstanding health issues from a background snapshot. Health checks now report missing vectors and failing or unloaded B12 launchd jobs on macOS.
- Checkpoints now generate embeddings. An hourly background pass at session start can backfill up to 200 missing vectors without blocking the session.

### Changed
- Similar memories are stored separately by default. Exact duplicates still collapse by content hash. Set `B12_WRITE_TIME_MERGE=1` to opt back into appending similar memories at write time.
- Nightly consolidation now deduplicates only closely matching records of eligible types within the same project. It applies at most 100 deduplications per run and stops without changes above 1,000 candidates. Merging remains opt-in and requires a natural language inference (NLI) verdict.
- Nightly runs skip the unnecessary NLI pass and log counts and deduplicated IDs rather than memory text. Interactive dry runs still show text.
- The package, installer and manual setup instructions now allow Sentence Transformers 6. The default BGE-M3 model and vector format are unchanged.

### Fixed
- Consolidation previews account for deferred work and the safety limit. When NLI is enabled, checks run in batches of 20 and the report distinguishes reasons for missing verdicts.
- Checkpoints filter command and code fragments. Retrieval skips background task notifications instead of searching their metadata.
- Health checks ignore unrelated hooks, recognize the newer Antigravity plugin list format and report duplicate B12 plugins.
- On macOS, B12 launchd jobs use a shell launcher to survive Python upgrades. Running the full installer updates existing jobs; macOS may display them as `sh` in Login Items.

### Internal
- Dependabot groups minor and patch updates separately by ecosystem and by security versus routine maintenance.

## [v11.84.0] — 2026-10-22

A targeted memory policy and a Codex-only B12 skill for Codex CLI and the ChatGPT desktop app.

### Changed
- Codex gets a targeted B12 policy. The B12 block in `~/.codex/AGENTS.md` no longer makes memory calls mandatory at every session boundary: Codex searches B12 only for cross-session history that is absent from the visible conversation and current files, or when it is asked to remember, correct, or forget something, while startup context and the session summary stay with the hooks. The shared skill's recall-verb triggers had made Codex search B12 even for content it could still see. Claude Code keeps its current policy.
- Codex gets its own `b12-memory` skill, installed to `~/.agents/skills/b12-memory/`, the user skill root that Codex 0.163 CLI and the ChatGPT desktop app both read. Its `agents/openai.yaml` limits the skill to Codex (`products: [CODEX]`), and the installer removes B12's old copy in the deprecated `~/.codex/skills` root, where Codex would load it a second time.
- The installer never overwrites a `b12-memory` skill in `~/.agents/skills` that B12 did not write or that was changed after installation. It records the SHA-256 of the files it writes in `.b12-installed` and recognizes older B12 copies by the hashes of shipped versions instead of by name. When it leaves a skill unchanged, the verify step reports the B12 skill as not installed.

### Fixed
- `docs/setup.md` no longer says Codex retrieves memory at prompt time; its `UserPromptSubmit` hook only tracks `/goal`.

## [v11.83.1] — 2026-10-21

Hook output reliability, untyped memories shown as general, and an installer that keeps other tools' hooks.

### Added
- `.b12-ignore`: an empty file in a Claude Code config folder makes every install mode skip that folder.

### Changed
- Graph expansion no longer pulls session summaries or progress rows in as related memories, matching the primary retrieval paths.
- The stdio proxy's default reconnect budget (`B12_MCP_RECONNECT_BUDGET`) is now 45 seconds, so open sessions survive a daemon restart that needs a second launchd spawn.
- The config and install help form lists Google Antigravity alongside the other documented hosts.

### Fixed
- Hook output reaches Claude Code again. Hook watchdogs and backgrounded workers no longer keep the host's stdout or stderr pipe open after the hook exits, which had caused proactively surfaced memories and tag corrections to be refused. This covers the Gemini CLI SessionEnd worker and the Gemini tool-call checkpoint job, which also kept the `exec 3>&2` copy of stderr.
- Memories without a `memory_type` show as `[general]` everywhere (recall, proactive surfacing, the session-start and subagent blocks, MCP outputs, `memory-browse.sh` and the OpenCode plugin) instead of `null`, `[]` or `[None]`, and type filters no longer drop them. `memory-browse.sh delete` can delete them again, and proactive surfacing no longer spends its token budget on results without a display.
- `install.sh` keeps hooks that other tools added to `settings.json` and no longer writes into `~/.claude-*` folders that are not Claude Code setups.
- The installer moves launchd jobs that still run B12 scripts with `/usr/bin/python3` to the B12 venv interpreter, and `memory-consolidate.py` exits with a clear message below Python 3.11.
- Daemon runtime self-heal works on macOS when Homebrew removes the Python version a daemon was started from.
- The MCP server and daemon log each newer-protocol client probe once instead of writing SDK validation dumps to stderr.
- `B12_EMBED_RUNTIME_DIR` and `B12_MCP_DAEMON_SOCK` are honored by every hook and script.

### Internal
- The test suite no longer touches a live install (temporary HOME, runtime dir and sockets, `launchctl` and `crontab` stubs) and passes on macOS.
- A repo-wide test fails if a backgrounded hook job leaves an fd on the hook's own pipes; shapes it does not model are tracked in #220.
- `scripts/release.sh` replaces the `## [Unreleased]` block, and the CHANGELOG gains the missing v10.5 and v11.21.0 entries.

## [v11.83.0] — 2026-08-17

### Added
- Read-only session-summary identity audit that classifies every active unbound row by policy category and inventories payload-free producer, platform, project, tag-shape, and age dimensions.
- Documented the session-summary identity, retention, structured recovery, backup/rollback, collision, and project-continuity policy (docs/session-summary-identity-policy.md).

### Changed
- MCP session-summary writers now explicitly mark intentionally unbound identity with stable producer and platform metadata instead of relying on a missing `session_id`; the generic `memory_store` path supplies safe defaults for manual summaries.
- SessionEnd no longer applies a rank-only session-summary cap; retention remains audit-, review-, and backup-gated.
- MCP server import falls back to the SDK v2 `MCPServer` name, so the server still starts on environments where the Python MCP SDK v2 is installed (the package pin remains on v1 for now).

### Fixed
- Embed daemon queue wait is now bounded: MCP client requests that cannot be admitted within the configured queue timeout fail fast instead of waiting indefinitely.
- Installer daemon restart now verifies process identity before signaling, so a stale PID file can no longer terminate unrelated Python processes.
- Release tooling now parses CHANGELOG headings correctly when versions are documented inside code spans, fenced/indented code blocks, or block HTML comments — validation no longer misreads the first real release version.

### Internal
- Release dry-run is covered by an end-to-end test verifying version sync across all package touchpoints without git side effects.

## [v11.82.1] — 2026-08-14

### Fixed

- Long-running MCP and embedding daemons now detect when a package-manager Python upgrade removes or replaces their mapped interpreter, then restart at safe request boundaries instead of continuing on a stale runtime.
- MCP recovery drains already accepted JSON-RPC work before restarting, while existing proxy reconnection carries the host session onto the respawned daemon.
- Embedding recovery now works for MCP-only hosts and restarts the model service on demand only when semantic search or reranking needs it, avoiding an unnecessary model startup for keyword-only retrieval.
- Embed-daemon signal handling, singleton-lock validation, per-user process discovery, and client shutdown are hardened so restart detection cannot kill in-flight work or mistake another process for the managed daemon.

### Changed

- `b12 health` now inspects each live daemon's actual mapped executable on macOS and Linux, compares its Python runtime with the installed environment, and reports a launchd restart on macOS or process-termination/supervisor guidance on Linux and other Unix hosts when stale.
- The stale-runtime check cadence is configurable while remaining lightweight by default.

### Internal

- Added cross-platform regression coverage for deleted/replaced interpreters, safe MCP draining, MCP-only recovery, prompt signal shutdown, on-demand embedding startup, lock ownership, process scoping, and healthy/stale health output.

## [v11.82.0] — 2026-08-09

**Codex users: after upgrading, re-run `./install.sh --codex` and accept the new `SessionEnd` hook in Codex's StartupHooksReview trust screen. Without both steps, session summaries can silently stop.**

### Added

- Added `scripts/b12_dedupe_session_summaries.py` to clean the pre-existing duplicate session-summary backlog. It is dry-run by default; use `--execute` to apply soft-deletes. Back up the database first. The command is idempotent, never touches rows without a `session_id`, and leaves hard deletion to the normal 90-day garbage-collection window.

### Changed

- Codex summary extraction now runs from a real `SessionEnd` hook instead of the legacy delayed-notify adapter; `Stop` is now turn-scoped only.
- Existing Codex installations must re-run `./install.sh --codex` so the new hook is registered and the legacy adapter is retired. Retirement safely handles `--previous-notify` JSON wrappers while preserving user-owned notify commands.
- The installer reports hooks disabled in Codex trust state but deliberately does not override the user's trust choice.

### Fixed

- Repeated session-end events now upsert one summary row per session instead of appending duplicates, while preserving the original `created_at` value and keeping FTS, vector, and graph indexes synchronized.
- Summary migration and resurrection now handle soft-deleted hash collisions safely, preserving one live canonical summary without rewriting unrelated legacy rows.
- Codex upgrades preserve symlink-managed configuration and user handlers that share a hook group with B12, and roll back notify changes if the legacy adapter cannot be retired safely.
- Release version synchronization now includes the shipped OpenCode manifest, closing a packaging drift gap.

### Internal

- Modernized Python package license metadata, upgraded `actions/setup-python` to v7, and added CI coverage for README platform-count drift.

### Field verification

- Verified end-to-end on macOS with both Codex and Claude Code. On a real 112 MB database, the dedupe dry-run predicted 571 removals across 114 sessions, execution matched exactly, a second run reported the database unchanged, zero duplicate sessions remained, and FTS stayed intact.

## [v11.81.5] — 2026-07-20

### Changed

- Report Antigravity as a first-class host in `b12 health`, requiring its MCP configuration, staged native plugin files, and installed plugin state before marking it loadable.

### Fixed

- Keep the launchd daemon plist template strict-XML compatible so Python `plistlib` health checks no longer warn after a successful install, with regression coverage for every shipped plist template and the deployed health-check path.
- Avoid treating Antigravity's shared `.gemini` directory as evidence that the legacy Gemini CLI is installed.

### Internal

- Synchronize contributor heredoc syntax-validation examples with the canonical CI probe so redirected Python heredocs are parsed correctly.

## [v11.81.4] — 2026-07-20

### Changed

- Clarify that the default BGE-M3 embedding model downloads once during setup, with practical size guidance for the default and optional GGUF backends.
- List Google Antigravity consistently in the public supported-platform summary.

### Internal

- Add regression coverage for lifecycle hook adapters and setup documentation verification across supported hosts.

## [v11.81.3] — 2026-07-13

### Added

- Google Antigravity CLI integration — B12 hooks now detect and support the Antigravity coding assistant as a host platform.
- CI check for synchronized package versions across `pyproject.toml`, `package.json`, and `package-lock.json` (both top-level and root package fields), preventing silent drift during releases.

### Fixed

- MCP config template consistency validation — catches mismatches between platform config templates before they reach users.

## [v11.81.2] — 2026-07-10

A maintenance release that hardens OpenCode permission handling, expands regression coverage across the plugin, and aligns public setup guidance with current BGE-M3 and cross-agent behavior.

### Changed
- **Accurate BGE-M3 and GGUF setup guidance.** Documentation now identifies the default FP32 download as roughly 2.2 GB, records the published Q4_K_M (~438 MB) and Q8_0 (~635 MB) artifact sizes, and tells manual-install users to install the optional `gguf` dependency set before enabling the backend. (#155)
- **Consistent installation and supported-tool documentation.** Quick-start examples now use the same executable installer step, the documented support list matches the integrations B12 ships, and setup examples use portable paths. (#143, #153, #154)

### Fixed
- **OpenCode permission pattern arrays now fail closed.** Automatic approval requires every supplied pattern to be a valid trusted B12 tool; mixed, blank, malformed, and runtime non-string entries are rejected instead of being blessed by one trusted value. (#156)

### Internal
- **OpenCode lifecycle and persistence coverage is substantially broader.** Automated checks now exercise memory capture, retrieval, tagging, database updates, FTS restore transitions, embeddings, graph neighbors, session context, working memory, guardrails, and permission allow/deny boundaries. (#148, #156)
- **Embedding fallback behavior is documented in source.** sqlite-vec kNN remains the primary route, with bounded linear scans retained deliberately when ANN is unavailable, disabled, or below threshold; runtime behavior is unchanged. (#145)

## [v11.81.1] — 2026-06-27

Post-release hotfixes from a retroactive **GPT-5.5 + GLM-5.2** review of the v11.81.0 changes (the headless review CLIs had timed out during original development, so those PRs had landed on empirical verification plus the in-PR bot). The fresh two-model pass caught real bugs the bot missed — including a P1 regression and a NameError.

### Fixed
- **Bilingual deferral regression (P1).** A sentence combining a Turkish-negated obligation with the English "will see" hedge — e.g. `gerek yok, we will see how it goes` — scored DECISION instead of baseline. The negation and hedge subtractions ran independently on the original text, so the hedge subtraction re-introduced the Turkish-negated token (`gerek`) into its own residual. The subtractions now chain through a single working string, so neither restores what the other removed (a real obligation alongside a negated one still commits).
- **Capability-drift path crashed instead of exiting.** Fix C's capability-drift branch logged via `_sys.stderr`, but `_sys` was only bound in `_run_as_proxy`, not the extracted `_proxy_session` — so a reconnect that negotiated a different protocol/capability set raised `NameError` instead of exiting cleanly. The import is now in scope, and a drift-exit integration test exercises the path.
- **Reconnect write/clear race.** The proxy's write-failure path could clear the `connected` event *after* a successful reconnect had already set it, wedging stdin forwarding until timeout (and dropping the very session Fix C exists to preserve). It now clears `connected` only if the writer it failed on is still the current one.
- **Reconnect budget is now a hard cap.** A daemon that accepted a connection but never answered the replayed `initialize` could overshoot `B12_MCP_RECONNECT_BUDGET` (fixed 5s readline + uncapped backoff sleeps). All waits are clamped to the remaining deadline.
- **`-32001` synthesis write is guarded.** If the host closed stdout while the proxy was synthesizing retryable errors for in-flight requests, the write raised an unretrieved task exception; it now degrades cleanly.
- **Deadline / commitment heuristic edge cases.** `by end of` is no longer a bare token that fired on non-temporal objects (`by end of the book`) — replaced by a `by (the) end of <temporal>` pattern covering day/week/month/year/quarter, **month names, Q1–Q4, H1/H2**, and next/this, while `by end of day` still fires; the "will see" hedge no longer swallows a real commitment after an unpunctuated ` but ` (`…goes but we must migrate`) and no longer misfires when a comma or dash precedes the wh-continuation (`we'll see, if we need to migrate`); the Turkish possessive deadline `<weekday> günü sonuna kadar` is recognized; and the dead bare-`a` direct-dative alternative was removed.

### Changed
- **The reconnect capability-drift check compares full capabilities, not just top-level keys** — a nested change (e.g. `tools.listChanged` flipping) is now caught via canonical-JSON comparison instead of silently splicing a divergent session onto the host.

### Internal
- New regression tests: bilingual TR-neg + hedge, `by end of` temporal-vs-object (incl. month/quarter), the ` but ` contrast clause, comma/dash before a wh-continuation, `günü sonuna kadar`, and proxy capability-drift clean-exit + nested-drift compatibility. Both models stress-tested the new regexes for ReDoS (clean). Full suite 343 passed.

## [v11.81.0] — 2026-06-27

A "reaper-class" regression audit (a multi-agent sweep for hardening/perf features that quietly break a core path) surfaced 22 confirmed defects; this release ships fixes for all of them plus **Fix C**, the resilient MCP proxy that closes the whole "B12 drops mid-session" class. Each change went through a three-model ceremony (implementation + headless GPT-5.5 / GLM-5.2 review where available + the Codex GitHub App bot as the live review gate).

### Added
- **Fix C — the per-session stdio proxy now reconnects transparently.** When the daemon-side socket closes while the host is still alive (launchd restart, `./install.sh --daemon` redeploy, RSS self-guard `os._exit`, `MAX_CONN` eviction, or a crash), `_proxy_session` re-dials the daemon with capped backoff (total budget `B12_MCP_RECONNECT_BUDGET`, default 30s ≈ one launchd respawn), replays the cached `initialize` handshake — forwarding the replayed response when startup never completed, otherwise swallowing it after a protocol/capability **drift check** — replays `notifications/initialized`, synthesizes a retryable `-32001` error for each in-flight request so the host fails fast instead of hanging, and resumes piping. The host never sees the break. It exits to the legacy "disconnected until manual `/mcp`" behavior only on budget exhaustion or material capability drift. Disable with `B12_MCP_PROXY_RECONNECT=0`. (#141)
- **Approximate-nearest-neighbor vector search is on by default** in `embed_daemon.py` (`_ann_supported` now defaults `enabled=True`, threshold 500), matching the documented default — previously the code default (`enabled=False`, threshold 10000) contradicted the docs and only a config seed enabled it. (#135)

### Fixed
- **Mid-session checkpoint capture was silently dead for 40+ days (P0).** `hooks/memory-checkpoint.sh` omitted `content_hash` from its INSERT (the live upstream-seeded schema declares it `TEXT UNIQUE NOT NULL`), so every checkpoint raised an `IntegrityError` that was swallowed as `dropped_dedup` — 0 of thousands of rows landed. The INSERT now writes `content_hash` + `memory_type` + numeric epoch timestamps via `ON CONFLICT(content_hash) DO NOTHING` (not `INSERT OR IGNORE`, which also swallows real `NOT NULL`/`CHECK` violations), tags the project from the hook's stdin `.cwd` rather than `$PWD`, and adds buffer-retention + a circuit breaker. (#128)
- **The keyword-recall hook ranked best matches LAST.** `hooks/memory-retrieval.sh` computed the BM25 term as `0.40 * (1 / (1 + abs(rank)))` — decreasing in match strength — so the strongest keyword hits scored lowest. Corrected to `0.40 * min(abs(rank)/20, 1.0)`, matching the MCP path (the same inversion fixed server-side in v11.0.0 but never in the hook SQL). (#130)
- **Restoring a soft-deleted memory could corrupt the FTS index.** All three external-content FTS5 indexes (`memory_fts`, `memory_fts_stemmed`, `memory_content_fts`) had an UPDATE sync trigger guarded only on `new.deleted_at IS NULL`, so a restore (`deleted_at` NOT NULL → NULL) issued an FTS5 `delete` for a row already absent from the index → `database disk image is malformed`. A new `_ensure_fts_sync_triggers` helper splits the update logic by `deleted_at` transition (active→active re-index, active→deleted remove, deleted→active insert-only) and migrates existing DBs on the next start. (#139)
- **Duplicate FTS trigger sets double-indexed every write.** A DB upgraded across versions could carry both the legacy upstream `fts_*` triggers and B12's `memory_fts_*` set on the same table; `_ensure_schema` now ensures the soft-delete-aware B12 set and drops the legacy one so a dual-trigger DB self-heals. (#139)
- **The commitment/deadline importance detector over-fired.** Bare weekdays ("we met last Monday", "Happy Friday") scored as deadlines and "we'll see" scored as a commitment. Weekdays now require a deadline context (EN `by/before/until/due[/on][/the end of][/time] <weekday>`; Turkish `<weekday>(dative|günü|akşamı|sonu|numeric) kadar|dek`, comparative "kadar" excluded), and the "will see" deferral idiom is stripped to the clause boundary while a real commitment elsewhere still fires. (#11, #140)
- **Dual-scale importance corrupted ranking.** `importance_score` is written on two scales (fractional `[0,0.95]` and level multipliers `[0.7,2.0]`); the read-side `ORDER BY` sites compared them raw. Normalized at all ranking sites — SessionStart, MCP, the OpenCode plugin (`db.ts` + rebuilt `dist`), and the long-session re-surface path. (#131, #132)
- **Embeddings were silently skipped on store.** The MCP encode timeout (5s) was below the daemon's own budget, so a slow first encode dropped the embedding and the memory was never vector-searchable. The client timeout is now `B12_DAEMON_CLIENT_TIMEOUT` (default 20s) with defensive parsing, and `import` actually backfills the embeddings for its imported rows (scoped to the imported `content_hash`es). (#9, M1, #134)
- **Trigram FTS dropped short tokens.** The trigram tokenizer can't match tokens under 3 chars; the recall path now keeps the `OR` fallback for `< 3`-char (`< 2` for stemmed) terms. (#19, #135)
- **`stat` broke hook output on Linux.** Several hooks used BSD-first `stat -f`, which on GNU coreutils means `--file-system` and poisoned the parsed value. They are now GNU-first (`stat -c`) with an all-digits guard (session-start, proactive-surface, `b12_smoke.sh`). (#8, #136)
- **Proactive surfacing ran unlocked on a failed lock acquire.** `hooks/memory-proactive-surface.sh` fell through to its work even when it couldn't take the lock; it now emits `{}` and exits 0. (#18, #136)
- **The daemon leaked a SQLite connection per request and lost the session summary on an RSS exit.** `embed_daemon.py` now registers each connection before setup and closes it on every path (a `_close_open_conns` registry + `handle_request` finally); the RSS self-guard flushes the current session tracker (not an empty global) before exiting. (#13, #12, #137)
- **The marketplace catalog drifted ~62 releases behind.** `.claude-plugin/marketplace.json`'s plugin-entry version was never synced; `release.sh` now syncs and stages it. The `docs/architecture.md` note that the OpenCode plugin "scrubs nothing" was corrected (it scrubs + caps on its native write path since the v11.80.0 work). (#15, #16, #138)

### Changed
- **Blocking work is off the shared MCP event loop.** `memory_refine` / `memory_surface` (embed socket round-trips, SQLite) and `memory_export` (gzip) ran inline on the FastMCP loop, freezing every connected client; they now offload via a cancellation-safe `_run_locked_offthread` (shield + drain-loop) / `to_thread`. (#133)
- **`install.sh --all` / `--full` now reload the launchd MCP daemon.** Previously only `--daemon` reloaded it, so the documented `git pull && ./install.sh --all` upgrade left the old daemon serving old in-memory code and daemon-side fixes silently didn't activate. The reload preserves a custom `B12_DATA_DIR` and propagates exit status. (#129)

### Internal
- New regression suites: checkpoint INSERT contract, install daemon-reload, retrieval-correctness, surfacing trainers, MCP async offload, embedding pipeline, FTS/ANN coverage, hook reliability, daemon reliability, version/doc drift, FTS trigger dedup + restore-no-corruption, importance signals (EN+TR deadline/commitment edge cases), and the Fix C proxy (handshake observers, drift check, mock-daemon reconnect / synthesized-error / budget-exhaustion). Documentation synced across `README.md` (env-var table: `B12_MCP_PROXY_RECONNECT`, `B12_MCP_RECONNECT_BUDGET`) and `docs/architecture.md` (Fix C, FTS triggers, event-loop offload).

## [v11.80.3] — 2026-06-27

Fix B12 MCP repeatedly disconnecting mid-session in Claude Code. The shared MCP daemon's idle-connection reaper cancelled any client connection idle beyond `B12_MCP_IDLE_TIMEOUT` (default 1800s = 30 min); during a normal coding stretch with no B12 tool call the connection legitimately sat idle and was reaped. The per-session stdio proxy exits on the resulting socket EOF, and Claude Code does **not** auto-respawn an exited stdio MCP server — it shows B12 "disconnected" until a manual `/mcp` reconnect, which only reset the 30-min clock so it dropped again. Root cause independently confirmed by GPT-5.5, GLM-5.2, and Grok review.

### Fixed
- **Idle-connection reaping is now DISABLED by default** (`B12_MCP_IDLE_TIMEOUT` default `1800` → `0`) in `b12_mcp_daemon.py` and in the `config/com.b12.mcp.daemon.plist` launchd template. Reaping a live-but-idle session was never client-invisible (the "host respawns the proxy on next use" premise is false for Claude Code) and was never needed for cleanup: a closed tab, a crashed host, and a SIGKILL'd proxy all deliver socket EOF, so connections track open editors 1:1 and self-clean. Set `B12_MCP_IDLE_TIMEOUT>0` to re-enable (not recommended for Claude Code).

### Changed
- **`B12_MCP_MAX_CONN` default `64` → `256`.** With the reaper off, the connection-cap evictor is the remaining intentional drop path (it cancels via the same client-visible code path), so the cap is raised well above realistic concurrency and documented as an emergency backstop only.
- Corrected the now-false "reaping is client-invisible / Claude Code respawns the proxy" comments in `b12_mcp_daemon.py`, `b12_mcp_server.py:_run_as_proxy`, and `docs/architecture.md`, and synced the README env-var table. The remaining socket-close triggers (cap eviction, RSS self-guard `os._exit`, launchd restart, daemon redeploy) are documented as still surfacing a one-time drop, to be addressed by a future reconnect-with-`initialize`-replay proxy (Fix C).

## [v11.80.2] — 2026-06-24

Fix an unbounded-memory defect in the SessionStart "likely-next files" PageRank feature that could exhaust machine RAM. `file_pagerank._pagerank` built a dense `n × n` float32 matrix with no node cap, and both SessionStart and `b12_smoke.sh` ran it against `$HOME` (~167k code files) — at that size the matrix is ~112 GB per process, so concurrent runs exhausted RAM, starved the macOS WindowServer, and tripped the userspace watchdog into a kernel panic + reboot. The fix is defense-in-depth: no hook, smoke run, or session CWD can drive pagerank into a multi-GB allocation, and normal repos are unaffected.

### Fixed
- **`file_pagerank._pagerank` is now sparse.** It power-iterates over the adjacency lists as three flat `(src, dst, weight)` arrays with a vectorized `np.add.at` scatter-add — O(nodes + edges) memory, never a dense `n × n` matrix. A 100k-node graph uses a few MB instead of tens of GB, and the result reproduces the former dense ranking to float rounding (top-N identical; covered by a sparse-vs-dense oracle test).
- **`b12_smoke.sh` no longer drives the hooks against `$HOME`.** It builds a tiny throwaway git repo (two importing files, removed on exit) that still exercises session-start and retrieval, with a bounded footprint.
- **The SessionStart watchdog no longer holds the hook's stdout pipe open.** Its `sleep` child inherited the pipe, so a pipe-capturing consumer blocked ~15s after the hook had finished; the watchdog's stdio is now redirected to `/dev/null`.

### Added
- **Node cap.** `top_n` refuses a root with more than `B12_PAGERANK_MAX_NODES` (default 20000) candidate files — it logs the reason and returns `[]` *before* reading any file. `0` disables the cap; the cap is part of the 24h cache identity, so changing or disabling it re-ranks instead of serving a stale cap-skip.
- **SessionStart pagerank guard.** The hook skips pagerank when the CWD is `$HOME` / `/`, is not inside a git work tree (`git rev-parse --is-inside-work-tree`, so subdirectories and linked worktrees still rank), or exceeds the node cap. Provider discovery aside, the pre-count and rank phases both run in the **parent shell** (so the cleanup trap can see the child), as **tracked background children** under a **shared wall-clock budget** derived from the 15s self-watchdog; on expiry the whole **process group** is SIGKILLed. The `find` pre-count stops as soon as `MAX+1` matches are seen (an oversized tree is never fully traversed) and prunes the same directories `file_pagerank` does (including dot-dirs). The 24h pagerank cache is preserved.
- **`file_pagerank` process self-limits.** Run as a script it installs a SIGALRM wall-clock self-timeout (`B12_PAGERANK_TIMEOUT_S`, default 8s; orphan-proof — fires even if the parent shell is killed mid command-substitution), calls `os.setsid()` so a caller's group-kill is clean, and best-effort sets `RLIMIT_AS` (`B12_PAGERANK_MAX_MEM_MB`, default 2048; a real backstop on Linux, a no-op on macOS which refuses to let a process lower its own address-space limit). `B12_PAGERANK_TIMEOUT_S=0` disables the wall-clock kill.
- **Daemon RSS self-guards.** `embed_daemon.py` (`B12_EMBED_MAX_RSS_MB`, default 6144) and `b12_mcp_daemon.py` (`B12_MCP_MAX_RSS_MB`, default 2048) log and exit cleanly when peak RSS exceeds the ceiling (the host respawns a fresh process). Built on a shared `shared_patterns.rss_exceeds` (`getrusage(ru_maxrss)`) — a pure read, so it works on macOS where `RLIMIT_AS` / `ulimit -v` are not enforced. `ru_maxrss` is normalized per platform: bytes on Darwin, kibibytes (×1024) on Linux and the BSDs.

### Internal
- New regression tests: `scripts/tests/test_file_pagerank_oom.py` (no dense `n × n` allocation in source; sparse == dense oracle; a 20k-node graph trips no dense constructor — `zeros`/`empty`/`ones`/`full`, tuple or list shaped; the node cap returns `[]` + logs; the cap-skip is not served after the cap changes; a normal repo still ranks; `b12_smoke.sh` no longer targets `$HOME`), `scripts/tests/test_rss_self_guard.py` (the `rss_exceeds`/`rss_bytes` disabled / fail-open / over-ceiling contracts and the Darwin-bytes vs Linux/BSD-KiB normalization), and `tests/hooks/test_pagerank_guard.py` (session-start skips pagerank on a `$HOME` / non-git / oversized CWD, ranks from a repo subdirectory, and honors the `=0` opt-outs).
- README "Environment variables" gains a Memory-safety guards table; `docs/architecture.md` documents the layered fix. Both note the macOS reality: `ulimit -v` / `RLIMIT_AS` are not enforced there, so the `getrusage` guards, the SIGALRM self-timeout, and the node cap are the effective protections.

## [v11.80.1] — 2026-06-24

Phase-2 follow-up cleanup: remove the dead SessionEnd identity-correction cascade and narrow the weekly-scan gitleaks allowlist. No functional behavior change (the removed cascade never ran).

### Removed
- **The SessionEnd identity-correction cascade** (`hooks/memory-session-end.sh`) is removed. It was dead code — `user_messages` was never defined in the embed-script heredoc, so the whole block raised `NameError` into a swallowing `except` and never ran. Its behavior (regex-scan user messages → string-replace `old→new` across up to 10 existing memories, rewriting their content) was destructive and untested in practice, with a real false-positive corruption risk (e.g. casual Turkish phrasing). It was deleted rather than revived; a properly designed and tested version can be reintroduced if the feature is wanted.

### Internal
- **`.gitleaks.toml`** now allowlists a historical false positive by **value**: a docstring in the now-deleted `docs/B12_llm_extraction_design.md` (`Requires ANTHROPIC_API_KEY. Default model: claude-haiku-4-5-20251001`) made the `generic-api-key` rule match the **Claude model identifier**, not a real key. Allowlisting the model-id value (rather than the whole file path) suppresses only this exact false positive wherever it appears, while a real secret in any path is still caught. PR/push scans (new commits only) were unaffected; only the weekly full-history scan flagged it.

## [v11.80.0] — 2026-06-23

Phase 2 (PR-3a/3b/3c): the write-side **secret cap** is centralized and extended to **every** B12 write path, plus a deterministic `memory_type` importance floor. A credential is never amplified above baseline, and the OpenCode plugin no longer persists one raw.

### Changed
- **Write-side importance is now finalized through one chokepoint, `b12_importance.finalize_importance(content, supplied, memory_type)`.** It returns baseline for a credential-shaped string (overriding the heuristic, the type floor, and any caller/LLM-supplied value), and otherwise the strongest of the heuristic score, a new `memory_type` floor, and the supplied value (RET-3-normalized before comparison so dual-scale inputs are compared correctly). Every Python writer routes through it — MCP `memory_store`, `write_time_merge` (insert + merge), the checkpoint hook, the PreCompact hook, and the CLI store — so the secret-never-amplified cap is enforced uniformly instead of per-writer. (#122)

### Added
- **`memory_type`→importance floor** — inherently-valuable memory types floor at the fact/decision band even when their content carries no surface signal, closing the typed slice of the importance gap deterministically (the cheap alternative to the shelved ML head). The map covers the repo's real type vocabulary: the canonical types from classification (`decision`→decision band; `error_fix`/`learning`/`preference`/`observation`/`knowledge`→fact band) plus the raw aliases a caller or the LLM classifier can pass un-normalized (`error`/`error fix`/`bugfix`/`gotcha`/`fact`/`feedback`/`progress`/`architecture`/`pattern`/`reference`/`review`/`audit`/`test`/`infra`/…). Generic/bulk types (general/note/session_summary) get no floor. `merge_or_insert`'s `memory_type` argument is threaded into finalization so a typed row whose metadata doesn't duplicate the type is still floored. (#122)

### Fixed
- **The checkpoint hook, PreCompact hook, and CLI store no longer bypass the secret cap.** They previously set importance themselves (`max(score, 0.7)`, a hard-coded `1.5`, raw caller value) without re-applying `is_secret()`, so a credential row could land above baseline there; routing them through `finalize_importance` holds them at baseline. (#122)
- **The remaining Python direct-INSERT writers no longer bypass the secret cap.** The SessionEnd summary writer, the SessionEnd Identity-Correction insert, and Codex `store_memory` now apply the chokepoint's secret cap via the public `is_secret()` — a credential-bearing capture (PII-scrubbed to `[REDACTED:…]`) is held at baseline instead of keeping its hard-coded high importance (`1.0–2.0`/`2.0`/caller value). These writers assign importance from **context** (summary richness, correction level, per-category value), so the cap is applied while their deliberate value is preserved — the full heuristic/type-floor is intentionally not applied, as it would override the context value and could drop a level below the un-normalized downstream resurfacing filters (`b12_long_session >= 0.7`/`0.8`). (#123)
- **The OpenCode plugin no longer persists secrets raw.** Its TypeScript write path (`plugins/opencode/src/lib/db.ts`) ran no scrubber, so a captured credential was stored verbatim — the last remaining raw-secret leak. A new TypeScript scrubber (`src/lib/scrubber.ts`, a faithful port of `b12_pii_scrubber`'s credential patterns, parity-tested) now redacts content to `[REDACTED:…]` before it is hashed or stored on both the `storeLocked` and `storeWorkingMemory` paths, and caps a credential-bearing memory's importance at baseline. Honors `B12_DISABLE_PII_SCRUB`. With this, **every** B12 write path (Python + the OpenCode plugin) holds credentials at baseline and never persists them raw. (#124)

### Internal
- New `finalize_importance` / `_TYPE_FLOOR` / `_normalize_supplied` tests (secret cap over everything, type floor, heuristic-beats-floor, supplied-preserved-when-stronger, bad-supplied ignored) and a TypeScript scrubber parity suite; `is_secret(content)` is now public. `docs/DESIGN-Phase2-Importance.md` §4 updated to document the cap across every write path (the five generic-content Python writers via `finalize_importance`, the context-importance writers + the OpenCode plugin via the secret cap). (#122, #123, #124)

## [v11.79.0] — 2026-06-23

Phase 2 PR-2c/2d: the importance-gap audit (with a typed/untyped breakdown) and the design reference. Concludes the importance work — the ML head (PR-2e) is shelved.

### Added
- **`docs/DESIGN-Phase2-Importance.md`** — canonical design reference for the write-side importance scorer: the signal taxonomy, the 11-language lexicons + script-aware matching, the secret-never-amplified invariant (honored by writers that store the scorer's output; the checkpoint/PreCompact/CLI bypasses and the OpenCode-plugin raw-secret gap are documented as follow-ups), ReDoS safety, the RET-3 read-path freeze, and the ML-gate decision. (#121)

### Internal
- **`scripts/audit_importance_gap.py`** — read-only corpus audit (`mode=ro`, never writes) that measures the "importance gap": high-value memories the heuristic would only score at baseline. PII/secret-scrubs and truncates samples (forced even under `B12_DISABLE_PII_SCRUB`), excludes TTL-expired and secret-suppressed rows, and **splits the gap into typed vs untyped by `memory_type`** — so a corpus of well-typed memories (error_fix/decision/learning/…) reads as "closable by a cheap `memory_type`→importance mapping," not "build the ML head." On the live corpus the gap is ~97% typed and only ~0.5% untyped, so the gated ML classifier (PR-2e) is **shelved**. (#119, #120)

## [v11.78.0] — 2026-06-23

Phase 2 PR-2b: automatic importance scoring goes multilingual — 11 languages.

### Added
- **Multilingual importance lexicons** — automatic, no-manual-tagging importance scoring now covers **11 languages** (the EN/TR core plus zh, hi, es, fr, ar, ru, pt, id, de). Each language adds native-verified remember (→ memorable), decision (→ decision), and trivial (→ trivial, exact-match only) cues, matched script-aware: word-boundary for spaced scripts, NFKC-normalized substring for CJK / Devanagari / Arabic (Arabic also tashkeel-stripped). (#118)
- Language is auto-detected by script presence; `b12_importance.score(content, lang_code=...)` overrides it (and scopes the trivial check), and `B12_IMPORTANCE_UNION_MODE=1` checks every lexicon. (#118)

### Changed
- Lexicons are curated for **precision** — ambiguous homonyms and short substrings were excluded per-language, and English-colliding ASCII transliterations are omitted, so checking the Latin-script lexicons against English/Turkish text produces **no cross-language false positives** (covered by control tests). (#118)

### Internal
- Read-side ranking and the RET-3 dual-scale parity are untouched; EN/TR scores stay bit-identical (NFKC is identity for ASCII and precomposed Turkish letters). New multilingual tests cover per-language remember/decision/trivial, cross-language and EN/TR controls, mixed-script, `lang_code` (incl. trivial scoping), `_candidate_langs`, and a ReDoS guard. (#118)

## [v11.77.0] — 2026-06-23

First Phase-2 release: automatic, language-aware importance scoring at write time.

### Added
- **Automatic importance signal taxonomy** (`scripts/b12_importance.py`) — memories are scored into importance bands at store time with no manual tagging, via six language-agnostic signals layered on the existing remember/decision/fact tokens: explicit save-cues (→ memorable), commitment/obligation verbs (→ decision, negation-aware), deadlines/dates, `@handle`/email person mentions, numeric-with-context values, and identifiers (PR#/git-SHA/host-path) (→ fact). English + Turkish today (more languages planned). This feeds the importance/reinforcement-modulated FSRS aging so genuinely valuable memories surface and stay discoverable. (#117)
- Importance is now auto-scored on the **MCP `memory_store` write path** too (Cursor / Cline / Gemini / Kimi / OpenCode / Grok), not just hook capture; a caller-supplied `importance_score` is preserved. (#117)

### Fixed
- **Credential-bearing content is never amplified, on every write path.** A detected secret — using the shared `b12_pii_scrubber` patterns (so the two can't drift) and recognizing the scrubber's own `[REDACTED:…]` marker — caps the memory at baseline importance, overriding even a caller- or LLM-supplied value, across `memory_store`, the merge insert path, the legacy metadata-string format, and semantic merges. The scorer never stores or logs the secret value (redaction stays the scrubber's job). (#117)
- Importance scoring is **ReDoS-safe**: the email / host-path / identifier regexes are bounded to linear matching, so a large pasted blob can no longer stall the synchronous store path. (#117)

### Internal
- Read-side ranking (MCP `_unified_score`, the retrieval-hook SQL, and the OpenCode `unifiedScore`) is untouched; the RET-3 dual-scale parity stays green. New `scripts/tests/test_importance_signals.py` (53 cases) covers every signal, the secret-skip cap across all write paths, EN/TR negation and Turkish-morphology edges, and a ReDoS performance guard. (#117)

## [v11.76.0] — 2026-06-20

### Added
- **`scripts/release.sh`** — one-command release helper. `--check` reports whether a release is due (commits since the last tag, user-facing subset, suggested semver bump; handles shallow/tagless clones). `<X.Y.Z> <notes-file>` cuts the release: syncs every version touchpoint, prepends the CHANGELOG section + a README "Changelog (recent)" entry, commits, annotated-tags, and creates the GitHub release. Downgrade-guarded; `--dry-run` previews without committing.
- **Proactive release trigger** (`AGENTS.md` + `CLAUDE.md`) — whichever AI assistant is working in the repo (Claude Code, Codex, Gemini, OpenCode, Hermes, …) detects release-worthy work and prompts the owner to cut a release, then curates the notes and runs the helper. Keeps the manual hand-curated release model (owner gates tag timing) while removing the toil — no CI/auto-publish toolchain added.

### Fixed
- `package-lock.json` is now version-synced on every release (it had drifted to 11.74.1); `docs/releasing.md` documents it as a release touchpoint.

## [v11.75.0] — 2026-06-20

First release since the repository went public (2026-05-24). Headlines: the
going-public privacy/security hardening, the BB1 per-connection SQLite
concurrency model, and a new importance/reinforcement-modulated memory-aging
model applied consistently across all three ranking surfaces.

### Added
- OpenCode plugin ranking now has full 3-surface parity with MCP and the hook: same 4-term effective-stability model and the same env tuning (`B12_AGING_ALPHA`, `B12_WEIGHT_*`). (#114)
- `docs/releasing.md` — the manual-release ritual, version-touchpoint sync checklist, and semver rules.

### Changed
- **Memory aging is now importance/reinforcement-aware:** importance and reuse modulate the FSRS decay curve (effective stability), so valuable old memories stay discoverable instead of fading on a fixed schedule — across MCP, the retrieval hook, and OpenCode. (#113, #114)
- **Multi-tab contention eliminated (BB1):** per-connection SQLite — concurrent reads, all writes serialized through one writer thread (`BEGIN IMMEDIATE`), no event-loop blocking across sessions. (#109)
- Daemon no longer blocks concurrent sessions on retrieval/classification (offloaded to worker threads); rare admin ops (consolidate / import / dashboard) are offloaded off the event loop too. (#95, #110)
- Checkpoint capture auto-scores memory importance on save — no manual tagging needed. (#113)
- Daemon cold-load ~50% faster (≈9.4s → 4.7s) via cached embedding-model downloads. (#92)
- Daemon reaps idle tab connections and truncates the WAL to prevent unbounded file growth on long-lived sessions. (#108)
- Switched to manual hand-curated releases; removed the semantic-release toolchain and auto-publish machinery. (#97)
- Pinned runtime/trainer dependency bounds (mcp, sentence-transformers, sqlite-vec, fsrs, setfit, onnx) to prevent silent major-version upgrades on fresh installs. (#97)
- Removed 38 internal working docs containing personal data; scrubbed maintainer email, private quotes, and collaborator references from the files kept. (#105)
- Expanded privacy rules to cover all git surfaces (commit messages, branch/tag names, PR/issue titles, release notes, CI artifacts) with history-rewrite hygiene guidance. (dac7f54)
- Migrated hardcoded personal paths to portable `/path/to/B12` placeholders for shareability. (#104)
- README capture-mode table clarifies automatic (7 platforms) vs MCP-only (6 platforms) capture, adds the Grok row, and corrects the MCP server doc (13 tools / 2295 lines). (#99)

### Fixed
- PII and secrets (API keys, private keys, credentials, passwords) are now scrubbed on **every** memory write path — MCP store, summaries, and buffer files — not just specific flows. (#93)
- LLM extraction (when enabled) aborts before sending to remote providers if the PII scrubber is unavailable (no unredacted egress), treats transcript content as data via an anti-injection clause, and no longer truncates output (max-tokens cap defaults to 4096). (#100)
- Exact-KNN recall is enabled by default — memory search returns true nearest neighbors (100% fidelity vs ~15% on the legacy LIMIT-500 path). (#108)
- Importance scores apply correctly across all read paths (MCP, hook, OpenCode) without being halved — the 0.95 maximum is preserved. (#103)
- Merged memories re-embed after content updates (no silent semantic-search loss); recall sorts newest-first when vector search is disabled; date filters respect UTC instead of local time. (#94)
- Grok lifecycle hooks now store memories reliably — four independent breakages (path resolution, imports, function signatures, env vars) repaired with end-to-end test coverage. (#96)
- Self-healing embedding-model configuration auto-corrects misaligned Claude/Codex setups during install, fixing hidden memory-retrieval degradation. (#92)
- Embedding and spaced-repetition failures are logged instead of silently swallowed; the installer degrades gracefully (with a warning) on malformed config instead of aborting after deploying hooks. (#98)
- Codex turn-end no longer hangs — detached the background sleeper's stdio from the Codex pipe (>10s → ~77ms). (`21f5bb9`)
- Checkpoint hook latency cut by collapsing four file-scan passes into one and removing unused Perl timing forks. (#111)
- CI now gates the comprehensive `scripts/tests/` Python suite (~140 tests: PII scrubber, MCP, CLI, health, retrieval, async, Grok) instead of hook-smoke checks only. (#101)

### Internal
- Redesigned the DB access layer for thread safety: reads via a thread pool of thread-owned connections, writes via a single serialized writer thread (SQLite WAL + per-connection model). (#109)
- Optimized hook stdin parsing from per-field `jq` forks to a single-pass parse with a U+001F field separator. (#112)
- Removed dead code: `scripts/ebbinghaus.py` (import-dead; the live FSRS decay is inlined in `_unified_score`); added `*.egg-info/` to `.gitignore`. (#112)
- Updated retrieval tests to verify re-embed behavior and the importance-modulated aging across all ranking surfaces. (#102)
- Genericized internal fork-name attribution in `session_context` code comments. (#107)

## [11.74.1](https://github.com/dorukardahan/B12/compare/v11.74.0...v11.74.1) (2026-05-21)


### Bug Fixes

* resolve B12 Clawpatch audit findings ([0a39ce1](https://github.com/dorukardahan/B12/commit/0a39ce118f5337a4452d5d737a38e9f7474fae34))

# [11.74.0](https://github.com/dorukardahan/B12/compare/v11.73.0...v11.74.0) (2026-05-20)


### Features

* **demo:** adapt OrangeClaudeTerminal banner to Ink ([#77](https://github.com/dorukardahan/B12/issues/77)) ([7f0b408](https://github.com/dorukardahan/B12/commit/7f0b408f5f7785e85174adf3018c1a13b0aa7fb4))

# [11.73.0](https://github.com/dorukardahan/B12/compare/v11.72.0...v11.73.0) (2026-05-20)


### Features

* **demo:** English content + faithful Claude Code v2.1.x banner ([#76](https://github.com/dorukardahan/B12/issues/76)) ([e22fcc8](https://github.com/dorukardahan/B12/commit/e22fcc812220ba84d2476e5487a41a2fb7d9e7cd))

# [11.72.0](https://github.com/dorukardahan/B12/compare/v11.71.0...v11.72.0) (2026-05-20)


### Features

* **demo:** Ink-rendered Claude Code TUI sim — pixel-close (v11.72.0) ([#75](https://github.com/dorukardahan/B12/issues/75)) ([753ff41](https://github.com/dorukardahan/B12/commit/753ff41cf694f6a887c9978fd28447e8eb58f12b))

# [11.71.0](https://github.com/dorukardahan/B12/compare/v11.70.0...v11.71.0) (2026-05-20)


### Features

* **demo:** high-fidelity B12 walkthrough — live retrieval pill (v11.71.0) ([#74](https://github.com/dorukardahan/B12/issues/74)) ([163c909](https://github.com/dorukardahan/B12/commit/163c9097300178b50cf68d54abdead18ccff62a3)), closes [hi#fidelity](https://github.com/hi/issues/fidelity) [hi#fidelity](https://github.com/hi/issues/fidelity)

# [11.70.0](https://github.com/dorukardahan/B12/compare/v11.69.0...v11.70.0) (2026-05-20)


### Features

* **demo:** real Claude Code session GIF — replaces synthetic MCP-tool demo ([#73](https://github.com/dorukardahan/B12/issues/73)) ([e6447a8](https://github.com/dorukardahan/B12/commit/e6447a853e3fd0e9f8922609d14c84f20587ef6b))

# [11.69.0](https://github.com/dorukardahan/B12/compare/v11.68.0...v11.69.0) (2026-05-20)


### Features

* **bench:** LoCoMo 9-cell matrix + benchmark workflow ([#72](https://github.com/dorukardahan/B12/issues/72)) ([d56179c](https://github.com/dorukardahan/B12/commit/d56179c6104404c523b8aaf80b9518f8d4b7346a)), closes [#9](https://github.com/dorukardahan/B12/issues/9)

# [11.68.0](https://github.com/dorukardahan/B12/compare/v11.67.0...v11.68.0) (2026-05-20)


### Features

* **demo:** VHS-rendered demo.gif + walkthrough doc ([#71](https://github.com/dorukardahan/B12/issues/71)) ([471645d](https://github.com/dorukardahan/B12/commit/471645d949a8217dbc3c255ac1839329a3b53048))

# [11.67.0](https://github.com/dorukardahan/B12/compare/v11.66.0...v11.67.0) (2026-05-20)


### Features

* **ml:** classifier retrain on bge-m3 1024-dim + reproducible recipe ([#70](https://github.com/dorukardahan/B12/issues/70)) ([a13d8ac](https://github.com/dorukardahan/B12/commit/a13d8ac89bbd8fe3b6d892ac37bb0452231b1301)), closes [#56](https://github.com/dorukardahan/B12/issues/56) [#56](https://github.com/dorukardahan/B12/issues/56)

# [11.66.0](https://github.com/dorukardahan/B12/compare/v11.65.0...v11.66.0) (2026-05-20)


### Features

* **quality:** write-time fragment gate (re-opened from [#59](https://github.com/dorukardahan/B12/issues/59) after PR [#57](https://github.com/dorukardahan/B12/issues/57) squash) ([#69](https://github.com/dorukardahan/B12/issues/69)) ([52c3869](https://github.com/dorukardahan/B12/commit/52c386982aaf136f2c1bcfd1477160c4e2dbc0a8))

# [11.65.0](https://github.com/dorukardahan/B12/compare/v11.64.0...v11.65.0) (2026-05-20)


### Features

* **amp:** MCP template + --amp install flag (Cody → Amp pivot) ([#62](https://github.com/dorukardahan/B12/issues/62)) ([4151157](https://github.com/dorukardahan/B12/commit/415115714a1b1694e14ff6dd5d1e16b0d7043c2a))

# [11.64.0](https://github.com/dorukardahan/B12/compare/v11.63.0...v11.64.0) (2026-05-20)


### Features

* **jetbrains:** paste template + README docs (no install.sh wiring) ([#63](https://github.com/dorukardahan/B12/issues/63)) ([ef1c740](https://github.com/dorukardahan/B12/commit/ef1c7407087bb8d304bc01c8e51c8b9389182098))

# [11.63.0](https://github.com/dorukardahan/B12/compare/v11.62.0...v11.63.0) (2026-05-20)


### Features

* **install:** no-flag default → safe-defaults for first-run ([#64](https://github.com/dorukardahan/B12/issues/64)) ([456603a](https://github.com/dorukardahan/B12/commit/456603a4a5bdf4f5f918ed6f75e5537eb65d5a8d))

# [11.62.0](https://github.com/dorukardahan/B12/compare/v11.61.0...v11.62.0) (2026-05-20)


### Features

* **security:** PII / secret scrubber + 11 unit tests + write-time wiring ([#67](https://github.com/dorukardahan/B12/issues/67)) ([a05aebe](https://github.com/dorukardahan/B12/commit/a05aebed78dec396216b0f91b33192f2c08c0eb2))

# [11.61.0](https://github.com/dorukardahan/B12/compare/v11.60.0...v11.61.0) (2026-05-20)


### Features

* **mcp:** memory_delete tool + b12_gc.collect_one helper ([#58](https://github.com/dorukardahan/B12/issues/58)) ([50fbb3d](https://github.com/dorukardahan/B12/commit/50fbb3dae02a33da9aa1976a64986d07ba2d7a16))

# [11.60.0](https://github.com/dorukardahan/B12/compare/v11.59.0...v11.60.0) (2026-05-20)


### Features

* **maint:** GC cron default-on, 90-day TTL, --no-gc-cron opt-out ([#60](https://github.com/dorukardahan/B12/issues/60)) ([bf84b90](https://github.com/dorukardahan/B12/commit/bf84b90b52da41ebceaa44e1bea2f14574f7bf21))
* **quality:** NLI surface threshold + fragment pre-filter + migration ([#57](https://github.com/dorukardahan/B12/issues/57)) ([a3d52bb](https://github.com/dorukardahan/B12/commit/a3d52bb8154bfdf00de8a8561f437d4cf0934259))

# [11.59.0](https://github.com/dorukardahan/B12/compare/v11.58.2...v11.59.0) (2026-05-20)


### Features

* **cline:** TaskComplete + PreCompact delegation + _parse_cline ([#61](https://github.com/dorukardahan/B12/issues/61)) ([e5f219c](https://github.com/dorukardahan/B12/commit/e5f219c96c55f53ca70f9a6cdfa94cfd6c8a515f)), closes [cline#7510](https://github.com/cline/issues/7510) [cline#7513](https://github.com/cline/issues/7513)

## [11.58.2](https://github.com/dorukardahan/B12/compare/v11.58.1...v11.58.2) (2026-05-19)


### Bug Fixes

* **classifier:** dim-guard warning + B12_CLASSIFIER_BACKEND=off escape hatch ([#56](https://github.com/dorukardahan/B12/issues/56)) ([814690f](https://github.com/dorukardahan/B12/commit/814690f3e053450851270f2c6326dbad7dda992b)), closes [#23](https://github.com/dorukardahan/B12/issues/23)

## [11.58.1](https://github.com/dorukardahan/B12/compare/v11.58.0...v11.58.1) (2026-05-19)


### Bug Fixes

* **grok:** templatize .mcp.json + SKILL.md paths ([ae49620](https://github.com/dorukardahan/B12/commit/ae4962090c4fca9c1d30bb9acb2e3d98535503ab))

# [11.58.0](https://github.com/dorukardahan/B12/compare/v11.57.0...v11.58.0) (2026-05-19)


### Features

* **continue:** auto-install B12 lifecycle hooks to ~/.continue/settings.json ([#55](https://github.com/dorukardahan/B12/issues/55)) ([c30704d](https://github.com/dorukardahan/B12/commit/c30704db6e3895844544f917e703521261894736))

# [11.57.0](https://github.com/dorukardahan/B12/compare/v11.56.0...v11.57.0) (2026-05-19)


### Features

* **cc:** SessionEnd idle-timeout skip (B12_IDLE_TIMEOUT_SECONDS) ([#54](https://github.com/dorukardahan/B12/issues/54)) ([5c23731](https://github.com/dorukardahan/B12/commit/5c23731010dafbde82164856e5a605359270150e))

# [11.56.0](https://github.com/dorukardahan/B12/compare/v11.55.0...v11.56.0) (2026-05-19)


### Features

* **zed:** MCP context_server template + --zed install flag ([#53](https://github.com/dorukardahan/B12/issues/53)) ([7668a69](https://github.com/dorukardahan/B12/commit/7668a69bf1d2d1c17c8c3cd4158143b5a80d21dd)), closes [#1](https://github.com/dorukardahan/B12/issues/1) [#2](https://github.com/dorukardahan/B12/issues/2) [#1](https://github.com/dorukardahan/B12/issues/1) [#2](https://github.com/dorukardahan/B12/issues/2)

# [11.55.0](https://github.com/dorukardahan/B12/compare/v11.54.0...v11.55.0) (2026-05-19)


### Features

* **maint:** soft-delete GC + VACUUM ([#51](https://github.com/dorukardahan/B12/issues/51)) ([f900fa8](https://github.com/dorukardahan/B12/commit/f900fa85ce465c927cd826bbc9a41c7b8aec73c7)), closes [#1](https://github.com/dorukardahan/B12/issues/1) [#2](https://github.com/dorukardahan/B12/issues/2)

# [11.54.0](https://github.com/dorukardahan/B12/compare/v11.53.0...v11.54.0) (2026-05-19)


### Features

* **opencode:** [M#] macro verbs ingestion ([#50](https://github.com/dorukardahan/B12/issues/50)) ([614aedc](https://github.com/dorukardahan/B12/commit/614aedcc49c4bceee8c26f8f3e124ca496cf817d)), closes [hi#value](https://github.com/hi/issues/value) [M#decision](https://github.com/M/issues/decision) [M#decision](https://github.com/M/issues/decision) [M#learning](https://github.com/M/issues/learning) [M#preferrence](https://github.com/M/issues/preferrence) [M#todo](https://github.com/M/issues/todo) [#1](https://github.com/dorukardahan/B12/issues/1) [M#decision](https://github.com/M/issues/decision) [#2](https://github.com/dorukardahan/B12/issues/2)

# [11.53.0](https://github.com/dorukardahan/B12/compare/v11.52.0...v11.53.0) (2026-05-19)


### Features

* **common:** cross-platform DB-path resolver ([#52](https://github.com/dorukardahan/B12/issues/52)) ([0556758](https://github.com/dorukardahan/B12/commit/05567588ab5cd34be6e08af7efd3806f3b1a1df4))

# [11.52.0](https://github.com/dorukardahan/B12/compare/v11.51.0...v11.52.0) (2026-05-19)


### Features

* **codex:** _all_tools ingestion for cloud_exec/cloud_apply (Phase E self-improve E1) ([#48](https://github.com/dorukardahan/B12/issues/48)) ([c41bb58](https://github.com/dorukardahan/B12/commit/c41bb5871b307b6dab33862934da730941dfe256))

# [11.51.0](https://github.com/dorukardahan/B12/compare/v11.50.0...v11.51.0) (2026-05-19)


### Features

* **cline:** wire B12 hooks into ~/.cline/hooks/ (TaskStart + UserPromptSubmit + PreCompact) ([#47](https://github.com/dorukardahan/B12/issues/47)) ([18226ab](https://github.com/dorukardahan/B12/commit/18226ab5357ca78adb7b5ab90bf901234c21768b)), closes [post-#46-merge](https://github.com/post-/issues/46-merge) [post-#46](https://github.com/post-/issues/46)

# [11.50.0](https://github.com/dorukardahan/B12/compare/v11.49.0...v11.50.0) (2026-05-19)


### Features

* **continue:** MCP template + transcript adapter + --continue install flag ([#46](https://github.com/dorukardahan/B12/issues/46)) ([99981a3](https://github.com/dorukardahan/B12/commit/99981a32e966aabf521444386365a1721ea11b97))

# [11.49.0](https://github.com/dorukardahan/B12/compare/v11.48.0...v11.49.0) (2026-05-19)


### Features

* **cc:** C13 24h smoke harness + C14 ANN index over memory_embeddings ([#43](https://github.com/dorukardahan/B12/issues/43)) ([64b952f](https://github.com/dorukardahan/B12/commit/64b952fb7a4dab2e7cb8e9ee60660f8a5a69ecc6)), closes [#1](https://github.com/dorukardahan/B12/issues/1) [#2](https://github.com/dorukardahan/B12/issues/2)

# [11.48.0](https://github.com/dorukardahan/B12/compare/v11.47.0...v11.48.0) (2026-05-19)


### Features

* **cc:** SubagentStart per-agent recall + agent-teams teammate-aware SessionStart ([#44](https://github.com/dorukardahan/B12/issues/44)) ([84824ce](https://github.com/dorukardahan/B12/commit/84824ce1cc063698315e7fe0a95bd6c131ece552)), closes [anthropics/claude-code#52628](https://github.com/anthropics/claude-code/issues/52628) [#1](https://github.com/dorukardahan/B12/issues/1) [#2](https://github.com/dorukardahan/B12/issues/2) [#2](https://github.com/dorukardahan/B12/issues/2)

# [11.47.0](https://github.com/dorukardahan/B12/compare/v11.46.0...v11.47.0) (2026-05-19)


### Features

* **cc:** Cursor MDC globs Auto-Attached + PageRank file-rank in SessionStart ([#45](https://github.com/dorukardahan/B12/issues/45)) ([993e6ea](https://github.com/dorukardahan/B12/commit/993e6ead90c3e47146ab45668f6bc3f8e23fe97a))

# [11.46.0](https://github.com/dorukardahan/B12/compare/v11.45.0...v11.46.0) (2026-05-18)


### Features

* **hooks:** Codex PreToolUse + PostToolUse + PreCompact + cloud bridge (CX2) ([#42](https://github.com/dorukardahan/B12/issues/42)) ([1705b4b](https://github.com/dorukardahan/B12/commit/1705b4b1b632fa577509d0fb869077ee85c42ee9))

# [11.45.0](https://github.com/dorukardahan/B12/compare/v11.44.0...v11.45.0) (2026-05-18)


### Features

* **hooks:** Codex Round 0 + SessionStart/Stop/UserPromptSubmit (CX0+CX1) ([#41](https://github.com/dorukardahan/B12/issues/41)) ([d67b9a5](https://github.com/dorukardahan/B12/commit/d67b9a51ce74e145a327ef4369e3f4df5d1deb78)), closes [#22861](https://github.com/dorukardahan/B12/issues/22861) [#22008](https://github.com/dorukardahan/B12/issues/22008) [#21160](https://github.com/dorukardahan/B12/issues/21160) [#22861](https://github.com/dorukardahan/B12/issues/22861) [#7](https://github.com/dorukardahan/B12/issues/7) [#22008](https://github.com/dorukardahan/B12/issues/22008) [#8](https://github.com/dorukardahan/B12/issues/8) [#21160](https://github.com/dorukardahan/B12/issues/21160) [#9](https://github.com/dorukardahan/B12/issues/9) [#22861](https://github.com/dorukardahan/B12/issues/22861) [#39](https://github.com/dorukardahan/B12/issues/39) [#8](https://github.com/dorukardahan/B12/issues/8) [#1](https://github.com/dorukardahan/B12/issues/1) [hi#risk](https://github.com/hi/issues/risk) [#22861](https://github.com/dorukardahan/B12/issues/22861) [#22861](https://github.com/dorukardahan/B12/issues/22861)

# [11.44.0](https://github.com/dorukardahan/B12/compare/v11.43.0...v11.44.0) (2026-05-18)


### Features

* **hooks:** InstructionsLoaded telemetry + FileChanged on rule files ([#40](https://github.com/dorukardahan/B12/issues/40)) ([73cea73](https://github.com/dorukardahan/B12/commit/73cea731f2467b33d4a49bf31389e53796f22ee6)), closes [#52176](https://github.com/dorukardahan/B12/issues/52176) [#44925](https://github.com/dorukardahan/B12/issues/44925) [#38](https://github.com/dorukardahan/B12/issues/38) [#38](https://github.com/dorukardahan/B12/issues/38) [#38](https://github.com/dorukardahan/B12/issues/38) [#52176](https://github.com/dorukardahan/B12/issues/52176)

# [11.43.0](https://github.com/dorukardahan/B12/compare/v11.42.0...v11.43.0) (2026-05-18)


### Features

* **hooks:** native /goal awareness + SubagentStop capture ([#39](https://github.com/dorukardahan/B12/issues/39)) ([e70fc62](https://github.com/dorukardahan/B12/commit/e70fc6269371549f78aeb7145dcafd3c79b44a1f)), closes [#38](https://github.com/dorukardahan/B12/issues/38)

# [11.42.0](https://github.com/dorukardahan/B12/compare/v11.41.0...v11.42.0) (2026-05-18)


### Features

* **hooks:** Stop + PostToolUseFailure capture ([#38](https://github.com/dorukardahan/B12/issues/38)) ([216b306](https://github.com/dorukardahan/B12/commit/216b306fa5bcb288129c2f268ca6ae01e387b4df)), closes [hi#importance](https://github.com/hi/issues/importance)

# [11.41.0](https://github.com/dorukardahan/B12/compare/v11.40.1...v11.41.0) (2026-05-18)


### Features

* **recall:** cross-session high-importance candidates ([#36](https://github.com/dorukardahan/B12/issues/36)) ([c7d5a17](https://github.com/dorukardahan/B12/commit/c7d5a1705f60dc876fbd31a819c17972e608f47c)), closes [hi#importance](https://github.com/hi/issues/importance) [#34](https://github.com/dorukardahan/B12/issues/34) [hi#importance](https://github.com/hi/issues/importance)

## [11.40.1](https://github.com/dorukardahan/B12/compare/v11.40.0...v11.40.1) (2026-05-18)


### Bug Fixes

* **speed:** C14 sync-path microopt — vectorise daemon recall cosine ([#37](https://github.com/dorukardahan/B12/issues/37)) ([05f3588](https://github.com/dorukardahan/B12/commit/05f3588cc771c3dd36782213b4fea7a40eeaf172))

# [11.40.0](https://github.com/dorukardahan/B12/compare/v11.39.0...v11.40.0) (2026-05-18)


### Features

* **eval:** S5 GGUF Q4 vs Q8 benchmark + eval doc completion ([#35](https://github.com/dorukardahan/B12/issues/35)) ([9cb2b56](https://github.com/dorukardahan/B12/commit/9cb2b5633d0d232403fa91b4e0b92729a54d4e8d))

# [11.39.0](https://github.com/dorukardahan/B12/compare/v11.38.2...v11.39.0) (2026-05-18)


### Features

* **longsession:** Q2 topic-shift cosine-drift trigger (P-BURNIN-C) ([#34](https://github.com/dorukardahan/B12/issues/34)) ([5010d48](https://github.com/dorukardahan/B12/commit/5010d48e1fc77cb1bb12b397a57be250c31a847e)), closes [hi#importance](https://github.com/hi/issues/importance) [hi#importance](https://github.com/hi/issues/importance)

## [11.38.2](https://github.com/dorukardahan/B12/compare/v11.38.1...v11.38.2) (2026-05-18)


### Bug Fixes

* **hooks:** hard sync timeout via foreground-child kill (P-BURNIN-B) ([#33](https://github.com/dorukardahan/B12/issues/33)) ([aabb908](https://github.com/dorukardahan/B12/commit/aabb908920b1a6bc682733e833b34891aebf875e)), closes [#24](https://github.com/dorukardahan/B12/issues/24)

## [11.38.1](https://github.com/dorukardahan/B12/compare/v11.38.0...v11.38.1) (2026-05-18)


### Bug Fixes

* **hooks:** pipefail sweep + surfacing-state flock ([#32](https://github.com/dorukardahan/B12/issues/32)) ([8d4c516](https://github.com/dorukardahan/B12/commit/8d4c5163fdc12dd63c77acee96f571796a747111))

# [11.38.0](https://github.com/dorukardahan/B12/compare/v11.37.0...v11.38.0) (2026-05-18)


### Features

* **eval+final:** S5 quantization mini-bench + R11 sprint summary (P-EVAL+P-FINAL) ([#31](https://github.com/dorukardahan/B12/issues/31)) ([c22080a](https://github.com/dorukardahan/B12/commit/c22080a4a779e3cb62b17821a30d95ceb4f9c52d)), closes [#27](https://github.com/dorukardahan/B12/issues/27) [#27](https://github.com/dorukardahan/B12/issues/27) [#27](https://github.com/dorukardahan/B12/issues/27) [#27](https://github.com/dorukardahan/B12/issues/27) [#27](https://github.com/dorukardahan/B12/issues/27) [#27](https://github.com/dorukardahan/B12/issues/27)

# [11.37.0](https://github.com/dorukardahan/B12/compare/v11.36.0...v11.37.0) (2026-05-18)


### Features

* **longsession:** periodic re-surface of early-session high-importance memories (P-LONGSESSION / Q2) ([#30](https://github.com/dorukardahan/B12/issues/30)) ([6e9da5a](https://github.com/dorukardahan/B12/commit/6e9da5aed6f08f05ddee438bb67f783c76482b43)), closes [hi#importance](https://github.com/hi/issues/importance) [hi#importance](https://github.com/hi/issues/importance) [hi#importance](https://github.com/hi/issues/importance) [#26](https://github.com/dorukardahan/B12/issues/26) [#26](https://github.com/dorukardahan/B12/issues/26)

# [11.36.0](https://github.com/dorukardahan/B12/compare/v11.35.0...v11.36.0) (2026-05-18)


### Features

* **recall:** Q3 semantic trigger + Q4 4-field surface format + Q5 checkpoint telemetry (P-RECALL) ([#29](https://github.com/dorukardahan/B12/issues/29)) ([d3a382a](https://github.com/dorukardahan/B12/commit/d3a382a736d6d166690ccaf2aa70546f3b23841f)), closes [#25](https://github.com/dorukardahan/B12/issues/25) [#25](https://github.com/dorukardahan/B12/issues/25) [#25](https://github.com/dorukardahan/B12/issues/25)

# [11.35.0](https://github.com/dorukardahan/B12/compare/v11.34.0...v11.35.0) (2026-05-18)


### Features

* **speed:** async hooks + sync cap + trivial skip + Codex round-3 fixes (P-SPEED) ([#28](https://github.com/dorukardahan/B12/issues/28)) ([cfe12b9](https://github.com/dorukardahan/B12/commit/cfe12b932782ac86711c558d965b1ace6611d723)), closes [#23](https://github.com/dorukardahan/B12/issues/23) [#23](https://github.com/dorukardahan/B12/issues/23) [#24](https://github.com/dorukardahan/B12/issues/24) [#24](https://github.com/dorukardahan/B12/issues/24)

# [11.34.0](https://github.com/dorukardahan/B12/compare/v11.33.0...v11.34.0) (2026-05-18)


### Features

* **foundation:** BGE-M3 multilingual embed + token budget + daemon recall (P-FOUNDATION) ([#23](https://github.com/dorukardahan/B12/issues/23)) ([f668a03](https://github.com/dorukardahan/B12/commit/f668a03af6d2c1b67b8f68eb26b2ae64b76fcbb4)), closes [#26](https://github.com/dorukardahan/B12/issues/26) [#26](https://github.com/dorukardahan/B12/issues/26)

# [11.33.0](https://github.com/dorukardahan/B12/compare/v11.32.0...v11.33.0) (2026-05-18)


### Features

* **extraction:** LLM extraction subagent (Anthropic + Ollama, default-off, opt-in) ([#17](https://github.com/dorukardahan/B12/issues/17)) ([952d4c5](https://github.com/dorukardahan/B12/commit/952d4c5b917d1c857512de82a27fddf0f3145beb))

# [11.32.0](https://github.com/dorukardahan/B12/compare/v11.31.1...v11.32.0) (2026-05-18)


### Features

* **health:** host-side plugin-load probe for MCP B12 entries ([#20](https://github.com/dorukardahan/B12/issues/20)) ([8c5331d](https://github.com/dorukardahan/B12/commit/8c5331d279cb3943ea89202b8783e72f9d0181d5))
* **install:** --fix-drift opt-in mode to auto-register detected platforms ([#19](https://github.com/dorukardahan/B12/issues/19)) ([93ce9fd](https://github.com/dorukardahan/B12/commit/93ce9fda583d0b7e4d92c38b82ae8461a839ef41))
* **scripts:** durable JSONL ingest queue with ACK pointer (mahobrain port) ([#21](https://github.com/dorukardahan/B12/issues/21)) ([5bd2f05](https://github.com/dorukardahan/B12/commit/5bd2f058ebf7303163887c14fda2c9b60be411bd))

## [11.31.1](https://github.com/dorukardahan/B12/compare/v11.31.0...v11.31.1) (2026-05-18)


### Bug Fixes

* **skills:** resolve b12-memory skill name collision ([#18](https://github.com/dorukardahan/B12/issues/18)) ([8e4f23e](https://github.com/dorukardahan/B12/commit/8e4f23e6190bd2e5ac90f5889e20a4386373a5ef))

# [11.31.0](https://github.com/dorukardahan/B12/compare/v11.30.2...v11.31.0) (2026-05-17)


### Bug Fixes

* **kimi:** platform-mcp-drift warning + investigation doc ([#13](https://github.com/dorukardahan/B12/issues/13)) ([8962314](https://github.com/dorukardahan/B12/commit/896231452f94603493cef1922e439076d6bbf4ba))


### Features

* **grok:** native Grok CLI integration + investigation doc ([#14](https://github.com/dorukardahan/B12/issues/14)) ([dbdf50c](https://github.com/dorukardahan/B12/commit/dbdf50c7239b9bd69aaefcbe239be93cf6c16080)), closes [hi#value](https://github.com/hi/issues/value)

## [11.30.2](https://github.com/dorukardahan/B12/compare/v11.30.1...v11.30.2) (2026-05-17)


### Bug Fixes

* **opencode:** pre-compact signature + dist async fixes + investigation doc ([#12](https://github.com/dorukardahan/B12/issues/12)) ([f27b6fa](https://github.com/dorukardahan/B12/commit/f27b6fa7661577b65f1f72633cda641572d55340))

## [11.30.1](https://github.com/dorukardahan/B12/compare/v11.30.0...v11.30.1) (2026-05-17)


### Bug Fixes

* **gemini:** project_name normalization for bench / temp-dir hosts ([#11](https://github.com/dorukardahan/B12/issues/11)) ([bde5e9d](https://github.com/dorukardahan/B12/commit/bde5e9d1eeaa50346cb41c1c34ff58da3eb58400))

# [11.30.0](https://github.com/dorukardahan/B12/compare/v11.29.0...v11.30.0) (2026-05-17)


### Features

* **scripts:** Codex CLI research doc + cross-CLI canonicalization helper ([#10](https://github.com/dorukardahan/B12/issues/10)) ([8b6ba3f](https://github.com/dorukardahan/B12/commit/8b6ba3f674108fee0d26e35d8c116a6e01bf8f60))

# [11.29.0](https://github.com/dorukardahan/B12/compare/v11.28.0...v11.29.0) (2026-05-17)


### Features

* **mcp:** markdown session_context renderer with per-row content cap ([#9](https://github.com/dorukardahan/B12/issues/9)) ([64f2ee4](https://github.com/dorukardahan/B12/commit/64f2ee4e95410e207aa47142b1c301a09d694917))

# [11.28.0](https://github.com/dorukardahan/B12/compare/v11.27.0...v11.28.0) (2026-05-17)


### Features

* **mcp:** memory_forget privacy + cleanup MCP tool ([#8](https://github.com/dorukardahan/B12/issues/8)) ([b48d53a](https://github.com/dorukardahan/B12/commit/b48d53ad23ab729cffa9948ad51c2370e29d75a4))

# [11.27.0](https://github.com/dorukardahan/B12/compare/v11.26.0...v11.27.0) (2026-05-17)


### Features

* **scoring:** ingest-time importance heuristics with EN+TR tokens ([#7](https://github.com/dorukardahan/B12/issues/7)) ([1cbcf25](https://github.com/dorukardahan/B12/commit/1cbcf25541ea0f3bb1b39561b7252d8d33132fdf)), closes [#2](https://github.com/dorukardahan/B12/issues/2)

# [11.26.0](https://github.com/dorukardahan/B12/compare/v11.25.0...v11.26.0) (2026-05-17)


### Features

* **hooks:** UserPromptSubmit auto-recall boost on EN+TR recall verbs ([#6](https://github.com/dorukardahan/B12/issues/6)) ([13f4d30](https://github.com/dorukardahan/B12/commit/13f4d303d242d4b14d21b128a6789a08609eb40e)), closes [#4](https://github.com/dorukardahan/B12/issues/4) [#5](https://github.com/dorukardahan/B12/issues/5)

# [11.25.0](https://github.com/dorukardahan/B12/compare/v11.24.0...v11.25.0) (2026-05-17)


### Features

* **skills:** b12-memory skill description auto-fires on EN+TR recall verbs ([#5](https://github.com/dorukardahan/B12/issues/5)) ([aa345a4](https://github.com/dorukardahan/B12/commit/aa345a4c88cef6bce04cd43aada4037b15d27c81)), closes [#4](https://github.com/dorukardahan/B12/issues/4)

# [11.24.0](https://github.com/dorukardahan/B12/compare/v11.23.0...v11.24.0) (2026-05-17)


### Features

* **hooks:** shorter directive SessionStart context primer (v8) ([#4](https://github.com/dorukardahan/B12/issues/4)) ([3b160ea](https://github.com/dorukardahan/B12/commit/3b160ea1ea25df4e0c0ed7b597fdeaed6320fb85))

# [11.23.0](https://github.com/dorukardahan/B12/compare/v11.22.0...v11.23.0) (2026-05-17)


### Features

* configurable retrieval weights + explicit strength dimension ([#2](https://github.com/dorukardahan/B12/issues/2)) ([c84201d](https://github.com/dorukardahan/B12/commit/c84201da0fc322936bdbc21cef8746b9a7b6476b))

# [11.22.0](https://github.com/dorukardahan/B12/compare/v11.21.0...v11.22.0) (2026-05-17)


### Features

* **mcp:** shared MCP daemon architecture — one launchd-managed `b12_mcp_daemon.py` process now serves multiple concurrent Claude Code (and other CLI) sessions over a Unix socket at `/tmp/b12-mcp-<UID>.sock`. `b12_mcp_server.py` auto-detects the daemon and becomes a thin stdio↔socket proxy; if the daemon is unreachable it falls back to in-process FastMCP stdio mode, so every existing Codex / Gemini / Kimi / OpenCode / Grok integration stays functional with zero config changes. ([cdf7243](https://github.com/dorukardahan/B12/commit/cdf724373c31fe8b94551fcb254af39c82037c9d))
* **install:** new `--daemon` and `--daemon-uninstall` flags. `./install.sh --daemon` renders `config/com.b12.mcp.daemon.plist`, writes it to `~/Library/LaunchAgents/`, runs `launchctl load`, and waits up to 10 s for the socket to appear.
* **cleanup:** removed an unused third-party MCP server entirely. Config entries deleted from `~/.claude.json` and `~/.codex/config.toml`; binaries archived to `/tmp/mcp-archive-<TS>/` for reversibility.

### Performance

* **mcp:** ~59% RSS reduction with 4 parallel Claude Code sessions (~600 MB → ~248 MB). Cold-start handshake latency unchanged at the proxy boundary because the proxy module still imports `b12_mcp_server` transitively; a strictly thinner proxy is queued as a v11.23 follow-up (estimated additional ~0.3 s × N-sessions saving).

### Forensic audit (2026-03-16 → 2026-05-17)

* Audited 2,981 sessions across all 6 supported CLIs. **B12 is stable when called (0 errors, 0 timeouts) but massively underutilized.** Claude Code: 30/36 sessions (83%) consumed the `MEMORY SYSTEM ACTIVE` SessionStart context and never invoked any B12 tool. OpenCode/Grok/Kimi: 0% real invocation rate despite the MCP server being loaded. Gemini: 1/139 sessions invoked B12 once and got `response={}` (integration broken end-to-end). Codex 2026-05-07: 10 parallel rollouts all missed an expected recall trigger.
* Closing the underutilization gap is **out of scope** for this release — logged as v11.23 follow-up backlog (skill / SessionStart-context redesign, Gemini path fix, Codex recall-trigger pattern matching).

### PR #2 review (`feat/hybrid-weights-rebalance` by @AytuncYildizli)

* Reviewed end-to-end. **Recommendation: MERGE with minor follow-ups** (manual recall-DB comparison, normalizer-flag tracker, daemon-migration env-var note). Code is clean, surgical (44/3 LOC, single file), references validate, mergeable against current `main`. PR adds `strength` as 4th score dimension with env-overridable weights — no conflict with the daemon migration.

### Claude Code CLI 2.1.143 compatibility

* Audited every hook event B12 wires (`SessionStart`, `PreCompact`, `SessionEnd`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`) against the current Claude Code 2.1.143 hook contract. **All payload shapes unchanged**, no regressions. Opportunities surfaced (not adopted in this release): `PostToolUseFailure`, `PostCompact`, `effort.level` field, `CLAUDE_CODE_SESSION_ID` env var.


# [11.21.0](https://github.com/dorukardahan/B12/compare/v11.20.2...v11.21.0) (2026-05-15)


### Features

* **opencode:** add TypeScript plugin with full lifecycle hooks ([37a4bc8](https://github.com/dorukardahan/B12/commit/37a4bc8f4f8f6c7a2778c6d8c65088aaedaba3a0))

## [11.20.2](https://github.com/dorukardahan/B12/compare/v11.20.1...v11.20.2) (2026-03-16)


### Bug Fixes

* **cli:** resolve symlink before finding b12_cli.py ([b9d73ed](https://github.com/dorukardahan/B12/commit/b9d73ed5d4a1c15015739d3aba9a224eeed0c16e))

## [11.20.1](https://github.com/dorukardahan/B12/compare/v11.20.0...v11.20.1) (2026-03-16)


### Bug Fixes

* **mcp:** remove CLAUDE_PLUGIN_ROOT dependency from .mcp.json ([a3f5e29](https://github.com/dorukardahan/B12/commit/a3f5e29040ba3618a689dc6e2b00d44eeed2f596))

# [11.20.0](https://github.com/dorukardahan/B12/compare/v11.19.2...v11.20.0) (2026-03-16)


### Features

* **classify:** integrate LogReg head into runtime pipeline ([239348d](https://github.com/dorukardahan/B12/commit/239348d7c4f6f94ba54ab82d7af18dba8c318e76))

## [11.19.2](https://github.com/dorukardahan/B12/compare/v11.19.1...v11.19.2) (2026-03-15)


### Bug Fixes

* **classify:** remove regex classification + fix prefix map + ship LogReg head ([f3a03a6](https://github.com/dorukardahan/B12/commit/f3a03a625ea6c8f5d14c3816d94062c5b2ab23b6))

## [11.19.1](https://github.com/dorukardahan/B12/compare/v11.19.0...v11.19.1) (2026-03-15)


### Bug Fixes

* **checkpoint:** prefix classify now reaches buffer flush + remove dead import ([d91e6f5](https://github.com/dorukardahan/B12/commit/d91e6f5b40dada4b7f94660b5a73b2cedf05d909))

# [11.19.0](https://github.com/dorukardahan/B12/compare/v11.18.2...v11.19.0) (2026-03-15)


### Features

* **classify:** 3-layer extraction pipeline — summary filter + prefix classifier + regex ([05a9825](https://github.com/dorukardahan/B12/commit/05a98257330b6002d56ff2293e842c26209d4ca5))

## [11.18.2](https://github.com/dorukardahan/B12/compare/v11.18.1...v11.18.2) (2026-03-15)


### Bug Fixes

* **review:** address code review findings — schema, cleanup, atexit, versions ([6859a20](https://github.com/dorukardahan/B12/commit/6859a20b1aa0eb9b1747f4ece68ff1165626a97c))

## [11.18.1](https://github.com/dorukardahan/B12/compare/v11.18.0...v11.18.1) (2026-03-15)


### Bug Fixes

* **mcp:** session tracker for MCP-only platforms — auto-capture on shutdown ([9d5d91f](https://github.com/dorukardahan/B12/commit/9d5d91fd14174f69ee01f7b897e4fa124aa2972b))

# [11.18.0](https://github.com/dorukardahan/B12/compare/v11.17.0...v11.18.0) (2026-03-15)


### Features

* **dist:** pyproject.toml for pip install b12-memory distribution ([6030bee](https://github.com/dorukardahan/B12/commit/6030beec27abcbed540904edadc6b4a2bcc323c5))

# [11.17.0](https://github.com/dorukardahan/B12/compare/v11.16.0...v11.17.0) (2026-03-15)


### Features

* **gemini:** add checkpoint hook to AfterTool adapter — mid-session capture for Gemini CLI ([185a33b](https://github.com/dorukardahan/B12/commit/185a33ba8899dd63bd9481db392b0a7962c60fa7))

# [11.16.0](https://github.com/dorukardahan/B12/compare/v11.15.0...v11.16.0) (2026-03-15)


### Features

* **cli:** b12 command — direct terminal access to memory system ([adc6066](https://github.com/dorukardahan/B12/commit/adc6066f74b81cd22f42c3d1a986889e72004aac))

# [11.15.0](https://github.com/dorukardahan/B12/compare/v11.14.0...v11.15.0) (2026-03-15)


### Features

* **codex:** upgrade extraction with all shared_patterns — implicit decisions, blockers, corrections ([ab10f90](https://github.com/dorukardahan/B12/commit/ab10f9032be2ed501ae06b22e4b9e4e59246c1b3))

# [11.14.0](https://github.com/dorukardahan/B12/compare/v11.13.0...v11.14.0) (2026-03-15)


### Features

* **scheduler:** FSRS-6 hybrid spaced repetition — replaces primitive Ebbinghaus ([b72dec8](https://github.com/dorukardahan/B12/commit/b72dec862089c78e63be910431d72e8177f90528))

# [11.13.0](https://github.com/dorukardahan/B12/compare/v11.12.0...v11.13.0) (2026-03-15)


### Features

* **patterns:** implicit decisions, reasoning, and blockers — 3 new regex patterns ([f513de5](https://github.com/dorukardahan/B12/commit/f513de5a1db2f0e321236c273ab2f6022dfb8d74))

# [11.12.0](https://github.com/dorukardahan/B12/compare/v11.11.0...v11.12.0) (2026-03-15)


### Features

* **token:** behavioral instructions → skill — 58% context reduction ([ece7184](https://github.com/dorukardahan/B12/commit/ece7184e8116aae15ac588fe343b7ccb9fa063ea))

# [11.11.0](https://github.com/dorukardahan/B12/compare/v11.10.0...v11.11.0) (2026-03-15)


### Features

* **hooks:** mid-session checkpoint hook — captures decisions/errors/learnings between compactions ([b990ffb](https://github.com/dorukardahan/B12/commit/b990ffb38d658b3c971110d433abc0d19889737e))

# [11.10.0](https://github.com/dorukardahan/B12/compare/v11.9.0...v11.10.0) (2026-03-15)


### Features

* **plugin:** Claude Code plugin format — marketplace discovery + slash commands ([d4bc053](https://github.com/dorukardahan/B12/commit/d4bc0535321de396bf13c0772f17df8abbf2e345))

# [11.9.0](https://github.com/dorukardahan/B12/compare/v11.8.4...v11.9.0) (2026-03-14)


### Features

* **integrity:** 3-layer metadata validation — prevent invalid JSON at write time ([e99f607](https://github.com/dorukardahan/B12/commit/e99f60788afd1f5533efe85a931f9b375d0b537d))

## [11.8.4](https://github.com/dorukardahan/B12/compare/v11.8.3...v11.8.4) (2026-03-14)


### Bug Fixes

* **mcp:** guard all json_extract(metadata) against malformed JSON ([8477ffd](https://github.com/dorukardahan/B12/commit/8477ffdeffe9d135c5d063cdf40629a21c7e92ae))

## [11.8.3](https://github.com/dorukardahan/B12/compare/v11.8.2...v11.8.3) (2026-03-14)


### Bug Fixes

* **mcp:** memory_quality analyze crashes on legacy metadata (malformed JSON) ([b5bf3c0](https://github.com/dorukardahan/B12/commit/b5bf3c0be54f40a96d1dba6d95cd19c8e7900360))

## [11.8.2](https://github.com/dorukardahan/B12/compare/v11.8.1...v11.8.2) (2026-03-14)


### Bug Fixes

* **mcp:** return full content_hash in search results instead of truncated ([ecb328e](https://github.com/dorukardahan/B12/commit/ecb328ec4eb4e41e72937c47d3d0283514b95f7e))

## [11.8.1](https://github.com/dorukardahan/B12/compare/v11.8.0...v11.8.1) (2026-03-14)


### Bug Fixes

* **docs:** correct CHANGELOG version from 12.0.0 to 11.8.0 ([18fd448](https://github.com/dorukardahan/B12/commit/18fd448795cbbbb2a8a032d9b9615c7ff4bcb844))

# [11.8.0](https://github.com/dorukardahan/B12/compare/v11.7.3...v11.8.0) (2026-03-14)

### Features

* **session-end:** Sprint Handoff Memory — compact state file (`{project}-handoff.md`) for seamless session continuity (F1)
* **precompact:** Aggressive PreCompact Extraction — high-value items (decision, error_fix, learning, preference) stored directly to SQLite during compaction (F2)
* **codex:** Cross-Platform Session Bridge — fix metadata to valid JSON, add memory_type, consistent tags (F3)
* **session-end:** Identity Correction Cascade — detect "not X, actually Y" patterns and cascade-update existing memories (F4)
* **patterns:** Infrastructure Entity Auto-Extraction — IP, SSH, port, version patterns with scoring (F5)
* **patterns:** Content Decision Auto-Capture — blog publish, editorial decision, guardrail patterns (F6)
* **health:** B12 Health Check CLI (`b12_health.py`) — 8 diagnostic checks with colored output, `--json` and `--fix` flags (F7)
* **session-end/start:** Host Version Tracking — extract Claude Code version from transcript, store in state file, check against `compat.json` (F8)
* **session-start:** Content Guardrails Always-Surface — auto-inject content-guardrail tagged memories for content sessions (F9)
* **session-start:** Setup-Aware Session Routing — warn when CWD matches work pattern but personal setup is active (F10)
* **install:** add `--health` flag to run health check diagnostics

### Bug Fixes

* **codex:** metadata was invalid f-string format, now proper `json.dumps()` output
* **codex:** tags had inconsistent spacing (spaces after commas), now matches Claude Code hook format
* **codex:** `store_memory()` was missing `memory_type` column in INSERT

## [11.7.3](https://github.com/dorukardahan/B12/compare/v11.7.2...v11.7.3) (2026-03-14)


### Bug Fixes

* **install:** remove unused label variable in update_launchd_plists ([f624f2e](https://github.com/dorukardahan/B12/commit/f624f2e81cd22dd33db11cd5320d435c69f136f0))

## [11.7.2](https://github.com/dorukardahan/B12/compare/v11.7.1...v11.7.2) (2026-03-14)


### Bug Fixes

* **install:** migrate launchd plists from ~/.claude/ to ~/.B12/ paths ([39fab9c](https://github.com/dorukardahan/B12/commit/39fab9cb3c535c0ddcb29d22c77f74e6b0e8907b))

## [11.7.1](https://github.com/dorukardahan/B12/compare/v11.7.0...v11.7.1) (2026-03-03)


### Bug Fixes

* **release:** add @semantic-release/npm plugin for package.json version bumps ([0283d89](https://github.com/dorukardahan/B12/commit/0283d894cfd6c2341b086aa43441e63dacad8882))

# [11.7.0](https://github.com/dorukardahan/B12/compare/v11.6.1...v11.7.0) (2026-03-03)


### Features

* implement B12 v11 Tier 3 — stemming, health report, Gemini hooks, MCP resources ([6bfc937](https://github.com/dorukardahan/B12/commit/6bfc937324b075335adc5e6bacd5d851b4b9333f))

## [11.6.1](https://github.com/dorukardahan/B12/compare/v11.6.0...v11.6.1) (2026-03-03)


### Bug Fixes

* resolve 17 issues from v12 code review (crash, dashboard, correctness) ([4711a0c](https://github.com/dorukardahan/B12/commit/4711a0c8471280d62c6b633bd3204961655856fd))

# [11.6.0](https://github.com/dorukardahan/B12/compare/v11.5.0...v11.6.0) (2026-03-03)


### Features

* **benchmark:** LoCoMo operationalization with MRR, NDCG, regression detection (v12.0.0) ([2fc72fc](https://github.com/dorukardahan/B12/commit/2fc72fc0aff77efa6a0d50d3fd82b3ff616daf68))

# [11.5.0](https://github.com/dorukardahan/B12/compare/v11.4.0...v11.5.0) (2026-03-03)


### Features

* **dashboard:** Web Dashboard with Flask backend + Cytoscape.js frontend (v11.5.0) ([8873029](https://github.com/dorukardahan/B12/commit/8873029f4cba25ade0932176ad37996861aed6cc)), closes [#11](https://github.com/dorukardahan/B12/issues/11)

# [11.4.0](https://github.com/dorukardahan/B12/compare/v11.3.0...v11.4.0) (2026-03-03)


### Features

* **export:** Memory export/import with portable .b12 format (v11.4.0) ([f6d3f6f](https://github.com/dorukardahan/B12/commit/f6d3f6f587f32b5ad6fec7c640aaf88353378eda))

# [11.3.0](https://github.com/dorukardahan/B12/compare/v11.2.0...v11.3.0) (2026-03-03)


### Features

* **surfacing:** Proactive memory surfacing with rate limiting (v11.3.0) ([e2f5811](https://github.com/dorukardahan/B12/commit/e2f5811d92003ec28b42f4abcc4d2643997a8087))

# [11.2.0](https://github.com/dorukardahan/B12/compare/v11.1.0...v11.2.0) (2026-03-03)


### Features

* **extraction:** Enhanced session-end extraction with 4 new patterns + memory_refine tool (v11.2.0) ([88292f7](https://github.com/dorukardahan/B12/commit/88292f73749cbac6a0245aba24dab019681a9b67))

# [11.1.0](https://github.com/dorukardahan/B12/compare/v11.0.0...v11.1.0) (2026-03-03)


### Features

* **consolidation:** Smart Consolidation engine with HDBSCAN clustering (v11.1.0) ([6259f5f](https://github.com/dorukardahan/B12/commit/6259f5f04b44ac60bd571f0e632ac17405b31cf3))

# [11.0.0](https://github.com/dorukardahan/B12/compare/v10.8.5...v11.0.0) (2026-02-28)

Major quality milestone: 3 independent AI auditors (Claude, Gemini, Codex) + 4-tier cross-platform testing.

### Breaking Changes

* **BM25 scoring corrected** — MCP search results now rank correctly (best keyword matches rank highest). Previously inverted: best matches got lowest scores due to `1.0 - abs(rank)/20` formula.

### Features

* **Spaced repetition in MCP search** — `memory_search` now boosts `strength +0.2` and increments `access_count` for returned memories. Previously only hook-based retrieval did this, so non-Claude platforms (Gemini, Codex, Cursor, etc.) never reinforced memories.
* **`valid_until` support in `memory_store`** — TTL/dormancy can now be set at store time via `metadata.valid_until`.
* **`valid_until` and `deleted_at` in `memory_update`** — soft-delete and TTL management via MCP tool.
* **Ghost memory fix** — re-storing a previously soft-deleted memory now undeletes it instead of silently failing via `INSERT OR IGNORE`.

### Bug Fixes

* **BM25 inversion** (CRITICAL) — `1.0 - min(abs(rank)/20, 0.9)` → `min(abs(rank)/20, 1.0)` in MCP server FTS scoring
* **tag-enforce hook** — `updatedInput` now preserves all original tool_input fields (was dropping `content` and `metadata`)
* **embed_daemon WAL mode** — added `journal_mode=WAL` + `busy_timeout=5000` to prevent blocking MCP writes
* **MCP server busy_timeout** — increased from 10s to 30s for concurrent multi-CLI access, added `wal_autocheckpoint=100`
* **FTS trigger detection** — changed `sql LIKE '%memory_fts%'` to `name LIKE 'memory_fts_%'` to prevent false matches
* **`memory_quality analyze`** — explicit None→float conversion, early return for empty databases
* 27 cross-audit findings fixed (SQL safety, lifecycle, concurrency, docs)

### Verified

* **i18n**: Turkish, Japanese, Chinese, Korean, Russian — store + search all pass
* **Security**: SQL injection payloads safely stored and retrieved, tables intact
* **Cross-platform**: Claude → Gemini → Codex store/search chain verified
* **Spaced repetition**: Strength boost confirmed across all platforms (1.0 → 2.0+ after multiple searches)
* **Stress**: 2KB+ metadata, mixed-script content, concurrent 3-CLI writes

## [10.8.6](https://github.com/dorukardahan/B12/compare/v10.8.5...v10.8.6) (2026-02-28)


### Bug Fixes

* Increase SQLite busy_timeout to 30s for concurrent multi-CLI access ([45fa696](https://github.com/dorukardahan/B12/commit/45fa696436de62204b0f0c81c8a20600673bdd32))

## [10.8.5](https://github.com/dorukardahan/B12/compare/v10.8.4...v10.8.5) (2026-02-28)


### Bug Fixes

* Preserve full tool_input in tag-enforce hook updatedInput ([4eefa15](https://github.com/dorukardahan/B12/commit/4eefa15ab7e544e70e152470dd74f382b50a8c60))

## [10.8.4](https://github.com/dorukardahan/B12/compare/v10.8.3...v10.8.4) (2026-02-28)


### Bug Fixes

* Resolve 7 functional test findings — BM25 inversion, ghost memories, spaced repetition ([d01a0cc](https://github.com/dorukardahan/B12/commit/d01a0cc18cad2feb4ea150904dffbf11e2095958))

## [10.8.3](https://github.com/dorukardahan/B12/compare/v10.8.2...v10.8.3) (2026-02-28)


### Bug Fixes

* Address 27 cross-audit findings — SQL safety, lifecycle, concurrency, docs ([eefe096](https://github.com/dorukardahan/B12/commit/eefe09620aff50f3063f26009aaa4f592f86ee99))

## [10.8.2](https://github.com/dorukardahan/B12/compare/v10.8.1...v10.8.2) (2026-02-27)


### Bug Fixes

* Update stale +0.3 references to +0.2 after strength boost alignment ([5cd5ad6](https://github.com/dorukardahan/B12/commit/5cd5ad60c9583a038208ab6f156c0cb86340651a))

## [10.8.1](https://github.com/dorukardahan/B12/compare/v10.8.0...v10.8.1) (2026-02-27)


### Bug Fixes

* Address cross-audit findings — FTS5 injection, falsy eval, type consistency ([3ba9740](https://github.com/dorukardahan/B12/commit/3ba9740c8f4385c0d999c53c63b89601d3858096))

# [10.8.0](https://github.com/dorukardahan/B12/compare/v10.7.2...v10.8.0) (2026-02-26)


### Features

* B12 v11 — retrieval, lifecycle, and observability improvements ([e6a94d3](https://github.com/dorukardahan/B12/commit/e6a94d3f66dca149ebee93dacb5cfcdabea9a3dd))

## [10.7.2](https://github.com/dorukardahan/B12/compare/v10.7.1...v10.7.2) (2026-02-26)


### Bug Fixes

* **docs:** Update branding from Claude Code-only to multi-platform ([4e794a6](https://github.com/dorukardahan/B12/commit/4e794a6dad296bb9683a8d52b41a49a6d5b30a28))

## [10.7.1](https://github.com/dorukardahan/B12/compare/v10.7.0...v10.7.1) (2026-02-26)


### Bug Fixes

* Address agent team review findings — set-e safety and comment accuracy ([9d4b703](https://github.com/dorukardahan/B12/commit/9d4b703d8e359d9ae76f3cd85c4f7e28c2025d9f))

# [10.7.0](https://github.com/dorukardahan/B12/compare/v10.6.0...v10.7.0) (2026-02-26)


### Features

* **templates:** Rewrite all platform instruction templates with full B12 API ([bb337c9](https://github.com/dorukardahan/B12/commit/bb337c9ad6e9e71fe722141c647c539b96bd9b64))

# [10.6.0](https://github.com/dorukardahan/B12/compare/v10.5.1...v10.6.0) (2026-02-26)


### Features

* **hooks:** Inject full behavioral instructions after context compression ([3746b7e](https://github.com/dorukardahan/B12/commit/3746b7e042e25f44c5e517d3896f174037f76312))

## [10.5.1](https://github.com/dorukardahan/B12/compare/v10.5.0...v10.5.1) (2026-02-26)


### Bug Fixes

* Address code review issues from multi-platform integration ([73df115](https://github.com/dorukardahan/B12/commit/73df1152f761e4059bd75bba49de5c7bbf729c2c))

## v10.5 (2026-02-26) — Multi-Platform Support

### Added
- **7 new platform integrations**: Gemini CLI, VS Code/Copilot, Cursor, Kimi Code, Windsurf, Cline, OpenCode
- Each platform gets its own --flag for install.sh
- Shared inject_b12_section() helper eliminates duplicated code
- 14 config templates for MCP configs + instruction files
- All platforms share the same SQLite database

### Fixed
- Cursor tool naming bug (single → double underscore)

## v10.4 (2026-02-25) — ~/.B12 Migration

### Breaking Changes
- **All B12 data/hooks moved from `~/.claude/` to `~/.B12/`** — platform-agnostic, no longer tied to Claude Code directory
- `B12_DATA_DIR` default: `~/.claude` → `~/.B12`
- `B12_HOOK_DIR` default: `~/.claude/hooks` → `~/.B12/hooks`
- Hooks, scripts, summaries, staging, logs, backups all live under `~/.B12/`

### Added
- **Auto-migration** in `install.sh`: copies existing data from `~/.claude/` to `~/.B12/` using `cp -rn` (safe, doesn't delete originals)
- Codex-only users can now install B12 without needing a `~/.claude/` directory

### Changed
- All 9 hook scripts, 5 Python scripts, 5 launchd plists, and 4 documentation files updated
- `settings-template.json` hook commands now point to `~/.B12/hooks/`
- `install.sh` deploys to `~/.B12/hooks/` and creates data dirs under `~/.B12/`

## v10.3 (2026-02-25) — Codex CLI Full Support

### Added (Layer 2)
- **Notify hook** (`hooks/b12-codex-notify.sh`): Triggered by Codex's `agent-turn-complete` event. Uses 2-minute debounce to detect session end, then processes rollout JSONL to extract session summaries and micro-memories.
- **Transcript adapter** (`scripts/transcript_adapter.py`): Unified parser for both Claude Code and Codex CLI transcript formats. Normalizes to common `Message` and `SessionInfo` dataclasses.
- **Session end processor** (`scripts/codex_session_end.py`): Extracts decisions, errors, learnings, preferences from Codex rollouts using `shared_patterns.py`. Stores session summaries and micro-memories to shared SQLite with correct schema.
- **B12 Codex Skill** (`skills/b12/SKILL.md`): Instructs Codex to proactively search memory at session start and store findings before session end.
- Installer now configures `notify` in `config.toml` and installs B12 skill to `~/.codex/skills/b12/`

### Added (Layer 1)
- **Codex CLI support**: B12 MCP server now works with OpenAI's Codex CLI. Same SQLite database is shared between Claude Code and Codex — memories are cross-platform.
- **`--codex` installer flag**: `./install.sh --codex` injects B12 MCP server into `~/.codex/config.toml` and appends memory instructions to `~/.codex/AGENTS.md`.
- **`config/codex-config-template.toml`**: TOML config template for Codex MCP server registration.
- **`config/codex-agents-template.md`**: Memory behavioral instructions for Codex's AGENTS.md.

### Changed
- Installer banner bumped to v10.3
- README updated with Codex CLI setup section
- Setup docs updated with Codex installation steps

## v10.1 (2026-02-25) — Path Isolation + Context Cap

### Fixed
- **Script/data path conflation**: `B12_DATA_DIR` no longer controls script import paths. New `B12_HOOK_DIR` env var controls hook code location independently. Fixes `ModuleNotFoundError: shared_patterns` when `B12_DATA_DIR` pointed to a per-setup directory.
- **Inconsistent `write_time_merge` import**: Was hardcoded to `~/.claude/hooks/scripts` while others used `B12_DATA_DIR`. Now unified under `B12_HOOK_DIR`.

### Added
- **Context injection hard cap** (6000 chars): SessionStart progressively trims variable sections when context exceeds limit. Trim order: memory pre-fetch → cross-project hints → feedback digest → hard truncation. Prevents long-context 429 errors on extended sessions.
- **Environment variables documentation**: README now has a table of all B12 env vars with defaults and examples.

### Changed
- 4 files updated: `memory-session-start.sh`, `memory-precompact.sh`, `memory-session-end.sh` (2 locations)
- `CLAUDE.md` updated with path separation rule and context cap documentation

## v10.0 (2026-02-20) — Custom MCP Server

### Breaking Changes
- Replaced `mcp-memory-service` (pipx) with `b12_mcp_server.py` — custom FastMCP server (~400 lines vs 804MB package)
- MCP server renamed from `"memory"` to `"B12"` in all configs
- Tool names: `mcp__memory__*` → `mcp__B12__*`
- Python environment: `pipx install mcp-memory-service` → `b12-venv` with `pip install mcp sentence-transformers sqlite-vec`

### Added
- `b12_mcp_server.py` — minimal FastMCP server with 5 tools (memory_store, memory_search, memory_update, memory_quality, memory_session_context)
- `embed_daemon.py` — background embedding daemon with Unix socket IPC and `fcntl.flock` singleton
- `contradiction_resolver.py` — ONNX NLI contradiction detection (83MB model vs 8GB Ollama)
- `graph_enrich.py` — memory graph enrichment (related/follows/contradicts edges)
- `shared_patterns.py` — shared regex patterns for English and Turkish
- B12 pill notifications (`💊 B12 🧠`) for visible memory operations
- Fuzzy time-range search (`after`/`before` with ±1 day buffer)
- `_require_db()` null guard on all MCP tool functions
- WAL checkpoint before backups
- FTS5 operator sanitization (AND/OR/NOT/NEAR)
- `install.sh` excludes deprecated scripts

### Fixed
- Content hash unified across all 3 code paths (`strip().lower()`)
- `memory_quality analyze` NULL crash on fresh DB
- BSD sed word boundary compatibility (macOS)
- Stale pipx/venv paths in 5+ files
- Embed daemon singleton prevents multiple instances

### Changed
- Documentation overhaul: README, setup guide, architecture docs fully rewritten
- Created CHANGELOG.md (extracted from README)
- MCP server config template: `mcp-server-template.json` → `mcp-b12-template.json`

### Removed
- Dead code: `combined_score()`, `preserve_timestamps`, `IntegrityError` handler
- Ghost tools from context (`memory_graph`, `memory_cleanup`)
- Deprecated `mcp-server-template.json`
- `patch_validate_input.py` no longer needed (B12 server doesn't have the SDK bug)

## v9.1 (2026-02-16) — MCP SDK Validation Fix

- **Fix intermittent `memory_store` validation error**: Root-caused `"Input validation error: 'content' is a required property"` to MCP SDK's `jsonschema.validate` in `server_impl.py`. The `call_tool()` decorator defaults to `validate_input=True`, but the handler does its own validation — matching FastMCP's approach of `validate_input=False`
- **New `scripts/patch_validate_input.py`**: Idempotent patch that disables SDK-level input validation in `server_impl.py`. Supports `--check`, `--revert`. Auto-applied by `install.sh` and re-applied by `memory-upgrade.sh` after `pipx upgrade`
- **Upgrade script updated**: `memory-upgrade.sh` now has 4 steps: upgrade → migrate → patch → bytecache clear

## v9.0 (2026-02-16) — mcp-memory-service v10.13.0 Migration

- **mcp-memory-service v10.13.0 migration**: Upstream upgrade wiped all 5 B12 patches from `sqlite_vec.py`. Instead of re-patching, B12 hooks are now fully independent of server-side code
- **Retired `apply-patches.py`**: No longer needed — B12 hooks do their own hybrid search (bash sqlite3 + Python re-rank) directly on the database, independent of server patches
- **New `scripts/migrate_v10_13.py`**: One-time migration script that creates the native `memory_content_fts` FTS5 table (trigram tokenizer) on existing databases. v10.13.0 skips this table creation on existing DBs, breaking native hybrid search
- **SessionEnd tool tracking update**: Tool name counters now match both old (`memory_store`) and new (`store_memory`) MCP tool names for accurate metrics across the transition
- **Installer migration step**: `install.sh` now runs DB migration automatically to ensure `memory_content_fts` exists

## v8.2 (2026-02-15) — Turkish Support & Bug Fixes

- **PreCompact IndentationError fix**: Python heredoc had 16-space indent instead of 12, causing SyntaxError since creation — PreCompact hook never successfully extracted transcript content
- **write_time_merge.py rename**: `scripts/write-time-merge.py` → `scripts/write_time_merge.py`. Python cannot import modules with hyphens; `from write_time_merge import merge_or_insert` was silently failing via ImportError catch
- **Turkish keyword extraction**: Replaced ASCII-only `grep -oE '[a-zA-Z0-9_.-]{3,}'` with Python `re.findall(r'[\w]{3,}', text, re.UNICODE)` + 60+ Turkish/English stop words. Queries like "hafıza sistemi kararları" now extract all keywords instead of returning empty
- **Semantic vector fallback**: When FTS5 returns 0 results, falls back to pure vector similarity search (SentenceTransformer embedding, cosine similarity > 0.3 threshold, 4s timeout, top 5). Only triggers on zero-result queries — no overhead on normal retrievals
- **Turkish SessionEnd patterns + scoring**: Added Turkish alternatives to all 4 regex patterns (DECISION_RE, ERROR_RE, LEARNING_RE, PREFERENCE_RE) and Turkish keywords to `score_extraction()`. Turkish decisions, errors, and learnings are now captured
- **Filename reference cleanup**: Updated all references from `write-time-merge.py` to `write_time_merge.py` across README, docs, and internal comments
- **sqlite_vec double-load fix**: `_ensure_sqlite_vec_loaded()` in `write_time_merge.py` now checks `vec_version()` before loading the extension, preventing `OperationalError` when `merge_or_insert` is called from the SessionEnd embed script which already has sqlite_vec loaded
- **Semantic fallback + re-rank fix**: Two bugs — (1) semantic fallback opened DB without loading sqlite_vec extension, causing silent `no such module: vec0` error; (2) both semantic fallback and vector re-rank used `timeout` command which doesn't exist on macOS. Replaced with Python `signal.alarm()` for self-timeout. Both features were completely non-functional since creation

## v8.1 (2026-02-09) — Query-Adaptive Search

- **Query-adaptive search mode**: Retrieval hook (v4) classifies queries before deciding on vector re-rank. Negation/adversarial → always re-rank (hybrid +18pp). Attribute/preference → skip re-rank (keyword +4.7pp). Default → re-rank. Few results (< 2) → fallback re-rank regardless. Saves ~200ms on ~20% of queries
- **LoCoMo benchmark**: Eval script with keyword/hybrid/adaptive/compare modes. 10 conversations, 1986 QA pairs. Results: keyword 25.8%, hybrid 23.9%, adaptive 24.1% (Recall@3 Answerable). Hybrid wins overall (36.5%) due to adversarial filtering

## v8 (2026-02-09) — Hybrid Retrieval

- **Vector re-rank in retrieval hook**: FTS5 top-10 candidates → Python cosine re-rank → top-5 results. Uses sentence-transformers with 3-second timeout; falls back to FTS5-only silently
- **Phrase-aware FTS5 queries**: Bigram detection in both hook and MCP service. Compound terms like "docker compose" become `NEAR(docker compose, 2)` instead of `docker OR compose`
- **Adaptive hybrid weights**: Technical queries (error codes, file paths) get 50/50 vector/FTS5; conceptual queries get 70/30 (default)
- **Softened Ebbinghaus decay**: `exp(-t/(S*3))` instead of `exp(-t/S)`. At strength=1.0: 2-day memory 0.13→0.51, 7-day 0.001→0.10
- **Project hierarchy detection**: Walks up directory tree to find `.git` root. Running from `/B12/benchmarks/locomo` now finds `proj:B12` memories
- **Importance-based pre-fetch**: `ORDER BY importance_score * strength DESC` instead of `created_at DESC`
- **Post-compact pre-fetch re-enabled**: Memory pre-fetch now runs after context compaction (was skipped)
- **Hook retrieval feedback logging**: Every retrieval logged to `feedback.jsonl` with query, keyword count, result count, rerank status
- **Bug fixes**: `recall()` missing `deleted_at IS NULL` (2 locations), SessionEnd scanning only first 400→2000 chars with context extraction, results increased from 3→5

## v7 (2026-02-08) — Security & Write-Time Merge

- **SQL injection protection**: All user inputs sanitized in retrieval, browse, and tag-enforce hooks
- **Write-time semantic merge**: New `scripts/write_time_merge.py` — cosine > 0.85 triggers merge. Integrated into SessionEnd micro-memory extraction with graceful degradation
- **Self-improving retrieval**: Weekly strength decay in feedback-digest (-0.05 for memories not accessed in 7 days, min 0.3)
- **Working Memory**: New PostToolUse hook tracks active/modified files and search patterns. Loaded by SessionStart after compaction
- **Bug fixes**: CTE alignment for strength boost, printf '%b' POSIX fix, valid_until IS NULL filter, deleted_at IS NULL in quality audit, error logging in PreCompact, narrowed slash command regex

## v6 (2026-02-08) — Ebbinghaus Decay

- **SessionStart v5**: Memory pre-fetch via FTS5 + tag-based queries (project-relevant + universal). No embedding model needed at startup
- **Ebbinghaus decay integration**: Combined scoring in retrieval (0.3×decay + 0.3×importance + 0.4×FTS5)
- **Strength boost**: Top 3 retrieved memories get +0.3 strength per access (max 5.0)

## v5 (2026-02-08) — FTS5 Hybrid Search

- **FTS5 hybrid search**: `memory_fts` table with 4 auto-sync triggers. BM25 keyword + vector cosine (70/30 weight) in retrieve/recall
- **New**: `scripts/ebbinghaus.py` — decay scoring utilities
- **New**: `scripts/migrate_ebbinghaus.py` — adds strength/last_accessed_at fields

## v4 (2026-02-08) — Scope System

- **Scope system**: 4 scopes (project, universal, preference, setup) with tag namespaces
- **SessionStart v4**: Setup detection (personal vs work), scope-aware instructions, compressed behavioral instructions (~120 tokens vs ~512 in v3)
- **New**: PreToolUse tag enforcement hook (`memory-tag-enforce.sh`)
- **New**: UserPromptSubmit retrieval hook (`memory-retrieval.sh`)
- **New**: Quality audit hook (`memory-quality-audit.sh`)
- **New**: Backup hook (`memory-backup.sh`)
- **New**: Browse CLI (`memory-browse.sh`)
- **New**: Upgrade script (`memory-upgrade.sh`)
- **Change**: Dual-layer deconfliction (MEMORY.md = active state, MCP = historical)

## v3 (2026-02-07) — Structured Extraction

- **SessionEnd v3**: Structured extraction — regex-based detection of decisions, errors/fixes, learnings, user preferences
- **SessionStart v3**: Cross-project topic hints loaded from index, enhanced behavioral instructions with typed memories
- **New**: PostToolUse feedback hook (`memory-feedback.sh`) — tracks store/search patterns, empty result detection
- **New**: Consolidation script (`memory-consolidate.py`) — Jaccard dedup, stale detection, cross-project index

## v2 (2026-02-07) — Session Summaries

- **SessionEnd**: Comprehensive session summary extraction from transcript
- **PreCompact**: Full transcript parsing with 15 user msgs + 10 assistant outputs
- **SessionStart**: Loads user profile + last session summary
- **New**: User profile template, session summaries directory

## v1 (2026-02-07) — Initial Release

- Initial release with basic SessionStart, PreCompact, SessionEnd hooks
- mcp-memory-service integration
