# nocx

An Xbox Series compatibility layer for Windows games, tuned for AMD Radeon cards
(RX 6000 and newer) on Linux.

No game files are included. You need your own copy of the game.

---

## Pick your settings by graphics card

**This is the part that matters.** The launcher's Graphics tab has a preset for
your card's video memory (VRAM). Pick the tier that matches your card, and the
launcher sets everything else for you.

| Your card's VRAM | Preset to pick | Textures | Output | Frame generation |
|---|---|---|---|---|
| **16 GB or more** (RX 9070 XT, RX 7900 XTX) | `16 GB or more` | Full | 1440p | Off |
| **10–12 GB** (RX 6700 XT, RX 7600 XT, RX 9060 XT) | `10-12 GB card` | 1 level down | 1440p | Off |
| **8 GB** (RX 6600, RX 7600, RX 5700 XT) | `8 GB card` | 2 levels down | 1440p | Off |

### What was actually measured, and what was not

Only the **16 GB** preset was measured on real hardware (an RX 9070 XT). The
other two are **calculated, not tested** — they follow from the texture rule
(each level down takes roughly three quarters off the nearest textures' memory)
applied to the 16 GB numbers. If you run them on an 8 GB or 10–12 GB card, your
numbers will not match the table below, and we would like to hear what you get.

### Measured frame rate — 16 GB card only

Test machine: RX 9070 XT (16 GB), 12 logical cores, 12.7 GB VRAM in use.

| Chain | Floor | Typical | Peak |
|---|---|---|---|
| 1440p output, 0.6667 scale, frame generation **off** | 38 | 40–46 | 50 |
| 1440p output, 0.6667 scale, frame generation **on** (XeSS 2x) | 25 | 29–30 | 36 |
| 4K output, 0.5 scale, frame generation **on** (XeSS 2x) | 24 | 29–33 | 33 |

**Frame generation is off in every preset on purpose.** At 1440p output it is a
net loss: it made the floor worse (25 vs 38 fps). It only pays off at 4K output,
where the real frame is expensive. If you switch the output back to 4K, turn
frame generation on.

**Do not expect a 35+ fps floor.** The best floor ever measured on this card is
38 fps, with frame generation off. Videos showing "smooth 35+ fps" are showing
the peak, not the floor.

### About the resolution warning

When you press Play, the terminal prints a warning that `NOCX_RESOLUTION` is set
and that Series X builds "can assert on lower resolutions". That warning is
expected — every preset sets it.

It was tested: a 3 min 26 s in-world run at 1440p output replaced 87 shaders and
produced no assert, panic or abort. The setting is kept because it is measured
to help (floor 24 → 25 fps, peak 33 → 36).

What it does **not** do is shrink the back buffer, which stays at 3840x2160. So
it buys less than the name suggests, and the remaining frame cost is that 4K
present.

### Help us measure the untested presets

Only the 16 GB preset has real numbers. If you own an **8 GB** or **10–12 GB**
card, a measurement is the most useful thing you can send. We need the whole
chain, not one number:

| Field | Example |
|---|---|
| Card and VRAM | RX 7600, 8 GB |
| Output resolution | 2560x1440 |
| Upscaler and scale | FSR, 0.6667 |
| Frame generation | off |
| VRAM in use | read from the F3 panel |
| Floor / typical / peak fps | say which is which |
| Sample count | 16 samples, heavy scene |

Open an issue with those numbers. Even a short run helps, and a measurement
that contradicts our table is just as welcome as one that confirms it.

---

## What you need before playing

The launcher's **Pre-Requirements** tab checks all six of these, shows you
exactly what it is going to install, and keeps the Play button locked until
everything passes.

| Requirement | Why | Debian / Ubuntu / PikaOS package |
|---|---|---|
| `umu-run` | Runs the game under Proton | `umu-launcher` |
| `winetricks` | Installs the native DLL below | `winetricks` |
| Vulkan driver | The graphics backend | `mesa-vulkan-drivers` |
| Vulkan tools | Lets the check read your GPU | `mesa-vulkan-drivers` |
| **Proton Experimental** | The only Proton this build was tested with | install from Steam |
| Native `d3dcompiler_47.dll` | Without it, ray tracing stays off | installed by `linux/setup.sh` |

Other distributions map to the same packages under different names:

- **Fedora / RHEL:** `umu-launcher`, `winetricks`, `mesa-vulkan-drivers`, `vulkan-tools`
- **Arch / Manjaro:** `umu-launcher`, `winetricks`, `vulkan-radeon`, `vulkan-tools`
- **openSUSE:** `umu-launcher`, `winetricks`, `Mesa-vulkan-drivers`, `vulkan-tools`

### Proton Experimental, specifically

This build was tested **only** with Proton Experimental. Other Proton versions
start the game, but nothing was measured on them, so we cannot promise they work.

To install it: Steam → Settings → Compatibility → tick **Enable Steam Play for
all titles**. Then Library → **Proton Experimental** → Install. Restart Steam.

### The `d3dcompiler_47.dll` trap

Wine ships its own `d3dcompiler_47.dll`, and it is a 2013 build. If you leave it
in place, ray tracing silently stays disabled. `linux/setup.sh` replaces it with
Microsoft's native version through winetricks. The Pre-Requirements tab detects
the old one and tells you to run setup.

---

## Running it

There are two ways in: the graphical launcher, or the scripts directly.

### With the launcher (recommended)

1. Open the launcher. See `launcher/README.md` for how to install it.
2. **System tab** → point it at your game folder. The launcher checks the folder
   really contains the game and remembers it.
3. **Pre-Requirements tab** → press **Check**, then **Install missing** if
   anything is red. Read the review panel — it lists what will be installed
   before anything runs.
4. **Graphics tab** → pick the preset for your card's VRAM.
5. Press **Play**.

### Without the launcher

```bash
bash linux/setup.sh                                              # once
bash linux/run.sh --no-tail "/path/to/your/game/game_scarlett_master.exe"
```

The launcher only writes `~/.config/nocx/linux.env`, so everything it does can
be done by hand in that file.

The first start compiles shaders once and shows a progress bar. Later starts use
the cache and are much faster.

### Skipping the intro

The layer skips the opening Bink movies automatically when `NOCX_SKIP_INTRO=1`
is set, which the launcher does for you. The intro still plays on a first launch
with no save file, because the title decides that itself.

### In-game keys

| Key | Does |
|---|---|
| `F10` | Open the in-game menu (also releases mouse capture) |
| `F3` | Toggle the performance panel |
| `Shift`+`2` | Copy the current frame to the clipboard |
| `Alt`+`M` | Release mouse capture without opening the menu |

---

## Files

| Path | What it is |
|---|---|
| `apps/nocx/` | The layer's entry point |
| `crates/nocx-gpu/` | Graphics: upscalers, shader replacement, ray tracing |
| `crates/nocx-hle/` | High-level emulation: audio, input, storage, movies |
| `launcher/` | The graphical launcher (Python, GTK 4 + libadwaita) |
| `linux/run.sh` | Starts the game |
| `linux/setup.sh` | Prepares the Proton prefix and the native DLL |
| `linux/build.sh` | Builds the layer |
| `bin/` | XeSS, FSR and shader payloads — **in the release archive only, not in git** |

### Settings live in one file

Everything the launcher changes is written to `~/.config/nocx/linux.env`. It is
a plain `KEY=value` file, so you can edit it by hand. Lines starting with `#`
explain what each block does.

---

## Building from source

```bash
bash linux/build.sh          # release build
bash linux/build.sh --diag   # with diagnostics
```

Requirements: Rust 1.98.1 with the `x86_64-pc-windows-msvc` target, and the
usual `cargo-xwin` toolchain. `linux/build.sh --check-deps` verifies the tools
first, and `--install-toolchain` installs what is missing.

The build produces a Windows `.exe` on Linux. The release archive also carries
`bin/`, which the build does not create — those are the third-party payloads.

---

## Credits

Nocx exists because of the work of the projects and people it was built on:

- **CNF**
- **Larp**
- **Jaxe**
- **SousaTrashBin**
- **iceboerg00**

Thank you. The intro skip, the shader replacement set and the AMD-specific
tuning in this tree come from that work.

---

## Licence

Licensed under the GNU General Public License v3.0 or later (see `LICENSE`).
Bundled third-party parts keep their own licences: Intel XeSS, AMD FidelityFX,
OptiScaler, and the mod menu.
