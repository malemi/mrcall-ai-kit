#!/bin/sh
set -eu

# PA²S (Persistent Agents Across Sessions) bootstrap installer.
# Designed for: curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | sh

PA2S_REPO="${PA2S_REPO:-malemi/mrcall-ai-kit}"
PA2S_REF="${PA2S_REF:-main}"
PA2S_SOURCE_DIR="${PA2S_SOURCE_DIR:-}"
PA2S_ARCHIVE_URL="${PA2S_ARCHIVE_URL:-}"

CLIENTS=""
FEATURES="doc-harness,memory"
ACTIVATE_MEMORY=""
ASSUME_YES=0
DRY_RUN=0

print_help() {
  cat <<'EOF'
PA²S (Persistent Agents Across Sessions) bootstrap installer.

Usage:
  curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | sh
  curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | sh -s -- [OPTIONS]

Options:
  --clients LIST          Comma-separated clients: claude, codex, opencode, both, all
                          (default: auto-detect installed clients, or all three if none found)
  --features LIST         Comma-separated installer features or 'all' (opt-in includes board,dashboard)
                          (default: doc-harness,memory)
  --activate-memory       Register automatic turn-end/compaction hooks without prompting
  --no-activate-memory    Keep automatic hooks dormant (skills/commands still work on demand)
  --ref REF               Git ref (branch, tag, or commit) to download (default: main)
  --yes, -y               Non-interactive mode (keeps hooks dormant unless --activate-memory is set)
  --dry-run               Preview what would be installed without writing files
  --help, -h              Show this help text

Environment overrides:
  PA2S_REPO               GitHub owner/repo (default: malemi/mrcall-ai-kit)
  PA2S_REF                Default ref when --ref is omitted (default: main)
  PA2S_ARCHIVE_URL        Custom tarball URL to download instead of GitHub archive
  PA2S_SOURCE_DIR         Local checkout directory (skips download; useful offline/testing)
EOF
}

die() {
  printf 'pa2s: %s\n' "$*" >&2
  exit 1
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --clients)
      [ "$#" -ge 2 ] || die "--clients requires a value"
      [ -n "$2" ] || die "--clients cannot be empty"
      CLIENTS="$2"
      shift 2
      ;;
    --clients=*)
      [ -n "${1#*=}" ] || die "--clients cannot be empty"
      CLIENTS="${1#*=}"
      shift
      ;;
    --features)
      [ "$#" -ge 2 ] || die "--features requires a value"
      FEATURES="$2"
      shift 2
      ;;
    --features=*)
      FEATURES="${1#*=}"
      shift
      ;;
    --activate-memory)
      [ "$ACTIVATE_MEMORY" != "no" ] || die "cannot combine --activate-memory and --no-activate-memory"
      ACTIVATE_MEMORY="yes"
      shift
      ;;
    --no-activate-memory)
      [ "$ACTIVATE_MEMORY" != "yes" ] || die "cannot combine --activate-memory and --no-activate-memory"
      ACTIVATE_MEMORY="no"
      shift
      ;;
    --ref)
      [ "$#" -ge 2 ] || die "--ref requires a value"
      PA2S_REF="$2"
      shift 2
      ;;
    --ref=*)
      PA2S_REF="${1#*=}"
      shift
      ;;
    --yes|-y)
      ASSUME_YES=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --help|-h)
      print_help
      exit 0
      ;;
    *)
      die "unknown option: $1 (try --help)"
      ;;
  esac
done

features_has() {
  target="$1"
  [ "$FEATURES" = "all" ] && return 0
  case ",$FEATURES," in
    *,"$target",*) return 0 ;;
    *) return 1 ;;
  esac
}

if [ "$ACTIVATE_MEMORY" = "yes" ] && ! features_has memory; then
  die "--activate-memory requires memory in --features"
fi

# Check runtime prerequisites upfront.
for cmd in bash python3 tar; do
  command -v "$cmd" >/dev/null 2>&1 || die "missing required tool: $cmd"
done

DOWNLOADER=""
if [ -z "$PA2S_SOURCE_DIR" ]; then
  if command -v curl >/dev/null 2>&1; then
    DOWNLOADER="curl"
  elif command -v wget >/dev/null 2>&1; then
    DOWNLOADER="wget"
  else
    die "missing required download tool: install curl or wget"
  fi
fi

if ! command -v git >/dev/null 2>&1; then
  printf 'pa2s: note: git was not found; project-scoped recall requires git inside repositories.\n' >&2
fi

# Determine interactivity: piped curl has stdin on the pipe, so read prompts from /dev/tty.
INTERACTIVE=0
if [ "$ASSUME_YES" -eq 0 ] && [ "$DRY_RUN" -eq 0 ] && [ -t 1 ] && [ -r /dev/tty ]; then
  if (: </dev/tty) 2>/dev/null; then
    INTERACTIVE=1
  fi
fi

if [ "$ASSUME_YES" -eq 0 ] && [ "$DRY_RUN" -eq 0 ] && [ "$INTERACTIVE" -eq 0 ]; then
  die "non-interactive environment without a controlling terminal; re-run with --yes"
fi

normalize_clients() {
  raw="$1"
  has_cc=0
  has_codex=0
  has_oc=0
  old_ifs="$IFS"
  set -f
  IFS=','
  set -- $raw
  IFS="$old_ifs"
  set +f
  [ "$#" -gt 0 ] || return 1
  for item in "$@"; do
    case "$item" in
      claude)   has_cc=1 ;;
      codex)    has_codex=1 ;;
      opencode) has_oc=1 ;;
      both)     has_cc=1; has_oc=1 ;;
      all)      has_cc=1; has_codex=1; has_oc=1 ;;
      *)        return 1 ;;
    esac
  done
  out=""
  [ "$has_cc" -eq 1 ] && out="${out:+${out},}claude"
  [ "$has_codex" -eq 1 ] && out="${out:+${out},}codex"
  [ "$has_oc" -eq 1 ] && out="${out:+${out},}opencode"
  [ -n "$out" ] || return 1
  printf '%s' "$out"
}

detect_clients() {
  detected=""
  if [ -d "$HOME/.claude" ]; then
    detected="${detected:+${detected},}claude"
  fi
  if [ -d "$HOME/.codex" ] || [ -d "$HOME/.agents/skills" ]; then
    detected="${detected:+${detected},}codex"
  fi
  if [ -d "$HOME/.config/opencode" ]; then
    detected="${detected:+${detected},}opencode"
  fi
  if [ -n "$detected" ]; then
    printf '%s' "$detected"
  else
    printf 'claude,codex,opencode'
  fi
}

TMP_DIR=""
cleanup() {
  if [ -n "$TMP_DIR" ] && [ -d "$TMP_DIR" ]; then
    rm -rf "$TMP_DIR"
  fi
}
trap cleanup EXIT INT TERM

if [ -n "$PA2S_SOURCE_DIR" ]; then
  [ -f "$PA2S_SOURCE_DIR/install.sh" ] || die "PA2S_SOURCE_DIR does not contain install.sh: $PA2S_SOURCE_DIR"
  SRC_DIR="$PA2S_SOURCE_DIR"
else
  TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/pa2s-install.XXXXXX")"
  ARCHIVE_FILE="$TMP_DIR/pa2s.tar.gz"
  EXTRACT_DIR="$TMP_DIR/src"
  mkdir -p "$EXTRACT_DIR"

  if [ -n "$PA2S_ARCHIVE_URL" ]; then
    URL="$PA2S_ARCHIVE_URL"
  else
    URL="https://github.com/${PA2S_REPO}/archive/${PA2S_REF}.tar.gz"
  fi

  printf 'Downloading PA²S (%s)...\n' "$PA2S_REF"
  if [ "$DOWNLOADER" = "curl" ]; then
    curl -fsSL "$URL" -o "$ARCHIVE_FILE" || die "failed to download $URL"
  else
    wget -qO "$ARCHIVE_FILE" "$URL" || die "failed to download $URL"
  fi

  tar -xzf "$ARCHIVE_FILE" -C "$EXTRACT_DIR" || die "failed to extract archive"
  SRC_DIR=""
  for candidate in "$EXTRACT_DIR"/*; do
    if [ -f "$candidate/install.sh" ]; then
      SRC_DIR="$candidate"
      break
    fi
  done
  [ -n "$SRC_DIR" ] || die "extracted archive did not contain install.sh"
fi

# Resolve client selection.
if [ -n "$CLIENTS" ]; then
  CLIENTS="$(normalize_clients "$CLIENTS")" || die "--clients must be claude, codex, opencode, both, all, or a comma-separated list"
else
  DETECTED_CLIENTS="$(detect_clients)"
  if [ "$INTERACTIVE" -eq 1 ]; then
    printf '\nPA²S · Persistent Agents Across Sessions\n'
    printf 'Detected clients (or default if none found): %s\n' "$DETECTED_CLIENTS"
    printf 'Install for [%s] (comma list of claude,codex,opencode, or Enter to accept): ' "$DETECTED_CLIENTS"
    IFS= read -r reply </dev/tty || reply=""
    if [ -n "$reply" ]; then
      CLIENTS="$(normalize_clients "$reply")" || die "invalid client selection: $reply"
    else
      CLIENTS="$DETECTED_CLIENTS"
    fi
  else
    CLIENTS="$DETECTED_CLIENTS"
  fi
fi

# Determine which selected clients lack active memory hooks/plugin.
CLIENTS_SPACE="$(printf '%s' "$CLIENTS" | tr ',' ' ')"
REGISTER_SRC="$SRC_DIR/shared/memory/register.py"
INACTIVE_SELECTED=""
ALREADY_ACTIVE_SELECTED=""

if features_has memory && [ -f "$REGISTER_SRC" ]; then
  ACTIVE_ALL="$(python3 - "$REGISTER_SRC" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location('register', sys.argv[1])
reg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reg)
print(' '.join(reg.active_clients()))
PY
)"
  for c in $CLIENTS_SPACE; do
    case " $ACTIVE_ALL " in
      *" $c "*) ALREADY_ACTIVE_SELECTED="${ALREADY_ACTIVE_SELECTED:+${ALREADY_ACTIVE_SELECTED} }$c" ;;
      *)        INACTIVE_SELECTED="${INACTIVE_SELECTED:+${INACTIVE_SELECTED} }$c" ;;
    esac
  done
fi

ACTIVATE_TARGETS=""
if features_has memory; then
  if [ "$ACTIVATE_MEMORY" = "yes" ]; then
    ACTIVATE_TARGETS="$CLIENTS_SPACE"
  elif [ "$ACTIVATE_MEMORY" = "no" ]; then
    ACTIVATE_TARGETS=""
  elif [ "$INTERACTIVE" -eq 1 ] && [ -n "$INACTIVE_SELECTED" ]; then
    printf '\nSession memory:\n'
    printf '  - /ai-new, /ai-resume ($ai-new/$ai-resume), and on-demand recall work immediately without hooks.\n'
    printf '  - Automatic memory adds turn-end recording, after-compaction restore, and Claude checkpoints\n'
    printf '    in client config (~/.claude/settings.json, ~/.codex/hooks.json, ~/.config/opencode/plugins/).\n'
    printf 'Enable automatic session memory now for [%s]? [Y/n] ' "$INACTIVE_SELECTED"
    IFS= read -r mem_reply </dev/tty || mem_reply=""
    case "${mem_reply:-y}" in
      [Yy]|[Yy][Ee][Ss]) ACTIVATE_TARGETS="$INACTIVE_SELECTED" ;;
      *) ACTIVATE_TARGETS="" ;;
    esac
  fi
fi

# Run the underlying installer in standalone copy mode with backups.
printf '\nInstalling PA²S for: %s (features: %s, mode: copy, on-exist: backup)\n' "$CLIENTS" "$FEATURES"
if [ "$DRY_RUN" -eq 1 ]; then
  bash "$SRC_DIR/install.sh" --environment "$CLIENTS" --features "$FEATURES" --mode copy --on-exist backup --yes --dry-run
else
  bash "$SRC_DIR/install.sh" --environment "$CLIENTS" --features "$FEATURES" --mode copy --on-exist backup --yes
fi

# Activate memory hooks/plugin if requested.
if [ -n "$ACTIVATE_TARGETS" ]; then
  if [ "$DRY_RUN" -eq 1 ]; then
    printf '[dry-run] Would activate automatic session memory for: %s\n' "$ACTIVATE_TARGETS"
  else
    # Pass explicit client names so Codex (NAMED_ONLY in register.py) is activated when selected.
    # shellcheck disable=SC2086
    python3 "$HOME/.config/mrcall-ai-kit/recall" on $ACTIVATE_TARGETS
  fi
fi

# Verify installed files and report status (works outside any Git repository).
KIT_GLOBAL="$HOME/.config/mrcall-ai-kit"
printf '\n── PA²S Verification ──\n'
if [ "$DRY_RUN" -eq 1 ]; then
  printf '  Dry-run completed; no files were written.\n'
  exit 0
fi

VERIFY_FAIL=0
check_path() {
  if [ -e "$1" ]; then
    printf '  ok   %s\n' "$1"
  else
    printf '  FAIL missing %s\n' "$1" >&2
    VERIFY_FAIL=1
  fi
}

if features_has doc-harness; then
  check_path "$KIT_GLOBAL/doc-check.py"
fi
if features_has memory; then
  check_path "$KIT_GLOBAL/recall"
fi
if features_has board; then
  check_path "$KIT_GLOBAL/board"
fi
if features_has dashboard; then
  check_path "$KIT_GLOBAL/dashboard"
fi
for c in $CLIENTS_SPACE; do
  case "$c" in
    claude)
      features_has memory && check_path "$HOME/.claude/commands/ai-new.md"
      features_has memory && check_path "$HOME/.claude/commands/ai-resume.md"
      features_has doc-harness && check_path "$HOME/.claude/commands/doc-start.md"
      features_has board && check_path "$HOME/.claude/skills/board/SKILL.md"
      ;;
    codex)
      features_has memory && check_path "$HOME/.agents/skills/ai-new/SKILL.md"
      features_has memory && check_path "$HOME/.agents/skills/ai-resume/SKILL.md"
      features_has doc-harness && check_path "$HOME/.agents/skills/doc-start/SKILL.md"
      features_has board && check_path "$HOME/.agents/skills/board/SKILL.md"
      ;;
    opencode)
      features_has memory && check_path "$HOME/.config/opencode/commands/ai-new.md"
      features_has memory && check_path "$HOME/.config/opencode/commands/ai-resume.md"
      features_has doc-harness && check_path "$HOME/.config/opencode/commands/doc-start.md"
      features_has board && check_path "$HOME/.config/opencode/skills/board/SKILL.md"
      ;;
  esac
done

CODEX_NEEDS_TRUST=0
if features_has memory && [ -f "$KIT_GLOBAL/memory/register.py" ]; then
  REG_REPORT="$(python3 - "$KIT_GLOBAL/memory/register.py" "$CLIENTS" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location('register', sys.argv[1])
reg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reg)
st = reg.state()
selected = sys.argv[2].split(',')
codex_trust_needed = 0
for client in selected:
    info = st.get(client, {})
    enabled = info.get('enabled', False)
    status = 'hooks active' if enabled else 'hooks dormant (on-demand skills/commands active)'
    print(f'  {client}: {status}')
    if client == 'codex' and enabled:
        for item in info.get('todo', []):
            if 'trust' in item.lower() and 'not verified' not in item.lower():
                codex_trust_needed = 1
print(f'__CODEX_TRUST__={codex_trust_needed}')
PY
)"
  printf '%s\n' "$REG_REPORT" | grep -v '^__CODEX_TRUST__='
  case "$REG_REPORT" in
    *"__CODEX_TRUST__=1"*) CODEX_NEEDS_TRUST=1 ;;
  esac
fi

[ "$VERIFY_FAIL" -eq 0 ] || die "verification failed: expected files are missing"

printf '\n── Next Steps ──\n'
printf '  1. Restart any open coding client session so it loads the new skills and commands.\n'
if [ "$CODEX_NEEDS_TRUST" -eq 1 ]; then
  printf '  2. Codex users: open Codex once, run /hooks, and trust the PA²S hooks so turn-end recording runs.\n'
  printf '  3. Try a handoff in any Git project:\n'
else
  printf '  2. Try a handoff in any Git project:\n'
fi
printf '     - Claude Code: /ai-new  ->  /clear  ->  /ai-resume\n'
printf '     - Codex:       $ai-new  ->  /new    ->  $ai-resume\n'
printf '     - Or ask your agent in plain language about an earlier session decision.\n'
printf '  To add project docs & review gates to a repo: /doc-create (Claude/OpenCode) or $doc-create (Codex).\n'
printf '  To uninstall later: curl -fsSL https://raw.githubusercontent.com/%s/%s/uninstall.sh | bash\n' "$PA2S_REPO" "$PA2S_REF"
