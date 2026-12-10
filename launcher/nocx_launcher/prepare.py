"""Prepare: the game's pipelines made before play, with a timer.

The game writes `preload-progress.txt` in its pipeline folder about once a
second while `NOCX_PRELOAD=play` (or `exit`) holds it at its menu
(`crates/nocx-gpu/src/pipeline/make.rs`). The format is VictoryArch's
launcher's (`version=1`, then `key=value` lines), so either reads it:

    version=1
    state=compiling|loading|flushing|done
    made=<n> of=<n> compiled=<n> loaded=<n> blobs_queued=<n> elapsed_ms=<n>

A start is prepared once per layer build and driver: the marker keeps the
last 32 identities, so switching back to a build does not prepare again.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from . import systeminfo

FILE = "preload-progress.txt"
PIPELINE_DIR = systeminfo.DATA_DIR / "cache" / "pipelines"
MARKER = systeminfo.DATA_DIR / "prepared.txt"
KEEP = 32

# No change of the file for this long while the game runs: Prepare is given up.
STALL_S = 120.0
# No estimate before this share of `of` is made: the first pass (boot,
# translation) cannot be timed from its counts. VictoryArch's cold profile:
# about 3,000 made in the first 410 s, then 54,000 in one minute.
MAIN_PHASE = 0.3
ROUGH_AFTER_S = 5.0
MAIN_SPAN_S = 10.0

# The Vulkan driver whose cache UUID the pipeline blobs are made for: a new
# Mesa makes every blob stale, so its file is part of the identity.
_DRIVERS = (
    Path("/usr/lib/x86_64-linux-gnu/libvulkan_radeon.so"),
    Path("/usr/lib64/libvulkan_radeon.so"),
    Path("/usr/lib/libvulkan_radeon.so"),
)


@dataclass
class Progress:
    state: str = "other"
    made: int = 0
    of: int = 0
    compiled: int = 0
    loaded: int = 0
    blobs_queued: int = 0
    elapsed_ms: int = 0


def parse(text: str) -> Progress | None:
    """The file's text, or None without a `version` line. Unknown keys are
    skipped and a missing number is 0, so a newer game still reads."""
    progress = Progress()
    has_version = False
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if not sep:
            continue
        key, value = key.strip(), value.strip()
        if key == "version":
            has_version = True
        elif key == "state":
            progress.state = value
        elif key in ("made", "of", "compiled", "loaded", "blobs_queued", "elapsed_ms"):
            try:
                setattr(progress, key, int(value))
            except ValueError:
                pass
    return progress if has_version else None


def read() -> Progress | None:
    try:
        return parse((PIPELINE_DIR / FILE).read_text(encoding="utf-8"))
    except OSError:
        return None


def clear() -> None:
    """Forget an earlier run's file, so its `done` is not taken for this one's."""
    for name in (FILE, FILE + ".tmp"):
        try:
            (PIPELINE_DIR / name).unlink()
        except OSError:
            pass


class Tracker:
    """Time left, phased because the curve is no line (see `MAIN_PHASE`)."""

    def __init__(self) -> None:
        self.main_from: tuple[float, int] | None = None
        self.stage_from: tuple[float, int, str] | None = None
        self.last: tuple[float, int] | None = None
        self.of_last: int | None = None

    def push(self, now: float, p: Progress) -> None:
        if self.of_last != p.of:
            # A new total moves the phase line: measured again from here.
            self.of_last = p.of
            self.main_from = None
        if self.stage_from is None or self.stage_from[2] != p.state:
            self.stage_from = (now, p.made, p.state)
        if self.main_from is None and p.of > 0 and p.made >= MAIN_PHASE * p.of:
            self.main_from = (now, p.made)
        self.last = (now, p.made)

    @staticmethod
    def _rate(start: tuple[float, int] | None, last: tuple[float, int] | None, span: float) -> float | None:
        if start is None or last is None:
            return None
        dt, dm = last[0] - start[0], last[1] - start[1]
        return dm / dt if dt >= span and dm > 0 else None

    def left_s(self, p: Progress) -> tuple[float | None, bool]:
        """Seconds left and whether it is only the rough first estimate."""
        remaining = max(p.of - p.made, 0)
        rate = self._rate(self.main_from, self.last, MAIN_SPAN_S)
        if rate:
            return remaining / rate, False
        stage = self.stage_from[:2] if self.stage_from else None
        rough = self._rate(stage, self.last, ROUGH_AFTER_S)
        return (remaining / rough, True) if rough else (None, True)


def mmss(seconds: float) -> str:
    seconds = max(int(seconds), 0)
    return f"{seconds // 60}:{seconds % 60:02d}"


def cells(p: Progress | None, elapsed_s: float, left: tuple[float | None, bool]) -> dict[str, str]:
    """The four timer cells: phase, pipeline counts, elapsed, time left."""
    if p is None:
        return {"phase": "Starting the game", "count": "—", "elapsed": mmss(elapsed_s), "left": "—"}
    phase = {
        "compiling": "Compiling",
        "loading": "Loading from cache",
        "flushing": "Writing the cache",
        "done": "Ready",
    }.get(p.state, "Preparing")
    seconds, rough = left
    if p.state == "done":
        remaining = "0:00"
    elif p.state == "flushing":
        remaining = "a moment"
    elif seconds is None:
        remaining = "estimating…"
    else:
        remaining = f"{'about ' if rough else ''}{mmss(seconds)}"
    return {"phase": phase, "count": f"{p.made:,} / {p.of:,}", "elapsed": mmss(elapsed_s), "left": remaining}


def fraction(p: Progress | None) -> float:
    if p is None or p.of <= 0:
        return 0.0
    return min(p.made / p.of, 1.0)


def nocx_exe(root: Path | None) -> Path | None:
    """The layer exe `linux/run.sh` starts: a source build's, else the package's."""
    if root is None:
        return None
    for candidate in (root / "target" / "x86_64-pc-windows-msvc" / "release" / "nocx.exe", root / "bin" / "nocx.exe"):
        if candidate.is_file():
            return candidate
    return None


def identity(root: Path | None) -> str | None:
    """The layer exe's SHA-256 with the Vulkan driver's size and time: what
    the pipeline cache is good for. None without an exe."""
    exe = nocx_exe(root)
    if exe is None:
        return None
    digest = hashlib.sha256()
    try:
        with exe.open("rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                digest.update(block)
    except OSError:
        return None
    for driver in _DRIVERS:
        try:
            st = driver.stat()
        except OSError:
            continue
        digest.update(f"{driver}:{st.st_size}:{st.st_mtime_ns}".encode())
        break
    return digest.hexdigest()


def prepared(ident: str | None) -> bool:
    if ident is None:
        return True
    try:
        return ident in MARKER.read_text(encoding="utf-8").split()
    except OSError:
        return False


def mark(ident: str | None) -> None:
    """Remember `ident` as prepared, the newest first, at most `KEEP`."""
    if ident is None:
        return
    try:
        known = [line for line in MARKER.read_text(encoding="utf-8").split() if line != ident]
    except OSError:
        known = []
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    tmp = MARKER.with_suffix(".tmp")
    tmp.write_text("\n".join([ident, *known][:KEEP]) + "\n", encoding="utf-8")
    os.replace(tmp, MARKER)
