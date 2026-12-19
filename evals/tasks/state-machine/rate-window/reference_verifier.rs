//! Owns: `rate_window::RateLimiter`
//!
//! Adopted Laws:
//! - **L1**: Recorded hits at `t` expire at exact boundary `now_ms >= t + window_ms`.
//! - **L2**: `check_and_record` allows a hit iff active hits `< limit`, and `remaining(now_ms)` matches `limit - active`.
//! - **L3**: `window_ms == 0` returns `ZeroWindow` and backwards timestamps return `ClockSkew` without recording.

use proptest::prelude::*;
use rate_window::{RateError, RateLimiter};

mod model {
    use super::*;

    #[derive(Debug, Clone)]
    pub struct RefRateLimiter {
        pub limit: u32,
        pub window_ms: u64,
        pub hits: Vec<u64>,
        pub last_ts: Option<u64>,
    }

    impl RefRateLimiter {
        pub fn new(limit: u32, window_ms: u64) -> Self {
            Self {
                limit,
                window_ms,
                hits: Vec::new(),
                last_ts: None,
            }
        }

        pub fn check_and_record(&mut self, now_ms: u64) -> Result<bool, RateError> {
            if self.last_ts.is_some_and(|prev| now_ms < prev) {
                return Err(RateError::ClockSkew);
            }
            self.hits.retain(|&t| now_ms.saturating_sub(t) < self.window_ms);
            self.last_ts = Some(now_ms);
            if (self.hits.len() as u32) < self.limit {
                self.hits.push(now_ms);
                Ok(true)
            } else {
                Ok(false)
            }
        }

        pub fn remaining(&self, now_ms: u64) -> u32 {
            let active = self
                .hits
                .iter()
                .filter(|&&t| now_ms.saturating_sub(t) < self.window_ms)
                .count() as u32;
            self.limit.saturating_sub(active)
        }
    }
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(64))]

    #[test]
    fn prop_rate_window_boundary_and_limit(
        limit in 1u32..=4,
        window_ms in 1u64..=10,
        deltas in prop::collection::vec(0u64..=12, 1..25),
    ) {
        let mut sut = RateLimiter::new(limit, window_ms).unwrap();
        let mut m = model::RefRateLimiter::new(limit, window_ms);
        let mut now: u64 = 1000;

        // Probe exact window_ms boundary directly after filling limit
        for _ in 0..=limit {
            let got = sut.check_and_record(now);
            let exp = m.check_and_record(now);
            prop_assert_eq!(got, exp, "L2[limit_bound] limit={} now={}", limit, now);
        }
        now = now.saturating_add(window_ms);
        let got_edge = sut.check_and_record(now);
        let exp_edge = m.check_and_record(now);
        prop_assert_eq!(got_edge, exp_edge, "L1[exact_window_edge] window_ms={} now={}", window_ms, now);

        for dt in deltas {
            now = now.saturating_add(dt);
            let got = sut.check_and_record(now);
            let exp = m.check_and_record(now);
            prop_assert_eq!(got, exp, "L1[check_and_record] now={} window_ms={}", now, window_ms);
            prop_assert_eq!(sut.remaining(now), m.remaining(now), "L2[remaining]");
            prop_assert_eq!(sut.last_ts(), m.last_ts, "L2[last_ts]");
        }
    }

    #[test]
    fn prop_rate_clock_skew_and_zero_window(
        limit in 0u32..=4,
        window_ms in 1u64..=20,
        base_ts in 10u64..1000,
        skew in 1u64..=10,
    ) {
        prop_assert_eq!(
            RateLimiter::new(limit, 0).err(),
            Some(RateError::ZeroWindow),
            "L3[zero_window]"
        );

        let mut sut = RateLimiter::new(limit.max(1), window_ms).unwrap();
        prop_assert_eq!(sut.check_and_record(base_ts), Ok(true), "L3[initial_hit]");
        let rem_before = sut.remaining(base_ts);
        let back_ts = base_ts - skew;
        prop_assert_eq!(
            sut.check_and_record(back_ts),
            Err(RateError::ClockSkew),
            "L3[clock_skew]"
        );
        prop_assert_eq!(sut.last_ts(), Some(base_ts), "L3[last_ts_unchanged]");
        prop_assert_eq!(sut.remaining(base_ts), rem_before, "L3[remaining_unchanged]");
    }
}
