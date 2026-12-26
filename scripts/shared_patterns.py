"""Shared patterns and utilities for B12 hooks and scripts.

DRY extraction — regexes, paths, and platform detection used across
hooks/memory-session-end.sh, hooks/memory-precompact.sh, and all scripts.

English + Turkish contextual patterns (v4 format).
"""
from __future__ import annotations   # the hooks run on the Python 3.9 of macOS too

import ctypes
import errno
import hashlib
import json
import os
import re
import sqlite3
import sys
from functools import lru_cache


_UNUSABLE_SESSION_IDS = frozenset(
    {
        "",
        "unknown",
        "none",
        "null",
        "n/a",
        "na",
        "gemini-unknown",
        "gemini-unkno",
    }
)
_UNUSABLE_IDENTITY_DIMENSIONS = _UNUSABLE_SESSION_IDS


def is_usable_session_id(value: object) -> bool:
    """Return whether ``value`` is a stable string session identifier."""
    return (
        isinstance(value, str)
        and value == value.strip()
        and value.casefold() not in _UNUSABLE_SESSION_IDS
    )


def is_usable_identity_dimension(value: object) -> bool:
    """Return whether a producer/platform identity dimension is reportable."""
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and value.casefold() not in _UNUSABLE_IDENTITY_DIMENSIONS
    )


# Returned when macOS reports that a live process's binary no longer exists.
# Absolute and unreachable, so os.path.exists() is always False for it.
DELETED_EXECUTABLE = "/(deleted executable)"

# This process's last OS-reported binary path, kept so a later lookup can still
# name it after Homebrew deletes it.
_own_executable = ""


def process_executable_path(pid: int | None = None) -> str:
    """Return the OS-reported binary mapped into a live process.

    ``sys.executable`` is normally enough, but a stable venv launcher can remain
    on disk while Homebrew removes the versioned framework binary already mapped
    by a long-running process. macOS ``proc_pidpath`` and Linux ``/proc`` expose
    that actual binary. Fail-soft to ``sys.executable`` on unsupported hosts.
    """
    global _own_executable
    requested_pid = pid
    pid = os.getpid() if pid is None else int(pid)
    if sys.platform == "darwin":
        try:
            libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
            buf = ctypes.create_string_buffer(4096)
            size = libproc.proc_pidpath(pid, buf, ctypes.sizeof(buf))
            if size > 0:
                path = os.fsdecode(buf.value)
                if pid == os.getpid():
                    _own_executable = path
                return path
            if ctypes.get_errno() == errno.ENOENT:
                # macOS cannot name a binary that was deleted after launch (for
                # example a versioned Homebrew keg removed by an upgrade). Falling
                # back to sys.executable would hide that, because the venv
                # launcher is still on disk, so report a path that is gone.
                if pid == os.getpid() and _own_executable:
                    return _own_executable
                return DELETED_EXECUTABLE
        except (AttributeError, OSError, ValueError):
            pass
    elif sys.platform.startswith("linux"):
        try:
            executable = os.readlink(f"/proc/{pid}/exe")
            if executable:
                return executable
        except OSError:
            pass
    # sys.executable describes only this process. Returning it for a failed
    # arbitrary-PID probe would make health compare another daemon against the
    # health command's own runtime instead of falling back to that PID's argv.
    return sys.executable if requested_pid is None or pid == os.getpid() else ""


# ── Platform-aware database path ──────────────────────────────────

def get_db_path() -> str:
    """Return the B12 SQLite database path for the current platform.

    macOS:   ~/Library/Application Support/mcp-memory/sqlite_vec.db
    Linux:   ~/.local/share/mcp-memory/sqlite_vec.db
    Windows: ~/AppData/Local/mcp-memory/sqlite_vec.db (or WSL Linux path)
    """
    home = os.path.expanduser("~")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support",
                            "mcp-memory", "sqlite_vec.db")
    elif sys.platform == "win32":
        return os.path.join(home, "AppData", "Local",
                            "mcp-memory", "sqlite_vec.db")
    else:
        # Linux, WSL, and other Unix-like
        return os.path.join(home, ".local", "share",
                            "mcp-memory", "sqlite_vec.db")


DB_PATH = get_db_path()


def content_hash(text: str) -> str:
    """Canonical SHA-256 content hash for B12 memories.

    Normalizes with strip().lower() before hashing.
    ALL code that computes content hashes MUST use this function.
    """
    return hashlib.sha256(text.strip().lower().encode("utf-8")).hexdigest()


def escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def exact_tag_predicate(column: str = "tags") -> str:
    normalized = f"replace(replace(COALESCE({column}, ''), ', ', ','), ' ,', ',')"
    return f"(',' || {normalized} || ',') LIKE ? ESCAPE '\\'"


def exact_tag_param(tag: str) -> str:
    return f"%,{escape_like(tag.strip())},%"


def try_load_sqlite_vec(conn) -> tuple[bool, str | None]:
    """Best-effort sqlite-vec loader for read-only diagnostics."""
    extension_enabled = False
    try:
        import sqlite_vec  # type: ignore

        conn.enable_load_extension(True)
        extension_enabled = True
        sqlite_vec.load(conn)
        return True, None
    except ImportError:
        return False, "sqlite_vec is not importable"
    except sqlite3.Error as exc:
        return False, f"sqlite_vec could not be loaded: {exc}"
    finally:
        if extension_enabled:
            try:
                conn.enable_load_extension(False)
            except sqlite3.Error:
                pass


def count_active_embeddings(conn) -> tuple[int | None, str | None]:
    """Count active memory embeddings, returning None when vec0 is unavailable."""
    sql = """
        SELECT COUNT(*)
        FROM memories m
        JOIN memory_embeddings e ON e.rowid = m.id
        WHERE m.deleted_at IS NULL
    """
    try:
        return int(conn.execute(sql).fetchone()[0]), None
    except sqlite3.OperationalError as first_error:
        exists = conn.execute(
            """
            SELECT 1 FROM sqlite_master
            WHERE name = 'memory_embeddings' AND type IN ('table', 'virtual table')
            LIMIT 1
            """
        ).fetchone()
        if not exists:
            return 0, None

        loaded, load_error = try_load_sqlite_vec(conn)
        if loaded:
            try:
                return int(conn.execute(sql).fetchone()[0]), None
            except sqlite3.OperationalError as retry_error:
                return None, f"embedding coverage unavailable: {retry_error}"
        return None, f"embedding coverage unavailable: {load_error or first_error}"


def validate_metadata(value) -> str:
    """Ensure metadata is a valid JSON string. Never raises.

    Accepts: dict → json.dumps it
    Accepts: valid JSON string → passes through
    Accepts: None/empty → returns '{}'
    Accepts: legacy f-string ("type:x, importance:0.6") → parses and converts

    ALL code that writes to the metadata column MUST use this function.
    """
    if value is None:
        return "{}"
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return "{}"
        # Already valid JSON?
        try:
            json.loads(s)
            return s
        except (json.JSONDecodeError, ValueError):
            pass
        # Legacy f-string format: "type:progress, importance:0.6, key:value"
        result = {}
        for part in s.split(","):
            part = part.strip()
            if ":" not in part:
                continue
            key, _, val = part.partition(":")
            key = key.strip()
            val = val.strip()
            if key == "importance":
                key = "importance_score"
            try:
                val = float(val)
                if val == int(val):
                    val = int(val)
            except (ValueError, TypeError):
                pass
            result[key] = val
        return json.dumps(result, ensure_ascii=False) if result else "{}"
    # Unknown type — serialize best-effort
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return "{}"


DECISION_RE = re.compile(
    r'(?i)(?:'
    # English patterns
    r'(?:decided|chose|going with|selected|opted for|switched to|went with)\s+.{5,}'
    r'|(?:will use|using|let.?s use|we.?ll use)\s+\S+\s+(?:instead of|rather than|for|because)\s+'
    r'|(?:the (?:approach|solution|decision|plan) is to)\s+'
    r'|(?:switching from|replacing|migrating from)\s+\S+\s+(?:to|with)\s+'
    # Turkish patterns
    r'|(?:karar verdik?|seçtik?|tercih ettik?|bununla gid|bunu kullan)\s*.{5,}'
    r'|(?:karar verdik|seçtik|tercih ettik)(?=\s*(?:[.!]|\Z))'
    r'|(?:yerine|değil de|bunun yerine)\s+\S+\s+.{3,}'
    r'|(?:planımız|yaklaşımımız|çözüm(?:ümüz)?)\s+.{5,}'
    r')'
)

ERROR_RE = re.compile(
    r'(?i)(?:'
    # English patterns
    r'(?:fixed|resolved|solved|workaround for)\s+.{5,}'
    r'|(?:the fix|the solution|root cause)\s*(?:is|was|:)\s+'
    r'|(?:error|bug|issue)\s+.{0,40}(?:was caused by|because|due to|fixed by)'
    r'|(?:had to|needed to)\s+.{3,40}(?:because|due to|since)\s+.{3,}(?:error|bug|fail|broke|crash)'
    # Turkish patterns
    r'|(?:düzelttik?|çözdük?|giderdik?|fix.?ledik?)\s+.{5,}'
    r'|(?:düzelttik|çözdük|giderdik)(?=\s*(?:[.!]|\Z))'
    r'|(?:hata|bug|sorun)\s+.{0,40}(?:sebebi|nedeni|çözümü|düzeltmesi)'
    r'|(?:sorun şuydu|hata şuydu|sebebi şuydu)\s*(?::)?\s+'
    r')'
)

LEARNING_RE = re.compile(
    r'(?i)(?:'
    # English patterns
    r'(?:turns out|TIL|important to note|gotcha|pitfall|caveat|note:)\s*(?::|that|,)?\s+'
    r'|(?:learned|discovered|realized|found out)\s+that\s+'
    r'|(?:the (?:trick|key|insight|important thing) (?:is|was))\s+'
    r'|(?:remember|important):\s+'
    r'|(?:pro.?tip|heads.?up|watch out|be careful|don.?t forget)\s*(?::|,)\s+'
    # Turkish patterns
    r'|(?:meğer|meğerse|anlaşılan)\s+.{5,}'
    r'|(?:öğrendik?|fark ettik?|keşfettik?)\s+.{3,}'
    r'|(?:dikkat|önemli|unutma)(?::|\s).{5,}'
    r')'
)

PREFERENCE_RE = re.compile(
    r'(?i)(?:'
    # English patterns
    r'(?:user\s+(?:prefers?|wants?|asked for|(?:does ?\x27?n.?t|never)\s+(?:want|like|use)))'
    r'|(?:always use|never use|convention is|style preference|workflow:)'
    r'|\[user\]\s+'
    # Turkish patterns
    r'|(?:kullanıcı\s+(?:tercih|istiyor|istemiyor|istemez))'
    r'|(?:her zaman|hiçbir zaman|asla|daima)\s+(?:kullan|yap|kullanma|yapma)'
    r')'
)

# ── Extended patterns (v4.1) ─────────────────────────────────

TOOL_PREF_RE = re.compile(
    r'(?i)(?:'
    # English patterns
    r'(?:always use|prefer\s+\S+\s+over)\s+.{5,}'
    r'|(?:works?\s+better\s+than)\s+.{5,}'
    r'|(?:switched to|switching to)\s+\S+\s+(?:for|because)\s+.{5,}'
    r'|(?:don.?t use|avoid using|stop using)\s+\S+\s+(?:because|for|since)\s+.{3,}'
    r'|(?:prefer\s+\S+\s+for)\s+.{5,}'
    # Turkish patterns
    r'|(?:hep\s+\S+\s+kullan)\s*.{5,}'
    r'|(?:\S+.?[ıi]\s+tercih\s+et)\s*.{5,}'
    r'|(?:daha\s+iyi\s+çalışıyor)\s*.{3,}'
    r'|(?:\S+\s+kullanma\s+çünkü)\s+.{5,}'
    r')'
)

ARCH_RE = re.compile(
    r'(?i)(?:'
    # English patterns
    r'(?:the\s+architecture\s+is)\s+.{5,}'
    r'|(?:we\s+structured\s+it\s+as)\s+.{5,}'
    r'|(?:the\s+pattern\s+we\s+use\s+is)\s+.{5,}'
    r'|(?:built\s+on\s+top\s+of)\s+.{5,}'
    r'|(?:the\s+design\s+is)\s+.{5,}'
    r'|(?:using\s+\S+\s+(?:pattern|approach|architecture))\s+.{3,}'
    r'|(?:the\s+(?:system|service|module|component)\s+(?:is structured|is designed|follows))\s+.{5,}'
    # Turkish patterns
    r'|(?:mimari(?:si|miz)?\s+(?:şöyle|böyle|olarak))\s*.{5,}'
    r'|(?:yapı(?:sı|mız)?\s+(?:şöyle|böyle|olarak))\s*.{5,}'
    r'|(?:tasarım(?:ı|ımız)?\s+(?:şöyle|böyle|olarak))\s*.{5,}'
    r'|(?:bunun\s+üzerine\s+kurduk)\s*.{5,}'
    r'|(?:yaklaşım\s+olarak)\s+.{5,}'
    r')'
)

WORKFLOW_RE = re.compile(
    r'(?i)(?:'
    # English patterns
    r'(?:the\s+workflow\s+is)\s*(?::)?\s+.{5,}'
    r'|(?:the\s+process\s+is)\s*(?::)?\s+.{5,}'
    r'|(?:first\s+\S+\s+then)\s+.{5,}'
    r'|(?:deploy\s+with)\s+.{5,}'
    r'|(?:run\s+\S+\s+before)\s+.{5,}'
    r'|(?:the\s+pipeline\s+is)\s*(?::)?\s+.{5,}'
    r'|(?:the\s+(?:build|release|test|ci)\s+(?:process|pipeline|flow)\s+(?:is|goes|works))\s+.{5,}'
    r'|(?:step\s+\d+\s*(?::|is|,))\s+.{5,}'
    # Turkish patterns
    r'|(?:iş\s*akışı(?:mız)?\s*(?::|şöyle|böyle))\s*.{5,}'
    r'|(?:süreç\s*(?::|şöyle|böyle))\s*.{5,}'
    r'|(?:önce\s+\S+\s+sonra)\s+.{5,}'
    r'|(?:deploy\s+için)\s+.{5,}'
    r'|(?:sırasıyla)\s+.{5,}'
    r')'
)

FILE_CONV_RE = re.compile(
    r'(?i)(?:'
    # English patterns
    r'(?:files?\s+go\s+in)\s+.{5,}'
    r'|(?:naming\s+convention\s+(?:is|for))\s+.{5,}'
    r'|(?:put\s+\S+\s+in\s+(?:the\s+)?\S+\s+directory)\s*.{3,}'
    r'|(?:file\s+structure\s+(?:is|looks))\s+.{5,}'
    r'|(?:organized\s+as)\s+.{5,}'
    r'|(?:(?:directory|folder)\s+(?:structure|layout|convention)\s+(?:is|for))\s+.{5,}'
    # Turkish patterns
    r'|(?:dosyalar\s+\S+.?[ea]\s+konur)\s*.{3,}'
    r'|(?:isimlendirme\s+kuralı)\s*.{5,}'
    r'|(?:dosya\s+yapısı)\s*.{5,}'
    r'|(?:düzen\s+olarak)\s+.{5,}'
    r')'
)

# ── v12 patterns ─────────────────────────────────────────────

CORRECTION_RE = re.compile(
    r'(?i)(?:'
    r'(?:not\s+.{3,30}(?:,\s*|\s+but\s+)(?:it.?s|actually)\s+.{3,30})'       # not X, actually Y
    r'|(?:(?:wrong|incorrect)\s+.{0,20}(?:should be|is actually)\s+.{3,30})'  # X wrong, should be Y
    r'|(?:changed?\s+(?:from|my)\s+.{3,30}\s+to\s+.{3,30})'                  # changed from X to Y
    r'|(?:(?:yanlış|hatalı)\s+.{3,30}(?:aslında|artık|olarak)\s+.{3,30})'     # Turkish
    r'|(?:(?:değil)\s+.{3,30}(?:artık|şimdi)\s+.{3,30})'                      # X değil, Y
    r')'
)

INFRA_RE = re.compile(
    r'(?i)(?:'
    r'(?:(?:server|host|ip|vps|ssh)\s+.{0,30}(?:\d{1,3}\.){3}\d{1,3})'   # IP with context
    r'|(?:ssh\s+[-\w]+@[\w.-]+)'                                           # SSH connections
    r'|(?:(?:version|sürüm)\s+.{0,10}v?\d+\.\d+)'                         # Version strings
    r'|(?:port\s+\d{2,5})'                                                 # Port numbers
    r')'
)

# Work a reply names as open. A bare "remaining", "kalan" or "sonra" says nothing about it.
_OPEN_WORK_RE = re.compile(
    r'(?i)(?:'
    r'\bto-?do\s*:|(?:\A|(?<=[.!?…] ))(?:next steps?|(?:still )?(?:open|remaining)(?: (?:work|tasks?|steps?|items?|points?))?)\s*:'
    r'|\b(?:the|my|your|our) next step (?:is|will be)\b|\bleft to do\b'
    r'|\byapılacak(?: iş)?(?:lar)?\s*:|(?:\A|(?<=[.!?…] ))açık kalan(?:lar)?\s*:'
    r'|\b(?:sıradaki|sonraki|(?:açık )?kalan(?: \w+){0,2}?) (?:iş|adım|madde|konu)(?:ler|lar)?\b'
    r')'
)
_NOTHING_OPEN_RE = re.compile(r'(?i)\b(?:nothing|none|no longer|yok|kalmadı|bitti|tamam(?:landı)?)\b')

CONTENT_RE = re.compile(
    r'(?i)(?:'
    r'(?:(?:blog|article)\s+.{0,30}(?:published|approved|rejected|hazır|onaylandı))'
    r'|(?:(?:editorial|content)\s+decision\s*:\s+.{5,})'
    r'|(?:(?:do not|never|asla)\s+(?:write|post|publish|mention)\s+.{5,})'
    r'|(?:(?:review|feedback)\s*:\s+.{5,})'
    r')'
)


# ═══════════════════════════════════════════════════════════════
# Layer 0 + Layer 1: Pre-regex filters (v12.2)
# These run BEFORE regex patterns to eliminate false positives
# and auto-classify content that has explicit type markers.
# ═══════════════════════════════════════════════════════════════

# ── Layer 0: Session summary filter ─────────────────────────
_SUMMARY_MARKERS = (
    '# Session Summary',
    '## Decisions Made',
    '## Errors & Fixes',
    '## Key Learnings',
    '## User Preferences',
    '## What Was Done',
    '## Sprint Handoff',
    '## User Requests',
    '## Files Modified',
)


def summary_filter(text: str) -> bool:
    """Return True if text is a session summary recitation (skip regex).

    Session summaries contain embedded decision/error keywords that
    trigger false positives. This filter detects them by structural
    markers (2+ matches = summary content).
    """
    if not text:
        return False
    return sum(1 for m in _SUMMARY_MARKERS if m in text) >= 2


# ── Lines of a transcript ───────────────────────────────────
# What the host puts in front of the typed text, or writes in its place
_HOST_TAG = r'(?:local-command|bash-|system-reminder|task-notification|teammate-message|artifact-content|ide_)[\w-]*'
_HOST_BLOCK_RE = re.compile(rf'\s*<({_HOST_TAG})\b[^>]*>.*?</\1>', re.DOTALL)
_NOT_TYPED_RE = re.compile(rf'\s*(?:<{_HOST_TAG}|\[Request interrupted|Another Claude session sent a message)')


def typed_text(entry: dict) -> str:
    """What the user typed in one line of a transcript, '' for every other line.

    Claude Code also writes tool results, notifications, loaded skills, messages of other
    agents and the summary of a compaction as lines of the type `user`. The adapters of the
    other tools write `human`. Scrub the result before you cut it: a key without its last
    line looks like no key any more.
    """
    origin, message = entry.get('origin'), entry.get('message')
    if (entry.get('type') not in ('user', 'human') or any(entry.get(k) for k in ('isMeta', 'isSidechain', 'isCompactSummary'))
            or (isinstance(origin, dict) and origin.get('kind', 'human') != 'human') or not isinstance(message, dict)):
        return ''
    parts = message.get('content')
    if isinstance(parts, list):
        parts = [b.get('text') for b in parts if isinstance(b, dict) and b.get('type') == 'text']
    typed = []
    for part in parts if isinstance(parts, list) else [parts]:
        part, start = part if isinstance(part, str) else '', 0
        block = _HOST_BLOCK_RE.match(part)
        while block:
            start = block.end()
            block = _HOST_BLOCK_RE.match(part, start)
        if not _NOT_TYPED_RE.match(part, start):
            typed.append(part[start:])
    text = '\n'.join(typed)
    if re.match(r'\s*<command-(?:name|message)>', text):   # a slash command is a request when something stands behind it
        name, args = re.search(r'<command-name>\s*([^\s<]+)', text), re.search(r'<command-args>(.*?)</command-args>', text, re.DOTALL)
        text = f'{name[1]} {args[1]}' if name and args and args[1].strip() else ''
    return re.sub(r'</?pasted_content[^<>]*>|\[Image #\d+\]|\A\s*❯', '', text).strip()


def reply_blocks(entry: dict) -> list:
    """The blocks of one reply of the agent, [] for every other line.

    Claude Code writes its own messages (a limit is reached, an API error, "No response
    requested.") as replies of the model `<synthetic>`.
    """
    message = entry.get('message')
    if (entry.get('type') != 'assistant' or entry.get('isSidechain') or entry.get('isApiErrorMessage')
            or not isinstance(message, dict) or message.get('model') == '<synthetic>'):
        return []
    blocks = message.get('content')
    return [b for b in blocks if isinstance(b, dict)] if isinstance(blocks, list) else []


# ── Whole statements ────────────────────────────────────────
# The patterns match on a word ("because", "since", "yerine", "çünkü"), so a
# match begins wherever that word stands. Storing the match, or a fixed window
# around it, stored half sentences: 91% of the captures on a sample of real
# sessions. Here a pattern only picks a sentence; the sentence is what is stored.

_NOT_PROSE_RE = re.compile(
    r'^\s*(?:</?[a-zA-Z!]|\(\s*💊|[-=*_]{3,}\s*$|`?[─━═]*[^─━═]{0,60}[─━═]{3,}`?\s*$|(?:import|from|def|class|function|const|let|var|return|if|for|while)\b.*[:;{(]\s*$)')
_HEADING_RE = re.compile(r'^\s*(?:#{1,6}\s+(.*?)|\*\*([^*]*[^*.!…])\*\*)[:#\s]*$')
_LIST_ITEM_RE = re.compile(r'^\s*(?:[-*•+]|(\d{1,2})[.)])\s+(?:\[[ xX]\]\s+)?')
_EMOJI_RE = re.compile('^[→⇒►▶\\s]+|\\s*[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]+')
_OPENERS, _CLOSERS = '"“‘«([*_`', '"”’»)]*_`'
_SENTENCE_END_RE = re.compile(
    r'(?<=[.!?…])([%s]*)\s+(?=[%s]*[A-ZÇĞİÖŞÜ0-9$@#~/%%]|[`(]|https?://)' % (re.escape(_CLOSERS), re.escape(_OPENERS)))
# A dot that does not end the sentence: "e.g. X", "max. 3", "25. Kasım", "J. Doe".
# "Node 22. The old one ..." does end one, as the word after it shows.
_ABBREVIATION_RE = re.compile(r'(?<![\w.])(?:e\.g|i\.e|vs|dr|mr|mrs|ms|prof|st|örn|bkz|yak|doç)\.$', re.IGNORECASE)
_BEFORE_NUMBER_RE = re.compile(
    r'(?<![\w.])(?:max|min|approx|ca|no|nr|fig|incl|est|md|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\.$', re.IGNORECASE)
_ORDINAL_RE = re.compile(r'(?:(?<![\w.,:/-])\d{1,3}|(?<!\w)[A-ZÇĞİÖŞÜ])\.$')
_OPENING_WORD_RE = re.compile(
    r'(?:The|This|That|These|It|We|I|You|They|A|An|In|On|So|But|And|If|When|Now|Then|After|Before|All|Each|Both|No'
    r'|Bu|Şu|O|Ve|Ama|Şimdi|Sonra|Artık|Yani|Eğer)\b')
# These words point at the sentence before them, so that sentence comes along.
_LEANS_BACK_RE = re.compile(
    r'^(?:this(?! (?:repo\w*|project|machine|codebase|package|library|app|setup|server|branch)\b)|that|these|those'
    r'|it(?! turn(?:s|ed) out)|its|they|their|them|he|she|his|her|because(?: of (?:this|that|it)|(?![^,]*,))|but|and|so|or'
    r'|then|thus|hence|which|instead(?! of)|otherwise|however|still|since then|both|neither'
    r'|bu(?! (?:proje|repo|depo|makine|sunucu|uygulama|kurulum|paket|arada))|bun[au]n?|bunda|bundan(?! (?:sonra|böyle))|bunlar\w*|bununla'
    r'|şu(?! an)|şun[au]n?|o|on[au]n?|onda|ondan|onlar\w*|onunla|böyle\w*|öyle\w*|ikisi\w*|burada'
    r'|çünkü|zira|ama|fakat|ancak|ve|veya|yani|yoksa|yine de|yerine|sebebi|nedeni|oysa|dolayısıyla)(?=[\s,:;\x27’]|$)',
    re.IGNORECASE)
# The agent announcing its next step, or an offer to the user, settles nothing (but is open work).
_NEXT_STEP_RE = re.compile(
    r"^(?:(?:now |next,? )?(?:I['’]ll|I will|I['’]m going to|let me)|if you (?:want|like)|şimdi|birazdan|istersen)\b",
    re.IGNORECASE)


def clip(text, limit):
    """The first `limit` characters, cut back to the end of a sentence, paragraph or list item."""
    ends = [m.start() for m in re.finditer(r'(?<=[.!?…])\s|\n(?=\s*\n|\s*[-*•] )', text[:limit])
            if not _runs_on(text[max(0, m.start() - 16):m.start()], text[m.end():m.end() + 12])]
    return text if len(text) <= limit else text[:ends[-1] if ends else 0]


def _is_balanced(s):
    return s.count('"') % 2 == 0 and s.count('`') % 2 == 0 and all(
        s.count(a) == s.count(b) for a, b in ('()', '[]', '“”', '«»'))


def _runs_on(tail, rest):
    """True when the dot at the end of `tail` does not end the sentence."""
    tail = tail.rstrip(_CLOSERS)
    return bool(_ABBREVIATION_RE.search(tail) or (rest[:1].isdigit() and _BEFORE_NUMBER_RE.search(tail))
                or (_ORDINAL_RE.search(tail) and not _OPENING_WORD_RE.match(rest)))


def _sentences(block):
    out, start, ends = [], 0, list(_SENTENCE_END_RE.finditer(block))
    for n, m in enumerate(ends):
        end = m.end(1)
        if end - start <= 2000:   # nothing longer is stored, the cut only keeps the loop linear
            if _runs_on(block[max(start, end - 16):end], block[m.end():m.end() + 12]):
                continue
            later = [e.end(1) for e in ends[n + 1:n + 5]] + [len(block)]
            if not _is_balanced(block[start:end]) and any(
                    e - start <= 2000 and _is_balanced(block[start:e]) for e in later):
                continue   # the open quote or bracket closes in one of the next sentences
        out.append(block[start:end])
        start = m.end()
    return out + [block[start:]]


@lru_cache(maxsize=8)
def _prose_blocks(text):
    """Paragraphs, list items and headings as (sentences, begins, ends, intro, kind). Code, tables,
    quoted lines and markup are left out; the lines of a paragraph are joined.

    `begins` and `ends`: the block really starts and stops there, so a product name may
    open it in lower case and a list item needs no period. Code, a table or a quote is no
    such edge. A heading or a line that ends in a colon takes the items under it when all
    of them fit; `intro` is its length. A heading without one (kind 'heading', no `intro`) is
    no statement.
    """
    blocks, in_code, is_open, edge = [], False, False, True
    for raw in re.sub(r'\A---\n.*?\n---\n', '', text, flags=re.DOTALL).split('\n'):   # no front matter
        line = raw.strip()
        fence = line.startswith(('```', '~~~'))
        if fence and line.count(line[:3]) == 1:   # ```cmd``` on one line opens nothing
            in_code = not in_code
        if fence or in_code or line.startswith(('>', '|')):
            if is_open:
                blocks[-1][2] = False
            is_open = edge = False
            continue
        heading = _HEADING_RE.match(raw)
        if heading or not line or _NOT_PROSE_RE.match(raw):
            if heading:
                blocks.append([[(heading.group(1) or heading.group(2) or '').rstrip(': ') + ':'], True, True, 'heading'])
            is_open, edge = False, True
            continue
        item, last = _LIST_ITEM_RE.match(raw), blocks[-1][0][-1] if is_open else ''
        if item and is_open and not blocks[-1][3] and item.group(1) not in (None, '1'):
            item = None   # "25. Kasım" at the start of a wrapped line
        # A line break inside a paragraph ends a sentence only when a new one starts in lower case.
        done = last.rstrip(_CLOSERS).endswith(('.', '!', '?', '…')) and not _runs_on(last[-16:], line)
        if is_open and (item or (done and not line[0].isupper())):
            is_open, edge = False, True
        body = _EMOJI_RE.sub('', raw[item.end():] if item else line)
        body = re.sub(r'`?[─━═]{3,}`?', '', body).replace('**', '').strip()
        if is_open:
            blocks[-1][0].append(body)
        else:
            blocks.append([[body], edge or bool(item), True, 'item' if item else ''])
        is_open, edge = True, False
    out, items = [], []
    for lines, begins, ends, kind in reversed(blocks):
        block = re.sub(r'\s+', ' ', ' '.join(lines)).strip()
        sentences, intro = _sentences(block), 0
        under = '; '.join(i.rstrip('.;,') for i in reversed(items))
        if block.endswith(':') and 0 < len(items) < 9 and len(sentences[-1]) + len(under) < 400:
            intro = len(sentences[-1])
            sentences[-1] += ' ' + under
        items = (items + [block])[:9] if kind == 'item' else []
        out.append((sentences, begins, ends, intro, kind))
    return out[::-1]


def _is_whole(sentence, begins, ends):
    """Starts and ends like a sentence, or at an edge of its block, with nothing left open."""
    first, tail = sentence.lstrip(_OPENERS)[:1], sentence.rstrip(_CLOSERS)
    starts = first.isupper() or first.isdigit() or first in ('$', '@', '#', '~', '/', '%') or sentence.startswith('`')
    stops = tail.endswith(('.', '!', '…')) and not tail.endswith('...') and not _ABBREVIATION_RE.search(tail[-12:])
    return ((starts or (begins and first.isalpha())) and _is_balanced(sentence)
            and (stops or (ends and not tail.endswith((':', ',', ';', '?', '...', '-', '–', '—')))))


def _match_begins(regex, text, end):
    """True when a match begins at a word start in the first `end` characters."""
    m = regex.search(text)
    while m and m.start() < end:
        if not text[max(0, m.start() - 1):m.start()].isalnum():
            return True
        m = regex.search(text, m.start() + 1)
    return False


def extract_statements(text, patterns, limit=20, max_len=450, min_words=4, latest=False):
    """Sentences of `text` that match one of `patterns` ((regex, category, score)).

    Returns (statement, category, score) in the order of `patterns`, and within one
    pattern in the order of the text, or backwards with `latest`. A sentence that
    leans on the one before it ("This ...", "Bu yüzden ...") is returned together
    with it, and dropped when nothing stands before it.
    """
    found = {}
    for n, (sentences, begins, ends, intro, kind) in enumerate(_prose_blocks(text or '')):
        if kind == 'heading' and not intro:
            continue
        block = ' '.join(sentences)
        live = [(rank, p[0]) for rank, p in enumerate(patterns) if p[0].search(block)]
        for i, sentence in enumerate(sentences if live else ()):
            final = i == len(sentences) - 1
            # A match may run on into the next sentence, but not begin among the added items.
            ahead = '' if final else ' ' + sentences[i + 1][:300]
            rank = next((r for r, regex in live if _match_begins(
                regex, sentence + ahead, intro if final and intro else len(sentence))), None)
            if rank is None or not _is_whole(sentence, begins and not i, ends and final):
                continue
            first = i
            while first and i - first < 8 and _LEANS_BACK_RE.match(sentences[first].lstrip(_OPENERS)):
                first -= 1
            opening, statement = sentences[first].lstrip(_OPENERS), ' '.join(sentences[first:i + 1])
            if (_LEANS_BACK_RE.match(opening) or (_NEXT_STEP_RE.match(opening) and patterns[rank][1] != 'next_step')
                    or not (first == i or _is_whole(sentences[first].replace('?', '.'), begins and not first, False))
                    or not 5 * min_words <= len(statement) <= max_len or len(statement.split()) < min_words
                    or looks_like_code(re.sub(r'`[^`]*`', 'x', statement), min_words)):
                continue
            # The longer of two statements that open with the same sentence wins.
            found[n, first] = (min(rank, found.get((n, first), (rank,))[0]), statement)
    ordered = sorted(found.items(), key=lambda f: (f[1][0], [-k if latest else k for k in f[0]]))
    ranks = {statement: rank for _, (rank, statement) in reversed(ordered)}   # the first one of equal texts counts
    return [(s, *patterns[ranks[s]][1:]) for s in dict.fromkeys(s for _, (_, s) in ordered)][:limit]


def leading_sentences(text, max_len=300):
    """The whole sentences `text` opens with, as many as fit; '' when there are none."""
    out, (sentences, begins, ends, *_) = '', next(
        (b for b in _prose_blocks(text or '') if b[3] or b[4] != 'heading'), ((), False, False))
    for i, sentence in enumerate(sentences):
        if not _is_whole(sentence, begins and not i, ends and i == len(sentences) - 1) or len(out) + len(sentence) >= max_len:
            break
        out = f'{out} {sentence}'.strip()
    return out if len(out.split()) > 3 else ''


def shorten(text, limit):
    """One line of at most about `limit` characters, cut between two words."""
    text = ' '.join(text.split())
    return text if len(text) <= limit else text[:limit].rsplit(' ', 1)[0] + ' …'


def _asks(sentence):
    return sentence.rstrip(_CLOSERS).endswith('?')


def opening(text, max_len=300):
    """How a reply opens: its first whole sentences, as many as fit, up to a question. They say how things stand.

    A heading and the line above a list are quoted with what stands under them. Without
    "Not done:" the list would say the opposite.
    """
    out = title = line = ''

    def with_line():   # "All done, I checked every step:" says something without its list, "Summary:" does not
        said = ' '.join(filter(None, (out, title, line[:-1] + '.')))
        return said if len(line.split()) > 3 and len(said) < max_len else out

    for sentences, begins, ends, intro, kind in _prose_blocks(text or ''):
        if kind == 'heading' and not intro:
            out, title, line = with_line(), sentences[0], ''
            continue
        if line and kind != 'item':
            out, title, line = with_line(), '', ''
        for i, sentence in enumerate(sentences):
            final = i == len(sentences) - 1
            room = max_len - len(' '.join((out, title, line)))
            if intro and final and len(sentence) >= room:
                sentence = sentence[:intro]
            if _asks(sentence):
                return with_line()
            if sentence.endswith(':'):
                line = sentence
            elif sentence.rstrip('.;,') not in out and _is_whole(sentence, begins and not i, ends and final):
                if len(sentence) >= room and len(out) > 60:
                    return with_line()
                out, title, line = ' '.join(filter(None, (out, title, line, shorten(sentence, max(room, 60))))), '', ''
                if len(out) >= max_len - 60:
                    return out
    return with_line()


def closing_question(text, max_len=240):
    """The question in the last three paragraphs of a reply, with the sentences before it that fit; '' without one.

    The options of the question may follow as a list. "Why did it fail? Because ..." is no question to the user.
    """
    paragraphs = 0
    for sentences, *_, kind in reversed(_prose_blocks(text or '')):
        last = max((i for i, s in enumerate(sentences) if _asks(s)), default=None)
        if last is not None and (last == len(sentences) - 1 or not re.match(r'(?i)(?:why|how come|neden|niye|niçin)\b', sentences[last])):
            first = last
            while first and len(' '.join(sentences[first - 1:last + 1])) <= max_len:
                first -= 1
            return ' '.join(sentences[first:last + 1])
        paragraphs += not kind
        if paragraphs == 3:
            break
    return ''


def open_work(text, limit=3):
    """The statements of a reply that name open work. "Nothing is left to do" names none."""
    return [s for s, *_ in extract_statements(text, [(_OPEN_WORK_RE, 'next_step', 0)], limit=limit, min_words=3)
            if not _NOTHING_OPEN_RE.search(s)]


def _extract(pattern, text, min_words=4):
    """Statements for the lightweight platform hooks; none from a recited session summary."""
    if not text or summary_filter(text):
        return []
    return [s for s, _, _ in extract_statements(clip(text, 8000), [(pattern, '', 0)], min_words=min_words)]


def extract_decisions(text):
    """Decision-shaped statements (EN + TR) — `decided`, `chose`, `karar verdik`…"""
    return _extract(DECISION_RE, text)


def extract_gotchas(text):
    """Error/fix/gotcha statements (EN + TR) — `fixed`, `root cause`, `düzelttik`…"""
    return _extract(ERROR_RE, text)


def extract_learnings(text):
    """Learnings/insights (EN + TR) — `TIL`, `turns out`, `meğer`, `öğrendik`…"""
    return _extract(LEARNING_RE, text)


def extract_preferences(text):
    """User preferences (EN + TR) — `user prefers`, `always use`, `kullanıcı tercih`…"""
    return _extract(PREFERENCE_RE, text, min_words=3)


# ── Layer 1: [Label] prefix auto-classification ─────────────
_PREFIX_RE = re.compile(r'^\[([^\]]{2,30})\]')

_PREFIX_MAP = {
    'decision': 'decision',
    'error fix': 'error_fix',
    'error': 'error_fix',
    'gotcha': 'learning',
    'learning': 'learning',
    'preference': 'preference',
    'progress': 'observation',
    'observation': 'observation',
    'architecture': 'knowledge',
    'pattern': 'knowledge',
    'reference': 'knowledge',
    'review': 'knowledge',
    'note': 'knowledge',
    'handoff': 'session_summary',
    'audit': 'knowledge',
    'test': 'knowledge',
}


def classify_by_prefix(content: str):
    """Auto-classify memory by [Label] prefix tag.

    Returns {"type": str, "confidence": 1.0} if prefix found,
    or None if no recognized prefix.

    Prefix tags like [Decision], [Error Fix], [Learning] are
    deterministic type markers — no regex needed, ~94% precision.
    """
    if not content:
        return None
    m = _PREFIX_RE.match(content.strip())
    if not m:
        return None
    tag = m.group(1).strip().lower()
    for key, typ in _PREFIX_MAP.items():
        if key in tag:
            return {"type": typ, "confidence": 1.0}
    return None


# ── Fragment detection (write-time + NLI pre-filter) ─────────
# Literal stub set: short utterances we never want to store, store-merge,
# or run NLI against. Turkish + English. Case-insensitive matching.
_FRAGMENT_STUBS = {
    'ok.', 'okay.', 'evet.', 'tamam.', 'yes.', 'no.', 'hayır.', 'şu.',
    'shot.', 'cool.', 'sure.', 'fine.', 'done.',
}


def is_fragment(content: str) -> bool:
    """Return True for short/incomplete utterances we shouldn't process.

    Used by both the write-time gate (PR4) and the NLI surface filter (PR2)
    to skip candidates that would produce noisy results. Rules:

      - Literal stub set ({shot., ok., evet., tamam., ...})
      - Ends with `:` or `...` or unbalanced quote
      - Starts lowercase + no recognized `[Label]` prefix
      - <50 chars AND no recognized `[Label]` prefix

    Turkish-aware: uses an explicit "is uppercase letter" test rather than
    `str.islower()` so `ş`, `ç`, `ı`, `ö`, `ü`, `ğ` are not mis-classified
    (Python treats these as lowercase regardless of the local convention).
    """
    if not content:
        return True
    stripped = content.strip()
    if not stripped:
        return True

    # Codex review PR #57 round 5 P2: use casefold() for Turkish-safe
    # case-insensitive match. `.lower()` doesn't handle `İ → i` / `I → ı`
    # so `EVET.` / `TAMAM.` (caps lock user input) wouldn't match.
    if stripped.casefold() in {s.casefold() for s in _FRAGMENT_STUBS}:
        return True
    if stripped.endswith((':', '...')):
        return True
    # Codex review PR #57 P1: only check double quotes here. Apostrophes
    # are routine in normal sentences ("It's working with PostgreSQL")
    # and treating them as unbalanced would mark a large class of valid
    # English input as fragments — silently disabling NLI contradiction
    # detection on most real content.
    if stripped.count('"') % 2 == 1:
        return True

    has_prefix = _PREFIX_RE.match(stripped) is not None
    if has_prefix:
        return False

    # Heuristic: first letter must be an uppercase ASCII letter OR Turkish
    # uppercase (İŞÇÖÜĞ). Anything else → fragment when no [Label] prefix.
    first = stripped[0]
    is_upper = first.isupper() or first in 'İŞÇÖÜĞ'
    if not is_upper:
        return True
    if len(stripped) < 50:
        return True
    return False


# ── v12.1 patterns — implicit decisions, reasons, blockers ───

IMPLICIT_DECISION_RE = re.compile(
    r'(?i)(?:'
    # English implicit decisions
    r'(?:let.?s\s+(?:go\s+with|use|try|pick|choose|stick with)\s+.{3,80})'
    r'|(?:going\s+to\s+use\s+.{3,80})'
    r'|(?:plan\s+is\s+to\s+.{3,80})'
    r'|(?:(?:I|we).?(?:ll|will)\s+(?:go with|use|try|pick)\s+.{3,80})'
    r'|(?:(?:better|best)\s+to\s+(?:use|go with|try)\s+.{3,80})'
    # Turkish implicit decisions
    r'|(?:(?:yapacağız|kullanalım|geçelim|deneyelim|seçelim)\s+.{3,80})'
    r'|(?:(?:bununla|bunu|şunu)\s+(?:gidelim|deneyelim|kullanalım)\s*.{0,80})'
    r'|(?:(?:en iyisi|daha iyi)\s+.{3,80})'
    r')'
)

REASON_RE = re.compile(
    # Not inside a word or a CLI flag: `--since 2026-07-16` is not a reason.
    r'(?i)(?<![\w-])(?:'
    # English reasoning
    r'(?:because\s+.{10,200})'
    r'|(?:since\s+.{10,200})'
    r'|(?:the\s+reason\s+(?:is|was|being)\s+.{10,200})'
    r'|(?:due\s+to\s+.{10,200})'
    r'|(?:this\s+is\s+(?:because|since|due to)\s+.{10,200})'
    # Turkish reasoning
    r'|(?:çünkü\s+.{10,200})'
    r'|(?:(?:nedeni|sebebi|sebebiyle)\s+.{10,200})'
    r'|(?:(?:bunun\s+nedeni|bunun\s+sebebi)\s+.{10,200})'
    r')'
)

# Each kind counts once: shell chaining, escaped newlines, a dangling quote or
# paren, a run of quotes, pipes or braces, an object literal, banners or tags;
# two CLI flags add one, four add two.
_CODE_MARKS = [re.compile(p) for p in (
    r"\$\(|\s&&\s|\s\|\|\s",
    r"\\n",
    r";\s*$|^\s*[)'\"|`]|[|'\"`)]\s*$",
    r"[|'\"`(){}]{3,}",
    r"\{\s*[\"'\w]+\s*[:=]",
    r"#{3,}|={3,}|</?[a-z]+>",
)]
_CLI_FLAG_RE = re.compile(r"(?:^|\s)--?[a-zA-Z][\w-]*")
_SHELL_PIPE_RE = re.compile(r"2>&1|\|\s*(?:head|tail|grep|jq|sed|awk|wc|sort|uniq|xargs|cut|tee)\b")


def looks_like_code(text, min_words=4):
    """True for a regex match that is a shell command or code fragment, not a
    sentence. Pattern matches over tool output kept pieces such as
    `since 2026-07-16 --full 2>&1 | tail -8` as memories."""
    t = text.strip()
    if len(re.findall(r"[^\W\d_]{2,}", t)) < min_words or _SHELL_PIPE_RE.search(t):
        return True
    flags = len(_CLI_FLAG_RE.findall(t))
    hits = sum(1 for m in _CODE_MARKS if m.search(t)) + (flags >= 2) + (flags >= 4)
    return hits >= 2


BLOCKER_RE = re.compile(
    r'(?i)(?:'
    # English blockers
    r'(?:blocked\s+by\s+.{5,150})'
    r'|(?:waiting\s+for\s+.{5,150})'
    r'|(?:can.?t\s+proceed\s+.{5,150})'
    r'|(?:stuck\s+on\s+.{5,150})'
    r'|(?:(?:depends|dependent)\s+on\s+.{5,150})'
    r'|(?:need\s+to\s+(?:wait|resolve|fix)\s+.{5,150})'
    # Turkish blockers
    r'|(?:(?:bekliyor|takıldık|tıkandık)\s+.{5,150})'
    r'|(?:(?:buna\s+bağlı|bundan\s+önce)\s+.{5,150})'
    r'|(?:(?:çözmemiz|düzeltmemiz)\s+(?:lazım|gerek)\s*.{0,150})'
    r')'
)


# ── Process memory self-guard ─────────────────────────────────────
# Used by the long-lived daemons (embed_daemon, b12_mcp_daemon) so a runaway
# allocation logs and exits cleanly instead of starving the host — the failure
# mode behind the 2026-06 OOM machine panic. getrusage is a pure read, so this
# works everywhere (unlike RLIMIT_AS, which macOS refuses to let a process set).

def rss_bytes() -> int:
    """Peak resident set size of THIS process, in bytes.

    Built on getrusage(RUSAGE_SELF).ru_maxrss, normalized across platforms:
    macOS (Darwin) reports the value in BYTES; Linux AND the BSDs report it in
    KIBIBYTES. It is a high-water mark (never decreases), so a guard built on it
    trips on the PEAK — a deliberately conservative signal for a long-lived
    process.
    """
    import resource
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # ONLY Darwin reports ru_maxrss in bytes. Linux and the BSDs
    # (FreeBSD/OpenBSD/NetBSD man pages) document it in KIBIBYTES → scale ×1024
    # everywhere except Darwin. (An earlier change wrongly treated BSD as bytes;
    # that 1024× under-read silently disabled the daemon RSS guard on the BSDs —
    # PR #126 review.)
    if sys.platform == "darwin":
        return rss
    return rss * 1024


def rss_exceeds(ceiling_mb: int) -> int:
    """Return current peak RSS in MB when it exceeds ceiling_mb, else 0.

    ceiling_mb <= 0 disables the check. Cheap enough to call on every served
    request or timer tick. Never raises — a measurement failure returns 0
    (fail-open: a guard that can't measure must not kill a healthy daemon).
    """
    if ceiling_mb <= 0:
        return 0
    try:
        mb = rss_bytes() // (1024 * 1024)
    except Exception:
        return 0
    return int(mb) if mb > ceiling_mb else 0
