#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SCRIPT_PATH="$SCRIPT_DIR/$(basename "${BASH_SOURCE[0]}")"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/common.sh"

REPO_ROOT="$(jaxe_repo_root)"
jaxe_load_config "$REPO_ROOT"

DRY_RUN=0
RUN_SETUP=0
NO_TAIL=0
PRINT_ENV=0
PROFILE="release"
GAME_ARG=""
PASS_ARGS=()

usage() {
  cat <<'EOF'
Usage: linux/run.sh [options] [game_exe_or_dir] [-- extra jaxe args...]

Launch an Xbox Series title via jaxe.exe inside Proton (umu-run).

Options:
  --dry-run                Prepare without passing --execute to jaxe.exe
  --setup                  Run linux/setup.sh before launching
  --profile <name>         Binary profile: release (default), diag, or tracy
  --gpu <auto|nvidia|amd>  Override GPU vendor detection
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
    --gpu)
      if [[ $# -lt 2 ]]; then
        printf 'error: --gpu requires auto, nvidia, or amd.\n' >&2
        exit 1
      fi
      export JAXE_LINUX_GPU="$2"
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

if [[ "$RUN_SETUP" -eq 1 && "$PRINT_ENV" -eq 0 ]]; then
  "$SCRIPT_DIR/setup.sh"
fi

if [[ "$PRINT_ENV" -eq 0 ]] && ! command -v umu-run >/dev/null 2>&1; then
  jaxe_reexec_in_nix "$REPO_ROOT" "$SCRIPT_PATH" "${ORIG_ARGS[@]}" || true
  printf 'error: umu-run is required to launch jaxe under Proton.\n' >&2
  printf 'Install umu-launcher or run: nix develop "path:%s"\n' "$REPO_ROOT" >&2
  exit 1
fi

GAME_INPUT="${GAME_ARG:-${JAXE_GAME_EXE:-}}"
if [[ -z "$GAME_INPUT" ]]; then
  printf 'error: no game executable specified.\n' >&2
  printf 'Pass /path/to/game_scarlett_master.exe or set JAXE_GAME_EXE in ~/.config/jaxe/linux.env.\n' >&2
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
GAME_EXE="$(jaxe_abspath "$GAME_EXE")"
GAME_DIR="$(dirname "$GAME_EXE")"

JAXE_EXE="$REPO_ROOT/target/x86_64-pc-windows-msvc/$PROFILE/jaxe.exe"
if [[ ! -f "$JAXE_EXE" && -f "$REPO_ROOT/bin/jaxe.exe" ]]; then
  # Release package layout: prebuilt binary beside the linux/ folder.
  JAXE_EXE="$REPO_ROOT/bin/jaxe.exe"
fi
if [[ ! -f "$JAXE_EXE" ]]; then
  printf 'error: jaxe.exe not found at %s\n' "$JAXE_EXE" >&2
  printf 'Build it first with: %s/build.sh%s, or use a release package (bin/jaxe.exe).\n' "$SCRIPT_DIR" "$([[ "$PROFILE" == "release" ]] || printf ' --%s' "$PROFILE")" >&2
  exit 1
fi

PROTON_DIR="$(jaxe_find_proton || true)"
if [[ -z "$PROTON_DIR" ]]; then
  printf 'error: no Steam Proton installation found. Set PROTONPATH=/path/to/proton.\n' >&2
  exit 1
fi

if [[ ! -f "$WINEPREFIX/pfx/system.reg" ]]; then
  printf 'warning: Proton prefix %s is not initialized yet; run %s/setup.sh first for best results.\n' "$WINEPREFIX" "$SCRIPT_DIR" >&2
elif jaxe_has_old_d3dcompiler; then
  printf 'warning: d3dcompiler_47.dll is an outdated 2013 version; run %s/setup.sh to update it for host ray tracing.\n' "$SCRIPT_DIR" >&2
elif ! jaxe_has_native_d3dcompiler; then
  printf 'warning: native d3dcompiler_47.dll is not installed in %s/pfx; host ray tracing will stay disabled until %s/setup.sh runs.\n' "$WINEPREFIX" "$SCRIPT_DIR" >&2
fi

if [[ -n "${JAXE_RESOLUTION:-}" ]]; then
  printf 'warning: JAXE_RESOLUTION=%s is set; Xbox Series X builds allocate a fixed 64 MiB 4K backbuffer arena and can assert on lower resolutions.\n' "$JAXE_RESOLUTION" >&2
fi

GPU_VENDOR="$(jaxe_detect_gpu)"
CPUS="$(nproc 2>/dev/null || echo 8)"
PRELOAD_DEFAULT="$(( (CPUS * 3) / 4 ))"
[[ "$PRELOAD_DEFAULT" -lt 4 ]] && PRELOAD_DEFAULT=4
[[ "$PRELOAD_DEFAULT" -gt 18 ]] && PRELOAD_DEFAULT=18

DSTORAGE_DEFAULT="$(( (CPUS * 2) / 3 ))"
[[ "$DSTORAGE_DEFAULT" -lt 4 ]] && DSTORAGE_DEFAULT=4
[[ "$DSTORAGE_DEFAULT" -gt 16 ]] && DSTORAGE_DEFAULT=16

export GAMEID="${GAMEID:-umu-default}"
export PROTONPATH="$PROTON_DIR"
# When JAXE_PIPELINE_BLOBS=0 (#732 RADV/RDNA2 workaround), avoid forcing
# vkd3d-proton's pipeline_library_app_cache unless the user set VKD3D_CONFIG.
_blobs_lower="${JAXE_PIPELINE_BLOBS:-1}"
_blobs_lower="${_blobs_lower,,}"
if [[ "$_blobs_lower" != "0" && "$_blobs_lower" != "off" ]]; then
  export VKD3D_CONFIG="${VKD3D_CONFIG:-pipeline_library_app_cache}"
fi

export JAXE_CACHE_DIR="${JAXE_CACHE_DIR:-$(jaxe_to_wine_path "$JAXE_LINUX_CACHE")}"
export JAXE_DATA_DIR="${JAXE_DATA_DIR:-$(jaxe_to_wine_path "$JAXE_LINUX_DATA/data")}"

SHADER_REPLACE_DIR="$REPO_ROOT/target/shader-replace"
if [[ ! -d "$SHADER_REPLACE_DIR" && -d "$REPO_ROOT/bin/shader-replace" ]]; then
  # Release package layout.
  SHADER_REPLACE_DIR="$REPO_ROOT/bin/shader-replace"
fi
if [[ -d "$SHADER_REPLACE_DIR" && -z "${JAXE_SHADER_REPLACE:-}" ]]; then
  export JAXE_SHADER_REPLACE
  JAXE_SHADER_REPLACE="$(jaxe_to_wine_path "$SHADER_REPLACE_DIR")"
fi

export JAXE_FRAME_RATE="${JAXE_FRAME_RATE:-60}"
# Leave JAXE_PRELOAD_THREADS unset unless the user chose one so jaxe's
# RAM- and UMA-aware worker cap protects 16 GB systems and handhelds (#456, #755).
export JAXE_DSTORAGE_WORKERS="${JAXE_DSTORAGE_WORKERS:-$DSTORAGE_DEFAULT}"
export JAXE_DSTORAGE_STAGING_MB="${JAXE_DSTORAGE_STAGING_MB:-128}"
export JAXE_DSTORAGE_CACHE_GB="${JAXE_DSTORAGE_CACHE_GB:-64}"

dlss_symlinks=()
case "$GPU_VENDOR" in
  nvidia)
    export PROTON_FORCE_NVAPI="${PROTON_FORCE_NVAPI:-1}"
    export VKD3D_FILTER_DEVICE_NAME="${VKD3D_FILTER_DEVICE_NAME:-NVIDIA}"
    export DXVK_FILTER_DEVICE_NAME="${DXVK_FILTER_DEVICE_NAME:-NVIDIA}"
    export __GL_SHADER_DISK_CACHE="${__GL_SHADER_DISK_CACHE:-1}"
    export __GL_SHADER_DISK_CACHE_SKIP_CLEANUP="${__GL_SHADER_DISK_CACHE_SKIP_CLEANUP:-1}"
    export __GL_SHADER_DISK_CACHE_PATH="${__GL_SHADER_DISK_CACHE_PATH:-$JAXE_LINUX_CACHE/gl-shader-cache}"

    if [[ -e "$JAXE_LINUX_DLSS_DIR/nvngx_dlss.dll" ]]; then
      export JAXE_DLSS_PATH="${JAXE_DLSS_PATH:-$(jaxe_to_wine_path "$JAXE_LINUX_DLSS_DIR")}"
      export JAXE_UPSCALER="${JAXE_UPSCALER:-dlss}"
      export JAXE_UPSCALER_SCALE="${JAXE_UPSCALER_SCALE:-balanced}"
      export JAXE_REFLEX="${JAXE_REFLEX:-boost}"
      dlss_symlinks+=("$JAXE_LINUX_DLSS_DIR/nvngx_dlss.dll")
      if [[ -e "$JAXE_LINUX_DLSS_DIR/nvngx_dlssg.dll" ]]; then
        export JAXE_FRAME_GENERATION="${JAXE_FRAME_GENERATION:-2x}"
        export JAXE_FRAME_GENERATOR="${JAXE_FRAME_GENERATOR:-dlss}"
        dlss_symlinks+=("$JAXE_LINUX_DLSS_DIR/nvngx_dlssg.dll")
      fi
      if [[ -e "$JAXE_LINUX_DLSS_DIR/nvngx_dlssd.dll" ]]; then
        dlss_symlinks+=("$JAXE_LINUX_DLSS_DIR/nvngx_dlssd.dll")
      fi
    fi
    ;;
  amd)
    export AMD_VULKAN_ICD="${AMD_VULKAN_ICD:-RADV}"
    if [[ "${JAXE_RADV_TRANSFER_QUEUE:-0}" == "1" ]]; then
      case ",${RADV_EXPERIMENTAL:-}," in
        *,transfer_queue,*) ;;
        ,,) export RADV_EXPERIMENTAL="transfer_queue" ;;
        *) export RADV_EXPERIMENTAL="${RADV_EXPERIMENTAL},transfer_queue" ;;
      esac
    fi
    if [[ -n "${JAXE_FSR_PATH:-}" ]]; then
      export JAXE_UPSCALER="${JAXE_UPSCALER:-fsr}"
      export JAXE_UPSCALER_SCALE="${JAXE_UPSCALER_SCALE:-balanced}"
    fi
    ;;
esac

PV_RW="$(jaxe_collect_pv_paths \
  "$REPO_ROOT" \
  "$GAME_DIR" \
  "$JAXE_LINUX_DATA" \
  "$JAXE_LINUX_CACHE" \
  "$WINEPREFIX" \
  "$JAXE_LINUX_DLSS_DIR" \
  "${dlss_symlinks[@]}")"
if [[ -n "$PV_RW" ]]; then
  export PRESSURE_VESSEL_FILESYSTEMS_RW="$PV_RW"
fi

JAXE_EXE_WIN="$(jaxe_to_wine_path "$JAXE_EXE")"
GAME_EXE_WIN="$(jaxe_to_wine_path "$GAME_EXE")"
LOG_WIN="$(jaxe_to_wine_path "$JAXE_LINUX_LOG")"

RUN_ARGS=("run" "$GAME_EXE_WIN")
if [[ "$DRY_RUN" -eq 0 ]]; then
  RUN_ARGS+=("--execute")
fi
RUN_ARGS+=("${PASS_ARGS[@]}")

if [[ "$PRINT_ENV" -eq 1 ]]; then
  cat <<EOF
GPU vendor:                   $GPU_VENDOR
PROTONPATH:                   $PROTONPATH
WINEPREFIX:                   $WINEPREFIX
JAXE_LINUX_DATA:              $JAXE_LINUX_DATA
JAXE_LINUX_CACHE:             $JAXE_LINUX_CACHE
PRESSURE_VESSEL_FILESYSTEMS_RW=${PRESSURE_VESSEL_FILESYSTEMS_RW:-}
JAXE_CACHE_DIR:               $JAXE_CACHE_DIR
JAXE_DATA_DIR:                $JAXE_DATA_DIR
JAXE_SHADER_REPLACE:          ${JAXE_SHADER_REPLACE:-}
JAXE_DLSS_PATH:               ${JAXE_DLSS_PATH:-}
JAXE_UPSCALER:                ${JAXE_UPSCALER:-}
JAXE_UPSCALER_SCALE:          ${JAXE_UPSCALER_SCALE:-}
JAXE_FRAME_GENERATION:        ${JAXE_FRAME_GENERATION:-}
JAXE_FRAME_GENERATOR:         ${JAXE_FRAME_GENERATOR:-}
JAXE_REFLEX:                  ${JAXE_REFLEX:-}
JAXE_DISPLAY_MODE:            ${JAXE_DISPLAY_MODE:-}
JAXE_PRELOAD_THREADS:         $JAXE_PRELOAD_THREADS
JAXE_DSTORAGE_WORKERS:        $JAXE_DSTORAGE_WORKERS
JAXE_EXE_WIN:                 $JAXE_EXE_WIN
GAME_EXE_WIN:                 $GAME_EXE_WIN
LOG_WIN:                      $LOG_WIN
EOF
  exit 0
fi

mkdir -p "$(dirname "$JAXE_LINUX_LOG")" "$JAXE_LINUX_DATA/data" "$JAXE_LINUX_CACHE/gl-shader-cache"
: > "$JAXE_LINUX_LOG"

BATCH_ARGS=()
for arg in "${RUN_ARGS[@]}"; do
  # Quote any argument that contains spaces for cmd.exe.
  if [[ "$arg" == *[[:space:]]* ]]; then
    BATCH_ARGS+=("\"$arg\"")
  else
    BATCH_ARGS+=("$arg")
  fi
done

BATCH_FILE="$(mktemp -p "$JAXE_LINUX_CACHE" jaxe-launch.XXXXXX.cmd)"
BATCH_WIN="$(jaxe_to_wine_path "$BATCH_FILE")"

cat > "$BATCH_FILE" <<EOF
@echo off
"$JAXE_EXE_WIN" ${BATCH_ARGS[*]} > "$LOG_WIN" 2>&1
set JAXE_RC=%ERRORLEVEL%
echo [jaxe exited with code %JAXE_RC%] >> "$LOG_WIN"
exit /b %JAXE_RC%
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
  tail -n +1 -f "$JAXE_LINUX_LOG" &
  TAIL_PID=$!
fi

set +e
umu-run cmd /c "$BATCH_WIN"
UMU_RC=$?
set -e

sleep 0.2
JAXE_RC="$(sed -n 's/^\[jaxe exited with code \([0-9-]*\)\].*/\1/p' "$JAXE_LINUX_LOG" | tail -n 1 | tr -d '\r')"

if [[ "$UMU_RC" -ne 0 ]]; then
  exit "$UMU_RC"
fi
if [[ -n "$JAXE_RC" && "$JAXE_RC" -ne 0 ]]; then
  exit "$JAXE_RC"
fi
