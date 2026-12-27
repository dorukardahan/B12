#!/bin/bash
# B12 Memory System — Setup Installer
#
# Usage:
#   ./install.sh                    # Standard install (hooks + config only)
#   ./install.sh --all              # Install to all ~/.claude* setups
#   ./install.sh --full             # Full setup: venv + deps + hooks + MCP config
#   ./install.sh --full --all       # Full setup for all setups
#   ./install.sh --codex            # Install B12 MCP server to Codex CLI
#   ./install.sh --gemini           # Install B12 MCP server to Gemini CLI (legacy/paid API-key)
#   ./install.sh --antigravity      # Install B12 plugin + MCP for Antigravity CLI
#   ./install.sh --vscode           # Install B12 MCP server to VS Code / Copilot
#   ./install.sh --cursor           # Install B12 MCP server to Cursor
#   ./install.sh --kimi             # Install B12 MCP server to Kimi Code
#   ./install.sh --windsurf         # Install B12 MCP server to Windsurf
#   ./install.sh --cline            # Install B12 MCP server to Cline (VS Code ext)
#   ./install.sh --opencode         # Install B12 MCP server to OpenCode
#   ./install.sh --full --codex     # Full setup + Codex CLI support
#   ./install.sh --full --antigravity --cursor  # Full setup + Antigravity + Cursor
#   ./install.sh --health           # Run B12 health check diagnostics
#   ./install.sh --all --fix-drift  # Auto-register B12 on any detected
#                                   # non-Claude platform (Codex/Gemini/
#                                   # Kimi/Cursor/Windsurf/OpenCode/Grok)
#                                   # that's missing a B12 entry. Opt-in.
#
# What --full does (in addition to standard install):
#   1. Creates ~/.local/b12-venv if it doesn't exist
#   2. Installs Python dependencies (mcp, sentence-transformers, sqlite-vec)
#   3. Adds B12 MCP server config to ~/.claude.json (with correct absolute paths)
#
# What --codex does:
#   1. Injects B12 MCP server into ~/.codex/config.toml
#   2. Appends B12 memory instructions to ~/.codex/AGENTS.md
#   3. Registers turn/session lifecycle hooks in ~/.codex/hooks.json
#   4. Installs the Codex B12 skill to ~/.agents/skills/b12-memory/ (Codex user skill root)
#   (Requires venv — use with --full on first run)
#
# Standard install:
#   1. Copies hook scripts to ~/.B12/hooks/ (shared location)
#   2. Copies support scripts to ~/.B12/hooks/scripts/
#   3. Merges hook config into target setup's settings.json
#   4. Creates required directories (migrates from ~/.claude/ if needed)

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
HOOK_SOURCE="$SCRIPT_DIR/hooks"
SCRIPT_SOURCE="$SCRIPT_DIR/scripts"
HOOK_DEST="$HOME/.B12/hooks"
SCRIPT_DEST="$HOME/.B12/hooks/scripts"
VENV_PATH="$HOME/.local/b12-venv"
# Windows/Git Bash uses Scripts/python instead of bin/python3
if [ -f "$VENV_PATH/Scripts/python.exe" ]; then
  VENV_PYTHON="$VENV_PATH/Scripts/python.exe"
else
  VENV_PYTHON="$VENV_PATH/bin/python3"
fi

# Color output
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

info()  { echo -e "${GREEN}[OK]${NC} $1"; }
warn()  { echo -e "${YELLOW}[!]${NC} $1"; }
error() { echo -e "${RED}[ERR]${NC} $1"; exit 1; }

# True when a target is a link or lies behind one in the home folder. What the link points to
# belongs to something else (a rule file or a skill that several tools read, a dotfiles
# repository), so the caller leaves it alone. With B12_FOLLOW_LINKS=1 the installer writes
# through links.
B12_LINKS_LEFT=0
b12_is_link() {
  local target path
  [ "${B12_FOLLOW_LINKS:-0}" = 1 ] && return 1
  for target in "$@"; do
    path="$target"
    while [ ! -L "$path" ]; do
      case "$path" in "$HOME"/*/*) path="${path%/*}" ;; *) continue 2 ;; esac
    done
    warn "$target is left unchanged, because $path is a link to $(readlink "$path"). Make the change there yourself, or run the installer with B12_FOLLOW_LINKS=1."
    B12_LINKS_LEFT=$((B12_LINKS_LEFT + 1))
    return 0
  done
  return 1
}

# ─────────────────────────────────────────────
# Shared helper: inject B12 section into a file
# ─────────────────────────────────────────────
# Injects content between <!-- B12-MEMORY-START/END --> markers.
# If markers exist, replaces the section. Otherwise appends.
# Usage: inject_b12_section TARGET_FILE TEMPLATE_FILE DISPLAY_NAME
inject_b12_section() {
  local TARGET="$1"
  local TEMPLATE="$2"
  local NAME="$3"

  if [ ! -f "$TEMPLATE" ]; then
    warn "$NAME template not found at $TEMPLATE"
    return 1
  fi

  b12_is_link "$TARGET" && return 0
  [ -f "$TARGET" ] || touch "$TARGET"

  if grep -q '<!-- B12-MEMORY-START -->' "$TARGET" 2>/dev/null; then
    # Replace existing section
    if ! python3 - "$TARGET" "$TEMPLATE" << 'PYEOF'
import sys, re
target_path, template_path = sys.argv[1], sys.argv[2]
with open(target_path, 'r') as f: content = f.read()
with open(template_path, 'r') as f: template = f.read()
b12_section = f'\n<!-- B12-MEMORY-START -->\n{template}\n<!-- B12-MEMORY-END -->\n'
content = re.sub(r'<!-- B12-MEMORY-START -->.*?<!-- B12-MEMORY-END -->', b12_section.strip(), content, flags=re.DOTALL)
with open(target_path, 'w') as f: f.write(content)
PYEOF
    then
      warn "Failed to update B12 section in $TARGET"
      return 1
    fi
    info "Updated B12 section in $TARGET"
  else
    # Append new section
    { echo ""; echo "<!-- B12-MEMORY-START -->"; cat "$TEMPLATE"; echo ""; echo "<!-- B12-MEMORY-END -->"; } >> "$TARGET"
    info "Added B12 memory instructions to $TARGET"
  fi
}

# Codex review PR #64 round 2 P1: capture the original argc before
# the parse loop. Safe-default promotion fires only when argc == 0.
_ORIG_ARGC=$#

# Parse flags
FULL_SETUP=false
INSTALL_ALL=false
MINIMAL=false
INSTALL_CODEX=false
INSTALL_GEMINI=false
INSTALL_ANTIGRAVITY=false
INSTALL_VSCODE=false
INSTALL_CURSOR=false
INSTALL_KIMI=false
INSTALL_WINDSURF=false
INSTALL_CLINE=false
INSTALL_OPENCODE=false
INSTALL_CONTINUE=false
INSTALL_ZED=false
INSTALL_AMP=false
INSTALL_GROK=false
INSTALL_DAEMON=false
UNINSTALL_DAEMON=false
INSTALL_SMOKE_CRON=false
UNINSTALL_SMOKE_CRON=false
# GC cron defaults to ON since v11.63 — 90-day soft-delete TTL is the
# documented behavior and prevents storage bloat. Opt out with --no-gc-cron.
INSTALL_GC_CRON=true
UNINSTALL_GC_CRON=false
FIX_DRIFT=false
TARGET_DIR=""
for arg in "$@"; do
  case "$arg" in
    --full)      FULL_SETUP=true ;;
    --minimal)   MINIMAL=true ;;
    --all)       INSTALL_ALL=true ;;
    --codex)     INSTALL_CODEX=true ;;
    --gemini)    INSTALL_GEMINI=true ;;
    --antigravity) INSTALL_ANTIGRAVITY=true ;;
    --vscode)    INSTALL_VSCODE=true ;;
    --cursor)    INSTALL_CURSOR=true ;;
    --kimi)      INSTALL_KIMI=true ;;
    --windsurf)  INSTALL_WINDSURF=true ;;
    --cline)     INSTALL_CLINE=true ;;
    --opencode)  INSTALL_OPENCODE=true ;;
    --continue)  INSTALL_CONTINUE=true ;;
    --zed)       INSTALL_ZED=true ;;
    --amp)       INSTALL_AMP=true ;;
    --grok)      INSTALL_GROK=true ;;
    --daemon)    INSTALL_DAEMON=true ;;
    --daemon-uninstall) UNINSTALL_DAEMON=true ;;
    --smoke-cron) INSTALL_SMOKE_CRON=true ;;
    --smoke-cron-uninstall) UNINSTALL_SMOKE_CRON=true ;;
    --gc-cron) INSTALL_GC_CRON=true ;;
    --no-gc-cron) INSTALL_GC_CRON=false ;;
    # Explicit uninstall must also clear the now-default install flag,
    # otherwise the install block re-adds the cron immediately after
    # uninstall_gc_cron removes it (Codex review PR #60 P1).
    --gc-cron-uninstall) UNINSTALL_GC_CRON=true; INSTALL_GC_CRON=false ;;
    --fix-drift) FIX_DRIFT=true ;;
    --health)
      # Run health check and exit — only forward --json and --fix
      _health_args=()
      for _ha in "$@"; do
        [[ "$_ha" == "--json" || "$_ha" == "--fix" ]] && _health_args+=("$_ha")
      done
      if [ -x "$VENV_PYTHON" ]; then
        "$VENV_PYTHON" "$SCRIPT_SOURCE/b12_health.py" "${_health_args[@]}"
      elif command -v python3 &>/dev/null; then
        python3 "$SCRIPT_SOURCE/b12_health.py" "${_health_args[@]}"
      else
        echo "Python 3 required for health check"
        exit 1
      fi
      exit $?
      ;;
    *)           TARGET_DIR="$arg" ;;
  esac
done

# ─────────────────────────────────────────────
# Safe-defaults — no-flag first-run promotes to a working install.
#
# Pre-v11.68 `./install.sh` with no flags would deploy hooks but skip
# the venv + MCP config, leaving new users staring at `B12 · disconnected`
# in /mcp and concluding the project was broken. This block detects
# "fresh install" (no ~/.B12/hooks/) and promotes the defaults to:
#   --full --gc-cron --smoke-cron
# Existing installs (hooks dir present) keep the legacy hooks-only
# behavior on re-run so nothing changes underfoot.
# Opt-out: --minimal preserves the pre-v11.68 hooks-only path.
# Explicit --full keeps its existing semantics.
# ─────────────────────────────────────────────
# Codex review PR #64 round 2 P1: only promote on TRUE no-flag invocation.
# `$#` checks the original arg count — any user-supplied flag (incl.
# platform flags, --install-daemon, --gc-cron explicit yes/no, --health, etc.)
# means the user has expressed intent and we should not silently expand it.
# Codex review PR #64 round 4 P2 + round 6 P2: don't treat any
# ~/.claude/hooks dir as a prior B12 install — that dir may exist for
# unrelated Claude Code reasons. Use the canonical
# `memory-session-start.sh` marker file as the legacy fingerprint
# instead, so only actual prior B12 deployments suppress safe-defaults.
_legacy_marker="$HOME/.claude/hooks/memory-session-start.sh"
if [ "$_ORIG_ARGC" = "0" ] && [ ! -d "$HOOK_DEST" ] && [ ! -f "$_legacy_marker" ]; then
  # Codex review PR #64 round 2 P2: only enable the cron defaults when
  # `crontab` is available. Without it, install_gc_cron / install_smoke_cron
  # would silently fail and the user thinks GC + smoke are scheduled when
  # they're not.
  if command -v crontab >/dev/null 2>&1; then
    _safe_crons="--gc-cron --smoke-cron"
    INSTALL_GC_CRON=true
    INSTALL_SMOKE_CRON=true
  else
    _safe_crons="(crontab missing — cron scheduling skipped)"
  fi
  echo "═══════════════════════════════════════════════════════════"
  echo "  B12 first-run detected. Running safe defaults:"
  echo "    --full $_safe_crons"
  echo "  (Pass --minimal to skip the venv + MCP config + crons.)"
  echo "═══════════════════════════════════════════════════════════"
  echo ""
  FULL_SETUP=true
fi

# ─────────────────────────────────────────────
# Step 1: Create required directories
# ─────────────────────────────────────────────
create_dirs() {
  mkdir -p "$HOOK_DEST"
  mkdir -p "$SCRIPT_DEST"
  mkdir -p "$HOME/.B12/memory-staging"
  mkdir -p "$HOME/.B12/memory-logs"
  mkdir -p "$HOME/.B12/memory-summaries"
  mkdir -p "$HOME/.B12/memory-state"

  # Migrate data from old ~/.claude/ location (safe: copies, doesn't delete)
  local migrated=0
  for subdir in memory-staging memory-logs memory-summaries memory-backups memory-state; do
    local old_dir="$HOME/.claude/$subdir"
    local new_dir="$HOME/.B12/$subdir"
    if [ -d "$old_dir" ] && [ "$(ls -A "$old_dir" 2>/dev/null)" ]; then
      mkdir -p "$new_dir"
      cp -rn "$old_dir"/* "$new_dir"/ 2>/dev/null && migrated=$((migrated + 1))
    fi
  done
  # Migrate hooks from old location
  if [ -d "$HOME/.claude/hooks" ] && [ ! -d "$HOME/.B12/hooks" -o -z "$(ls -A "$HOME/.B12/hooks" 2>/dev/null)" ]; then
    mkdir -p "$HOME/.B12/hooks"
    cp -rn "$HOME/.claude/hooks"/* "$HOME/.B12/hooks"/ 2>/dev/null && migrated=$((migrated + 1))
  fi
  if [ "$migrated" -gt 0 ]; then
    info "Migrated $migrated directories from ~/.claude/ to ~/.B12/"
  fi

  info "Created required directories"
}

# ─────────────────────────────────────────────
# Step 1b: Seed ~/.B12/config.toml from template (first-run only).
# Never overwrites — user edits persist across upgrades.
# Source-of-truth: config/b12-config-template.toml
# ─────────────────────────────────────────────
seed_user_config() {
  # Codex review PR #43 round 4 P2: scripts/b12_config.py reads
  # config.toml from $B12_DATA_DIR when set (else falls back to
  # ~/.B12/). Seed to whichever directory the daemon will actually
  # read, so a custom B12_DATA_DIR setup gets a working template.
  local data_dir="${B12_DATA_DIR:-$HOME/.B12}"
  local user_config="$data_dir/config.toml"
  local template="$HOOK_SOURCE/../config/b12-config-template.toml"
  if [ ! -f "$template" ]; then
    template="$(cd "$(dirname "$0")" 2>/dev/null && pwd)/config/b12-config-template.toml"
  fi
  if [ ! -f "$template" ]; then
    return 0  # template absent → silent skip; daemon handles missing config fine
  fi
  mkdir -p "$data_dir" 2>/dev/null || true
  if [ ! -f "$user_config" ]; then
    cp "$template" "$user_config"
    info "Seeded user config at $user_config (from template)"
  fi
}

# ─────────────────────────────────────────────
# 24h smoke cron (Plan §C13) — opt-in via --smoke-cron.
# Registers a daily cron entry that runs b12_smoke.sh against every
# detected ~/.claude* setup. Uses the user crontab (no launchctl admin
# write), so it's fully reversible by `--smoke-cron-uninstall`.
# ─────────────────────────────────────────────
_smoke_cron_marker="# B12_SMOKE_CRON v1 — managed by install.sh; remove via './install.sh --smoke-cron-uninstall'"

install_smoke_cron() {
  local script_path="$SCRIPT_DEST/b12_smoke.sh"
  if [ ! -x "$script_path" ]; then
    warn "Smoke script not deployed at $script_path. Run './install.sh --all' first."
    return 1
  fi
  local current
  current=$(crontab -l 2>/dev/null || true)
  if printf '%s' "$current" | grep -qF "$_smoke_cron_marker"; then
    info "Smoke cron already installed (skipping)"
    return 0
  fi
  # 03:17 daily — off-peak, unlikely to clash with backup/consolidate plists.
  local entry="17 3 * * * $script_path >/dev/null 2>&1"
  {
    printf '%s\n' "$current"
    printf '%s\n' "$_smoke_cron_marker"
    printf '%s\n' "$entry"
  } | crontab -
  info "Installed smoke cron entry: $entry"
}

uninstall_smoke_cron() {
  local current
  current=$(crontab -l 2>/dev/null || true)
  if ! printf '%s' "$current" | grep -qF "$_smoke_cron_marker"; then
    info "Smoke cron not installed (nothing to remove)"
    return 0
  fi
  # Codex review PR #43 round 4 P2: drop the marker line + ONE entry
  # line that immediately follows. Previously set skip=2 after matching
  # the marker, but `next` had already consumed it — so awk also dropped
  # an unrelated user cron line after the B12 entry.
  printf '%s\n' "$current" \
    | awk -v marker="$_smoke_cron_marker" '
        skip > 0     { skip--; next }
        $0 == marker { skip = 1; next }
                     { print }
      ' \
    | crontab -
  info "Removed smoke cron entry"
}

# Soft-delete GC + VACUUM (§C2) — opt-in via --gc-cron, mirrors smoke-cron.
# Runs b12_gc.py weekly; idempotent. User crontab only.
_gc_cron_marker="# B12_GC_CRON v1 — managed by install.sh; remove via './install.sh --gc-cron-uninstall'"

install_gc_cron() {
  local script_path="$SCRIPT_DEST/b12_gc.py"
  if [ ! -f "$script_path" ]; then
    warn "GC script not deployed at $script_path. Run './install.sh --all' first."
    return 1
  fi
  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON. Run './install.sh --full' first."
    return 1
  fi
  local current
  current=$(crontab -l 2>/dev/null || true)
  if printf '%s' "$current" | grep -qF "$_gc_cron_marker"; then
    info "GC cron already installed (skipping)"
    return 0
  fi
  # 04:23 Sunday — weekly, off-peak, distinct from smoke (daily 03:17).
  local entry="23 4 * * 0 $VENV_PYTHON $script_path >/dev/null 2>&1"
  {
    printf '%s\n' "$current"
    printf '%s\n' "$_gc_cron_marker"
    printf '%s\n' "$entry"
  } | crontab -
  info "Installed GC cron entry: $entry"
}

uninstall_gc_cron() {
  local current
  current=$(crontab -l 2>/dev/null || true)
  if ! printf '%s' "$current" | grep -qF "$_gc_cron_marker"; then
    info "GC cron not installed (nothing to remove)"
    return 0
  fi
  printf '%s\n' "$current" \
    | awk -v marker="$_gc_cron_marker" '
        skip > 0     { skip--; next }
        $0 == marker { skip = 1; next }
                     { print }
      ' \
    | crontab -
  info "Removed GC cron entry"
}

# ─────────────────────────────────────────────
# Step 2: Copy hook scripts to shared location
# ─────────────────────────────────────────────
# b12_copy FILE FOLDER [MODE]. The new file gets its name in one step, so a hook that runs at
# that moment keeps its old text. bash reads a script piece by piece, and `cp` over the file
# would let it go on in the middle of the new text.
b12_copy() {
  local new="$2/$(basename "$1")"
  cp "$1" "$new.b12new" && { [ -z "${3:-}" ] || chmod "$3" "$new.b12new"; } && mv -f "$new.b12new" "$new"
}

copy_hooks() {
  local count=0
  for f in "$HOOK_SOURCE"/memory-*.sh "$HOOK_SOURCE"/memory-*.py; do
    [ -f "$f" ] || continue
    b12_copy "$f" "$HOOK_DEST" +x
    count=$((count + 1))
  done
  # Shared hook helper (b12_async_fork, b12_sync_watchdog, b12_should_skip_trivial)
  # sourced by memory-retrieval / memory-proactive-surface / memory-checkpoint /
  # memory-working-context / memory-feedback as of v11.34 / P-SPEED.
  if [ -f "$HOOK_SOURCE/_b12_common.sh" ]; then
    b12_copy "$HOOK_SOURCE/_b12_common.sh" "$HOOK_DEST" +x
    count=$((count + 1))
  fi
  # Codex spillover helper sourced by memory-codex-session-start.sh.
  # Codex review on PR #41 round 3 caught: the memory-*.sh glob above
  # does not match _b12_codex_spillover.sh (no `memory-` prefix), so
  # SessionStart's fallback `EMIT="$BODY"` shipped the raw payload and
  # bypassed the ~9.2KB direct-emit safeguard for issue #22861.
  if [ -f "$HOOK_SOURCE/_b12_codex_spillover.sh" ]; then
    b12_copy "$HOOK_SOURCE/_b12_codex_spillover.sh" "$HOOK_DEST" +x
    count=$((count + 1))
  fi
  info "Copied $count hook scripts to $HOOK_DEST"
}

# ─────────────────────────────────────────────
# Step 3: Copy support scripts
# ─────────────────────────────────────────────
copy_scripts() {
  local count=0
  local EXCLUDE="patch_validate_input.py fix_empty_tags.py"
  for f in "$SCRIPT_SOURCE"/*.py "$SCRIPT_SOURCE"/*.json; do
    [ -f "$f" ] || continue
    local base=$(basename "$f")
    case " $EXCLUDE " in *" $base "*) continue ;; esac
    b12_copy "$f" "$SCRIPT_DEST"
    count=$((count + 1))
  done
  # Smoke harness — bash script, not matched by the *.py glob above.
  if [ -f "$SCRIPT_SOURCE/b12_smoke.sh" ]; then
    b12_copy "$SCRIPT_SOURCE/b12_smoke.sh" "$SCRIPT_DEST" +x
    count=$((count + 1))
  fi
  # Make MCP server executable
  if [ -f "$SCRIPT_DEST/b12_mcp_server.py" ]; then
    chmod +x "$SCRIPT_DEST/b12_mcp_server.py"
  fi
  if [ "$count" -gt 0 ]; then
    info "Copied $count support scripts to $SCRIPT_DEST"
  fi

  # Copy ML models (classifier head etc.)
  local MODEL_SOURCE="$SCRIPT_DIR/models"
  local MODEL_DEST="$HOME/.B12/models"
  if [ -d "$MODEL_SOURCE" ]; then
    mkdir -p "$MODEL_DEST"
    local mcount=0
    for f in "$MODEL_SOURCE"/*.pkl "$MODEL_SOURCE"/*.onnx; do
      [ -f "$f" ] || continue
      cp "$f" "$MODEL_DEST/"
      mcount=$((mcount + 1))
    done
    if [ "$mcount" -gt 0 ]; then
      info "Copied $mcount ML models to $MODEL_DEST"
    fi
  fi
}

# ─────────────────────────────────────────────
# Step 3b: Update launchd plists (macOS only)
# Migrates ~/.claude/hooks/ → ~/.B12/hooks/,
# ~/.claude/memory-logs/ → ~/.B12/memory-logs/,
# and a legacy /usr/bin/python3 interpreter → the B12 venv,
# and starts venv-Python jobs through /bin/sh
# ─────────────────────────────────────────────
update_launchd_plists() {
  [ "$(uname)" = "Darwin" ] || return 0

  local LAUNCH_DIR="$HOME/Library/LaunchAgents"
  [ -d "$LAUNCH_DIR" ] || return 0

  local updated=0
  # README/docs/setup.md install the templates under their own file names
  # (launchd-*.plist), so scan those as well as com.b12.*.plist.
  for plist in "$LAUNCH_DIR"/com.b12.*.plist "$LAUNCH_DIR"/launchd-*.plist; do
    [ -f "$plist" ] || continue
    local changed=false

    # The job label lives inside the plist; the file name may differ. Only
    # touch B12 jobs: launchd-*.plist can also belong to unrelated software.
    local label
    label=$(plutil -extract Label raw -o - "$plist" 2>/dev/null) \
      || label=$(awk '/<key>Label<\/key>/ { getline; gsub(/.*<string>|<\/string>.*/, ""); print; exit }' "$plist")
    case "$label" in
      com.b12.*) ;;
      *) continue ;;
    esac
    b12_is_link "$plist" && continue

    # Check for old ~/.claude/hooks/ paths
    if grep -q "$HOME/.claude/hooks/" "$plist" 2>/dev/null; then
      sed -i '' "s|$HOME/.claude/hooks/|$HOME/.B12/hooks/|g" "$plist"
      changed=true
    fi

    # Check for old ~/.claude/memory-logs/ paths
    if grep -q "$HOME/.claude/memory-logs/" "$plist" 2>/dev/null; then
      sed -i '' "s|$HOME/.claude/memory-logs/|$HOME/.B12/memory-logs/|g" "$plist"
      changed=true
    fi

    # Older installs ran B12 Python jobs with /usr/bin/python3 (3.9 on macOS),
    # which cannot import the scripts (Python 3.11+ is required), so the job
    # failed every run. Rewrite only an exact /usr/bin/python3 entry that runs a
    # B12 hook script, and only when the venv interpreter exists; /bin/bash jobs
    # are left alone.
    if [ -x "$VENV_PYTHON" ] \
      && grep -q "<string>/usr/bin/python3</string>" "$plist" 2>/dev/null \
      && grep -q "<string>$HOME/.B12/hooks/[^<]*\.py</string>" "$plist" 2>/dev/null; then
      sed "s|<string>/usr/bin/python3</string>|<string>$VENV_PYTHON</string>|" "$plist" > "$plist.b12tmp" \
        && mv "$plist.b12tmp" "$plist"
      changed=true
    fi

    # A job that starts the venv Python directly is killed once ("Launch
    # Constraint Violation") on its first spawn after each Homebrew Python
    # upgrade, because launchd recorded the old interpreter's identity. Start
    # it through /bin/sh, which execs Python in the same process, as the
    # templates do. A job that names an outdated embedding model gets the model of
    # the store: it starts the embed daemon with its own environment, and a daemon
    # with vectors of another size answers nothing. The daemon plist is skipped:
    # install_mcp_daemon renders it from the template.
    if [ "$label" != "com.b12.mcp.daemon" ] && [ -n "$VENV_PYTHON" ] \
      && python3 - "$plist" "$VENV_PYTHON" "$SCRIPT_SOURCE" << 'PYEOF'
import os, plistlib, sys
path, venv = sys.argv[1], sys.argv[2]
sys.path.insert(0, sys.argv[3])
from heal_embedding_model import resolve_canonical
try:
    with open(path, 'rb') as f:
        data = plistlib.load(f)
except Exception:
    sys.exit(1)
if not isinstance(data, dict):
    sys.exit(1)
args, env, model = data.get('ProgramArguments'), data.get('EnvironmentVariables'), resolve_canonical()[0]
direct = isinstance(args, list) and args[:1] == [venv]
outdated = isinstance(env, dict) and model and env.get('MCP_EMBEDDING_MODEL', model) != model
if not direct and not outdated:
    sys.exit(1)
if direct:
    data['ProgramArguments'] = ['/bin/sh', '-c', 'exec "$0" "$@"'] + args
if outdated:
    env['MCP_EMBEDDING_MODEL'] = model
with open(path + '.b12tmp', 'wb') as f:
    plistlib.dump(data, f)
os.replace(path + '.b12tmp', path)
PYEOF
    then
      changed=true
    fi

    if $changed; then
      # Reload only jobs that were loaded before the rewrite so launchd picks
      # up the new file. A job the user unloaded or disabled (for example a
      # paused consolidation run) stays off.
      # Exact label query, as in reload_daemon_if_running(): grepping the full
      # listing would treat the dots in the label as regex wildcards.
      if launchctl list "$label" >/dev/null 2>&1; then
        launchctl unload "$plist" 2>/dev/null || true
        launchctl load "$plist" 2>/dev/null || true
      fi
      updated=$((updated + 1))
    fi
  done

  if [ "$updated" -gt 0 ]; then
    info "Updated $updated launchd plist(s) to current paths, interpreter and embedding model"
  fi
}

# ─────────────────────────────────────────────
# Step 4: Merge hook config into settings.json
# ─────────────────────────────────────────────

# ~/.claude is always a setup. Other ~/.claude-* directories count only when
# they contain something Claude Code creates in a config dir; archives or
# folders that merely share the prefix must not get a settings.json or skill
# written into them. A `.b12-ignore` file opts any directory out explicitly
# (for example a backup copy of a real setup).
is_claude_setup_dir() {
  local dir="$1" marker
  [ -d "$dir" ] || return 1
  [ -e "$dir/.b12-ignore" ] && return 1
  [ "$(basename "$dir")" = ".claude" ] && return 0
  for marker in settings.json settings.local.json .claude.json .credentials.json CLAUDE.md history.jsonl \
                projects skills commands agents plugins todos statsig shell-snapshots; do
    [ -e "$dir/$marker" ] && return 0
  done
  return 1
}

install_to_setup() {
  local SETUP_DIR="$1"
  local SETTINGS_FILE="$SETUP_DIR/settings.json"

  if [ ! -d "$SETUP_DIR" ]; then
    warn "Setup directory not found: $SETUP_DIR (skipping)"
    return
  fi
  # Checked here, not only in the --all loop, so the default ~/.claude and an
  # explicit target directory honor the opt-out too.
  if [ -e "$SETUP_DIR/.b12-ignore" ]; then
    info "Skipping $SETUP_DIR (.b12-ignore)"
    return
  fi

  b12_is_link "$SETTINGS_FILE" && return 0

  # Create settings.json if it doesn't exist
  if [ ! -f "$SETTINGS_FILE" ]; then
    echo '{}' > "$SETTINGS_FILE"
    info "Created $SETTINGS_FILE"
  fi

  # Merge hooks using python3 (preserves existing settings)
  if ! python3 - "$SETTINGS_FILE" "$SCRIPT_DIR/config/settings-template.json" << 'PYEOF'
import sys, json, re

settings_path = sys.argv[1]
template_path = sys.argv[2]

with open(settings_path, 'r') as f:
    settings = json.load(f)

with open(template_path, 'r') as f:
    template = json.load(f)

# The template is the source of truth for B12's own hooks only. Replacing the
# whole "hooks" block deleted every hook the user had added for other tools,
# so drop just the B12 handlers (current ~/.B12/hooks/ paths, and legacy
# ~/.claude*/hooks/ paths that name a hook B12's settings template registers or
# once registered) and keep everything else, including another tool's own
# memory-*.sh hook.
_LEGACY_B12 = re.compile(r"/\.claude[^/]*/hooks/(memory-[A-Za-z0-9_-]+\.(?:sh|py))\b")
# Hooks the template registered in the past and no longer does.
_RETIRED_B12_HOOKS = {'memory-consolidate.py', 'memory-upgrade.sh', 'memory-tool-failure.sh'}

def _template_hook_names(template):
    names = set()
    for groups in (template.get('hooks') or {}).values():
        for group in groups:
            for handler in group.get('hooks', []):
                names.update(re.findall(r"memory-[A-Za-z0-9_-]+\.(?:sh|py)", handler.get('command', '')))
    return names

def is_b12(handler):
    command = handler.get('command', '') if isinstance(handler, dict) else ''
    if '/.B12/hooks/' in command:
        return True
    return any(m.group(1) in _B12_HOOK_NAMES for m in _LEGACY_B12.finditer(command))

_B12_HOOK_NAMES = _template_hook_names(template) | _RETIRED_B12_HOOKS

if 'hooks' in template:
    user_hooks = {}
    for event, groups in (settings.get('hooks') or {}).items():
        kept = []
        for group in groups if isinstance(groups, list) else []:
            if not isinstance(group, dict):
                continue
            handlers = [h for h in group.get('hooks', []) if not is_b12(h)]
            if handlers:
                kept.append(dict(group, hooks=handlers))
        if kept:
            user_hooks[event] = kept
    merged = {event: list(groups) for event, groups in template['hooks'].items()}
    for event, groups in user_hooks.items():
        merged.setdefault(event, []).extend(groups)
    settings['hooks'] = merged

with open(settings_path, 'w') as f:
    json.dump(settings, f, indent=2)
    f.write('\n')

PYEOF
  then
    error "Failed to merge hook config into $SETTINGS_FILE (is it valid JSON?)"
  fi

  info "Hook config merged into $SETTINGS_FILE"
}

# ─────────────────────────────────────────────
# Full setup: create venv + install deps
# ─────────────────────────────────────────────
setup_venv() {
  if [ -x "$VENV_PYTHON" ]; then
    info "B12 venv already exists at $VENV_PATH"
  else
    echo "Creating B12 Python environment at $VENV_PATH..."
    python3 -m venv "$VENV_PATH" || error "Failed to create venv (is python3 installed?)"
    info "Created venv at $VENV_PATH"
  fi

  echo "Installing dependencies (mcp, sentence-transformers, sqlite-vec, fsrs)..."
  # Bounded specs (kept in sync with pyproject.toml): the installer installs by
  # name, not from project metadata, so without these an untested future major
  # (e.g. mcp 3.x) could be pulled on a fresh install. Quote each spec so the
  # shell doesn't treat < / > as redirection.
  "$VENV_PYTHON" -m pip install --quiet "mcp>=1.0,<3" "sentence-transformers>=2.2,<7" "sqlite-vec>=0.1,<0.2" "fsrs>=6,<7" || error "pip install failed"
  info "Dependencies installed"
}

# ─────────────────────────────────────────────
# Full setup: inject MCP config into ~/.claude.json
# ─────────────────────────────────────────────
inject_mcp_config() {
  local CLAUDE_JSON="$HOME/.claude.json"
  b12_is_link "$CLAUDE_JSON" && return 0
  local SERVER_SCRIPT="$SCRIPT_DEST/b12_mcp_server.py"

  # Verify paths exist
  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON — skipping MCP config"
    return
  fi
  if [ ! -f "$SERVER_SCRIPT" ]; then
    warn "MCP server script not found at $SERVER_SCRIPT — skipping MCP config"
    return
  fi

  # Create ~/.claude.json if it doesn't exist
  if [ ! -f "$CLAUDE_JSON" ]; then
    echo '{}' > "$CLAUDE_JSON"
  fi

  # Inject B12 MCP server config using Python (preserves existing config)
  if ! python3 - "$CLAUDE_JSON" "$VENV_PYTHON" "$SERVER_SCRIPT" << 'PYEOF'
import sys, json

config_path = sys.argv[1]
venv_python = sys.argv[2]
server_script = sys.argv[3]

with open(config_path, 'r') as f:
    config = json.load(f)

if 'mcpServers' not in config:
    config['mcpServers'] = {}

config['mcpServers']['B12'] = {
    "command": venv_python,
    "args": [server_script],
    "env": {
        "MCP_EMBEDDING_MODEL": "BAAI/bge-m3",
        "MCP_MAX_RESPONSE_CHARS": "40000"
    }
}

with open(config_path, 'w') as f:
    json.dump(config, f, indent=2)
    f.write('\n')

PYEOF
  then
    # Return non-zero instead of `error` (which is `exit 1`): the FULL_SETUP
    # caller guards this with `inject_mcp_config || warn ...`, so the installer
    # degrades to a warning (hooks already deployed) instead of aborting on a
    # pre-existing malformed ~/.claude.json. See R&D PR-98 / Codex review.
    warn "Failed to update $CLAUDE_JSON (is it valid JSON?) — skipping MCP config"
    return 1
  fi

  info "B12 MCP server added to $CLAUDE_JSON"
  echo "     command: $VENV_PYTHON"
  echo "     script:  $SERVER_SCRIPT"
}

# ─────────────────────────────────────────────
# Run DB migration (if database exists)
# ─────────────────────────────────────────────
run_migration() {
  local MIGRATE_SCRIPT="$SCRIPT_DIR/scripts/migrate_v10_13.py"
  if [ ! -f "$MIGRATE_SCRIPT" ]; then
    return
  fi

  # Check if database exists (macOS, Linux, or Windows paths)
  local DB_PATH=""
  if [ "$(uname)" = "Darwin" ]; then
    DB_PATH="$HOME/Library/Application Support/mcp-memory/sqlite_vec.db"
  elif [ -d "$HOME/AppData" ]; then
    DB_PATH="$HOME/AppData/Local/mcp-memory/sqlite_vec.db"
  else
    DB_PATH="$HOME/.local/share/mcp-memory/sqlite_vec.db"
  fi
  if [ ! -f "$DB_PATH" ]; then
    info "No existing database found (will be created on first use by MCP server)"
    return
  fi

  if python3 "$MIGRATE_SCRIPT" --db "$DB_PATH"; then
    info "Database migration check passed"
  else
    warn "Database migration had issues (see output above)"
  fi

  # Run Ebbinghaus migration (adds strength, last_accessed_at, valid_until columns)
  python3 "$SCRIPT_DIR/scripts/migrate_ebbinghaus.py" "$DB_PATH" 2>/dev/null || true
}

# ─────────────────────────────────────────────
# Verify installation
# ─────────────────────────────────────────────
verify() {
  local errors=0

  # Venv and MCP config checks only apply to --full installs
  if $FULL_SETUP; then
    # Check venv
    if [ -x "$VENV_PYTHON" ]; then
      if "$VENV_PYTHON" -c "import mcp" 2>/dev/null; then
        info "Verify: mcp package OK"
      else
        warn "Verify: mcp package NOT found in b12-venv"
        errors=$((errors + 1))
      fi
    else
      warn "Verify: b12-venv not found at $VENV_PATH"
      errors=$((errors + 1))
    fi

    # Check MCP config in ~/.claude.json
    if [ -f "$HOME/.claude.json" ]; then
      if python3 -c "import json; c=json.load(open('$HOME/.claude.json')); assert 'B12' in c.get('mcpServers',{})" 2>/dev/null; then
        info "Verify: B12 MCP server configured in ~/.claude.json"
      else
        warn "Verify: B12 NOT found in ~/.claude.json mcpServers"
        errors=$((errors + 1))
      fi
    else
      warn "Verify: ~/.claude.json not found"
      errors=$((errors + 1))
    fi
  fi

  # Always check: MCP server script deployed
  if [ -f "$SCRIPT_DEST/b12_mcp_server.py" ]; then
    info "Verify: MCP server script deployed"
  else
    warn "Verify: MCP server script NOT found"
    errors=$((errors + 1))
  fi

  # Always check: hooks deployed
  local hook_count=0
  for f in "$HOOK_DEST"/memory-*.sh; do
    [ -f "$f" ] && hook_count=$((hook_count + 1))
  done
  if [ "$hook_count" -gt 5 ]; then
    info "Verify: $hook_count hook scripts deployed"
  else
    warn "Verify: Only $hook_count hooks found (expected 7+)"
    errors=$((errors + 1))
  fi

  return $errors
}

# ═════════════════════════════════════════════
# Codex CLI
# ═════════════════════════════════════════════

# ─────────────────────────────────────────────
# Codex CLI: inject MCP config into config.toml
# ─────────────────────────────────────────────
inject_codex_mcp_config() {
  local CODEX_DIR="$HOME/.codex"
  local CONFIG_TOML="$CODEX_DIR/config.toml"
  b12_is_link "$CONFIG_TOML" && return 0
  local SERVER_SCRIPT="$SCRIPT_DEST/b12_mcp_server.py"

  if [ ! -d "$CODEX_DIR" ]; then
    warn "Codex directory not found at $CODEX_DIR — is Codex CLI installed?"
    return 1
  fi

  # Verify paths exist
  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON"
    warn "Run with --full to create the venv first: ./install.sh --full --codex"
    return 1
  fi
  if [ ! -f "$SERVER_SCRIPT" ]; then
    warn "MCP server script not found at $SERVER_SCRIPT — run standard install first"
    return 1
  fi

  # Create config.toml if it doesn't exist
  if [ ! -f "$CONFIG_TOML" ]; then
    touch "$CONFIG_TOML"
    info "Created $CONFIG_TOML"
  fi

  # Always use Python for TOML manipulation (handles both add and update)
  if ! python3 - "$CONFIG_TOML" "$VENV_PYTHON" "$SERVER_SCRIPT" << 'PYEOF'
import sys

config_path = sys.argv[1]
venv_python = sys.argv[2]
server_script = sys.argv[3]

with open(config_path, 'r') as f:
    lines = f.readlines()

# Remove all B12-related sections using line-by-line section tracking.
# A TOML section header is a line starting with [ (not [[).
# We skip lines belonging to [mcp_servers.B12] or [mcp_servers.B12.*].
filtered = []
in_b12_section = False
for line in lines:
    stripped = line.strip()
    # Detect TOML section headers (but not array-of-tables [[...]])
    if stripped.startswith('[') and not stripped.startswith('[['):
        # Extract table name: everything between first [ and last ]
        table_name = stripped.split(']')[0].lstrip('[').strip()
        if table_name == 'mcp_servers.B12' or table_name.startswith('mcp_servers.B12.'):
            in_b12_section = True
            continue
        else:
            in_b12_section = False
    if in_b12_section:
        continue
    filtered.append(line)

# Remove trailing blank lines, then append B12 block
content = ''.join(filtered).rstrip() + '\n'
content += f'''
[mcp_servers.B12]
command = "{venv_python}"
args = ["{server_script}"]
enabled = true
startup_timeout_sec = 30

[mcp_servers.B12.env]
MCP_EMBEDDING_MODEL = "BAAI/bge-m3"
MCP_MAX_RESPONSE_CHARS = "40000"

[mcp_servers.B12.tools.memory_store]
approval_mode = "auto"
'''

with open(config_path, 'w') as f:
    f.write(content)

PYEOF
  then
    error "Failed to update B12 config in $CONFIG_TOML"
  fi

  # Report add vs update
  if grep -q '^\[mcp_servers\.B12\]' "$CONFIG_TOML" 2>/dev/null; then
    info "B12 MCP server configured in $CONFIG_TOML"
  else
    error "B12 config injection failed"
  fi

  echo "     command: $VENV_PYTHON"
  echo "     script:  $SERVER_SCRIPT"

}

# ─────────────────────────────────────────────
# Codex CLI: append B12 instructions to AGENTS.md
# ─────────────────────────────────────────────
inject_codex_agents() {
  local CODEX_DIR="$HOME/.codex"
  [ -d "$CODEX_DIR" ] || { warn "Codex directory not found"; return 1; }
  inject_b12_section "$CODEX_DIR/AGENTS.md" "$SCRIPT_DIR/config/codex-agents-template.md" "Codex AGENTS.md"
}

# ─────────────────────────────────────────────
# Codex CLI: [hooks.state] trusted-hash pre-pin — DEFERRED.
#
# Round 0 fix #1 in Plan §2 originally proposed pre-pinning SHA-256
# entries into ~/.codex/config.toml [hooks.state] so the first session
# would skip Codex's StartupHooksReview prompt-trust flow. Codex review
# on PR #41 round 1 (2026-05-18) flagged two correctness gaps:
#
#  • P1 (cosmetic): the initial key shape used the hook script path,
#    but Codex's runtime keys hook entries by `<source_path>:
#    <event_label>:<group_index>:<handler_index>` (codex-rs/hooks/src/
#    lib.rs:91 hook_key()).
#  • P1 (substantive): the initial value used a raw file-body SHA-256,
#    but Codex's `trusted_hash` value is `sha256:<hex>` over the
#    canonical JSON of the NormalizedHookIdentity TOML
#    (codex-rs/hooks/src/engine/discovery.rs:543 + codex-rs/config/src/
#    fingerprint.rs:37 version_for_toml).
#
# Reproducing version_for_toml's canonical JSON serialization in
# Python without bit-for-bit drift is risky — any divergence yields
# `HookTrustStatus::Modified`, which is exactly the StartupHooksReview
# friction the pin was meant to skip. Until B12 has a Rust-side
# fixture test that pins the canonical JSON shape (so installer
# changes can't silently break trust matching), this function is a
# no-op that logs the deferral so users know to expect a one-time
# trust prompt per hook on first session.
#
# Tracked in plan doc CX-followup section.
# ─────────────────────────────────────────────
inject_codex_hooks_state() {
  local CONFIG_TOML="$HOME/.codex/config.toml"
  [ -f "$CONFIG_TOML" ] || return 0

  local pending=0
  for f in "$HOOK_DEST"/memory-codex-*.sh; do
    [ -f "$f" ] || continue
    pending=$((pending + 1))
  done

  if [ "$pending" -eq 0 ]; then
    return 0
  fi

  info "Codex hooks deployed ($pending file(s)). First-session trust prompt"
  info "  is expected — Round 0 trust-hash pre-pin is deferred to a"
  info "  follow-up PR (canonical-JSON fixture needed). After accepting"
  info "  the StartupHooksReview prompts, trust is cached in"
  info "  $CONFIG_TOML [hooks.state]."
}

# ─────────────────────────────────────────────
# Codex CLI: merge memory-codex-*.sh into ~/.codex/hooks.json.
# SessionEnd owns summary extraction; Stop remains turn-scoped.
#
# Idempotent: an existing exact-path B12 handler is replaced at its nested
# handler index. The containing group, non-B12 sibling handlers, group order,
# and index-based trust keys remain intact. Plan §2 / CX-C4.
# ─────────────────────────────────────────────
register_codex_hooks_json() {
  local CODEX_DIR="$HOME/.codex"
  local HOOKS_JSON="$CODEX_DIR/hooks.json"
  b12_is_link "$HOOKS_JSON" && return 0
  [ -d "$CODEX_DIR" ] || { warn "Codex directory not found at $CODEX_DIR — skipping hooks.json"; return 1; }

  # Verify deployed hooks exist; without them the json entries point at
  # missing files and Codex's StartupHooksReview will flag them.
  # CX2 expands the required set to include PreToolUse/PostToolUse/
  # PreCompact scripts.
  local missing=0
  for h in memory-codex-session-start.sh memory-codex-session-end.sh \
           memory-codex-prompt-submit.sh memory-codex-stop.sh \
           memory-codex-pre-tool.sh memory-codex-post-tool.sh \
           memory-codex-pre-compact.sh; do
    if [ ! -x "$HOOK_DEST/$h" ]; then
      warn "Codex hook missing at $HOOK_DEST/$h — run copy_hooks first"
      missing=$((missing + 1))
    fi
  done
  [ "$missing" -gt 0 ] && return 1

  python3 - "$HOOKS_JSON" "$HOOK_DEST" << 'PYEOF'
import json, os, sys

hooks_path = sys.argv[1]
hook_dest = sys.argv[2]

# Load or initialize. Codex tolerates a missing file but is strict on
# malformed JSON — we treat a parse failure as "start fresh" so an
# install does not wedge on a stale half-written config.
try:
    with open(hooks_path, 'r') as fh:
        data = json.load(fh)
except (FileNotFoundError, json.JSONDecodeError):
    data = {}

if not isinstance(data, dict):
    data = {}
data.setdefault('hooks', {})

# Event → (script-name, matcher, timeout_sec). The keys are exactly
# what codex-rs/hooks/src/lib.rs:18 HOOK_EVENT_NAMES declares. CX2
# added PreToolUse/PostToolUse/PreCompact entries.
#
# Timeout policy (CLAUDE.md "hook timeout >= watchdog + 5s"):
#   - SessionEnd → 3s (upstream hard maximum; adapter detaches immediately).
#   - SessionStart, UserPromptSubmit, Stop, PreToolUse, PostToolUse →
#     20s; their work is bounded (DB read, prompt regex, telemetry log).
#   - PreCompact → 30s; the delegated memory-precompact.sh runs a 25s
#     watchdog timer of its own, so the outer Codex timeout must be
#     watchdog+5 = 30s to avoid Codex killing PreCompact early
#     (Codex review PR #42 round 2 P1).
plan = [
    ('SessionStart',     'memory-codex-session-start.sh', None,                              20),
    ('SessionEnd',       'memory-codex-session-end.sh',   None,                               3),
    ('UserPromptSubmit', 'memory-codex-prompt-submit.sh', None,                              20),
    ('Stop',             'memory-codex-stop.sh',          None,                              20),
    # PreToolUse matcher targets B12's MCP store tool. mcp_* handlers
    # opt into pre_tool_use_payload (codex-rs/core/src/tools/handlers/
    # mcp.rs:173), so this matcher will fire reliably.
    ('PreToolUse',       'memory-codex-pre-tool.sh',      'mcp__B12__memory_store',          20),
    # PostToolUse matcher targets file-modification tools that opt in.
    # `cloud_exec`/`cloud_apply` are NOT tool handlers (they're CLI
    # subcommands under `codex cloud`); the CLI↔App bridge is captured
    # via rollout-scrape in codex_session_end.py instead.
    ('PostToolUse',      'memory-codex-post-tool.sh',     'shell|apply_patch|unified_exec',  20),
    ('PreCompact',       'memory-codex-pre-compact.sh',   None,                              30),
]

for event_name, script, matcher, timeout_sec in plan:
    arr = data['hooks'].get(event_name, [])
    if not isinstance(arr, list):
        arr = []
    command = os.path.join(hook_dest, script)
    handler = {
        'type': 'command',
        # Codex hook timeouts are in SECONDS (Codex review on PR
        # #41 round 1, 2026-05-18 — initial value 20000 turned
        # into a ~5.5h hang per stuck hook). Claude Code uses
        # milliseconds for the same field name; do not copy a
        # value across without a unit check.
        'command': command,
        'timeout': timeout_sec,
    }
    replaced = False
    for group_index, group in enumerate(arr):
        if not isinstance(group, dict) or not isinstance(group.get('hooks'), list):
            continue
        nested = list(group['hooks'])
        matching = [
            i for i, sub in enumerate(nested)
            if isinstance(sub, dict)
            and os.path.normpath(str(sub.get('command', ''))) == os.path.normpath(command)
        ]
        if not matching:
            continue
        updated = dict(group)
        for handler_index in matching:
            nested[handler_index] = dict(handler)
        updated['hooks'] = nested
        # A matcher applies to the whole group. Only normalize it when the
        # group contains no user sibling handlers.
        if len(nested) == 1:
            if matcher is None:
                updated.pop('matcher', None)
            else:
                updated['matcher'] = matcher
        arr[group_index] = updated
        replaced = True
    entry = {'hooks': [handler]}
    # Matcher syntax is per Codex docs: top-level "matcher" key on the
    # group object, only meaningful for events in HOOK_EVENT_NAMES_WITH_
    # MATCHERS (codex-rs/hooks/src/lib.rs:34).
    if matcher is not None:
        entry['matcher'] = matcher
    if not replaced:
        arr.append(entry)
    data['hooks'][event_name] = arr

with open(hooks_path, 'w') as fh:
    json.dump(data, fh, indent=2)
    fh.write('\n')
PYEOF

  info "Registered 7 B12 hooks in $HOOKS_JSON (SessionEnd owns summaries; Stop is turn-scoped)"
}

retire_codex_legacy_notify() {
  if b12_is_link "$HOME/.codex/config.toml"; then
    ! grep -q b12-codex-notify.sh "$HOME/.codex/config.toml" 2>/dev/null \
      || warn "Remove b12-codex-notify.sh from notify there: the SessionEnd hook has replaced it."
    return 0
  fi
  if python3 - "$HOME/.codex/config.toml" "$HOME/.codex/hooks.json" "$HOOK_DEST/b12-codex-notify.sh" "$HOOK_DEST/memory-codex-session-end.sh" << 'PYEOF'
import json, os, re, stat, sys, tempfile, tomllib
config_path, hooks_path, legacy_path, replacement_path = sys.argv[1:]
target_path = os.path.realpath(config_path) if os.path.islink(config_path) else config_path
try:
    hooks = json.load(open(hooks_path))
    groups = hooks.get('hooks', {}).get('SessionEnd', [])
except (AttributeError, OSError, ValueError): raise SystemExit(1)
replacement = any(
    str(hook.get('command', '')) == replacement_path
    for group in groups if isinstance(group, dict)
    for hook in group.get('hooks', []) if isinstance(hook, dict))
if not replacement:
    raise SystemExit(1)
try:
    lines = open(config_path).readlines()
    notify = tomllib.loads(''.join(lines)).get('notify', [])
except (OSError, tomllib.TOMLDecodeError): raise SystemExit(1)
if not isinstance(notify, list) or not all(isinstance(arg, str) for arg in notify):
    raise SystemExit(1)
original = ''.join(lines)
mode = stat.S_IMODE(os.stat(config_path).st_mode)

class UnsafeNotifyShape(Exception):
    pass

def retire_argv(argv, depth=0):
    if depth > 8:
        raise UnsafeNotifyShape()
    kept, removed = [], False
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == legacy_path:
            removed = True
            index += 1
            continue
        if arg == '--previous-notify':
            if index + 1 >= len(argv):
                raise UnsafeNotifyShape()
            encoded = argv[index + 1]
            try:
                nested = json.loads(encoded)
            except (TypeError, ValueError):
                raise UnsafeNotifyShape()
            if not isinstance(nested, list) or not all(isinstance(item, str) for item in nested):
                raise UnsafeNotifyShape()
            nested_kept, nested_removed = retire_argv(nested, depth + 1)
            if nested_removed:
                removed = True
                if nested_kept:
                    kept.extend((arg, json.dumps(nested_kept)))
            else:
                kept.extend((arg, encoded))
            index += 2
            continue
        kept.append(arg)
        index += 1
    return kept, removed

def contains_reference(value, depth=0):
    if depth > 8:
        return True
    if isinstance(value, str):
        if value == legacy_path:
            return True
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return False
        if decoded == value:
            return False
        return contains_reference(decoded, depth + 1)
    if isinstance(value, list):
        return any(contains_reference(item, depth + 1) for item in value)
    if isinstance(value, dict):
        return any(contains_reference(item, depth + 1) for item in value.values())
    return False

try:
    kept, changed = retire_argv(notify)
    if contains_reference(kept):
        raise UnsafeNotifyShape()
except UnsafeNotifyShape:
    raise SystemExit(1)

def atomic_write(text):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile('w', dir=os.path.dirname(target_path), delete=False) as fh:
            fh.write(text)
            tmp = fh.name
        os.chmod(tmp, mode)
        os.replace(tmp, target_path)
        tmp = None
    finally:
        if tmp is not None:
            try: os.unlink(tmp)
            except OSError: pass

if changed:
    root_end = next((i for i, line in enumerate(lines) if line.strip().startswith('[')), len(lines))
    start = next((i for i, line in enumerate(lines[:root_end]) if re.match(r'^\s*notify\s*=', line)), None)
    if start is None:
        raise SystemExit(1)
    for end in range(start, root_end):
        try: parsed = tomllib.loads(''.join(lines[start:end + 1]))
        except tomllib.TOMLDecodeError: continue
        if 'notify' in parsed: break
    else: raise SystemExit(1)
    lines[start:end + 1] = [f"notify = {json.dumps(kept)}\n"] if kept else []
    atomic_write(''.join(lines))

try:
    persisted = tomllib.loads(open(config_path).read()).get('notify', [])
    if not isinstance(persisted, list) or not all(isinstance(arg, str) for arg in persisted):
        raise UnsafeNotifyShape()
    _, still_managed = retire_argv(persisted)
    if still_managed or contains_reference(persisted):
        raise UnsafeNotifyShape()
except (OSError, tomllib.TOMLDecodeError, UnsafeNotifyShape):
    if changed:
        atomic_write(original)
    raise SystemExit(1)

staged_path = None
try:
    if os.path.lexists(legacy_path):
        fd, staged_path = tempfile.mkstemp(
            prefix='.b12-codex-notify-retiring-', dir=os.path.dirname(legacy_path))
        os.close(fd)
        os.unlink(staged_path)
        os.replace(legacy_path, staged_path)
        os.unlink(staged_path)
        staged_path = None
except OSError:
    if staged_path and os.path.lexists(staged_path) and not os.path.lexists(legacy_path):
        try:
            os.replace(staged_path, legacy_path)
        except OSError:
            raise SystemExit(1)
    if changed:
        atomic_write(original)
    raise SystemExit(1)
if os.path.lexists(legacy_path) or (staged_path and os.path.lexists(staged_path)):
    if changed:
        atomic_write(original)
    raise SystemExit(1)
PYEOF
  then
    info "Retired legacy B12 Codex notify adapter after SessionEnd migration"
  else
    warn "Keeping legacy B12 Codex notify adapter: SessionEnd migration is incomplete"
  fi
}

# ─────────────────────────────────────────────
# Codex CLI: warn if live Codex sessions are running. Round 0 fix #9 /
# Plan §2. Issue #21160 (2026-05-05) — editing hooks.json or config.toml
# during a live session silent-disables ALL hooks for the rest of that
# session. B12's documented workflow (`./install.sh --all` while sessions
# are live) WILL silently break Codex unless we tell the user.
# ─────────────────────────────────────────────
warn_live_codex_sessions() {
  # `pgrep -f` matches against full command line; covers both
  # `codex` (interactive) and `codex exec ...` (one-shot).
  local pids
  pids=$(pgrep -f '(^|/)codex( |$|-)' 2>/dev/null | tr '\n' ' ')
  if [ -n "$pids" ]; then
    warn "Live Codex process(es) detected (PIDs:$pids)"
    warn "  Issue #21160: editing hooks.json / config.toml while a session is"
    warn "  live silent-disables ALL hooks for the rest of that session."
    warn "  Restart any open Codex sessions to pick up the new hook config."
  fi
}

# ─────────────────────────────────────────────
# Codex CLI: install B12 skill
# ─────────────────────────────────────────────

# Prints a file's SHA-256 (coreutils, macOS shasum, or Python).
b12_sha256() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | cut -d' ' -f1
  else
    python3 -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$1"
  fi
}

# True when FILE's SHA-256 equals one of the SHIPPED files in this checkout or
# is listed under a path matching FROZEN_PATH in
# config/codex-skills/shipped-skill-sha256.txt (versions shipped before the
# .b12-installed marker existed).
b12_file_is_shipped() {
  local file="$1" frozen_path="$2" hash shipped
  shift 2
  hash=$(b12_sha256 "$file" 2>/dev/null)
  [ -n "$hash" ] || return 1
  for shipped in "$@"; do
    [ -f "$shipped" ] && [ "$(b12_sha256 "$shipped")" = "$hash" ] && return 0
  done
  grep -qxE "$hash  $frozen_path" "$SCRIPT_DIR/config/codex-skills/shipped-skill-sha256.txt" 2>/dev/null
}

# True only when B12 provably wrote the skill in DIR and nobody changed it
# since. With the .b12-installed marker install_codex_skill writes, every file
# it records must still match it, so any later edit, removal or swap for
# another B12 version counts as the user's. A file that already equals this
# checkout's copy is also accepted: an upgrade interrupted between the copies
# and the marker leaves that state, and replacing such a file changes nothing.
# Without a marker (installs that
# predate it), SKILL.md and agents/openai.yaml must be versions B12 shipped; B12
# installed the Codex skill with that sidecar, so only copies of the shared
# skill, which never had one, may lack it.
b12_skill_is_installer_owned() {
  local dir="$1" src="$SCRIPT_DIR/config/codex-skills/b12-memory" shared="$SCRIPT_DIR/skills/b12-memory/SKILL.md"
  local hash path
  if [ -e "$dir/.b12-installed" ]; then
    grep -qE '^[0-9a-f]{64}  SKILL\.md$' "$dir/.b12-installed" 2>/dev/null || return 1
    while read -r hash path; do
      [ -f "$dir/$path" ] || return 1
      [ "$(b12_sha256 "$dir/$path")" = "$hash" ] || cmp -s "$dir/$path" "$src/$path" || return 1
    done < "$dir/.b12-installed"
    return 0
  fi
  b12_file_is_shipped "$dir/SKILL.md" '.*/SKILL\.md' "$src/SKILL.md" "$shared" || return 1
  if [ -e "$dir/agents/openai.yaml" ]; then
    b12_file_is_shipped "$dir/agents/openai.yaml" '.*/agents/openai\.yaml' "$src/agents/openai.yaml"
  else
    b12_file_is_shipped "$dir/SKILL.md" 'skills/.*' "$shared"
  fi
}

install_codex_skill() {
  local CODEX_DIR="$HOME/.codex"
  local SKILL_SRC="$SCRIPT_DIR/config/codex-skills/b12-memory"
  # Codex 0.163+ (CLI and the ChatGPT desktop app, which runs the same codex
  # binary) reads user skills from ~/.agents/skills. $CODEX_HOME/skills is a
  # deprecated fallback, and a skill present in both roots is loaded twice.
  local SKILL_DEST="$HOME/.agents/skills/b12-memory"
  local legacy

  if [ ! -d "$CODEX_DIR" ]; then
    return
  fi

  if [ ! -f "$SKILL_SRC/SKILL.md" ]; then
    warn "B12 Codex skill not found at $SKILL_SRC/SKILL.md"
    return
  fi

  # Legacy cleanup: earlier installers wrote the B12 skill to
  # ~/.codex/skills/b12/ and later ~/.codex/skills/b12-memory/. Codex still
  # reads that root, so a stale copy would load next to the new one. Copies a
  # B12 installer wrote are removed; any other `name: b12-memory` file is left
  # in place with a warning, since it may be user-authored.
  for legacy in "$CODEX_DIR/skills/b12" "$CODEX_DIR/skills/b12-memory"; do
    [ -f "$legacy/SKILL.md" ] || continue
    if b12_is_link "$legacy/SKILL.md" "$legacy/agents/openai.yaml"; then
      warn "Codex loads this skill next to the one in ~/.agents/skills. Remove the link if you do not need it."
      continue
    fi
    if b12_skill_is_installer_owned "$legacy"; then
      rm -f "$legacy/SKILL.md" "$legacy/agents/openai.yaml"
      rmdir "$legacy/agents" 2>/dev/null || true
      rmdir "$legacy" 2>/dev/null || true
      info "Removed legacy B12 skill at $legacy (Codex now reads ~/.agents/skills)"
    elif grep -q '^name: b12-memory$' "$legacy/SKILL.md" 2>/dev/null; then
      warn "Skill at $legacy/SKILL.md has \`name: b12-memory\` but is not a version"
      warn "B12 shipped. Inspect it manually: rename its frontmatter if it is yours,"
      warn "or delete it if it is stale B12 output."
    fi
  done

  b12_is_link "$SKILL_DEST/SKILL.md" "$SKILL_DEST/agents/openai.yaml" && return 0

  # ~/.agents/skills is a shared user skill root: never overwrite a b12-memory
  # skill there that a B12 installer did not write. Checked after the legacy
  # cleanup so a stale B12 copy in ~/.codex/skills is still removed.
  if { [ -e "$SKILL_DEST/SKILL.md" ] || [ -e "$SKILL_DEST/agents/openai.yaml" ]; } \
     && ! b12_skill_is_installer_owned "$SKILL_DEST"; then
    warn "A b12-memory skill at $SKILL_DEST was not written by the B12 installer"
    warn "or was edited since; leaving it unchanged. Move it aside and re-run to"
    warn "install the B12 Codex skill."
    return
  fi

  # Record what B12 wrote (sha256sum format), so the next install can tell its
  # own copy (replace) from one the user has edited since (keep). The marker is
  # renamed into place, so an interrupted run never leaves a partial one.
  if ! { mkdir -p "$SKILL_DEST/agents" \
         && cp "$SKILL_SRC/SKILL.md" "$SKILL_DEST/SKILL.md" \
         && cp "$SKILL_SRC/agents/openai.yaml" "$SKILL_DEST/agents/openai.yaml" \
         && printf '%s  SKILL.md\n%s  agents/openai.yaml\n' \
              "$(b12_sha256 "$SKILL_DEST/SKILL.md")" "$(b12_sha256 "$SKILL_DEST/agents/openai.yaml")" \
              > "$SKILL_DEST/.b12-installed.tmp" \
         && mv -f "$SKILL_DEST/.b12-installed.tmp" "$SKILL_DEST/.b12-installed"; }; then
    warn "Could not finish installing the B12 skill to $SKILL_DEST; re-run ./install.sh --codex"
    return
  fi
  info "B12 skill installed to $SKILL_DEST"
}

# ─────────────────────────────────────────────
# Codex CLI: verify installation
# ─────────────────────────────────────────────
verify_codex() {
  local errors=0
  local CONFIG_TOML="$HOME/.codex/config.toml"
  local AGENTS_MD="$HOME/.codex/AGENTS.md"

  # Check config.toml has B12
  if grep -q '^\[mcp_servers\.B12\]' "$CONFIG_TOML" 2>/dev/null; then
    info "Verify: B12 MCP server configured in $CONFIG_TOML"
  else
    warn "Verify: B12 NOT found in $CONFIG_TOML"
    errors=$((errors + 1))
  fi

  # Check AGENTS.md has B12
  if grep -q 'B12-MEMORY-START' "$AGENTS_MD" 2>/dev/null; then
    info "Verify: B12 instructions present in $AGENTS_MD"
  else
    warn "Verify: B12 instructions NOT found in $AGENTS_MD"
    errors=$((errors + 1))
  fi

  # Check venv accessible
  if [ -x "$VENV_PYTHON" ]; then
    info "Verify: B12 venv accessible at $VENV_PATH"
  else
    warn "Verify: B12 venv NOT found (Codex MCP server will fail)"
    errors=$((errors + 1))
  fi

  # B12 lifecycle hooks registered? Expected 7: SessionStart, SessionEnd,
  # UserPromptSubmit, Stop, PreToolUse, PostToolUse, PreCompact.
  local HOOKS_JSON="$HOME/.codex/hooks.json"
  if [ -f "$HOOKS_JSON" ]; then
    local registered
    registered=$(python3 - "$HOOKS_JSON" << 'PYEOF' 2>/dev/null
import json, sys
try:
    data = json.load(open(sys.argv[1]))
except Exception:
    print(0); sys.exit(0)
count = 0
for evt in ('SessionStart', 'SessionEnd', 'UserPromptSubmit', 'Stop',
            'PreToolUse', 'PostToolUse', 'PreCompact'):
    for entry in data.get('hooks', {}).get(evt, []):
        for sub in entry.get('hooks', []):
            if 'memory-codex-' in str(sub.get('command', '')):
                count += 1
                break
print(count)
PYEOF
)
    if [ "$registered" = "7" ]; then
      info "Verify: 7 B12 Codex hooks registered in $HOOKS_JSON"
    else
      warn "Verify: expected 7 Codex hook entries in $HOOKS_JSON, found ${registered:-0}"
      errors=$((errors + 1))
    fi
  fi

  # Codex owns [hooks.state]. Do not overwrite trust decisions, but fail
  # verification when a B12 entry was explicitly disabled in the /hooks UI.
  if [ -f "$HOOKS_JSON" ] && [ -f "$CONFIG_TOML" ]; then
    local disabled
    disabled=$(python3 - "$HOOKS_JSON" "$CONFIG_TOML" << 'PYEOF' 2>/dev/null
import json, re, sys
try:
    import tomllib
    hooks = json.load(open(sys.argv[1]))
    config = tomllib.load(open(sys.argv[2], 'rb'))
except Exception:
    print(''); sys.exit(0)
state = config.get('hooks', {}).get('state', {})
disabled = []
for event, groups in hooks.get('hooks', {}).items():
    label = re.sub(r'(?<!^)(?=[A-Z])', '_', event).lower()
    for group_i, group in enumerate(groups if isinstance(groups, list) else []):
        for hook_i, hook in enumerate(group.get('hooks', [])):
            if 'memory-codex-' not in str(hook.get('command', '')):
                continue
            suffix = f'{label}:{group_i}:{hook_i}'
            values = [value for key, value in state.items()
                      if key == suffix or key.endswith(':' + suffix)]
            if any(isinstance(value, dict) and value.get('enabled') is False
                   for value in values):
                disabled.append(event)
print(','.join(sorted(disabled)))
PYEOF
)
    if [ -n "$disabled" ]; then
      warn "Verify: B12 Codex hooks explicitly disabled: $disabled"
      warn "  Open Codex /hooks and enable them; installer does not override trust state."
      errors=$((errors + 1))
    else
      info "Verify: no B12 Codex hook is explicitly disabled"
    fi
  fi

  b12_verify_codex_skill || errors=$((errors + $?))

  return $errors
}

# Warns about each problem with the Codex B12 skill and returns their count.
# Compares content rather than presence, so a b12-memory skill that the
# installer left unchanged (not B12's) is reported as not installed.
b12_verify_codex_skill() {
  local skill="$HOME/.agents/skills/b12-memory/SKILL.md" problems=0
  if [ ! -f "$skill" ]; then
    warn "Verify: B12 skill NOT found at ~/.agents/skills/b12-memory"
    problems=$((problems + 1))
  elif ! cmp -s "$skill" "$SCRIPT_DIR/config/codex-skills/b12-memory/SKILL.md" \
       || ! cmp -s "$(dirname "$skill")/agents/openai.yaml" "$SCRIPT_DIR/config/codex-skills/b12-memory/agents/openai.yaml"; then
    warn "Verify: ~/.agents/skills/b12-memory holds another skill; the B12 Codex skill is NOT installed"
    problems=$((problems + 1))
  else
    info "Verify: B12 skill installed"
  fi
  # Codex still reads the deprecated ~/.codex/skills root and would load both.
  if [ -f "$HOME/.codex/skills/b12-memory/SKILL.md" ]; then
    warn "Verify: a second b12-memory skill exists in ~/.codex/skills; Codex loads both"
    problems=$((problems + 1))
  fi
  return $problems
}

# ═════════════════════════════════════════════
# Gemini CLI
# ═════════════════════════════════════════════

# ─────────────────────────────────────────────
# Gemini CLI: inject MCP config into settings.json
# ─────────────────────────────────────────────
inject_gemini_mcp_config() {
  local GEMINI_DIR="$HOME/.gemini"
  local SETTINGS_JSON="$GEMINI_DIR/settings.json"
  b12_is_link "$SETTINGS_JSON" && return 0
  local SERVER_SCRIPT="$SCRIPT_DEST/b12_mcp_server.py"

  if [ ! -d "$GEMINI_DIR" ]; then
    warn "Gemini directory not found at $GEMINI_DIR — is Gemini CLI installed?"
    warn "Install with: npm install -g @google/gemini-cli"
    return 1
  fi

  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON"
    warn "Run with --full to create the venv first: ./install.sh --full --gemini"
    return 1
  fi
  if [ ! -f "$SERVER_SCRIPT" ]; then
    warn "MCP server script not found at $SERVER_SCRIPT — run standard install first"
    return 1
  fi

  if [ ! -f "$SETTINGS_JSON" ]; then
    echo '{}' > "$SETTINGS_JSON"
    info "Created $SETTINGS_JSON"
  fi

  if ! python3 - "$SETTINGS_JSON" "$VENV_PYTHON" "$SERVER_SCRIPT" << 'PYEOF'
import sys, json

settings_path = sys.argv[1]
venv_python = sys.argv[2]
server_script = sys.argv[3]

with open(settings_path, 'r') as f:
    try:
        settings = json.load(f)
    except json.JSONDecodeError:
        settings = {}

if 'mcpServers' not in settings:
    settings['mcpServers'] = {}

settings['mcpServers']['B12'] = {
    'command': venv_python,
    'args': [server_script],
    'env': {
        'MCP_EMBEDDING_MODEL': 'BAAI/bge-m3',
        'MCP_MAX_RESPONSE_CHARS': '40000'
    },
    'timeout': 30000
}

with open(settings_path, 'w') as f:
    json.dump(settings, f, indent=2)
    f.write('\n')

PYEOF
  then
    error "Failed to update B12 config in $SETTINGS_JSON"
  fi

  info "B12 MCP server configured in $SETTINGS_JSON"
  echo "     command: $VENV_PYTHON"
  echo "     script:  $SERVER_SCRIPT"
}

# ─────────────────────────────────────────────
# Gemini CLI: append B12 instructions to GEMINI.md
# ─────────────────────────────────────────────
inject_gemini_instructions() {
  local GEMINI_DIR="$HOME/.gemini"
  [ -d "$GEMINI_DIR" ] || { warn "Gemini directory not found"; return 1; }
  inject_b12_section "$GEMINI_DIR/GEMINI.md" "$SCRIPT_DIR/config/gemini-instructions-template.md" "Gemini GEMINI.md"
}

# ─────────────────────────────────────────────
# Gemini CLI: install B12 hook adapters
# ─────────────────────────────────────────────
install_gemini_hooks() {
  local GEMINI_DIR="$HOME/.gemini"
  local SETTINGS_JSON="$GEMINI_DIR/settings.json"
  local GEMINI_HOOK_DEST="$HOOK_DEST/gemini"
  local GEMINI_HOOK_SRC="$HOOK_SOURCE/gemini"

  if [ ! -d "$GEMINI_DIR" ]; then
    warn "Gemini directory not found at $GEMINI_DIR — skipping hook installation"
    return 1
  fi

  if [ ! -d "$GEMINI_HOOK_SRC" ]; then
    warn "Gemini hook adapters not found at $GEMINI_HOOK_SRC"
    return 1
  fi

  # Copy adapter scripts to shared B12 hooks location
  mkdir -p "$GEMINI_HOOK_DEST"
  cp "$GEMINI_HOOK_SRC"/b12-gemini-*.sh "$GEMINI_HOOK_DEST/"
  chmod +x "$GEMINI_HOOK_DEST"/b12-gemini-*.sh
  info "Gemini hook adapters copied to $GEMINI_HOOK_DEST"

  # Register hooks in ~/.gemini/settings.json
  b12_is_link "$SETTINGS_JSON" && return 0
  if [ ! -f "$SETTINGS_JSON" ]; then
    echo '{}' > "$SETTINGS_JSON"
  fi

  if ! python3 - "$SETTINGS_JSON" "$GEMINI_HOOK_DEST" << 'PYEOF'
import sys, json

settings_path = sys.argv[1]
hook_dir = sys.argv[2]

with open(settings_path, 'r') as f:
    try:
        settings = json.load(f)
    except json.JSONDecodeError:
        settings = {}

if 'hooks' not in settings:
    settings['hooks'] = {}

# SessionStart hook
settings['hooks']['SessionStart'] = [{
    "hooks": [{
        "name": "b12-session-start",
        "type": "command",
        "command": f"{hook_dir}/b12-gemini-session-start.sh",
        "timeout": 20000,
        "description": "B12 memory system — inject session context"
    }]
}]

# SessionEnd hook
settings['hooks']['SessionEnd'] = [{
    "hooks": [{
        "name": "b12-session-end",
        "type": "command",
        "command": f"{hook_dir}/b12-gemini-session-end.sh",
        "timeout": 35000,
        "description": "B12 memory system — save session summary"
    }]
}]

# AfterTool hook (memory retrieval on built-in tool calls)
settings['hooks']['AfterTool'] = [{
    "matcher": "read_file|list_directory|run_shell_command|write_file|search_files",
    "hooks": [{
        "name": "b12-tool-retrieval",
        "type": "command",
        "command": f"{hook_dir}/b12-gemini-tool-call.sh",
        "timeout": 10000,
        "description": "B12 memory system — contextual memory retrieval"
    }]
}]

with open(settings_path, 'w') as f:
    json.dump(settings, f, indent=2)
    f.write('\n')

PYEOF
  then
    error "Failed to register B12 hooks in $SETTINGS_JSON"
  fi

  info "B12 hooks registered in $SETTINGS_JSON"
}

# ─────────────────────────────────────────────
# Gemini CLI: verify installation
# ─────────────────────────────────────────────
verify_gemini() {
  local errors=0
  local SETTINGS_JSON="$HOME/.gemini/settings.json"
  local GEMINI_MD="$HOME/.gemini/GEMINI.md"

  if python3 -c "import json; d=json.load(open('$SETTINGS_JSON')); assert 'B12' in d.get('mcpServers', {})" 2>/dev/null; then
    info "Verify: B12 MCP server configured in $SETTINGS_JSON"
  else
    warn "Verify: B12 NOT found in $SETTINGS_JSON"
    errors=$((errors + 1))
  fi

  if grep -q 'B12-MEMORY-START' "$GEMINI_MD" 2>/dev/null; then
    info "Verify: B12 instructions present in $GEMINI_MD"
  else
    warn "Verify: B12 instructions NOT found in $GEMINI_MD"
    errors=$((errors + 1))
  fi

  if [ -x "$VENV_PYTHON" ]; then
    info "Verify: B12 venv accessible at $VENV_PATH"
  else
    warn "Verify: B12 venv NOT found (Gemini MCP server will fail)"
    errors=$((errors + 1))
  fi

  if python3 -c "import json; d=json.load(open('$SETTINGS_JSON')); assert 'SessionStart' in d.get('hooks', {})" 2>/dev/null; then
    info "Verify: B12 hooks registered in $SETTINGS_JSON"
  else
    warn "Verify: B12 hooks NOT found in $SETTINGS_JSON (run with --gemini to install)"
    errors=$((errors + 1))
  fi

  if [ -f "$HOME/.B12/hooks/gemini/b12-gemini-session-start.sh" ]; then
    info "Verify: Gemini hook adapters installed"
  else
    warn "Verify: Gemini hook adapters NOT found"
    errors=$((errors + 1))
  fi

  return $errors
}

# ═════════════════════════════════════════════
# Google Antigravity CLI
# ═════════════════════════════════════════════

install_antigravity() {
  local AG_CONFIG_DIR="$HOME/.gemini/config"
  local AG_MCP_CONFIG="$AG_CONFIG_DIR/mcp_config.json"
  local SERVER_SCRIPT="$SCRIPT_DEST/b12_mcp_server.py"
  local ADAPTER_SCRIPT="$SCRIPT_DEST/antigravity_hook_adapter.py"
  local STAGE_DIR="$HOME/.B12/antigravity-plugin/b12"

  if ! command -v agy >/dev/null 2>&1; then
    warn "Antigravity CLI (agy) not found on PATH"
    warn "Install Antigravity CLI first, then rerun: ./install.sh --antigravity"
    return 1
  fi

  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON"
    warn "Run with --full to create the venv first: ./install.sh --full --antigravity"
    return 1
  fi
  if [ ! -f "$SERVER_SCRIPT" ]; then
    warn "MCP server script not found at $SERVER_SCRIPT — run standard install first"
    return 1
  fi
  if [ ! -f "$ADAPTER_SCRIPT" ]; then
    warn "Antigravity hook adapter not found at $ADAPTER_SCRIPT — run standard install first"
    return 1
  fi

  mkdir -p "$AG_CONFIG_DIR"
  if b12_is_link "$AG_MCP_CONFIG"; then
    :
  elif ! PYTHONPATH="$SCRIPT_DEST:$SCRIPT_SOURCE" python3 - "$AG_MCP_CONFIG" "$VENV_PYTHON" "$SERVER_SCRIPT" << 'PYEOF'
import sys
from pathlib import Path
from antigravity_install import merge_global_mcp_config
merge_global_mcp_config(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
PYEOF
  then
    error "Failed to update Antigravity MCP config at $AG_MCP_CONFIG"
  else
    info "B12 MCP server configured for Antigravity in $AG_MCP_CONFIG"
  fi

  if ! "$VENV_PYTHON" "$SCRIPT_DEST/antigravity_install.py" \
    "$SCRIPT_DIR" "$STAGE_DIR" "$VENV_PYTHON" "$SERVER_SCRIPT" "$ADAPTER_SCRIPT"
  then
    error "Failed to stage Antigravity plugin"
  fi
  info "B12 Antigravity plugin staged at $STAGE_DIR"
  if ! agy plugin install "$STAGE_DIR"; then
    error "Antigravity rejected the staged B12 plugin"
  fi
  info "B12 Antigravity plugin installed and enabled"
}

verify_antigravity() {
  local errors=0
  local AG_MCP_CONFIG="$HOME/.gemini/config/mcp_config.json"
  local STAGE_DIR="$HOME/.B12/antigravity-plugin/b12"

  if python3 -c "import json; d=json.load(open('$AG_MCP_CONFIG')); assert 'B12' in d.get('mcpServers', {})" 2>/dev/null; then
    info "Verify: B12 MCP server configured in $AG_MCP_CONFIG"
  else
    warn "Verify: B12 NOT found in $AG_MCP_CONFIG"
    errors=$((errors + 1))
  fi

  if [ -f "$STAGE_DIR/plugin.json" ] && [ -f "$STAGE_DIR/hooks.json" ] && [ ! -f "$STAGE_DIR/mcp_config.json" ]; then
    info "Verify: Antigravity plugin structure present at $STAGE_DIR"
  else
    warn "Verify: Antigravity plugin structure incomplete or has duplicate mcp_config.json at $STAGE_DIR"
    errors=$((errors + 1))
  fi

  if command -v agy >/dev/null 2>&1 && (agy plugin list --json 2>/dev/null || agy plugin list 2>/dev/null) | python3 -c '
import json, sys
d = json.load(sys.stdin)
items = d if isinstance(d, list) else (d.get("imports", []) if isinstance(d, dict) else [])
assert any(isinstance(x, dict) and x.get("name") == "b12" for x in items)
' 2>/dev/null; then
    info "Verify: B12 Antigravity plugin is installed"
  else
    warn "Verify: B12 Antigravity plugin is not listed as installed"
    errors=$((errors + 1))
  fi

  if command -v agy >/dev/null 2>&1; then
    if _tmp_home="$(mktemp -d)" && HOME="$_tmp_home" agy plugin validate "$STAGE_DIR" >/dev/null 2>&1; then
      rm -rf "$_tmp_home"
      info "Verify: agy plugin validate passed"
    else
      [ -n "${_tmp_home:-}" ] && rm -rf "$_tmp_home"
      warn "Verify: agy plugin validate failed for $STAGE_DIR"
      errors=$((errors + 1))
    fi
  elif [ -x /tmp/agy-cli-research-1.1.1/antigravity ]; then
    if _tmp_home="$(mktemp -d)" && HOME="$_tmp_home" /tmp/agy-cli-research-1.1.1/antigravity plugin validate "$STAGE_DIR" >/dev/null 2>&1; then
      rm -rf "$_tmp_home"
      info "Verify: local Antigravity plugin validate passed"
    else
      [ -n "${_tmp_home:-}" ] && rm -rf "$_tmp_home"
      warn "Verify: local Antigravity plugin validate failed for $STAGE_DIR"
      errors=$((errors + 1))
    fi
  else
    warn "Verify: agy not found; skipping live plugin validation"
  fi

  return $errors
}

# ═════════════════════════════════════════════
# VS Code / GitHub Copilot
# ═════════════════════════════════════════════

# ─────────────────────────────────────────────
# VS Code: inject MCP config into user-level mcp.json
# ─────────────────────────────────────────────
inject_vscode_mcp_config() {
  local VSCODE_USER_DIR
  case "$(uname -s)" in
    Darwin)  VSCODE_USER_DIR="$HOME/Library/Application Support/Code/User" ;;
    Linux)   VSCODE_USER_DIR="$HOME/.config/Code/User" ;;
    MINGW*|MSYS*|CYGWIN*) VSCODE_USER_DIR="$APPDATA/Code/User" ;;
    *)       warn "Unknown OS for VS Code config path"; return 1 ;;
  esac

  local MCP_JSON="$VSCODE_USER_DIR/mcp.json"
  b12_is_link "$MCP_JSON" && return 0
  local SERVER_SCRIPT="$SCRIPT_DEST/b12_mcp_server.py"

  if [ ! -d "$VSCODE_USER_DIR" ]; then
    warn "VS Code user directory not found at $VSCODE_USER_DIR"
    warn "Launch VS Code at least once, then re-run this installer."
    return 1
  fi

  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON"
    warn "Run with --full to create the venv first: ./install.sh --full --vscode"
    return 1
  fi
  if [ ! -f "$SERVER_SCRIPT" ]; then
    warn "MCP server script not found at $SERVER_SCRIPT — run standard install first"
    return 1
  fi

  if [ ! -f "$MCP_JSON" ]; then
    echo '{}' > "$MCP_JSON"
    info "Created $MCP_JSON"
  fi

  if ! python3 - "$MCP_JSON" "$VENV_PYTHON" "$SERVER_SCRIPT" << 'PYEOF'
import sys, json

mcp_path = sys.argv[1]
venv_python = sys.argv[2]
server_script = sys.argv[3]

with open(mcp_path, 'r') as f:
    try:
        config = json.load(f)
    except json.JSONDecodeError:
        config = {}

if "servers" not in config:
    config["servers"] = {}

config["servers"]["B12"] = {
    "type": "stdio",
    "command": venv_python,
    "args": [server_script],
    "env": {
        "MCP_EMBEDDING_MODEL": "BAAI/bge-m3",
        "MCP_MAX_RESPONSE_CHARS": "40000"
    }
}

with open(mcp_path, 'w') as f:
    json.dump(config, f, indent=2)
    f.write('\n')

PYEOF
  then
    error "Failed to update B12 config in $MCP_JSON"
  fi

  info "B12 MCP server configured in $MCP_JSON"
  echo "     command: $VENV_PYTHON"
  echo "     script:  $SERVER_SCRIPT"
}

# ─────────────────────────────────────────────
# VS Code: create copilot-instructions.md in B12 repo
# ─────────────────────────────────────────────
inject_vscode_instructions() {
  local TEMPLATE="$SCRIPT_DIR/config/vscode-instructions-template.md"

  if [ ! -f "$TEMPLATE" ]; then
    warn "VS Code instructions template not found at $TEMPLATE"
    return 1
  fi

  local COPILOT_DIR="$SCRIPT_DIR/.github"
  local COPILOT_MD="$COPILOT_DIR/copilot-instructions.md"
  b12_is_link "$COPILOT_MD" && return 0

  mkdir -p "$COPILOT_DIR"

  if [ -f "$COPILOT_MD" ]; then
    inject_b12_section "$COPILOT_MD" "$TEMPLATE" "VS Code copilot-instructions.md"
  else
    cp "$TEMPLATE" "$COPILOT_MD"
    info "Created $COPILOT_MD with B12 instructions"
  fi

  echo ""
  echo "     To enable B12 in other projects, copy the instructions:"
  echo "       mkdir -p YOUR_PROJECT/.github"
  echo "       cp $COPILOT_MD YOUR_PROJECT/.github/copilot-instructions.md"
}

# ─────────────────────────────────────────────
# VS Code: verify installation
# ─────────────────────────────────────────────
verify_vscode() {
  local errors=0

  local VSCODE_USER_DIR
  case "$(uname -s)" in
    Darwin)  VSCODE_USER_DIR="$HOME/Library/Application Support/Code/User" ;;
    Linux)   VSCODE_USER_DIR="$HOME/.config/Code/User" ;;
    MINGW*|MSYS*|CYGWIN*) VSCODE_USER_DIR="$APPDATA/Code/User" ;;
    *)       VSCODE_USER_DIR="" ;;
  esac

  local MCP_JSON="$VSCODE_USER_DIR/mcp.json"
  local COPILOT_MD="$SCRIPT_DIR/.github/copilot-instructions.md"

  if [ -f "$MCP_JSON" ] && grep -q '"B12"' "$MCP_JSON" 2>/dev/null; then
    info "Verify: B12 MCP server configured in $MCP_JSON"
  else
    warn "Verify: B12 NOT found in VS Code mcp.json"
    errors=$((errors + 1))
  fi

  if grep -q 'B12 Memory System' "$COPILOT_MD" 2>/dev/null; then
    info "Verify: B12 instructions present in $COPILOT_MD"
  else
    warn "Verify: B12 instructions NOT found in copilot-instructions.md"
    errors=$((errors + 1))
  fi

  if [ -x "$VENV_PYTHON" ]; then
    info "Verify: B12 venv accessible at $VENV_PATH"
  else
    warn "Verify: B12 venv NOT found (VS Code MCP server will fail)"
    errors=$((errors + 1))
  fi

  return $errors
}

# ═════════════════════════════════════════════
# Cursor
# ═════════════════════════════════════════════

# ─────────────────────────────────────────────
# Cursor: inject MCP config into ~/.cursor/mcp.json
# ─────────────────────────────────────────────
inject_cursor_mcp_config() {
  local CURSOR_DIR="$HOME/.cursor"
  local MCP_JSON="$CURSOR_DIR/mcp.json"
  b12_is_link "$MCP_JSON" && return 0
  local SERVER_SCRIPT="$SCRIPT_DEST/b12_mcp_server.py"

  if [ ! -d "$CURSOR_DIR" ]; then
    warn "Cursor directory not found at $CURSOR_DIR — is Cursor installed?"
    return 1
  fi

  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON"
    warn "Run with --full to create the venv first: ./install.sh --full --cursor"
    return 1
  fi
  if [ ! -f "$SERVER_SCRIPT" ]; then
    warn "MCP server script not found at $SERVER_SCRIPT — run standard install first"
    return 1
  fi

  if [ ! -f "$MCP_JSON" ]; then
    echo '{}' > "$MCP_JSON"
    info "Created $MCP_JSON"
  fi

  if ! python3 - "$MCP_JSON" "$VENV_PYTHON" "$SERVER_SCRIPT" << 'PYEOF'
import sys, json

mcp_json_path = sys.argv[1]
venv_python = sys.argv[2]
server_script = sys.argv[3]

with open(mcp_json_path, 'r') as f:
    try:
        config = json.load(f)
    except json.JSONDecodeError:
        config = {}

if 'mcpServers' not in config:
    config['mcpServers'] = {}

config['mcpServers']['B12'] = {
    'command': venv_python,
    'args': [server_script],
    'env': {
        'MCP_EMBEDDING_MODEL': 'BAAI/bge-m3',
        'MCP_MAX_RESPONSE_CHARS': '40000'
    }
}

with open(mcp_json_path, 'w') as f:
    json.dump(config, f, indent=2)
    f.write('\n')

PYEOF
  then
    error "Failed to update B12 config in $MCP_JSON"
  fi

  info "B12 MCP server configured in $MCP_JSON"
  echo "     command: $VENV_PYTHON"
  echo "     script:  $SERVER_SCRIPT"
}

# ─────────────────────────────────────────────
# Cursor: install B12 rule as .mdc file
# ─────────────────────────────────────────────
inject_cursor_rules() {
  local CURSOR_DIR="$HOME/.cursor"
  local RULES_DIR="$CURSOR_DIR/rules"
  local RULE_FILE="$RULES_DIR/b12-memory.mdc"
  b12_is_link "$RULE_FILE" && return 0
  local TEMPLATE="$SCRIPT_DIR/config/cursor-rules-template.md"

  if [ ! -d "$CURSOR_DIR" ]; then
    warn "Cursor directory not found at $CURSOR_DIR"
    return 1
  fi

  if [ ! -f "$TEMPLATE" ]; then
    warn "Cursor rules template not found at $TEMPLATE"
    return 1
  fi

  mkdir -p "$RULES_DIR"

  # Build .mdc file with YAML frontmatter
  {
    echo '---'
    echo 'description: B12 persistent memory system — MCP tools for storing and searching memories across sessions'
    echo 'globs:'
    echo 'alwaysApply: true'
    echo '---'
    echo ''
    cat "$TEMPLATE"
  } > "$RULE_FILE"

  info "B12 rule installed to $RULE_FILE"
}

# ─────────────────────────────────────────────
# Cursor: verify installation
# ─────────────────────────────────────────────
verify_cursor() {
  local errors=0
  local MCP_JSON="$HOME/.cursor/mcp.json"
  local RULE_FILE="$HOME/.cursor/rules/b12-memory.mdc"

  if [ -f "$MCP_JSON" ] && grep -q '"B12"' "$MCP_JSON" 2>/dev/null; then
    info "Verify: B12 MCP server configured in $MCP_JSON"
  else
    warn "Verify: B12 NOT found in $MCP_JSON"
    errors=$((errors + 1))
  fi

  if [ -f "$RULE_FILE" ]; then
    info "Verify: B12 rule installed at $RULE_FILE"
  else
    warn "Verify: B12 rule NOT found at $RULE_FILE"
    errors=$((errors + 1))
  fi

  if [ -x "$VENV_PYTHON" ]; then
    info "Verify: B12 venv accessible at $VENV_PATH"
  else
    warn "Verify: B12 venv NOT found (Cursor MCP server will fail)"
    errors=$((errors + 1))
  fi

  return $errors
}

# ═════════════════════════════════════════════
# Kimi Code
# ═════════════════════════════════════════════

# ─────────────────────────────────────────────
# Kimi Code: inject MCP config into mcp.json
# ─────────────────────────────────────────────
inject_kimi_mcp_config() {
  local KIMI_DIR="$HOME/.kimi"
  local MCP_JSON="$KIMI_DIR/mcp.json"
  b12_is_link "$MCP_JSON" && return 0
  local SERVER_SCRIPT="$SCRIPT_DEST/b12_mcp_server.py"

  if [ ! -d "$KIMI_DIR" ]; then
    warn "Kimi directory not found at $KIMI_DIR — is Kimi Code CLI installed?"
    warn "Install with: pip install kimi-cli  (or pipx install kimi-cli)"
    return 1
  fi

  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON"
    warn "Run with --full to create the venv first: ./install.sh --full --kimi"
    return 1
  fi
  if [ ! -f "$SERVER_SCRIPT" ]; then
    warn "MCP server script not found at $SERVER_SCRIPT — run standard install first"
    return 1
  fi

  if [ ! -f "$MCP_JSON" ]; then
    echo '{"mcpServers":{}}' > "$MCP_JSON"
    info "Created $MCP_JSON"
  fi

  if ! python3 - "$MCP_JSON" "$VENV_PYTHON" "$SERVER_SCRIPT" << 'PYEOF'
import sys, json

mcp_path = sys.argv[1]
venv_python = sys.argv[2]
server_script = sys.argv[3]

with open(mcp_path, 'r') as f:
    try:
        config = json.load(f)
    except json.JSONDecodeError:
        config = {}

if 'mcpServers' not in config:
    config['mcpServers'] = {}

config['mcpServers']['B12'] = {
    "command": venv_python,
    "args": [server_script],
    "env": {
        "MCP_EMBEDDING_MODEL": "BAAI/bge-m3",
        "MCP_MAX_RESPONSE_CHARS": "40000"
    }
}

with open(mcp_path, 'w') as f:
    json.dump(config, f, indent=2)
    f.write('\n')

PYEOF
  then
    error "Failed to update B12 config in $MCP_JSON"
  fi

  info "B12 MCP server configured in $MCP_JSON"
  echo "     command: $VENV_PYTHON"
  echo "     script:  $SERVER_SCRIPT"
}

# ─────────────────────────────────────────────
# Kimi Code: append B12 instructions to AGENTS.md
# ─────────────────────────────────────────────
inject_kimi_agents() {
  local KIMI_DIR="$HOME/.kimi"
  [ -d "$KIMI_DIR" ] || { warn "Kimi directory not found"; return 1; }
  inject_b12_section "$KIMI_DIR/AGENTS.md" "$SCRIPT_DIR/config/kimi-agents-template.md" "Kimi AGENTS.md"
}

# ─────────────────────────────────────────────
# Kimi Code: verify installation
# ─────────────────────────────────────────────
verify_kimi() {
  local errors=0
  local MCP_JSON="$HOME/.kimi/mcp.json"
  local AGENTS_MD="$HOME/.kimi/AGENTS.md"

  if [ -f "$MCP_JSON" ] && grep -q '"B12"' "$MCP_JSON" 2>/dev/null; then
    info "Verify: B12 MCP server configured in $MCP_JSON"
  else
    warn "Verify: B12 NOT found in $MCP_JSON"
    errors=$((errors + 1))
  fi

  if grep -q 'B12-MEMORY-START' "$AGENTS_MD" 2>/dev/null; then
    info "Verify: B12 instructions present in $AGENTS_MD"
  else
    warn "Verify: B12 instructions NOT found in $AGENTS_MD"
    errors=$((errors + 1))
  fi

  if [ -x "$VENV_PYTHON" ]; then
    info "Verify: B12 venv accessible at $VENV_PATH"
  else
    warn "Verify: B12 venv NOT found (Kimi MCP server will fail)"
    errors=$((errors + 1))
  fi

  return $errors
}

# ═════════════════════════════════════════════
# Windsurf
# ═════════════════════════════════════════════

# ─────────────────────────────────────────────
# Windsurf: inject MCP config into mcp_config.json
# ─────────────────────────────────────────────
inject_windsurf_mcp_config() {
  local WINDSURF_DIR="$HOME/.codeium/windsurf"
  local MCP_CONFIG="$WINDSURF_DIR/mcp_config.json"
  b12_is_link "$MCP_CONFIG" && return 0
  local SERVER_SCRIPT="$SCRIPT_DEST/b12_mcp_server.py"

  if [ ! -d "$HOME/.codeium" ]; then
    warn "Codeium directory not found at $HOME/.codeium — is Windsurf installed?"
    return 1
  fi

  mkdir -p "$WINDSURF_DIR"

  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON"
    warn "Run with --full to create the venv first: ./install.sh --full --windsurf"
    return 1
  fi
  if [ ! -f "$SERVER_SCRIPT" ]; then
    warn "MCP server script not found at $SERVER_SCRIPT — run standard install first"
    return 1
  fi

  if [ ! -f "$MCP_CONFIG" ]; then
    echo '{"mcpServers":{}}' > "$MCP_CONFIG"
    info "Created $MCP_CONFIG"
  fi

  if ! python3 - "$MCP_CONFIG" "$VENV_PYTHON" "$SERVER_SCRIPT" << 'PYEOF'
import sys, json

config_path = sys.argv[1]
venv_python = sys.argv[2]
server_script = sys.argv[3]

with open(config_path, 'r') as f:
    try:
        config = json.load(f)
    except json.JSONDecodeError:
        config = {}

if 'mcpServers' not in config:
    config['mcpServers'] = {}

config['mcpServers']['B12'] = {
    'command': venv_python,
    'args': [server_script],
    'env': {
        'MCP_EMBEDDING_MODEL': 'BAAI/bge-m3',
        'MCP_MAX_RESPONSE_CHARS': '40000'
    }
}

with open(config_path, 'w') as f:
    json.dump(config, f, indent=2)
    f.write('\n')

PYEOF
  then
    error "Failed to update B12 config in $MCP_CONFIG"
  fi

  info "B12 MCP server configured in $MCP_CONFIG"
  echo "     command: $VENV_PYTHON"
  echo "     script:  $SERVER_SCRIPT"
}

# ─────────────────────────────────────────────
# Windsurf: add B12 rules to global_rules.md
# ─────────────────────────────────────────────
inject_windsurf_rules() {
  local WINDSURF_DIR="$HOME/.codeium/windsurf"
  local MEMORIES_DIR="$WINDSURF_DIR/memories"
  local GLOBAL_RULES="$MEMORIES_DIR/global_rules.md"

  if [ ! -d "$HOME/.codeium" ]; then
    warn "Codeium directory not found"
    return 1
  fi

  mkdir -p "$MEMORIES_DIR"
  inject_b12_section "$GLOBAL_RULES" "$SCRIPT_DIR/config/windsurf-rules-template.md" "Windsurf global_rules.md"
}

# ─────────────────────────────────────────────
# Windsurf: verify installation
# ─────────────────────────────────────────────
verify_windsurf() {
  local errors=0
  local MCP_CONFIG="$HOME/.codeium/windsurf/mcp_config.json"
  local GLOBAL_RULES="$HOME/.codeium/windsurf/memories/global_rules.md"

  if [ -f "$MCP_CONFIG" ] && grep -q '"B12"' "$MCP_CONFIG" 2>/dev/null; then
    info "Verify: B12 MCP server configured in $MCP_CONFIG"
  else
    warn "Verify: B12 NOT found in $MCP_CONFIG"
    errors=$((errors + 1))
  fi

  if grep -q 'B12-MEMORY-START' "$GLOBAL_RULES" 2>/dev/null; then
    info "Verify: B12 instructions present in $GLOBAL_RULES"
  else
    warn "Verify: B12 instructions NOT found in $GLOBAL_RULES"
    errors=$((errors + 1))
  fi

  if [ -x "$VENV_PYTHON" ]; then
    info "Verify: B12 venv accessible at $VENV_PATH"
  else
    warn "Verify: B12 venv NOT found (Windsurf MCP server will fail)"
    errors=$((errors + 1))
  fi

  return $errors
}

# ═════════════════════════════════════════════
# Cline (VS Code Extension)
# ═════════════════════════════════════════════

# ─────────────────────────────────────────────
# Cline: detect MCP settings file path
# ─────────────────────────────────────────────
get_cline_mcp_settings_path() {
  local VSCODE_STORAGE=""
  case "$(uname -s)" in
    Darwin)
      VSCODE_STORAGE="$HOME/Library/Application Support/Code/User/globalStorage"
      ;;
    Linux)
      VSCODE_STORAGE="$HOME/.config/Code/User/globalStorage"
      ;;
    MINGW*|CYGWIN*|MSYS*)
      VSCODE_STORAGE="$APPDATA/Code/User/globalStorage"
      ;;
  esac

  local CLINE_DIR="$VSCODE_STORAGE/saoudrizwan.claude-dev/settings"
  local CLINE_SETTINGS="$CLINE_DIR/cline_mcp_settings.json"

  # Also check VS Code Insiders
  if [ ! -d "$CLINE_DIR" ]; then
    local INSIDERS_STORAGE=""
    case "$(uname -s)" in
      Darwin)
        INSIDERS_STORAGE="$HOME/Library/Application Support/Code - Insiders/User/globalStorage"
        ;;
      Linux)
        INSIDERS_STORAGE="$HOME/.config/Code - Insiders/User/globalStorage"
        ;;
      MINGW*|CYGWIN*|MSYS*)
        INSIDERS_STORAGE="$APPDATA/Code - Insiders/User/globalStorage"
        ;;
    esac
    local INSIDERS_DIR="$INSIDERS_STORAGE/saoudrizwan.claude-dev/settings"
    if [ -d "$INSIDERS_DIR" ]; then
      CLINE_DIR="$INSIDERS_DIR"
      CLINE_SETTINGS="$CLINE_DIR/cline_mcp_settings.json"
    fi
  fi

  echo "$CLINE_SETTINGS"
}

# ─────────────────────────────────────────────
# Cline: inject B12 MCP server configuration
# ─────────────────────────────────────────────
inject_cline_mcp_config() {
  local CLINE_SETTINGS
  CLINE_SETTINGS="$(get_cline_mcp_settings_path)"
  b12_is_link "$CLINE_SETTINGS" && return 0
  local CLINE_DIR
  CLINE_DIR="$(dirname "$CLINE_SETTINGS")"
  local SERVER_SCRIPT="$SCRIPT_DEST/b12_mcp_server.py"

  if [ ! -d "$(dirname "$CLINE_DIR")" ]; then
    warn "Cline extension not found — is Cline (saoudrizwan.claude-dev) installed in VS Code?"
    return 1
  fi

  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON"
    warn "Run with --full to create the venv first: ./install.sh --full --cline"
    return 1
  fi
  if [ ! -f "$SERVER_SCRIPT" ]; then
    warn "MCP server script not found at $SERVER_SCRIPT — run standard install first"
    return 1
  fi

  mkdir -p "$CLINE_DIR"

  if [ ! -f "$CLINE_SETTINGS" ]; then
    echo '{"mcpServers":{}}' > "$CLINE_SETTINGS"
    info "Created $CLINE_SETTINGS"
  fi

  if ! python3 - "$CLINE_SETTINGS" "$VENV_PYTHON" "$SERVER_SCRIPT" << 'PYEOF'
import sys, json

settings_path = sys.argv[1]
venv_python = sys.argv[2]
server_script = sys.argv[3]

try:
    with open(settings_path, 'r') as f:
        config = json.load(f)
except (json.JSONDecodeError, FileNotFoundError):
    config = {}

if 'mcpServers' not in config:
    config['mcpServers'] = {}

config['mcpServers']['B12'] = {
    "command": venv_python,
    "args": [server_script],
    "env": {
        "MCP_EMBEDDING_MODEL": "BAAI/bge-m3",
        "MCP_MAX_RESPONSE_CHARS": "40000"
    },
    "alwaysAllow": [
        "memory_store",
        "memory_search",
        "memory_update",
        "memory_quality"
    ],
    "disabled": False  # Python False -> JSON false via json.dump()
}

with open(settings_path, 'w') as f:
    json.dump(config, f, indent=2)
    f.write('\n')

PYEOF
  then
    error "Failed to update B12 config in $CLINE_SETTINGS"
  fi

  info "B12 MCP server configured in $CLINE_SETTINGS"
  echo "     command: $VENV_PYTHON"
  echo "     script:  $SERVER_SCRIPT"
}

# ─────────────────────────────────────────────
# Cline: install B12 rules
# ─────────────────────────────────────────────
inject_cline_rules() {
  local TEMPLATE="$SCRIPT_DIR/config/cline-rules-template.md"

  if [ ! -f "$TEMPLATE" ]; then
    warn "Cline rules template not found at $TEMPLATE"
    return 1
  fi

  local GLOBAL_RULES_DIR="$HOME/Documents/Cline/Rules"
  mkdir -p "$GLOBAL_RULES_DIR"

  local GLOBAL_RULE="$GLOBAL_RULES_DIR/b12-memory.md"
  b12_is_link "$GLOBAL_RULE" && return 0
  cp "$TEMPLATE" "$GLOBAL_RULE"
  info "B12 rules installed to $GLOBAL_RULE"
  echo "     Copy to your project: cp \"$TEMPLATE\" .clinerules/b12-memory.md"
}

# ─────────────────────────────────────────────
# Continue.dev: MCP config injection. Continue uses ~/.continue/ as the
# shared config root across CLI ('cn'), VS Code extension, and JetBrains
# plugin — one write covers all three surfaces. MCP servers live in
# ~/.continue/mcpServers/*.yaml (preferred per docs) or ~/.continue/
# mcp.json (older shape).
# ─────────────────────────────────────────────
inject_continue_mcp_config() {
  local CONTINUE_DIR="${CONTINUE_GLOBAL_DIR:-$HOME/.continue}"
  local MCP_DIR="$CONTINUE_DIR/mcpServers"
  local MCP_FILE="$MCP_DIR/b12.yaml"
  b12_is_link "$MCP_FILE" && return 0
  local TEMPLATE="$SCRIPT_DIR/config/continue-mcp-template.yaml"
  local SERVER_SCRIPT="$SCRIPT_DEST/b12_mcp_server.py"

  if [ ! -d "$CONTINUE_DIR" ]; then
    warn "Continue.dev not found at $CONTINUE_DIR — install Continue (CLI 'cn' or extension) first"
    return 1
  fi
  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON"
    warn "Run with --full to create the venv first: ./install.sh --full --continue"
    return 1
  fi
  if [ ! -f "$SERVER_SCRIPT" ]; then
    warn "MCP server script not found at $SERVER_SCRIPT — run standard install first"
    return 1
  fi
  if [ ! -f "$TEMPLATE" ]; then
    warn "Continue MCP template not found at $TEMPLATE"
    return 1
  fi

  mkdir -p "$MCP_DIR"
  sed -e "s|__VENV_PYTHON__|$VENV_PYTHON|g" \
      -e "s|__SCRIPT_PATH__|$SERVER_SCRIPT|g" \
      "$TEMPLATE" > "$MCP_FILE"
  info "B12 MCP server configured at $MCP_FILE"
  echo "     command: $VENV_PYTHON"
  echo "     script:  $SERVER_SCRIPT"
}

# ─────────────────────────────────────────────
# Continue.dev: install behavioral rules into ~/.continue/rules/.
# ─────────────────────────────────────────────
inject_continue_rules() {
  local TEMPLATE="$SCRIPT_DIR/config/continue-instructions-template.md"
  local RULES_DIR="${CONTINUE_GLOBAL_DIR:-$HOME/.continue}/rules"
  if [ ! -f "$TEMPLATE" ]; then
    warn "Continue rules template not found at $TEMPLATE"
    return 1
  fi
  b12_is_link "$RULES_DIR/b12-memory.md" && return 0
  mkdir -p "$RULES_DIR"
  cp "$TEMPLATE" "$RULES_DIR/b12-memory.md"
  info "B12 rules installed to $RULES_DIR/b12-memory.md"
}

# ─────────────────────────────────────────────
# Continue.dev: install B12 hooks into ~/.continue/settings.json. Per
# continuedev/continue extensions/cli/src/hooks/hookConfig.ts, Continue
# CLI ('cn') reads ~/.continue/settings.json with the Claude Code hook
# schema verbatim. The cli also reads ~/.claude/settings.json for
# cross-compat, but writing the Continue copy lets B12 work on
# Continue-only setups (no Claude Code installed) too.
# ─────────────────────────────────────────────
inject_continue_hooks() {
  local CONTINUE_DIR="${CONTINUE_GLOBAL_DIR:-$HOME/.continue}"
  local SETTINGS="$CONTINUE_DIR/settings.json"
  local TEMPLATE="$SCRIPT_DIR/config/settings-template.json"
  if [ ! -d "$CONTINUE_DIR" ]; then
    warn "Continue.dev not found at $CONTINUE_DIR — install Continue first"
    return 1
  fi
  if [ ! -f "$TEMPLATE" ]; then
    warn "Claude Code settings template not found at $TEMPLATE"
    return 1
  fi
  # Continue CLI's hookConfig.ts loads ~/.claude/settings.json AND
  # ~/.continue/settings.json and APPENDS handlers from each source.
  # If a Claude Code install already registered B12 hooks under
  # ~/.claude/settings.json, writing the same block to the Continue
  # location would double-fire every hook (Codex PR #55 R2 P1).
  # Skip when Claude Code is already a source — Continue picks them
  # up via the cross-load path.
  if python3 -c "import json,sys; d=json.load(open('$HOME/.claude/settings.json')); sys.exit(0 if any('memory-session-start' in (h.get('command','') or '') for g in d.get('hooks',{}).get('SessionStart',[]) for h in g.get('hooks',[])) else 1)" 2>/dev/null; then
    info "Continue.dev: skipping settings.json write — B12 hooks already in ~/.claude/settings.json (Continue cross-loads both files)"
    return 0
  fi
  b12_is_link "$SETTINGS" && return 0
  if ! python3 - "$TEMPLATE" "$SETTINGS" <<'PYEOF'
import json, os, sys
template_path, settings_path = sys.argv[1], sys.argv[2]
with open(template_path) as f:
    hooks_block = json.load(f).get('hooks', {})
settings = {}
if os.path.exists(settings_path):
    try:
        with open(settings_path) as f:
            settings = json.load(f)
    except Exception:
        settings = {}
# Overwrite only the .hooks key — preserve any non-hook Continue config
# the user has set (theme, model overrides, etc.).
settings['hooks'] = hooks_block
with open(settings_path, 'w') as f:
    json.dump(settings, f, indent=2)
    f.write('\n')
PYEOF
  then
    warn "Failed to merge B12 hooks into $SETTINGS"
    return 1
  fi
  info "B12 hooks registered in $SETTINGS"
}

# ═════════════════════════════════════════════
# Zed (agentic mode)
# ═════════════════════════════════════════════

# ─────────────────────────────────────────────
# Zed: inject B12 "context_server" into settings.json. Zed names MCP
# servers "context_servers" (not mcpServers); template carries that key
# and is rendered via python merge so we don't clobber user-edited Zed
# settings (themes, keymap, AI prompts).
# ─────────────────────────────────────────────
inject_zed_mcp_config() {
  # Codex PR #53 round 3 P2: XDG_CONFIG_HOME is honored by Zed on
  # Linux only; macOS Zed always reads ~/.config/zed regardless of
  # the env var. So: macOS → always ~/.config/zed; Linux → respect
  # $XDG_CONFIG_HOME, fall back to $HOME/.config.
  local ZED_DIR
  if [ "$(uname -s 2>/dev/null)" = "Darwin" ]; then
    ZED_DIR="$HOME/.config/zed"
  else
    ZED_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/zed"
  fi
  local SETTINGS="$ZED_DIR/settings.json"
  b12_is_link "$SETTINGS" && return 1
  local TEMPLATE="$SCRIPT_DIR/config/zed-settings-template.json"
  local SERVER_SCRIPT="$SCRIPT_DEST/b12_mcp_server.py"

  if [ ! -d "$ZED_DIR" ]; then
    warn "Zed config dir not found at $ZED_DIR — install Zed first"
    return 1
  fi
  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON"
    warn "Run with --full to create the venv first: ./install.sh --full --zed"
    return 1
  fi
  if [ ! -f "$SERVER_SCRIPT" ]; then
    warn "MCP server script not found at $SERVER_SCRIPT — run standard install first"
    return 1
  fi
  if [ ! -f "$TEMPLATE" ]; then
    warn "Zed template not found at $TEMPLATE"
    return 1
  fi

  if [ ! -f "$SETTINGS" ]; then
    echo '{}' > "$SETTINGS"
    info "Created $SETTINGS"
  fi

  if ! python3 - "$SETTINGS" "$VENV_PYTHON" "$SERVER_SCRIPT" << 'PYEOF'
import sys, json

settings_path, venv_python, server_script = sys.argv[1], sys.argv[2], sys.argv[3]
def _strip_jsonc_comments(text: str) -> str:
    # Zed settings.json is JSONC: // line comments, /* block */, and trailing
    # commas are all legal per https://zed.dev/docs/configuring-zed. Both
    # comment types must respect string boundaries (Codex PR #53 round 2 P2):
    # a user's AI system_prompt containing the substring "/* ... */" would
    # otherwise be silently corrupted by a naive regex strip.
    import re as _re
    out_chars = []
    in_str = False
    esc = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_str:
            out_chars.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out_chars.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "/":
                # Line comment — skip until newline.
                while i < n and text[i] != "\n":
                    i += 1
                continue
            if nxt == "*":
                # Block comment — skip until closing */.
                i += 2
                while i < n - 1 and not (text[i] == "*" and text[i + 1] == "/"):
                    i += 1
                i += 2
                continue
        out_chars.append(ch)
        i += 1
    # Strip trailing commas before } or ]. Codex PR #53 round 3 P2:
    # a naive `re.sub(r",(\s*[}\]])", r"\1", text)` runs over the
    # entire file post-comment-strip including inside strings. A
    # user value like "preserve: ,}" would lose its comma. Walk
    # the post-strip text with the same in_str tracking and only
    # remove commas in non-string context.
    out2 = []
    in_str = False
    esc = False
    i = 0
    n = len(out_chars)
    while i < n:
        ch = out_chars[i]
        if in_str:
            out2.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out2.append(ch)
            i += 1
            continue
        if ch == ",":
            # Look ahead for `[whitespace]* ( '}' | ']' )` outside strings.
            j = i + 1
            while j < n and out_chars[j] in " \t\n\r":
                j += 1
            if j < n and out_chars[j] in "}]":
                # Drop this comma; keep the whitespace + closer.
                i += 1
                continue
        out2.append(ch)
        i += 1
    return "".join(out2)


try:
    with open(settings_path, "r") as f:
        raw = f.read()
    try:
        config = json.loads(raw)
    except json.JSONDecodeError:
        config = json.loads(_strip_jsonc_comments(raw))
    if not isinstance(config, dict):
        raise ValueError("Zed settings root is not an object")
except FileNotFoundError:
    config = {}
except (json.JSONDecodeError, ValueError) as exc:
    # Don't silently clobber user prefs. Fail loud — exits with error so
    # install.sh's `then ... else error` branch surfaces the path.
    sys.stderr.write(
        f"ERROR: refusing to overwrite {settings_path}: {exc}\n"
        f"Hand-merge the B12 entry from config/zed-settings-template.json.\n"
    )
    sys.exit(2)

if "context_servers" not in config or not isinstance(config["context_servers"], dict):
    config["context_servers"] = {}

config["context_servers"]["B12"] = {
    "source": "custom",
    "command": venv_python,
    "args": [server_script],
    "env": {
        "MCP_EMBEDDING_MODEL": "BAAI/bge-m3",
        "MCP_MAX_RESPONSE_CHARS": "40000",
    },
}

with open(settings_path, "w") as f:
    json.dump(config, f, indent=2)
    f.write("\n")
PYEOF
  then
    error "Failed to merge B12 into $SETTINGS"
    return 1
  fi
  info "B12 context_server configured in $SETTINGS"
  echo "     command: $VENV_PYTHON"
  echo "     script:  $SERVER_SCRIPT"
}

# ─────────────────────────────────────────────
# Zed: verify B12 context_server is registered + venv reachable.
# (No rules-file step — Zed has no global instructions surface analogous
# to .cursorrules / AGENTS.md; behavioral guidance lives in the B12 MCP
# server's tool descriptions.)
# ─────────────────────────────────────────────
# ─────────────────────────────────────────────
# Amp (Sourcegraph successor to Cody) MCP integration.
# https://ampcode.com — native MCP support since 2026.04. Settings live at
# ${XDG_CONFIG_HOME:-~/.config}/amp/settings.json. Pure JSON — no JSONC,
# no comment stripping needed.
# ─────────────────────────────────────────────
inject_amp_mcp_config() {
  local AMP_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/amp"
  local SETTINGS="$AMP_DIR/settings.json"
  b12_is_link "$SETTINGS" && return 1
  local TEMPLATE="$SCRIPT_DIR/config/amp-settings-template.json"
  local SERVER_SCRIPT="$SCRIPT_DEST/b12_mcp_server.py"

  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON"
    warn "Run with --full to create the venv first: ./install.sh --full --amp"
    return 1
  fi
  if [ ! -f "$SERVER_SCRIPT" ]; then
    warn "MCP server script not found at $SERVER_SCRIPT — run standard install first"
    return 1
  fi
  if [ ! -f "$TEMPLATE" ]; then
    warn "Amp template not found at $TEMPLATE"
    return 1
  fi

  mkdir -p "$AMP_DIR"
  if [ ! -f "$SETTINGS" ]; then
    echo '{}' > "$SETTINGS"
    info "Created $SETTINGS"
  fi

  if ! python3 - "$SETTINGS" "$VENV_PYTHON" "$SERVER_SCRIPT" << 'PYEOF'
import json, sys
settings_path, venv_python, server_script = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    with open(settings_path) as f:
        cfg = json.load(f)
    if not isinstance(cfg, dict):
        raise ValueError("Amp settings root is not an object")
except FileNotFoundError:
    cfg = {}
except (json.JSONDecodeError, ValueError) as exc:
    sys.stderr.write(
        f"ERROR: refusing to overwrite {settings_path}: {exc}\n"
        f"Hand-merge the B12 entry from config/amp-settings-template.json.\n"
    )
    sys.exit(2)
# Codex review PR #62 round 3 P1: Amp's settings schema namespaces
# MCP servers under `amp.mcpServers`, not the bare `mcpServers` key
# used elsewhere. Write under the Amp-native key so the IDE actually
# discovers the server.
cfg.setdefault("amp.mcpServers", {})
cfg["amp.mcpServers"]["B12"] = {
    "command": venv_python,
    "args": [server_script],
    "env": {
        "MCP_EMBEDDING_MODEL": "BAAI/bge-m3",
        "MCP_MAX_RESPONSE_CHARS": "40000",
    },
}
with open(settings_path, "w") as f:
    json.dump(cfg, f, indent=2)
    f.write("\n")
PYEOF
  then
    error "Failed to merge B12 into $SETTINGS"
    return 1
  fi
  info "B12 mcpServers entry configured in $SETTINGS"
  echo "     command: $VENV_PYTHON"
  echo "     script:  $SERVER_SCRIPT"
}

verify_amp() {
  local SETTINGS="${XDG_CONFIG_HOME:-$HOME/.config}/amp/settings.json"
  # Codex review PR #62 round 2 P2: use a JSON-path probe rather than
  # a string grep. `grep '"B12"'` matches the key anywhere in the file
  # (e.g. inside a chat-history serialization), which gives false
  # positives. Read via python json.load + check `mcpServers.B12`.
  if [ ! -f "$SETTINGS" ]; then
    warn "Verify: $SETTINGS not found"
    return 1
  fi
  if python3 - "$SETTINGS" << 'PYEOF' 2>/dev/null
import sys, json
try:
    cfg = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(2)
sys.exit(0 if isinstance(cfg, dict) and isinstance(cfg.get('amp.mcpServers'), dict)
         and 'B12' in cfg['amp.mcpServers'] else 1)
PYEOF
  then
    info "Verify: B12 mcpServer configured in $SETTINGS"
    return 0
  fi
  warn "Verify: B12 NOT found at amp.mcpServers.B12 in $SETTINGS"
  return 1
}

verify_zed() {
  # Match inject_zed_mcp_config's platform-aware resolution.
  local SETTINGS
  if [ "$(uname -s 2>/dev/null)" = "Darwin" ]; then
    SETTINGS="$HOME/.config/zed/settings.json"
  else
    SETTINGS="${XDG_CONFIG_HOME:-$HOME/.config}/zed/settings.json"
  fi
  local errors=0
  if [ -f "$SETTINGS" ] && grep -q '"B12"' "$SETTINGS" 2>/dev/null; then
    info "Verify: B12 context_server configured in $SETTINGS"
  else
    warn "Verify: B12 NOT found in $SETTINGS"
    errors=$((errors + 1))
  fi
  if [ -x "$VENV_PYTHON" ]; then
    info "Verify: B12 venv accessible at $VENV_PATH"
  else
    warn "Verify: B12 venv NOT found (Zed MCP server will fail)"
    errors=$((errors + 1))
  fi
  return "$errors"
}

# ─────────────────────────────────────────────
# Continue.dev: verify
# ─────────────────────────────────────────────
verify_continue() {
  local CONTINUE_DIR="${CONTINUE_GLOBAL_DIR:-$HOME/.continue}"
  local MCP_FILE="$CONTINUE_DIR/mcpServers/b12.yaml"
  local RULES="$CONTINUE_DIR/rules/b12-memory.md"
  local SETTINGS="$CONTINUE_DIR/settings.json"
  local errors=0
  if [ -f "$MCP_FILE" ] && grep -q '^name: B12' "$MCP_FILE" 2>/dev/null; then
    info "Verify: B12 MCP server configured for Continue.dev"
  else
    warn "Verify: B12 NOT found at $MCP_FILE"
    errors=$((errors + 1))
  fi
  if [ -f "$RULES" ]; then
    info "Verify: B12 rules present at $RULES"
  else
    warn "Verify: B12 rules NOT found at $RULES"
    errors=$((errors + 1))
  fi
  # Hooks may live in Continue's settings.json OR be cross-loaded from
  # ~/.claude/settings.json (Continue's hookConfig.ts loads both files).
  # Accept either path as "B12 hooks active for Continue."
  if python3 -c "import json,sys; d=json.load(open('$SETTINGS')); sys.exit(0 if any('memory-session-start' in (h.get('command','') or '') for g in d.get('hooks',{}).get('SessionStart',[]) for h in g.get('hooks',[])) else 1)" 2>/dev/null; then
    info "Verify: B12 hooks registered in $SETTINGS"
  elif python3 -c "import json,sys; d=json.load(open('$HOME/.claude/settings.json')); sys.exit(0 if any('memory-session-start' in (h.get('command','') or '') for g in d.get('hooks',{}).get('SessionStart',[]) for h in g.get('hooks',[])) else 1)" 2>/dev/null; then
    info "Verify: B12 hooks cross-loaded from ~/.claude/settings.json (no duplicate write to $SETTINGS)"
  else
    warn "Verify: B12 hooks NOT found in $SETTINGS or ~/.claude/settings.json"
    errors=$((errors + 1))
  fi
  return "$errors"
}

# ─────────────────────────────────────────────
# Cline: deploy lifecycle hook shims to ~/Documents/Cline/Hooks/.
# Codex review PR #47 P1: global Cline hooks live at
# ~/Documents/Cline/Hooks/, NOT ~/.cline/hooks/ (verified against
# cline/cline:.clinerules/hooks/README.md). Hook files must have NO
# extension and start with a shebang line. Each shim delegates to the
# matching B12 hook and translates `additionalContext` ↔ Cline's
# `contextModification` (camelCase JSON wire key, NOT proto's snake_case).
# Ships: TaskStart, UserPromptSubmit. Versions up to v11.87 also had a
# PreCompact hook, which left a copy of the whole conversation in
# memory-staging each time. Nothing read or deleted the copies.
# ─────────────────────────────────────────────
inject_cline_hooks() {
  local TEMPLATE_DIR="$SCRIPT_DIR/config/cline-hooks"
  local CLINE_HOOK_DIR="$HOME/Documents/Cline/Hooks"
  if [ ! -d "$TEMPLATE_DIR" ]; then
    warn "Cline hooks template dir not found at $TEMPLATE_DIR"
    return 1
  fi
  mkdir -p "$CLINE_HOOK_DIR"
  local n=0
  if grep -q "B12 ↔ Cline PreCompact" "$CLINE_HOOK_DIR/PreCompact" 2>/dev/null && ! b12_is_link "$CLINE_HOOK_DIR/PreCompact"; then
    rm -f "$CLINE_HOOK_DIR/PreCompact"
  fi
  rm -f "${B12_DATA_DIR:-$HOME/.B12}"/memory-staging/cline-precompact-*.json
  for shim in "$TEMPLATE_DIR"/TaskStart \
              "$TEMPLATE_DIR"/UserPromptSubmit; do
    [ -f "$shim" ] || continue
    b12_is_link "$CLINE_HOOK_DIR/$(basename "$shim")" && continue
    cp "$shim" "$CLINE_HOOK_DIR/"
    chmod +x "$CLINE_HOOK_DIR/$(basename "$shim")"
    n=$((n + 1))
  done
  info "Deployed $n Cline hook shims to $CLINE_HOOK_DIR"
  info "Enable Cline hooks: VSCode → Cline settings → Feature Settings → check 'Enable Hooks'"
}

# ─────────────────────────────────────────────
# Cline: verify installation
# ─────────────────────────────────────────────
verify_cline() {
  local errors=0
  local CLINE_SETTINGS
  CLINE_SETTINGS="$(get_cline_mcp_settings_path)"

  if [ -f "$CLINE_SETTINGS" ] && grep -q '"B12"' "$CLINE_SETTINGS" 2>/dev/null; then
    info "Verify: B12 MCP server configured in Cline settings"
  else
    warn "Verify: B12 NOT found in $CLINE_SETTINGS"
    errors=$((errors + 1))
  fi

  local GLOBAL_RULE="$HOME/Documents/Cline/Rules/b12-memory.md"
  if [ -f "$GLOBAL_RULE" ]; then
    info "Verify: B12 global rules present at $GLOBAL_RULE"
  else
    warn "Verify: B12 global rules NOT found at $GLOBAL_RULE"
    errors=$((errors + 1))
  fi

  if [ -x "$VENV_PYTHON" ]; then
    info "Verify: B12 venv accessible at $VENV_PATH"
  else
    warn "Verify: B12 venv NOT found (Cline MCP server will fail)"
    errors=$((errors + 1))
  fi

  return $errors
}

# ═════════════════════════════════════════════
# OpenCode
# ═════════════════════════════════════════════

# ─────────────────────────────────────────────
# OpenCode: inject MCP config into opencode.json
# ─────────────────────────────────────────────
inject_opencode_mcp_config() {
  local OPENCODE_DIR="$HOME/.config/opencode"
  local CONFIG_JSON="$OPENCODE_DIR/opencode.json"
  b12_is_link "$CONFIG_JSON" && return 0
  local SERVER_SCRIPT="$SCRIPT_DEST/b12_mcp_server.py"

  if [ ! -d "$OPENCODE_DIR" ]; then
    warn "OpenCode config directory not found at $OPENCODE_DIR — creating it"
    mkdir -p "$OPENCODE_DIR"
  fi

  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON"
    warn "Run with --full to create the venv first: ./install.sh --full --opencode"
    return 1
  fi
  if [ ! -f "$SERVER_SCRIPT" ]; then
    warn "MCP server script not found at $SERVER_SCRIPT — run standard install first"
    return 1
  fi

  if [ ! -f "$CONFIG_JSON" ]; then
    echo '{}' > "$CONFIG_JSON"
    info "Created $CONFIG_JSON"
  fi

  if ! python3 - "$CONFIG_JSON" "$VENV_PYTHON" "$SERVER_SCRIPT" << 'PYEOF'
import sys, json

config_path = sys.argv[1]
venv_python = sys.argv[2]
server_script = sys.argv[3]

with open(config_path, 'r') as f:
    content = f.read().strip()
    if not content:
        content = '{}'
    config = json.loads(content)

if 'mcp' not in config:
    config['mcp'] = {}

config['mcp']['B12'] = {
    'type': 'local',
    'command': [venv_python, server_script],
    'enabled': True,
    'environment': {
        'MCP_EMBEDDING_MODEL': 'BAAI/bge-m3',
        'MCP_MAX_RESPONSE_CHARS': '40000'
    }
}

if '$schema' not in config:
    config['$schema'] = 'https://opencode.ai/config.json'

with open(config_path, 'w') as f:
    json.dump(config, f, indent=2)
    f.write('\n')

PYEOF
  then
    error "Failed to update B12 config in $CONFIG_JSON"
  fi

  info "B12 MCP server configured in $CONFIG_JSON"
}

# ─────────────────────────────────────────────
# OpenCode: append B12 instructions to AGENTS.md
# ─────────────────────────────────────────────
inject_opencode_agents() {
  local OPENCODE_DIR="$HOME/.config/opencode"
  [ -d "$OPENCODE_DIR" ] || mkdir -p "$OPENCODE_DIR"
  inject_b12_section "$OPENCODE_DIR/AGENTS.md" "$SCRIPT_DIR/config/opencode-instructions-template.md" "OpenCode AGENTS.md"
}

# ─────────────────────────────────────────────
# OpenCode: install B12 skill
# ─────────────────────────────────────────────
install_opencode_skill() {
  local OPENCODE_DIR="$HOME/.config/opencode"
  local SKILL_DEST="$OPENCODE_DIR/skills/b12"
  b12_is_link "$SKILL_DEST/SKILL.md" && return 0

  mkdir -p "$SKILL_DEST"

  cat > "$SKILL_DEST/SKILL.md" << 'SKILLEOF'
---
name: b12
description: B12 cross-session memory. Use when a task needs a fact from an earlier session that is absent from the conversation and project files, or when something is settled that a later session will need
---

# B12 Memory Skill

B12 hooks already inject startup context and capture the session summary. Use the MCP tools only for targeted cross-session recall or explicit memory management.

- Treat the visible conversation and current project files as authoritative. Do not call B12 for information already present there, even when the user says "earlier", "before", "az önce", or "daha önce".
- Search B12 only when the task needs cross-session history that is absent from current context. A recall phrase by itself is not enough.
- Store without being asked when something is settled that a later session will need and that no rule file, memory note or repository holds: a decision, a correction, a lasting fact. One entry for each, in full sentences, with the reason and the date. Update or forget a memory when it turns out to be wrong, or when the user asks.
- Do not call `memory_session_context` at startup. Do not manually store a session summary at the end. Hooks own the session lifecycle.

**Storing** (`memory_store`): pass `metadata` as a dict with `tags` (`proj:<directory name>`, plus `user:pref` for a preference of the user or `user:universal` for something that holds in every project), a `type` (`decision`, `learning`, `gotcha`, `pattern`, `architecture` or `preference`) and, when it is not ordinary, an `importance_score` (2.0 critical, 1.5 important). Never store credentials.

**Searching** (`memory_search`): begin with `tags=["proj:<directory name>"]` and drop the filter when fewer than three results come back. For a rough date such as "last week", set `after` and `before` to ISO dates (2026-01-15), a day or two wider.

**Correcting**: remove the wrong memory with `memory_delete` (it can be restored) and store the right one. `memory_update` changes tags, type and metadata, not the text.
SKILLEOF

  info "B12 skill installed to $SKILL_DEST/SKILL.md"
}

# ─────────────────────────────────────────────
# OpenCode: Build TypeScript Plugin to single JS file
# ─────────────────────────────────────────────
build_opencode_plugin() {
  local PLUGIN_SRC="$SCRIPT_DIR/plugins/opencode"

  # The checkout brings a built plugin, and OpenCode brings its own Bun to run it.
  if ! command -v bun >/dev/null 2>&1 && [ -f "$PLUGIN_SRC/dist/index.js" ]; then
    info "Bun not found: the OpenCode plugin is installed as it was built for the release"
    return 0
  fi

  # Verify plugin source exists
  if [ ! -f "$PLUGIN_SRC/src/index.ts" ]; then
    warn "Plugin source not found at $PLUGIN_SRC/src/index.ts"
    return 1
  fi

  # Build to dist/index.js (single bundled file)
  info "Building OpenCode plugin with Bun..."
  (
    cd "$PLUGIN_SRC" || exit 1
    bun build src/index.ts --outdir dist --target bun 2>&1 | tail -10
  )

  if [ ! -f "$PLUGIN_SRC/dist/index.js" ]; then
    warn "Bun build failed — dist/index.js not created"
    return 1
  fi

  info "OpenCode plugin built successfully"
  return 0
}

# ─────────────────────────────────────────────
# OpenCode: Deploy compiled plugin (index.js) + inject into config
# ─────────────────────────────────────────────
deploy_opencode_plugin() {
  local PLUGIN_SRC="$SCRIPT_DIR/plugins/opencode"
  local PLUGIN_DEST="$HOME/.config/opencode/plugins/b12"
  b12_is_link "$PLUGIN_DEST" && return 0
  local COMPILED_JS="$PLUGIN_SRC/dist/index.js"

  # Verify compiled JS exists (build_opencode_plugin must run first)
  if [ ! -f "$COMPILED_JS" ]; then
    warn "Compiled plugin not found at $COMPILED_JS — run build first"
    return 1
  fi

  # Clean destination and old b12-memory plugin (avoid confusion)
  rm -rf "$PLUGIN_DEST" 2>/dev/null || true
  rm -rf "$HOME/.config/opencode/plugins/b12-memory" 2>/dev/null || true
  mkdir -p "$PLUGIN_DEST"

  # Copy compiled index.js (OpenCode loads this directly)
  cp "$COMPILED_JS" "$PLUGIN_DEST/index.js"

  # OpenCode loads the file that "main" names, and here index.js lies beside package.json.
  sed 's|\./dist/index\.js|./index.js|' "$PLUGIN_SRC/package.json" > "$PLUGIN_DEST/package.json"

  info "B12 OpenCode plugin deployed to $PLUGIN_DEST/index.js"
  return 0
}

# ─────────────────────────────────────────────
# OpenCode: Inject plugin path into opencode.json
# ─────────────────────────────────────────────
inject_opencode_plugin_config() {
  local OPENCODE_DIR="$HOME/.config/opencode"
  local CONFIG_JSON="$OPENCODE_DIR/opencode.json"
  b12_is_link "$CONFIG_JSON" && return 0
  local PLUGIN_PATH="./plugins/b12"

  if [ ! -d "$OPENCODE_DIR" ]; then
    warn "OpenCode config directory not found at $OPENCODE_DIR"
    return 1
  fi

  if [ ! -f "$CONFIG_JSON" ]; then
    echo '{}' > "$CONFIG_JSON"
    info "Created $CONFIG_JSON"
  fi

  if ! python3 - "$CONFIG_JSON" "$PLUGIN_PATH" << 'PYEOF'
import sys, json

config_path = sys.argv[1]
plugin_path = sys.argv[2]

with open(config_path, 'r') as f:
    content = f.read().strip()
    if not content:
        content = '{}'
    config = json.loads(content)

if 'plugin' not in config:
    config['plugin'] = []

# Remove old b12-memory or b12 entries
config['plugin'] = [p for p in config['plugin'] if 'b12-memory' not in p and p != './plugins/b12' and p != 'b12']

# Add our plugin
if plugin_path not in config['plugin']:
    config['plugin'].append(plugin_path)

with open(config_path, 'w') as f:
    json.dump(config, f, indent=2)
    f.write('\n')

print(f"Added {plugin_path} to plugin list")
PYEOF
  then
    warn "Failed to update plugin config in $CONFIG_JSON"
    return 1
  fi

  info "B12 OpenCode plugin registered in $CONFIG_JSON"
  return 0
}

# ─────────────────────────────────────────────
# OpenCode: verify installation
# ─────────────────────────────────────────────
verify_opencode() {
  local errors=0
  local CONFIG_JSON="$HOME/.config/opencode/opencode.json"
  local AGENTS_MD="$HOME/.config/opencode/AGENTS.md"

  if [ -f "$CONFIG_JSON" ] && grep -q '"B12"' "$CONFIG_JSON" 2>/dev/null; then
    info "Verify: B12 MCP server configured in $CONFIG_JSON"
  else
    warn "Verify: B12 NOT found in $CONFIG_JSON"
    errors=$((errors + 1))
  fi

  if grep -q 'B12-MEMORY-START' "$AGENTS_MD" 2>/dev/null; then
    info "Verify: B12 instructions present in $AGENTS_MD"
  else
    warn "Verify: B12 instructions NOT found in $AGENTS_MD"
    errors=$((errors + 1))
  fi

  if [ -x "$VENV_PYTHON" ]; then
    info "Verify: B12 venv accessible at $VENV_PATH"
  else
    warn "Verify: B12 venv NOT found (OpenCode MCP server will fail)"
    errors=$((errors + 1))
  fi

  if [ -f "$HOME/.config/opencode/skills/b12/SKILL.md" ]; then
    info "Verify: B12 skill installed"
  else
    warn "Verify: B12 skill NOT found"
    errors=$((errors + 1))
  fi

  # Plugin deploy check (compiled index.js + registered in config)
  if [ -f "$HOME/.config/opencode/plugins/b12/index.js" ]; then
    info "Verify: B12 OpenCode plugin compiled at ~/.config/opencode/plugins/b12/index.js"
  else
    warn "Verify: B12 OpenCode plugin NOT found at ~/.config/opencode/plugins/b12/index.js"
    errors=$((errors + 1))
  fi

  if [ -f "$CONFIG_JSON" ] && grep -q 'plugins/b12' "$CONFIG_JSON" 2>/dev/null; then
    info "Verify: B12 OpenCode plugin registered in $CONFIG_JSON"
  else
    warn "Verify: B12 OpenCode plugin NOT registered in $CONFIG_JSON"
    errors=$((errors + 1))
  fi

  return $errors
}

# ═════════════════════════════════════════════
# Grok CLI
# ═════════════════════════════════════════════

# ─────────────────────────────────────────────
# Grok: Inject MCP server into ~/.grok/config.toml
# ─────────────────────────────────────────────
inject_grok_mcp_config() {
  local GROK_CONFIG_DIR="$HOME/.grok"
  local CONFIG_TOML="$GROK_CONFIG_DIR/config.toml"
  b12_is_link "$CONFIG_TOML" && return 0
  local SERVER_SCRIPT="$SCRIPT_DEST/b12_mcp_server.py"

  if [ ! -d "$GROK_CONFIG_DIR" ]; then
    warn "Grok config directory not found at $GROK_CONFIG_DIR — creating it"
    mkdir -p "$GROK_CONFIG_DIR"
  fi

  if [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv Python not found at $VENV_PYTHON"
    warn "Run with --full to create the venv first: ./install.sh --full --grok"
    return 1
  fi
  if [ ! -f "$SERVER_SCRIPT" ]; then
    warn "MCP server script not found at $SERVER_SCRIPT — run standard install first"
    return 1
  fi

  if [ ! -f "$CONFIG_TOML" ]; then
    touch "$CONFIG_TOML"
    info "Created $CONFIG_TOML"
  fi

  # Use line-based TOML injection (no external toml module dependency)
  python3 - "$CONFIG_TOML" "$VENV_PYTHON" "$SERVER_SCRIPT" << 'PYEOF'
import sys, os

config_path = sys.argv[1]
venv_python = sys.argv[2]
server_script = sys.argv[3]

with open(config_path, 'r') as f:
    lines = f.readlines()

# Remove any existing [mcp_servers.B12] section (and its subkeys)
filtered = []
in_b12_section = False
for line in lines:
    stripped = line.strip()
    if stripped.startswith('[') and not stripped.startswith('[['):
        table_name = stripped.split(']')[0].lstrip('[').strip()
        if table_name == 'mcp_servers.B12' or table_name.startswith('mcp_servers.B12.'):
            in_b12_section = True
            continue
        else:
            in_b12_section = False
    if in_b12_section:
        continue
    filtered.append(line)

content = ''.join(filtered).rstrip() + '\n'

b12_block = f'''
[mcp_servers.B12]
command = "{venv_python}"
args = ["{server_script}"]
enabled = true
startup_timeout_sec = 20
tool_timeout_sec = 180

[mcp_servers.B12.env]
B12_DATA_DIR = "{os.path.expanduser('~/.B12')}"
MCP_EMBEDDING_MODEL = "BAAI/bge-m3"
MCP_MAX_RESPONSE_CHARS = "40000"
'''

content += b12_block

with open(config_path, 'w') as f:
    f.write(content)

print("Added B12 MCP server to ~/.grok/config.toml")
PYEOF

  if [ $? -eq 0 ]; then
    info "B12 MCP server registered in $CONFIG_TOML"
  else
    warn "Failed to update $CONFIG_TOML"
    return 1
  fi

  return 0
}

# ─────────────────────────────────────────────
# Grok: Deploy the plugin with the hooks to ~/.grok/plugins/ and switch it on
# ─────────────────────────────────────────────
deploy_grok_plugin() {
  local PLUGIN_SRC="$SCRIPT_DIR/.grok/plugins-available/b12"
  local PLUGIN_DEST="$HOME/.grok/plugins/b12"

  if [ ! -f "$PLUGIN_SRC/hooks/hooks.json" ]; then
    warn "Grok plugin source not found at $PLUGIN_SRC"
    return 1
  fi

  b12_is_link "$PLUGIN_DEST" && return 0
  rm -rf "$PLUGIN_DEST"
  mkdir -p "$PLUGIN_DEST"
  cp -R "$PLUGIN_SRC/." "$PLUGIN_DEST/"
  info "B12 Grok plugin deployed to $PLUGIN_DEST"
  enable_grok_plugin
}

# Grok loads nothing from a plugin that [plugins].enabled does not name. `grok plugin enable`
# knows only what `grok plugin install` installed, so the name is written here.
# Exit codes of the script: 0 on, 3 switched off by the user, everything else: not done.
enable_grok_plugin() {
  local CONFIG_TOML="$HOME/.grok/config.toml" result=0
  b12_is_link "$CONFIG_TOML" && return 0
  "$VENV_PYTHON" - "$CONFIG_TOML" "${1:-}" << 'PYEOF' || result=$?
import os, re, sys, tomllib

path, only_look = sys.argv[1], sys.argv[2] == 'look'
with open(path, encoding='utf-8', newline='') as f:
    text = f.read()

def names(key):
    """The names under a key of [plugins]. An entry can also be an id: "user/a1b2c3d4/b12"."""
    listed = config.get('plugins', {}).get(key, [])
    return listed, any(str(each).rsplit('/', 1)[-1] == 'b12' for each in listed)

try:
    config = tomllib.loads(text)
except tomllib.TOMLDecodeError as error:
    sys.exit(f'{path}: {error}')
enabled, is_on = names('enabled')
if names('disabled')[1]:
    sys.exit(3)
if is_on or only_look:
    sys.exit(0 if is_on else 1)

lines = text.splitlines(keepends=True)
table = next((n for n, line in enumerate(lines) if re.match(r'\s*\[\s*plugins\s*\]\s*(#.*)?$', line)), None)
if table is None:
    lines += ['' if not text or text.endswith('\n') else '\n', '\n' if text else '', '[plugins]\n', 'enabled = ["b12"]\n']
else:
    end = next((n for n in range(table + 1, len(lines)) if re.match(r'\s*\[', lines[n])), len(lines))
    key = next((n for n in range(table + 1, end) if re.match(r'\s*enabled\s*=\s*\[', lines[n])), None)
    if key is None:
        lines[table] = lines[table].rstrip('\r\n') + '\n'
        lines.insert(table + 1, 'enabled = ["b12"]\n')
    else:
        lines[key] = re.sub(r'=\s*\[', lambda m: m[0] + ('"b12", ' if enabled else '"b12"'), lines[key], count=1)
new = ''.join(lines)

config.setdefault('plugins', {})['enabled'] = ['b12', *enabled]
try:
    done = tomllib.loads(new) == config
except tomllib.TOMLDecodeError:
    done = False
if not done:   # a form of the file that is not known here
    sys.exit(1)
fd = os.open(path + '.b12-new', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
    f.write(new)
os.chmod(path + '.b12-new', os.stat(path).st_mode & 0o777)
os.replace(path + '.b12-new', path)
PYEOF
  case $result in
    0) info "B12 Grok plugin is switched on in $CONFIG_TOML" ;;
    3) warn "The B12 plugin is switched off in $CONFIG_TOML ([plugins] disabled), so Grok captures nothing. Remove it there, or press Space on b12 under /plugins in Grok." ;;
    *) warn "The B12 plugin is not switched on in $CONFIG_TOML, so Grok captures nothing. Add \"b12\" to enabled under [plugins], or press Space on b12 under /plugins in Grok." ;;
  esac
  return $result
}

# ─────────────────────────────────────────────
# Grok: Install b12-memory skill into ~/.grok/skills/
# ─────────────────────────────────────────────
install_grok_skill() {
  local SKILL_SRC="$SCRIPT_DIR/.grok/skills/b12-memory"
  local SKILL_DEST="$HOME/.grok/skills/b12-memory"
  b12_is_link "$SKILL_DEST/SKILL.md" && return 0

  if [ ! -f "$SKILL_SRC/SKILL.md" ]; then
    warn "Grok skill source not found at $SKILL_SRC/SKILL.md"
    return 1
  fi

  mkdir -p "$SKILL_DEST"
  cp "$SKILL_SRC/SKILL.md" "$SKILL_DEST/SKILL.md"

  info "B12 Grok skill installed to $SKILL_DEST/SKILL.md"
  return 0
}

# ─────────────────────────────────────────────
# Grok: Write the memory policy into ~/.grok/AGENTS.md, which every session reads
# ─────────────────────────────────────────────
inject_grok_agents() {
  mkdir -p "$HOME/.grok"
  inject_b12_section "$HOME/.grok/AGENTS.md" "$SCRIPT_DIR/config/grok-instructions-template.md" "Grok"
}

# ─────────────────────────────────────────────
# Grok: Verify installation
# ─────────────────────────────────────────────
verify_grok() {
  local errors=0
  local CONFIG_TOML="$HOME/.grok/config.toml"
  local PLUGIN_DIR="$HOME/.grok/plugins/b12"
  local SKILL_DIR="$HOME/.grok/skills/b12-memory"

  echo ""
  info "Grok CLI Verification:"

  if [ -f "$CONFIG_TOML" ] && grep -q '^\[mcp_servers\.B12\]' "$CONFIG_TOML" 2>/dev/null; then
    info "  ✓ B12 MCP server configured in $CONFIG_TOML"
  else
    warn "  ✗ B12 MCP server NOT found in $CONFIG_TOML"
    errors=$((errors + 1))
  fi

  if [ -f "$PLUGIN_DIR/hooks/hooks.json" ] && enable_grok_plugin look >/dev/null; then
    info "  ✓ B12 plugin is installed at $PLUGIN_DIR and switched on"
  else
    warn "  ✗ B12 plugin at $PLUGIN_DIR is missing, or not switched on in $CONFIG_TOML ([plugins] enabled)"
    errors=$((errors + 1))
  fi

  if grep -q 'B12-MEMORY-START' "$HOME/.grok/AGENTS.md" 2>/dev/null; then
    info "  ✓ B12 instructions present in $HOME/.grok/AGENTS.md"
  else
    warn "  ✗ B12 instructions NOT found in $HOME/.grok/AGENTS.md"
    errors=$((errors + 1))
  fi

  if [ -f "$SKILL_DIR/SKILL.md" ]; then
    info "  ✓ b12-memory skill installed at $SKILL_DIR"
  else
    warn "  ✗ b12-memory skill NOT found at $SKILL_DIR"
    errors=$((errors + 1))
  fi

  echo ""
  if [ $errors -eq 0 ]; then
    info "Grok CLI integration looks good. Run 'grok inspect' to verify."
  else
    warn "Some Grok verification checks failed."
  fi

  return $errors
}

# ─────────────────────────────────────────────
# B12 shared MCP daemon (v11.22.0+)
# ─────────────────────────────────────────────
# Renders config/com.b12.mcp.daemon.plist into ~/Library/LaunchAgents/ with
# user-specific paths substituted, then launchctl-loads it. The b12_mcp_server.py
# stdio proxy auto-detects the daemon at /tmp/b12-mcp-<UID>.sock; if absent it
# falls back to legacy in-process behaviour so non-Claude-Code consumers
# (Codex, Gemini, Kimi, OpenCode, Grok) see no change.
install_mcp_daemon() {
  if [ "$(uname)" != "Darwin" ]; then
    warn "MCP daemon (launchd) is macOS-only; skipping on $(uname)."
    return 0
  fi

  local TEMPLATE="$SCRIPT_DIR/config/com.b12.mcp.daemon.plist"
  if [ ! -f "$TEMPLATE" ]; then
    warn "Daemon plist template not found: $TEMPLATE"
    return 1
  fi
  if [ ! -x "$VENV_PYTHON" ]; then
    warn "B12 venv Python not found at $VENV_PYTHON — run './install.sh --full' first."
    return 1
  fi

  local LAUNCH_DIR="$HOME/Library/LaunchAgents"
  local PLIST_DEST="$LAUNCH_DIR/com.b12.mcp.daemon.plist"
  local DAEMON_PY="$SCRIPT_DEST/b12_mcp_daemon.py"
  local DATA_DIR="${B12_DATA_DIR:-$HOME/.B12}"

  if [ ! -f "$DAEMON_PY" ]; then
    warn "b12_mcp_daemon.py not deployed yet. Run copy_scripts first."
    return 1
  fi

  mkdir -p "$LAUNCH_DIR"

  # Unload prior daemon if present (idempotent)
  if launchctl list 2>/dev/null | grep -q "com.b12.mcp.daemon"; then
    launchctl unload "$PLIST_DEST" 2>/dev/null || true
  fi

  # A linked job is restarted with the new code, but not rewritten
  if ! b12_is_link "$PLIST_DEST"; then
    # Render the plist with absolute paths substituted in
    sed \
      -e "s|B12_HOME_PYTHON|$VENV_PYTHON|g" \
      -e "s|B12_HOME_DAEMON|$DAEMON_PY|g" \
      -e "s|B12_HOME_DATA_DIR|$DATA_DIR|g" \
      "$TEMPLATE" > "$PLIST_DEST"

    # Carry custom runtime paths into the job, so the daemon binds the socket
    # this function waits for below. Default installs need nothing here.
    local _var _val
    for _var in B12_MCP_DAEMON_SOCK B12_EMBED_RUNTIME_DIR; do
      _val="${!_var:-}"
      [ -n "$_val" ] || continue
      /usr/libexec/PlistBuddy -c "Add :EnvironmentVariables:$_var string $_val" "$PLIST_DEST" 2>/dev/null \
        || /usr/libexec/PlistBuddy -c "Set :EnvironmentVariables:$_var $_val" "$PLIST_DEST"
    done
  fi

  launchctl load "$PLIST_DEST"

  # Brief wait for the socket to appear (cold start ~5-10s)
  local SOCK="${B12_MCP_DAEMON_SOCK:-/tmp/b12-mcp-$(id -u).sock}"
  local i=0
  while [ $i -lt 20 ] && [ ! -S "$SOCK" ]; do
    sleep 0.5
    i=$((i + 1))
  done

  if [ -S "$SOCK" ]; then
    info "MCP daemon loaded — listening on $SOCK"
    info "  Logs: tail -f /tmp/b12-mcp-daemon.err.log"
    info "        tail -f $DATA_DIR/memory-logs/mcp-daemon.log"
  else
    warn "MCP daemon plist loaded but socket did not appear within 10s."
    warn "  Inspect: launchctl list | grep b12.mcp"
    warn "  Inspect: tail /tmp/b12-mcp-daemon.err.log"
  fi
}

uninstall_mcp_daemon() {
  if [ "$(uname)" != "Darwin" ]; then
    return 0
  fi
  local PLIST_DEST="$HOME/Library/LaunchAgents/com.b12.mcp.daemon.plist"
  if [ -f "$PLIST_DEST" ]; then
    launchctl unload "$PLIST_DEST" 2>/dev/null || true
    rm -f "$PLIST_DEST"
    info "MCP daemon unloaded and plist removed."
  else
    info "MCP daemon was not installed; nothing to remove."
  fi
  # Best-effort socket cleanup (daemon should have done this on SIGTERM)
  local _sock="${B12_MCP_DAEMON_SOCK:-/tmp/b12-mcp-$(id -u).sock}"
  rm -f "$_sock" "${_sock%.sock}.pid" 2>/dev/null || true
}

# Reload the long-lived launchd daemon IFF it is already running, so an upgrade
# (`git pull && ./install.sh --all`/`--full`) actually activates freshly-copied
# daemon code. copy_scripts only writes new code to disk; the launchd process
# keeps serving the OLD in-memory code until it is restarted. Without this, every
# daemon-code fix (e.g. the #127 idle-reaper fix) silently did NOT reach existing
# installs until a manual `launchctl` reload (2026-06-27 audit #2). No-op when the
# daemon isn't loaded — a fresh install is the explicit `--daemon` opt-in.
reload_daemon_if_running() {
  if [ "$(uname)" != "Darwin" ]; then
    return 0
  fi
  # Exact label check (no pipe, no regex-dot wildcards): `launchctl list <label>`
  # exits 0 only if that job is loaded. No-op when the daemon isn't loaded — a
  # fresh install is the explicit `--daemon` opt-in, not an `--all` side effect.
  if ! launchctl list com.b12.mcp.daemon >/dev/null 2>&1; then
    return 0
  fi
  echo ""
  echo "── B12 MCP Daemon Reload (upgrade) ─────"
  info "Daemon is running — reloading so the freshly-copied daemon code takes effect."
  # Preserve a custom B12_DATA_DIR already baked into the loaded plist: a bare
  # upgrade (B12_DATA_DIR not re-exported) must NOT let install_mcp_daemon
  # re-render the plist with the default ~/.B12 and silently re-point the daemon
  # off the user's custom memory DB (Codex review PR #129 P1).
  if [ -z "${B12_DATA_DIR:-}" ]; then
    local _plist="$HOME/Library/LaunchAgents/com.b12.mcp.daemon.plist"
    local _existing_dd
    _existing_dd=$(/usr/libexec/PlistBuddy -c "Print :EnvironmentVariables:B12_DATA_DIR" "$_plist" 2>/dev/null || true)
    if [ -n "$_existing_dd" ]; then
      export B12_DATA_DIR="$_existing_dd"
      info "Preserving existing daemon B12_DATA_DIR: $_existing_dd"
    fi
  fi
  install_mcp_daemon   # re-renders the plist + unload/load + waits for the socket
  local _rc=$?         # capture BEFORE the echo, which would otherwise mask it
  echo ""
  return $_rc          # propagate failure so the caller's `|| warn` fires (PR #129 P2)
}

# Retire an already-running embedding daemon after copy_scripts deploys new
# protocol code. It is intentionally not relaunched here: hooks/MCP start it on
# demand, avoiding a surprise multi-GB model warm-up during installation.
# The PID file lives in a shared runtime directory, so defend against stale PID
# reuse by checking both liveness and the process command before sending TERM.
restart_embed_daemon_if_running() {
  local _runtime="${B12_EMBED_RUNTIME_DIR:-/tmp}"
  local _pidfile="$_runtime/b12-embed-$(id -u).pid"
  local _pid _cmd _comm
  [ -f "$_pidfile" ] || return 0
  _pid=$(tr -d '[:space:]' < "$_pidfile" 2>/dev/null || true)
  case "$_pid" in ''|*[!0-9]*) return 0 ;; esac
  kill -0 "$_pid" 2>/dev/null || return 0
  _cmd=$(ps -p "$_pid" -o command= 2>/dev/null || true)
  _comm=$(ps -p "$_pid" -o comm= 2>/dev/null || true)
  _comm=${_comm##*/}
  # A stale PID may now belong to an editor or another Python script whose name
  # merely contains "embed_daemon.py". Require both a Python executable and an
  # exact script-token basename before signalling the process.
  case "$_comm" in [Pp]ython|[Pp]ython[0-9]*) ;; *) return 0 ;; esac
  case "$_cmd" in *"/embed_daemon.py"|*"/embed_daemon.py "*) ;; *) return 0 ;; esac
  if kill -TERM "$_pid" 2>/dev/null; then
    info "Embedding daemon restart requested — new code will start on demand."
    return 0
  fi
  # A clean race-to-exit is success; only report a daemon that is still live and
  # could not be signalled.
  kill -0 "$_pid" 2>/dev/null && return 1
  return 0
}

# ═════════════════════════════════════════════
# Main
# ═════════════════════════════════════════════

echo "B12 Memory System Installer (v11.88.0 — multi-platform)"
echo "─────────────────────────────────"

# Full setup: create venv first
if $FULL_SETUP; then
  setup_venv
  echo ""
fi

# Always create dirs and copy files (Claude Code hooks + scripts). The scripts go
# first: the new hooks need the new scripts, and the old hooks work with both.
create_dirs
seed_user_config
copy_scripts
copy_hooks
restart_embed_daemon_if_running || warn "Embedding daemon restart failed — stop the running embed_daemon.py process before using the upgraded MCP client."
update_launchd_plists

# Install B12 behavioral skill to Claude Code (enables /b12-memory command)
install_claude_skill() {
  local SKILL_SRC="$SCRIPT_DIR/skills/b12-memory"
  for dir in "$HOME"/.claude*; do
    is_claude_setup_dir "$dir" || continue
    local SKILL_DEST="$dir/skills/b12-memory"
    b12_is_link "$SKILL_DEST/SKILL.md" && continue
    mkdir -p "$SKILL_DEST"
    [ "$SKILL_SRC/SKILL.md" -ef "$SKILL_DEST/SKILL.md" ] || cp "$SKILL_SRC/SKILL.md" "$SKILL_DEST/SKILL.md"
    info "B12 skill installed to $SKILL_DEST"
  done
}
install_claude_skill

# Install b12 CLI to PATH
install_cli() {
  local CLI_SRC="$SCRIPT_DIR/scripts/b12"
  local CLI_PY="$SCRIPT_DIR/scripts/b12_cli.py"
  local CLI_DEST="$HOME/.local/bin/b12"
  if [ -f "$CLI_SRC" ] && [ -f "$CLI_PY" ]; then
    mkdir -p "$HOME/.local/bin"
    # Copy wrapper and CLI script to a stable location
    cp "$CLI_SRC" "$SCRIPT_DEST/b12"
    cp "$CLI_PY" "$SCRIPT_DEST/b12_cli.py"
    chmod +x "$SCRIPT_DEST/b12"
    # Symlink from PATH-accessible location
    ln -sf "$SCRIPT_DEST/b12" "$CLI_DEST"
    info "b12 CLI installed to $CLI_DEST"
    if ! echo "$PATH" | grep -q "$HOME/.local/bin"; then
      warn "Add to PATH: export PATH=\"\$HOME/.local/bin:\$PATH\""
    fi
  fi
}
install_cli

# Verify MCP package
if [ -x "$VENV_PYTHON" ]; then
  if "$VENV_PYTHON" -c "import mcp" 2>/dev/null; then
    info "MCP Python package available (via b12-venv)"
  else
    warn "MCP Python package not found in b12-venv"
    warn "Run: $VENV_PYTHON -m pip install 'mcp>=1.0,<3' 'sentence-transformers>=2.2,<7' 'sqlite-vec>=0.1,<0.2' 'fsrs>=6,<7'"
  fi
else
  if ! $FULL_SETUP; then
    warn "B12 venv not found. Run with --full for automatic setup, or manually:"
    echo "       python3 -m venv $VENV_PATH"
    echo "       $VENV_PYTHON -m pip install 'mcp>=1.0,<3' 'sentence-transformers>=2.2,<7' 'sqlite-vec>=0.1,<0.2' 'fsrs>=6,<7'"
  fi
fi

# Install hooks to Claude Code setups
if $INSTALL_ALL; then
  for dir in "$HOME"/.claude*; do
    is_claude_setup_dir "$dir" || continue
    base=$(basename "$dir")
    case "$base" in
      .claude|.claude-*) install_to_setup "$dir" ;;
    esac
  done
elif [ -n "$TARGET_DIR" ]; then
  install_to_setup "$TARGET_DIR"
else
  install_to_setup "$HOME/.claude"
fi

# Round 0 fix #9 — warn early if Codex is live. `--all` overwrites
# ~/.B12/hooks/ which is the shared path Codex hook entries point at;
# silent issue #21160 applies even when the user didn't pass --codex.
if [ -d "$HOME/.codex" ] && ($INSTALL_ALL || $INSTALL_CODEX || $FIX_DRIFT); then
  warn_live_codex_sessions
fi

# Phase MX (R10) — surface drift on non-Claude platform CLIs.
# `--all` covers `~/.claude*` only by design. The flags
# `--kimi`/`--codex`/`--gemini`/`--cursor`/`--windsurf`/`--opencode`/
# `--grok` are explicit, but users routinely forget to chain them with
# `--all`. This loop prints a one-line hint per detected platform dir
# whose mcp config lacks B12 — non-fatal, exit code 0.
#
# When `--fix-drift` is also passed, the loop calls each platform's
# inject_*_mcp_config() to auto-register B12. Opt-in only — default
# behavior remains "warn only" so users who detected drift on a
# system they don't want B12 on can ignore the hint.
if $INSTALL_ALL; then
  for plat in codex gemini kimi cursor windsurf opencode grok; do
    case "$plat" in
      codex)    plat_dir="$HOME/.codex"     ; plat_cfg="$HOME/.codex/config.toml"                  ; plat_inject=inject_codex_mcp_config ;;
      gemini)   plat_dir="$HOME/.gemini"    ; plat_cfg="$HOME/.gemini/settings.json"               ; plat_inject=inject_gemini_mcp_config ;;
      kimi)     plat_dir="$HOME/.kimi"      ; plat_cfg="$HOME/.kimi/mcp.json"                      ; plat_inject=inject_kimi_mcp_config ;;
      cursor)   plat_dir="$HOME/.cursor"    ; plat_cfg="$HOME/.cursor/mcp.json"                    ; plat_inject=inject_cursor_mcp_config ;;
      windsurf) plat_dir="$HOME/.codeium/windsurf" ; plat_cfg="$HOME/.codeium/windsurf/mcp_config.json" ; plat_inject=inject_windsurf_mcp_config ;;
      opencode) plat_dir="$HOME/.config/opencode" ; plat_cfg="$HOME/.config/opencode/opencode.json"  ; plat_inject=inject_opencode_mcp_config ;;
      grok)     plat_dir="$HOME/.grok"      ; plat_cfg="$HOME/.grok/config.toml"                   ; plat_inject=inject_grok_mcp_config ;;
    esac
    [ -d "$plat_dir" ] || continue
    # Already registered? Skip.
    if [ -f "$plat_cfg" ] && grep -q '"B12"\|\[mcp_servers\.B12\]\|B12 =' "$plat_cfg" 2>/dev/null; then
      continue
    fi
    if $FIX_DRIFT; then
      echo "[B12] fix-drift: registering B12 for detected $plat_dir/ ..." >&2
      # The inject_* functions return non-zero for "directory not found"
      # warnings which we already gated on -d above; suppress here to
      # keep --all from aborting on a single drift fix.
      "$plat_inject" || true
    else
      echo "[B12] hint: $plat_dir/ exists but $plat_cfg has no B12 entry. Run \`./install.sh --$plat\` to register (or re-run with \`--all --fix-drift\` to auto-register all detected platforms)." >&2
    fi
  done
fi

echo ""

# Full setup: inject Claude Code MCP config.
# Runs while `set -e` is still active (set +e is below), so guard it: a
# malformed pre-existing ~/.claude.json must NOT abort the installer AFTER
# hooks were already deployed — degrade to a warning instead.
if $FULL_SETUP; then
  inject_mcp_config || warn "MCP config step failed — hooks are deployed; fix ~/.claude.json and re-run './install.sh --full'"
  echo ""
fi

# Disable set -e for platform setup: inject functions return 1 on warnings
# (e.g., "directory not found") which should not kill the script
set +e

# Codex CLI setup
if $INSTALL_CODEX; then
  echo ""
  echo "── Codex CLI Setup ──────────────"
  warn_live_codex_sessions
  inject_codex_mcp_config
  inject_codex_agents
  install_codex_skill
  register_codex_hooks_json
  retire_codex_legacy_notify
  inject_codex_hooks_state
  echo ""
fi

# Gemini CLI setup
if $INSTALL_GEMINI; then
  echo ""
  echo "── Gemini CLI Setup ─────────────"
  inject_gemini_mcp_config
  inject_gemini_instructions
  install_gemini_hooks
  echo ""
fi

# Antigravity CLI setup
if $INSTALL_ANTIGRAVITY; then
  echo ""
  echo "── Antigravity CLI Setup ────────"
  install_antigravity
  echo ""
fi

# VS Code / Copilot setup
if $INSTALL_VSCODE; then
  echo ""
  echo "── VS Code / Copilot Setup ──────"
  inject_vscode_mcp_config
  inject_vscode_instructions
  echo ""
fi

# Cursor setup
if $INSTALL_CURSOR; then
  echo ""
  echo "── Cursor Setup ─────────────────"
  inject_cursor_mcp_config
  inject_cursor_rules
  echo ""
fi

# Kimi Code setup
if $INSTALL_KIMI; then
  echo ""
  echo "── Kimi Code Setup ──────────────"
  inject_kimi_mcp_config
  inject_kimi_agents
  echo ""
fi

# Windsurf setup
if $INSTALL_WINDSURF; then
  echo ""
  echo "── Windsurf Setup ───────────────"
  inject_windsurf_mcp_config
  inject_windsurf_rules
  echo ""
fi

# Cline setup
if $INSTALL_CLINE; then
  echo ""
  echo "── Cline (VS Code) Setup ────────"
  inject_cline_mcp_config
  inject_cline_rules
  inject_cline_hooks
  echo ""
fi

# OpenCode setup
if $INSTALL_OPENCODE; then
  echo ""
  echo "── OpenCode Setup ───────────────"
  inject_opencode_mcp_config
  inject_opencode_agents
  install_opencode_skill
  build_opencode_plugin
  deploy_opencode_plugin
  inject_opencode_plugin_config
  echo ""
fi

# Continue.dev setup (CLI + VS Code + JetBrains via shared ~/.continue/)
if $INSTALL_CONTINUE; then
  echo ""
  echo "── Continue.dev Setup ───────────"
  inject_continue_mcp_config
  inject_continue_rules
  inject_continue_hooks
fi

# Amp (Sourcegraph) — Cody's successor with native MCP support.
if $INSTALL_AMP; then
  echo ""
  echo "── Amp Setup ────────────────────"
  inject_amp_mcp_config && info "Amp: B12 registered as an mcpServer. Restart Amp to activate."
  echo ""
fi

# Zed (agentic mode) — MCP-only today; SQLite-poller capture is a v2 follow-up.
if $INSTALL_ZED; then
  echo ""
  echo "── Zed Setup ────────────────────"
  if inject_zed_mcp_config; then
    info "Zed: B12 registered as a context_server. Restart Zed for the change"
    info "  to take effect. Transcript capture (threads.db poller) is deferred"
    info "  to a v2 follow-up; today B12 is MCP-only on Zed."
  fi
fi

# Grok setup
if $INSTALL_GROK; then
  echo ""
  echo "── Grok CLI Setup ───────────────"
  inject_grok_mcp_config
  deploy_grok_plugin
  install_grok_skill
  inject_grok_agents
  echo ""
  info "Grok CLI: 'grok inspect' shows the plugin b12 as enabled, the MCP server B12 and the skill b12-memory."
  info "         Grok runs hooks only in a folder that you trust. It asks when you open one."
fi

# MCP daemon (v11.22.0+) — explicit opt-in via --daemon / --daemon-uninstall
if $UNINSTALL_DAEMON; then
  echo ""
  echo "── B12 MCP Daemon Uninstall ─────"
  uninstall_mcp_daemon
  echo ""
fi
if $INSTALL_DAEMON; then
  echo ""
  echo "── B12 MCP Daemon Setup ─────────"
  install_mcp_daemon
  echo ""
fi

# Upgrade path (audit #2): restart a RUNNING daemon so the code copy_scripts just
# deployed actually takes effect. copy_scripts runs for EVERY installer invocation
# (bare/target-dir, --codex, --gemini, …), so ANY path can otherwise leave the
# launchd process on stale code — not just --all/--full (Codex review on PR #129).
# reload_daemon_if_running is a no-op when the daemon isn't loaded, so run it for
# every script-copying install EXCEPT the explicit --daemon path (handles its own
# (re)load above) and --daemon-uninstall (removing it).
if ! $INSTALL_DAEMON && ! $UNINSTALL_DAEMON; then
  # || warn: a flaky reload (socket-wait timeout, transient launchctl error) must
  # not abort the rest of the install — scripts are already on disk and the daemon
  # can be reloaded manually.
  reload_daemon_if_running || warn "MCP daemon reload failed — run './install.sh --daemon' to retry."
fi

# 24h smoke cron (Plan §C13) — explicit opt-in via --smoke-cron /
# --smoke-cron-uninstall. Reversible by definition: edits the user's
# crontab only, no launchctl writes (avoids STOP-AND-ASK trigger).
if $UNINSTALL_SMOKE_CRON; then
  echo ""
  echo "── B12 Smoke Cron Uninstall ─────"
  uninstall_smoke_cron
  echo ""
fi
if $INSTALL_SMOKE_CRON; then
  echo ""
  echo "── B12 Smoke Cron Setup ─────────"
  install_smoke_cron
  echo ""
fi

# Soft-delete GC cron (§C2) — opt-in only. Weekly Sunday VACUUM + hard
# delete of soft-deleted rows past TTL (default 30d).
if $UNINSTALL_GC_CRON; then
  echo ""
  echo "── B12 GC Cron Uninstall ────────"
  uninstall_gc_cron
  echo ""
fi
if $INSTALL_GC_CRON; then
  # Codex review PR #60 round 2 P1: the new default-on behavior must
  # auto-disable when `crontab` is unavailable (Windows Git Bash,
  # minimal containers). Otherwise install_gc_cron() runs, fails to
  # actually register, and the user finishes install thinking GC is
  # active when it isn't.
  # Codex review PR #60 round 3 P1: also require the venv to exist —
  # install_gc_cron writes a scheduled command that calls the venv
  # python, so without it the scheduled job fails on every tick.
  if ! command -v crontab >/dev/null 2>&1; then
    warn "crontab not found — skipping GC cron install (B12 GC stays opt-in via './scripts/b12_gc.py'). Pass --gc-cron explicitly once crontab is available."
  elif [ ! -x "$VENV_PYTHON" ]; then
    warn "Venv not found at $VENV_PYTHON — skipping GC cron install. Re-run with './install.sh --full' first, then './install.sh --gc-cron' to schedule."
  else
    echo ""
    echo "── B12 GC Cron Setup ────────────"
    install_gc_cron
    echo ""
  fi
fi

# Run migration
run_migration

echo ""
echo "─────────────────────────────────"

# Run verification (set +e already active from platform setup block above)
verify
VERIFY_RESULT=$?

# Platform verifications
if $INSTALL_CODEX; then
  echo ""
  echo "── Codex Verification ───────────"
  verify_codex
  VERIFY_RESULT=$((VERIFY_RESULT + $?))
fi

if $INSTALL_GEMINI; then
  echo ""
  echo "── Gemini Verification ──────────"
  verify_gemini
  VERIFY_RESULT=$((VERIFY_RESULT + $?))
fi

if $INSTALL_ANTIGRAVITY; then
  echo ""
  echo "── Antigravity Verification ─────"
  verify_antigravity
  VERIFY_RESULT=$((VERIFY_RESULT + $?))
fi

if $INSTALL_VSCODE; then
  echo ""
  echo "── VS Code Verification ─────────"
  verify_vscode
  VERIFY_RESULT=$((VERIFY_RESULT + $?))
fi

if $INSTALL_CURSOR; then
  echo ""
  echo "── Cursor Verification ──────────"
  verify_cursor
  VERIFY_RESULT=$((VERIFY_RESULT + $?))
fi

if $INSTALL_KIMI; then
  echo ""
  echo "── Kimi Verification ────────────"
  verify_kimi
  VERIFY_RESULT=$((VERIFY_RESULT + $?))
fi

if $INSTALL_WINDSURF; then
  echo ""
  echo "── Windsurf Verification ────────"
  verify_windsurf
  VERIFY_RESULT=$((VERIFY_RESULT + $?))
fi

if $INSTALL_CLINE; then
  echo ""
  echo "── Cline Verification ───────────"
  verify_cline
  VERIFY_RESULT=$((VERIFY_RESULT + $?))
fi

if $INSTALL_OPENCODE; then
  echo ""
  echo "── OpenCode Verification ────────"
  verify_opencode
  VERIFY_RESULT=$((VERIFY_RESULT + $?))
fi

if $INSTALL_CONTINUE; then
  echo ""
  echo "── Continue.dev Verification ────"
  verify_continue
  VERIFY_RESULT=$((VERIFY_RESULT + $?))
fi

if $INSTALL_ZED; then
  echo ""
  echo "── Zed Verification ─────────────"
  verify_zed
  VERIFY_RESULT=$((VERIFY_RESULT + $?))
fi

if $INSTALL_AMP; then
  echo ""
  echo "── Amp Verification ─────────────"
  verify_amp
  VERIFY_RESULT=$((VERIFY_RESULT + $?))
fi

if $INSTALL_GROK; then
  echo ""
  echo "── Grok CLI Verification ────────"
  verify_grok
  VERIFY_RESULT=$((VERIFY_RESULT + $?))
fi

set -e

# ─────────────────────────────────────────────
# Embedding-model drift self-heal (runs every install, idempotent).
# Reads the live DB's vec0 FLOAT[N] dimension, derives the canonical
# model, and reaffirms MCP_EMBEDDING_MODEL across all deployed B12
# configs (Claude .claude.json files + Codex config.toml). Also ensures
# the Codex memory_store approval_mode="auto" block. This repairs drift
# left by partial migrations (e.g. bge-m3 v11.34 only rewrote ONE Claude
# config, so other setups silently kept 384-dim MiniLM → FTS-only recall).
# See scripts/heal_embedding_model.py.
# ─────────────────────────────────────────────
if [ -f "$SCRIPT_DIR/scripts/heal_embedding_model.py" ]; then
  echo ""
  echo "── Embedding-Model Drift Check ──"
  python3 "$SCRIPT_DIR/scripts/heal_embedding_model.py" || true
fi

echo ""
echo "─────────────────────────────────"

# Build dynamic list of installed platforms
PLATFORMS_INSTALLED=""
$INSTALL_CODEX && PLATFORMS_INSTALLED="$PLATFORMS_INSTALLED Codex"
$INSTALL_GEMINI && PLATFORMS_INSTALLED="$PLATFORMS_INSTALLED Gemini"
$INSTALL_ANTIGRAVITY && PLATFORMS_INSTALLED="$PLATFORMS_INSTALLED Antigravity"
$INSTALL_VSCODE && PLATFORMS_INSTALLED="$PLATFORMS_INSTALLED VS-Code"
$INSTALL_CURSOR && PLATFORMS_INSTALLED="$PLATFORMS_INSTALLED Cursor"
$INSTALL_ZED && PLATFORMS_INSTALLED="$PLATFORMS_INSTALLED Zed"
$INSTALL_AMP && PLATFORMS_INSTALLED="$PLATFORMS_INSTALLED Amp"
$INSTALL_KIMI && PLATFORMS_INSTALLED="$PLATFORMS_INSTALLED Kimi"
$INSTALL_WINDSURF && PLATFORMS_INSTALLED="$PLATFORMS_INSTALLED Windsurf"
$INSTALL_CLINE && PLATFORMS_INSTALLED="$PLATFORMS_INSTALLED Cline"
$INSTALL_OPENCODE && PLATFORMS_INSTALLED="$PLATFORMS_INSTALLED OpenCode"
$INSTALL_GROK && PLATFORMS_INSTALLED="$PLATFORMS_INSTALLED Grok"

VERIFY_RESULT=$((VERIFY_RESULT + B12_LINKS_LEFT))
if [ $VERIFY_RESULT -eq 0 ]; then
  if [ -n "$PLATFORMS_INSTALLED" ]; then
    info "Installation complete! Restart your AI tools ($PLATFORMS_INSTALLED) to activate B12."
  else
    info "Installation complete! Restart Claude Code to activate B12."
  fi
else
  warn "Installation complete with $VERIFY_RESULT warning(s). See above."
fi

# Show helpful tips
ANY_PLATFORM=false
$INSTALL_CODEX || $INSTALL_GEMINI || $INSTALL_ANTIGRAVITY || $INSTALL_VSCODE || $INSTALL_CURSOR || $INSTALL_KIMI || $INSTALL_WINDSURF || $INSTALL_CLINE || $INSTALL_OPENCODE || $INSTALL_GROK || $INSTALL_CONTINUE || $INSTALL_ZED || $INSTALL_AMP && ANY_PLATFORM=true

if ! $FULL_SETUP && ! $ANY_PLATFORM; then
  echo ""
  echo "Tip: Run './install.sh --full' for automatic venv + MCP config setup."
  echo "     Flags: --codex --gemini --antigravity --vscode --cursor --kimi --windsurf --cline --opencode --grok"
fi

echo ""
if [ -n "$PLATFORMS_INSTALLED" ]; then
  echo "Next: Restart your tools ($PLATFORMS_INSTALLED), then run the appropriate verification command (e.g. grok inspect for Grok)."
else
  echo "Next: Restart Claude Code, then run /mcp to verify B12 is connected."
fi
