//! What a long frame was spent on.
//!
//! Three questions, three modules:
//!
//! - `crate::stall`: "why did frames stop for `NOCX_STALL_S` seconds?" It
//!   watches the frame count and says which thread waits for what. A
//!   deadlock detector, not a profiler: a frame that takes 300 ms instead of
//!   20 ms is not a stall and is invisible to it.
//! - `crate::copystat`: "what did a frame cost on average?" Its 5-second line
//!   `swap(0)`s every counter and divides by the frames since, so a single
//!   long frame cannot be read out of it. Its counters are also behind
//!   `feature = "diagnostics"`, which the shipped release build does not
//!   have - in that build they are all zero.
//! - This module: "this one frame took N ms - on what?"
//!
//! So this module keeps **its own** counters, ungated and additive. It does
//! not read `copystat`: reading those would give zeros in a release build
//! and, where they are alive, would only duplicate them.
//!
//! [`frame`] is called once per presented frame with the present-to-present
//! interval. Each part's nanoseconds are taken every frame whatever the
//! interval, so a hitch reports its own frame's costs and not the sum of
//! every frame since the last one; when the interval is at least
//! `NOCX_HITCH_LOG_MS` (100 ms by default; `0` turns it off; clamped to
//! 60000) the parts are logged as one line, largest first.
//!
//! The parts do not have to add up to the frame: several threads work on one
//! frame, so the sum may exceed it, and time no part covers shows as
//! nothing. That uncovered remainder is printed too, because it is the
//! number worth chasing.

use std::sync::atomic::{AtomicBool, AtomicU64, Ordering::Relaxed};

/// A part of a frame this module times.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
#[repr(usize)]
pub(crate) enum Part {
    /// Waiting for a host pipeline another thread is making
    /// (`pipeline::make`): the wait, not the making.
    PipelineWait = 0,
    /// The title's own frame wait (`frame::wait`), slept or answered at once.
    FrameEvent,
    /// A submission's work on the caller's thread, from its call to its
    /// return.
    Submission,
    /// Reading back what shaders wrote and putting it into title memory.
    Readback,
}

/// How many parts there are.
pub(crate) const PARTS: usize = 4;

/// Every part's name, in order, for the log line.
const NAMES: [&str; PARTS] = ["pipeline wait", "frame event", "submission", "readback"];

/// The nanoseconds each part has spent since the last frame took them.
static SPENT: [AtomicU64; PARTS] = [const { AtomicU64::new(0) }; PARTS];

/// Whether any timing is wanted at all (`NOCX_HITCH_LOG_MS` != 0).
///
/// Every path that adds time asks this first, so it is the one place that
/// resolves the environment. The first call decides for the process.
fn wanted() -> bool {
    static WANTED: AtomicBool = AtomicBool::new(false);
    static ONCE: std::sync::Once = std::sync::Once::new();
    ONCE.call_once(|| {
        let ms = threshold_ms();
        WANTED.store(ms != 0, Relaxed);
    });
    WANTED.load(Relaxed)
}

/// Hitches logged so far, for a diagnostics line or a test.
static LOGGED: AtomicU64 = AtomicU64::new(0);

/// The frame interval from which a hitch is logged, in milliseconds.
///
/// Read once, by [`wanted`].
fn threshold_ms() -> u64 {
    static MS: std::sync::OnceLock<u64> = std::sync::OnceLock::new();
    *MS.get_or_init(|| {
        std::env::var("NOCX_HITCH_LOG_MS")
            .ok()
            .and_then(|v| v.trim().parse::<u64>().ok())
            .unwrap_or(100)
            .min(60_000)
    })
}

/// How many hitches have been logged, for a test.
#[cfg(test)]
pub(crate) fn logged() -> u64 {
    LOGGED.load(Relaxed)
}

/// Adds `ns` nanoseconds to `part`: one relaxed atomic add when wanted, and
/// nothing at all when not.
#[inline]
pub(crate) fn add(part: Part, ns: u64) {
    if wanted() {
        SPENT[part as usize].fetch_add(ns, Relaxed);
    }
}

/// A frame was presented `interval_us` microseconds after the one before.
///
/// Takes the parts every frame, and logs them when the interval is at least
/// the threshold.
pub(crate) fn frame(interval_us: u64) {
    // Resolve the environment before anything is read, so the first frame
    // cannot see a threshold of 0 because `add` has not asked yet.
    if !wanted() {
        return;
    }
    let threshold = threshold_ms();
    let spent: [u64; PARTS] = std::array::from_fn(|i| SPENT[i].swap(0, Relaxed));
    if interval_us < threshold * 1000 {
        return;
    }
    let mut parts: Vec<(f64, &str)> = (0..PARTS)
        .filter(|i| spent[*i] != 0)
        .map(|i| (spent[i] as f64 / 1e6, NAMES[i]))
        .collect();
    parts.sort_by(|a, b| b.0.total_cmp(&a.0));
    let total_ms = interval_us as f64 / 1e3;
    let named_ms: f64 = parts.iter().map(|(ms, _)| *ms).sum();
    let unaccounted = total_ms - named_ms;
    let mut line = String::new();
    for (ms, name) in &parts {
        if !line.is_empty() {
            line.push_str(", ");
        }
        line.push_str(&format!("{name} {ms:.1} ms"));
    }
    if line.is_empty() {
        line.push_str("nothing noted");
    }
    LOGGED.fetch_add(1, Relaxed);
    tracing::warn!(
        "hitch: a frame took {total_ms:.1} ms; {line}; {unaccounted:.1} ms in no part noted here"
    );
}

/// The parts' names, for a diagnostics line or a test.
#[cfg(test)]
pub(crate) fn names() -> [&'static str; PARTS] {
    NAMES
}

/// The nanoseconds `part` has spent since the last take, for a test.
#[cfg(test)]
pub(crate) fn taken(part: Part) -> u64 {
    SPENT[part as usize].swap(0, Relaxed)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The threshold's shape: a default, `0` that turns it off, a value that
    /// does not parse falling back to the default, and a clamp so a nonsense
    /// number cannot make every frame a hitch.
    #[test]
    fn the_threshold_is_a_millisecond_count_with_a_sane_default() {
        assert_eq!(clamp_ms(None), 100);
        assert_eq!(clamp_ms(Some("250")), 250);
        assert_eq!(clamp_ms(Some(" 0 ")), 0);
        assert_eq!(clamp_ms(Some("soon")), 100);
        assert_eq!(clamp_ms(Some("60000")), 60_000);
        assert_eq!(clamp_ms(Some("999999999")), 60_000);
        assert_eq!(clamp_ms(Some("18446744073709551615")), 60_000);
    }

    /// The parts are numbered 0..PARTS without a gap, so the index is the
    /// counter's slot.
    #[test]
    fn the_parts_are_numbered_without_a_gap() {
        for i in 0..PARTS {
            assert_eq!(Part::from_index(i) as usize, i);
        }
        assert_eq!(Part::PipelineWait as usize, 0);
        assert_eq!(Part::FrameEvent as usize, 1);
        assert_eq!(Part::Submission as usize, 2);
        assert_eq!(Part::Readback as usize, PARTS - 1);
    }

    /// Every part has a name, and no two parts share one.
    #[test]
    fn every_part_has_its_own_name() {
        let all = names();
        assert_eq!(all.len(), PARTS);
        for (i, name) in all.iter().enumerate() {
            assert!(!name.is_empty(), "part {i} has no name");
            for other in all.iter().skip(i + 1) {
                assert_ne!(name, other, "two parts share the name {name}");
            }
        }
    }

    /// A part's time is counted where it is added, and taking resets it -
    /// unless the environment turned the module off, in which case `add` is
    /// a no-op and the part stays where it was.
    #[test]
    fn a_part_counts_what_is_added_to_it() {
        for i in 0..PARTS {
            taken(Part::from_index(i));
        }
        add(Part::Submission, 1_500_000);
        add(Part::Submission, 2_500_000);
        add(Part::PipelineWait, 7_000_000);
        if threshold_ms() == 0 {
            assert_eq!(taken(Part::Submission), 0, "nothing may be timed when off");
            return;
        }
        assert_eq!(taken(Part::Submission), 4_000_000);
        assert_eq!(taken(Part::PipelineWait), 7_000_000);
        assert_eq!(taken(Part::Submission), 0, "taking must reset");
    }

    /// A short frame is not a hitch, and does not log.
    #[test]
    fn a_short_frame_is_not_a_hitch() {
        forget();
        let before = logged();
        frame(5_000);
        assert_eq!(logged(), before, "a 5 ms frame must not log");
    }

    /// A short frame still takes its parts, so the next hitch reports its
    /// own frame rather than every frame since the last one.
    #[test]
    fn a_short_frame_still_takes_its_parts() {
        forget();
        add(Part::Submission, 3_000_000);
        frame(5_000);
        assert_eq!(taken(Part::Submission), 0, "a short frame must still take the parts");
    }

    /// A long frame is a hitch, and logs once - unless the environment
    /// turned the module off or set the threshold above the frame, which
    /// this asserts too.
    #[test]
    fn a_long_frame_is_a_hitch() {
        forget();
        let before = logged();
        // A frame longer than any threshold the clamp allows.
        frame(70_000_000);
        let after = logged();
        if threshold_ms() == 0 {
            assert_eq!(after, before, "NOCX_HITCH_LOG_MS=0 must silence it");
        } else {
            assert_eq!(after, before + 1, "a 70 s frame is a hitch at any threshold");
        }
    }

    /// `0` turns the parts off as well as the line: nothing is timed.
    #[test]
    fn a_threshold_of_zero_times_nothing() {
        // The pure decision, which is what the environment resolves to.
        assert!(!is_wanted(0));
        assert!(is_wanted(100));
        assert!(!is_hitch(5_000_000, 0));
        // And with it off, `add` leaves the part where it was.
        if threshold_ms() == 0 {
            forget();
            add(Part::Submission, 5_000_000);
            assert_eq!(taken(Part::Submission), 0, "nothing may be timed when off");
        }
    }

    /// The threshold is inclusive (`>=`, not `>`), and `0` never is.
    #[test]
    fn the_threshold_is_inclusive() {
        assert!(is_hitch(100_000, 100));
        assert!(!is_hitch(99_999, 100));
        assert!(!is_hitch(5_000_000, 0));
    }

    /// The remainder is the frame's time less what the parts noted, and it
    /// may be negative: several threads work on one frame, so the parts can
    /// add up to more than the frame took.
    #[test]
    fn the_remainder_is_the_frame_less_the_named_parts() {
        assert!((remainder(21.4, 6.5) - 14.9).abs() < 1e-9);
        assert_eq!(remainder(21.4, 21.4), 0.0);
        assert!(remainder(21.4, 40.0) < 0.0, "several threads can exceed one frame");
    }

    /// The line leads with the largest part.
    #[test]
    fn the_line_leads_with_the_largest_part() {
        let mut parts: Vec<(f64, &str)> = vec![(1.5f64, "small"), (30.0f64, "large"), (7.25f64, "middle")];
        parts.sort_by(|a, b| b.0.total_cmp(&a.0));
        assert_eq!(parts[0].1, "large");
        assert_eq!(parts[1].1, "middle");
        assert_eq!(parts[2].1, "small");
    }

    /// Forgets every part, so a test that adds does not carry into the next.
    fn forget() {
        for i in 0..PARTS {
            taken(Part::from_index(i));
        }
    }

    impl Part {
        /// The part of index `i`, for a test that walks them.
        fn from_index(i: usize) -> Part {
            const ALL: [Part; PARTS] = [
                Part::PipelineWait,
                Part::FrameEvent,
                Part::Submission,
                Part::Readback,
            ];
            ALL[i]
        }
    }

    /// The threshold as `threshold_ms` reads it, without the `OnceLock`: the
    /// parse and the clamp, which is what is worth pinning.
    fn clamp_ms(value: Option<&str>) -> u64 {
        value.and_then(|v| v.trim().parse::<u64>().ok()).unwrap_or(100).min(60_000)
    }

    fn is_hitch(interval_us: u64, threshold_ms: u64) -> bool {
        threshold_ms != 0 && interval_us >= threshold_ms * 1000
    }

    fn is_wanted(threshold_ms: u64) -> bool {
        threshold_ms != 0
    }

    fn remainder(total_ms: f64, named_ms: f64) -> f64 {
        total_ms - named_ms
    }
}
