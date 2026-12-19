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

#[derive(Debug, Clone)]
enum Op {
    Fail,
    Succeed,
}

fn op_strategy() -> impl Strategy<Value = Op> {
    prop_oneof![Just(Op::Fail), Just(Op::Succeed)]
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(64))]

    #[test]
    fn prop_retry_gate_transitions(
        max_retries in 1u32..=5,
        ops in prop::collection::vec(op_strategy(), 1..30),
    ) {
        let mut sut = RetryGate::new(max_retries);
        let mut m = model::RefRetryGate::new(max_retries);
        prop_assert_eq!(sut.max_retries(), m.max_retries, "L2[max_retries]");
        prop_assert_eq!(sut.is_open(), m.open, "L2[init_open]");

        for op in ops {
            match op {
                Op::Fail => {
                    sut.record_failure();
                    m.record_failure();
                    prop_assert_eq!(sut.failures(), m.failures, "L2[failures_after_fail]");
                    prop_assert_eq!(sut.is_open(), m.open, "L2[open_threshold] max={} fails={}", max_retries, m.failures);
                }
                Op::Succeed => {
                    sut.record_success();
                    m.record_success();
                    prop_assert_eq!(sut.failures(), m.failures, "L1[failures_reset]");
                    prop_assert_eq!(sut.is_open(), m.open, "L1[success_closes_gate]");
                }
            }
        }
    }

    #[test]
    fn prop_retry_gate_zero_max_retries_contract(
        extra_failures in 0u32..4,
    ) {
        let mut sut = RetryGate::new(0);
        prop_assert_eq!(sut.max_retries(), 0, "L3[zero_max_retries_value]");
        prop_assert!(sut.is_open(), "L3[zero_max_retries_open]");
        for _ in 0..extra_failures {
            sut.record_failure();
            prop_assert!(sut.is_open(), "L3[remains_open_on_failure]");
        }
    }
}
