#!/usr/bin/env python3
"""Fixed-scene A/B harness for nocx: aggregate play.log perf samples.

The tree already emits everything this needs at INFO, once every ~5 s:

  * `times between presents over N frames: shortest .., median .., 95th .., 99th .., longest ..`
    -- real per-frame interval percentiles, not an average.
  * `<fps> fps, <ms> ms/frame (... <draws> draws/frame)` -- mean fps plus the
    scene's weight, which is what lets two runs be compared only where they
    are the same scene.
  * `cpu profile` / `cpu profile2` / `cpu profile3` / `cpu profile4` -- the
    attribution buckets.
  * `card clock ms/frame: ...` -- present only with NOCX_CARD_CLOCK=1; the
    fence-based card clock, which is the GPU-side number the frame line's
    `ms on the GPU` cannot give (that one counts only blocking waits and
    reads 0.0 whenever nothing stalled).

There is no scripted camera in this tree, so a run cannot be pinned to one
pose. The harness therefore does the next best thing: it reports each sample
with its draw count and compares two logs **only over the draw band they
share**, so a scene difference cannot be mistaken for a performance change.

Usage:
  python3 tools/perf_harness.py summarize LOG [--min-draws 3000] [--json OUT]
  python3 tools/perf_harness.py compare A.log B.log [--min-draws 3000]
"""

from __future__ import annotations

import argparse
import calendar
import json
import os
import re
import statistics
import sys
import time

ANSI = re.compile(r"\x1b\[[0-9;]*m")
# `frame time histogram (1 ms bins, ms:frames): 25:12 26:40 ...`, one per
# window beside the intervals line; the last bin holds 250 ms and over.
HISTOGRAM = re.compile(r"frame time histogram \(1 ms bins, ms:frames\): (?P<bins>[0-9: ]*)")

# `times between presents over 115 frames: shortest 0.3 ms, median 16.6,
#  95th percentile 19.9, 99th 313.8, longest 3135.6; change ...`
INTERVALS = re.compile(
    r"times between presents over (?P<frames>\d+) frames:\s*"
    r"shortest (?P<shortest>[\d.]+) ms,\s*"
    r"median (?P<median>[\d.]+),\s*"
    r"95th percentile (?P<p95>[\d.]+),\s*"
    r"99th (?P<p99>[\d.]+),\s*"
    r"longest (?P<longest>[\d.]+)"
)

# `35.7 fps, 28.0 ms/frame (17.1 ms preparing: copies ...; 0.0 ms on the GPU;
#  ...), 5926 draws/frame; dropped ...`
FPS = re.compile(
    r"(?P<fps>[\d.]+) fps,\s*(?P<ms>[\d.]+) ms/frame\s*\("
    r"(?P<cpu>[\d.]+) ms preparing:.*?"
    r"(?P<gpu>[\d.]+) ms on the GPU;\s*"
    r"(?P<back_ms>[\d.]+) ms copying back (?P<back_mb>[\d.]+) MB\),\s*"
    r"(?P<draws>\d+) draws/frame"
)

# `cpu profile2 ms/frame: small(owned 0.00 heap 0.05 sparse 0.00) |
#  tex(mips 0.11 take 0.00 drain 0.01 slots 0.00) |
#  land(clear 0.00 uploads 0.00 rel 0.01 other 0.02) | ...`
PROFILE2 = re.compile(
    r"cpu profile2 ms/frame:\s*"
    r"small\(owned (?P<small_owned>[\d.]+) heap (?P<small_heap>[\d.]+) "
    r"sparse (?P<small_sparse>[\d.]+)\)\s*\|\s*"
    r"tex\(mips (?P<tex_mips>[\d.]+) take (?P<tex_take>[\d.]+) "
    r"drain (?P<tex_drain>[\d.]+) slots (?P<tex_slots>[\d.]+)\)\s*\|\s*"
    r"land\(clear (?P<land_clear>[\d.]+) uploads (?P<land_uploads>[\d.]+) "
    r"rel (?P<land_rel>[\d.]+) other (?P<land_other>[\d.]+)\)"
)

# The plain `cpu profile` line, every bucket it names.
PROFILE1 = re.compile(
    r"cpu profile ms/frame:\s*rec (?P<rec>[\d.]+) \(lock (?P<rec_lock>[\d.]+), "
    r"(?P<rec_calls>\d+) calls\)\s*\|\s*"
    r"sub lock (?P<sub_lock>[\d.]+) blocked/sweep (?P<sweep>[\d.]+) "
    r"ask (?P<ask>[\d.]+) steps (?P<steps>[\d.]+) preludes (?P<preludes>[\d.]+) "
    r"flush (?P<flush>[\d.]+)\s+"
    r"snap (?P<snap>[\d.]+) pieces (?P<pieces>[\d.]+) tex (?P<tex>[\d.]+) "
    r"small (?P<small>[\d.]+) card (?P<card>[\d.]+) exec (?P<exec>[\d.]+) "
    r"after/sync (?P<after_sync>[\d.]+)\s*\|\s*"
    r"queue (?P<queue>[\d.]+) join/most (?P<join_most>[\d.]+) "
    r"land (?P<land1>[\d.]+) present (?P<present>[\d.]+) "
    r"wait/sig (?P<wait_sig>[\d.]+) frame_wait (?P<frame_wait>[\d.]+)"
)

CARD_CLOCK = re.compile(
    r"card clock ms/frame: nothing of ours queued (?P<idle>[\d.]+) ms "
    r"\((?P<busy>\d+)% busy by this count\);"
)

# The frame line's own buckets (`cpu profile`), which add up to the frame's
# preparing time. These are the ones to compare: each is a distinct cost.
BUCKETS = [
    ("rec", "rec"),
    ("sub lock", "sub_lock"),
    ("blocked/sweep", "sweep"),
    ("ask", "ask"),
    ("steps", "steps"),
    ("preludes", "preludes"),
    ("flush", "flush"),
    ("snap", "snap"),
    ("pieces", "pieces"),
    ("tex", "tex"),
    ("small", "small"),
    ("card", "card"),
    ("exec", "exec"),
    ("after/sync", "after_sync"),
    ("queue", "queue"),
    ("join/most", "join_most"),
    ("land", "land1"),
    ("present", "present"),
    ("wait/sig", "wait_sig"),
    ("frame_wait", "frame_wait"),
]

# `cpu profile2` splits three of the above into parts. A sub-bucket is a
# breakdown of its parent, not an extra cost, so these are reported beside
# their parent and never summed with it.
SUB_BUCKETS = [
    # (label, field, parent label)
    ("small(heap)", "small_heap", "small"),
    ("small(owned)", "small_owned", "small"),
    ("small(sparse)", "small_sparse", "small"),
    ("tex(mips)", "tex_mips", "tex"),
    ("tex(take)", "tex_take", "tex"),
    ("tex(drain)", "tex_drain", "tex"),
    ("tex(slots)", "tex_slots", "tex"),
]


def bucket_value(sample: dict, field: str) -> float | None:
    """One bucket's ms/frame in `sample`."""
    return sample.get(field)


def parse(path: str) -> list[dict]:
    """One dict per 5 s window, with that window's fps, percentiles and buckets.

    The frame line and the profile lines for a window are adjacent in the
    log, so a sample is built by carrying the most recent value of each
    field forward until the next window replaces it.
    """
    if os.path.isdir(path):
        # A measurement set: its runs in order, as one log.
        samples = []
        for name in sorted(n for n in os.listdir(path) if re.fullmatch(r"run\d+\.log", n)):
            samples.extend(parse(os.path.join(path, name)))
        return samples
    samples: list[dict] = []
    current: dict = {}
    world = None
    with open(path, "r", errors="replace") as handle:
        for raw in handle:
            line = ANSI.sub("", raw)
            if " world loaded: " in line:
                world = stamp_of(line)
                continue
            if " frame time histogram " in line:
                match = HISTOGRAM.search(line)
                if match:
                    bins = {}
                    for pair in match.group("bins").split():
                        ms, _, count = pair.partition(":")
                        bins[int(ms)] = bins.get(int(ms), 0) + int(count)
                    current["hist"] = bins
                continue
            if " times between presents over " in line:
                match = INTERVALS.search(line)
                if match:
                    current["frames"] = int(match.group("frames"))
                    for key in ("shortest", "median", "p95", "p99", "longest"):
                        current[key] = float(match.group(key))
                continue
            match = FPS.search(line)
            if match:
                for key in ("fps", "ms", "cpu", "gpu", "back_ms", "back_mb"):
                    current[key] = float(match.group(key))
                current["draws"] = int(match.group("draws"))
                at = stamp_of(line)
                if world is not None and at is not None:
                    current["world_s"] = at - world
                # A window is complete once its fps line is seen: the
                # intervals line precedes it, the profile lines follow.
                samples.append(current)
                current = {}
                continue
            for pattern in (PROFILE2, PROFILE1, CARD_CLOCK):
                match = pattern.search(line)
                if match:
                    for key, value in match.groupdict().items():
                        if value is not None:
                            current[key] = float(value)
                    break
            else:
                continue
            # A profile line after the fps line belongs to the window just
            # closed: fold it back onto that sample.
            if samples and "draws" not in current:
                for key, value in current.items():
                    samples[-1].setdefault(key, value)
                current = {}
    return samples


STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(\.\d+)?")


def stamp_of(line: str) -> float | None:
    """A log line's time in seconds since the epoch, or None."""
    match = STAMP.match(line)
    if not match:
        return None
    whole = calendar.timegm(time.strptime(match.group(1), "%Y-%m-%dT%H:%M:%S"))
    return whole + float(match.group(2) or 0.0)


def heavy(samples: list[dict], min_draws: int) -> list[dict]:
    """The samples in a scene heavy enough to be worth comparing."""
    return [s for s in samples if s.get("draws", 0) >= min_draws]


def in_world(samples: list[dict], window: str | None) -> list[dict]:
    """With `--world START:END`, only windows that ended that many seconds
    after the run's world loaded: the part of a scripted route that replays
    the same way (a run without the world line keeps none)."""
    if not window:
        return samples
    start, _, end = window.partition(":")
    low, high = float(start), float(end)
    return [s for s in samples if "world_s" in s and low <= s["world_s"] <= high]


def percentile(values: list[float], share: float) -> float | None:
    """Nearest-rank percentile; `values` need not be sorted."""
    if not values:
        return None
    ordered = sorted(values)
    index = round((len(ordered) - 1) * share)
    return ordered[index]


def lows_fps(samples: list[dict]) -> float | None:
    """5% lows as fps: the reciprocal of the 95th-percentile frame time.

    Each sample's own p95 is used, so one hitch does not dominate, and the
    median of those is taken across the run.
    """
    per_sample = [1000.0 / s["p95"] for s in samples if s.get("p95")]
    return statistics.median(per_sample) if per_sample else None


def pooled_lows(samples: list[dict]) -> dict:
    """1% and 0.1% lows over every frame of `samples`, from their pooled
    1 ms histograms: the fps of the frame time that 99% (99.9%) of frames
    beat. Also the share of frames of 34 ms or more, i.e. under 30 fps.
    Empty when the log has no histogram lines (builds before it)."""
    pooled: dict[int, int] = {}
    for s in samples:
        for ms, count in s.get("hist", {}).items():
            pooled[ms] = pooled.get(ms, 0) + count
    total = sum(pooled.values())
    if total == 0:
        return {}

    def at(share: float) -> float:
        # Nearest-rank over the bins; a bin's frames sit at its middle.
        rank = share * (total - 1)
        seen = 0
        for ms in sorted(pooled):
            seen += pooled[ms]
            if seen > rank:
                return ms + 0.5
        return max(pooled) + 0.5

    slow = sum(c for ms, c in pooled.items() if ms >= 34)
    return {
        "frames": total,
        "lows_1pct_fps": 1000.0 / at(0.99),
        "lows_01pct_fps": 1000.0 / at(0.999),
        "under_30fps_pct": 100.0 * slow / total,
    }


def summarize(samples: list[dict]) -> dict:
    if not samples:
        return {"n": 0}
    fps = [s["fps"] for s in samples if "fps" in s]
    ms = [s["ms"] for s in samples if "ms" in s]
    medians = [s["median"] for s in samples if "median" in s]
    draws = [s["draws"] for s in samples if "draws" in s]
    cpu = [s["cpu"] for s in samples if "cpu" in s]
    out = {
        "n": len(samples),
        "fps_median": statistics.median(fps) if fps else None,
        "fps_mean": statistics.fmean(fps) if fps else None,
        "fps_min": min(fps) if fps else None,
        "fps_max": max(fps) if fps else None,
        "lows_5pct_fps": lows_fps(samples),
        "ms_median": statistics.median(ms) if ms else None,
        "frame_median_ms": statistics.median(medians) if medians else None,
        "frame_p95_ms": percentile([s["p95"] for s in samples if "p95" in s], 0.5),
        "frame_p99_ms": percentile([s["p99"] for s in samples if "p99" in s], 0.5),
        "cpu_median_ms": statistics.median(cpu) if cpu else None,
        "draws_min": min(draws) if draws else None,
        "draws_max": max(draws) if draws else None,
        "draws_median": statistics.median(draws) if draws else None,
        "gpu_ms_median": statistics.median([s["gpu"] for s in samples if "gpu" in s])
        if any("gpu" in s for s in samples)
        else None,
    }
    out.update(pooled_lows(samples))
    busy = [s["busy"] for s in samples if "busy" in s]
    out["card_busy_pct_median"] = statistics.median(busy) if busy else None
    buckets = {}
    for label, field in BUCKETS:
        values = [v for v in (bucket_value(s, field) for s in samples) if v is not None]
        if values:
            buckets[label] = statistics.median(values)
    out["buckets"] = buckets
    subs = {}
    for label, field, parent in SUB_BUCKETS:
        values = [v for v in (bucket_value(s, field) for s in samples) if v is not None]
        if values:
            subs[label] = {"ms": statistics.median(values), "parent": parent}
    out["sub_buckets"] = subs
    return out


def fmt(value, digits: int = 2, suffix: str = "") -> str:
    if value is None:
        return "n/a"
    return f"{value:.{digits}f}{suffix}"


def print_summary(label: str, summary: dict) -> None:
    if summary.get("n", 0) == 0:
        print(f"{label}: no heavy samples")
        return
    print(f"{label}  (n={summary['n']} heavy windows)")
    print(f"  fps median {fmt(summary['fps_median'], 1)}  mean {fmt(summary['fps_mean'], 1)}"
          f"  min {fmt(summary['fps_min'], 1)}  max {fmt(summary['fps_max'], 1)}")
    print(f"  5% lows {fmt(summary['lows_5pct_fps'], 1)} fps"
          f"  (frame p95 {fmt(summary['frame_p95_ms'], 1)} ms, p99 {fmt(summary['frame_p99_ms'], 1)} ms)")
    if summary.get("frames"):
        print(f"  pooled over {summary['frames']} frames: 1% lows {fmt(summary['lows_1pct_fps'], 1)} fps,"
              f" 0.1% lows {fmt(summary['lows_01pct_fps'], 1)} fps,"
              f" {fmt(summary['under_30fps_pct'], 2)}% of frames under 30 fps")
    print(f"  ms/frame median {fmt(summary['ms_median'], 1)}  cpu preparing {fmt(summary['cpu_median_ms'], 1)}"
          f"  'ms on the GPU' {fmt(summary['gpu_ms_median'], 1)}"
          f"  card busy {fmt(summary['card_busy_pct_median'], 0, '%')}")
    print(f"  draws/frame {summary['draws_min']}..{summary['draws_max']} (median {fmt(summary['draws_median'], 0)})")
    if summary["buckets"]:
        total = sum(summary["buckets"].values())
        print(f"  buckets ms/frame (median), sum {total:.2f}: "
              + ", ".join(f"{k} {v:.2f}" for k, v in summary["buckets"].items()))
    if summary.get("sub_buckets"):
        print("  breakdowns (already inside their parent, not extra): "
              + ", ".join(f"{k} {v['ms']:.2f} of {v['parent']}"
                          for k, v in summary["sub_buckets"].items()))


def compare(a: list[dict], b: list[dict], label_a: str, label_b: str) -> None:
    """Compare only over the draw band the two runs share."""
    if not a or not b:
        print("compare: one side has no heavy samples")
        return
    low = max(min(s["draws"] for s in a), min(s["draws"] for s in b))
    high = min(max(s["draws"] for s in a), max(s["draws"] for s in b))
    if low > high:
        print(f"compare: no shared draw band ({label_a} {min(s['draws'] for s in a)}.."
              f"{max(s['draws'] for s in a)} vs {label_b} {min(s['draws'] for s in b)}.."
              f"{max(s['draws'] for s in b)}); the runs are not the same scene")
        return
    band_a = [s for s in a if low <= s["draws"] <= high]
    band_b = [s for s in b if low <= s["draws"] <= high]
    sa, sb = summarize(band_a), summarize(band_b)
    print(f"shared draw band {low}..{high} draws/frame: {label_a} n={sa['n']}, {label_b} n={sb['n']}")
    rows = [
        ("fps median", sa["fps_median"], sb["fps_median"], 1, ""),
        ("5% lows fps", sa["lows_5pct_fps"], sb["lows_5pct_fps"], 1, ""),
        ("1% lows fps", sa.get("lows_1pct_fps"), sb.get("lows_1pct_fps"), 1, ""),
        ("0.1% lows fps", sa.get("lows_01pct_fps"), sb.get("lows_01pct_fps"), 1, ""),
        ("slow frames %", sa.get("under_30fps_pct"), sb.get("under_30fps_pct"), 2, ""),
        ("ms/frame", sa["ms_median"], sb["ms_median"], 1, " ms"),
        ("cpu preparing", sa["cpu_median_ms"], sb["cpu_median_ms"], 1, " ms"),
        ("frame p95", sa["frame_p95_ms"], sb["frame_p95_ms"], 1, " ms"),
    ]
    for label, _ in BUCKETS:
        va = sa["buckets"].get(label)
        vb = sb["buckets"].get(label)
        if va is not None or vb is not None:
            rows.append((label, va, vb, 2, " ms"))
    # Sub-buckets follow their parent, indented, so a breakdown is never
    # read as an extra cost.
    for label, _, parent in SUB_BUCKETS:
        va = sa["sub_buckets"].get(label, {}).get("ms")
        vb = sb["sub_buckets"].get(label, {}).get("ms")
        if va is not None or vb is not None:
            rows.append((f"  of {parent}: {label}", va, vb, 2, " ms"))
    print(f"  {'metric':<16}{label_a:>12}{label_b:>12}{'delta':>11}   verdict")
    for name, va, vb, digits, suffix in rows:
        if va is None or vb is None:
            print(f"  {name:<16}{fmt(va, digits, suffix):>12}{fmt(vb, digits, suffix):>12}{'n/a':>11}")
            continue
        delta = vb - va
        # For ms, lower is better; for fps, higher is better.
        better = delta > 0 if "fps" in name else delta < 0
        if name.startswith("slow frames"):
            better = delta < 0
        if abs(delta) < 1e-9:
            verdict = "same"
        else:
            verdict = "better" if better else "WORSE"
        print(f"  {name:<16}{fmt(va, digits, suffix):>12}{fmt(vb, digits, suffix):>12}"
              f"{fmt(delta, digits, '+' if delta > 0 else ''):>11}   {verdict}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_sum = sub.add_parser("summarize", help="summarize one play.log")
    p_sum.add_argument("log")
    p_sum.add_argument("--min-draws", type=int, default=3000,
                       help="windows below this draw count are not 'heavy' (default 3000)")
    p_sum.add_argument("--json", help="write the summary as JSON here")
    world_help = "only windows START..END s after the world loaded (a scripted route)"
    p_sum.add_argument("--world", metavar="START:END", help=world_help)

    p_cmp = sub.add_parser("compare", help="compare two play.log files over their shared draw band")
    p_cmp.add_argument("a")
    p_cmp.add_argument("b")
    p_cmp.add_argument("--min-draws", type=int, default=3000)
    p_cmp.add_argument("--world", metavar="START:END", help=world_help)

    args = parser.parse_args()

    if args.command == "summarize":
        samples = heavy(in_world(parse(args.log), args.world), args.min_draws)
        summary = summarize(samples)
        print_summary(args.log, summary)
        if args.json:
            with open(args.json, "w") as handle:
                json.dump(summary, handle, indent=2, sort_keys=True)
            print(f"  wrote {args.json}")
        return 0

    a = heavy(in_world(parse(args.a), args.world), args.min_draws)
    b = heavy(in_world(parse(args.b), args.world), args.min_draws)
    print_summary(args.a, summarize(a))
    print()
    print_summary(args.b, summarize(b))
    print()
    compare(a, b, args.a, args.b)
    return 0


if __name__ == "__main__":
    sys.exit(main())
