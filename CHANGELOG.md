# Changelog

All notable changes to Dragon are recorded here. Dragon was previously known
as Nocx. The program file is still `nocx.exe`. Numbers in this file were
measured on real hardware unless the line says otherwise. A number from one
card is that card, not a promise for every PC.

## Unreleased

### New

- **A Progress page in the launcher, under Saves.** The 35 lines of the
  game's 100% checklist and their total as tiles, with the 54 achievements
  under them. Both are read from the story saves, so progress made before
  this version counts and the game does not have to be running. The saves are
  only read, never written.

## v0.0.6 — 2026-12-12

The download matches the name. The game layer is the same program as v0.0.5.

### New

- The launcher sidebar, the desktop name, and this page say Dragon.
- About says Dragon was previously known as Nocx, and names Archie, awoofer,
  Copper, piner, sil3nt, and withdrawals for support and feedback.
- On a current Linux, `nocx.exe` can be opened directly once the launcher
  has set the game folder.

## v0.0.5 — 2026-12-11

A new first screen, no compile bar during play, and the CPU and GPU work
since v0.0.4. All numbers below were measured on one RX 9070 XT (RDNA 4);
RDNA 2 and 3 were not tested.

### New

- **The nocx first screen.** From the first frame until the game shows a
  picture of its own, the screen is black with the nocx logo, in place of
  the game's grey-blue account-picker screen. The game's "Account picker /
  Player" prompts are moved from the bottom right to just under the logo.
  `NOCX_SPLASH=0` brings back the game's own screen. Only on the SDR swap
  chain; with HDR10 the game's screen shows as before.
- **The pipeline bar is under the logo.** While nocx holds the game at its
  first screen to load the pipelines of earlier runs, the progress bar
  stands under the logo instead of across the top of the picture.
- **No compile bar during play.** Pipelines the game first uses in play are
  still compiled, in the background, but the bar no longer appears over the
  game. `NOCX_PIPELINE_BAR=1` brings it back. The bar's ends are round.
- **Button prompts follow the device you use.** `NOCX_PROMPTS` (and the
  launcher's and the F10 menu's Button prompts) take `auto`, `keyboard`,
  `controller` or `off`. With `auto` and mouse and keyboard on, prompts show
  key caps while you use keyboard and mouse and the controller's buttons
  from the moment you press one on a pad (PlayStation pictures for a
  DualShock 4 or DualSense). A prompt already on screen keeps its picture
  until the game draws it again. `off` shows no button pictures. The old
  value `xbox` reads as `controller`.
- **Key caps in the game's own lettering.** Labels are drawn with the
  game's art-deco face (single keys in its bold cut, words such as SHIFT in
  its condensed cut, all capitals as the game sets its prompts), taken from
  the game's font library as it loads. Before, they asked the host for
  Segoe UI, which Proton prefixes lack, so Wine drew them in a serif face.
  The arrows and the Enter and Backspace signs are drawn by Dragon.
- **Dragon.** The build is now called Dragon: the first screen's logo, the
  window title, the overlay and the launcher. Settings (`NOCX_*`), folders
  and `nocx.exe` keep their names, so existing setups keep working.

### Fixed

- **Root constant buffers without a host copy read zeros.** Before, their
  parameter was left unset, which after a root signature change reads at
  address 0. A GPU page fault at address 0 was seen once in 13 minutes of
  play (a ring reset here; on a kernel without per-ring reset, a full GPU
  reset that restarts the desktop). This path is one way to that fault; it
  is not yet shown to be the one.

- **Negative ray minimum distances.** A ray-query site whose
  minimum distance is a register could be handed a negative value, which
  the driver may not take. The minimum is now clamped at zero when it can
  be negative (larp `67f33f4`).
- **Waits on the card no longer hang forever when the device is lost.**
  The long waits for read-backs, card copies and submissions now check for
  a removed device every second and stop the run with that reason, and
  warn every minute while they wait on a device still present (as larp
  does).

### Performance

- **Sends folded into graphics submissions** (`NOCX_FOLD_SENDS`, on; `0`
  turns it off). Standing scene, 4 sets: median 41.9 → 43.0 fps, 1% lows
  28.2 → 30.8 fps, frames under 30 fps 1.60% → 0.78%.
- Geometry tiles are mapped behind the copies sent
  (`NOCX_TILES_AFTER_COPIES`, on), the Jaxe 12.10.1 translator changes, a
  larger indirect budget, and more pipeline workers while the game is held.
  None of these separated from run-to-run noise (1–2 fps) on their own.
- Opt-in, off by default: `NOCX_COPY_DIRECT`, `NOCX_COMPUTE_CPU_WAITS`,
  `NOCX_REBAR_BUFOBJ`, `NOCX_REBAR_TAKEN`. None measured faster here.
- On the moving Vice City route (70% save, settings as shipped): median
  34.0 fps, 1% lows 19.8 fps. v0.0.4 was not measured on this route, so
  there is no before/after for it.

### Tools

- `NOCX_INPUT_RECORD` records the pad, and input scripts take `w<seconds>`
  times counted from the world loading, so a route replays the same way.
  `tools/routes/vc70-95.script`, `perf_harness --world`, and
  `NOCX_PERF_BEFORE_RUN` to restore a save before each run.
- `perf_harness` reports 1% and 0.1% lows from per-window frame-time
  histograms.

### Credits

The first screen follows PengVIn's (logo on black, the game's prompts moved
under it); nocx's is its own code. Ports and ideas from Jaxe (12.10.1
translator), MiniXS (tiles behind copies), VictoryArch VA-1.1.4 (pipeline
preload) and freaky-larp 2.1.0 (ReBAR copies, opt-in). The controller
pictures beside key caps follow PengVIn's RICO layout (icon classes in an
ActionScript block); the ray minimum clamp and the bounded waits come from
larp. All three are GPL-3, like nocx.

## v0.0.4 — 2026-12-08

The release that fixes what stopped the first tester. `nocx.exe` is rebuilt
from this tree, so the layer is not byte-identical to v0.0.3.

Users should download this build. Nothing in the fixes below requires anyone
to build from source.

### Fixed

- **The launcher could not find an install that follows our own README.**
  `README.md` says `tar -xzf ...` then `cd nocx-v0.0.3`, which produces
  `nocx-v0.0.3/linux/run.sh`. `systeminfo.py` only ever checked
  `<dir>/linux/run.sh`, one directory level too high, so every candidate
  missed and `install.ok` was false — which is what greyed out Play. The
  Pre-Requirements page read all-green at the same time, because it reports
  only `prereqs.blocking()` while Play needs `install.ok and prereqs_ready`.
  That contradiction is exactly his screenshot.

  Discovery now checks the launcher's own folder first — the README extracts
  to any directory, so no fixed candidate list can cover it — then one level
  down, then `NOCX_HOME`, then the candidates. Only one level is searched,
  deliberately: deeper guessing would accept an unrelated folder that happens
  to contain a `linux` directory.

  Verified on the packaged v0.0.4 archive, unpacked to a temporary directory
  and run with the README's own commands: `install.ok = True`,
  `PLAY ENABLED = True`.

- **`NOCX_HOME` was never expanded.** `linux.env` sets
  `NOCX_HOME="$HOME/.local/share/nocx"` literally, and `find_install()` used
  the raw string, so it resolved to a directory named `$HOME` that does not
  exist. `saved_game_exe()` already expanded it; `_env_home()` now applies the
  same expansion.

- **The Pre-Requirements page no longer claims Play is enabled when it is
  not.** With every package present but the install missing, it now prints
  what is actually blocking instead of "All requirements are met. Play is
  enabled."

- **`run.sh` handed users the stale dev shader set instead of the release
  payload.** It checked `target/shader-replace` first and fell back to
  `bin/shader-replace` only when `target/` was absent. A checkout has both,
  and `target/` holds whatever the last local build produced, so the release
  payload was silently ignored: his log showed `usable=86` from `target/`
  while `bin/` ships 87. The release tarball has no `target/` at all, so the
  shipped package was already correct and only the selection logic was wrong.

  `bin/shader-replace` now wins whenever it exists, because that is what the
  tarball is built from and what the published `SHA256SUMS` cover. When both
  directories are present the run logs which was chosen and how many shaders
  each holds. `NOCX_SHADER_REPLACE` from `linux.env` still overrides both.

  Verified by running the block verbatim against four layouts: both present
  selects `bin/` with 87 and warns that 86 is shadowed; release-only selects
  `bin/`; dev-only falls back to `target/`; an explicit override wins.

- **Anyone building from source never got the face fix, in any version.**
  `bin/shader-replace/0aa7934094794dbf.compute.dxil` is the AMD 1.2.3 mouth
  coherency barrier that fixes the torn-face glitch. It has no `.hlsl` in
  `shaders/replace/`, so no build can produce it, and it was gitignored along
  with the rest of `bin/`. A clone therefore ran 86 shaders from `target/` and
  the face tore — the tester hit this on both v0.0.3 and v0.0.4, and his two
  v0.0.4 logs show it directly:

  ```
  folder=...nocx\target\shader-replace
  usable=86
  ```

  That file is now tracked in git (4.8 KB, sha256
  `ee22288faafb63950e59a6386ece66719fa1995cbd631f997db21ac5404f8b44`,
  byte-identical to the one in the published v0.0.4 tarball) and the rest of
  `bin/` stays ignored. `run.sh` copies it into `target/shader-replace/` when
  a source build lacks it, so a from-source run gets all 87.

  Folder selection now compares shader counts instead of testing for the
  directory: with one file tracked, a fresh clone has a `bin/shader-replace/`
  that exists but holds a single shader, and choosing it on existence alone
  would have run `usable=1`. If the shader is missing everywhere, the run says
  so in plain words instead of starting with a tearing face.

  Verified from a real `git clone` of this tree with `target/` populated to 86:
  `usable=87`, face shader injected, `target/` chosen over the 1-file `bin/`.
  With the shader removed from both, the run reports the missing file. The
  release unpack still selects `bin/` with 87.

### Added

- **"Keyboard button hints" switch.** `NOCX_PROMPTS` was already read by the
  layer at startup and had no control anywhere, so the only way to change it
  was a hand edit to `linux.env` — which the launcher then overwrote on the
  next Play. The switch writes `auto` (keycaps when mouse and keyboard is on)
  or `xbox` (the title's own button icons). The layer has no "draw nothing"
  mode, so `xbox` is what turning the hints off means.

  Verified against the real module: on writes `auto`, off writes `xbox`, and
  the key is in `OWNED_ENV` so a hand edit survives.

- **"Saves" tab with a starter save.** A new install has no save, so the game
  starts from the beginning. The tab installs a ready-made save — 3 slots plus
  the title's own settings — with one click. Any save already there is moved to
  a timestamped `save-backup-YYYYmmdd-HHMMSS` folder first, never deleted, and
  replacing an existing save asks for confirmation. A pack holding no
  `SARC…~` or `Player~` folder is refused before anything is written.

  The title id is read from the game's own `MicrosoftGame.config`, so a pack
  can be installed before the game has ever run; `install.title_id` only
  existed once the layer had written `settings.ini`.

  Verified against the real pack in a throwaway data directory: 3 slots land
  at the console's save-container path with bytes identical to the pack,
  `storage/` is installed, a second install moves the first save into a
  timestamped backup and the old files survive, and a zip with no slot
  folders writes nothing. Also verified from an unpacked release tarball.

- **"Open log folder" in the launcher.** `play.log` and `launcher.log` both
  land in `~/.local/share/nocx/`, and people were hunting for that folder by
  hand to send logs back. The button sits in the Files group, shows the path,
  creates the folder if nothing has run yet, and falls back to `xdg-open`
  when the desktop has no portal handler. A failure is reported in the status
  line; it never raises.

  Verified against the real module with a stub window: creates the folder,
  uses `Gtk.show_uri` with a `file://` URI on `DATA_DIR`, falls back to
  `xdg-open` when `show_uri` fails, reports an error when both fail, and
  works when the folder already exists.

- **`linux/package.sh`.** v0.0.1 to v0.0.3 were packed by hand and nothing
  recorded how, so the layout could not be reproduced or checked. The script
  is the layout, and it refuses to pack a binary older than its source or a
  shader payload that disagrees with the build. It also refuses to stage
  `target/` or `crates/`, which is what made `run.sh` pick a stale set.

  The version must be named explicitly: the workspace version in `Cargo.toml`
  still reads `0.0.1` while v0.0.3 shipped, so it is not a usable default.

  The unpacked directory is `nocx-v<version>` and the archive file keeps the
  `-linux-x86_64` suffix, because the README tells users to
  `cd nocx-v<version>`. An earlier draft named the directory after the archive
  and would have broken every one of those instructions.

- **`linux/check-shaders.sh`, and a CI step that runs it.** The shader
  directories could drift apart with nothing noticing, which is how this
  defect survived. It fails when a `.hlsl` source has no compiled output or
  the reverse, when `target/` holds a shader the payload lacks, when the
  payload holds a file with no source and no allowlist entry, or when a file
  present in both differs in content.

  It deliberately does not require every shipped shader to be rebuildable.
  `bin/shader-replace/0aa7934094794dbf.compute.dxil` is a gathered binary
  with no `.hlsl` in `shaders/replace/` — the AMD 1.2.3 mouth coherency
  barrier that fixes the torn-face glitch — so it is allowlisted with that
  provenance.

  It compares only the directories that exist: `bin/` is gitignored and never
  reaches a clean checkout, so a first version that required it failed CI
  every time.

  Verified against the real tree (exit 0), a CI-like tree with no `bin/`
  (exit 0), a tarball layout with no `target/` (exit 0), and five divergence
  classes (each exit 1).

- **`~/.local/share/nocx/launcher.log`.** The launcher wrote no log at all, so
  the only record of why Play was disabled was the bottom-left status label —
  and his screenshot was cropped just above it. The new `diag.py` records
  every path discovery tried and which won, each `install.missing` entry
  verbatim, every requirement check with its verdict, and the final
  `install.ok` / `prereqs_ready` values with the gate decision and the reason
  it was blocked.

  Nothing in `diag.py` raises: a launcher that cannot write its log still
  starts the game, and says so once on stderr.

### Changed

- **Source comments no longer name the upstream projects.** The tree is
  `nocx` throughout; the old names in comments pointed at crates and paths
  that no longer exist (`crates/jaxe-gpu` is `crates/nocx-gpu`), so they were
  broken references as well as noise. `grep -rniE '\bjaxe\b|\blarp\b' crates/ apps/`
  now returns zero, which is the rule `CONTRIBUTING.md` already set.

  The credits line in `README.md` stays, and every third-party copyright
  notice (AMD, Valve, NVIDIA) is untouched. The project is GPL-3.0, which
  requires keeping both.

- **`.gitignore` covers `.temp/`.** Scratch probes were showing as untracked
  on every `git status`.

## v0.0.3 — 2026-12-08

Launcher only. `nocx.exe` is byte-identical to v0.0.2
(`91d1e9f219e3f6b757c2f3caa10b3ea087dcca058a09bd9cad76e9888bea74f8`), so
nothing about the game layer changed and there is no reason to redownload the
payloads for the layer itself.

### Fixed

- **The idle text in the launcher's Output box was scrambled.** Before
  anything had run, the hint was written into the terminal widget, which
  places text on its own grid. In a real window its row width and its drawn
  width disagreed, so lines came out split mid-word and starting at different
  columns. Measured in a screenshot at 8.75 px per column, one line began at
  column 21 and its tail reappeared at column 0 on a lower row, which is why
  it read as `this machi` / `ne needs.`.

  The hint is static text and never needed a terminal. It is now a wrapping
  label over the terminal, hidden as soon as any real output is written. The
  check results and the command output still go to the terminal, and those
  lines are shortened to the live column count so they are never clipped.
  Measured at 900x1000 and 640x900: longest line 61 and 56 of 61 and 56
  columns, none clipped.

- **Two layout faults in that same box, found while measuring the fix.** The
  blank lines between the hint's paragraphs made it 462 px tall inside a
  260 px box, so its lower half was cut off; and the overlay stretched the
  label to 409 px because it was vertically set to fill. The hint is now
  three lines and top-aligned, and measures 54 px.

### Changed

- **`.gitignore` covers Python bytecode caches.** Running the launcher wrote
  `__pycache__/` beside its sources, which showed as an untracked directory
  on every `git status`. Nothing under it had ever been committed.

## v0.0.2 — 2026-12-08

Replaces v0.0.1, which shipped a binary built hours before the key cap code was
written. If you downloaded v0.0.1, use this one.

### Added

- **Skip the intro movie switch** in the launcher, beside the performance
  overlay. `NOCX_SKIP_INTRO` was in the binary but had no control and was not
  in `OWNED_ENV`, so a hand edit to `linux.env` was overwritten on the next
  Play. The launcher now owns the key and writes it.
- **`linux/check-fresh.sh`** refuses to let a stale binary be packed: it fails
  when any source file the binary is built from is newer than the binary.
  Where the tree is a git work tree with a recorded build commit, it compares
  content instead of mtimes, so a fresh checkout does not look stale.
  `linux/build.sh` now records the commit it built from.
- **A `release-check` CI job** that rebuilds from a tag, runs the host-side
  tests, and fails if the binary is not reproducible from the tagged source.

### Changed

- **Key caps read as keys.** A cap is now drawn as a pale grey key cap with a
  dark outline, at a corner radius of 10% of its width (it was 18.6%, which read
  as a pill), and its label is sized by one optical rule: a capital letter is
  drawn at 52% of the cap's height whatever the word is. Before, three separate
  limits applied, so a lone letter and a five-letter word sat at visibly
  different sizes. A white cap with no outline had no edge against a bright
  scene; the stroke is now written as a real line style on the shape.
- **`linux/setup.sh` names the packages for your distribution** when a
  requirement is missing. It used to suggest `nix develop`, which is a
  developer path a player does not have.

### Fixed

- **The documented launcher install did not work.** Installing only the
  `nocx-launcher` script left it unable to import `nocx_launcher` from beside
  itself: `ModuleNotFoundError: No module named 'nocx_launcher'`. The install
  steps now place the script and its package together and link it into
  `~/.local/bin`, and say why. Verified by running the installed launcher.
- **The README had no install instructions.** It explained settings but never
  said where to download, how to check the checksum, how to unpack, or what to
  do when something fails. An **Install in five steps** section now leads the
  file, with the `sha256sum -c` check, per-distribution launcher dependencies,
  and troubleshooting tables for the launcher, the requirements and the game.
- **`nocx-game` did not compile on Linux.** `prompts/playstation.rs` logged
  through `tracing`, which is a Windows-only dependency of that crate. The call
  is now gated to Windows, so the crate's tests run on the host.

## v0.0.1 — 2026-12-08

First public release.

### Added

- **Graphical launcher** with four tabs: Graphics, System, Pre-Requirements,
  About. Written for people who do not want to edit config files.
- **Pre-Requirements tab.** Six checks: `umu-run`, `winetricks`, Vulkan driver,
  Vulkan tools, Proton Experimental, and native `d3dcompiler_47.dll`. It shows
  a review panel listing exactly what will be installed, runs the install in an
  embedded terminal, and keeps Play locked until every check passes.
- **Game folder picker** with validation. The launcher confirms the folder
  really holds the game before accepting it, and remembers the choice. Replaces
  silent auto-detection, which guessed wrong on non-standard layouts.
- **VRAM presets** for 8 GB, 10–12 GB and 16 GB+ cards, plus an Advanced
  expander for the quality keys that have not been measured.
- **Intro skip.** The opening Bink movies are skipped when `NOCX_SKIP_INTRO=1`.
  This is a port of Larp's movie skipper, wired as the outermost resolver so
  exports resolved by title DLLs are covered too.
- **Merged jaxe 12.08.1.** Three new crates (`nocx-abi`, `nocx-coop`,
  `nocx-coop-shell`), plus screenshot support, numbered overlay panels, an
  HDR10 colour cache, overflow-hardened byte views, and a termination-aware
  async submit.
- **`Shift`+`2`** copies the current frame to the clipboard.

### Performance — measured on an RX 9070 XT (16 GB)

Baseline before this release was 24.0 fps / 42.2 ms per frame.

| Chain | Floor | Typical | Peak |
|---|---|---|---|
| 1440p output, 0.6667 scale, frame generation off | 38 | 40–46 | 50 |
| 1440p output, 0.6667 scale, frame generation on (XeSS 2x) | 25 | 29–30 | 36 |
| 4K output, 0.5 scale, frame generation on (XeSS 2x) | 24 | 29–33 | 33 |

- `NOCX_PRELOAD_THREADS=6` alone took in-world frame rate from 24.0 to 30.6 fps.
  Blob names are content-addressed, so raising the worker count does **not**
  invalidate an existing cache.
- **Frame generation is a net loss at 1440p output.** It made the floor worse,
  25 fps against 38. It only pays off at 4K output, where the base frame is
  expensive. Every preset therefore defaults to frame generation off.
- **The 35+ fps floor is not reachable on this card.** 38 fps is the best floor
  measured. Earlier guidance that treated 35+ as achievable was wrong.

### Fixed

- **Double launcher window.** Starting the launcher a second time opened a
  second window, because D-Bus activation forwarding fired `activate` again.
  The launcher now presents the existing window instead.
- **Crushed Proton row.** A 66-character path in the row's suffix squeezed the
  title into vertical text. The title is now single-line and the path sits in
  the subtitle.
- **Terminal hint text wrapping** in the Pre-Requirements tab.
- **Launcher icons not refreshing** after a check ran.
- **Vte `spawn_async` callback** now uses the correct five-argument signature.

### Investigated and deliberately not shipped

- **Anti-Lag 2 toggle.** Anti-Lag 2 does load on Linux — `AmdExtD3DCreateInterface`
  returns a usable interface. But it is off by design whenever frame generation
  is running, and frame generation off is already the fast path. A switch that
  silently does nothing is worse than no switch, so it is not exposed.
- **FSR frame generation.** Pairing FSR 4 upscaling with FSR 3.1 frame
  generation produced ghosting and broken textures. Reverted; XeSS is the only
  frame generator offered.
- **`NOCX_RESOLUTION` for lowering the pixel workload.** It lowers the upscale
  target and the internal render size, but it does **not** shrink the back
  buffer, which stays pinned at 3840x2160. The launcher prints a warning that
  Series X builds allocate a fixed 64 MiB 4K backbuffer arena and *can* assert
  on lower resolutions. That risk was tested and did not appear — see the
  "Resolution setting" section below. It is kept in the presets.
- **Editing the game's own `settings.xml`.** The file accepts a 1440p value and
  keeps it, but the back buffer is still 3840x2160 on the next start. The Series
  X build reads its size before that file. Dead end.

### Resolution setting — tested, kept

`NOCX_RESOLUTION=2560x1440` is what every VRAM preset sets, and the launcher
prints a warning that Series X builds "can assert on lower resolutions". That
warning is a risk statement, not an observed failure, so it was tested rather
than acted on.

A 3 min 26 s in-world run with the presets' exact value:

| Check | Result |
|---|---|
| Output size reported to the title | 2560x1440 |
| Back buffer / swap chain | 3840x2160 (pinned, as expected) |
| Shaders replaced | 87 |
| Peak draws per frame | 8,278 (menu is ~13, so this is in-world) |
| Assert, panic, exception, abort | none |

So the setting is kept. What it does **not** do is shrink the back buffer, so it
buys less than the name suggests. The measured gain at 1440p output is a floor
of 24 → 25 fps and a peak of 33 → 36. Internal scale below 0.6667 gains nothing
further, because the floor is bound by the 4K present, not by shading cost.

### Known limits

- Only the 16 GB preset was measured. The 8 GB and 10–12 GB presets are
  calculated from the texture rule, not tested.
- Only Proton Experimental was tested. Other Proton versions start the game but
  were not measured.
- The remaining frame cost is the 4K present. It cannot be reduced from the
  configuration side.
- The first start after this build rebuilds the DirectStorage cache once,
  because the cache header magic changed from `jaxe dstorage` to `nocx dstorage`.
  Harmless, slightly slower first start.
