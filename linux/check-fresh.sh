#!/usr/bin/env bash
# Refuse to ship a binary that is older than the source it was built from.
#
# Why this exists: v0.0.1 shipped a nocx.exe built at 03:43 while the keycap
# code was written at 11:31-11:40 the same day. The code was correct on disk
# and never reached users, because nothing compared the two. This check
# compares them, and fails loudly instead of packing a stale binary.
#
# Usage:
#   linux/check-fresh.sh                    # check the release binary
#   linux/check-fresh.sh --profile diag     # check the diag binary
#   linux/check-fresh.sh --quiet            # only report problems
#
# Exit status: 0 when the binary is at least as new as every source file it
# is built from, 1 when it is stale, 2 when the binary is missing.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/common.sh"

REPO_ROOT="$(nocx_repo_root)"

PROFILE="release"
QUIET=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --profile)
      if [[ $# -lt 2 ]]; then
        printf 'error: --profile requires an argument.\n' >&2
        exit 2
      fi
      PROFILE="$2"
      shift 2
      ;;
    --quiet|-q)
      QUIET=1
      shift
      ;;
    -h|--help)
      cat <<'EOF'
Usage: linux/check-fresh.sh [--profile <name>] [--quiet]

Fails when nocx.exe is older than any source file it is built from.

Options:
  --profile <name>  Binary profile to check: release (default), diag, tracy
  --quiet           Print nothing when the binary is fresh
  -h, --help        Show this help message

Exit status: 0 fresh, 1 stale, 2 binary missing.
EOF
      exit 0
      ;;
    *)
      printf 'error: unknown option "%s" (try --help)\n' "$1" >&2
      exit 2
      ;;
  esac
done

case "$PROFILE" in
  release|diag|tracy) ;;
  *)
    printf 'error: invalid profile "%s" (expected release, diag, or tracy)\n' "$PROFILE" >&2
    exit 2
    ;;
esac

say() { [[ "$QUIET" -eq 1 ]] || printf '%s\n' "$*"; }

BIN="$REPO_ROOT/target/x86_64-pc-windows-msvc/$PROFILE/nocx.exe"
# A release package keeps the binary beside linux/, with no target/ tree.
if [[ ! -f "$BIN" && -f "$REPO_ROOT/bin/nocx.exe" ]]; then
  BIN="$REPO_ROOT/bin/nocx.exe"
fi

if [[ ! -f "$BIN" ]]; then
  printf 'error: nocx.exe not found at %s\n' "$BIN" >&2
  printf 'Build it first with: %s/build.sh\n' "$SCRIPT_DIR" >&2
  exit 2
fi

# What the binary is built from: every Rust source, the shader sources and
# their includes, the manifests, and the build script that compiles them.
# Runtime payloads under bin/ are inputs, not sources, so they are not here.
mapfile -t SOURCES < <(
  find "$REPO_ROOT/crates" "$REPO_ROOT/apps" \
    \( -name '*.rs' -o -name 'Cargo.toml' \) -type f 2>/dev/null
  find "$REPO_ROOT/shaders" -type f \( -name '*.hlsl' -o -name '*.hlsli' -o -name '*.h' \) 2>/dev/null
  printf '%s\n' "$REPO_ROOT/Cargo.toml" "$REPO_ROOT/Cargo.lock"
)
# Drop anything that does not exist (Cargo.lock is absent in some checkouts).
SOURCES=("${SOURCES[@]}")
existing=()
for src in "${SOURCES[@]}"; do
  [[ -n "$src" && -f "$src" ]] && existing+=("$src")
done

if [[ "${#existing[@]}" -eq 0 ]]; then
  printf 'error: no source files found under %s - is this the right tree?\n' "$REPO_ROOT" >&2
  exit 2
fi

BIN_TIME="$(date -r "$BIN" +%s)"
STALE=()
for src in "${existing[@]}"; do
  if [[ "$(date -r "$src" +%s)" -gt "$BIN_TIME" ]]; then
    STALE+=("${src#"$REPO_ROOT"/}")
  fi
done

# A git checkout stamps every file it writes with the time of the checkout,
# so a freshly cloned or switched tree looks stale even when the binary was
# built from exactly this content. When the tree is a git work tree, trust
# content over mtime: a source is only stale if it differs from the commit
# the binary was built from.
BUILT_FROM=""
if git -C "$REPO_ROOT" rev-parse --git-dir >/dev/null 2>&1; then
  # The commit the binary's build is recorded against, if we ever wrote one.
  if [[ -f "$REPO_ROOT/target/.nocx-built-from" ]]; then
    BUILT_FROM="$(<"$REPO_ROOT/target/.nocx-built-from")"
    if git -C "$REPO_ROOT" cat-file -e "$BUILT_FROM^{commit}" 2>/dev/null; then
      filtered=()
      for src in "${STALE[@]}"; do
        if git -C "$REPO_ROOT" diff --quiet "$BUILT_FROM" -- "$src" 2>/dev/null; then
          continue  # same content as the commit that was built: not stale
        fi
        filtered+=("$src")
      done
      STALE=("${filtered[@]}")
    else
      BUILT_FROM=""  # unknown commit: fall back to mtime
    fi
  fi
fi

say "binary:  ${BIN#"$REPO_ROOT"/}  ($(date -r "$BIN" '+%Y-%m-%d %H:%M:%S'))"
say "sources: ${#existing[@]} files checked"
[[ -n "$BUILT_FROM" ]] && say "built from commit: ${BUILT_FROM:0:12}"

if [[ "${#STALE[@]}" -eq 0 ]]; then
  say "OK: the binary is at least as new as every source file."
  exit 0
fi

printf 'error: nocx.exe is STALE - %d source file(s) are newer than it:\n' "${#STALE[@]}" >&2
for src in "${STALE[@]}"; do
  printf '  %s  %s\n' "$(date -r "$REPO_ROOT/$src" '+%H:%M:%S')" "$src" >&2
done
printf '\nThe binary does not contain these changes. Rebuild before packing:\n' >&2
printf '  %s/build.sh --%s\n' "$SCRIPT_DIR" "$PROFILE" >&2
exit 1
