//! Sliding-window rate limiter with monotonic millisecond timestamps.

use std::collections::VecDeque;

/// Errors returned by `RateLimiter`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RateError {
    ClockSkew,
    ZeroWindow,
}

/// A fixed-capacity sliding-window rate limiter.
#[derive(Debug, Clone)]
pub struct RateLimiter {
    limit: u32,
    window_ms: u64,
    hits: VecDeque<u64>,
    last_ts: Option<u64>,
}

impl RateLimiter {
    /// Create a new `RateLimiter` permitting at most `limit` hits per `window_ms`.
    ///
    /// Contract:
    /// - Returns `Err(RateError::ZeroWindow)` when `window_ms == 0`.
    pub fn new(limit: u32, window_ms: u64) -> Result<Self, RateError> {
        if window_ms == 0 {
            return Err(RateError::ZeroWindow);
        }
        Ok(Self {
            limit,
            window_ms,
            hits: VecDeque::new(),
            last_ts: None,
        })
    }

    /// Evaluate and record a hit at `now_ms`.
    ///
    /// Contract:
    /// - If `last_ts` is `Some(prev)` and `now_ms < prev`, returns `Err(RateError::ClockSkew)`
    ///   without recording a hit or mutating `last_ts`.
    /// - Any recorded hit at `t` expires when `now_ms.saturating_sub(t) >= window_ms`.
    /// - Allows and records the hit (returning `Ok(true)`) iff active hits `< limit`;
    ///   otherwise returns `Ok(false)`.
    pub fn check_and_record(&mut self, now_ms: u64) -> Result<bool, RateError> {
        if self.last_ts.is_some_and(|prev| now_ms < prev) {
            return Err(RateError::ClockSkew);
        }
        while let Some(&oldest) = self.hits.front() {
            if now_ms.saturating_sub(oldest) > self.window_ms {
                self.hits.pop_front();
            } else {
                break;
            }
        }
        self.last_ts = Some(now_ms);
        if (self.hits.len() as u32) < self.limit {
            self.hits.push_back(now_ms);
            Ok(true)
        } else {
            Ok(false)
        }
    }

    /// Return the number of remaining hits available at `now_ms`.
    pub fn remaining(&self, now_ms: u64) -> u32 {
        let active = self
            .hits
            .iter()
            .filter(|&&t| now_ms.saturating_sub(t) < self.window_ms)
            .count() as u32;
        self.limit.saturating_sub(active)
    }

    /// Return the last accepted timestamp, if any.
    pub fn last_ts(&self) -> Option<u64> {
        self.last_ts
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn allows_within_limit_and_resets_after_window() {
        let mut rl = RateLimiter::new(2, 10).unwrap();
        assert_eq!(rl.check_and_record(100), Ok(true));
        assert_eq!(rl.check_and_record(101), Ok(true));
        assert_eq!(rl.check_and_record(102), Ok(false));
        assert_eq!(rl.check_and_record(115), Ok(true));
    }

    #[test]
    fn rejects_backwards_clock() {
        let mut rl = RateLimiter::new(2, 10).unwrap();
        assert_eq!(rl.check_and_record(50), Ok(true));
        assert_eq!(rl.check_and_record(49), Err(RateError::ClockSkew));
        assert_eq!(rl.last_ts(), Some(50));
    }
}
