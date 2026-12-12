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

## v0.0.5 fast-ship (plan `~/.cursor/plans/v0.0.5_fast-ship_catch-up_609ccd3b.plan.md`)
Commits on `wip/16-phases`: f7a4f2f (Jaxe 10.1 translator switches, hang fixes, RT
barriers, residency), 4d490d5 (indirect split, nodof `NOCX_DOF=off`, over-budget
reclaim), 568a10d (ReBAR shadow uploads, opt-in), 424303a (`NOCX_PRELOAD=exit|play`,
`preload-progress.txt`, raised workers while held), 5ae8c2e (launcher glass restyle,
Prepare timer + 32-entry marker `~/.local/share/nocx/prepared.txt`, sixm toggle).
- Release exe in target/ predates 424303a (sha256 434a2797…7f93): rebuild after the A/B.
- sixm p11.91 fetched to `~/.local/share/nocx/sixm/` (sha256 matched GitHub digests);
  enabled copies go to `<nocx.exe dir>/mods/`. Not yet enabled on the real layer.
- Launcher checks run: py_compile; Prepare success/fail paths driven with a fake run.sh;
  rendered screenshots in `.temp/launcher-shot/`. Not run against the real game yet.
- A/B chain `.temp/ab-ports.sh` → `.temp/ab-ports.log`, results `.temp/perf/ports-*`.
- Waiting on A/B (they read linux.env): linux.env:36 NOCX_SHADER_REPLACE repoint,
  linux.env:264 NOCX_RESOLUTION, sixm in-game F7 test, Prepare on the real game.

### 2026-12-10 22:30 — ports, release
- f9217a0 NOCX_TILES_AFTER_COPIES (MiniXS port, default on, "0" = off). Compiled; no game run yet.
- a2516df NOCX_SHADER_OPT bits 262144 (median between constants) and 524288 (native fract, AMD only). Opt-in; no game run yet.
  MiniXS RDNA_FLOAT MAX_MIN = our bit 2048; LEGACY not ported (needs `bounded` range analysis).
- Release target/…/nocx.exe at a2516df: sha256 20c968aa1903facb3c5dd1f7aae5a294bef83986c0d25902174a05f66d8b9ea4
  (434a2797… was the pre-port exe; ports-base A/B ran on it). Watch: CARGO_TARGET_DIR=target-dev leaks into release builds.
- Game runs need the user's OK (A/B chain relaunches every ~5 min).

### 2026-12-11 00:35 — ab-v2 results (exe 20c968aa, 3×90 s per set, heavy = 3000+ draws)
- Heavy-scene medians: base 39.7, tiles-off 40.4, medfract 40.1, join 40.3, rebar 40.0, slab 40.8. Pooled 1% lows 28.2–29.0 for all, 0.1% lows 17–20, 1.2–1.8% frames >33 ms. Card busy 97%.
- Base is not a clean reference: runs 1–2 were a lighter scene (~6,000 draws) with cpu preparing 7.2–7.4 ms (still warming), run 3 39.0 @ 8,163 draws.
  Spread within one set is 1–2 fps (slab 39.8–41.9), so no switch is separable from noise. Defaults unchanged.
- 1% lows are quantized by the 1 ms histogram bins (29.0 = the 34 ms bin, 28.2 = 35 ms).
- Gate (1% low ≥ 30) not met. GPU-bound: next lever is GPU work (render scale, cross-queue overlap), not CPU switches.

### 2026-12-11 01:10 — ab-scale results (exe 20c968aa, NOCX_CARD_CLOCK=1, 2×90 s per set)
- ref-a 39.7 / render scale 0.5 39.5 / NOCX_ONE_QUEUE=1 38.4 / ref-b 36.1 (median fps, heavy windows). 1% lows 26.0–28.2.
- Render scale does not move fps: the card's ~25 ms/frame is not pixel-bound (geometry, draw count, shader cost or fixed-size passes).
- Queues: both queues busy at once only 4.2–5.6 ms/frame; the compute queue stands waiting 15–17 ms, graphics ~0.2 ms.
  One queue costs ~1.3 fps, so async overlap is worth little: the graphics queue is the critical path.
- ref-b fell 3.6 fps vs ref-a with the same settings: run-to-run drift is larger than any switch. Possible thermal (mem 74 °C at idle); temps not logged during runs.

### 2026-12-11 01:35 — 15-min soak with sensors (.temp/temps-soak.csv, .temp/perf/soak-temps-20261211-011523)
- Not thermal: edge ≤51 °C, junction ≤67 °C, memory ≤76 °C. Fan often 0 rpm.
- The card is under-loaded while "97% busy": in busy samples, mean 176 W of a 330 W cap at a mean sclk of 2845 MHz,
  and heavy windows early on ran at 2100–2400 MHz / ~100 W. fps follows draws (corr −0.80), not clock.
  Reading: bubbles or serialization between the work, not shader ALU or pixels (fits render scale changing nothing).
- amdgpu power profile is BOOTUP_DEFAULT with performance level auto. Next cheap test: 3D_FULL_SCREEN profile (needs root, user runs it).
- Soak gate: 1% low 25.3, 5.0% of frames over 33 ms; scene median only 4,724 draws.

### 2026-12-11 01:46 — 3D_FULL_SCREEN power profile (user ran sudo; reverts at reboot), .temp/perf/pp-3dfs-20261211-013638
- 2×90 s: median 42.6, pooled 1% low 29.9, 0.1% low 16.0, 0.91% of frames over 33 ms, draws median 6,665 (lighter than ref-a 7,363).
- Shared band against sc-ref-a: median 40.8 → 42.6, 1% low 26.7 → 29.9, slow frames 2.52% → 0.81%.
- Clock dips below 2000 MHz in busy samples: 2.9% (5/171) vs 6.8% in the soak. Power still only ~122 W: the card stays under-loaded.
- Only 2 runs against a 3.6 fps run-to-run drift: promising, not proven. Not shippable in nocx.exe (needs root); launcher candidate: gamemode
  `[gpu] apply_gpu_optimisations=accept-responsibility`, `amd_performance_level=high` (check the gamemode docs first).

### 2026-12-11 02:00–03:05 — where the card's time goes
- dg-diag (diagnostics build, target-diag): per frame 700 title barrier calls, 853 globals kept, 1,658 texture barriers, 39 depth-twin copies.
- NOCX_EXP_NO_GLOBAL=2 renders white (expected); 35.6 fps, so dropping shading barriers did not speed it up (white output confounds).
- ct2 (NOCX_CARD_TIMES=1, release 20c968aa, 42.6 fps, ~5,350 draws): graphics queue runs 15.9 ms of work a frame; 7.8 ms idle
  between lists, of which 3.2–3.4 ms stands at waits for the copy queue (~12/frame, ~0.27 ms each, copies sent ~5.6 ms ahead,
  0.3 MB/frame). Compute queue work only 1.2 ms. COMPUTE_TYPE is DIRECT: graphics and compute likely share RADV's one gfx ring.
- ab11ce5 NOCX_COPY_DIRECT=1 (copy queue + lists direct; default off). Release ab11ce5 sha256 516027001035f82e15237a744333b1646e85ae179155b9d11e05b03275abd06d.
- perf_click max clicks 6 → 40 (cold caches used the six up at the picker). linux/run.sh NOCX_EXE_PATH override.
- Running: .temp/ab-copydirect.sh (warmup3, then ref/on/ref/on, 2×90 s each, card times on).

## 2026-12-11 overnight: fold-sends A/B did not measure anything
- `.temp/ab-fold.sh` (release d8a7ab3, sha256 46518003...bdd): warmup4 reached heavy, then all 8
  runs (fs-off/fs-on x2) stayed on the account picker at 11 draws/frame. The rerun
  `.temp/ab-fold2.sh` (no warm-up, under `gnome-session-inhibit`, `PROTON_USE_XALIA=0`) was
  stuck the same way and was stopped. NOCX_FOLD_SENDS has **no fps result yet**.
- Cause (journal evidence): Xwayland sends XTEST through the GNOME remote-desktop portal. The EIS
  session dropped at 02:11:56. Each new portal dialog is followed by `[xwayland ei] EI_EVENT_SYNC`
  only once it is answered. The dialog opened at 04:01:11 never got that, so XTEST clicks were dropped.
- Ruled out: screen lock/idle blanking (LockedHint=no, ScreenSaver inactive; GNOME idle-delay is
  300 s, so chains now run under gnome-session-inhibit anyway), and window geometry (unchanged,
  2503x1408+2588+32). Proton's Xalia helper window (7x33 at 3836,706) overlapped the click point,
  but with Xalia disabled the runs still did not advance.
- A uinput absolute pointer moves the X pointer 1:1 (checked at 3 points), but one uinput click
  also did not leave the picker. Suspected: the unanswered shell dialog is modal and takes clicks.
  Not confirmed, because an X capture cannot see shell overlays.
- `tools/perf_click.py` now defaults to a uinput backend (`--backend auto|uinput|xtest`).
- Next check: user answers or closes the pending GNOME dialog, then run `.temp/ab-fold2.sh` under
  `gnome-session-inhibit --inhibit idle:suspend` with `PROTON_USE_XALIA=0`.

## 2026-12-11 11:26-12:03: NOCX_FOLD_SENDS A/B (release d8a7ab3, XTEST clicker, portal granted)
- 4 sets (off,on,off,on) x 2 runs, all reached heavy. Shared band 3799..6566 draws:
  fps median 41.9 -> 43.0 (+1.1), 5% lows 33.2 -> 34.2.
- Pooled over all heavy frames: 1% lows 28.2 -> 30.8, under-30-fps frames 1.60% -> 0.78%, 0.1% lows 17.4 -> 16.0.
- Card-time gaps per set (off1/off2 vs on1/on2): the gap after uploads into texture objects goes
  0.50/0.54 -> 0.00/0.00 ms (the case folding targets), copy waits 3.55/3.39 -> 2.62/2.41 ms.
- Decision: keep NOCX_FOLD_SENDS on by default. Verified on RX 9070 XT (RDNA 4) only.
- uinput clicks put the pointer in the right place but never got past the picker. perf_click is back to xtest by default.

## 2026-12-11 12:14-12:51: moving-route benchmark (user: static scene is not representative)
- Save: 70% Vice City (`~/Downloads/7952987A - 70 percent`), copied read-only to
  `~/.local/share/nocx/bench-pristine-vc70` with the user's current settings files. Each run
  restores it into `bench-data-vc70` via `NOCX_PERF_BEFORE_RUN`, because the title autosaves during
  runs (SARC0015 went v20 -> v31). Without the restore, runs drifted from the route.
- Route: `tools/routes/vc70-95.script`, recorded by the user with `NOCX_INPUT_RECORD` (commit 5ff6e88).
  Times are `w<s>`, counted from the world load. Draws match the recording window by window until ~90 s.
- Runner: `.temp/ab-route.sh <label> <runs> [ENV=..]`. Measure with `perf_harness --world 5:95`.
- Baseline, release 89a09962...4853 (5ff6e88), 3 runs: median 34.0 (33.5-34.7), 1% lows 19.8
  (19.0-21.1), 0.1% lows 9.5, under-30 frames 14.3% (12.5-17.0%). The static scene gave 43/31.
- `pkill -f "release/nocx.exe"` never matches: the process path uses backslashes. Use `pkill -f 'nocx\.exe run'`.

## 2026-12-11 13:04-13:23: NOCX_COMPUTE_CPU_WAITS route A/B (release 24703743...758f, f1f9f31)
- Hypothesis: compute-queue fence waits on the shared RADV graphics Vulkan queue hold back
  graphics submissions ("sent and not begun, no wait put on the queue", 4.5 ms/frame).
- Off x3: median 34.0, 1% lows 20.2, under-30 13.9%. On x3: 34.6, 19.8, 14.6%. Noise: **rejected**,
  stays default off. No hang and no "still waiting" warnings with it on.
- Open lead (card times on the route): "a list the queue had and not begun, after list start, before
  a draw or dispatch" is 4.2 ms/frame over ~136 lists. That is the time from each list's start to its
  first draw or dispatch, where the layer's preludes and barriers run.

## PengVIn comparison (2026-12-11, RX 9070 XT, ref/radrel 7ae3cb1, patched Mesa 26.3.1)
- First bench crash was the title's 30 s hang watchdog (no precompiled shaders, --precompile off). `pengvin shaders compile`: 38509, 0 failed, ~5 min.
- Same vc70 spawn, idle, FSR4 quality ~1706x960 -> 2560x1440, title presents only:
  PengVIn ~51 fps steady (pv-idle.log); nocx 36.3 median, 1% lows 26.0, card busy 95% (.temp/perf/idle-vc70-20261211-140209).
- PengVIn downtown flight bench: 42 avg over 140 s, 35-54 per 5 s bin; aborted "player left the flight vehicle" (pv-bench2.log). No 1% lows (log has 5 s bins only).
- Not compared: our walking route on PengVIn (its input scripts are keyboard-only). In-game settings may differ (nocx forces shadows medium etc.).

## Plan v3 Phase 0 (2026-12-11, ACT; user chose C + port PengVIn GPU path)
- PengVIn on stock Mesa 26.3.2 (`--set driver.vulkan=host`): does not start. "nothing maps the title's memory on this card" (maxBufferSize 0xfffffffc vs title addresses 0x2000000000). Patched RADV maps title memory at its own VAs (no heapfeed-style copies). => Port requires shipping patched Mesa (RDNA2/3/4 with ReBAR).
- nocx idle at vc70 spawn, game-default quality (bench-pristine-vc70-def, sharpening off): 33.0 fps, 1% lows 23.5, card busy 94% (.temp/perf/idle-vc70-def-20261211-142552). With user's settings.ini (taa 0, lod_scale 0.5, ...): 35.6 / 25.3. PengVIn defaults: ~51. Gap at equal settings ~55%.
- Sharpness: unresolved. nocx captures are half size (.temp/sharp-compare.png); PengVIn has no capture. Needs full-size screenshots of both at the spawn.

## Plan v3 Phase 1 (2026-12-11 14:31-15:03, ACT; sharpness dropped by user)
- 13cf2e4 splash (crates/nocx-gpu/src/splash.rs): logo on black over the title's first screen (key 32,32,44), prompts moved under the logo as runs of text pixels; closes on the first other picture or world load. NOCX_SPLASH=0 off. 8-bit back buffer only.
- bf1bedb pipelines' hold bar under the logo; in-play batches without bar (NOCX_PIPELINE_BAR=1 keeps it).
- Tests: 4 splash unit tests pass (cargo xwin test under wine). Game runs (bench vc70, idle): splash shown -> first screen -> prompts moved -> closed; bar fills under logo; in-world 37.6 / 35.8 / 36.0 fps (earlier idle 36.3, noise).
- changelog v0.0.5; package.sh: refuses bin/nocx.exe != target build (bin held the Dec 8 v0.0.4 exe), drops bin/fsr-hlx.
- dist/nocx-v0.0.5-linux-x86_64.tar.gz sha256 67a22d95af0641264f7c0bc6299984c1c256ec151c537215df6e7a656172a481, nocx.exe 89eff906d9000eac. Not tagged, not published.
- Next: Phase 2 (port PengVIn GFX10->SPIR-V + Vulkan backend; needs patched Mesa shipped).

## Pre-Phase-2 polish (2026-12-11 15:00-16:40, ACT; uncommitted at time of writing)
- splash.rs: bar is a 4x4-supersampled capsule (track + fill), re-uploaded only when filled px change. Test the_bar_has_round_ends.
- Prompts: NOCX_PROMPTS auto|keyboard|controller|off (xbox -> controller). Auto+MnK = Style::Live: key caps in place + copies of each pad sprite exported at 200+n (gfx.rs with_copies, ABC class block per RICO); iconswap serves 200+n while gameinput::pad_in_use(). Off = Style::Hidden (empty shapes). Launcher ComboRow "Button prompts"; F10 menu row 4 choices.
- larp ports: rayquery TMin clamp (67f33f4); host.rs wait_long polls device removal each 1 s (no hard exit while device present).
- Checks: cargo xwin test nocx-formats 46, nocx-gpu 154, nocx-hle 74, nocx-shader 10 pass; nocx-game 61/62 (font glyph test needs Segoe UI Symbol under wine; pre-existing). Release build ok.
- Game runs (vc70 route, release 15:36): prompts-check2-20261211-154646 3/3 reached world, 34.7 fps median, 5% lows 26.8 (today's 3-run sets 34.1-34.6). prompts-check-20261211-153627: 2/3 stalled on the picker (11 draws, clicker lost the window after 4 clicks); same stall seen before these changes (ng2 13:29, fs-* 04:00). Logs: icon movie redrawn 53858 bytes; with the script's pad, iconswap served asked=25,30..33 -> 225,230..233 pad=true. Not seen on screen (no screenshot).
- Shader 0873f80dd84a3c5c (the only t-min register sites) is replaced by Larp/bin/shader-replace-merged on this machine, so the clamp is not exercised here.
- VRAM (sysfs card1, 5 s): vram-soak-20261211-155511 (12 min, player idle after 95 s route): 11.6 -> 13.6 GB, +191 MB/min from min 3, flat 10->11 min; GTT flat ~1.03 GB; RSS +70 MB/min. Layer host copies flat (~6400, 985 MB), deferred releases drain; RT tiles 150 -> 280 MB. Remaining growth unattributed. 30-min soak: vram-soak30-*.

## 2026-12-11 16:37-17:35 (ACT: "go on" + Dragon rename + font)
- a1a6b5b: key caps use the title's own font (gta_art_deco_bold / _condensed_bold from the font library handed over before the icon movie; port of PengVIn RICO gamefont.rs, gamefont.rs here); own vector arrows/Enter/Backspace; labels in capitals, words in the condensed cut. Root cause of the old look: GDI asked for Segoe UI, absent in Proton prefixes -> serif fallback (user screenshot). Seen in game: "F" and "SHIFT" under the splash logo match "ACCOUNT PICKER"/"PLAYER" (.temp/perf/shots-164929/0010.jpg). In-world key caps not captured on screen yet.
- Dragon: docs/assets/dragon-logo.png (from ~/Downloads/dg.png, 1600x400 RGBA) on the splash (seen in game), README; window title " | Dragon ...", overlay release row, launcher title/sidebar. NOCX_* / folders / nocx.exe unchanged.
- draw.rs: a root CBV without a host copy (root_view_fast None: no slot, or scratch full) or not set by the title is bound to shadow::zeros() (64 KiB) instead of left unset; logs "root constant buffer: no host copy..." once and counts by powers of two. Hypothesis for the SQC null-page fault (16:21, vram-soak30-20261211-160829: SQC data page fault at 0, gfx ring timeout, device removed 0x887A0005, ring reset ok). Not yet shown to be the path: fault-soak1 (old binary, 30 min, 16:52-17:23) did not fault; fault-soak2 (new binary) stalled at the picker.
- VRAM (fault-soak1, 30 min, idle after the 95 s route): 12.4 GB at 5 min -> 14.4 GB at 30 min, slowing; layer host copies flat 986 MB; RT tiles 94-209 MB without trend. Remaining growth unattributed. NOCX_LOG=info,nocx_gpu::hostmem=debug writes the per-pool line every 30 s (use it on the next soak).
- Harness: picker stalls are the GNOME remote-desktop portal dropping XTEST until its dialog is answered (perf_click.py header). Not answered by the agent. perf_click now matches Proton's window class steam_app_default or the " | Dragon " title (the IDE window had "nocx" in its name).
- Next: user answers the portal prompt; then 30-min soak with the new binary and NOCX_LOG above (look for "root constant buffer" lines, faults, per-pool VRAM); screenshot in-world key caps.
- fault-soak3 (17:33-18:05, build a1a6b5b, portal granted, NOCX_LOG hostmem=debug): no GPU fault, no "root constant buffer" zeros line (path never taken). VRAM 12.48 GB at 5 min -> 12.62 GB at 30 min (flat). Layer pools on the card 7581 -> 7589 MB over 24 min. Player was busted mid-run and respawned, so fps (39.5 median) is not comparable to route runs. Prompts swapped to pad pictures by log (25->225, 36->236, 4->204...); no button prompt captured on screen (frames 29-31 show a phone call box).
- Fault status: 1 occurrence in ~90 min of stock play over 3 soaks; cause unconfirmed.
- kbd-visual (18:56, NOCX_PROMPTS=keyboard): in-world key caps seen on the weapon wheel: Q (bold), F (bold), SPACE (condensed) in the title's font (.temp/perf/shots-kbd/0022.jpg, zoom-*.png). In keyboard mode the scripted pad keeps key caps (shown=asked).

## Phase 2 sizing + patched-Mesa trial (2026-12-11 19:00-, ACT)
- PengVIn (ref/radrel 7ae3cb1) GPU path: pengvin-shader gfx10 decoder 10.5k + spirv emitter 80k lines; pengvin-gpu vk backend 40.8k on a 73.7k d3d12x layer. Ours: nocx-gpu 124k, nocx-shader 48k.
- User decision: Mesa first only. Measure what Dragon gains from PengVIn's patched RADV/ACO on our vkd3d path, then decide; no wholesale copy of PengVIn (our fixes/bugs differ).
- Patched Mesa: ~/.local/share/PengVIn/deps/mesa-inst, Mesa 26.3.1 fec8830e9c + patches/mesa.patch sha256 690e516c... (tree verified with git apply --reverse --check). Built -march=native (not shippable as is). driverInfo "Mesa 26.3.1 (git-fec8830e9c)"; host is "Mesa 26.3.2 - PikaOS" (A/B also differs by version).
- Patch content: ~2.5k lines amdgpu BO "unified memory" (UM) mapping, 650 vtn_amd (PengVIn's SPIR-V AMD ops), probe; UM/stats behind RADV_UM_* / probe / PengVIn usage. smem null-PRT fixup is for PengVIn's identity-VA layout. Always-on for vkd3d: ACO correctness fixes (patches/upstream/*), small meta/descriptor changes.
- Injection: VK_ICD_FILENAMES + VK_DRIVER_FILES = mesa-inst/share/vulkan/icd.d/radeon_icd.x86_64.json through linux/run.sh/umu; loaded lib confirmed in /proc/<pid>/maps.
- Cold cache: new driver cache UUID -> ~55k pipelines rebuilt behind the splash (~7 min). pvmesa-smoke / pvmesa-warm never reached the world (picker click stalled after 5 clicks while the splash held). Cache warm at 19:16:35.
- pvmesa-20261211-191911 run1: title int3 (0x80000003) at nocx-image+0x31f50, 1.5 s after GPU init, under our global_table_bound detour (hooks.rs:1043) -> inside the title's own table bind. Never seen in earlier perf logs. run2 reached the world without a crash. Not yet known whether the patched driver causes it.
- .temp/ab-route-n.sh = ab-route.sh with SECS override.
- Result (vc70 route, release b5bc346, warm caches both): patched pvmesa-20261211-191911 2/3 counted (run1 title int3): 33.4 / 33.9 fps, median 33.65, 5% lows 25.96, card busy 94.5%. Stock stockmesa-20261211-192712 3/3: 33.7 / 34.4 / 32.3, median 33.70, 5% lows 26.56, card busy 94%. Buckets equal (small 5.0, land 6.1-6.2, card 2.2). No gain from the patched driver on the vkd3d path; PengVIn's advantage needs its own backend (UM mapping), not the driver alone.
- Costs seen with the patched driver: ~7 min cold pipeline rebuild (cache UUID), one unexplained title int3 in 4 launches, -march=native build, version 26.3.1 behind host 26.3.2.

## Option A: GPU-side gap, own code (2026-12-11 19:52-, ACT A)
- Correction of the premise: on the route the card is idle only ~1.7 of ~29.6 ms/frame and the submitting thread never waits for it (.temp/cardclock.py over stockmesa-20261211-192712). GPU-bound; the CPU buckets small 5 ms / land 6 ms run ahead and do not set fps. Earlier notes agree: render scale 0.5 changes nothing, card at 120-176 W of 330 W while "busy", fps follows draws.
- Card times (ng2-20261211-132354): heaviest draw 0.77 ms; gaps on the graphics queue: sent and not begun with no wait 5.2 ms, after lists with no draw/dispatch 3.8 ms (~139/frame, ~27 us), copy-queue waits 2.3 ms, inside submissions 1.5 ms. ~227 lists in ~30 submissions/frame.
- Lead from PengVIn d3d12x/barriers.rs: images stay GENERAL; per-image barriers so RADV skips full L2 wb+inv on GFX12. Stock RADV 26.3.1 radv_src_access_flush: shader write before a barrier naming no L2-coherent image -> AC_BARRIER_INV_L2; vkd3d-proton master maps buffer barriers to globals, UNORDERED_ACCESS -> SHADER_READ|SHADER_WRITE, NO_ACCESS -> NONE.
- barriers.rs `l2` module: NOCX_L2_BUFFERS=1 (default off) takes UNORDERED_ACCESS off a title buffer entry's before when its after is only VB/CB/SRV/UAV; "cpu profile5" line counts per frame in every build. 2 unit tests pass (wine). Release ca7cdea9...6bd7.
- ab-l2 (off,on,off,on x2, route): ~440 UAV-before entries/frame, ~345 taken off with the switch, ~92 kept, ~8 any-access. fps medians off 35.1/33.8/34.9/33.9, on 33.3/32.9/33.7/34.2; ms/frame off ~29.0, on ~29.9; card busy 94% both. Rejected: L2 flushes from global barriers are not the gap. Screenshot shots-l2on1/0029.jpg looked normal.
- Denoiser doc (Downloads/.../disable-denoisers.md, larp frontier, same build b99f876b74d4a77f): only RadianceSpatialFilter 8cb27ccf2d50c606 is in the card-times top 40 (0.29 ms); the other 27 hashes are each < ~0.19 ms. Dragon has no RR / FSR Redstone ray regeneration. Disabling denoisers only matters with an ML denoiser in place.

## A3: RGP capture of one heavy frame (2026-12-11 20:42-22:xx)
- Capture .temp/perf/rgp/nocx.exe_2026.12.11_20.42.07_frame21363.rgp (RDTS 2026-10-02, RGP 2.7.1.13; MESA_VK_TRACE=rgp, stock Mesa 26.3.2). ~23 ms frame.
- Barriers 0.22% of the frame, 84 L2 invalidations; context rolls low. Confirms the l2 rejection.
- Low-occupancy stretches on the graphics queue: ~0-2.6 ms, ~2.6-5.2 ms, ~11.7-12.8 ms. The 2.6-5.2 ms one is chains of ~5 tiny dispatches (1x2x1, 1x1x1, 5x1x1, 25x1x1 groups of 16x16) between global UAV->UAV barriers, CS 09aa8f1ed0e7ddf8, 455155758fa62e07, be50512037dc9c15, 3e56fd579094f2e1, bdc2d680b88d76fd, e201dc2609e5816e.
- CS 09aa8f1ed0e7ddf8 (event 1272/1307): 8 waves wave64, 96 VGPR, 16 KB LDS, each wave ~455 us. Instruction timing (2 waves): VALU 218,300, SALU 7,172, VMEM 48, SMEM 106, LDS 544; VALU busy 33%. Hot block _L15 (16 iterations/wave) is long unrolled integer code with s_mov 0x38000000, s_movk 0x7e00, v_bfe_u32 x,13,10: the constants of lower.rs f16_bits (16-bit float results rounded on the bits, ~40 instructions each).
- Why: NOCX_SHADER_OPT unset = 127; OPT_NATIVE_F16 (128) is opt-in, play.log "native16=true asked=false". Exact native forms exist: 128 + OPT_F16_RNE 131072 + OPT_F16_OPS 65536 + OPT_F16_WIDEN 32768 (RTZ results stay on the bits).
- RGP labels are vkd3d-proton's shader hash: FNV-1 64 over the DXBC container. .temp/vkhash.c matches them to ~/.local/share/nocx/cache/shaders entries ("VSH1", u32 version, u32 length, container, binding trailer); every label found (several cache keys per container, one per translator build).
- Warm-up f16-warm (20:52-21:08): 55.6k pipelines remade, first ~5/s (translation), then ~80/s; 0 left at the end.
- perf_run fix d7e071d: the clicker had --timeout = settle (30 s) and was killed before the window took clicks; now it gets --click-timeout (300 s) and settle starts after it. Still seen: 2 of 12 runs held at the picker through all 40 clicks (11 draws), off and on alike.
- Route A/B (release ca7cdea9, world 5:95 medians, draws ~7,100-7,550 only): off 31.1, 29.0; on 32.1, 31.1, 32.6. Inside the route's spread (other runs 5,000-5,700 draws, 33-37 fps).
- Card times (NOCX_CARD_TIMES=1, f16ct-off2 vs f16ct-on1+on2, .temp/cardtimes.py): graphics-queue work 20.40 -> 18.79 ms/frame (-1.6 ms, -8%); "between lists" +1.36 ms; fps 32.7 vs 32.4/32.7. The card does less shader work and waits longer: the frame is set by the gaps between submissions, not by shader ALU.
- Screenshots shots-f16on1/0122.jpg, 0108.jpg (world, native f16): no visible corruption at screenshot scale.
- A1 sizing against MiniXS 2.1.1: LICM (opt bit 128 there) adds nothing on RADV, which runs nir_opt_licm with no filter (radv_pipeline.c:387, Mesa 26.3.1), hoisting every reorderable invariant from any block. MESH_LS32 folds meshes only on 32-lane hosts; ours translates for 64 (log "lanes=64"). TILES_AFTER_COPIES already ported (f9217a0, default on). RDNA_FLOAT: MED3/FRACT ported (a2516df, A/B noise earlier); MAX_MIN/LEGACY are inexact there; our exact MINMAX_CONST 1024 / MINMAX_EQUAL 4096 never A/B'd. BARRIERS (dedup of adjacent/read-after-read dx.op.barrier) not ported; RADV has no barrier-combine pass; benefit unknown (needs a count).
- MiniXS has no native f16 path (lower.rs f16_bits only): native f16 is ours alone.

## Step 1: gaps between submissions (2026-12-11 22:30-)
- Heavy frame (f16ct-off2, NOCX_CARD_TIMES): graphics work 20.4 ms; between lists ~10 ms. Of "sent and not begun" (the GPU had the submit and had not started it): no wait 2.66 ms in 9.1 stretches, copy wait 2.74 ms in 12.2, other queue ~1.3 ms in ~3.5. Per stretch those are all ~225-290 us. Submissions were sent ~8 ms before the previous list ended (not late). Copy waits are not a longer stall than a submit with no wait.
- The title calls ExecuteCommandLists 17.9 times a frame, 11.7 ms of CPU inside the call, and Signal 17.9 times. vkd3d-proton's submission thread does one vkQueueSubmit per Execute and another per Signal (command.c worker; NO_STAGGERED_SUBMIT only regroups command buffers inside one Execute). Fence 0x1a61640 is signalled ~11 times a frame and reaches its value ~12 ms later: the CPU is ahead, the GPU is the limit.
- NOCX_SUBMIT_GROUPS (default on; 0 = one Execute and one signal per submission). Release e0d215c73791cfd50d9afe6ae74bf689374d9b8e69761f988a017f020da8e968. Heavy scene asks for 16 extra Executes a frame over 14 submissions. A/B (route, world 5:95): groups sent 33.2/33.0 fps, not sent 32.9/31.9. Card: "lists of one submission" 1.39 -> 0.64 ms; graphics between-lists 10.29 -> 9.97. The extra calls were already back to back. Not a win. Default stays on. Screenshot shots-grpoff1/0037.jpg (groups not sent) looked normal.
- What is left of the gap is the title's own ~18 Execute+Signal pairs. Merging those is a vkd3d change, not a layer one.

## no_staggered_submit (2026-12-11 23:03, no rebuild, exe e0d215c7)
- VKD3D_CONFIG=pipeline_library_app_cache,no_staggered_submit vs the default (pipeline_library_app_cache only). Same pipeline host both sides: blobs-ce3610e3421648bf, interface_key d62338c27677a64f. The flag is not part of vkd3d's shader interface key (device.c vkd3d_compute_shader_interface_key). Startup "being made" ~56k then 0 on every run, on and off.
- RADV GFX1201 has a graphics family (1 queue, also compute+transfer) and a separate compute family (4). vkd3d enables stagger only when two D3D12 queues share one Vulkan queue and one of them is DIRECT. No "Enabling staggered" line in the run logs either way (vkd3d logs that only on a change).
- World 5:95, similar draw counts: stagger on 30.5 fps at 7826 draws, 32.0 at 7247; off 31.4 at 7516. The off run at 38.2 fps had median 4525 draws, not the same scene. Graphics "sent and not begun" 6.68 vs 6.48 ms; "lists of one submission" 1.51 vs 1.32. No gain. Screenshot shots-stagoff1/0043.jpg looked normal.
- Frame generation is off in linux.env, so the case stagger exists for (a second graphics queue for FSR3) is not this setup.

## Exact min/max (2026-12-11 23:22, exe e0d215c7, no rebuild)
- NOCX_SHADER_OPT=5247 = default 127 | 1024 (OPT_MINMAX_CONST: plain FMax/FMin when one source is a non-zero constant) | 4096 (OPT_MINMAX_EQUAL: the two-zeros test as a float compare). Both exact (lower.rs max_min). 2048 (PLAIN, not exact) not set. Native f16 stays off (asked=false).
- Warm mm-warm1: 55k pipelines, ~6/s then ~70/s, 0 left before the A/B. The picker clicker timed out during the warm (40 clicks); the measured runs all reached the world.
- World 5:95: off 32.2 fps at 6606 draws, 33.0 at 7052; on 33.7 at 7056, 31.0 at 7418. 5% lows 24.7-25.1 all four. Card: graphics work 18.59 ms off, 19.81 ms on (on2 is the heavier scene). No shader in the top 16 dropped by more than 0.19 ms. Screenshot shots-mmon1/0046.jpg looked normal. Not enabled.

## vkd3d Execute+Signal (2026-12-12 00:08, read, not built)
- Proton Experimental vkd3d-proton is 91320c71a02fcd88 (files/lib/wine/vkd3d-proton/version), the same build the pipeline blobs logged. Source checked out at .temp/vkd3d-proton.
- d3d12_command_queue_Signal of a normal fence (command.c d3d12_command_queue_signal) does not call vkQueueSubmit. It arms a CPU callback on the previous execute's submission timeline. Our fences are D3D12_FENCE_FLAG_NONE (host.rs CreateFence). A shared fence does submit; we do not create one. Folding Signal into Execute removes no Vulkan submit.
- On RADV, vkd3d_driver_implicitly_syncs_host_readback is true, so the full ALL_COMMANDS barrier command buffer is not inserted. A binary serializing semaphore is waited and signaled at ALL_COMMANDS between executes instead (created only when that barrier buffer is absent).
- NOCX_SUBMIT_GROUPS=0 already removed 16 executes a frame and the inside-submission gap fell 0.75 ms, not ~4 ms. The 6.5 ms "sent and not begun" did not follow the submit count. Another vkd3d submit-merging patch would repeat that result. Not built. mingw and meson are not installed, and sudo needs a password.

## v0.0.5 ship check (2026-12-12 00:15)
- Launcher on X11: Home shows RX 9070 XT, Series X, Requirements met, Prepare and PLAY. Version line was `v0.0.4-47-g65bc9f54` (git describe, before this tag).
- Prepare from the launcher: phase "Loading from cache", then "Ready 107589/107589" in 0:22, "Prepared. PLAY starts straight into the game now." Progress file ended `state=done compiled=0 loaded=2685`. A direct `NOCX_PRELOAD=exit` run did the same (queued 93838, made 107589, compiled 0, left at 22 s). Graphics pipelines whose blobs are already on disk are passed over (`unless_on_disk`); nothing was compiled because the cache is full.
- Tarball dist/nocx-v0.0.5-linux-x86_64.tar.gz sha256 97685c360e585299f5f5710d9663608a42572e5ca136b7d5af69bc2d5d967ce8, exe e0d215c73791cfd50d9afe6ae74bf689374d9b8e69761f988a017f020da8e968 (bin/ is gitignored).
- Jaxe since 12.10.2, downloaded to Downloads/.../Jaxe Latest Releases: 12.11.1 and 12.12.2 zips, plus source for 12.11.1, 12.11.2, 12.12.1, 12.12.2. 12.11.1 is the picture/perf release (Series X + FSR 4.1 native, async compute off on RX 9000 claimed +8%). 12.12.2 is launcher-only (icon lock, settings kept, non-English unzip).
- Jaxe's RX 9000 preset sets JAXE_ASYNC_COMPUTE=0, which makes the compute queue D3D12_COMMAND_LIST_TYPE_DIRECT (queues.rs hw_compute). Ours is already that (queues.rs COMPUTE_TYPE = DIRECT). Their +8% is against a real compute queue, which we do not use. NOCX_ONE_QUEUE is a further step and was a small loss.
- Published: https://github.com/wtalal7025/dragon/releases/tag/v0.0.5 (repo moved from nocx.git; the push followed the redirect). Tag v0.0.5 is 03b63ec. Tarball sha256 97685c360e585299f5f5710d9663608a42572e5ca136b7d5af69bc2d5d967ce8.
- Larp since 1.2.3: 1.2.4 (rename, full cache), 1.2.5 NVIDIA-only, 1.3.0 first stable AMD+Linux since 1.2.1 with scoped cache, 1.3.1 translator fixes (NVIDIA black objects, 32-lane tiled shadows, residency on cards under 10 GB). AMD note in 1.3.1: black roads and blocky shadows not fixed.
