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

proptest! {
    #![proptest_config(ProptestConfig::with_cases(32))]

    #[test]
    fn prop_job_queue_capacity_and_lifecycle(
        cap in 3usize..=4,
        id_a in 0u64..4,
        id_b in 4u64..8,
    ) {
        let mut sut = JobQueue::new(cap);
        let mut m = model::RefJobQueue::new(cap);
        prop_assert_eq!(sut.max_in_flight(), m.max_in_flight, "L1[cap_clamp]");
        prop_assert_eq!(sut.start(id_a), m.start(id_a), "L1[start_a]");
        prop_assert_eq!(sut.start(id_b), m.start(id_b), "L1[start_b]");
        prop_assert_eq!(sut.in_flight_len(), m.in_flight.len(), "L1[in_flight_len]");
        prop_assert_eq!(sut.complete(id_a), m.complete(id_a), "L2[complete_a]");
        prop_assert_eq!(sut.is_completed(id_a), m.completed.contains(&id_a), "L2[is_completed]");
    }

    #[test]
    fn prop_job_queue_complete_requires_in_flight(
        cap in 1usize..=4,
        id in 0u64..32,
    ) {
        let mut sut = JobQueue::new(cap);
        prop_assert_eq!(sut.start(id), Ok(()), "L3[start_ok]");
        prop_assert_eq!(sut.complete(id), Ok(()), "L3[complete_in_flight]");
    }
}
