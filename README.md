# nocx

An Xbox Series compatibility layer for Windows games, tuned for AMD Radeon cards
(RX 6000 and newer) on Linux.

No game files are included. You need your own copy of the game.

---

## Install in five steps

Everything below is one terminal. Copy a line, paste it, press Enter.

### 1. Download

Go to the [releases page](https://github.com/wtalal7025/nocx/releases) and
download two files from the newest release:

- `nocx-v0.0.2-linux-x86_64.tar.gz` — the layer, the launcher, and the XeSS /
  FSR / shader payloads
- `SHA256SUMS` — the checksum, so you can prove the download is not corrupted

Put both in the same folder. For the rest of this page that folder is
`~/Downloads`.

### 2. Check the download

```bash
cd ~/Downloads
sha256sum -c SHA256SUMS
```

You want to see:

```
nocx-v0.0.2-linux-x86_64.tar.gz: OK
```

`OK` means the file is exactly what was published. Anything else — `FAILED`, a
mismatch, or no output at all — means do not use the file: download it again.

### 3. Unpack

```bash
mkdir -p ~/nocx
tar -xzf nocx-v0.0.2-linux-x86_64.tar.gz -C ~/nocx
```

That creates `~/nocx/nocx-v0.0.2/`. You can delete the `.tar.gz` afterwards;
the unpacked folder is what you use.

### 4. Install the launcher

The launcher is the window you will actually use. It is a Python script with a
package beside it, so both have to be installed together:

```bash
cd ~/nocx/nocx-v0.0.2/launcher
mkdir -p ~/.local/lib/nocx-launcher ~/.local/bin
install -Dm755 nocx-launcher  ~/.local/lib/nocx-launcher/nocx-launcher
cp -r nocx_launcher           ~/.local/lib/nocx-launcher/
ln -sf ~/.local/lib/nocx-launcher/nocx-launcher ~/.local/bin/nocx-launcher
mkdir -p ~/.local/share/applications
install -Dm644 nocx-launcher.desktop \
  ~/.local/share/applications/nocx-launcher.desktop
```

That puts the script and its package in `~/.local/lib/nocx-launcher/`, links
`nocx-launcher` into `~/.local/bin` so you can run it by name, and adds it to
your application menu.

Do not install only the `nocx-launcher` script on its own. It imports
`nocx_launcher` from beside itself, and without the package you get
`ModuleNotFoundError: No module named 'nocx_launcher'`.

The launcher needs Python 3.10 or newer with GTK 4 and libadwaita. On
Debian / Ubuntu / PikaOS:

```bash
sudo apt install python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
```

On Fedora: `sudo dnf install python3 python3-gobject gtk4 libadwaita`.
On Arch: `sudo pacman -S python python-gobject gtk4 libadwaita`.

### 5. Run it

```bash
nocx-launcher
```

A window opens. Work through its tabs left to right:

1. **System** — point it at your game folder. It checks the folder really
   holds the game and remembers it.
2. **Pre-Requirements** — press **Check**. Anything red, press **Install
   missing** and read the panel: it lists what it is about to install before
   anything runs. The **Play** button stays locked until every check passes.
3. **Graphics** — pick the preset for your card's VRAM (see the table below).
4. Press **Play**.

The first start compiles shaders once and shows a progress bar. Later starts
use the cache and are much faster.

### If the launcher will not open

Run it from a terminal to see the error:

```bash
nocx-launcher
```

| What you see | What it means | Fix |
|---|---|---|
| `No module named gi` | GTK bindings missing | install the packages in step 4 |
| `No module named 'gi.repository.Gtk'` | GTK 4 missing | install `gir1.2-gtk-4.0` |
| `No module named 'nocx_launcher'` | only the script was installed | redo step 4; the package must sit beside the script |
| `nocx-launcher: command not found` | not on your PATH | `~/.local/bin/nocx-launcher` instead |
| Nothing happens at all | `~/.local/bin` is not on your PATH | `export PATH="$HOME/.local/bin:$PATH"` |

### If you would rather skip the launcher

```bash
cd ~/nocx/nocx-v0.0.2
bash linux/setup.sh                                              # once
bash linux/run.sh --no-tail "/path/to/your/game/game_scarlett_master.exe"
```

The launcher only writes `~/.config/nocx/linux.env`, so everything it does can
be done by hand in that file.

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

On Debian / Ubuntu / PikaOS, all of the above at once:

```bash
sudo apt install umu-launcher winetricks mesa-vulkan-drivers vulkan-tools
```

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

### If a requirement is missing

`linux/setup.sh` stops and names what it cannot find. Install the package from
the table above with your package manager, then run it again. It does **not**
install anything for you — the launcher's **Install missing** button is the
only thing that does.

### If the game starts but looks wrong

| What you see | Likely cause | Check |
|---|---|---|
| Ray tracing silently off | Wine's 2013 `d3dcompiler_47.dll` is in place | run `bash linux/setup.sh` |
| Prompts show Xbox icons, not keys | keyboard and mouse is off | `F10` → Controls → set Prompts to `keyboard` |
| Frame rate far below the table | frame generation on at 1440p | turn it off; it is a net loss at 1440p |
| Game asserts or aborts at start | a resolution below 1440p | set output back to 1440p in the Graphics tab |
| Controller not detected | no `SDL3.dll` is shipped | use keyboard and mouse for now |

---

## Running it

Install and launch are covered in **Install in five steps** above. This section
is what you need once the game is running.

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
| `F8` | Cycle vehicle camera auto-center |
| `F11` | Lock / unlock the mouse |
| `[` and `]` | Mouse sensitivity down / up, live |

### Button prompts

The game normally draws Xbox controller icons. With keyboard and mouse on, the
layer redraws them as the keys you are actually bound to — `Tab`, `Q`, `Space`,
`Ctrl` and so on — each in a grey key cap with a dark outline.

It follows your own bindings. Rebind a control in `F10` → Controls and the
prompt for it changes to match. It also follows your keyboard layout: on AZERTY
the prompt for forward reads `Z`, the key you press, not `W`.

Three ways to control it:

| Where | Setting | Effect |
|---|---|---|
| `bindings.ini` | `Prompts = auto` | key caps when keyboard and mouse is on (the default) |
| `bindings.ini` | `Prompts = keyboard` | key caps always |
| `bindings.ini` | `Prompts = xbox` | Xbox icons always |
| environment | `NOCX_PROMPTS=playstation` | PlayStation symbols |

`NOCX_PROMPTS` wins over `bindings.ini`. Set it to `keys` to force key caps, or
`xbox` to force the stock icons.

Prompts are drawn once at startup, so a rebind made in `F10` → Controls shows on
the next prompt the game draws. The title's own animated prompts keep their
pictures; only still icons are redrawn.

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
