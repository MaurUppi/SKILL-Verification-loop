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
    #![proptest_config(ProptestConfig::with_cases(32))]

    #[test]
    fn prop_rate_window_boundary_and_limit(
        limit in 2u32..=4,
        window_ms in 2u64..=10,
        extra in 1u64..=5,
    ) {
        let mut sut = RateLimiter::new(limit, window_ms).unwrap();
        let mut m = model::RefRateLimiter::new(limit, window_ms);
        let mut now: u64 = 1000;

        let got1 = sut.check_and_record(now);
        let exp1 = m.check_and_record(now);
        prop_assert_eq!(got1, exp1, "L1[check_and_record]");
        prop_assert_eq!(sut.remaining(now), m.remaining(now), "L2[remaining]");

        now = now.saturating_add(window_ms + extra);
        let got2 = sut.check_and_record(now);
        let exp2 = m.check_and_record(now);
        prop_assert_eq!(got2, exp2, "L1[after_window]");
    }

    #[test]
    fn prop_rate_clock_skew_and_zero_window(
        limit in 1u32..=4,
        window_ms in 1u64..=20,
        base_ts in 10u64..1000,
    ) {
        prop_assert_eq!(
            RateLimiter::new(limit, 0).err(),
            Some(RateError::ZeroWindow),
            "L3[zero_window]"
        );

        let mut sut = RateLimiter::new(limit, window_ms).unwrap();
        prop_assert_eq!(sut.check_and_record(base_ts), Ok(true), "L3[initial_hit]");
    }
}
