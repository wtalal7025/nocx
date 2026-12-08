# Nocx launcher

A pre-launch settings window for the Nocx compatibility layer on Linux.

Windows players expect a window before the game starts. This is that window:
pick a quality preset, adjust anything you care about, press **PLAY**.

It is separate from the in-game F10 menu on purpose. F10 changes settings while
the title runs; this window decides how the title starts. Both write the same
two files, so a change made here is what F10 shows.

## Run it

```bash
./nocx-launcher
```

## Install it

The entry point imports `nocx_launcher` from beside itself, so the script and
its package have to be installed together. Installing only the script gives
`ModuleNotFoundError: No module named 'nocx_launcher'`.

```bash
mkdir -p ~/.local/lib/nocx-launcher ~/.local/bin ~/.local/share/applications
install -Dm755 nocx-launcher  ~/.local/lib/nocx-launcher/nocx-launcher
cp -r nocx_launcher           ~/.local/lib/nocx-launcher/
ln -sf ~/.local/lib/nocx-launcher/nocx-launcher ~/.local/bin/nocx-launcher
install -Dm644 nocx-launcher.desktop \
  ~/.local/share/applications/nocx-launcher.desktop
```

The `.desktop` file's `Exec=` line is written for `~/.local/bin/nocx-launcher`,
which is the symlink above. If you install somewhere else, edit that line to
match.

## What it changes

Two files, both written atomically and with their comments preserved:

| File | What the launcher owns |
|---|---|
| `~/.config/nocx/linux.env` | Upscaler, upscale scale, frame generation, resolution, frame-rate cap, pre-warm threads, overlay, FSR 4, audio priority |
| `~/.local/share/nocx/data/<title id>/settings.ini` | The same options, set to `default` |

An environment variable beats `settings.ini` for the same option, so the env
file is the single source of truth and `settings.ini` is set to `default`
wherever they overlap. The two can never disagree.

Keys the launcher does not own are never touched, and a key it sets to "leave
unset" is commented out rather than deleted, so the upstream explanation stays
next to it.

## Requirements

- Python 3.10 or newer
- GTK 4 and libadwaita (`python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`)
- The Nocx layer installed, and the game run at least once so `settings.ini`
  exists

## Design notes

**Frame generation is XeSS only.** AMD's FSR frame generation is not offered
on Linux. Measured on this host: swapping in the provider that does contain
FSR 4 ML frame generation
(`amd_fidelityfx_framegeneration_dx12.dll`, 40 MB, versions 3.1.6 / 3.1.7 /
4.0.1) still yields only `frame generation versions 3.1.6`. The provider
withholds 4.x without an AMD Windows driver, so the layer never sees it to
select. Pairing FSR 4 upscaling with FSR 3.1 frame generation also ghosts and
breaks character textures, so XeSS is the correct choice, not a workaround.

**Resolution is set to 1440p by every preset.** Series X builds allocate a
fixed 4K back buffer arena, and lowering the output size does not shrink it.
The launcher therefore prints a warning that the title "can assert on lower
resolutions". That risk was tested: a 3 min 26 s in-world run at 1440p replaced
87 shaders with no assert, panic or abort, so the setting stays. What it does
not do is shrink the back buffer, so the gain is small — floor 24 → 25 fps,
peak 33 → 36.

**Shader pre-warm threads default to half the logical cores, clamped to 2..6.**
One thread pins a single core and was measured as the cause of a 24 fps start;
six took it to roughly 33 fps on a 12-thread machine.

**GPU detection reads real data.** The Vulkan device name is preferred, then a
PCI id table, then a generic name. No value is invented; a missing source
yields `None` and the launcher says so.

## Layout

```
nocx-launcher              entry point
nocx-launcher.desktop      application menu entry
nocx_launcher/
  app.py                   the window (GTK 4 + libadwaita)
  config.py                comment-preserving env and ini writers
  profiles.py              presets and option vocabularies
  systeminfo.py            install, GPU and driver detection
```

## Status

Verified on PikaOS 4 with an AMD Radeon RX 9070 XT (RDNA 4), GTK 4.24,
libadwaita 1, Mesa 26.3.1, Proton Experimental.

Checked: both writers preserve every comment and are idempotent; a repeated
write leaves the file byte-identical; an absent key is appended to the right
section; a fresh file is created; GPU, CPU and install detection return real
values; the launch command matches what `run.sh` accepts; all three tabs
render at 1130x810.

Not checked: the PLAY button has not been used to start the title from the
window. The launch command it builds was verified by construction, not by a
run.
