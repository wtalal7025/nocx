#!/usr/bin/env bash
# Fixed-scene A/B runner for nocx.
#
# Launches the title N times through linux/run.sh, lets each run reach
# gameplay, samples play.log for a fixed window, then keeps each run's log
# and prints the aggregate. Nothing is tuned here: this only produces the
# logs that tools/perf_harness.py reads.
#
# There is no scripted camera in this tree, so a run cannot be pinned to one
# pose. What the harness does instead is compare two logs only over the
# draw band they share, so a scene difference is not read as a performance
# change. Keep the title at the same place by hand for the window; a run
# that never reaches a heavy scene (--min-draws) is reported as such.
#
# A run nobody plays: `--input-script FILE` passes the title's own scripted
# gamepad (NOCX_INPUT_SCRIPT, crates/nocx-hle/src/modules/gameinput/script.rs)
# the steps that take it from the menu into gameplay. Without one the title
# sits on its menu (11 draws/frame) and the set reports no heavy scene, which
# is what every set did until this was wired in. The script's seconds count
# from the process start, so --settle has to cover the whole path into the
# scene: a press made after --settle lands inside the sampled window.
#
# Usage:
#   tools/perf_run.sh --label baseline [--runs 3] [--seconds 90]
#   tools/perf_run.sh --label after-port --runs 3
#   tools/perf_run.sh --label hlx --fsr-payload hlx
#   tools/perf_run.sh --label low8g --card-budget 8192 --console series-s
#   tools/perf_run.sh --label fgon --frame-generation 2x --frame-generator fsr
#
# Environment the runs inherit comes from ~/.config/nocx/linux.env, with
# NOCX_FRAME_RATE=0 (uncapped) forced so the numbers are not a vsync cap.
#
# The options below are passed to linux/run.sh, which passes the budgets on to
# `nocx run`. Each one that is given is printed with the set, so a log can be
# told apart from another by its header and not by memory.
#
# WHY THE PAYLOAD IS A FLAG AND NOT AN ENV FILE EDIT: bin/fsr (AMD's own) and
# bin/fsr-hlx (HelixSR's HLX FSR 4 drop-in) are the A/B of the upscaler
# measurement. Both stay on disk; a run names one.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd -P)"
# nocx_to_wine_path, for the one path the title itself has to open
# (NOCX_INPUT_SCRIPT). common.sh only defines functions; sourcing it runs
# nothing.
# shellcheck source=/dev/null
source "$REPO_ROOT/linux/common.sh"

LABEL=""
RUNS=3
SECONDS_PER_RUN=90
SETTLE=60
CLICK_TIMEOUT=300
MIN_DRAWS=3000
OUT_DIR="$REPO_ROOT/.temp/perf"
KEEP=0
FSR_PAYLOAD=""
CARD_BUDGET=""
STREAM_BUDGET=""
CONSOLE=""
FRAME_GENERATION=""
FRAME_GENERATOR=""
RESOLUTION=""
INPUT_SCRIPT=""
CLICK_PICKER=1
PROFILE=""
LOG_FILTER=""

usage() {
  cat <<'EOF'
Usage: tools/perf_run.sh --label NAME [options]

  --label NAME       Name for this measurement set (required).
  --runs N           Number of runs (default 3).
  --seconds N        Seconds of gameplay to sample per run (default 90).
  --settle N         Seconds to wait after launch before sampling (default 60);
                     with the picker clicked, after the heavy scene shows.
  --click-timeout N  Seconds the picker clicker may take to reach a heavy
                     scene (default 300; a cold cache holds the picker longer).
  --min-draws N      A run needs at least one window at this draw count to
                     count as a heavy scene (default 3000).
  --out DIR          Where to put the logs (default .temp/perf).
  --fsr-payload <amd|hlx>
                     Which FidelityFX upscaler library to run (default: whatever
                     NOCX_FSR_PATH names, AMD's own).
  --card-budget <MB> Card memory the layer goes by, where lower than the
                     system's (8192 measures an 8 GB card).
  --stream-budget <MB>
                     The title's streamed-memory budget, lower only.
  --console <series-x|series-s>
                     Console model the title sees. Series S reports 8 GB of
                     card memory and draws at 1080p.
  --resolution <WxH>  The title's output size for this set (exported as
                     NOCX_RESOLUTION, over the one in linux.env). Series S
                     defaults to 1920x1080, which is what a Series S run
                     needs: linux.env may pin 2560x1440, and that would
                     otherwise make a Series S set draw at Series X cost.
  --frame-generation <off|2x|3x|4x>
                     Frame generation to run (default: what linux.env says).
  --frame-generator <dlss|fsr>
                     Which generator (default: what linux.env says).
  --keep             Do not delete the raw logs after summarizing.
  --input-script FILE
                     Steps for the title's scripted gamepad (NOCX_INPUT_SCRIPT),
                     one per line: `<seconds>s press A`, `stick l 0 1`, ...
                     (gameinput/script.rs). It takes the title from its menu
                     into gameplay so the set runs unattended.
  --no-click         Do not click the profile picker. The title then stays on
                     it (11 draws/frame) unless someone clicks it by hand; the
                     default is to click the middle of the game's window while
                     the picker is up and stop once a heavy scene shows.
  --profile <release|diag|tracy>
                     Binary profile to run (default release). `diag` is the
                     same code generation as release plus the `diagnostics`
                     feature, and only it logs frame generation's own counters
                     (frames generated, presented, late, dropped) at DEBUG.
  --log-filter SPEC  NOCX_LOG for this set, e.g. `nocx_gpu::dlssfg=debug`.
                     The release build caps logging at INFO, so a DEBUG filter
                     needs `--profile diag`.
  -h, --help         This message.

The runs are interactive by default only in where they land: the picker is
clicked for you, then the set samples from the settle point for --seconds. It
stops the title when the window is over.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --label) LABEL="${2:?--label needs a name}"; shift 2 ;;
    --runs) RUNS="${2:?--runs needs a count}"; shift 2 ;;
    --seconds) SECONDS_PER_RUN="${2:?--seconds needs a count}"; shift 2 ;;
    --settle) SETTLE="${2:?--settle needs a count}"; shift 2 ;;
    --click-timeout) CLICK_TIMEOUT="${2:?--click-timeout needs a count}"; shift 2 ;;
    --min-draws) MIN_DRAWS="${2:?--min-draws needs a count}"; shift 2 ;;
    --out) OUT_DIR="${2:?--out needs a path}"; shift 2 ;;
    --fsr-payload) FSR_PAYLOAD="${2:?--fsr-payload needs amd or hlx}"; shift 2 ;;
    --card-budget) CARD_BUDGET="${2:?--card-budget needs MB}"; shift 2 ;;
    --stream-budget) STREAM_BUDGET="${2:?--stream-budget needs MB}"; shift 2 ;;
    --console) CONSOLE="${2:?--console needs series-x or series-s}"; shift 2 ;;
    --resolution) RESOLUTION="${2:?--resolution needs WxH}"; shift 2 ;;
    --input-script) INPUT_SCRIPT="${2:?--input-script needs a path}"; shift 2 ;;
    --no-click) CLICK_PICKER=0; shift ;;
    --profile) PROFILE="${2:?--profile needs release, diag or tracy}"; shift 2 ;;
    --log-filter) LOG_FILTER="${2:?--log-filter needs a NOCX_LOG spec}"; shift 2 ;;
    --frame-generation) FRAME_GENERATION="${2:?--frame-generation needs off, 2x, 3x or 4x}"; shift 2 ;;
    --frame-generator) FRAME_GENERATOR="${2:?--frame-generator needs dlss or fsr}"; shift 2 ;;
    --keep) KEEP=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) printf 'unknown argument: %s\n' "$1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ -z "$LABEL" ]]; then
  printf '%s\n' '--label is required' >&2
  usage >&2
  exit 2
fi

mkdir -p "$OUT_DIR"
STAMP="$(date +%Y%m%d-%H%M%S)"
SET_DIR="$OUT_DIR/${LABEL}-${STAMP}"
mkdir -p "$SET_DIR"

# The run.sh options this set uses, in one array. Empty entries are dropped by
# the `[[ -n ]]` tests below, so nothing is passed that was not asked for.
RUN_SH_ARGS=()
[[ -n "$FSR_PAYLOAD" ]] && RUN_SH_ARGS+=(--fsr-payload "$FSR_PAYLOAD")
[[ -n "$CARD_BUDGET" ]] && RUN_SH_ARGS+=(--card-budget "$CARD_BUDGET")
[[ -n "$STREAM_BUDGET" ]] && RUN_SH_ARGS+=(--stream-budget "$STREAM_BUDGET")
[[ -n "$CONSOLE" ]] && RUN_SH_ARGS+=(--console "$CONSOLE")
[[ -n "$PROFILE" ]] && RUN_SH_ARGS+=(--profile "$PROFILE")

# The log filter nocx itself reads (nocx-core logging.rs: NOCX_LOG, then
# RUST_LOG). Exported here so it reaches nocx.exe through linux/run.sh.
[[ -n "$LOG_FILTER" ]] && export NOCX_LOG="$LOG_FILTER"

# Frame generation is read from the environment by nocx (nocx-game settings.rs:
# NOCX_FRAME_GENERATION / NOCX_FRAME_GENERATOR), and linux/run.sh keeps a
# caller's value over the one in linux.env. Exported here so it reaches nocx.
[[ -n "$FRAME_GENERATION" ]] && export NOCX_FRAME_GENERATION="$FRAME_GENERATION"
[[ -n "$FRAME_GENERATOR" ]] && export NOCX_FRAME_GENERATOR="$FRAME_GENERATOR"

# The title's output size. `nocx_load_config` keeps a caller's value over the
# one in linux.env, so exporting it here is enough. A Series S set defaults to
# 1920x1080: linux.env pins 2560x1440, and run.sh only falls back to 1080p
# when NOCX_RESOLUTION is unset, so without this a Series S set would still
# draw at 2560x1440 and measure a Series X frame.
if [[ -n "$RESOLUTION" ]]; then
  export NOCX_RESOLUTION="$RESOLUTION"
elif [[ "${CONSOLE,,}" == "series-s" || "${CONSOLE,,}" == "series_s" ]]; then
  export NOCX_RESOLUTION="1920x1080"
fi

# The scripted gamepad. nocx reads the path from the environment (script.rs
# `wrap`), and the file has to be one the Wine process can open: a Wine path,
# as nocx_to_wine_path makes it.
if [[ -n "$INPUT_SCRIPT" ]]; then
  if [[ ! -f "$INPUT_SCRIPT" ]]; then
    printf 'error: --input-script names %s, which is not there.\n' "$INPUT_SCRIPT" >&2
    exit 1
  fi
  export NOCX_INPUT_SCRIPT
  NOCX_INPUT_SCRIPT="$(nocx_to_wine_path "$INPUT_SCRIPT")"
fi

# What this set ran, written beside the logs: a log without its configuration
# cannot be compared with another one later.
#
# The "(not set)" defaults are plain words on purpose: an apostrophe inside a
# ${VAR:-...} default is fine in `bash -n` and fails when the line runs
# ("bad substitution"), which stopped the set before it wrote anything.
{
  printf 'label:              %s\n' "$LABEL"
  printf 'runs:               %s\n' "$RUNS"
  printf 'seconds per run:    %s\n' "$SECONDS_PER_RUN"
  printf 'settle:             %s\n' "$SETTLE"
  printf 'min draws:          %s\n' "$MIN_DRAWS"
  printf 'fsr payload:        %s\n' "${FSR_PAYLOAD:-(not set: linux.env)}"
  printf 'card budget MB:     %s\n' "${CARD_BUDGET:-(not set: the system)}"
  printf 'stream budget MB:   %s\n' "${STREAM_BUDGET:-(not set: the console)}"
  printf 'console:            %s\n' "${CONSOLE:-(not set: linux.env)}"
  printf 'resolution:         %s\n' "${NOCX_RESOLUTION:-(not set: linux.env)}"
  printf 'input script:       %s\n' "${INPUT_SCRIPT:-(none: the title stays on its menu)}"
  printf 'picker click:       %s\n' "$([[ "$CLICK_PICKER" -eq 1 ]] && echo 'yes (XTEST, until a heavy scene shows)' || echo 'no')"
  printf 'binary profile:     %s\n' "${PROFILE:-release}"
  printf 'log filter:         %s\n' "${LOG_FILTER:-(none: the build default)}"
  printf 'frame generation:   %s\n' "${NOCX_FRAME_GENERATION:-(not set: linux.env)}"
  printf 'frame generator:    %s\n' "${NOCX_FRAME_GENERATOR:-(not set: linux.env)}"
  printf 'frame rate cap:     0 (uncapped, forced)\n'
  printf 'card clock:         1 (forced)\n'
} > "$SET_DIR/set.txt"

printf 'measurement set: %s\n' "$SET_DIR"
printf 'runs %s, %s s sampled each after %s s settle, heavy = %s+ draws/frame\n\n' \
  "$RUNS" "$SECONDS_PER_RUN" "$SETTLE" "$MIN_DRAWS"

# Uncapped, and the card clock on so the GPU-side number is in the log. Both
# are passed through to nocx.exe by linux/run.sh's environment.
export NOCX_FRAME_RATE=0
export NOCX_CARD_CLOCK=1

# run.sh writes to NOCX_LINUX_LOG, which is the live play.log: the clicker
# reads it while the run goes, and each run's copy is taken from it below.
LIVE_LOG="${NOCX_LINUX_LOG:-$HOME/.local/share/nocx/play.log}"

LOGS=()
for run in $(seq 1 "$RUNS"); do
  RUN_LOG="$SET_DIR/run${run}.log"
  printf '=== run %s/%s ===\n' "$run" "$RUNS"
  printf '  launching; get into the heavy scene now\n'

  # NOCX_PERF_BEFORE_RUN: a command run before each launch. The title
  # autosaves while it runs, so a route that starts from a save needs that
  # save put back each time, or every run starts where the last one ended.
  if [[ -n "${NOCX_PERF_BEFORE_RUN:-}" ]]; then
    if ! bash -c "$NOCX_PERF_BEFORE_RUN"; then
      printf 'error: NOCX_PERF_BEFORE_RUN failed before run %s\n' "$run" >&2
      exit 1
    fi
  fi

  # --no-tail: the script reads the log itself, and a second tail would
  # fight the file the game is writing.
  set +e
  "$REPO_ROOT/linux/run.sh" --no-tail "${RUN_SH_ARGS[@]}" >"$SET_DIR/run${run}.stdout" 2>&1 &
  RUNNER=$!
  set -e

  # The profile picker waits for a left mouse click (pad input does nothing on
  # it). The clicker watches the log and clicks the middle of the game's
  # window until a heavy scene shows, then stops; it never clicks in gameplay.
  # Settle starts once the clicker has seen the heavy scene (or given up): a
  # run that is still on the picker when the window opens would sample 11
  # draws/frame, and the route's steps count from the world's load.
  CLICKER=""
  if [[ "$CLICK_PICKER" -eq 1 ]]; then
    printf '  clicking the profile picker until a heavy scene shows\n'
    set +e
    python3 "$REPO_ROOT/tools/perf_click.py" --log "$LIVE_LOG" \
      --min-draws "$MIN_DRAWS" --timeout "$CLICK_TIMEOUT" >"$SET_DIR/run${run}.click" 2>&1 &
    CLICKER=$!
    wait "$CLICKER" 2>/dev/null
    printf '  clicker: %s\n' "$(tail -n 1 "$SET_DIR/run${run}.click")"
    CLICKER=""
    set -e
  fi

  printf '  settling %s s\n' "$SETTLE"
  sleep "$SETTLE"

  printf '  sampling %s s\n' "$SECONDS_PER_RUN"
  sleep "$SECONDS_PER_RUN"

  # Stop the title. The runner is a shell around umu-run, so take the whole
  # process group rather than one pid.
  printf '  stopping\n'
  pkill -TERM -f 'nocx\.exe' 2>/dev/null || true
  sleep 5
  if kill -0 "$RUNNER" 2>/dev/null; then
    kill -TERM "$RUNNER" 2>/dev/null || true
    sleep 5
  fi
  if kill -0 "$RUNNER" 2>/dev/null; then
    kill -KILL "$RUNNER" 2>/dev/null || true
  fi
  wait "$RUNNER" 2>/dev/null || true
  pkill -KILL -f 'nocx\.exe' 2>/dev/null || true

  # run.sh writes to NOCX_LINUX_LOG, which is the live play.log; take a copy
  # so the next run's truncation does not take this one with it.
  if [[ -f "$LIVE_LOG" ]]; then
    cp "$LIVE_LOG" "$RUN_LOG"
    LOGS+=("$RUN_LOG")
    printf '  kept %s\n' "$RUN_LOG"
  else
    printf '  no log at %s\n' "$LIVE_LOG" >&2
  fi
  printf '\n'
done

printf '=== per-run summaries ===\n'
for log in "${LOGS[@]}"; do
  python3 "$REPO_ROOT/tools/perf_harness.py" summarize "$log" --min-draws "$MIN_DRAWS"
  printf '\n'
done

printf '=== set aggregate ===\n'
# Each run is summarized on its own, then the runs' medians are pooled: a
# single bad run should not move the set.
python3 - "$REPO_ROOT/tools" "$MIN_DRAWS" "${LOGS[@]}" <<'PY'
import os
import statistics
import sys

sys.path.insert(0, sys.argv[1])
import perf_harness as H

min_draws = int(sys.argv[2])
logs = sys.argv[3:]
rows = []
for path in logs:
    samples = H.heavy(H.parse(path), min_draws)
    if not samples:
        print(f"  {os.path.basename(path)}: no heavy window; skipped")
        continue
    rows.append((os.path.basename(path), H.summarize(samples)))

if not rows:
    print("  no run reached a heavy scene")
    raise SystemExit(0)

print(f"  runs counted: {len(rows)}/{len(logs)}")
for key, label in (
    ("fps_median", "fps median"),
    ("lows_5pct_fps", "5% lows fps"),
    ("ms_median", "ms/frame"),
    ("cpu_median_ms", "cpu preparing ms"),
    ("frame_p95_ms", "frame p95 ms"),
    ("card_busy_pct_median", "card busy %"),
):
    values = [s[key] for _, s in rows if s.get(key) is not None]
    if not values:
        continue
    print(f"  {label:<20} median {statistics.median(values):8.2f}   "
          f"min {min(values):8.2f}   max {max(values):8.2f}")

print("  buckets ms/frame (median across runs):")
for label, _ in H.BUCKETS:
    values = [s["buckets"][label] for _, s in rows if label in s["buckets"]]
    if values:
        print(f"    {label:<16} {statistics.median(values):8.2f}")
PY

printf '\nlogs in %s\n' "$SET_DIR"
if [[ "$KEEP" -eq 0 ]]; then
  printf '(kept; --keep is a no-op for now so a run can be re-read)\n'
fi
