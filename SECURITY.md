# Security Policy

B12 stores conversation memory locally in SQLite databases on the user's
machine and may, depending on conversation content, end up holding sensitive
information (API keys accidentally pasted into chat, project secrets,
personal data). Take security reports seriously — please follow the
responsible-disclosure process below.

## Reporting a vulnerability

**Do not open a public GitHub issue for security bugs.** Report privately via
GitHub's security advisory channel:

- <https://github.com/dorukardahan/B12/security/advisories/new>

(Click "Report a vulnerability" — this opens a private thread visible only to
the maintainers.)

Please include:

- A description of the vulnerability and its impact
- Steps to reproduce, including affected B12 version (`./install.sh --version`
  or the `chore(release): v...` commit on `main`)
- Your suggested fix (optional but appreciated)
- Whether you would like credit in the release notes

We aim to acknowledge reports within 72 hours, ship a patch for confirmed
high-severity issues within 14 days, and publish a CVE / GitHub advisory
on patch release.

## Supported versions

| Version       | Supported          |
|---------------|--------------------|
| `v11.x` (current) | ✅ active security fixes |
| `v10.x` and older | ❌ no fixes — please upgrade |

There is no LTS branch. Security fixes ship on the latest `main` line.

## Threat model & built-in mitigations

B12 is a local-first system; the threat model assumes the user's machine
itself is trusted, but acknowledges three realistic risks:

1. **Secret-honeypot risk.** If a user pastes
   `OPENAI_API_KEY=sk-...` into Claude Code, B12 captures it and surfaces
   it on every future search. The PII scrubber
   (`scripts/b12_pii_scrubber.py`) detects common secret patterns
   (keys of Anthropic, OpenAI, GitHub, GitLab, Slack, Telegram, AWS, Google,
   Stripe, xAI, Groq, Perplexity, Hugging Face, npm, OpenRouter, Kimi,
   ElevenLabs, SendGrid, Notion, Linear, DigitalOcean, Discord and Azure,
   Bearer and Basic tokens, JWT, PEM private-key blocks, webhook addresses
   of Slack and Discord, addresses with a password in them,
   `curl -u name:password`, seed phrases, the value after `api_key=`,
   `password=`, `secret=`, `token=`, `DB_PASS=` and names like these —
   including Turkish `parola=` / `şifre=` / `gizli anahtar=` — and a password
   in a sentence, "the password of the server is ..." or "şifresi ...") and
   rewrites matches to
   `[REDACTED:<type>]` **before INSERT on every write path** — the tools of
   the MCP server (text, tags, metadata, reasons), all hooks, the write-time
   merge path, and Codex session-end. The files and logs that the hooks keep
   under `~/.B12` get the same treatment. It knows shapes, not meanings: a
   password or key of letters only looks like any other word and stays. So
   do a kind of key that is not in this list and has no name before it, and
   a short password without a symbol in the middle of a sentence.
   The scrubber can be disabled with
   `B12_DISABLE_PII_SCRUB=1` (not recommended).
2. **Supply-chain attack on Python deps.** B12 honors the
   "Mini Shai-Hulud" rule from the user's global Claude Code config:
   global `npm config set ignore-scripts true`, `resolution-mode=time-based`
   with `minimum-release-age=7d` in `~/.npmrc`, and a 4-step manual
   confirmation protocol before installing any new pip/npm dep. New B12
   dependencies must clear this protocol — see CONTRIBUTING.md.
3. **MCP tool poisoning.** The B12 MCP server only writes to local SQLite
   under `${B12_DATA_DIR:-~/.B12}/` and `${B12_HOOK_DIR:-~/.B12/hooks}/`.
   It does not make outbound network calls, does not execute shell
   commands from memory content, and does not load arbitrary code. The
   embedding daemon runs locally over a Unix socket — no remote attach.

## Out-of-scope reports

- Issues in the host application (Claude Code, Cursor, OpenCode, Zed,
  etc.) — please report those upstream.
- Issues that require an attacker to already have arbitrary code execution
  on the user's machine (B12 explicitly trusts the local user).
- Theoretical "what if SQLite has a 0day" reports without a concrete
  exploitation path against B12 specifically.

## Credits

A "Hall of Fame" section in CHANGELOG.md credits reporters of accepted
vulnerabilities, unless they request anonymity.
