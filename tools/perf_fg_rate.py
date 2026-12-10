#!/usr/bin/env python3
"""Read the presented rate frame generation reaches, from the perf overlay.

The log's `fps` line counts only the title's own frames: `Meter::frame`
(host.rs:13242) is called from the title's present path (host.rs:13957,
host.rs:14181), while frame generation presents through `dlssfg::present`
(dlssfg.rs:1097) and never touches the meter. So a frame generation set looks
slower in `tools/perf_harness.py` even when the screen shows twice as many
frames.

The overlay is the surface that counts both: `overlay::perf::PRESENTS` is
incremented by the title's presents and by frame generation's own
(perf.rs:63), and while generation runs the panel head shows the title's rate
followed, in brackets and in green ([132, 204, 148]), by the rate the swap
chain was given (perf.rs:372-395).

Reading those digits by bitmap matching is unreliable: the glyphs are ~6x10 px
and a 5x7 resample of them scored 27/35 against the best digit, too thin a
margin to trust. This script instead crops the panel's head line at the
position the green text occupies and hands it to tesseract, which read the
real capture correctly as `41 (83) FPS`. The green pixels only locate the row;
the reading is OCR of that row.

Usage:
  python3 tools/perf_fg_rate.py SHOT.png [--json OUT]

Exit codes: 0 a bracketed rate was read; 1 no green rate text in the shot;
2 tesseract is not installed or read nothing usable.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

GENERATED = (132, 204, 148)
TOLERANCE = 34

# The panel head row, in the 2503x1408 capture of a 2560x1440 window: the rate,
# the bracketed presented rate, then "fps". Measured on fg2x.png.
ROW_TOP = 122
ROW_BOTTOM = 140
ROW_LEFT = 0
ROW_RIGHT = 520

# `41 (83) FPS`, or the same with the brackets read as other glyphs.
RATE = re.compile(r"\(?\s*(\d{1,3})\s*\)?\s*(?:FPS|fps|Fps)")


def green_box(image: Image.Image) -> tuple[int, int, int, int] | None:
    """The bounding box of the green presented-rate text, or None."""
    rgb = image.convert("RGB")
    width, height = rgb.size
    px = rgb.load()
    xs, ys = [], []
    for y in range(min(height, 320)):
        for x in range(min(width, 900)):
            r, g, b = px[x, y]
            if (
                abs(r - GENERATED[0]) < TOLERANCE
                and abs(g - GENERATED[1]) < TOLERANCE
                and abs(b - GENERATED[2]) < TOLERANCE
            ):
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def ocr_row(image: Image.Image) -> str:
    """OCR the panel's head row at 6x, which is the scale that read it cleanly."""
    row = image.crop((ROW_LEFT, ROW_TOP, ROW_RIGHT, ROW_BOTTOM)).convert("L")
    row = row.point(lambda v: 255 if v > 105 else 0)
    row = row.resize((row.width * 6, row.height * 6), Image.LANCZOS)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "row.png"
        row.save(path)
        result = subprocess.run(
            ["tesseract", str(path), "-", "--psm", "7"],
            capture_output=True,
            text=True,
            check=False,
        )
    return result.stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("shot")
    parser.add_argument("--json")
    args = parser.parse_args()

    if shutil.which("tesseract") is None:
        print("perf_fg_rate: tesseract is not installed", file=sys.stderr)
        return 2

    image = Image.open(args.shot)
    box = green_box(image)
    if box is None:
        print(f"perf_fg_rate: no generated-rate text in {args.shot}", file=sys.stderr)
        return 1

    text = ocr_row(image)
    # The bracketed number is the one before the closing bracket / "fps"; the
    # first number on the row is the title's own rate.
    numbers = re.findall(r"\d{1,3}", text)
    if not numbers:
        print(f"perf_fg_rate: read no number from the row ({text!r})", file=sys.stderr)
        return 2
    bracketed = re.search(r"\(\s*(\d{1,3})\s*\)", text)
    if bracketed:
        rate = int(bracketed.group(1))
        source = "bracketed"
    elif len(numbers) >= 2:
        rate = int(numbers[1])
        source = "second number on the row"
    else:
        print(f"perf_fg_rate: row has one number only, not a presented rate ({text!r})", file=sys.stderr)
        return 2

    print(f"perf_fg_rate: presented {rate} fps ({source}; row {text!r})")
    if args.json:
        with open(args.json, "w") as handle:
            json.dump({"shot": args.shot, "presented_fps": rate, "row": text, "box": box}, handle, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
