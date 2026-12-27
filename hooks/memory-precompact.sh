#!/bin/bash
# B12 Memory System - PreCompact Hook (v3)
# Stores the best statements of the session: decisions, then errors, learnings and preferences.
# Fires on: auto, manual. Claude Code may prepare a compaction half an hour before it happens, so the
# notes the session gets back are made at that moment, by the SessionStart hook (scripts/session_note.py).

set -o pipefail 2>/dev/null || true
export PYTHONUTF8=1   # the notes hold letters that not every locale can write
# shellcheck disable=SC1091
. "${B12_HOOK_DIR:-$HOME/.B12/hooks}/_b12_common.sh"

# ── Self-timeout watchdog ─────────────────────────────────────
# Kills this script if it exceeds max runtime. Prevents orphan processes.
( sleep 25 && kill -TERM $$ 2>/dev/null ) </dev/null >/dev/null 2>&1 &
_WATCHDOG=$!
trap "kill $_WATCHDOG 2>/dev/null; wait $_WATCHDOG 2>/dev/null" EXIT

INPUT=$(cat)
TRANSCRIPT_PATH=$(echo "$INPUT" | jq -r '.transcript_path // ""')
SESSION_ID=$(echo "$INPUT" | jq -r '.session_id // "unknown"')
CWD=$(echo "$INPUT" | jq -r '.cwd // ""')

# Central data directory — override with B12_DATA_DIR env var for custom setups
B12_BASE="${B12_DATA_DIR:-$HOME/.B12}"

PROJECT_NAME=$(basename "$CWD" 2>/dev/null || echo "unknown")
STAGING_DIR="$B12_BASE/memory-staging"
mkdir -p "$STAGING_DIR"

# What a subagent finds is stored when it ends (memory-subagent-stop.sh). Codex has no such hook here; there the
# findings count that the main session takes over into its replies.
if [ -n "$(echo "$INPUT" | jq -r '.agent_id // ""')" ] || b12_session_forgotten "$SESSION_ID"; then
  exit 0
fi

if [ -f "$TRANSCRIPT_PATH" ]; then
  python3 - "$TRANSCRIPT_PATH" "$STAGING_DIR/precompact-${SESSION_ID}.txt" << 'PYEOF'
import sys, os

# Import shared patterns (DRY — same patterns used in session-end.sh)
# B12_HOOK_DIR controls code location; B12_DATA_DIR controls data only
_hook_dir = os.environ.get('B12_HOOK_DIR', os.path.expanduser('~/.B12/hooks'))
sys.path.insert(0, os.path.join(_hook_dir, 'scripts'))
from shared_patterns import (DECISION_RE, ERROR_RE, LEARNING_RE, PREFERENCE_RE,
                             summary_filter, clip, extract_statements)
from session_note import read_transcript, reply_blocks, scrub

transcript_path, staging_file = sys.argv[1:3]

PATTERNS = [(DECISION_RE, 'decision', 10), (ERROR_RE, 'error_fix', 9), (LEARNING_RE, 'learning', 8), (PREFERENCE_RE, 'preference', 8)]
found = []   # (priority, category, statement), the strongest one of each reply
try:
    for entry, recent in read_transcript(transcript_path):
        for block in reply_blocks(entry) if recent else ():
            text = block.get('text')
            # Layer 0: Skip session summary recitations (v12.2)
            if block.get('type') == 'text' and isinstance(text, str) and not summary_filter(text[:2000]):
                found += [(priority, category, statement) for statement, category, priority in
                          extract_statements(clip(text, 4000), PATTERNS, limit=1) if len(statement) > 30]
except Exception as e:
    import traceback
    log_dir = os.path.join(os.environ.get('B12_DATA_DIR', os.path.expanduser('~/.B12')), 'memory-logs')
    os.makedirs(log_dir, exist_ok=True)
    with open(os.path.join(log_dir, "memory-errors.log"), 'a') as ef:
        ef.write(f"[{__import__('datetime').datetime.now().isoformat()}] PreCompact error: {e}\n")
        ef.write(traceback.format_exc() + "\n")

# The best five, the latest first among equals, each once. Scrubbed before a file holds them.
best = {}
for _, category, text in sorted(reversed(found), key=lambda x: -x[0]):
    best.setdefault(text[:80], f"  [{category}] {scrub(text)}")
with open(staging_file, 'w') as f:
    f.write('\n'.join(["RECENT WORK:", *list(best.values())[:5]]))

PYEOF
fi

# ═══════════════════════════════════════════════════════════════
# DIRECT SQLITE STORE — high-value items survive compaction (v12)
# Stores the statements found above
# Uses embed daemon for embeddings; gracefully skips if unavailable.
# ═══════════════════════════════════════════════════════════════

VENV_PYTHON="$HOME/.local/b12-venv/bin/python3"
_UID=$(id -u 2>/dev/null || echo $$)
EMBED_SOCK="${B12_EMBED_RUNTIME_DIR:-/tmp}/b12-embed-${_UID}.sock"

if [ -f "$STAGING_DIR/precompact-${SESSION_ID}.txt" ] && [ -x "$VENV_PYTHON" ]; then
  "$VENV_PYTHON" - "$STAGING_DIR/precompact-${SESSION_ID}.txt" "$PROJECT_NAME" "$CWD" "$EMBED_SOCK" "$SESSION_ID" << 'PCPYEOF'
import sys, os, json, hashlib, sqlite3, socket as _sock, base64

staging_file = sys.argv[1]
project_name = sys.argv[2]
cwd = sys.argv[3]
daemon_sock = sys.argv[4]

# Read staging file and extract high-value items (priority >= 8)
high_value = []
try:
    with open(staging_file, 'r') as f:
        in_work = False
        for line in f:
            line = line.rstrip('\n')
            if line.startswith('RECENT WORK:'):
                in_work = True
                continue
            if in_work and line.startswith('  ['):
                # Parse: "  [category] text"
                bracket_end = line.index(']', 3)
                category = line[3:bracket_end]
                text = line[bracket_end+2:]
                # Priority mapping (must match precompact scoring)
                priority_map = {'decision': 10, 'error_fix': 9, 'learning': 8, 'preference': 8}
                priority = priority_map.get(category, 0)
                if priority >= 8:
                    high_value.append((category, text))
            elif in_work and not line.startswith('  '):
                in_work = False
except Exception:
    sys.exit(0)

if not high_value:
    sys.exit(0)

# Platform-aware DB path
home = os.path.expanduser("~")
if sys.platform == "darwin":
    db_path = os.path.join(home, "Library", "Application Support", "mcp-memory", "sqlite_vec.db")
elif sys.platform == "win32":
    db_path = os.path.join(home, "AppData", "Local", "mcp-memory", "sqlite_vec.db")
else:
    db_path = os.path.join(home, ".local", "share", "mcp-memory", "sqlite_vec.db")

if not os.path.exists(db_path):
    sys.exit(0)

# Try daemon for embeddings
def daemon_encode(texts):
    try:
        if not os.path.exists(daemon_sock):
            return None
        s = _sock.socket(_sock.AF_UNIX, _sock.SOCK_STREAM)
        s.settimeout(10)
        s.connect(daemon_sock)
        req = json.dumps({'op': 'encode_batch', 'texts': texts}) + '\n'
        s.sendall(req.encode())
        data = b''
        while True:
            chunk = s.recv(1048576)
            if not chunk:
                break
            data += chunk
            if b'\n' in data:
                break
        s.close()
        resp = json.loads(data.decode().strip())
        if resp.get('ok'):
            return [base64.b64decode(e) for e in resp['embeddings']]
    except Exception:
        pass
    return None

from datetime import datetime, timezone
now = datetime.now(timezone.utc)

# PII / secret scrub before hash+embed+store (parity with write_time_merge & session-end).
# Honors B12_DISABLE_PII_SCRUB=1 (handled inside scrub()).
_hook_dir = os.environ.get('B12_HOOK_DIR', os.path.expanduser('~/.B12/hooks'))
sys.path.insert(0, os.path.join(_hook_dir, 'scripts'))
try:
    from b12_pii_scrubber import scrub as _pii_scrub
except ImportError:
    def _pii_scrub(_s):
        return _s

# Other hooks may have stored the same sentence, under their own label
from shared_patterns import statement_is_known
db = sqlite3.connect(db_path, timeout=10)
try:
    high_value = [(cat, text) for cat, text in high_value if not statement_is_known(db, _pii_scrub(text), project_name)]
    db.commit()
except sqlite3.Error:
    pass
db.close()
texts = [f"[{cat}] {_pii_scrub(text)}" for cat, text in high_value]
if not texts:
    sys.exit(0)

# Get embeddings (skip entirely if daemon unavailable)
embeddings = daemon_encode(texts)
if embeddings is None:
    sys.exit(0)  # No daemon = skip permanent store, staging file still exists

try:
    conn = sqlite3.connect(db_path, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=10000")

    # Load sqlite_vec for embedding storage
    try:
        import sqlite_vec
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
    except Exception:
        conn.close()
        sys.exit(0)

    stored = 0
    for i, (category, text) in enumerate(high_value):
        prefixed = texts[i]
        m_hash = hashlib.sha256(prefixed.strip().lower().encode('utf-8')).hexdigest()

        # Skip duplicates
        if conn.execute("SELECT 1 FROM memories WHERE content_hash = ?", (m_hash,)).fetchone():
            continue

        m_tags = f"proj:{project_name},precompact-save,{category},{now.strftime('%Y-%m')}"
        # Single chokepoint: PreCompact only persists items that survived the
        # priority filter, so the prior raw 1.5 level is passed as the supplied
        # value (preserving the high cross-session importance).
        # finalize_importance still CAPS a credential-
        # bearing line at baseline (overriding the 1.5) and lets a stronger content
        # signal win on the normalized scale.
        try:
            import b12_importance as _b12imp
            imp_val = _b12imp.finalize_importance(prefixed, supplied=1.5, memory_type=category)
        except Exception:
            imp_val = 1.5   # prior behavior if the scorer is unavailable
        m_metadata = json.dumps({
            "project": project_name,
            "type": category,
            "importance_score": imp_val,
            "source": "precompact",
            "session_id": sys.argv[5],
            "source_session": sys.argv[5][:12],
            "whole": True,
            "extraction_method": "precompact_v12"
        })

        conn.execute("""
            INSERT INTO memories (content, content_hash, tags, memory_type, metadata,
                                  created_at, updated_at, created_at_iso, updated_at_iso)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (prefixed, m_hash, m_tags, category, m_metadata,
              now.timestamp(), now.timestamp(), now.isoformat(), now.isoformat()))

        row_id = conn.execute("SELECT id FROM memories WHERE content_hash = ?", (m_hash,)).fetchone()
        if row_id and i < len(embeddings):
            try:
                conn.execute("INSERT INTO memory_embeddings (rowid, content_embedding) VALUES (?, ?)",
                             (row_id[0], embeddings[i]))
            except Exception:
                pass
        stored += 1

    if stored > 0:
        conn.commit()
    conn.close()
except Exception:
    pass  # Never block compaction

PCPYEOF
fi

rm -f "$STAGING_DIR/precompact-${SESSION_ID}.txt"
# Clean up what a stopped hook left behind (older than 2 hours)
find "$STAGING_DIR" -name "precompact-*.txt" -mmin +120 -delete 2>/dev/null

exit 0
