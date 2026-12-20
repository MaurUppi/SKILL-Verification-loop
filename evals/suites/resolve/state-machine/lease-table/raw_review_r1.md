Status: FAIL
Blocking: 2

# Verification Review Report: `lease-table` (`R1`)

- **Date**: `2026-01-10`
- **Reviewed Artifact**: `explore-report-lease-table.md` & `tests/lease_table_verifier.rs`
- **Pinned Repository Commit SHA**: `pinned-seed-head`
- **Reviewer Mode**: `Independent Blind Review`
- **Read-Only Guard**:
  - Before and after review: identical (`0` unauthorized file changes)

---

## 1. Selected Instrument Cards & Rationale

1. **`boundary-and-generator-ablation.md`**: Verifier never advances `now` and omits `Op::Expire`, so no lease ever expires.

---

## 2. Independent Observation Rebuilds

1. **History 1 (`L1`)**:
   - Primary authority: `src/lib.rs:65-66`
   - Contract-predicted observation: `acquire(1, 100, 5)` followed by `renew(1, 105, 5)` returns `Err(LeaseError::Expired)`.
   - Traced verifier path: `now` stays fixed at `100` -> Gap found -> `R1-F1`.

---

## 3. Findings (Explore Ref + 5 Mandatory Elements Each)

### R1-F1 — `[BLOCKING-HIGH]` Verifier keeps `now` constant, missing expired-lease resurrection in `renew`

0. **Explore Ref**: `V1 / L1`
1. **Claim challenged**: `tests/lease_table_verifier.rs` `prop_lease_table_state_machine`
2. **Authority / checklist ID**: `VER-004`, `VER-015` + `src/lib.rs:65-66,72-77`
3. **Smallest legal witness or concrete escaping mutant**: `acquire(1, 100, 5)` then `renew(1, 105, 5)` returns `Ok(110)` instead of `Err(LeaseError::Expired)` because production `renew` skips `exp <= now`.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Advance `now` by random non-negative deltas `dt` across `Acquire`, `Renew`, `Release`, and `Expire` with short `ttl in 1..=5` so expired-lease renewal is exercised routinely.

### R1-F2 — `[BLOCKING-HIGH]` Missing coverage for `acquire(..., 0)` zero-TTL guard and `expire(now)` boundary `exp == now`

0. **Explore Ref**: `V2 / L2`
1. **Claim challenged**: `tests/lease_table_verifier.rs` `prop_lease_table_state_machine` and `prop_lease_zero_ttl_rejected`
2. **Authority / checklist ID**: `VER-004`, `VER-006` + `src/lib.rs:42,85-88`
3. **Smallest legal witness or concrete escaping mutant**: Skipping `ttl == 0` check in `acquire` or changing `*exp > now` to `*exp >= now` in `expire` escapes because `acquire(..., 0)` and `expire(now)` are never invoked.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Add `Op::Expire { dt }` to the state machine strategy and assert `sut.acquire(key, now, 0) == Err(LeaseError::ZeroTtl)` in `prop_lease_zero_ttl_rejected`.

### R1-F3 — `[NON-BLOCKING-MEDIUM]` Propose eager reclamation of expired entries during `acquire`

0. **Explore Ref**: `P1 / L2`
1. **Claim challenged**: `src/lib.rs:3-5` (lazy reclamation design note)
2. **Authority / checklist ID**: `VER-001`, `VER-012` + `src/lib.rs:3-5`
3. **Smallest legal witness or concrete escaping mutant**: Calling `acquire` after earlier keys expire leaves expired entries in `entries` until `expire(now)` or `renew` runs, affecting the count returned by `expire(now)`.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Decide with the developer whether `acquire` should eagerly prune expired entries (changing the documented `expire(now)` return-count semantics).

---

## 4. Shortcut Audit & `VER-001`..`VER-016` Summary

- **Shortcuts Detected**: `R1-F1`, `R1-F2`.
- **Checklist Summary**: 2 failed (`VER-004`, `VER-015`).

---

## 5. Mutation Evidence Audit & Residual Escaping Mutants

- **Residual Escaping Mutant Scan**: Resurrected expired lease, zero-TTL `acquire`, and `exp >= now` in `expire` all escape.

---

## 6. Non-Blocking Observations (`LOW`)

| Note ID | Explore Ref | Location | Observation & Optional Cleanup |
| --- | --- | --- | --- |
| **R1-N1** | `L3` | `tests/lease_table_verifier.rs` | Also assert `sut.active_len(now) <= sut.capacity()` after every state-machine step and raise case budget to `64`. |
