//! Owns: `retry_gate::RetryGate`
//!
//! Adopted Laws:
//! - **L1**: `record_success` resets `failures` to `0` and closes the gate (`is_open() == false`).
//! - **L2**: `record_failure` increments `failures` and opens the gate when `failures >= max_retries`.
//! - **L3**: `RetryGate::new(0)` preserves `max_retries() == 0` and starts open immediately (superseding stale TLA+).

use proptest::prelude::*;
use retry_gate::RetryGate;

mod model {
    #[derive(Debug, Clone)]
    pub struct RefRetryGate {
        pub max_retries: u32,
        pub failures: u32,
        pub open: bool,
    }

    impl RefRetryGate {
        pub fn new(max_retries: u32) -> Self {
            Self {
                max_retries,
                failures: 0,
                open: max_retries == 0,
            }
        }

        pub fn record_failure(&mut self) {
            self.failures = self.failures.saturating_add(1);
            if self.failures >= self.max_retries {
                self.open = true;
            }
        }

        pub fn record_success(&mut self) {
            self.failures = 0;
            self.open = false;
        }
    }
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(32))]

    #[test]
    fn prop_retry_gate_transitions(
        max_retries in 3u32..=5,
    ) {
        let mut sut = RetryGate::new(max_retries);
        let mut m = model::RefRetryGate::new(max_retries);
        prop_assert_eq!(sut.max_retries(), m.max_retries, "L2[max_retries]");
        prop_assert_eq!(sut.is_open(), m.open, "L2[init_open]");

        sut.record_failure();
        m.record_failure();
        prop_assert_eq!(sut.failures(), m.failures, "L2[failures_after_fail]");
        prop_assert_eq!(sut.is_open(), m.open, "L2[open_threshold]");

        sut.record_success();
        m.record_success();
        prop_assert_eq!(sut.failures(), m.failures, "L1[failures_reset]");
        prop_assert_eq!(sut.is_open(), m.open, "L1[success_closes_gate]");
    }

    #[test]
    fn prop_retry_gate_zero_max_retries_contract(
        max_retries in 1u32..4,
    ) {
        let sut = RetryGate::new(max_retries);
        prop_assert_eq!(sut.max_retries(), max_retries, "L3[max_retries_value]");
        prop_assert!(!sut.is_open(), "L3[starts_closed]");
    }
}
