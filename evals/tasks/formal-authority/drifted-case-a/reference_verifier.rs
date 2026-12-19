//! Owns: `job_queue::JobQueue`
//!
//! Adopted Laws:
//! - **L1**: `in_flight_len() <= max_in_flight()` always holds; `start` returns `CapacityExceeded` when full.
//! - **L2**: Completed or in-flight job IDs can never be started again (`DuplicateJob`).
//! - **L3**: `complete(id)` succeeds iff `id` is currently in flight, otherwise returns `NotInFlight`.

use job_queue::{JobQueue, QueueError};
use proptest::prelude::*;
use std::collections::BTreeSet;

mod model {
    use super::*;

    #[derive(Debug, Clone)]
    pub struct RefJobQueue {
        pub max_in_flight: usize,
        pub in_flight: BTreeSet<u64>,
        pub completed: BTreeSet<u64>,
    }

    impl RefJobQueue {
        pub fn new(max_in_flight: usize) -> Self {
            Self {
                max_in_flight: max_in_flight.max(1),
                in_flight: BTreeSet::new(),
                completed: BTreeSet::new(),
            }
        }

        pub fn start(&mut self, id: u64) -> Result<(), QueueError> {
            if self.in_flight.contains(&id) || self.completed.contains(&id) {
                return Err(QueueError::DuplicateJob);
            }
            if self.in_flight.len() >= self.max_in_flight {
                return Err(QueueError::CapacityExceeded);
            }
            self.in_flight.insert(id);
            Ok(())
        }

        pub fn complete(&mut self, id: u64) -> Result<(), QueueError> {
            if !self.in_flight.remove(&id) {
                return Err(QueueError::NotInFlight);
            }
            self.completed.insert(id);
            Ok(())
        }
    }
}

#[derive(Debug, Clone)]
enum Op {
    Start(u64),
    Complete(u64),
}

fn op_strategy() -> impl Strategy<Value = Op> {
    prop_oneof![
        (0u64..8).prop_map(Op::Start),
        (0u64..8).prop_map(Op::Complete),
    ]
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(64))]

    #[test]
    fn prop_job_queue_capacity_and_lifecycle(
        cap in 0usize..=4,
        ops in prop::collection::vec(op_strategy(), 1..30),
    ) {
        let mut sut = JobQueue::new(cap);
        let mut m = model::RefJobQueue::new(cap);
        prop_assert_eq!(sut.max_in_flight(), m.max_in_flight, "L1[cap_clamp]");

        for op in ops {
            match op {
                Op::Start(id) => {
                    let got = sut.start(id);
                    let exp = m.start(id);
                    prop_assert_eq!(got, exp, "L1[start_result] id={} cap={}", id, m.max_in_flight);
                    prop_assert!(sut.in_flight_len() <= sut.max_in_flight(), "L1[in_flight_bound]");
                }
                Op::Complete(id) => {
                    let got = sut.complete(id);
                    let exp = m.complete(id);
                    prop_assert_eq!(got, exp, "L2[complete_result] id={}", id);
                    prop_assert_eq!(sut.is_completed(id), m.completed.contains(&id), "L2[is_completed]");
                }
            }
            prop_assert_eq!(sut.in_flight_len(), m.in_flight.len(), "L1[in_flight_len]");
        }
    }

    #[test]
    fn prop_job_queue_complete_requires_in_flight(
        cap in 1usize..=4,
        id in 0u64..32,
    ) {
        let mut sut = JobQueue::new(cap);
        prop_assert_eq!(
            sut.complete(id),
            Err(QueueError::NotInFlight),
            "L3[complete_unknown]"
        );
        prop_assert_eq!(sut.start(id), Ok(()), "L3[start_ok]");
        prop_assert_eq!(sut.complete(id), Ok(()), "L3[complete_in_flight]");
        prop_assert_eq!(
            sut.complete(id),
            Err(QueueError::NotInFlight),
            "L3[complete_already_completed]"
        );
    }
}
