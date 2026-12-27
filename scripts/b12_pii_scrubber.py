"""B12 PII / secret scrubber.

Memory ingestion is a great honeypot: a user pastes `OPENAI_API_KEY=sk-...`
into Claude Code, B12 captures the line as a "decision" and surfaces it on
every future search. This module runs a fast regex sweep on every write
and replaces matches with `[REDACTED:<type>]` BEFORE the row hits SQLite.

Conservative by design — false positives are preferable to leaks. The
sweep is gated by `B12_DISABLE_PII_SCRUB=1` for users who explicitly
want raw capture (debugging the daemon, etc).

Public API:
    scrub(content: str) -> str
    scrub_all(value) -> value     every text in a list or a dict
    b12_pii_scrubber.py < text    for the hooks (b12_scrub in hooks/_b12_common.sh)
"""
import os
import re

# Pattern catalog. Order matters for `re.sub` chaining — most specific first.
_PATTERNS = [
    # Anthropic API keys (sk-ant-...)
    ("anthropic", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{40,}\b")),
    # OpenAI project, service account and admin API keys (sk-proj-...)
    ("openai_project", re.compile(r"\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_\-]{40,}\b")),
    # GitHub personal access tokens, and those of apps and logins (gho_, ghs_, ghu_, ghr_)
    ("github_pat", re.compile(r"\bgh[oprsu]_[A-Za-z0-9]{36,}\b")),
    # GitHub fine-grained PATs
    ("github_fg", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{50,}\b")),
    # Slack bot tokens
    ("slack_bot", re.compile(r"\bxoxb-[0-9]{10,}-[0-9]{10,}-[A-Za-z0-9]{20,}\b")),
    # Slack user, app and refresh tokens
    ("slack", re.compile(r"\b(?:xox[aeprs]|xapp)-[A-Za-z0-9\-]{20,}\b")),
    # Telegram bot tokens (number:35 characters)
    ("telegram_bot", re.compile(r"\b[0-9]{8,10}:[A-Za-z0-9_\-]{35}\b")),
    # xAI, Perplexity, Groq, Hugging Face, npm, GitLab
    ("vendor_key", re.compile(
        r"\b(?:(?:xai|pplx)-[A-Za-z0-9]{40,}|(?:gsk|hf|npm)_[A-Za-z0-9]{30,}|glpat-[A-Za-z0-9_\-]{20,})\b"
    )),
    # OpenAI generic (sk-...)
    ("openai", re.compile(r"\bsk-[A-Za-z0-9]{40,}\b")),
    # AWS access keys (AKIA / ASIA)
    ("aws_access", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    # AWS secret keys (40-char base64-ish, only when preceded by aws_secret context)
    ("aws_secret", re.compile(
        r"(?i)aws[_\-]?secret[_\-]?(?:access[_\-]?)?key\s*[=:]\s*['\"]?([A-Za-z0-9/+=]{40})['\"]?"
    )),
    # Bearer tokens in headers (HTTP auth schemes are case-insensitive per RFC 7235)
    ("bearer", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9_\-.]{20,}\b")),
    # JWT (three base64url segments)
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]+\.eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\b")),
    # Google API keys (AIza…)
    ("google_api", re.compile(r"\bAIza[A-Za-z0-9_\-]{35}\b")),
    # Stripe secret / restricted keys (sk_live_/sk_test_/rk_live_/rk_test_)
    ("stripe", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{20,}\b")),
    # PEM private-key blocks (RSA/EC/OpenSSH/DSA/PKCS#8-ENCRYPTED/PGP) — multi-line,
    # redact whole block. `ENCRYPTED` covers PKCS#8 (ssh-keygen -m PKCS8 / OpenSSL
    # encrypted keys); optional ` BLOCK` covers GPG armored `PGP PRIVATE KEY BLOCK`.
    ("pem_private_key", re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----"
        r"[\s\S]*?-----END (?:RSA |EC |OPENSSH |DSA |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----"
    )),
    # Addresses carrying inline credentials (scheme://user:pass@host, or redis://:pass@host).
    # Requires the `:pass@` segment so credential-free URIs are left alone. A password can hold almost anything here.
    ("db_uri", re.compile(
        r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|rediss?|amqps?)://"
        r"[^:\s/@]*:[^@\s/]+@[^\s'\"]+"
    )),
    # On the web a port is more common than a password, and an e-mail address can follow it on the same line:
    # {"url":"http://localhost:3000","email":"me@x.org"}.
    ("db_uri", re.compile(
        r"\bhttps?://[^:\s/@]*:(?![0-9]{1,5}[,;&'\"<>|?#()])[^@\s/\"<>]+@[^\s'\"]+"
    )),
    # The next three share a label: the keyword stays, the value goes.
    # A password can be short and hold any character. It has a digit, or a symbol that is not at its end. What stays:
    # a plain word ("password: required!"), an address, and code: "=${NAME}", "=$NAME", ": *alias", ": !secret name".
    # Everything is bounded, so that a long row of the same character costs no time.
    ("generic", re.compile(
        r"(?i)(password|passwd|passphrase|parola|[şs]ifre)[a-zçğıöşü]{0,3}[`*'\"]{0,9}\s{0,40}[=:][\s`*'\"]{0,40}"
        r"(?!https?://|[$*&][a-z_]{1,60}(?=[;,.]{0,3}(?:[\s`'\"]|$))|!(?:secret|vault|env|env_var|ref|sub|include|reference)\s"
        r"|[^\s`'\"]{0,200}[(){}<>\[\]])(?=[^\s`'\"]{0,200}(?:[0-9]|[!@#$%^&*+~?][^\s`'\"]))"
        r"([^\s`'\"]{6,})"
    )),
    # DB_PASSWORD, XAI_API_KEY, client_secret, SECRET_KEY: keywords inside of a longer name. The value has letters
    # and digits, unlike a word or a count. A name that says something about the key (api_key_path) keeps its value.
    ("generic", re.compile(
        r"(?i)((?:api|access|private|secret)[_\- ]?key|password|passwd|secret|token)"
        r"(?![A-Za-z0-9_\-]{0,30}[_\-](?:path|file|dir|folder|url|endpoint|name|env|ref|type|model|version|at|expires|expiry)[`*'\"]*\s*[=:])(?:[_\-][A-Za-z0-9_\-]{1,30})?"
        r"[`*'\"]{0,9}\s{0,40}[=:][\s`*'\"]{0,40}(?=[A-Za-z_\-+=/.]{0,200}[0-9])(?=[0-9_\-+=/.]{0,200}[A-Za-z])"
        r"([A-Za-z0-9_\-+=/.]{12,})['\"]?"
    )),
    # Generic `api_key=...`, `password=...`, `secret=...` — fallback catch.
    # Bilingual (EN + TR) credential keywords per the B12 language rule.
    # Limit length so we don't redact short config keys without secret payload.
    # Markdown and JSON put quotes, backticks or asterisks around the colon.
    ("generic", re.compile(
        r"(?i)\b(api[_\-]?key|password|passwd|secret|token"
        r"|parola|şifre|sifre|gizli[_\- ]?anahtar)[`*'\"]*\s*[=:][\s`*'\"]*([A-Za-z0-9_\-+=/.]{12,})['\"]?"
    )),
]


def _replace(label: str):
    """Build a re.sub replacement that respects single-group patterns."""
    def repl(m):
        # For patterns with a captured secret group (aws_secret, generic),
        # keep the prefix and only mask the value.
        if m.groups():
            prefix = m.string[m.start():m.start(m.lastindex or 1)]
            return prefix + f"[REDACTED:{label}]"
        return f"[REDACTED:{label}]"
    return repl


def scrub(content: str) -> str:
    """Return content with known secret patterns redacted.

    Honors `B12_DISABLE_PII_SCRUB=1` env var as an explicit opt-out for
    callers who want raw capture (rare; usually for daemon debug).
    """
    if not content:
        return content
    if os.environ.get("B12_DISABLE_PII_SCRUB", "").lower() in ("1", "true", "yes"):
        return content
    out = content
    for label, pat in _PATTERNS:
        out = pat.sub(_replace(label), out)
    return out


def scrub_all(value):
    """The same value with every text in it scrubbed, however deep it lies in lists and dicts. In a dict the name of a field
    counts too: {"password": "..."}."""
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, (list, tuple, set)):
        return [scrub_all(item) for item in value]
    if isinstance(value, dict):
        out = {}
        for name, item in value.items():
            named = scrub(f"{name}: {item}") if isinstance(item, str) else ""
            out[scrub(str(name))] = named[len(str(name)) + 2:] if named.startswith(f"{name}: ") else scrub_all(item)
        return out
    return value


if __name__ == "__main__":
    import sys
    sys.stdout.buffer.write(scrub(sys.stdin.buffer.read().decode("utf-8", "replace")).encode("utf-8", "replace"))
