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

### The libraries it needs

The launcher is a GTK 4 application, so its libraries come from your
distribution, not from this repository. Install them before the first run:

| Distribution | Required (GTK 4 + libadwaita) | Optional (VTE 3.91) |
|---|---|---|
| Debian / Ubuntu / PikaOS | `sudo apt install python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1` | `gir1.2-vte-3.91` |
| Fedora / RHEL / Bazzite | `sudo dnf install python3 python3-gobject gtk4 libadwaita` | `vte291-gtk4` |
| Arch / Manjaro | `sudo pacman -S python python-gobject gtk4 libadwaita` | `vte4` |
| openSUSE | `sudo zypper install python3 python3-gobject gtk4 libadwaita typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1` | `typelib-1_0-Vte-3_91` |

Two names are easy to get wrong:

- On Fedora the GTK 4 package is **`vte291-gtk4`**, not `vte291`. `vte291` is
  the GTK 3 build and ships the `Vte-2.91` typelib, so installing it leaves you
  with exactly `Namespace Vte not available for version 3.91`.
- On openSUSE there is no `libvte-2_91-gtk4` package. The typelib is
  `typelib-1_0-Vte-3_91`. openSUSE also keeps typelibs in separate packages, so
  `gtk4` alone does not provide the `Gtk-4.0` typelib — install
  `typelib-1_0-Gtk-4_0` and `typelib-1_0-Adw-1` too.

VTE is optional. It is the terminal widget used to show command output and to
let `sudo` ask for a password inside the launcher. Without it the launcher
still starts, and the Pre-Requirements page shows the exact install commands
for you to run in your own terminal.

### On Bazzite and other image-based systems

Bazzite is an immutable Fedora image, so `dnf install` does not layer packages
the usual way. GTK 4 and libadwaita are already in the base image. VTE may or
may not be present: older images shipped Ptyxis (which links the GTK 4 VTE
library), but Ptyxis was removed as the default terminal in 2026, so check
rather than assume:

```bash
rpm -q vte291-gtk4
python3 -c "import gi; gi.require_version('Vte','3.91'); from gi.repository import Vte; print('VTE ok')"
```

If something is missing, the supported route is a Fedora distrobox container
(`distrobox create --name nocx --image fedora:latest`), installing the packages
inside it. `rpm-ostree install` is the last resort: it needs a reboot and can
pause updates or block rebasing. Because VTE is optional, a Bazzite user with
GTK 4 and libadwaita can run the launcher as it is.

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

## Progress

The Progress page shows the game's 100% checklist as tiles and the 54
achievements under them. Pick a tile to see its full name, its count and how
much of the 100% it is worth.

Both come from the story saves in `~/.local/share/nocx/data/<title id>/saves`.
The page reads them again each time it is opened and never writes to them. The
checklist is the newest save's; an achievement counts as unlocked if any save
has it.

- The date on an achievement is the date of the oldest save that has it. The
  game does not store when it was unlocked.
- The save keeps a share for each line, not a count, so counts are worked out
  from it. The story has no count, so it shows as a percentage.
- Hidden achievements keep their name and text back until they are unlocked.

Decryption uses OpenSSL's `libcrypto` through `ctypes`, which Python's own
`ssl` module already needs, so there is nothing more to install. The format was
checked against saves of build 1.0.2.1.

## Requirements

- Python 3.10 or newer
- GTK 4 and libadwaita (`python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`)
- Optional: VTE 3.91 (`gir1.2-vte-3.91` on Debian/Ubuntu, `vte291-gtk4` on
  Fedora, `vte4` on Arch, `typelib-1_0-Vte-3_91` on openSUSE). This is the GTK 4
  terminal widget, used only to show command output and to let `sudo` ask for a
  password inside the launcher. **The launcher starts without it.** Without VTE
  the Pre-Requirements page shows the exact install commands in a plain text
  view for you to run in your own terminal, and every other page works normally.
  See "The libraries it needs" below for the full per-distribution list.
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
  progress.py              checklist and achievements, read from the saves
  progress_page.py         the Progress page
  icons/                   the Progress page's icons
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
