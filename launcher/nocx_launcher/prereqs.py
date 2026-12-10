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

OS_RELEASE = Path("/etc/os-release")

# `ID` / `ID_LIKE` -> the package manager that family's packages come from.
# `ID_LIKE` is the fallback when `ID` is a derivative (PikaOS is `ID_LIKE=debian`).
FAMILY_BY_ID = {
    "debian": "apt",
    "ubuntu": "apt",
    "linuxmint": "apt",
    "pop": "apt",
    "elementary": "apt",
    "kali": "apt",
    "raspbian": "apt",
    "pika": "apt",
    "fedora": "dnf",
    "rhel": "dnf",
    "centos": "dnf",
    "rocky": "dnf",
    "almalinux": "dnf",
    "nobara": "dnf",
    "arch": "pacman",
    "manjaro": "pacman",
    "endeavouros": "pacman",
    "garuda": "pacman",
    "cachyos": "pacman",
    "opensuse": "zypper",
    "opensuse-tumbleweed": "zypper",
    "opensuse-leap": "zypper",
    "sles": "zypper",
}

# Distros whose root filesystem is not writable by the package manager, so
# `sudo <manager> install` cannot work no matter which manager is on PATH.
# Each says how the system actually installs packages.
IMMUTABLE_IDS = {
    "bazzite": "rpm-ostree",
    "fedora-silverblue": "rpm-ostree",
    "fedora-kinoite": "rpm-ostree",
    "fedora-iot": "rpm-ostree",
    "fedora-astral": "rpm-ostree",
    "steamos": "steamos",
    "holoiso": "steamos",
    "chimera": "apk",
    "vanilla": "apk",
}


@dataclass(frozen=True)
class Distro:
    """What `/etc/os-release` says, and what it means for installing.

    `family` is the package manager whose package names apply, or None when
    the file names nothing this launcher knows.
    """

    id: str = ""
    id_like: tuple[str, ...] = ()
    pretty: str = ""
    family: str | None = None
    immutable: str | None = None
    immutable_reason: str = ""


def read_os_release(path: Path | None = None) -> dict[str, str]:
    """`/etc/os-release` as a dict, or empty when it cannot be read."""
    values: dict[str, str] = {}
    try:
        text = (path or OS_RELEASE).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, raw = line.partition("=")
        values[key.strip()] = raw.strip().strip("\"'")
    return values


def detect_distro(path: Path | None = None) -> Distro:
    """The running distro, from `/etc/os-release`.

    The launcher used to pick a package manager by asking which one is on
    PATH. That is wrong twice over: several are installed side by side on many
    systems, and on an immutable distro the one on PATH cannot install
    anything. The distro names its own family, so read that.

    `path` is resolved at call time rather than as a default argument, so a
    caller (or a check) can point it at another file without reimporting.
    """
    values = read_os_release(path)
    ident = values.get("ID", "").lower()
    id_like = tuple(part.lower() for part in values.get("ID_LIKE", "").split() if part)
    pretty = values.get("PRETTY_NAME", "") or ident

    family = FAMILY_BY_ID.get(ident)
    if family is None:
        for parent in id_like:
            family = FAMILY_BY_ID.get(parent)
            if family is not None:
                break

    immutable = IMMUTABLE_IDS.get(ident)
    reason = ""
    if immutable is None and Path("/run/ostree-booted").exists():
        immutable = "rpm-ostree"
        reason = "/run/ostree-booted exists, so the root filesystem is an ostree image."
    elif immutable is not None:
        reason = f"{pretty} is an immutable system: its package manager cannot write to the root filesystem."

    return Distro(
        id=ident,
        id_like=id_like,
        pretty=pretty,
        family=family,
        immutable=immutable,
        immutable_reason=reason,
    )


# The package manager each distro family uses, and the packages that provide
# each tool. The package names are the same across these families except
# where noted; `None` means "no package, install it another way".
#
# This build supports AMD cards, so the Vulkan driver package is the Radeon
# one on every family that splits it by vendor.
PACKAGE_MANAGERS = {
    "apt": {
        "label": "Debian / Ubuntu / PikaOS",
        "install": "sudo apt install -y {packages}",
        "refresh": "sudo apt update",
        "packages": {
            "umu-run": "umu-launcher",
            "winetricks": "winetricks",
            "vulkan": "mesa-vulkan-drivers",
            "vulkaninfo": "vulkan-tools",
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
            # Arch splits the driver per vendor; this is the Radeon one.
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


def detect_package_manager(path: Path | None = None) -> str | None:
    """The package manager that applies to this distro, or None.

    Only what `/etc/os-release` names is trusted. A manager being installed
    does not mean it is the one that owns the system: SteamOS ships pacman
    and cannot use it, and a distro this launcher does not recognise is given
    no command at all rather than a plausible one. It used to take the first
    of apt/dnf/pacman/zypper found on PATH, which handed `sudo apt` to systems
    where apt does not exist.
    """
    distro = detect_distro(path)
    if distro.immutable is not None:
        # An immutable system may have a manager on PATH that cannot install;
        # the family is still right for naming packages in a manual step.
        return distro.family
    return distro.family


def package_for(tool: str, path: Path | None = None) -> str | None:
    """The package that provides `tool` on this distro, or None."""
    manager = detect_package_manager(path)
    if manager is None:
        return None
    return PACKAGE_MANAGERS[manager]["packages"].get(tool)


def install_command(packages: list[str], path: Path | None = None) -> str | None:
    """The exact command that installs `packages`, or None when there is none.

    None covers three cases the user must be told about rather than given a
    command for: an unknown distro, a package with no name here, and an
    immutable system whose package manager cannot write to the root.
    """
    distro = detect_distro(path)
    if distro.immutable is not None:
        return None
    manager = detect_package_manager(path)
    if manager is None or not packages:
        return None
    spec = PACKAGE_MANAGERS[manager]
    names = [package_for(p, path) for p in packages]
    if any(name is None for name in names):
        return None
    return spec["install"].format(packages=" ".join(names))


def manual_step(tool: str, path: Path | None = None) -> str:
    """What to tell a user this launcher has no working command for."""
    distro = detect_distro(path)
    package = package_for(tool, path)
    if distro.immutable == "rpm-ostree" and package:
        return (
            f"{distro.pretty} installs packages as a system layer, so the launcher "
            f"cannot run it for you. Run `rpm-ostree install {package}` and reboot, "
            "or install it from your software centre."
        )
    if distro.immutable == "steamos" and package:
        return (
            f"{distro.pretty} has a read-only system partition, so the launcher "
            f"cannot install {package}. Use your software centre, or the Flatpak "
            "build, rather than pacman."
        )
    if distro.immutable and package:
        return f"{distro.pretty}: install {package} with {distro.immutable}, which the launcher cannot run for you."
    if distro.immutable:
        return f"{distro.immutable_reason} Install it from your software centre."
    if distro.family is None:
        return (
            f"This system is not one the launcher recognises (ID={distro.id or 'unknown'}), "
            "so it will not guess a package manager. Install it your own way."
        )
    if package is None:
        return f"Your distro has no package name for this; install it your own way."
    return f"Install {package} with your package manager."


def _fix_or_manual(tool: str, packages: list[str]) -> tuple[str | None, str | None]:
    """The command that installs `tool`, and what to say when there is none."""
    command = install_command(packages)
    return command, (None if command else manual_step(tool))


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
    command, manual = _fix_or_manual("umu-run", ["umu-run"])
    return Check(
        "umu-run",
        "umu-run",
        False,
        "Not installed. It starts the game with the right Proton runtime.",
        fix=command,
        manual=manual,
        needs_sudo=bool(command and command.startswith("sudo")),
    )


def check_winetricks() -> Check:
    path = shutil.which("winetricks")
    if path:
        return Check("winetricks", "winetricks", True, "Found.", detail=path)
    command, manual = _fix_or_manual("winetricks", ["winetricks"])
    return Check(
        "winetricks",
        "winetricks",
        False,
        "Not installed. It installs the DirectX compiler the game needs for ray tracing.",
        fix=command,
        manual=manual,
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
        command, manual = _fix_or_manual("vulkaninfo", ["vulkaninfo"])
        return Check(
            "gpu",
            "Graphics driver",
            False,
            "Could not read the graphics driver (vulkaninfo is missing or failed).",
            fix=command,
            manual=manual or "Install your GPU's Vulkan driver, then log in again.",
            needs_sudo=bool(command and command.startswith("sudo")),
        )
    names = [line.split("=", 1)[1].strip() for line in output.splitlines() if line.strip().startswith("deviceName")]
    real = [n for n in names if n and "llvmpipe" not in n and "lavapipe" not in n]
    if real:
        return Check("gpu", "Graphics driver", True, "Found.", detail=real[0])
    command, manual = _fix_or_manual("vulkan", ["vulkan"])
    return Check(
        "gpu",
        "Graphics driver",
        False,
        "Only a software renderer was found, so the game would run on the CPU.",
        fix=command,
        manual=manual or "Install your GPU's Vulkan driver, then log in again.",
        needs_sudo=bool(command and command.startswith("sudo")),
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
    # No command means the launcher has no way to install here: an unknown
    # distro, or an immutable one whose package manager cannot write to the
    # root. It used to fall back to `apt` and show a command that could not
    # work on the user's machine.
    if command:
        manager = detect_package_manager()
        spec = PACKAGE_MANAGERS[manager] if manager else None
        if spec and spec["refresh"]:
            plan.append(("Refresh the package list", spec["refresh"], True))
        names = [package_for(p) for p in packages]
        plan.append(("Install " + ", ".join(n for n in names if n), command, True))
    for check in checks:
        if check.passed or check.key in ("umu-run", "winetricks"):
            continue
        if check.fix:
            plan.append((check.title, check.fix, check.needs_sudo))
    return plan
