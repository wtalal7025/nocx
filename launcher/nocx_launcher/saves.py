"""Install a save pack into the title's data folder.

The layer keeps a title's files under `<data>/<TITLEID>/`, with saves in
`saves/` and the title's own settings in `storage/`
(`apps/nocx/src/run.rs` builds the storage folder as
`<data>/<TITLEID>/storage`, and `Title::saves()` is its sibling).

A pack is a zip holding one or more slot folders (`SARC0000~...`,
`Player~...`) and optionally a `storage/` tree. Installing one places the
slots where the title looks for them and, when the user already has a save,
moves the existing folders aside first so nothing is lost.

Nothing here raises: every failure comes back as a message the launcher can
show, and a pack that holds no slot folder is refused before anything is
written.
"""

from __future__ import annotations

import re
import shutil
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

# A slot folder in a pack: `SARC0000~f3a9b4e1a0576c96`, or `Player~...`.
SLOT_DIR = re.compile(r"^(SARC\d+|Player)~")

# Where the title reads a slot from, under the title's own folder. The path
# and the id suffix are the console's layout: a fixed save-container path,
# then a GUID whose last 8 hex digits are the title id in lowercase.
SAVE_CONTAINER = "saves/0009000000000001"


@dataclass
class InstallResult:
    """What an install did, or why it did nothing.

    `ok` is False for every refusal and failure; `message` is always safe to
    show. `backup` is set only when an existing save was moved aside.
    """

    ok: bool
    message: str
    backup: Path | None = None
    slots: int = 0


def pack_path() -> Path:
    """The starter pack shipped beside this module."""
    return Path(__file__).resolve().parent / "presets" / "starter-saves.zip"


def title_folder(data_dir: Path, title_id: str) -> Path:
    """`<data>/<TITLEID>`, where the layer keeps this title's files."""
    return data_dir / title_id


def _slot_dirs(names: list[str]) -> list[str]:
    """The slot folder names in a zip listing, without duplicates.

    A slot is a directory, so its name appears once per member beneath it. A
    pack may hold slots at its top level or under a `saves/` folder, so the
    slot is the path component that matches, wherever it sits - the first
    matching component of each member.
    """
    found: list[str] = []
    for name in names:
        parts = [p for p in name.split("/") if p]
        # Only a directory counts: a file named like a slot is not one.
        if name.endswith("/"):
            candidates = parts
        else:
            candidates = parts[:-1]
        for part in candidates:
            if SLOT_DIR.match(part):
                if part not in found:
                    found.append(part)
                break
    return found


def _slot_prefix(name: str, slot: str) -> str | None:
    """The path inside the zip that `slot` starts at, or None.

    Returns everything up to and including the slot folder, so the remainder
    is the slot's own relative layout.
    """
    parts = name.split("/")
    for index, part in enumerate(parts):
        if part == slot:
            return "/".join(parts[: index + 1]) + "/"
    return None


def _has_storage(names: list[str]) -> bool:
    """Whether the pack carries a `storage/` tree at its top level."""
    return any(name == "storage/" or name.startswith("storage/") for name in names)


def describe(data_dir: Path, title_id: str | None) -> str:
    """A one-line description of the save currently in place."""
    if not title_id:
        return "The game has not been found yet, so its save folder is unknown."
    folder = title_folder(data_dir, title_id)
    saves = folder / "saves"
    if not saves.is_dir():
        return f"No save yet. A pack would be installed into {folder}."
    try:
        slots = sorted(p.name for p in saves.rglob("*") if p.is_dir() and SLOT_DIR.match(p.name))
    except OSError as error:
        return f"The save folder could not be read: {error}"
    if not slots:
        return f"The save folder {saves} holds no save slots."
    return f"{len(slots)} save slot(s) in {saves}."


def install(pack: Path, data_dir: Path, title_id: str | None) -> InstallResult:
    """Install `pack` for `title_id`, backing up any save already there.

    Refuses, writing nothing, when the title id is unknown, the pack is
    missing or unreadable, or the pack holds no slot folder.
    """
    if not title_id:
        return InstallResult(
            False,
            "The game was not found, so its save folder is unknown. "
            "Pick the game folder first, then install the pack.",
        )

    try:
        if not pack.is_file():
            return InstallResult(False, f"The save pack is missing: {pack}")
        archive = zipfile.ZipFile(pack)
    except (OSError, zipfile.BadZipFile) as error:
        return InstallResult(False, f"The save pack could not be opened: {error}")

    with archive:
        names = archive.namelist()
        slots = _slot_dirs(names)
        if not slots:
            return InstallResult(
                False,
                "That pack holds no save slots (expected folders named "
                "SARC...~ or Player~). Nothing was changed.",
            )
        has_storage = _has_storage(names)

        here = title_folder(data_dir, title_id)
        # Move what is there aside before writing anything, so a failure
        # halfway through still leaves the original save recoverable.
        backup: Path | None = None
        for part in ("saves", "storage"):
            existing = here / part
            if not existing.exists():
                continue
            if backup is None:
                backup = data_dir / f"save-backup-{datetime.now():%Y%m%d-%H%M%S}"
                try:
                    backup.mkdir(parents=True, exist_ok=True)
                except OSError as error:
                    return InstallResult(False, f"Could not create a backup folder: {error}")
            try:
                shutil.move(str(existing), str(backup / part))
            except (OSError, shutil.Error) as error:
                return InstallResult(False, f"Could not back up the current save: {error}")

        container = here / SAVE_CONTAINER / f"00000000-0000-0000-0000-0000{title_id.lower()}"
        try:
            container.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            return InstallResult(False, f"Could not create the save folder: {error}")

        written = 0
        for slot in slots:
            # Every member under this slot, with the path up to the slot
            # folder stripped so the slot's own layout is preserved.
            members: list[tuple[str, str]] = []
            for name in names:
                if name.endswith("/"):
                    continue
                prefix = _slot_prefix(name, slot)
                if prefix is None or not name.startswith(prefix):
                    continue
                members.append((name, name[len(prefix):]))
            if not members:
                continue
            try:
                for member, relative in members:
                    if not relative:
                        continue
                    target = container / slot / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(member) as source, open(target, "wb") as out:
                        shutil.copyfileobj(source, out)
            except (OSError, zipfile.BadZipFile) as error:
                return InstallResult(
                    False,
                    f"Installing {slot} failed: {error}. "
                    + (f"The previous save is in {backup}." if backup else ""),
                    backup=backup,
                )
            written += 1

        if has_storage:
            try:
                storage = here / "storage"
                storage.mkdir(parents=True, exist_ok=True)
                for member in names:
                    if member.endswith("/") or not member.startswith("storage/"):
                        continue
                    target = storage / member[len("storage/"):]
                    if not target.name:
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(member) as source, open(target, "wb") as out:
                        shutil.copyfileobj(source, out)
            except (OSError, zipfile.BadZipFile) as error:
                return InstallResult(
                    False,
                    f"The title's settings could not be installed: {error}. "
                    + (f"The previous save is in {backup}." if backup else ""),
                    backup=backup,
                )

    kept = f" The previous save was moved to {backup}." if backup else ""
    return InstallResult(
        True,
        f"Installed {written} save slot(s)"
        + (" and the title's settings" if has_storage else "")
        + f" into {here}.{kept}",
        backup=backup,
        slots=written,
    )
