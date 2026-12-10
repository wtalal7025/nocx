# mc1h work state — fps deficit diagnosis and Jaxe perf port

## Request
Execute the approved plan `~/.cursor/plans/diagnose_fps_deficit_and_port_perf_work_ab61b3d0.plan.md`
without editing it. Diagnose why our tree measured ~36 fps where Jaxe claims 56.4 fps on an
RX 9070 XT, port the missing Jaxe 12.09.1 work, integrate HelixSR FSR4 + frame generation,
add low-end (8 GB / Series S) verification, and hold the release gate (v0.0.5 untagged,
testing-only) until all criteria are met.

## Environment (measured)
- Linux host, X display `:0`, root screen 5120x1440 (two 2560x1440 halves).
- Game: `/home/zac/Games/Grand Theft Auto VI/game/game_scarlett_master.exe`
- Config actually loaded: `~/.config/nocx/linux.env` (there is **no** `linux.env` in the repo;
  `linux/run.sh:10` -> `nocx_load_config` reads `$NOCX_LINUX_CONFIG` or
  `~/.config/nocx/linux.env`). A stale `NOCX_LINUX_CONFIG=/dev/null` in the shell environment
  silently disables the whole config, so every harness launch must unset
  `NOCX_LINUX_CONFIG`, `NOCX_LINUX_DATA`, `NOCX_LINUX_CACHE`, `NOCX_LINUX_LOG`.
- Active settings from that file: `NOCX_UPSCALER=fsr`, `NOCX_UPSCALER_SCALE=0.6667`,
  `NOCX_FRAME_GENERATION=off`, `NOCX_RESOLUTION=2560x1440`, `NOCX_CONSOLE=series_x`,
  `NOCX_FRAME_RATE=0`, `NOCX_SKIP_INTRO=1`.
- Cross-built binary: `target/x86_64-pc-windows-msvc/release/nocx.exe` via `linux/build.sh`
  (cargo-xwin). Contains the ported pager / heapfeed / cardmem / 0.9.1 items.

## Title behaviour that governs every measurement
- The title opens on an **account picker** (OCR of the screen reads `ACCOUNT PICKER PLAYER`
  at x=1991..2371, y=1338..1361 of a 2503x1408 capture). It renders at 11 draws/frame.
- **Pad input does nothing on the picker**: a run with 18 scripted A presses
  (`NOCX_INPUT_SCRIPT`) never left it. A **left mouse click** selects the profile.
- Heavy gameplay is 3000-8000 draws/frame. A set that samples the picker measures nothing
  useful, so every set has to get past it.
- `linux/run.sh:525` truncates `play.log`, and only after its own setup: for the first
  moments of a run the file still holds the previous run's lines.

## Decisions
- Unattended sets click the picker through XTEST instead of waiting for a human.
  `tools/perf_click.py` finds the game's own X window by name (`nocx`), clicks its centre
  while draws/frame <= `--picker-draws`, and stops as soon as a heavy scene appears.
  `tools/perf_run.sh` runs it during the settle window; `--no-click` disables it.
- `perf_click.py` only trusts frame lines whose own timestamp is at or after its start
  (floored to the second, because log stamps have no sub-second part). Without that it read
  the previous run's heavy scene, reported "heavy scene after 0 clicks" and let the set
  sample the picker. Regressions covered by six cases, all passing.

## Changed files
- `tools/perf_click.py` (new) — XTEST clicker for the profile picker.
- `tools/perf_run.sh` — `--no-click` flag, `CLICK_PICKER` default 1, clicker launched per
  run into `$SET_DIR/run<N>.click`, `LIVE_LOG` hoisted above the run loop (it was defined
  only after the loop body used it), `set.txt` records the clicker setting.
- `linux/run.sh` — `--print-env` default string fixed (an apostrophe inside a
  `${VAR:-(...)}` default passes `bash -n` and fails at run time).

## Measurements
- `clicktest-20261209-214906` (1 run, ported binary, uncapped, 2560x1440, FSR amd payload):
  fps median **39.90**, 5% lows **29.07**, ms/frame 25.00, card busy 96%,
  cpu preparing 5.50 ms, frame p95 34.40 ms. Largest CPU buckets: `small` 3.86 ms,
  `land` 4.90 ms, `card` 1.04 ms, `queue` 0.90 ms, `tex` 0.65 ms.
  Reached the heavy scene after 6 clicks (7577 draws/frame).
- `base-ports-20261209-215151` — **void**: the clicker bug above made it sample the picker.
- `base-ports-20261209-215902` — **37.50 fps median, 29.76 lows**, card busy 96%,
  cpu preparing 6.65 ms (3/3 runs). Buckets: `land` 5.30, `small` 3.90, `card` 1.16,
  `queue` 1.00, `tex` 0.90.
- `hlx-ports-20261209-220859` — 34.65 / 27.03. Over the shared band HLX FSR 4.1.2 is
  **3.6 fps slower** than AMD 4.1.1 (`card` bucket +1.06 ms). Keep AMD's payload.
- `fg2x-ports-20261209-221900` — 35.40 / 29.59 title fps. The harness calls this WORSE,
  but the log's fps counts title frames only (`Meter::frame`, host.rs:13242, is not
  called by `dlssfg::present`, dlssfg.rs:1097). Presented rate from the overlay:
  `41 (83) FPS`, ratio 2.02x.
- `fgdiag-20261209-225249` — **void**: exited code 1 on the picker, no heavy scene.
- `fgdiag2-20261209-225959` and `diag-nofilter-*` — **not usable for fps**: the
  `diagnostics` feature costs ~30 ms/frame (36-40 ms preparing against 7.0-7.5 ms
  release, same scene weight). Two runs, with and without a DEBUG filter, both slow.
  Diag is for the frame-generation counters only.

## Open defect found 2026-12-09: owned slab default is inverted against Jaxe 12.09.2+

`crates/nocx-gpu/src/ownedslab.rs` (untracked in git) is **on by default**:
`let on = !std::env::var("NOCX_OWNED_SLAB").is_ok_and(|v| matches!(v, "0"|"off"|...))`.
Jaxe 12.09.3 has it **off unless `JAXE_OWNED_SLAB=1`**, with the reason in the
source: "On by default it froze and removed the GPU on RX 7900 XT/XTX, 9070 XT
and 7600 cards after the world loaded." `NOCX_OWNED_SLAB` is not set in
`~/.config/nocx/linux.env`, and today's runs log `on=true` on an RX 9070 XT
(adapter `AMD Radeon RX 9070 XT (RADV GFX1201)`). Call sites: `shadow.rs:1974`,
`shadow.rs:1977`.

## Not a regression (checked, so it is not re-investigated)
- `taa = 0` in the game's `settings.ini` predates today's runs
  (`play.log.base-0667-clean`, 17:30, already `taa=0`). The clicker's window-centre
  click toggled it 0 -> 1 -> 0 fourteen times; net value is back to 0.
- The release binary was built 20:55:33 and no release-path source changed after
  it except `linux/run.sh`'s `--print-env` default string.
- The diag build did not touch `target/shader-replace` (mtime 12-08 20:11); the
  game reads `Z:\home\zac\jaxe-linux\Larp\bin\shader-replace-merged` (12-07 22:23).
- `NOCX_LOG` is not set in `~/.config/nocx/linux.env`.

## Notes split out of QuestionsforImprovements.md
`/home/zac/Projects/testing/improvements/`: `01-upstream-releases.md`,
`02-known-bugs-and-fixes.md`, `03-helixsr-and-fsr4.md`,
`04-direction-and-goals.md`, `05-measurement-state.md`.

## Payload identity (measured, for the Phase C A/B)
- `bin/fsr/amd_fidelityfx_upscaler_dx12.dll`
  sha256 `aad4fccccb29084a655f9a4f9f613bd22c8c03fb4a0f8840148cc6543b4ccace`
- `bin/fsr-hlx/amd_fidelityfx_upscaler_dx12.dll`
  sha256 `8b3def5f363e3221c484ef6d196360c4695ac0ea66c02d8a88c26f51fc63fc94` — distinct
  binary, carries `HLX_FSR.log`, `HLX_FSR_skip.txt`, `hlx_fsr4.ini`, so `--fsr-payload hlx`
  is a real HelixSR A/B and not a copy of AMD's.
- `bin/fsr-hlx/amd_fidelityfx_upscaler_dx12.amd.dll` — same sha256 as `bin/fsr`'s upscaler
  (the AMD fallback kept beside HLX).
- `bin/fsr-hlx/amd_fidelityfx_framegeneration_dx12.dll`
  sha256 `e6843252f58b0341a0d80f6a20bc0d840643ee95bc48c22cac08745344577bb6`.
- Frame generation is **off** in the active config (`NOCX_FRAME_GENERATION=off`), so a frame
  generation set has to pass `--frame-generation 2x` explicitly.

## Next executable checks
1. Read `base-ports-20261209-215902` and record the set aggregate.
2. Phase C: `tools/perf_run.sh --label hlx-ports --fsr-payload hlx --runs 3 --settle 90 --seconds 90`,
   then a frame-generation set (`--frame-generation 2x`), then `tools/perf_harness.py compare`
   across matching draw bands only.
3. Phase D: `--card-budget 8192`, then `--console series-s` (which pins 1920x1080).
4. Release gate: keep v0.0.5 untagged until all four plan criteria are met.
