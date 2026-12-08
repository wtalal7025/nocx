#!/usr/bin/env bash
# Keep the shader sets from drifting apart.
#
# Why this exists: linux/run.sh used to prefer target/shader-replace over
# bin/shader-replace. A checkout with both silently ran the stale build set,
# and Tester #1 ran 86 shaders when the release ships 87. Nothing caught it
# because nothing compared the directories. run.sh now prefers bin/, and this
# check proves the sets agree so they cannot drift apart again.
#
# Three relationships are checked, and only the ones whose directories are
# present:
#
#   sources  <-> build    every .hlsl in shaders/replace/ has a compiled
#                         .dxil in target/, and vice versa. Catches a stale
#                         or partial build. This is the part CI can see,
#                         because bin/ is gitignored and never reaches a
#                         clean checkout.
#   build    <-> payload  bin/ must not lack anything the build makes, must
#                         not add anything unexplained, and must hold the same
#                         bytes for the names they share.
#   gathered               a payload file with no source is allowed only when
#                         it is listed in GATHERED.
#
# The check is deliberately NOT "every shipped shader must be rebuildable".
# bin/shader-replace/0aa7934094794dbf.compute.dxil is a gathered binary with
# no .hlsl in shaders/replace/ - it is the AMD 1.2.3 mouth coherency barrier
# that fixes the torn-face glitch, collected from an upstream build. Demanding
# a source for it would fail a correct release.
#
# Usage:
#   linux/check-shaders.sh             # check and report
#   linux/check-shaders.sh --quiet     # only report problems
#
# Exit status: 0 when everything that can be compared agrees, 1 when something
# disagrees, 2 when there is nothing to compare at all.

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

Fails when the shader sources, the build output and the release payload
disagree. Only the comparisons whose directories exist are run.

Options:
  --quiet     Print nothing when everything agrees
  -h, --help  Show this help message

Exit status: 0 agree, 1 disagree, 2 nothing to compare.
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

SOURCES="$REPO_ROOT/shaders/replace"
PAYLOAD="$REPO_ROOT/bin/shader-replace"
BUILD="$REPO_ROOT/target/shader-replace"

# Gathered binaries: present in the payload on purpose, with no source in
# shaders/replace/. Add a name here only when a binary was collected from
# another build and cannot be produced by this tree.
GATHERED=(
  0aa7934094794dbf.compute.dxil
)

is_gathered() {
  local name="$1" g
  for g in "${GATHERED[@]}"; do
    [[ "$name" == "$g" ]] && return 0
  done
  return 1
}

FAILED=0
COMPARED=0

# Names without an extension, so a .hlsl source and its .dxil compare equal.
source_names() {
  find "$SOURCES" -maxdepth 1 -name '*.hlsl' -printf '%f\n' 2>/dev/null \
    | sed 's/\.hlsl$//' | sort
}
dxil_names() {
  find "$1" -maxdepth 1 -name '*.dxil' -printf '%f\n' 2>/dev/null | sort
}

# --- sources <-> build -----------------------------------------------------
if [[ -d "$SOURCES" && -d "$BUILD" ]]; then
  COMPARED=1
  mapfile -t SRC < <(source_names)
  mapfile -t BLD < <(dxil_names "$BUILD" | sed 's/\.dxil$//')

  if [[ "${#SRC[@]}" -eq 0 ]]; then
    printf 'error: %s contains no .hlsl files\n' "$SOURCES" >&2
    exit 2
  fi

  unbuilt=()
  for s in "${SRC[@]}"; do
    [[ -n "$s" ]] || continue
    printf '%s\n' "${BLD[@]}" | grep -qxF "$s" || unbuilt+=("$s.hlsl")
  done
  if [[ "${#unbuilt[@]}" -gt 0 ]]; then
    FAILED=1
    printf 'error: %d shader source(s) have no compiled output in target/shader-replace:\n' \
      "${#unbuilt[@]}" >&2
    for f in "${unbuilt[@]}"; do printf '  %s\n' "$f" >&2; done
    printf 'The build is stale or partial. Rebuild with linux/build.sh.\n' >&2
  fi

  orphan=()
  for b in "${BLD[@]}"; do
    [[ -n "$b" ]] || continue
    printf '%s\n' "${SRC[@]}" | grep -qxF "$b" || orphan+=("$b.dxil")
  done
  if [[ "${#orphan[@]}" -gt 0 ]]; then
    FAILED=1
    printf 'error: %d compiled shader(s) in target/shader-replace have no source:\n' \
      "${#orphan[@]}" >&2
    for f in "${orphan[@]}"; do printf '  %s\n' "$f" >&2; done
    printf 'target/ holds output from sources that no longer exist. Rebuild.\n' >&2
  fi

  say "sources: ${#SRC[@]} .hlsl in shaders/replace"
  say "build:   ${#BLD[@]} .dxil in target/shader-replace"
  [[ "$FAILED" -eq 0 ]] && say "  sources and build output agree"
fi

# --- build <-> payload -----------------------------------------------------
# Only when both exist. A clean checkout has no bin/ (it is gitignored), and a
# release tarball has no target/, so neither alone can be compared.
#
# One exception, added 2026-12-08: 0aa7934094794dbf.compute.dxil is now tracked
# in git on its own, because no build can produce it and a clone needs the face
# fix. That makes bin/shader-replace/ exist in a clean checkout holding ONLY
# gathered binaries - 1 file against 86 in the build. Comparing those as if they
# were a release payload fails CI on a correct tree. A payload with no
# build-produced shader at all is a checkout, not a payload, so skip it and
# compare sources <-> build instead.
payload_is_gathered_only=0
if [[ -d "$PAYLOAD" && -d "$BUILD" ]]; then
  for f in $(dxil_names "$PAYLOAD"); do
    is_gathered "$f" || { payload_is_gathered_only=0; break; }
    payload_is_gathered_only=1
  done
fi

if [[ -d "$PAYLOAD" && -d "$BUILD" && "$payload_is_gathered_only" -eq 1 ]]; then
  COMPARED=1
  count=$(dxil_names "$PAYLOAD" | wc -l)
  say "payload: $count gathered .dxil in bin/shader-replace"
  say "  this is a git checkout, not a release payload - nothing to compare"
elif [[ -d "$PAYLOAD" && -d "$BUILD" ]]; then
  COMPARED=1
  mapfile -t PAYLOAD_FILES < <(dxil_names "$PAYLOAD")
  mapfile -t BUILD_FILES < <(dxil_names "$BUILD")

  if [[ "${#PAYLOAD_FILES[@]}" -eq 0 ]]; then
    printf 'error: %s contains no .dxil files\n' "$PAYLOAD" >&2
    exit 2
  fi

  # The payload must not be missing anything the build produces: run.sh's
  # fallback would otherwise silently hand users a different set.
  missing_from_payload=()
  for f in "${BUILD_FILES[@]}"; do
    [[ -n "$f" ]] || continue
    printf '%s\n' "${PAYLOAD_FILES[@]}" | grep -qxF "$f" || missing_from_payload+=("$f")
  done
  if [[ "${#missing_from_payload[@]}" -gt 0 ]]; then
    FAILED=1
    printf 'error: %d shader(s) are in target/shader-replace but NOT in the release payload:\n' \
      "${#missing_from_payload[@]}" >&2
    for f in "${missing_from_payload[@]}"; do printf '  %s\n' "$f" >&2; done
    printf 'Re-stage bin/shader-replace from the build output.\n' >&2
  fi

  # An extra file in the payload is how a stale or wrong shader ships.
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
    for f in "${unknown_extra[@]}"; do printf '  %s\n' "$f" >&2; done
    printf 'If one is a deliberately gathered binary, add it to GATHERED in\n' >&2
    printf '%s with a comment saying where it came from.\n' "$0" >&2
  fi

  # A name match with different bytes is the worst case: nothing looks wrong
  # and the game runs the wrong shader.
  changed=()
  for f in "${PAYLOAD_FILES[@]}"; do
    [[ -n "$f" ]] || continue
    if [[ -f "$BUILD/$f" ]] && ! cmp -s "$PAYLOAD/$f" "$BUILD/$f"; then
      changed+=("$f")
    fi
  done
  if [[ "${#changed[@]}" -gt 0 ]]; then
    FAILED=1
    printf 'error: %d shader(s) differ in content between the payload and the build:\n' \
      "${#changed[@]}" >&2
    for f in "${changed[@]}"; do printf '  %s\n' "$f" >&2; done
  fi

  say "payload: ${#PAYLOAD_FILES[@]} .dxil in bin/shader-replace"
  say "allowlisted gathered binaries: ${GATHERED[*]}"
  [[ "$FAILED" -eq 0 ]] && say "  build output and release payload agree"
elif [[ -d "$PAYLOAD" ]]; then
  # A release tarball: bin/ is the whole payload and there is no build output
  # to compare it against, so there is nothing that could have drifted.
  COMPARED=1
  count=$(dxil_names "$PAYLOAD" | wc -l)
  if [[ "$count" -eq 0 ]]; then
    printf 'error: %s contains no .dxil files\n' "$PAYLOAD" >&2
    exit 2
  fi
  say "payload: $count .dxil in bin/shader-replace"
  say "  no build output present - nothing to compare it against"
fi

if [[ "$COMPARED" -eq 0 ]]; then
  printf 'error: nothing to compare - neither %s nor %s exists.\n' "$PAYLOAD" "$BUILD" >&2
  printf 'Build first with linux/build.sh, or run this inside a release package.\n' >&2
  exit 2
fi

if [[ "$FAILED" -eq 0 ]]; then
  say "OK: every shader set that could be compared agrees."
  exit 0
fi

printf '\nThese sets must not differ: run.sh prefers bin/ when both exist,\n' >&2
printf 'so a divergence ships a shader set nobody tested.\n' >&2
exit 1
