<div align="center">

<img src="docs/assets/dragon-logo.png" alt="Dragon" width="800">

<a href="https://github.com/wtalal7025/nocx/releases/latest">
  <img src="docs/assets/nocx-download.png" alt="Download the latest release" width="420">
</a>

[Install](#install) · [What you get](#what-you-get) · [Keys](#keys) · [Settings](#settings) ·
[When something goes wrong](#when-something-goes-wrong) · [Report a bug](https://github.com/wtalal7025/nocx/issues/new)

[![build](https://github.com/wtalal7025/nocx/actions/workflows/build.yml/badge.svg?branch=main)](https://github.com/wtalal7025/nocx/actions/workflows/build.yml)
[![Latest release](https://img.shields.io/github/v/release/wtalal7025/nocx?label=release&color=4A90D9)](https://github.com/wtalal7025/nocx/releases/latest)
[![AMD RDNA 2, 3 and 4](https://img.shields.io/badge/AMD-RDNA%202%20%7C%203%20%7C%204-ED1C24?logo=amd&logoColor=white)](#what-you-need)
[![Proton](https://img.shields.io/badge/Proton-Experimental-1A9FFF?logo=steam&logoColor=white)](#what-you-need)
[![Rust 1.98.1](https://img.shields.io/badge/Rust-1.98.1-CE422B?logo=rust&logoColor=white)](rust-toolchain.toml)
[![Licence](https://img.shields.io/github/license/wtalal7025/nocx)](LICENSE)

</div>

## Status

Playable, and not finished. On the machine it is measured on, an RX 9070 XT at
1440p with FSR 4, frame generation off, it runs at **38 fps floor / 40–46 typical**
in the world. An RX 6900 XT (RDNA 2) is expected to be slower; nobody has sent
numbers for one yet.

There are no game files here. You need your own copy of the game, made from a
copy you obtained lawfully; this project does not help you get one.

Controllers do not work. No `SDL3.dll` is shipped, so it is keyboard and mouse
for now.

## About

nocx runs an Xbox Series game on Linux with an AMD Radeon card. It sits between
the game and the system: graphics go through our own D3D12 path on Vulkan, the
audio, input, storage and movie layers are replaced, and AMD-specific tuning is
applied on top. The launcher is the window you set it up from.

## What you need

| | |
|---|---|
| Graphics card | AMD RDNA 2, 3 or 4 (RX 6000, RX 7000, RX 9000). Measured on an RX 9070 XT with 16 GB. NVIDIA and Intel are not supported. |
| RAM | 16 GB is what it was measured with. |
| Disk | About 20 GB on top of the game, for the shader and pipeline caches. |
| Linux | Any recent distribution. Tested on PikaOS with kernel 7.3.5. |
| Steam with Proton | Proton Experimental, installed through Steam. Nothing else was measured. |
| The game | Your own copy, in a folder on your disk. |

## Install

Download `nocx-v0.0.4-linux-x86_64.tar.gz` and `SHA256SUMS` from the button at
the top, put both in the same folder, then:

```sh
tar -xzf nocx-v0.0.4-linux-x86_64.tar.gz
cd nocx-v0.0.4
./launcher/nocx-launcher
```

The launcher opens. Fill in the tabs from left to right: pick your game folder,
press **Check** on Pre-Requirements, pick a graphics preset, press **Play**. The
first start compiles shaders and shows a progress bar; later starts use the
cache.

> [!NOTE]
> Pre-Requirements wants `umu-run`, `winetricks`, a Vulkan driver and Proton
> Experimental. The tab lists what is missing and installs it for you.
>
> One trap worth knowing: Wine ships a 2013 `d3dcompiler_47.dll` that keeps ray
> tracing switched off without saying so. Setup replaces it with Microsoft's.

### Without the launcher

```sh
bash linux/setup.sh                                              # once
bash linux/run.sh --no-tail "/path/to/game/game_scarlett_master.exe"
```

The launcher only writes `~/.config/nocx/linux.env`, so everything it does can
be done by hand in that file.

## What you get

Measured on an RX 9070 XT, 16 GB, 12 cores, at 1440p output:

| Setup | Floor | Typical | Peak |
|---|---|---|---|
| FSR 0.667, frame generation off | 38 | 40–46 | 50 |
| FSR 0.667, frame generation on | 25 | 29–30 | 36 |
| 4K, FSR 0.5, frame generation on | 24 | 29–33 | 33 |

Frame generation is off in every preset on purpose. At 1440p it makes the floor
worse, 25 against 38. It only pays off at 4K, where the real frame is expensive.

The 8 GB and 10–12 GB presets are calculated from the 16 GB numbers, not
measured. If you run one, [open an issue](https://github.com/wtalal7025/nocx/issues/new)
with what you get, including a number that contradicts this table.

## Keys

| Key | Does |
|---|---|
| `F10` | In-game menu, also frees the mouse |
| `F3` | Performance panel |
| `Shift`+`2` | Copy the current frame to the clipboard |
| `F11` | Lock / unlock the mouse |
| `[` `]` | Mouse sensitivity down / up |

Keyboard and mouse is on by default, and the game draws key caps instead of
Xbox icons. Rebind anything in `F10` → Controls and the prompts follow.

## Settings

Everything the launcher does ends up in `~/.config/nocx/linux.env`, one
`KEY=value` per line. The ones you are most likely to touch:

| Setting | What it does |
|---|---|
| `NOCX_UPSCALER_SCALE=0.6667` | Render size as a fraction of the output: `1.0`, `0.6667`, `0.5`, `0.333` |
| `NOCX_XESS_FG=2` | XeSS frame generation, `2` to `4`; anything else is off |
| `NOCX_ANTILAG2=1` | AMD Anti-Lag 2. Needs frame generation off |
| `NOCX_SKIP_INTRO=1` | Skip the intro movie |
| `NOCX_PERF_OVERLAY=1` | Show the performance panel |
| `NOCX_PRELOAD_THREADS=6` | Cores used to compile shaders ahead of the game |

The launcher's Graphics tab writes these for you.

## When something goes wrong

The log of the last run is `~/.local/share/nocx/play.log`. Attach it to an
[issue](https://github.com/wtalal7025/nocx/issues/new).

| What you see | What to do |
|---|---|
| `No module named gi` | Install Python 3.10+ with GTK 4: `sudo apt install python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1` |
| `Namespace Vte not available` | Optional library, safe to ignore: the launcher starts without it and shows install commands to run in your own terminal. To get the in-launcher terminal: `gir1.2-vte-3.91` (Debian/Ubuntu), `vte291-gtk4` (Fedora — not `vte291`, which is the GTK 3 build), `vte4` (Arch), `typelib-1_0-Vte-3_91` (openSUSE) |
| Ray tracing silently off | Wine's old `d3dcompiler_47.dll` is still in place. Run `bash linux/setup.sh` |
| Button prompts show the wrong device | `F10` → Controls → Button prompts: `auto` follows the device you use last, `keyboard`, `controller`, or `off` for no icons (next start) |
| Frame rate far below the table | Frame generation is on at 1440p. Turn it off |
| Game asserts or aborts at start | Output below 1440p. Set it back in the Graphics tab |
| Screen freezes or the desktop restarts mid-game (AMD) | Check `journalctl -k -b -1 \| grep amdgpu` for `ring ... timeout` and attach it with `play.log`. For a `ring comp_...` timeout, try `VKD3D_CONFIG=pipeline_library_app_cache,memory_allocator_skip_clear` in `~/.config/nocx/linux.env` (opt-in: an [AMD workaround from larp](https://git.larpcity.xyz/larpcity/larp), not a default) |
| Controller not detected | Expected. Keyboard and mouse only for now |

## Building

```sh
bash linux/build.sh          # release
bash linux/build.sh --diag   # with diagnostics
```

Needs Rust 1.98.1 with the `x86_64-pc-windows-msvc` target and cargo-xwin.
`linux/build.sh --check-deps` tells you what is missing.

`bin/` holds the XeSS, FSR and shader payloads. It is in the release archive
only, not in git, and the build does not create it.

To build the archive users download:

```sh
bash linux/build.sh
cp target/x86_64-pc-windows-msvc/release/nocx.exe bin/nocx.exe
bash linux/package.sh --version 0.0.4
```

That writes `dist/nocx-v0.0.4-linux-x86_64.tar.gz` and `dist/SHA256SUMS`. It
refuses to pack a binary older than its source or a shader payload that
disagrees with the build.

You do not need any of this to play. Download the release above.

## Credits

Built on work by CNF, Larp, Jaxe, SousaTrashBin and iceboerg00. The intro skip,
the shader replacement set and the AMD tuning in this tree come from them.

## Licence

GPL-3.0-or-later. See [LICENSE](LICENSE).

Third-party parts keep their own licences: Intel XeSS, AMD FidelityFX,
OptiScaler.
