<div align="center">

<img src="docs/assets/dragon-logo.png" alt="Dragon" width="800">

<p align="center">
  <a href="https://github.com/wtalal7025/dragon/releases/latest">
    <img src="docs/assets/nocx-download.png" alt="Download the latest release" width="420">
  </a>
</p>

<p align="center">
  <a href="https://ko-fi.com/nocxz">
    <img src="https://ko-fi.com/img/githubbutton_sm.svg" alt="Support Dragon on Ko-fi" height="36">
  </a>
</p>

[Install](#install) · [This release](#this-release) · [What you get](#what-you-get) · [Keys](#keys) · [Settings](#settings) ·
[When something goes wrong](#when-something-goes-wrong) · [Report a bug](https://github.com/wtalal7025/dragon/issues/new)

[![build](https://github.com/wtalal7025/dragon/actions/workflows/build.yml/badge.svg?branch=main)](https://github.com/wtalal7025/dragon/actions/workflows/build.yml)
[![Latest release](https://img.shields.io/github/v/release/wtalal7025/dragon?label=release&color=4A90D9)](https://github.com/wtalal7025/dragon/releases/latest)
[![AMD RDNA 2, 3 and 4](https://img.shields.io/badge/AMD-RDNA%202%20%7C%203%20%7C%204-ED1C24?logo=amd&logoColor=white)](#what-you-need)
[![Proton](https://img.shields.io/badge/Proton-Experimental-1A9FFF?logo=steam&logoColor=white)](#what-you-need)
[![Rust 1.98.1](https://img.shields.io/badge/Rust-1.98.1-CE422B?logo=rust&logoColor=white)](rust-toolchain.toml)
[![Licence](https://img.shields.io/github/license/wtalal7025/dragon)](LICENSE)


</div>

## Status

Dragon runs an Xbox Series game on Linux with an AMD Radeon card. It was
previously known as Nocx. It is for RDNA 2, 3 and 4, and for cards with a
little video memory and cards with a lot. A fix matters on every one of
those, not only a higher frame rate on one PC.

One RX 9070 XT at 1440p, FSR 4, frame generation off, has been measured at a
**38 fps floor and 40–46 typical**. That is that card. It is not a promise
for a 6 GB card or a 24 GB card. An RX 6900 XT has not been measured yet.

There are no game files here. You need your own copy of the game, made from a
copy you obtained lawfully; this project does not help you get one.

Controllers work. Xbox and other XInput-style pads are read through XInput.
`SDL3.dll` is not shipped; it is only needed for DualShock 4 and DualSense
pads, which XInput does not see.

## About

Dragon sits between the game and the system. Graphics go through our own
path, and the audio, input, storage and movie pieces are replaced. The
launcher is the window you set it up from.

The program file is still `nocx.exe`, and the settings are still `NOCX_*`.
Folders stay `~/.config/nocx` and `~/.local/share/nocx`. An existing setup
keeps working.

## What you need

| | |
|---|---|
| Graphics card | AMD RDNA 2, 3 or 4 (RX 6000, RX 7000, RX 9000), from a small card to a large one. One 16 GB RX 9070 XT has been measured. NVIDIA and Intel are not supported. |
| RAM | 16 GB is what that measurement used. Less and more are both in scope. |
| Disk | About 20 GB on top of the game, for the shader and pipeline caches. |
| Linux | A current distribution. Tested on PikaOS. A current Linux can also open the `.exe` directly. |
| Steam with Proton | Proton Experimental, installed through Steam. |
| The game | Your own copy, in a folder on your disk. |

## Install

Download `nocx-v0.0.6-linux-x86_64.tar.gz` and `SHA256SUMS` from the button at
the top, put both in the same folder, then:

```sh
sha256sum -c SHA256SUMS
tar -xzf nocx-v0.0.6-linux-x86_64.tar.gz
cd nocx-v0.0.6
./launcher/nocx-launcher
```

The launcher opens. Pick your game folder, press **Check again** on
Requirements, pick a graphics preset, then **Prepare** or **PLAY**. The first start builds
shaders and shows a bar under the logo. Later starts use what was already
built.

On a current Linux you can also open `nocx.exe` itself once the launcher has
set the game folder.

> [!NOTE]
> Requirements wants `umu-run`, `winetricks`, a Vulkan driver and Proton
> Experimental. The page lists what is missing. **Install packages** shows
> the exact commands first and runs them on a second press (without the
> optional VTE terminal library, it shows the commands to run yourself).
>
> Wine ships an old `d3dcompiler_47.dll` that leaves ray tracing off without
> saying so. Setup replaces it with Microsoft's.

### Without the launcher

```sh
bash linux/setup.sh                                              # once
bash linux/run.sh --no-tail "/path/to/game/game_scarlett_master.exe"
```

The launcher writes `~/.config/nocx/linux.env`. Anything it sets can be
written in that file by hand.

## This release

v0.0.6. The download and launcher now say Dragon (previously Nocx), and
About credits the testers. The game itself is the v0.0.5 program, unchanged.

**From v0.0.5, included unchanged**

**New**

- The first screen is the Dragon logo on black until the game draws its own picture.
- While shaders from an earlier run load, the bar sits under the logo. It does not cover the game.
- Button pictures follow the keyboard or the controller, whichever you used last.

**Fixed**

- A missing buffer could make the graphics card reset. That path is closed.
- A ray that was handed a negative distance is held at zero.
- If the graphics card drops the device, the game stops instead of waiting forever.

**Worked on**

- The graphics path is faster on the one RX 9070 XT it was measured on. Other cards, and cards with less or more memory, are part of the same build. Those frames are not a claim about them.
- Prepare builds the shaders before you play, then the next Play goes straight in.

## What you get

Measured on one RX 9070 XT with 16 GB, at 1440p output. Not a table for every card.

| Setup | Floor | Typical | Peak |
|---|---|---|---|
| FSR 0.667, frame generation off | 38 | 40–46 | 50 |
| FSR 0.667, frame generation on | 25 | 29–30 | 36 |
| 4K, FSR 0.5, frame generation on | 24 | 29–33 | 33 |

Frame generation is off in every preset. On that 1440p measurement it made the floor worse, 25 against 38.

The 8 GB and 10–12 GB presets are estimates from the 16 GB numbers, not measurements. If you run one, [open an issue](https://github.com/wtalal7025/dragon/issues/new) with what you get.

## Keys

| Key | Does |
|---|---|
| `F10` | In-game menu, also frees the mouse |
| `F3` | Performance panel |
| `Shift`+`2` | Copy the current frame to the clipboard |
| `F11` | Lock / unlock the mouse |
| `[` `]` | Mouse sensitivity down / up |

Keyboard and mouse is on by default. With Button prompts on `auto`, the game draws key caps while you use keyboard and mouse, and controller pictures once you use a pad. Rebind anything in `F10` → Controls and the prompts follow.

## Settings

Everything the launcher does ends up in `~/.config/nocx/linux.env`, one `KEY=value` per line. The names are still `NOCX_*`.

| Setting | What it does |
|---|---|
| `NOCX_UPSCALER_SCALE=0.6667` | Render size as a fraction of the output: `1.0`, `0.6667`, `0.5`, `0.333` |
| `NOCX_XESS_FG=2` | XeSS frame generation, `2` to `4`; anything else is off |
| `NOCX_ANTILAG2=1` | AMD Anti-Lag 2. Needs frame generation off |
| `NOCX_SKIP_INTRO=1` | Skip the intro movie |
| `NOCX_PERF_OVERLAY=1` | Show the performance panel |
| `NOCX_PRELOAD_THREADS=6` | Cores used to compile shaders ahead of the game |

The launcher writes these for you.

## When something goes wrong

The log of the last run is `~/.local/share/nocx/play.log` (and `~/.local/share/nocx/launcher.log` for launcher issues). Attach them to an [issue](https://github.com/wtalal7025/dragon/issues/new).

| What you see | What to do |
|---|---|
| `No module named gi` | Install Python 3.10+ with GTK 4: `sudo apt install python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1` |
| `Namespace Vte not available` | Optional library, safe to ignore: the launcher starts without it and shows install commands to run in your own terminal. To get the in-launcher terminal: `gir1.2-vte-3.91` (Debian/Ubuntu), `vte291-gtk4` (Fedora — not `vte291`, which is the GTK 3 build), `vte4` (Arch), `typelib-1_0-Vte-3_91` (openSUSE) |
| Ray tracing silently off | Wine's old `d3dcompiler_47.dll` is still in place. Run `bash linux/setup.sh` |
| Button prompts show the wrong device | `F10` → Controls → Button prompts: `auto` follows the device you use last, `keyboard`, `controller`, or `off` for no icons (next start) |
| Frame rate far below the one measured card | Frame generation may be on at 1440p. Turn it off and compare again on your own card |
| Game asserts or aborts at start | Output below 1440p on a Series X setup. Set it back in the launcher |
| Screen freezes or the desktop restarts mid-game (AMD) | Check `journalctl -k -b -1 \| grep amdgpu` for `ring ... timeout` and attach it with `play.log`. For a `ring comp_...` timeout, try `VKD3D_CONFIG=pipeline_library_app_cache,memory_allocator_skip_clear` in `~/.config/nocx/linux.env` (opt-in: an [AMD workaround from larp](https://git.larpcity.xyz/larpcity/larp), not a default) |
| Controller not detected | Xbox and other XInput-style pads work through XInput; DualShock 4 and DualSense need `SDL3.dll` (not shipped). Make sure the pad is connected before starting, and attach `play.log` to an issue if it still isn't seen |

## Building

```sh
bash linux/build.sh          # release
bash linux/build.sh --diag   # with diagnostics
```

Needs Rust 1.98.1 with the `x86_64-pc-windows-msvc` target and cargo-xwin. `linux/build.sh --check-deps` tells you what is missing.

`bin/` holds the XeSS, FSR and shader payloads. It is in the release archive only, not in git, and the build does not create it.

To build the archive users download:

```sh
bash linux/build.sh
cp target/x86_64-pc-windows-msvc/release/nocx.exe bin/nocx.exe
bash linux/package.sh --version 0.0.6
```

That writes `dist/nocx-v0.0.6-linux-x86_64.tar.gz` and `dist/SHA256SUMS`. It refuses to pack a binary older than its source or a shader payload that disagrees with the build.

You do not need any of this to play. Download the release above.

## Credits

Dragon exists because of the work of the projects and people it was built on:

- **CNF**
- **Larp**
- **Jaxe**
- **SousaTrashBin**
- **iceboerg00**

Thank you. The intro skip, the shader replacement set and the AMD-specific
tuning in this tree come from that work.

Dragon also takes ports and ideas from these GPL-3.0 projects:

- **PengVIn**: the layout of the first screen (logo on black, prompts moved
  under it) and of the controller pictures beside key caps. Dragon's code for
  both is its own.
- **VictoryArch** (VA-1.1.4): pipeline preload, the basis of the Prepare mode.
- **MiniXS**: geometry tiles mapped behind copies.
- **freaky-larp** (2.1.0): ReBAR copies, opt-in.
- **sixm** by **traidy2222**: online multiplayer. It is a separate GPL-3.0
  project, downloaded on its own and not shipped with Dragon.

### Thanks to testers

Thanks to **Archie**, **awoofer**, **Copper**, **piner**, **sil3nt**, and
**withdrawals** for testing, bug reports, and feedback.

## Support

If you enjoy Dragon and would like to help its development, you can support it on Ko-fi. It is completely optional, and thank you.

[![Support Dragon on Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/nocxz)

## Licence

GPL-3.0-or-later. See [LICENSE](LICENSE).

Third-party parts keep their own licences: Intel XeSS, AMD FidelityFX, OptiScaler.
