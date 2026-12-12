"""Whether the game is already running, so PLAY never starts a second copy.

Wine keeps the Windows command line in `/proc/<pid>/cmdline`, so a running
layer shows as a process whose first argument ends in `nocx.exe` (with the
`Z:\\...` path the batch file passes). Anything of ours that is not the
layer, such as this launcher or `run.sh`, does not match.
"""

from __future__ import annotations

import os
import signal
from pathlib import Path

_NAME = "nocx.exe"


def _argv0(pid: str) -> str | None:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return None
    first = raw.split(b"\0", 1)[0].decode("utf-8", "replace")
    return first or None


def game_pids() -> list[int]:
    """Live processes of the layer, this user's only."""
    uid = os.getuid()
    found = []
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
        except OSError:
            continue
        argv0 = _argv0(entry.name)
        if argv0 and argv0.replace("\\", "/").rsplit("/", 1)[-1].lower() == _NAME:
            found.append(int(entry.name))
    return found


def stop(pids: list[int]) -> None:
    """Ask the layer to end (SIGTERM). Wine turns it into a process exit, the
    run script then cleans up after it."""
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
