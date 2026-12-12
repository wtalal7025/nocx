#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SCRIPT_PATH="$SCRIPT_DIR/$(basename "${BASH_SOURCE[0]}")"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/common.sh"

REPO_ROOT="$(nocx_repo_root)"
nocx_load_config "$REPO_ROOT"

DRY_RUN=0
RUN_SETUP=0
NO_TAIL=0
PRINT_ENV=0
PROFILE="release"
GAME_ARG=""
CONSOLE=""
FSR_PAYLOAD=""
CARD_BUDGET=""
STREAM_BUDGET=""
PASS_ARGS=()

usage() {
  cat <<'EOF'
Usage: linux/run.sh [options] [game_exe_or_dir] [-- extra nocx args...]

Launch an Xbox Series title via nocx.exe inside Proton (umu-run).

Options:
  --dry-run                Prepare without passing --execute to nocx.exe
  --setup                  Run linux/setup.sh before launching
  --profile <name>         Binary profile: release (default), diag, or tracy
  --console <model>        Console model the title sees: series-x (default) or
                           series-s. Series S reports 8 GB of card memory and
                           draws at 1080p; use it on a card with less than the
                           10 GB Series X reports. NOCX_CONSOLE in linux.env
                           sets the same thing when this is not given.
  --gpu <auto|nvidia|amd>  Override GPU vendor detection
  --fsr-payload <amd|hlx>  Which FidelityFX upscaler library the FSR folder
                           holds: amd (bin/fsr, the default) or hlx
                           (bin/fsr-hlx: HelixSR's HLX FSR 4 drop-in, with
                           AMD's own kept beside it as the .amd.dll it
                           falls back to). Overrides NOCX_FSR_PATH.
  --card-budget <MB>       The card memory the layer goes by, in MB, where it
                           is lower than the system's: to measure a small
                           card on a large one (8192 for 8 GB). Passed on as
                           `nocx run --card-budget`.
  --stream-budget <MB>     The title's streamed-memory budget in MB, in place
                           of the one it sets for the console it sees (lower
                           only). Passed on as `nocx run --stream-budget`.
  --no-tail                Do not stream play.log to stdout while running
  --print-env              Print resolved environment and command, then exit
  -h, --help               Show this help message
EOF
}

ORIG_ARGS=("$@")
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --setup)
      RUN_SETUP=1
      shift
      ;;
    --profile)
      if [[ $# -lt 2 ]]; then
        printf 'error: --profile requires an argument.\n' >&2
        exit 1
      fi
      PROFILE="$2"
      shift 2
      ;;
    --console)
      if [[ $# -lt 2 ]]; then
        printf 'error: --console requires an argument (series-x or series-s).\n' >&2
        exit 1
      fi
      CONSOLE="$2"
      shift 2
      ;;
    --gpu)
      if [[ $# -lt 2 ]]; then
        printf 'error: --gpu requires auto, nvidia, or amd.\n' >&2
        exit 1
      fi
      export NOCX_LINUX_GPU="$2"
      shift 2
      ;;
    --fsr-payload)
      if [[ $# -lt 2 ]]; then
        printf 'error: --fsr-payload requires amd or hlx.\n' >&2
        exit 1
      fi
      FSR_PAYLOAD="$2"
      shift 2
      ;;
    --card-budget|--stream-budget)
      if [[ $# -lt 2 ]]; then
        printf 'error: %s requires a number of MB.\n' "$1" >&2
        exit 1
      fi
      if [[ ! "$2" =~ ^[0-9]+$ ]] || [[ "$2" -eq 0 ]]; then
        printf 'error: %s takes a whole number of MB above zero, not "%s".\n' "$1" "$2" >&2
        exit 1
      fi
      if [[ "$1" == "--card-budget" ]]; then
        CARD_BUDGET="$2"
      else
        STREAM_BUDGET="$2"
      fi
      shift 2
      ;;
    --no-tail)
      NO_TAIL=1
      shift
      ;;
    --print-env)
      PRINT_ENV=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      PASS_ARGS+=("$@")
      break
      ;;
    -*)
      PASS_ARGS+=("$1")
      shift
      ;;
    *)
      if [[ -z "$GAME_ARG" ]]; then
        GAME_ARG="$1"
      else
        PASS_ARGS+=("$1")
      fi
      shift
      ;;
  esac
done

case "$PROFILE" in
  release|diag|tracy) ;;
  *)
    printf 'error: invalid profile "%s" (expected release, diag, or tracy).\n' "$PROFILE" >&2
    exit 1
    ;;
esac

# Which FidelityFX upscaler library the FSR folder holds. `amd`: bin/fsr, AMD's
# own. `hlx`: bin/fsr-hlx, HelixSR's HLX FSR 4 drop-in (`HLX-FSR4/
# amd_fidelityfx_upscaler_dx12.dll`, 58,185,808 B) with AMD's own beside it as
# `amd_fidelityfx_upscaler_dx12.amd.dll`, which HLX lists after its own and
# falls back to when it cannot start. Same loader, same five exports, so
# nocx-gpu::ffx needs no change: only the folder differs.
#
# WHY A FOLDER AND NOT AN OVERWRITE: the two libraries are the A/B of the
# frame-rate measurement, and a run that overwrote bin/fsr could not be
# compared against one that did not. Neither folder is read unless it is
# named, so an absent bin/fsr-hlx costs nothing.
FSR_DIR_NAME="fsr"
case "${FSR_PAYLOAD,,}" in
  "") ;;
  amd) FSR_DIR_NAME="fsr" ;;
  hlx) FSR_DIR_NAME="fsr-hlx" ;;
  *)
    printf 'error: invalid --fsr-payload "%s" (expected amd or hlx).\n' "$FSR_PAYLOAD" >&2
    exit 1
    ;;
esac

# `--console` names the clap value; NOCX_CONSOLE carries the launcher's own
# spelling (`series_s`). Both are accepted so neither has to know the other's.
CONSOLE="${CONSOLE:-${NOCX_CONSOLE:-}}"
if [[ -n "$CONSOLE" ]]; then
  case "${CONSOLE,,}" in
    series-x|series_x) CONSOLE="series-x" ;;
    series-s|series_s) CONSOLE="series-s" ;;
    *)
      printf 'error: invalid console "%s" (expected series-x or series-s).\n' "$CONSOLE" >&2
      exit 1
      ;;
  esac
  # Already passed through `--`: passing it twice makes clap reject the run.
  for arg in "${PASS_ARGS[@]}"; do
    if [[ "$arg" == "--console" || "$arg" == --console=* ]]; then
      printf 'warning: --console given twice; using "%s".\n' "$CONSOLE" >&2
      CONSOLE=""
      break
    fi
  done
fi

if [[ "$RUN_SETUP" -eq 1 && "$PRINT_ENV" -eq 0 ]]; then
  "$SCRIPT_DIR/setup.sh"
fi

if [[ "$PRINT_ENV" -eq 0 ]] && ! command -v umu-run >/dev/null 2>&1; then
  nocx_reexec_in_nix "$REPO_ROOT" "$SCRIPT_PATH" "${ORIG_ARGS[@]}" || true
  printf 'error: umu-run is required to launch nocx under Proton.\n' >&2
  printf 'Install umu-launcher or run: nix develop "path:%s"\n' "$REPO_ROOT" >&2
  exit 1
fi

GAME_INPUT="${GAME_ARG:-${NOCX_GAME_EXE:-}}"
if [[ -z "$GAME_INPUT" ]]; then
  printf 'error: no game executable specified.\n' >&2
  printf 'Pass /path/to/game_scarlett_master.exe or set NOCX_GAME_EXE in ~/.config/nocx/linux.env.\n' >&2
  exit 1
fi

if [[ -d "$GAME_INPUT" ]]; then
  if [[ -f "$GAME_INPUT/game_scarlett_master.exe" ]]; then
    GAME_EXE="$GAME_INPUT/game_scarlett_master.exe"
  elif [[ -f "$GAME_INPUT/game/game_scarlett_master.exe" ]]; then
    GAME_EXE="$GAME_INPUT/game/game_scarlett_master.exe"
  else
    printf 'error: could not find game_scarlett_master.exe inside directory "%s".\n' "$GAME_INPUT" >&2
    exit 1
  fi
else
  GAME_EXE="$GAME_INPUT"
fi

if [[ ! -f "$GAME_EXE" ]]; then
  printf 'error: game executable not found: %s\n' "$GAME_EXE" >&2
  exit 1
fi
GAME_EXE="$(nocx_abspath "$GAME_EXE")"
GAME_DIR="$(dirname "$GAME_EXE")"

NOCX_EXE="$REPO_ROOT/target/x86_64-pc-windows-msvc/$PROFILE/nocx.exe"
if [[ ! -f "$NOCX_EXE" && -f "$REPO_ROOT/bin/nocx.exe" ]]; then
  # Release package layout: prebuilt binary beside the linux/ folder.
  NOCX_EXE="$REPO_ROOT/bin/nocx.exe"
fi
# Another build of nocx.exe (a diagnostics one in its own target folder) without replacing this one.
[[ -n "${NOCX_EXE_PATH:-}" ]] && NOCX_EXE="$NOCX_EXE_PATH"
if [[ ! -f "$NOCX_EXE" ]]; then
  printf 'error: nocx.exe not found at %s\n' "$NOCX_EXE" >&2
  printf 'Build it first with: %s/build.sh%s, or use a release package (bin/nocx.exe).\n' "$SCRIPT_DIR" "$([[ "$PROFILE" == "release" ]] || printf ' --%s' "$PROFILE")" >&2
  exit 1
fi

PROTON_DIR="$(nocx_find_proton || true)"
if [[ -z "$PROTON_DIR" ]]; then
  printf 'error: no Steam Proton installation found. Set PROTONPATH=/path/to/proton.\n' >&2
  exit 1
fi

if [[ ! -f "$WINEPREFIX/pfx/system.reg" ]]; then
  printf 'warning: Proton prefix %s is not initialized yet; run %s/setup.sh first for best results.\n' "$WINEPREFIX" "$SCRIPT_DIR" >&2
elif nocx_has_old_d3dcompiler; then
  printf 'warning: d3dcompiler_47.dll is an outdated 2013 version; run %s/setup.sh to update it for host ray tracing.\n' "$SCRIPT_DIR" >&2
elif ! nocx_has_native_d3dcompiler; then
  printf 'warning: native d3dcompiler_47.dll is not installed in %s/pfx; host ray tracing will stay disabled until %s/setup.sh runs.\n' "$WINEPREFIX" "$SCRIPT_DIR" >&2
fi

if [[ -n "${NOCX_RESOLUTION:-}" ]]; then
  if [[ "$CONSOLE" == "series-s" ]]; then
    printf 'note: NOCX_RESOLUTION=%s is set; a Series S run draws at 1080p by default.\n' "$NOCX_RESOLUTION" >&2
  else
    printf 'warning: NOCX_RESOLUTION=%s is set; Xbox Series X builds allocate a fixed 64 MiB 4K backbuffer arena and can assert on lower resolutions.\n' "$NOCX_RESOLUTION" >&2
  fi
fi

GPU_VENDOR="$(nocx_detect_gpu)"
CPUS="$(nproc 2>/dev/null || echo 8)"
PRELOAD_DEFAULT="$(( (CPUS * 3) / 4 ))"
[[ "$PRELOAD_DEFAULT" -lt 4 ]] && PRELOAD_DEFAULT=4
[[ "$PRELOAD_DEFAULT" -gt 18 ]] && PRELOAD_DEFAULT=18

DSTORAGE_DEFAULT="$(( (CPUS * 2) / 3 ))"
[[ "$DSTORAGE_DEFAULT" -lt 4 ]] && DSTORAGE_DEFAULT=4
[[ "$DSTORAGE_DEFAULT" -gt 16 ]] && DSTORAGE_DEFAULT=16

export GAMEID="${GAMEID:-umu-default}"
export PROTONPATH="$PROTON_DIR"
# When NOCX_PIPELINE_BLOBS=0 (#732 RADV/RDNA2 workaround), avoid forcing
# vkd3d-proton's pipeline_library_app_cache unless the user set VKD3D_CONFIG.
_blobs_lower="${NOCX_PIPELINE_BLOBS:-1}"
_blobs_lower="${_blobs_lower,,}"
if [[ "$_blobs_lower" != "0" && "$_blobs_lower" != "off" ]]; then
  export VKD3D_CONFIG="${VKD3D_CONFIG:-pipeline_library_app_cache}"
fi

export NOCX_CACHE_DIR="${NOCX_CACHE_DIR:-$(nocx_to_wine_path "$NOCX_LINUX_CACHE")}"
export NOCX_DATA_DIR="${NOCX_DATA_DIR:-$(nocx_to_wine_path "$NOCX_LINUX_DATA/data")}"

# Shader replacements: the release payload in bin/ wins over the dev build
# output in target/.
#
# WHY (2026-12-08, Tester #1): this used to check target/shader-replace first
# and fall back to bin/ only when target/ was absent. A source checkout has
# both, and target/ holds whatever the last local build produced, so the
# release payload was silently ignored and users ran a stale set. His log
# showed `usable=86` from target/ while bin/ ships 87.
#
# bin/ is what the tarball is built from and what the published SHA256SUMS
# cover, so it is authoritative whenever it is complete. NOCX_SHADER_REPLACE
# from linux.env still overrides both, unchanged.
#
# WHY COUNT AND NOT EXISTENCE (2026-12-08): 0aa7934094794dbf.compute.dxil is
# tracked in git on its own, because it is a gathered binary with no .hlsl and
# no build can produce it. That leaves bin/shader-replace/ existing in a fresh
# clone with only that one file. Testing for the directory alone would pick it
# and run `usable=1`, far worse than the 86 a source build used to get. Pick the
# folder with more shaders instead.
#
# WHY INJECT (2026-12-08): a source build produces 86 shaders in target/ and
# cannot produce the mouth coherency shader, so the face tears for anyone who
# builds from source. The tracked copy in bin/ is copied into target/ so a
# source build runs the full 87.
GATHERED_SHADER="0aa7934094794dbf.compute.dxil"
_bin_dir="$REPO_ROOT/bin/shader-replace"
_tgt_dir="$REPO_ROOT/target/shader-replace"
_bin_n=0
_tgt_n=0
[[ -d "$_bin_dir" ]] && _bin_n=$(find "$_bin_dir" -maxdepth 1 -name '*.dxil' | wc -l)
[[ -d "$_tgt_dir" ]] && _tgt_n=$(find "$_tgt_dir" -maxdepth 1 -name '*.dxil' | wc -l)

if (( _bin_n > _tgt_n )); then
  SHADER_REPLACE_DIR="$_bin_dir"
elif (( _tgt_n > 0 )); then
  SHADER_REPLACE_DIR="$_tgt_dir"
  if (( _bin_n > 0 && _tgt_n < 87 )) && [[ -f "$_bin_dir/$GATHERED_SHADER" && ! -f "$_tgt_dir/$GATHERED_SHADER" ]]; then
    cp -f "$_bin_dir/$GATHERED_SHADER" "$_tgt_dir/$GATHERED_SHADER"
    echo "[run.sh] Added the mouth coherency shader to target/shader-replace."
    echo "[run.sh] Without it a source build runs 86 shaders and faces tear."
  fi
else
  SHADER_REPLACE_DIR=""
fi

if [[ -n "$SHADER_REPLACE_DIR" && -z "${NOCX_SHADER_REPLACE:-}" ]]; then
  if [[ "$SHADER_REPLACE_DIR" == "$_bin_dir" && _tgt_n -gt 0 ]]; then
    echo "[run.sh] WARNING: using the release payload bin/shader-replace ($_bin_n shaders)."
    echo "[run.sh]          target/shader-replace ($_tgt_n shaders) is being shadowed."
    echo "[run.sh]          Delete target/ to remove this warning; the release set is correct."
  fi
  if [[ ! -f "$SHADER_REPLACE_DIR/$GATHERED_SHADER" ]]; then
    echo "[run.sh] ERROR: $GATHERED_SHADER is missing from $SHADER_REPLACE_DIR." >&2
    echo "[run.sh]        That shader fixes the torn-face glitch. Without it faces tear." >&2
    echo "[run.sh]        Get it from the release archive, or re-clone." >&2
  fi
  export NOCX_SHADER_REPLACE
  NOCX_SHADER_REPLACE="$(nocx_to_wine_path "$SHADER_REPLACE_DIR")"
fi

# Intel XeSS and AMD FidelityFX payloads. The release package ships them in
# bin/, but nothing used to point at them: a user with no NOCX_XESS_PATH /
# NOCX_FSR_PATH in linux.env got no XeSS at all and no FSR loader, so
# upscaling silently fell back to whatever the title does on its own. Resolve
# them from bin/ the same way shader-replace is, only when the user has not
# chosen a folder. An explicit value in linux.env still wins.
for payload in xess; do
  var="NOCX_${payload^^}_PATH"
  dir="$REPO_ROOT/bin/$payload"
  if [[ -z "${!var:-}" && -d "$dir" ]]; then
    export "$var"
    printf -v "$var" '%s' "$(nocx_to_wine_path "$dir")"
  fi
done

# FSR separately: `--fsr-payload` names the folder, so it has to win over a
# NOCX_FSR_PATH left in linux.env (that env file points at the Larp AMD
# folder, which has no HLX library in it).
_fs_r_dir="$REPO_ROOT/bin/$FSR_DIR_NAME"
if [[ -n "$FSR_PAYLOAD" ]]; then
  if [[ ! -d "$_fs_r_dir" ]]; then
    printf 'error: --fsr-payload %s names %s, which is not there.\n' "$FSR_PAYLOAD" "$_fs_r_dir" >&2
    printf '       Deploy HelixSR 3.4.1 HLX-FSR4/amd_fidelityfx_upscaler_dx12.dll into it first.\n' >&2
    exit 1
  fi
  export NOCX_FSR_PATH
  NOCX_FSR_PATH="$(nocx_to_wine_path "$_fs_r_dir")"
  echo "[run.sh] FSR payload: $FSR_DIR_NAME ($_fs_r_dir)"
elif [[ -z "${NOCX_FSR_PATH:-}" && -d "$_fs_r_dir" ]]; then
  export NOCX_FSR_PATH
  NOCX_FSR_PATH="$(nocx_to_wine_path "$_fs_r_dir")"
fi

export NOCX_FRAME_RATE="${NOCX_FRAME_RATE:-60}"
# Leave NOCX_PRELOAD_THREADS unset unless the user chose one so nocx's
# RAM- and UMA-aware worker cap protects 16 GB systems and handhelds (#456, #755).
export NOCX_DSTORAGE_WORKERS="${NOCX_DSTORAGE_WORKERS:-$DSTORAGE_DEFAULT}"
export NOCX_DSTORAGE_STAGING_MB="${NOCX_DSTORAGE_STAGING_MB:-128}"
export NOCX_DSTORAGE_CACHE_GB="${NOCX_DSTORAGE_CACHE_GB:-64}"

dlss_symlinks=()
case "$GPU_VENDOR" in
  nvidia)
    export PROTON_FORCE_NVAPI="${PROTON_FORCE_NVAPI:-1}"
    export VKD3D_FILTER_DEVICE_NAME="${VKD3D_FILTER_DEVICE_NAME:-NVIDIA}"
    export DXVK_FILTER_DEVICE_NAME="${DXVK_FILTER_DEVICE_NAME:-NVIDIA}"
    export __GL_SHADER_DISK_CACHE="${__GL_SHADER_DISK_CACHE:-1}"
    export __GL_SHADER_DISK_CACHE_SKIP_CLEANUP="${__GL_SHADER_DISK_CACHE_SKIP_CLEANUP:-1}"
    export __GL_SHADER_DISK_CACHE_PATH="${__GL_SHADER_DISK_CACHE_PATH:-$NOCX_LINUX_CACHE/gl-shader-cache}"

    if [[ -e "$NOCX_LINUX_DLSS_DIR/nvngx_dlss.dll" ]]; then
      export NOCX_DLSS_PATH="${NOCX_DLSS_PATH:-$(nocx_to_wine_path "$NOCX_LINUX_DLSS_DIR")}"
      export NOCX_UPSCALER="${NOCX_UPSCALER:-dlss}"
      export NOCX_UPSCALER_SCALE="${NOCX_UPSCALER_SCALE:-balanced}"
      export NOCX_REFLEX="${NOCX_REFLEX:-boost}"
      dlss_symlinks+=("$NOCX_LINUX_DLSS_DIR/nvngx_dlss.dll")
      if [[ -e "$NOCX_LINUX_DLSS_DIR/nvngx_dlssg.dll" ]]; then
        export NOCX_FRAME_GENERATION="${NOCX_FRAME_GENERATION:-2x}"
        export NOCX_FRAME_GENERATOR="${NOCX_FRAME_GENERATOR:-dlss}"
        dlss_symlinks+=("$NOCX_LINUX_DLSS_DIR/nvngx_dlssg.dll")
      fi
      if [[ -e "$NOCX_LINUX_DLSS_DIR/nvngx_dlssd.dll" ]]; then
        dlss_symlinks+=("$NOCX_LINUX_DLSS_DIR/nvngx_dlssd.dll")
      fi
    fi
    ;;
  amd)
    export AMD_VULKAN_ICD="${AMD_VULKAN_ICD:-RADV}"
    if [[ "${NOCX_RADV_TRANSFER_QUEUE:-0}" == "1" ]]; then
      case ",${RADV_EXPERIMENTAL:-}," in
        *,transfer_queue,*) ;;
        ,,) export RADV_EXPERIMENTAL="transfer_queue" ;;
        *) export RADV_EXPERIMENTAL="${RADV_EXPERIMENTAL},transfer_queue" ;;
      esac
    fi
    if [[ -n "${NOCX_FSR_PATH:-}" ]]; then
      export NOCX_UPSCALER="${NOCX_UPSCALER:-fsr}"
      export NOCX_UPSCALER_SCALE="${NOCX_UPSCALER_SCALE:-balanced}"
    fi
    ;;
esac

PV_RW="$(nocx_collect_pv_paths \
  "$REPO_ROOT" \
  "$GAME_DIR" \
  "$NOCX_LINUX_DATA" \
  "$NOCX_LINUX_CACHE" \
  "$WINEPREFIX" \
  "$NOCX_LINUX_DLSS_DIR" \
  "${dlss_symlinks[@]}")"
if [[ -n "$PV_RW" ]]; then
  export PRESSURE_VESSEL_FILESYSTEMS_RW="$PV_RW"
fi

NOCX_EXE_WIN="$(nocx_to_wine_path "$NOCX_EXE")"
GAME_EXE_WIN="$(nocx_to_wine_path "$GAME_EXE")"
LOG_WIN="$(nocx_to_wine_path "$NOCX_LINUX_LOG")"

RUN_ARGS=("run" "$GAME_EXE_WIN")
if [[ "$DRY_RUN" -eq 0 ]]; then
  RUN_ARGS+=("--execute")
fi
# Series S with no resolution of its own draws at 1080p. The title's display
# size comes from NOCX_RESOLUTION and defaults to 4K whatever the console
# model is, so without this a Series S run would still report a 4K display
# and cost what Series X costs. An explicit NOCX_RESOLUTION still wins.
if [[ "$CONSOLE" == "series-s" && -z "${NOCX_RESOLUTION:-}" ]]; then
  export NOCX_RESOLUTION="1920x1080"
fi
if [[ -n "$CONSOLE" ]]; then
  RUN_ARGS+=("--console" "$CONSOLE")
fi
# The two budgets are nocx's own `--card-budget` / `--stream-budget` (apps/nocx
# src/main.rs). Not passed twice: a copy already in PASS_ARGS wins, as with
# --console, so clap does not reject the run.
for pair in "--card-budget:$CARD_BUDGET" "--stream-budget:$STREAM_BUDGET"; do
  name="${pair%%:*}"
  value="${pair#*:}"
  [[ -n "$value" ]] || continue
  already=0
  for arg in "${PASS_ARGS[@]}"; do
    if [[ "$arg" == "$name" || "$arg" == "$name="* ]]; then
      already=1
      break
    fi
  done
  if [[ "$already" -eq 1 ]]; then
    printf 'warning: %s given twice; using the one after --.\n' "$name" >&2
  else
    RUN_ARGS+=("$name" "$value")
  fi
done
RUN_ARGS+=("${PASS_ARGS[@]}")

if [[ "$PRINT_ENV" -eq 1 ]]; then
  cat <<EOF
GPU vendor:                   $GPU_VENDOR
PROTONPATH:                   $PROTONPATH
WINEPREFIX:                   $WINEPREFIX
NOCX_LINUX_DATA:              $NOCX_LINUX_DATA
NOCX_LINUX_CACHE:             $NOCX_LINUX_CACHE
PRESSURE_VESSEL_FILESYSTEMS_RW=${PRESSURE_VESSEL_FILESYSTEMS_RW:-}
NOCX_CACHE_DIR:               $NOCX_CACHE_DIR
NOCX_DATA_DIR:                $NOCX_DATA_DIR
NOCX_CONSOLE:                 ${CONSOLE:-series-x (the default)}
NOCX_RESOLUTION:              ${NOCX_RESOLUTION:-}
NOCX_SHADER_REPLACE:          ${NOCX_SHADER_REPLACE:-}
NOCX_DLSS_PATH:               ${NOCX_DLSS_PATH:-}
NOCX_UPSCALER:                ${NOCX_UPSCALER:-}
NOCX_UPSCALER_SCALE:          ${NOCX_UPSCALER_SCALE:-}
NOCX_FRAME_GENERATION:        ${NOCX_FRAME_GENERATION:-}
NOCX_FRAME_GENERATOR:         ${NOCX_FRAME_GENERATOR:-}
NOCX_REFLEX:                  ${NOCX_REFLEX:-}
NOCX_DISPLAY_MODE:            ${NOCX_DISPLAY_MODE:-}
NOCX_PRELOAD_THREADS:         ${NOCX_PRELOAD_THREADS:-}
NOCX_XESS_PATH:               ${NOCX_XESS_PATH:-}
NOCX_FSR_PATH:                ${NOCX_FSR_PATH:-}
NOCX_FSR_PAYLOAD:             ${FSR_PAYLOAD:-amd (the default, bin/fsr)}
card budget (--card-budget):  ${CARD_BUDGET:-(not set: the system)}
stream budget:                ${STREAM_BUDGET:-(not set: the console)}
nocx arguments:               ${RUN_ARGS[*]}
NOCX_DSTORAGE_WORKERS:        $NOCX_DSTORAGE_WORKERS
NOCX_EXE_WIN:                 $NOCX_EXE_WIN
GAME_EXE_WIN:                 $GAME_EXE_WIN
LOG_WIN:                      $LOG_WIN
EOF
  exit 0
fi

mkdir -p "$(dirname "$NOCX_LINUX_LOG")" "$NOCX_LINUX_DATA/data" "$NOCX_LINUX_CACHE/gl-shader-cache"
: > "$NOCX_LINUX_LOG"

BATCH_ARGS=()
for arg in "${RUN_ARGS[@]}"; do
  # Quote any argument that contains spaces for cmd.exe.
  if [[ "$arg" == *[[:space:]]* ]]; then
    BATCH_ARGS+=("\"$arg\"")
  else
    BATCH_ARGS+=("$arg")
  fi
done

BATCH_FILE="$(mktemp -p "$NOCX_LINUX_CACHE" nocx-launch.XXXXXX.cmd)"
BATCH_WIN="$(nocx_to_wine_path "$BATCH_FILE")"

cat > "$BATCH_FILE" <<EOF
@echo off
"$NOCX_EXE_WIN" ${BATCH_ARGS[*]} > "$LOG_WIN" 2>&1
set NOCX_RC=%ERRORLEVEL%
echo [nocx exited with code %NOCX_RC%] >> "$LOG_WIN"
exit /b %NOCX_RC%
EOF

TAIL_PID=""
cleanup() {
  if [[ -n "$TAIL_PID" ]]; then
    kill "$TAIL_PID" 2>/dev/null || true
    wait "$TAIL_PID" 2>/dev/null || true
  fi
  rm -f "$BATCH_FILE"
}
trap cleanup EXIT

if [[ "$NO_TAIL" -eq 0 ]]; then
  tail -n +1 -f "$NOCX_LINUX_LOG" &
  TAIL_PID=$!
fi

set +e
umu-run cmd /c "$BATCH_WIN"
UMU_RC=$?
set -e

sleep 0.2
NOCX_RC="$(sed -n 's/^\[nocx exited with code \([0-9-]*\)\].*/\1/p' "$NOCX_LINUX_LOG" | tail -n 1 | tr -d '\r')"

if [[ "$UMU_RC" -ne 0 ]]; then
  exit "$UMU_RC"
fi
if [[ -n "$NOCX_RC" && "$NOCX_RC" -ne 0 ]]; then
  exit "$NOCX_RC"
fi
