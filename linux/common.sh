# Shared helpers for jaxe Linux build, setup, and launch scripts.
# Sourced by linux/build.sh, linux/setup.sh, and linux/run.sh.

jaxe_repo_root() {
  local script_dir
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
  (cd "$script_dir/.." && pwd -P)
}

jaxe_abspath() {
  local p="$1"
  if command -v realpath >/dev/null 2>&1; then
    realpath -m "$p"
  elif command -v readlink >/dev/null 2>&1; then
    readlink -f "$p" 2>/dev/null || printf '%s\n' "$p"
  else
    printf '%s\n' "$p"
  fi
}

jaxe_is_inside_repo() {
  local candidate repo
  candidate="$(jaxe_abspath "$1")"
  repo="$(jaxe_abspath "$2")"
  [[ "$candidate" == "$repo" || "$candidate" == "$repo/"* ]]
}

jaxe_toolchain_channel() {
  local repo_root="$1"
  local file="$repo_root/rust-toolchain.toml"
  local channel=""
  if [[ -f "$file" ]]; then
    channel="$(sed -n 's/^[[:space:]]*channel[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' "$file" | head -n 1)"
  fi
  printf '%s\n' "${channel:-1.98.1}"
}

jaxe_to_wine_path() {
  local abs
  abs="$(jaxe_abspath "$1")"
  printf 'Z:%s\n' "${abs//\//\\}"
}

jaxe_load_config() {
  local repo_root="$1"
  local cfg="${JAXE_LINUX_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/jaxe/linux.env}"
  local -a saved_names=()
  local -A saved_vals=()
  local var

  # Preserve caller-provided environment overrides when sourcing linux.env defaults.
  while IFS= read -r var; do
    [[ -n "$var" ]] || continue
    if [[ -n "${!var+x}" ]]; then
      saved_names+=("$var")
      saved_vals["$var"]="${!var}"
    fi
  done < <(compgen -e JAXE_ || true; printf '%s\n' WINEPREFIX PROTONPATH GAMEID VKD3D_CONFIG RADV_EXPERIMENTAL)

  if [[ -f "$cfg" && "$cfg" != "/dev/null" ]]; then
    local allexport_was=0
    [[ $- == *a* ]] && allexport_was=1
    set -a
    # shellcheck source=/dev/null
    source "$cfg"
    if [[ "$allexport_was" -eq 0 ]]; then
      set +a
    fi
  fi

  for var in "${saved_names[@]}"; do
    export "$var=${saved_vals[$var]}"
  done

  if [[ -n "${JAXE_HOME:-}" ]]; then
    JAXE_LINUX_DATA="${JAXE_LINUX_DATA:-$JAXE_HOME}"
    JAXE_LINUX_CACHE="${JAXE_LINUX_CACHE:-$JAXE_HOME/cache}"
  else
    JAXE_LINUX_DATA="${JAXE_LINUX_DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/jaxe}"
    JAXE_LINUX_CACHE="${JAXE_LINUX_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/jaxe}"
  fi

  if jaxe_is_inside_repo "$JAXE_LINUX_DATA" "$repo_root"; then
    printf 'error: JAXE_LINUX_DATA (%s) must be outside the jaxe repo (%s) because of .jaxe-root.\n' "$JAXE_LINUX_DATA" "$repo_root" >&2
    return 1
  fi
  if jaxe_is_inside_repo "$JAXE_LINUX_CACHE" "$repo_root"; then
    printf 'error: JAXE_LINUX_CACHE (%s) must be outside the jaxe repo (%s) because of .jaxe-root.\n' "$JAXE_LINUX_CACHE" "$repo_root" >&2
    return 1
  fi

  export WINEPREFIX="${WINEPREFIX:-$JAXE_LINUX_DATA/pfx}"
  if jaxe_is_inside_repo "$WINEPREFIX" "$repo_root"; then
    printf 'error: WINEPREFIX (%s) must be outside the jaxe repo (%s) because of .jaxe-root.\n' "$WINEPREFIX" "$repo_root" >&2
    return 1
  fi

  export JAXE_LINUX_DATA
  export JAXE_LINUX_CACHE
  export JAXE_LINUX_DLSS_DIR="${JAXE_LINUX_DLSS_DIR:-$JAXE_LINUX_DATA/dlss}"
  export JAXE_LINUX_LOG="${JAXE_LINUX_LOG:-$JAXE_LINUX_DATA/play.log}"
}

jaxe_find_proton() {
  if [[ -n "${PROTONPATH:-}" ]]; then
    if [[ -f "$PROTONPATH/proton" ]]; then
      printf '%s\n' "$PROTONPATH"
      return 0
    fi
    return 1
  fi

  local steam_roots=(
    "$HOME/.local/share/Steam"
    "$HOME/.steam/root"
    "$HOME/.steam/steam"
    "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam"
  )
  # Also discover secondary Steam library folders from libraryfolders.vdf (#720).
  local -a library_roots=()
  local -A seen_roots=()
  local root vdf lib cand
  for root in "${steam_roots[@]}"; do
    [[ -d "$root" ]] || continue
    if [[ -z "${seen_roots[$root]:-}" ]]; then
      seen_roots["$root"]=1
      library_roots+=("$root")
    fi
    for vdf in "$root/steamapps/libraryfolders.vdf" "$root/config/libraryfolders.vdf"; do
      [[ -r "$vdf" ]] || continue
      while IFS= read -r lib; do
        [[ -n "$lib" && -d "$lib" ]] || continue
        if [[ -z "${seen_roots[$lib]:-}" ]]; then
          seen_roots["$lib"]=1
          library_roots+=("$lib")
        fi
      done < <(sed -n 's/^[[:space:]]*"path"[[:space:]]*"\([^"]*\)".*/\1/p' "$vdf" | sed 's/\\\\/\//g')
    done
  done

  for root in "${library_roots[@]}"; do
    cand="$root/steamapps/common/Proton - Experimental"
    if [[ -f "$cand/proton" ]]; then
      printf '%s\n' "$cand"
      return 0
    fi
  done

  for root in "${library_roots[@]}"; do
    while IFS= read -r cand; do
      if [[ -f "$cand/proton" ]]; then
        printf '%s\n' "$cand"
        return 0
      fi
    done < <(compgen -G "$root/steamapps/common/Proton *" 2>/dev/null | sort -r)

    while IFS= read -r cand; do
      if [[ -f "$cand/proton" ]]; then
        printf '%s\n' "$cand"
        return 0
      fi
    done < <(compgen -G "$root/compatibilitytools.d/GE-Proton*" "$root/compatibilitytools.d/proton-cachyos*" 2>/dev/null | sort -r)
  done

  while IFS= read -r cand; do
    if [[ -f "$cand/proton" ]]; then
      printf '%s\n' "$cand"
      return 0
    fi
  done < <(compgen -G "/usr/share/steam/compatibilitytools.d/proton-*" "/usr/share/steam/compatibilitytools.d/GE-Proton*" 2>/dev/null | sort -r)

  return 1
}

jaxe_detect_gpu() {
  local override="${JAXE_LINUX_GPU:-auto}"
  override="${override,,}"
  case "$override" in
    nvidia|amd)
      printf '%s\n' "$override"
      return 0
      ;;
  esac

  local vendor_file vendor has_nvidia=0 has_amd=0
  for vendor_file in /sys/class/drm/card*/device/vendor; do
    [[ -r "$vendor_file" ]] || continue
    vendor="$(<"$vendor_file")"
    vendor="${vendor,,}"
    case "$vendor" in
      0x10de) has_nvidia=1 ;;
      0x1002) has_amd=1 ;;
    esac
  done

  if [[ "$has_nvidia" -eq 1 ]]; then
    printf 'nvidia\n'
  elif [[ "$has_amd" -eq 1 ]]; then
    printf 'amd\n'
  else
    printf 'unknown\n'
  fi
}

jaxe_wine_system32_dir() {
  printf '%s/pfx/drive_c/windows/system32\n' "$WINEPREFIX"
}

jaxe_has_native_d3dcompiler() {
  local dll size
  dll="$(jaxe_wine_system32_dir)/d3dcompiler_47.dll"
  [[ -f "$dll" ]] || return 1
  if command -v stat >/dev/null 2>&1; then
    size="$(stat -c '%s' "$dll" 2>/dev/null || echo 0)"
  else
    size="$(wc -c < "$dll" 2>/dev/null || echo 0)"
  fi
  [[ "$size" -ge 1000000 ]]
}
jaxe_has_old_d3dcompiler() {
  local dll
  dll="$(jaxe_wine_system32_dir)/d3dcompiler_47.dll"
  [[ -f "$dll" ]] && [[ "$(sha256sum "$dll" | cut -d ' ' -f 1)" == "e994847e01a6f1e4cbdc5a864616ac262f67ee4f14db194984661a8d927ab7f4" ]]
}


jaxe_find_nvidia_wine_dir() {
  local dirs=(
    "/run/opengl-driver/lib/nvidia/wine"
    "/usr/lib/nvidia/wine"
    "/usr/lib64/nvidia/wine"
    "/usr/lib/x86_64-linux-gnu/nvidia/wine"
    "/usr/lib/x86_64-linux-gnu/GL/default/lib/nvidia/wine"
  )
  local d
  for d in "${dirs[@]}"; do
    if [[ -d "$d" ]]; then
      printf '%s\n' "$d"
      return 0
    fi
  done
  return 1
}

jaxe_collect_pv_paths() {
  local -a raw_paths=()
  local item existing target parent

  if [[ -n "${PRESSURE_VESSEL_FILESYSTEMS_RW:-}" ]]; then
    IFS=':' read -r -a existing <<< "$PRESSURE_VESSEL_FILESYSTEMS_RW"
    raw_paths+=("${existing[@]}")
  fi

  for item in "$@"; do
    [[ -n "$item" ]] || continue
    if [[ -e "$item" ]]; then
      if [[ -L "$item" ]]; then
        target="$(realpath -e "$item" 2>/dev/null || true)"
        if [[ -n "$target" ]]; then
          parent="$target"
          [[ -f "$parent" ]] && parent="$(dirname "$parent")"
          raw_paths+=("$parent")
        fi
      fi
      parent="$(jaxe_abspath "$item")"
      [[ -f "$parent" ]] && parent="$(dirname "$parent")"
      raw_paths+=("$parent")
    else
      raw_paths+=("$(jaxe_abspath "$item")")
    fi
  done

  local -A seen=()
  local -a filtered=()
  local p
  for p in "${raw_paths[@]}"; do
    [[ -n "$p" && "$p" != *:* ]] || continue
    case "$p" in
      /|/home|/home/*|/tmp|/tmp/*|/usr|/usr/*|/var|/var/*|/etc|/etc/*|/run|/run/*|/dev|/dev/*|/proc|/proc/*|/sys|/sys/*|/nix|/nix/*)
        continue
        ;;
    esac
    if [[ -z "${seen[$p]:-}" ]]; then
      seen["$p"]=1
      filtered+=("$p")
    fi
  done

  local IFS=':'
  printf '%s\n' "${filtered[*]:-}"
}

jaxe_reexec_in_nix() {
  local repo_root="$1"
  local script_path="$2"
  shift 2
  if [[ "${JAXE_NO_NIX_AUTO:-0}" == "1" || "${JAXE_IN_NIX_SHELL:-0}" == "1" ]]; then
    return 1
  fi
  if ! command -v nix >/dev/null 2>&1; then
    return 1
  fi
  export JAXE_IN_NIX_SHELL=1
  exec nix develop "path:$repo_root" -c "$script_path" "$@"
}
