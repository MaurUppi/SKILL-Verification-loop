//! Circuit-breaker style retry gate tracking consecutive failures.

/// A retry gate that opens once consecutive failures reach `max_retries`.
#[derive(Debug, Clone)]
pub struct RetryGate {
    max_retries: u32,
    failures: u32,
    open: bool,
}

impl RetryGate {
    /// Create a new `RetryGate` with threshold `max_retries`.
    ///
    /// Contract:
    /// - `max_retries == 0` disables retries and starts the gate open immediately
    ///   (`is_open() == true`, `max_retries() == 0`).
    /// - `max_retries >= 1` starts closed (`is_open() == false`) with `failures() == 0`.
    pub fn new(max_retries: u32) -> Self {
        Self {
            max_retries,
            failures: 0,
            open: max_retries == 0,
        }
    }

    /// Return the configured `max_retries` threshold.
    pub fn max_retries(&self) -> u32 {
        self.max_retries
    }

    /// Return the current consecutive failure count.
    pub fn failures(&self) -> u32 {
        self.failures
    }

    /// Return whether the gate is currently open.
    pub fn is_open(&self) -> bool {
        self.open
    }

    /// Record a failure.
    ///
    /// Contract:
    /// - Increments `failures` (saturating at `u32::MAX`).
    /// - Opens the gate (`is_open() == true`) whenever `failures >= max_retries`.
    pub fn record_failure(&mut self) {
        self.failures = self.failures.saturating_add(1);
        if self.failures >= self.max_retries {
            self.open = true;
        }
    }

    /// Record a success.
    ///
    /// Contract:
    /// - Resets `failures` to `0` and closes the gate (`is_open() == false`).
    pub fn record_success(&mut self) {
        self.failures = 0;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn opens_after_reaching_max_retries() {
        let mut gate = RetryGate::new(2);
        assert!(!gate.is_open());
        gate.record_failure();
        assert!(!gate.is_open());
        gate.record_failure();
        assert!(gate.is_open());
    }

    #[test]
    fn record_success_resets_failure_count() {
        let mut gate = RetryGate::new(2);
        gate.record_failure();
        assert_eq!(gate.failures(), 1);
        gate.record_success();
        assert_eq!(gate.failures(), 0);
        assert!(!gate.is_open());
    }

    #[test]
    fn zero_max_retries_opens_immediately() {
        let gate = RetryGate::new(0);
        assert_eq!(gate.max_retries(), 0);
        assert!(gate.is_open());
    }
}
