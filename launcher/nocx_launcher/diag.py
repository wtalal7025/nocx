"""The launcher's own record of what it decided, and why.

Why this exists: when Tester #1's Play button stayed grey there was no
record of the reason anywhere. The only evidence was the bottom-left status
label, and his screenshot was cropped just above it. Everything the launcher
concluded had to be reconstructed from a partial image.

Every decision the launcher makes is appended here, so "why is Play disabled"
becomes a question answered by reading one file instead of asking the user
for another screenshot.

Nothing in this module may raise. A launcher that cannot write its log must
still start the game, so every failure is swallowed after one attempt to say
so on stderr.
"""

from __future__ import annotations

import datetime
import sys
from pathlib import Path

# The log lives beside the layer's own data, which is already the one
# directory the launcher is expected to own and write.
LOG_PATH = Path.home() / ".local" / "share" / "nocx" / "launcher.log"

# One run's worth of lines is small; the cap only stops a launcher left open
# for days from growing without bound.
MAX_BYTES = 512 * 1024
KEEP_BYTES = 256 * 1024


def _rotate(path: Path) -> None:
    """Keep the newest KEEP_BYTES of the log, dropping whatever is older."""
    try:
        size = path.stat().st_size
    except OSError:
        return
    if size <= MAX_BYTES:
        return
    try:
        with path.open("rb") as handle:
            handle.seek(size - KEEP_BYTES)
            tail = handle.read()
        # Cut at the first newline so the file starts on a whole line rather
        # than mid-timestamp.
        newline = tail.find(b"\n")
        if newline != -1:
            tail = tail[newline + 1 :]
        path.write_bytes(tail)
    except OSError:
        pass


def line(text: str) -> None:
    """Append one timestamped line. Never raises."""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        _rotate(LOG_PATH)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with LOG_PATH.open("a", encoding="utf-8", errors="replace") as handle:
            handle.write(f"{stamp} {text}\n")
    except (OSError, ValueError) as error:
        # A missing log must never stop the launcher. Say it once on stderr
        # and carry on; the game starting matters more than the record.
        try:
            print(f"nocx launcher: could not write {LOG_PATH}: {error}", file=sys.stderr)
        except Exception:
            pass


def section(title: str) -> None:
    """A blank line and a header, so a run is readable in the file."""
    line("")
    line(f"--- {title} ---")


def run_start() -> None:
    """Mark a fresh run, so consecutive launches stay distinguishable."""
    line("")
    line("=" * 60)
    line("launcher starting")


def record_install(install) -> None:
    """Every path discovery looked at, which one won, and what is missing."""
    section("install discovery")
    for path in getattr(install, "tried", ()):
        line(f"tried: {path}")
    if install.root is None:
        line("result: NO install root found")
    else:
        line(f"result: root={install.root}")
    line(f"run_script: {install.run_script}")
    line(f"settings_ini: {install.settings_ini}")
    line(f"game exe: {install.exe}")
    if install.missing:
        for item in install.missing:
            line(f"MISSING: {item}")
    else:
        line("install.ok = True (nothing missing)")
    line(f"install.ok = {install.ok}")


def record_checks(checks) -> None:
    """Every prereq check with its verdict."""
    section("requirement checks")
    for check in checks:
        verdict = "ok  " if check.passed else "MISS"
        line(f"[{verdict}] {check.key}: {check.title} - {check.why}")
        if not check.passed:
            blocks = "blocks Play" if check.blocks_play else "optional"
            line(f"         {blocks}")
            if check.manual:
                line(f"         to do by hand: {check.manual}")


def record_gate(install_ok: bool, prereqs_ready: bool, play_enabled: bool, summary: str) -> None:
    """The final decision, and which of the two conditions failed."""
    section("Play gate")
    line(f"install.ok    = {install_ok}")
    line(f"prereqs_ready = {prereqs_ready}")
    line(f"PLAY ENABLED  = {play_enabled}")
    if not play_enabled:
        reasons = []
        if not install_ok:
            reasons.append("the install was not found or is incomplete")
        if not prereqs_ready:
            reasons.append("a blocking requirement is missing")
        line("blocked by: " + "; ".join(reasons))
    line(f"status line: {summary}")
