"""Find the install, the game and the hardware.

Nothing here guesses. Every value comes from a file or a command that was
actually read; a missing source yields `None` so the caller can say so
instead of inventing a default.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

HOME = Path.home()
CONFIG_DIR = HOME / ".config" / "nocx"
ENV_FILE = CONFIG_DIR / "linux.env"
DATA_DIR = HOME / ".local" / "share" / "nocx"

# Where the project may be installed. First hit wins.
INSTALL_CANDIDATES = (
    HOME / "jaxe-linux" / "jaxe",
    HOME / "nocx",
    HOME / "jaxe",
    Path("/opt/nocx"),
    Path("/usr/local/share/nocx"),
)


@dataclass
class Gpu:
    name: str = "Unknown"
    vendor_id: str = ""
    device_id: str = ""
    vram_mb: int = 0
    driver: str = ""

    @property
    def is_amd(self) -> bool:
        return self.vendor_id == "0x1002"

    @property
    def is_nvidia(self) -> bool:
        return self.vendor_id == "0x10de"

    @property
    def is_intel(self) -> bool:
        return self.vendor_id == "0x8086"


@dataclass
class Install:
    root: Path | None = None
    run_script: Path | None = None
    exe: Path | None = None
    settings_ini: Path | None = None
    title_id: str = ""
    # What stops Play. Only things the launcher cannot start without.
    missing: list[str] = field(default_factory=list)
    # Things worth saying that do not stop Play. A file the game writes itself
    # on its first run belongs here: demanding it would ask the user to
    # produce the thing the game has to produce.
    notes: list[str] = field(default_factory=list)
    # Every path discovery looked at, in order, so a failed search can say
    # where it looked instead of only that it failed.
    tried: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.missing


def _run_script_under(root: Path) -> Path | None:
    """The `linux/run.sh` under `root`, or None.

    A release unpacked as the README says lands one level down: the tarball
    holds `nocx-v0.0.3/`, so `~/nocx` holds `~/nocx/nocx-v0.0.3/linux/run.sh`
    and `~/nocx/linux/run.sh` does not exist. Check the root itself, then its
    immediate children, so both a source checkout and an unpacked release
    resolve. Only one level is searched: deeper guessing would pick an
    unrelated folder that happens to contain a `linux` directory.
    """
    direct = root / "linux" / "run.sh"
    if direct.is_file():
        return direct
    try:
        children = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        return None
    for child in children:
        nested = child / "linux" / "run.sh"
        if nested.is_file():
            return nested
    return None


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def detect_gpu() -> Gpu:
    """Read the first real GPU from /sys/class/drm. Prefers a discrete card
    over a CPU rasteriser when several are present."""
    gpu = Gpu()
    cards = sorted(Path("/sys/class/drm").glob("card[0-9]*"))
    for card in cards:
        device = card / "device"
        if not device.exists():
            continue
        vendor = _read(device / "vendor")
        if not vendor:
            continue
        name = _card_name(device)
        # Prefer a card with real memory over llvmpipe.
        vram = _vram_mb(device)
        candidate = Gpu(
            name=name or "Unknown",
            vendor_id=vendor,
            device_id=_read(device / "device"),
            vram_mb=vram,
            driver=_driver_for(device),
        )
        if gpu.vendor_id == "" or (vram > gpu.vram_mb):
            gpu = candidate
    return gpu


def _vram_mb(device: Path) -> int:
    """The card's own memory in MB, or 0 when it cannot be read.

    This build supports AMD cards, and `amdgpu` is the driver that reports a
    card's memory in `/sys`. A card that does not expose it yields 0, which
    means "not known" and never "none": the console row treats 0 as a reason
    to leave the choice to the user rather than pick the smaller model.
    """
    for name in ("mem_info_vram_total", "mem_info_vis_vram_total"):
        value = _read(device / name)
        if value.isdigit():
            mb = int(value) // (1024 * 1024)
            if mb > 0:
                return mb
    return 0


def _driver_for(device: Path) -> str:
    uevent = _read(device / "uevent")
    match = re.search(r"DRIVER=(\S+)", uevent)
    if match:
        return match.group(1)
    try:
        link = (device / "driver").resolve().name
    except OSError:
        return ""
    return link


def _card_name(device: Path) -> str:
    """A human card name. `/sys` has no product name for most cards, so the
    PCI id is matched against the names Mesa and the kernel use, and the
    Vulkan driver string is preferred when it is available."""
    vendor = _read(device / "vendor")
    device_id = _read(device / "device")

    # The Vulkan driver string names the card exactly ("AMD Radeon RX 9070 XT").
    try:
        result = subprocess.run(
            ["vulkaninfo", "--summary"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        for line in result.stdout.splitlines():
            stripped = line.strip()
            if stripped.startswith("deviceName"):
                name = stripped.split("=", 1)[1].strip()
                # Skip the CPU rasteriser, which shares the list.
                if name and "llvmpipe" not in name and "lavapipe" not in name:
                    return name
    except (OSError, subprocess.SubprocessError):
        pass

    known = {
        ("0x1002", "0x7550"): "AMD Radeon RX 9070 XT",
        ("0x1002", "0x7590"): "AMD Radeon RX 9070",
        ("0x1002", "0x75a0"): "AMD Radeon RX 9060 XT",
        ("0x1002", "0x7551"): "AMD Radeon RX 9070 XTX",
        ("0x1002", "0x744c"): "AMD Radeon RX 7900 XTX",
        ("0x1002", "0x745e"): "AMD Radeon RX 7900 XT",
        ("0x1002", "0x73bf"): "AMD Radeon RX 6800 XT",
        ("0x10de", "0x2684"): "NVIDIA GeForce RTX 4090",
        ("0x10de", "0x2786"): "NVIDIA GeForce RTX 4070",
        ("0x8086", "0x56a0"): "Intel Arc A770",
    }
    hit = known.get((vendor, device_id))
    if hit:
        return hit

    maker = {"0x1002": "AMD", "0x10de": "NVIDIA", "0x8086": "Intel"}.get(vendor, vendor or "Unknown")
    return f"{maker} graphics card {device_id}" if device_id else f"{maker} graphics card"


def detect_cpu_threads() -> int:
    return os.cpu_count() or 4


def recommended_preload_threads() -> str:
    """The layer's own rule: half the logical cores, clamped to 2..6.

    One thread pins a single core and was measured as the cause of a 24 fps
    start on this machine; six took it to ~33 fps.
    """
    threads = detect_cpu_threads()
    return str(max(2, min(6, threads // 2)))


def _env_home() -> Path | None:
    """`NOCX_HOME` from the environment, then from `linux.env`, or None."""
    raw = os.environ.get("NOCX_HOME")
    if not raw and ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("NOCX_HOME="):
                raw = _unquote(line.split("=", 1)[1])
                break
    if not raw:
        return None
    # linux.env writes NOCX_HOME="$HOME/.local/share/nocx" literally, so an
    # unexpanded value used to resolve to a folder named `$HOME` that does
    # not exist. Same expansion `saved_game_exe` already applies.
    expanded = os.path.expandvars(raw.replace("$HOME", str(HOME)))
    return Path(expanded.replace("Z:\\", "/").replace("\\", "/"))


def _self_root() -> Path | None:
    """The install this launcher was started from, or None.

    The README says to extract the tarball and run `./launcher/nocx-launcher`
    from inside it, which puts the install wherever the user happened to
    extract. No fixed list of candidate folders can cover that, so the
    launcher's own location is the most reliable source: `nocx-launcher`
    lives in `<root>/launcher/`, so its parent's parent is the root.

    Only accepted when it really holds `linux/run.sh`; a launcher copied
    somewhere on its own must not claim a root that is not there.
    """
    try:
        here = Path(__file__).resolve()
    except OSError:
        return None
    # <root>/launcher/nocx_launcher/systeminfo.py -> <root>
    root = here.parent.parent.parent
    if (root / "linux" / "run.sh").is_file():
        return root
    return None


def find_install(exe_hint: str | None = None) -> Install:
    """Locate the layer and the game. Records what is missing rather than
    failing, so the launcher can show a precise message."""
    install = Install()

    # The launcher usually sits inside the install it is meant to launch, so
    # its own path is checked first. This resolves the README's layout from
    # any extraction directory, including one level down.
    own = _self_root()
    if own is not None:
        install.tried.append(f"{own} (this launcher's own folder)")
        run = _run_script_under(own)
        if run is not None:
            install.root = run.parent.parent
            install.run_script = run

    # An explicit NOCX_HOME wins over anything guessed from the path: the user
    # named the folder, so a self-derived root must not override it.
    if install.root is None:
        env_home = _env_home()
        if env_home is not None:
            install.tried.append(f"{env_home} (NOCX_HOME)")
            run = _run_script_under(env_home)
            if run is not None:
                install.root = env_home
                install.run_script = run

    if install.root is None:
        for candidate in INSTALL_CANDIDATES:
            install.tried.append(str(candidate))
            run = _run_script_under(candidate)
            if run is not None:
                install.root = run.parent.parent
                install.run_script = run
                break

    if install.run_script is None:
        install.missing.append(
            "the compatibility layer (linux/run.sh) was not found in any of: "
            + ", ".join(install.tried)
        )
        return install

    # The title id directory holds settings.ini. That file is written by the
    # layer when the title starts (`crates/nocx-hle/src/settings.rs` `load`),
    # so its absence on a fresh install is expected and is not a reason to
    # refuse to start: refusing made the first run impossible, because the
    # only thing that creates the file is the run the launcher blocked.
    # `title_id_from_manifest` reads the id from the game's own manifest, so
    # the Saves tab still works before the first run.
    data = DATA_DIR / "data"
    if data.is_dir():
        for entry in sorted(data.iterdir()):
            ini = entry / "settings.ini"
            if ini.exists():
                install.settings_ini = ini
                install.title_id = entry.name
                break
    if install.settings_ini is None:
        install.notes.append(
            "settings.ini does not exist yet. The game writes it with its defaults "
            "the first time it starts, so there is nothing to do."
        )

    # The user's own choice wins over anything discovered below.
    chosen = saved_game_exe()
    if chosen is not None:
        resolved = resolve_game_exe(chosen)
        if resolved is not None:
            install.exe = resolved
            return install
        # A saved path that no longer resolves is reported, not silently
        # replaced by a guess: the user picked that folder on purpose.
        install.missing.append(
            f"the saved game folder no longer contains the game: {chosen}"
        )
        return install

    install.exe = _find_exe(exe_hint)
    if install.exe is None:
        install.missing.append("the game executable was not found")
    return install


# The name of the title's executable, as `linux/run.sh` looks for it.
GAME_EXE_NAME = "game_scarlett_master.exe"


def resolve_game_exe(folder: Path) -> Path | None:
    """The executable inside `folder`, using `linux/run.sh`'s own rules.

    run.sh accepts either the folder that holds the executable or one that
    holds it in `game/`, and it accepts the executable path itself. Anything
    else is refused by the layer, so it is refused here first with a message
    the user can act on.
    """
    try:
        if folder.is_file():
            return folder if folder.name == GAME_EXE_NAME else None
        if not folder.is_dir():
            return None
        for relative in (GAME_EXE_NAME, Path("game") / GAME_EXE_NAME):
            candidate = folder / relative
            if candidate.is_file():
                return candidate
    except OSError:
        return None
    return None


def title_id_from_manifest(exe: Path | None) -> str | None:
    """The title id as uppercase hex, read from the game's own manifest.

    `install.title_id` only exists once the game has run, because it is read
    from the `settings.ini` the layer writes. A save pack must be installable
    before that first run, so the id is read from `MicrosoftGame.config`
    beside the executable instead - the same `Game/TitleId` element
    `apps/nocx/src/run.rs` reads to build the storage folder.

    None when there is no executable, no manifest, or no usable id, so the
    caller can say so rather than write a save into a guessed folder.
    """
    if exe is None:
        return None
    manifest = exe.parent / "MicrosoftGame.config"
    try:
        text = manifest.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    # The element may carry attributes (`<TitleId value="..."/>`) or wrap its
    # text (`<TitleId>...</TitleId>`); take whichever is present.
    match = re.search(r"<TitleId\b[^>]*\bvalue\s*=\s*[\"']([0-9A-Fa-f]+)[\"']", text)
    if match is None:
        match = re.search(r"<TitleId\b[^>]*>\s*([0-9A-Fa-f]+)\s*</TitleId>", text)
    if match is None:
        return None
    try:
        # The layer formats it as `{:08X}`, so it must be a real number.
        return f"{int(match.group(1), 16):08X}"
    except ValueError:
        return None


def _appxmanifest(exe: Path | None) -> str:
    if exe is None:
        return ""
    try:
        return (exe.parent / "appxmanifest.xml").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def game_title(exe: Path | None) -> str:
    """The title's own display name from its `appxmanifest.xml`."""
    match = re.search(r"<DisplayName>\s*([^<]+?)\s*</DisplayName>", _appxmanifest(exe))
    return match.group(1) if match else "Game not chosen"


def game_art(exe: Path | None) -> Path | None:
    """The title's splash image, read from the user's own install (the
    `SplashScreen` its manifest names); never shipped with the layer."""
    match = re.search(r"<uap:SplashScreen\b[^>]*\bImage\s*=\s*\"([^\"]+)\"|SplashScreen\b[^>]*\bImage\s*=\s*\"([^\"]+)\"", _appxmanifest(exe))
    if exe is None or match is None:
        return None
    art = exe.parent / (match.group(1) or match.group(2)).replace("\\", "/")
    return art if art.is_file() else None


def layer_version(root: Path | None) -> str:
    """`git describe` in a source checkout, the package's VERSION file
    otherwise."""
    if root is None:
        return "unknown"
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "describe", "--tags", "--always"],
            capture_output=True, text=True, timeout=2, check=False,
        ).stdout.strip()
        if out:
            return out
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        return (root / "VERSION").read_text(encoding="utf-8").strip() or "unknown"
    except OSError:
        return "unknown"


def game_folder_problem(folder: Path) -> str | None:
    """Why `folder` is not a usable game folder, or None when it is."""
    try:
        if not folder.exists():
            return "That folder does not exist."
        if folder.is_file():
            if folder.name != GAME_EXE_NAME:
                return f"That file is not {GAME_EXE_NAME}."
            return None
        if not folder.is_dir():
            return "That is not a folder."
    except OSError as error:
        return f"That path cannot be read: {error}"
    if resolve_game_exe(folder) is None:
        return (
            f"No {GAME_EXE_NAME} in that folder, and none in a game/ folder inside it. "
            "Pick the folder that holds the game's files."
        )
    return None


def saved_game_exe() -> Path | None:
    """The game path the user chose, from `NOCX_GAME_EXE` in linux.env.

    run.sh reads this name, so this is the key the launcher must write.
    """
    if not ENV_FILE.exists():
        return None
    for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("NOCX_GAME_EXE="):
            raw = _unquote(line.split("=", 1)[1])
            if not raw:
                return None
            expanded = os.path.expandvars(raw.replace("$HOME", str(HOME)))
            # A Proton Z: path is how an older setup wrote it.
            if expanded.startswith("Z:") or expanded.startswith("z:"):
                expanded = expanded[2:]
            return Path(expanded.replace("\\", "/"))
    return None


def _find_exe(hint: str | None) -> Path | None:
    if hint:
        path = Path(hint).expanduser()
        if path.exists():
            return path
    # The env file may carry the path as a Proton Z: drive path.
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            if "game_scarlett_master.exe" in line or ".exe" in line:
                match = re.search(r"([A-Za-z]:)?[\\/][^\"']*\.exe", line)
                if match:
                    raw = match.group(0)
                    if raw.startswith("Z:"):
                        raw = raw[2:]
                    path = Path(raw.replace("\\", "/"))
                    if path.exists():
                        return path
    for base in (HOME / "Games", HOME / "games"):
        if base.is_dir():
            for found in base.rglob("game_scarlett_master.exe"):
                return found
    return None


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def gpu_summary(gpu: Gpu) -> str:
    parts = [gpu.name]
    if gpu.vram_mb:
        parts.append(f"{gpu.vram_mb} MB")
    if gpu.driver:
        parts.append(gpu.driver)
    return " · ".join(parts)


def probe_versions() -> dict[str, str]:
    """Ask the layer which upscaler and frame generation versions this card
    actually offers. Runs nothing if the layer or the game is not present."""
    out: dict[str, str] = {}
    log = DATA_DIR / "play.log"
    if not log.exists():
        return out
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for key, pattern in (
        ("upscaler", r"upscaler versions\s+([^\n\r;]+)"),
        ("frame_generation", r"frame generation versions\s+([^\n\r;]+)"),
    ):
        matches = re.findall(pattern, text)
        if matches:
            out[key] = matches[-1].strip()
    return out
