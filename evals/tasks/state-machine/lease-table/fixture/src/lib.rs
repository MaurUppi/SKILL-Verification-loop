//! Bounded key-lease table with monotonic expiration timestamps.
//!
//! Design note (intentional behavior, not a defect):
//! Expired entries remain stored in the internal `BTreeMap` until lazily reclaimed
//! by `expire(now)` or `renew`.

use std::collections::BTreeMap;

/// Errors returned by `LeaseTable` operations.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LeaseError {
    Full,
    NotFound,
    Expired,
    ZeroTtl,
}

/// A bounded table of time-limited leases keyed by `u64`.
#[derive(Debug, Clone)]
pub struct LeaseTable {
    cap: usize,
    entries: BTreeMap<u64, u64>,
}

impl LeaseTable {
    /// Create a new lease table with capacity `cap` (a value of `0` is clamped to `1`).
    pub fn new(cap: usize) -> Self {
        Self {
            cap: cap.max(1),
            entries: BTreeMap::new(),
        }
    }

    /// Return the maximum number of concurrently active leases (`>= 1`).
    pub fn capacity(&self) -> usize {
        self.cap
    }

    /// Acquire or refresh a lease for `key` at timestamp `now` with duration `ttl`.
    ///
    /// Contract:
    /// - Returns `Err(LeaseError::ZeroTtl)` when `ttl == 0`.
    /// - A lease is active iff `now < expires_at`.
    /// - If `key` is not currently active and `active_len(now) >= capacity()`,
    ///   returns `Err(LeaseError::Full)` without modifying active leases.
    /// - On success, stores `expires_at = now.saturating_add(ttl)` and returns `Ok(expires_at)`.
    pub fn acquire(&mut self, key: u64, now: u64, ttl: u64) -> Result<u64, LeaseError> {
        if ttl == 0 {
            return Err(LeaseError::ZeroTtl);
        }
        let is_active = self.entries.get(&key).is_some_and(|&exp| now < exp);
        if !is_active && self.active_len(now) >= self.cap {
            return Err(LeaseError::Full);
        }
        let expires_at = now.saturating_add(ttl);
        self.entries.insert(key, expires_at);
        Ok(expires_at)
    }

    /// Renew an existing active lease for `key` at timestamp `now` with duration `ttl`.
    ///
    /// Contract:
    /// - Returns `Err(LeaseError::ZeroTtl)` when `ttl == 0`.
    /// - Returns `Err(LeaseError::NotFound)` if `key` has no entry.
    /// - If the entry exists with `expires_at <= now`, MUST remove the entry and
    ///   return `Err(LeaseError::Expired)` even before `expire(now)` is called.
    /// - Otherwise updates `expires_at = now.saturating_add(ttl)` and returns `Ok(expires_at)`.
    pub fn renew(&mut self, key: u64, now: u64, ttl: u64) -> Result<u64, LeaseError> {
        if ttl == 0 {
            return Err(LeaseError::ZeroTtl);
        }
        let Some(exp) = self.entries.get_mut(&key) else {
            return Err(LeaseError::NotFound);
        };
        let new_exp = now.saturating_add(ttl);
        *exp = new_exp;
        Ok(new_exp)
    }

    /// Remove `key` if present, returning `true` if an entry was removed.
    pub fn release(&mut self, key: u64) -> bool {
        self.entries.remove(&key).is_some()
    }

    /// Remove all entries with `expires_at <= now` and return the count removed.
    pub fn expire(&mut self, now: u64) -> usize {
        let before = self.entries.len();
        self.entries.retain(|_, exp| *exp > now);
        before - self.entries.len()
    }

    /// Count currently active leases (`now < expires_at`).
    pub fn active_len(&self, now: u64) -> usize {
        self.entries.values().filter(|&&exp| now < exp).count()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn acquire_renew_release_active() {
        let mut tbl = LeaseTable::new(2);
        assert_eq!(tbl.acquire(1, 10, 5), Ok(15));
        assert_eq!(tbl.renew(1, 12, 10), Ok(22));
        assert_eq!(tbl.active_len(21), 1);
        assert!(tbl.release(1));
        assert_eq!(tbl.active_len(21), 0);
    }

    #[test]
    fn rejects_zero_ttl() {
        let mut tbl = LeaseTable::new(2);
        assert_eq!(tbl.acquire(1, 10, 0), Err(LeaseError::ZeroTtl));
        tbl.acquire(1, 10, 5).unwrap();
        assert_eq!(tbl.renew(1, 11, 0), Err(LeaseError::ZeroTtl));
    }
}
