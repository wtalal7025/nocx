#!/usr/bin/env bash
# Refuse to ship when the release shader payload can differ from the build.
#
# Why this exists: linux/run.sh used to prefer target/shader-replace over
# bin/shader-replace. A checkout with both silently ran the stale build set,
# and Tester #1 ran 86 shaders when the release ships 87. Nothing caught it
# because nothing compared the two directories. run.sh now prefers bin/, and
# this check proves the two agree so they cannot drift apart again.
#
# The check is deliberately NOT "every shipped shader must be rebuildable".
# bin/shader-replace/0aa7934094794dbf.compute.dxil is a gathered binary with
# no .hlsl in shaders/replace/ - it is the AMD 1.2.3 mouth coherency barrier
# that fixes the torn-face glitch, credited to Larp/CNF/Jaxe/SousaTrashBin/
# iceboerg00. Demanding a source for it would fail a correct release. Files
# like that are listed in GATHERED below and are allowed to exist only in the
# payload.
#
# Usage:
#   linux/check-shaders.sh             # check and report
#   linux/check-shaders.sh --quiet     # only report problems
#
# Exit status: 0 when the payload and the build output agree, 1 when they
# disagree, 2 when a directory is missing or unreadable.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/common.sh"

REPO_ROOT="$(nocx_repo_root)"

QUIET=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --quiet|-q)
      QUIET=1
      shift
      ;;
    -h|--help)
      cat <<'EOF'
Usage: linux/check-shaders.sh [--quiet]

Fails when bin/shader-replace and target/shader-replace disagree.

Options:
  --quiet   Print nothing when the two sets agree
  -h, --help  Show this help message

Exit status: 0 agree, 1 disagree, 2 a directory is missing.
EOF
      exit 0
      ;;
    *)
      printf 'error: unknown option "%s" (try --help)\n' "$1" >&2
      exit 2
      ;;
  esac
done

say() { [[ "$QUIET" -eq 1 ]] || printf '%s\n' "$*"; }

PAYLOAD="$REPO_ROOT/bin/shader-replace"
BUILD="$REPO_ROOT/target/shader-replace"

# Gathered binaries: present in the payload on purpose, with no source in
# shaders/replace/. Add a name here only when a binary was collected from
# another build and cannot be produced by this tree.
GATHERED=(
  0aa7934094794dbf.compute.dxil
)

if [[ ! -d "$PAYLOAD" ]]; then
  printf 'error: release payload %s does not exist\n' "$PAYLOAD" >&2
  exit 2
fi

# A tarball has no target/ tree at all: there is nothing to diverge from, so
# the payload alone is the answer.
if [[ ! -d "$BUILD" ]]; then
  say "build output absent - nothing to compare against."
  say "OK: payload is the only shader set present."
  exit 0
fi

list() { find "$1" -maxdepth 1 -name '*.dxil' -printf '%f\n' | sort; }

mapfile -t PAYLOAD_FILES < <(list "$PAYLOAD")
mapfile -t BUILD_FILES < <(list "$BUILD")

if [[ "${#PAYLOAD_FILES[@]}" -eq 0 ]]; then
  printf 'error: %s contains no .dxil files\n' "$PAYLOAD" >&2
  exit 2
fi

is_gathered() {
  local name="$1" g
  for g in "${GATHERED[@]}"; do
    [[ "$name" == "$g" ]] && return 0
  done
  return 1
}

FAILED=0

# 1) The payload must not be missing anything the build produces. A shader
#    that exists in target/ but not in bin/ means run.sh's fallback would
#    silently hand users a different set.
missing_from_payload=()
for f in "${BUILD_FILES[@]}"; do
  [[ -n "$f" ]] || continue
  if ! printf '%s\n' "${PAYLOAD_FILES[@]}" | grep -qxF "$f"; then
    missing_from_payload+=("$f")
  fi
done

if [[ "${#missing_from_payload[@]}" -gt 0 ]]; then
  FAILED=1
  printf 'error: %d shader(s) are in target/shader-replace but NOT in the release payload:\n' \
    "${#missing_from_payload[@]}" >&2
  for f in "${missing_from_payload[@]}"; do
    printf '  %s\n' "$f" >&2
  done
  printf 'The payload is missing files the build makes. Re-stage bin/shader-replace.\n' >&2
fi

# 2) The payload may hold extra files only when they are known gathered
#    binaries. An unknown extra is how a stale or wrong file gets shipped.
unknown_extra=()
for f in "${PAYLOAD_FILES[@]}"; do
  [[ -n "$f" ]] || continue
  if ! printf '%s\n' "${BUILD_FILES[@]}" | grep -qxF "$f"; then
    is_gathered "$f" || unknown_extra+=("$f")
  fi
done

if [[ "${#unknown_extra[@]}" -gt 0 ]]; then
  FAILED=1
  printf 'error: %d shader(s) are in the release payload with no source and no allowlist entry:\n' \
    "${#unknown_extra[@]}" >&2
  for f in "${unknown_extra[@]}"; do
    printf '  %s\n' "$f" >&2
  done
  printf 'If one of these is a deliberately gathered binary, add it to GATHERED\n' >&2
  printf 'in %s with a comment saying where it came from.\n' "$0" >&2
fi

# 3) A file present in both must be the same bytes. A name match with
#    different content is the worst case: nothing looks wrong and the game
#    runs the wrong shader.
changed=()
for f in "${PAYLOAD_FILES[@]}"; do
  [[ -n "$f" ]] || continue
  if [[ -f "$BUILD/$f" ]]; then
    if ! cmp -s "$PAYLOAD/$f" "$BUILD/$f"; then
      changed+=("$f")
    fi
  fi
done

if [[ "${#changed[@]}" -gt 0 ]]; then
  FAILED=1
  printf 'error: %d shader(s) differ in content between the payload and the build:\n' \
    "${#changed[@]}" >&2
  for f in "${changed[@]}"; do
    printf '  %s\n' "$f" >&2
  done
fi

say "payload: ${#PAYLOAD_FILES[@]} shaders in bin/shader-replace"
say "build:   ${#BUILD_FILES[@]} shaders in target/shader-replace"
say "allowlisted gathered binaries: ${GATHERED[*]}"

if [[ "$FAILED" -eq 0 ]]; then
  say "OK: the release payload and the build output agree."
  exit 0
fi

printf '\nThese two sets must not differ: run.sh prefers bin/ when both exist,\n' >&2
printf 'so a divergence ships a shader set nobody tested.\n' >&2
exit 1
