//! Controls how quickly idle CPU-side graphics allocations are returned
//! (idle spare release, Phase 5).
//!
//! Automatically enabled when physically installed system RAM is 24 GiB or
//! less: above that its short lifetimes evicted copies the card then had no
//! room to take back. Overrideable through `NOCX_MEMORY_SAVER=1|0|auto` or
//! [`set`].

use std::sync::OnceLock;
use std::sync::atomic::{AtomicBool, Ordering};

/// Installed RAM at or under which the saver is on by itself.
const LIMIT_KIB: u64 = 24 * 1024 * 1024;

#[derive(Clone, Copy)]
struct RamPolicy {
    saver: bool,
}

impl RamPolicy {
    /// A machine that reports no RAM at all (`0`) is not treated as small: the
    /// reading failed, and a wrong guess would shorten lifetimes for nothing.
    fn from_installed_kib(kib: u64) -> Self {
        Self { saver: (1..=LIMIT_KIB).contains(&kib) }
    }
}

/// `MemTotal` from `/proc/meminfo`, in KiB; `0` when it cannot be read.
fn installed_kib() -> u64 {
    let Ok(text) = std::fs::read_to_string("/proc/meminfo") else {
        return 0;
    };
    text.lines()
        .find_map(|line| {
            let rest = line.strip_prefix("MemTotal:")?;
            rest.split_whitespace().next()?.parse::<u64>().ok()
        })
        .unwrap_or(0)
}

fn installed_policy() -> RamPolicy {
    static POLICY: OnceLock<RamPolicy> = OnceLock::new();
    *POLICY.get_or_init(|| RamPolicy::from_installed_kib(installed_kib()))
}

/// What the installed RAM alone says, with no environment override.
pub fn automatic() -> bool {
    installed_policy().saver
}

fn parse_env(val: Option<&str>) -> Option<bool> {
    match val?.trim().to_ascii_lowercase().as_str() {
        "1" | "on" | "true" | "yes" => Some(true),
        "0" | "off" | "false" | "no" => Some(false),
        _ => None,
    }
}

/// [`parse_env`] for tests outside this module.
#[cfg(test)]
pub(crate) fn parse_env_for_test(val: Option<&str>) -> Option<bool> {
    parse_env(val)
}

fn state() -> &'static AtomicBool {
    static ENABLED: OnceLock<AtomicBool> = OnceLock::new();
    ENABLED.get_or_init(|| {
        let env = std::env::var("NOCX_MEMORY_SAVER").ok();
        let chosen = parse_env(env.as_deref());
        let on = chosen.unwrap_or_else(automatic);
        if on {
            tracing::info!(
                auto = chosen.is_none(),
                "memory saver: ON (reclaiming idle system-RAM graphics buffers sooner; NOCX_MEMORY_SAVER=0 to disable)"
            );
        }
        AtomicBool::new(on)
    })
}

/// Sets the policy from outside the environment; `None` goes back to what
/// the installed RAM says.
#[allow(dead_code)]
pub fn set(choice: Option<bool>) {
    let on = choice.unwrap_or_else(automatic);
    state().store(on, Ordering::Relaxed);
}

pub fn enabled() -> bool {
    state().load(Ordering::Relaxed)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn memory_saver_uses_installed_ram_through_24_gib() {
        for (gib, saver) in [(0, false), (16, true), (24, true), (32, false), (48, false), (64, false)] {
            let policy = RamPolicy::from_installed_kib(gib * 1024 * 1024);
            assert_eq!(policy.saver, saver, "{gib} GiB");
        }
        let below = RamPolicy::from_installed_kib(LIMIT_KIB - 1);
        let above = RamPolicy::from_installed_kib(LIMIT_KIB + 1);
        assert!(below.saver);
        assert!(!above.saver);
    }

    #[test]
    fn env_values_parse_both_ways_and_auto_is_none() {
        for on in ["1", "on", "true", "YES", " On "] {
            assert_eq!(parse_env(Some(on)), Some(true), "{on}");
        }
        for off in ["0", "off", "false", "NO", " Off "] {
            assert_eq!(parse_env(Some(off)), Some(false), "{off}");
        }
        for unset in [None, Some("auto"), Some(""), Some("maybe")] {
            assert_eq!(parse_env(unset), None, "{unset:?}");
        }
    }
}
