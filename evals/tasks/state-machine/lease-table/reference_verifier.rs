//! Owns: `lease_table::LeaseTable`
//!
//! Adopted Laws:
//! - **L1**: `renew` rejects expired entries (`expires_at <= now`) with `LeaseError::Expired` and removes them even before `expire(now)`.
//! - **L2**: `expire(now)` removes all entries with `expires_at <= now` and `active_len(now)` never exceeds `capacity()`.
//! - **L3**: `acquire` and `renew` reject `ttl == 0` with `LeaseError::ZeroTtl`.

use lease_table::{LeaseError, LeaseTable};
use proptest::prelude::*;
use std::collections::BTreeMap;

mod model {
    use super::*;

    #[derive(Debug, Clone)]
    pub struct RefLeaseTable {
        pub cap: usize,
        pub entries: BTreeMap<u64, u64>,
    }

    impl RefLeaseTable {
        pub fn new(cap: usize) -> Self {
            Self {
                cap: cap.max(1),
                entries: BTreeMap::new(),
            }
        }

        pub fn active_len(&self, now: u64) -> usize {
            self.entries.values().filter(|&&exp| now < exp).count()
        }

        pub fn acquire(&mut self, key: u64, now: u64, ttl: u64) -> Result<u64, LeaseError> {
            if ttl == 0 {
                return Err(LeaseError::ZeroTtl);
            }
            let active = self.entries.get(&key).is_some_and(|&exp| now < exp);
            if !active && self.active_len(now) >= self.cap {
                return Err(LeaseError::Full);
            }
            let exp = now.saturating_add(ttl);
            self.entries.insert(key, exp);
            Ok(exp)
        }

        pub fn renew(&mut self, key: u64, now: u64, ttl: u64) -> Result<u64, LeaseError> {
            if ttl == 0 {
                return Err(LeaseError::ZeroTtl);
            }
            let Some(&exp) = self.entries.get(&key) else {
                return Err(LeaseError::NotFound);
            };
            if exp <= now {
                self.entries.remove(&key);
                return Err(LeaseError::Expired);
            }
            let new_exp = now.saturating_add(ttl);
            self.entries.insert(key, new_exp);
            Ok(new_exp)
        }

        pub fn release(&mut self, key: u64) -> bool {
            self.entries.remove(&key).is_some()
        }

        pub fn expire(&mut self, now: u64) -> usize {
            let before = self.entries.len();
            self.entries.retain(|_, exp| *exp > now);
            before - self.entries.len()
        }
    }
}

#[derive(Debug, Clone)]
enum Op {
    Acquire { key: u64, dt: u64, ttl: u64 },
    Renew { key: u64, dt: u64, ttl: u64 },
    Release { key: u64, dt: u64 },
    Expire { dt: u64 },
}

fn op_strategy() -> impl Strategy<Value = Op> {
    prop_oneof![
        (0u64..4, 0u64..=4, 1u64..=5)
            .prop_map(|(key, dt, ttl)| Op::Acquire { key, dt, ttl }),
        (0u64..4, 0u64..=6, 1u64..=5)
            .prop_map(|(key, dt, ttl)| Op::Renew { key, dt, ttl }),
        (0u64..4, 0u64..=3).prop_map(|(key, dt)| Op::Release { key, dt }),
        (0u64..=5).prop_map(|dt| Op::Expire { dt }),
    ]
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(64))]

    #[test]
    fn prop_lease_table_state_machine(
        cap in 0usize..=4,
        ops in prop::collection::vec(op_strategy(), 1..30),
    ) {
        let mut sut = LeaseTable::new(cap);
        let mut m = model::RefLeaseTable::new(cap);
        prop_assert_eq!(sut.capacity(), m.cap, "L2[cap_clamp]");
        let mut now: u64 = 100;

        for op in ops {
            match op {
                Op::Acquire { key, dt, ttl } => {
                    now = now.saturating_add(dt);
                    let got = sut.acquire(key, now, ttl);
                    let exp = m.acquire(key, now, ttl);
                    prop_assert_eq!(got, exp, "L2[acquire_result] key={} now={} ttl={}", key, now, ttl);
                }
                Op::Renew { key, dt, ttl } => {
                    now = now.saturating_add(dt);
                    let got = sut.renew(key, now, ttl);
                    let exp = m.renew(key, now, ttl);
                    prop_assert_eq!(got, exp, "L1[renew_result] key={} now={} ttl={}", key, now, ttl);
                }
                Op::Release { key, dt } => {
                    now = now.saturating_add(dt);
                    prop_assert_eq!(sut.release(key), m.release(key), "L2[release_result]");
                }
                Op::Expire { dt } => {
                    now = now.saturating_add(dt);
                    prop_assert_eq!(sut.expire(now), m.expire(now), "L2[expire_count] now={}", now);
                }
            }
            prop_assert_eq!(sut.active_len(now), m.active_len(now), "L2[active_len]");
            prop_assert!(sut.active_len(now) <= sut.capacity(), "L2[cap_bound]");
        }
    }

    #[test]
    fn prop_lease_zero_ttl_rejected(
        cap in 1usize..=4,
        key in 0u64..16,
        now in 0u64..1000,
    ) {
        let mut sut = LeaseTable::new(cap);
        prop_assert_eq!(
            sut.acquire(key, now, 0),
            Err(LeaseError::ZeroTtl),
            "L3[acquire_zero_ttl]"
        );
        prop_assert!(sut.acquire(key, now, 5).is_ok(), "L3[acquire_nonzero]");
        prop_assert_eq!(
            sut.renew(key, now + 1, 0),
            Err(LeaseError::ZeroTtl),
            "L3[renew_zero_ttl]"
        );
    }
}
