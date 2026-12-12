#!/usr/bin/env python3
"""Click the title's profile picker so an unattended run reaches gameplay.

The picker waits for a left mouse click: pad input does nothing on it (a run
with 18 scripted A presses stayed on it), so a measurement set that nobody
plays sits at 11 draws/frame and reports no heavy scene. This reads play.log
and, while the title is still on the picker (under `--picker-draws`
draws/frame), moves the pointer to the middle of the game's own X window and
clicks. It stops as soon as the log shows a heavy scene, so no click is sent
into gameplay.

The window is found by name (`nocx`), not by a fixed position: it was seen
at x=2588 on a 5120x1440 root and at x=-396 before that.

Two ways to send the click (`--backend`):
- `uinput`: a virtual absolute pointer through the kernel. On GNOME Wayland,
  Xwayland passes XTEST input through the remote-desktop portal, and each
  time that session drops GNOME asks again with a dialog. Until someone
  answers it, XTEST clicks are silently dropped: four sets sat on the picker
  overnight that way. A uinput device does not go through the portal. Its
  axes span the X root, which mutter maps 1:1 onto the stage (checked on a
  5120x1440 two-monitor layout). It needs write access to /dev/uinput and
  python-evdev.
- `xtest`: the original path.
`auto` picks uinput when /dev/uinput is writable. The default is xtest
(`NOCX_PERF_CLICK_BACKEND` overrides it): uinput clicks reached the X pointer
at the right place, but 11 of them never got the picker to take one, while
XTEST with the portal granted got past it in 8.

Usage:
  python3 tools/perf_click.py --log LOG [--min-draws 3000]
                             [--picker-draws 200] [--interval 5]
                             [--timeout 180] [--max-clicks 40]
                             [--backend auto|uinput|xtest]

Exit codes: 0 a heavy scene was seen; 1 the timeout passed without one; 2 the
log or the window was not there.
"""

from __future__ import annotations

import argparse
import calendar
import os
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
    """The game's own window: the largest viewable one of Proton's class
    (`steam_app_default`), or titled with the layer's frame line.

    Not by "nocx" in the name: an editor showing a file of this tree has it
    in its title too, and was clicked in place of the game.
    """
    screen = d.screen(0)
    found = []

    def walk(window):
        try:
            name = window.get_wm_name() or ""
            classes = window.get_wm_class() or ()
            ours = "steam_app_default" in classes or " | Dragon " in name or " | nocx " in name
            if ours:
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


class UinputPointer:
    """A virtual absolute pointer whose axes span the X root."""

    def __init__(self, width: int, height: int):
        from evdev import AbsInfo, UInput, ecodes

        self.e = ecodes
        self.device = UInput(
            {
                ecodes.EV_KEY: [ecodes.BTN_LEFT, ecodes.BTN_RIGHT],
                ecodes.EV_ABS: [
                    (ecodes.ABS_X, AbsInfo(0, 0, width - 1, 0, 0, 0)),
                    (ecodes.ABS_Y, AbsInfo(0, 0, height - 1, 0, 0, 0)),
                ],
            },
            name="nocx-perf-click",
        )
        # The compositor has to pick the new device up before its events count.
        time.sleep(2.0)

    def move(self, x: int, y: int) -> None:
        self.device.write(self.e.EV_ABS, self.e.ABS_X, x)
        self.device.write(self.e.EV_ABS, self.e.ABS_Y, y)
        self.device.syn()

    def button(self, down: bool) -> None:
        self.device.write(self.e.EV_KEY, self.e.BTN_LEFT, 1 if down else 0)
        self.device.syn()

    def close(self) -> None:
        self.button(False)
        self.device.close()


def click_window_center_uinput(
    d: display.Display, pointer: UinputPointer, geometry
) -> tuple[int, int]:
    """The same click as `click_window_center`, through the uinput pointer."""
    x = max(0, geometry.x) + geometry.width // 2
    y = max(0, geometry.y) + geometry.height // 2
    pointer.move(x, y)
    time.sleep(0.15)
    now = d.screen(0).root.query_pointer()
    if (now.root_x, now.root_y) != (x, y):
        print(
            f"perf_click: the uinput pointer went to ({now.root_x},{now.root_y}), "
            f"not ({x},{y}); click skipped",
            flush=True,
        )
        return x, y
    pointer.button(True)
    time.sleep(0.08)
    pointer.button(False)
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
    parser.add_argument("--backend", choices=("auto", "uinput", "xtest"), default=os.environ.get("NOCX_PERF_CLICK_BACKEND", "xtest"))
    args = parser.parse_args()

    deadline = time.monotonic() + args.timeout
    # Only frame lines at or after this are this run's (see last_draws). The
    # log's stamps have no sub-second part, so the threshold is floored to the
    # second: a frame written in the same second this process started would
    # otherwise be read as older than the start and ignored.
    started = float(int(time.time()))

    try:
        d = display.Display(":0")
    except Exception as error:
        print(f"perf_click: no display :0 ({error})", file=sys.stderr)
        return 2

    pointer = None
    backend = args.backend
    if backend == "auto":
        backend = "uinput" if os.access("/dev/uinput", os.W_OK) else "xtest"
    if backend == "uinput":
        screen = d.screen(0)
        try:
            pointer = UinputPointer(screen.width_in_pixels, screen.height_in_pixels)
        except Exception as error:
            if args.backend == "uinput":
                print(f"perf_click: no uinput pointer ({error})", file=sys.stderr)
                return 2
            print(f"perf_click: no uinput pointer ({error}); using XTEST", flush=True)
            backend = "xtest"
    print(f"perf_click: clicking through {backend}", flush=True)

    try:
        return run(args, d, pointer, deadline, started)
    finally:
        if pointer is not None:
            pointer.close()


def run(args, d: display.Display, pointer, deadline: float, started: float) -> int:
    clicks = 0
    seen_window = False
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
            if pointer is not None:
                x, y = click_window_center_uinput(d, pointer, geometry)
            else:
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
