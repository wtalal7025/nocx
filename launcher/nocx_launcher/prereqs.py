"""What the machine needs before the game can start, and how to install it.

Every check reads something real: a command on PATH, a file, or a directory.
Nothing is assumed. A check that cannot tell reports `unknown`, which is
treated as not passing, so the launcher never claims a requirement is met on
a guess.

Nothing here installs anything by itself. `Check.fix` only describes the
command; the launcher shows it in a review panel and runs it only after the
user presses Install.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

HOME = Path.home()

# Where Steam may keep its library folders. Proton Experimental is looked for
# under each of these, at any depth of `steamapps/common`.
STEAM_ROOTS = (
    HOME / ".steam" / "steam",
    HOME / ".local" / "share" / "Steam",
    HOME / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
    HOME / "Games" / "Steam",
    Path("/usr/local/share/Steam"),
)

# The package manager each distro family uses, and the packages that provide
# each tool. The package names are the same across these families except
# where noted; `None` means "no package, install it another way".
PACKAGE_MANAGERS = {
    "apt": {
        "label": "Debian / Ubuntu / PikaOS",
        "install": "sudo apt install -y {packages}",
        "refresh": "sudo apt update",
        "packages": {
            "umu-run": "umu-launcher",
            "winetricks": "winetricks",
            "vulkan": "mesa-vulkan-drivers",
            "vulkaninfo": "mesa-vulkan-drivers",
        },
    },
    "dnf": {
        "label": "Fedora / RHEL",
        "install": "sudo dnf install -y {packages}",
        "refresh": None,
        "packages": {
            "umu-run": None,
            "winetricks": "winetricks",
            "vulkan": "mesa-vulkan-drivers",
            "vulkaninfo": "vulkan-tools",
        },
    },
    "pacman": {
        "label": "Arch / Manjaro",
        "install": "sudo pacman -S --needed --noconfirm {packages}",
        "refresh": None,
        "packages": {
            "umu-run": None,
            "winetricks": "winetricks",
            "vulkan": "vulkan-radeon",
            "vulkaninfo": "vulkan-tools",
        },
    },
    "zypper": {
        "label": "openSUSE",
        "install": "sudo zypper install -y {packages}",
        "refresh": None,
        "packages": {
            "umu-run": None,
            "winetricks": "winetricks",
            "vulkan": "Mesa-vulkan-drivers",
            "vulkaninfo": "vulkan-tools",
        },
    },
}


def detect_package_manager() -> str | None:
    """The package manager on PATH, or None when none of them is.

    The launcher never guesses a command for a distro it cannot identify: it
    shows the manual step instead.
    """
    for name in PACKAGE_MANAGERS:
        if shutil.which(name):
            return name
    return None


def package_for(tool: str) -> str | None:
    """The package that provides `tool` on this distro, or None."""
    manager = detect_package_manager()
    if manager is None:
        return None
    return PACKAGE_MANAGERS[manager]["packages"].get(tool)


def install_command(packages: list[str]) -> str | None:
    """The exact command that installs `packages`, or None when the distro is
    unknown or one of the packages has no package name."""
    manager = detect_package_manager()
    if manager is None or not packages:
        return None
    spec = PACKAGE_MANAGERS[manager]
    names = [spec["packages"].get(p) for p in packages]
    if any(name is None for name in names):
        return None
    return spec["install"].format(packages=" ".join(names))


@dataclass
class Check:
    """One requirement.

    `passed` is what the machine actually shows. `why` is the plain sentence
    the user reads. `fix` is the command that would satisfy it, or None when
    there is nothing to run (a manual step, or already satisfied).
    """

    key: str
    title: str
    passed: bool
    why: str
    detail: str = ""
    fix: str | None = None
    manual: str | None = None
    needs_sudo: bool = False
    blocks_play: bool = True

    @property
    def state(self) -> str:
        return "pass" if self.passed else "fail"


def _run(command: list[str], timeout: int = 15) -> tuple[int, str]:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return -1, ""
    return result.returncode, (result.stdout + result.stderr)


def find_proton_experimental() -> Path | None:
    """`Proton - Experimental/proton` under any Steam library, or None."""
    for root in STEAM_ROOTS:
        if not root.is_dir():
            continue
        for candidate in root.glob("steamapps/common/Proton - Experimental/proton"):
            if candidate.exists():
                return candidate
        # Library folders live elsewhere; their paths are listed in the file.
        vdf = root / "steamapps" / "libraryfolders.vdf"
        for line in _read(vdf).splitlines():
            if '"path"' not in line:
                continue
            parts = line.split('"')
            if len(parts) < 4:
                continue
            library = Path(parts[3].replace("\\\\", "/"))
            candidate = library / "steamapps" / "common" / "Proton - Experimental" / "proton"
            if candidate.exists():
                return candidate
    return None


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def wineprefix() -> Path:
    """The prefix `linux/common.sh` uses: WINEPREFIX from linux.env, else the
    layer's default under the XDG data directory."""
    env_file = HOME / ".config" / "nocx" / "linux.env"
    for line in _read(env_file).splitlines():
        if line.startswith("WINEPREFIX="):
            raw = line.split("=", 1)[1].strip().strip("\"'")
            return Path(os.path.expandvars(raw.replace("$HOME", str(HOME))))
    data = os.environ.get("XDG_DATA_HOME") or str(HOME / ".local" / "share")
    return Path(data) / "nocx" / "pfx"


def has_native_d3dcompiler() -> bool:
    """A real Microsoft d3dcompiler_47.dll, not Wine's builtin stub.

    Reads the one path `linux/common.sh` reads (`nocx_wine_system32_dir`:
    `$WINEPREFIX/pfx/drive_c/windows/system32`), so this check and the layer
    can never disagree. The file must be at least 1 MB: Wine's builtin is a
    few hundred KB and would leave host ray tracing off without saying so.
    """
    dll = wineprefix() / "pfx" / "drive_c" / "windows" / "system32" / "d3dcompiler_47.dll"
    try:
        return dll.is_file() and dll.stat().st_size >= 1_000_000
    except OSError:
        return False


def check_umu_run() -> Check:
    path = shutil.which("umu-run")
    if path:
        return Check("umu-run", "umu-run", True, "Found.", detail=path)
    package = package_for("umu-run")
    command = install_command(["umu-run"]) if package else None
    return Check(
        "umu-run",
        "umu-run",
        False,
        "Not installed. It starts the game with the right Proton runtime.",
        fix=command,
        manual=None if command else "Install umu-launcher from your distro or https://github.com/Open-Wine-Components/umu-launcher",
        needs_sudo=bool(command and command.startswith("sudo")),
    )


def check_winetricks() -> Check:
    path = shutil.which("winetricks")
    if path:
        return Check("winetricks", "winetricks", True, "Found.", detail=path)
    package = package_for("winetricks")
    command = install_command(["winetricks"]) if package else None
    return Check(
        "winetricks",
        "winetricks",
        False,
        "Not installed. It installs the DirectX compiler the game needs for ray tracing.",
        fix=command,
        manual=None if command else "Install winetricks from your distro.",
        needs_sudo=bool(command and command.startswith("sudo")),
    )


def check_proton() -> Check:
    found = find_proton_experimental()
    if found:
        return Check("proton", "Proton Experimental", True, "Found.", detail=str(found))
    return Check(
        "proton",
        "Proton Experimental",
        False,
        "Not found. This build was tested only with Proton Experimental; other Proton "
        "versions start the game but were not measured.",
        manual="In Steam: Settings > Compatibility, tick 'Enable Steam Play for all titles', "
        "then Library > Proton Experimental > Install. Restart Steam afterwards.",
    )


def check_gpu_driver() -> Check:
    """A real GPU through Vulkan, not a CPU rasteriser."""
    code, output = _run(["vulkaninfo", "--summary"])
    if code != 0 or not output:
        return Check(
            "gpu",
            "Graphics driver",
            False,
            "Could not read the graphics driver (vulkaninfo is missing or failed).",
            fix=install_command(["vulkaninfo"]),
            manual="Install your GPU's Vulkan driver, then log in again.",
            needs_sudo=True,
        )
    names = [line.split("=", 1)[1].strip() for line in output.splitlines() if line.strip().startswith("deviceName")]
    real = [n for n in names if n and "llvmpipe" not in n and "lavapipe" not in n]
    if real:
        return Check("gpu", "Graphics driver", True, "Found.", detail=real[0])
    return Check(
        "gpu",
        "Graphics driver",
        False,
        "Only a software renderer was found, so the game would run on the CPU.",
        fix=install_command(["vulkan"]),
        manual="Install your GPU's Vulkan driver (mesa-vulkan-drivers on Debian/Ubuntu), "
        "then log in again.",
        needs_sudo=True,
    )


def check_prefix() -> Check:
    """The prefix `linux/common.sh` actually runs the game in.

    That script exports `WINEPREFIX` and then reads everything from
    `$WINEPREFIX/pfx`, so a `WINEPREFIX` that exists but has no `pfx` inside
    is not usable, and one that has `system.reg` only at the top level is a
    different prefix than the one the game gets.
    """
    prefix = wineprefix()
    registry = prefix / "pfx" / "system.reg"
    if registry.is_file():
        return Check("prefix", "Wine prefix", True, "Ready.", detail=str(prefix))
    if prefix.is_dir():
        return Check(
            "prefix",
            "Wine prefix",
            False,
            f"{prefix} exists but has no pfx/ inside it, and that is the folder "
            "the game runs in.",
            fix="bash linux/setup.sh",
        )
    return Check(
        "prefix",
        "Wine prefix",
        False,
        "Not set up yet. The prefix is the Windows folder the game runs inside.",
        fix="bash linux/setup.sh",
        manual=None,
    )


def check_d3dcompiler() -> Check:
    if has_native_d3dcompiler():
        return Check("d3dcompiler", "d3dcompiler_47", True, "Native Microsoft DLL installed.")
    return Check(
        "d3dcompiler",
        "d3dcompiler_47",
        False,
        "The native Microsoft DLL is missing, so ray tracing stays off. The game still "
        "runs without it.",
        fix="bash linux/setup.sh --force-d3dcompiler",
        manual=None,
        blocks_play=False,
    )


def run_all() -> list[Check]:
    """Every check, in the order the user reads them."""
    return [
        check_umu_run(),
        check_winetricks(),
        check_proton(),
        check_gpu_driver(),
        check_prefix(),
        check_d3dcompiler(),
    ]


def blocking(checks: list[Check]) -> list[Check]:
    return [c for c in checks if c.blocks_play and not c.passed]


def install_plan(checks: list[Check]) -> list[tuple[str, str, bool]]:
    """What Install would run, as (what, command, needs sudo), for the review
    panel. Only commands that can actually be built are listed; anything else
    is shown as a manual step instead."""
    plan: list[tuple[str, str, bool]] = []
    packages = [c.key for c in checks if not c.passed and c.key in ("umu-run", "winetricks")]
    command = install_command(packages)
    if command:
        spec = PACKAGE_MANAGERS[detect_package_manager() or "apt"]
        if spec["refresh"]:
            plan.append(("Refresh the package list", spec["refresh"], True))
        names = [spec["packages"][p] for p in packages]
        plan.append(("Install " + ", ".join(names), command, True))
    for check in checks:
        if check.passed or check.key in ("umu-run", "winetricks"):
            continue
        if check.fix:
            plan.append((check.title, check.fix, check.needs_sudo))
    return plan
