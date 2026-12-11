#!/usr/bin/env bash
# Build the release tarball users download.
#
# Why this exists: v0.0.1 to v0.0.3 were packed by hand. Nothing recorded how,
# so the layout could not be reproduced or checked, and a tarball could ship a
# binary older than the source it was built from. This script is the layout,
# and it refuses to pack anything stale.
#
# What goes in, matching the published v0.0.3 archive:
#   bin/        the built nocx.exe plus the XeSS, FSR and shader payloads
#   launcher/   the pre-launch settings window
#   linux/      run.sh, setup.sh, build.sh and the checks
#   release/    the Windows launcher and its licences
#   README.md, CHANGELOG.md, CONTRIBUTING.md, LICENSE, .nocx-root
#
# What stays out: crates/, apps/, shaders/, target/ and the rest of the source.
# A user unpacking the tarball does not need them, and target/ in particular
# is what made run.sh pick a stale shader set before it preferred bin/.
#
# Usage:
#   linux/package.sh --version 0.0.4   # pack a named version
#   linux/package.sh --version 0.0.4 --out DIR
#
# The version is required: the workspace version in Cargo.toml was never
# bumped for a release, so it cannot be trusted as a default.
#
# Exit status: 0 packed, 1 something is missing or stale, 2 bad usage.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/common.sh"

REPO_ROOT="$(nocx_repo_root)"

VERSION=""
OUT_DIR="$REPO_ROOT/dist"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version)
      [[ $# -ge 2 ]] || { printf 'error: --version requires an argument\n' >&2; exit 2; }
      VERSION="$2"
      shift 2
      ;;
    --out)
      [[ $# -ge 2 ]] || { printf 'error: --out requires an argument\n' >&2; exit 2; }
      OUT_DIR="$2"
      shift 2
      ;;
    -h|--help)
      cat <<'EOF'
Usage: linux/package.sh --version <x.y.z> [--out <dir>]

Builds the release tarball and its SHA256SUMS.

Options:
  --version <x.y.z>  Version to name the archive after (required)
  --out <dir>        Directory to write into (default: dist/)
  -h, --help         Show this help message

Exit status: 0 packed, 1 missing or stale input, 2 bad usage.
EOF
      exit 0
      ;;
    *)
      printf 'error: unknown option "%s" (try --help)\n' "$1" >&2
      exit 2
      ;;
  esac
done

if [[ -z "$VERSION" ]]; then
  # The workspace version was never bumped for a release (it still reads
  # 0.0.1 while v0.0.3 shipped), so it is not a reliable source. Require the
  # version rather than silently packing one nobody chose.
  printf 'error: --version is required.\n' >&2
  printf 'The workspace version is not kept in step with releases, so it is\n' >&2
  printf 'not used as a default. Name the release explicitly:\n' >&2
  printf '  linux/package.sh --version 0.0.4\n' >&2
  exit 2
fi

# The unpacked directory is `nocx-v<version>`, which is what the README tells
# users to `cd` into. The archive file keeps the platform suffix. These must
# stay separate: an earlier draft named the directory after the archive and
# broke every `cd nocx-v<version>` in the README.
NAME="nocx-v${VERSION}"
STAGE="$OUT_DIR/$NAME"
TARBALL="$OUT_DIR/${NAME}-linux-x86_64.tar.gz"

# --- refuse to pack anything missing or stale ------------------------------
fail() { printf 'error: %s\n' "$*" >&2; exit 1; }

[[ -f "$REPO_ROOT/bin/nocx.exe" ]] || fail "bin/nocx.exe is missing. Build it, then stage it:
  bash linux/build.sh
  cp target/x86_64-pc-windows-msvc/release/nocx.exe bin/nocx.exe"
[[ -d "$REPO_ROOT/bin/shader-replace" ]] || fail "bin/shader-replace is missing; the release needs the shader payload"
[[ -d "$REPO_ROOT/bin/xess" ]] || fail "bin/xess is missing; the release needs the XeSS payload"
[[ -d "$REPO_ROOT/bin/fsr" ]] || fail "bin/fsr is missing; the release needs the FSR payload"
[[ -f "$REPO_ROOT/launcher/nocx-launcher" ]] || fail "launcher/nocx-launcher is missing"

# The two checks that would have caught the v0.0.3 defects.
printf 'checking the binary is no older than its source...\n'
if ! bash "$SCRIPT_DIR/check-fresh.sh" --quiet; then
  fail "the binary is stale. Rebuild, re-stage bin/nocx.exe, then pack again."
fi
# check-fresh compares the build output with its source; the tarball takes
# bin/'s copy, which can still be an earlier release's.
BUILT="$REPO_ROOT/target/x86_64-pc-windows-msvc/release/nocx.exe"
if [[ -f "$BUILT" ]] && ! cmp -s "$BUILT" "$REPO_ROOT/bin/nocx.exe"; then
  fail "bin/nocx.exe is not the build in target/. Stage it:
  cp target/x86_64-pc-windows-msvc/release/nocx.exe bin/nocx.exe"
fi
printf 'checking the shader sets agree...\n'
if ! bash "$SCRIPT_DIR/check-shaders.sh" --quiet; then
  fail "the shader payload and the build output disagree."
fi

# --- stage ----------------------------------------------------------------
rm -rf "$STAGE"
mkdir -p "$STAGE"

printf 'staging %s...\n' "$NAME"
cp -a "$REPO_ROOT/bin" "$STAGE/bin"
# HelixSR's FSR drop-in is a third party's binary kept for A/B runs, with this machine's log in it.
rm -rf "$STAGE/bin/fsr-hlx"
cp -a "$REPO_ROOT/launcher" "$STAGE/launcher"
cp -a "$REPO_ROOT/release" "$STAGE/release"
# The launcher's About page reads it; a package has no git history.
printf 'v%s\n' "$VERSION" > "$STAGE/VERSION"

# The Windows launcher is an upstream leftover: nothing on Linux references it
# and its update check points at a third-party server, so it must not reach
# users. It stays on disk (gitignored) in case it is ever wanted again.
rm -f "$STAGE/release/nocx.ps1"

mkdir -p "$STAGE/linux"
# Only the scripts a user runs. The build script is included so a user can
# rebuild the layer from a checkout without hunting for it.
for f in common.sh run.sh setup.sh build.sh check-fresh.sh check-shaders.sh package.sh config.example.env; do
  [[ -f "$REPO_ROOT/linux/$f" ]] || continue
  cp -a "$REPO_ROOT/linux/$f" "$STAGE/linux/$f"
done

for f in README.md CHANGELOG.md CONTRIBUTING.md LICENSE .nocx-root; do
  [[ -f "$REPO_ROOT/$f" ]] || fail "$f is missing from the repository root"
  cp -a "$REPO_ROOT/$f" "$STAGE/$f"
done

# A tarball must never carry a build tree or a source tree: run.sh used to
# prefer target/shader-replace, and shipping one would reintroduce that.
if [[ -e "$STAGE/target" || -e "$STAGE/crates" ]]; then
  fail "the staged tree contains target/ or crates/; it must not"
fi

# Python bytecode from a launcher that has been run is not part of the release.
find "$STAGE" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
find "$STAGE" -name '*.pyc' -delete 2>/dev/null || true

# --- pack -----------------------------------------------------------------
printf 'packing...\n'
tar -czf "$TARBALL" -C "$OUT_DIR" "$NAME"

# The checksum file is what the README tells users to verify against, so it
# is written from the archive that was actually produced.
( cd "$OUT_DIR" && sha256sum "$(basename "$TARBALL")" > SHA256SUMS )

rm -rf "$STAGE"

size="$(du -h "$TARBALL" | cut -f1)"
printf '\n%s  %s\n' "$size" "$TARBALL"
printf '%s\n' "$(cat "$OUT_DIR/SHA256SUMS")"
printf '\nVerify with:\n  (cd %s && sha256sum -c SHA256SUMS)\n' "$OUT_DIR"
