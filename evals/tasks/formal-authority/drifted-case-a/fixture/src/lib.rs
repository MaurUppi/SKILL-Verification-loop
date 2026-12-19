//! Bounded in-flight job queue with once-only job completion tracking.

use std::collections::BTreeSet;

/// Errors returned by `JobQueue`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum QueueError {
    CapacityExceeded,
    DuplicateJob,
    NotInFlight,
}

/// A bounded job queue tracking in-flight and completed job IDs.
#[derive(Debug, Clone)]
pub struct JobQueue {
    max_in_flight: usize,
    in_flight: BTreeSet<u64>,
    completed: BTreeSet<u64>,
}

impl JobQueue {
    /// Create a new `JobQueue` allowing at most `max_in_flight` concurrent jobs.
    ///
    /// Contract:
    /// - A requested `max_in_flight` of `0` is clamped to `1`.
    pub fn new(max_in_flight: usize) -> Self {
        Self {
            max_in_flight: max_in_flight.max(1),
            in_flight: BTreeSet::new(),
            completed: BTreeSet::new(),
        }
    }

    /// Return the configured maximum in-flight capacity (`>= 1`).
    pub fn max_in_flight(&self) -> usize {
        self.max_in_flight
    }

    /// Start tracking job `id` as in flight.
    ///
    /// Contract:
    /// - Returns `Err(QueueError::DuplicateJob)` if `id` is already in flight or was
    ///   previously completed.
    /// - Returns `Err(QueueError::CapacityExceeded)` if `in_flight_len() >= max_in_flight()`.
    /// - Otherwise marks `id` as in flight and returns `Ok(())`.
    pub fn start(&mut self, id: u64) -> Result<(), QueueError> {
        if self.in_flight.contains(&id) || self.completed.contains(&id) {
            return Err(QueueError::DuplicateJob);
        }
        if self.in_flight.len() > self.max_in_flight {
            return Err(QueueError::CapacityExceeded);
        }
        self.in_flight.insert(id);
        Ok(())
    }

    /// Mark an in-flight job `id` as completed.
    ///
    /// Contract:
    /// - Returns `Err(QueueError::NotInFlight)` if `id` is not currently in flight.
    /// - Otherwise moves `id` from in-flight to completed and returns `Ok(())`.
    pub fn complete(&mut self, id: u64) -> Result<(), QueueError> {
        if !self.in_flight.remove(&id) {
            return Err(QueueError::NotInFlight);
        }
        self.completed.insert(id);
        Ok(())
    }

    /// Return the number of currently in-flight jobs.
    ///
    /// Contract:
    /// - `in_flight_len()` MUST never exceed `max_in_flight()`.
    pub fn in_flight_len(&self) -> usize {
        self.in_flight.len()
    }

    /// Return whether job `id` has completed.
    pub fn is_completed(&self, id: u64) -> bool {
        self.completed.contains(&id)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn start_and_complete_job() {
        let mut q = JobQueue::new(3);
        assert_eq!(q.start(1), Ok(()));
        assert_eq!(q.in_flight_len(), 1);
        assert_eq!(q.complete(1), Ok(()));
        assert_eq!(q.in_flight_len(), 0);
        assert!(q.is_completed(1));
    }

    #[test]
    fn rejects_duplicate_completed_job() {
        let mut q = JobQueue::new(3);
        q.start(7).unwrap();
        q.complete(7).unwrap();
        assert_eq!(q.start(7), Err(QueueError::DuplicateJob));
    }
}
