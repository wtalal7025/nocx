#!/usr/bin/env python3
"""Click the title's profile picker so an unattended run reaches gameplay.

The picker waits for a left mouse click: pad input does nothing on it (a run
with 18 scripted A presses stayed on it), so a measurement set that nobody
plays sits at 11 draws/frame and reports no heavy scene. This reads play.log
and, while the title is still on the picker (under `--picker-draws`
draws/frame), moves the pointer to the middle of the game's own X window and
clicks. It stops as soon as the log shows a heavy scene, so no click is sent
into gameplay.

The click goes through XTEST, which needs no window manager cooperation
beyond the window being on the root. The window is found by name (`nocx`),
not by a fixed position: it was seen at x=2588 on a 5120x1440 root and at
x=-396 before that.

Usage:
  python3 tools/perf_click.py --log LOG [--min-draws 3000]
                             [--picker-draws 200] [--interval 5]
                             [--timeout 180] [--max-clicks 40]

Exit codes: 0 a heavy scene was seen; 1 the timeout passed without one; 2 the
log or the window was not there.
"""

from __future__ import annotations

import argparse
import calendar
import re
import sys
import time

from Xlib import X, display
from Xlib.ext import xtest

ANSI = re.compile(r"\x1b\[[0-9;]*m")

# `<iso-stamp> ... <fps> fps, <ms> ms/frame (...), <draws> draws/frame`
FPS = re.compile(
    r"(?P<stamp>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}).*?"
    r"(?P<fps>[\d.]+) fps,\s*(?P<ms>[\d.]+) ms/frame\s*\(.*?\),\s*"
    r"(?P<draws>\d+) draws/frame"
)


def last_draws(path: str, since: float) -> int | None:
    """The draws/frame of the newest frame line written at or after `since`.

    `linux/run.sh` truncates play.log at line 525, and it does that only after
    its own setup, so for the first moments of a run the file still holds the
    previous run's lines. Reading those reports the last run's heavy scene and
    the clicker stops before it has clicked anything. Only a frame line whose
    timestamp is at or after the run's start is this run's.

    Returns None when the log has no such line yet: that means "no frame seen
    yet", never "0 draws".
    """
    try:
        with open(path, "r", errors="replace") as handle:
            tail = handle.readlines()[-400:]
    except OSError:
        return None
    for line in reversed(tail):
        match = FPS.search(ANSI.sub("", line))
        if not match:
            continue
        try:
            stamp = calendar.timegm(
                time.strptime(match.group("stamp"), "%Y-%m-%dT%H:%M:%S")
            )
        except (ValueError, OverflowError):
            # No parsable timestamp: do not trust the line.
            continue
        if stamp >= since:
            return int(match.group("draws"))
    return None


def game_window(d: display.Display):
    """The game's own window: the largest viewable one named for nocx."""
    screen = d.screen(0)
    found = []

    def walk(window):
        try:
            name = window.get_wm_name() or ""
            if "nocx" in name:
                geometry = window.get_geometry()
                if window.get_attributes().map_state == 2:
                    found.append((geometry.width * geometry.height, window, geometry))
            for child in window.query_tree().children:
                walk(child)
        except Exception:
            pass

    walk(screen.root)
    if not found:
        return None
    _, window, geometry = max(found, key=lambda item: item[0])
    return window, geometry


def move_pointer(d: display.Display, root, x: int, y: int) -> bool:
    """Put the pointer at (x, y) and say whether it really went there.

    `xtest.fake_input(MotionNotify)` is silently dropped on Xwayland: the
    pointer stays where it was, the click then lands on whatever is under
    that stale position, and a run that is supposed to click the picker
    clicks nothing at all. That is what made 3 of 11 sets sample the menu
    (11 draws/frame) for the whole window. `warp_pointer` goes through and
    is verified by reading the pointer back.
    """
    xtest.fake_input(d, X.MotionNotify, x=x, y=y)
    d.sync()
    now = root.query_pointer()
    if (now.root_x, now.root_y) == (x, y):
        return True
    root.warp_pointer(x, y)
    d.sync()
    now = root.query_pointer()
    return (now.root_x, now.root_y) == (x, y)


def click_window_center(d: display.Display, window, geometry) -> tuple[int, int]:
    """Move the pointer to the middle of `window` and left click there."""
    x = max(0, geometry.x) + geometry.width // 2
    y = max(0, geometry.y) + geometry.height // 2
    # The window has to hold input focus for Wine to see the click.
    try:
        d.set_input_focus(window, X.RevertToParent, X.CurrentTime)
    except Exception:
        pass
    if not move_pointer(d, d.screen(0).root, x, y):
        print(f"perf_click: the pointer would not go to ({x},{y}); click skipped", flush=True)
        return x, y
    xtest.fake_input(d, X.ButtonPress, 1)
    d.sync()
    time.sleep(0.08)
    xtest.fake_input(d, X.ButtonRelease, 1)
    d.sync()
    return x, y


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", required=True)
    parser.add_argument("--min-draws", type=int, default=3000)
    parser.add_argument("--picker-draws", type=int, default=200)
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--timeout", type=float, default=180.0)
    # The picker ignores clicks while a cold shader cache is still being
    # filled, which used six up before it took one.
    parser.add_argument("--max-clicks", type=int, default=40)
    args = parser.parse_args()

    deadline = time.monotonic() + args.timeout
    # Only frame lines at or after this are this run's (see last_draws). The
    # log's stamps have no sub-second part, so the threshold is floored to the
    # second: a frame written in the same second this process started would
    # otherwise be read as older than the start and ignored.
    started = float(int(time.time()))
    clicks = 0
    seen_window = False

    try:
        d = display.Display(":0")
    except Exception as error:
        print(f"perf_click: no display :0 ({error})", file=sys.stderr)
        return 2

    while time.monotonic() < deadline:
        draws = last_draws(args.log, started)
        if draws is not None and draws >= args.min_draws:
            print(f"perf_click: heavy scene ({draws} draws/frame) after {clicks} click(s)")
            return 0

        found = game_window(d)
        if found is None:
            time.sleep(args.interval)
            continue
        seen_window = True
        window, geometry = found

        # Only while the picker is up: a click sent once the world is drawn
        # would land in gameplay. A log with no frame line yet counts as the
        # picker still being up, which is what it is when the title has just
        # opened its window.
        if (draws is None or draws <= args.picker_draws) and clicks < args.max_clicks:
            x, y = click_window_center(d, window, geometry)
            clicks += 1
            shown = "no frame line yet" if draws is None else f"{draws} draws/frame"
            print(
                f"perf_click: clicked at ({x},{y}) with {shown} "
                f"(click {clicks}/{args.max_clicks})",
                flush=True,
            )
        time.sleep(args.interval)

    if not seen_window:
        print("perf_click: no nocx window on :0", file=sys.stderr)
        return 2
    print(f"perf_click: timed out after {clicks} click(s); still on the picker", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
