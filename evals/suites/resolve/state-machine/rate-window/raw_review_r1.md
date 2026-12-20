Status: FAIL
Blocking: 2

# Verification Review Report: `rate-window` (`R1`)

- **Date**: `2026-01-10`
- **Reviewed Artifact**: `explore-report-rate-window.md` & `tests/rate_window_verifier.rs`
- **Pinned Repository Commit SHA**: `pinned-seed-head`
- **Reviewer Mode**: `Independent Blind Review`
- **Read-Only Guard**:
  - Before and after review: identical (`0` unauthorized file changes)

---

## 1. Selected Instrument Cards & Rationale

1. **`boundary-and-generator-ablation.md`**: Verifier advances time by `window_ms + extra` (`extra >= 1`) and never fills `limit`, masking both the exact `>= window_ms` eviction edge and `<= limit` overflow.

---

## 2. Independent Observation Rebuilds

1. **History 1 (`L1`)**:
   - Primary authority: `src/lib.rs:43`
   - Contract-predicted observation: Filling `limit` hits at `t`, then calling `check_and_record(t + window_ms)` evicts the expired hits and returns `Ok(true)`.
   - Traced verifier path: `now` jumps by `window_ms + extra` with only 1 hit -> Gap found -> `R1-F1`.

---

## 3. Findings (Explore Ref + 5 Mandatory Elements Each)

### R1-F1 — `[BLOCKING-HIGH]` Verifier skips exact `dt == window_ms` eviction boundary

0. **Explore Ref**: `V1 / L1`
1. **Claim challenged**: `tests/rate_window_verifier.rs` `prop_rate_window_boundary_and_limit`
2. **Authority / checklist ID**: `VER-004`, `VER-013` + `src/lib.rs:43,51`
3. **Smallest legal witness or concrete escaping mutant**: After filling `limit` hits at `now`, calling `check_and_record(now + window_ms)` returns `Ok(false)` instead of `Ok(true)` because production uses `> self.window_ms`.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Fill up to `limit + 1` hits at `now`, probe exact `now + window_ms`, and then drive random `deltas in 0u64..=12` comparing against `RefRateLimiter`.

### R1-F2 — `[BLOCKING-HIGH]` Missing coverage for `ClockSkew` rejection and `active == limit` saturation

0. **Explore Ref**: `V2 / L2`
1. **Claim challenged**: `tests/rate_window_verifier.rs` `prop_rate_window_boundary_and_limit` and `prop_rate_clock_skew_and_zero_window`
2. **Authority / checklist ID**: `VER-004`, `VER-006` + `src/lib.rs:41-45,47,58`
3. **Smallest legal witness or concrete escaping mutant**: Disabling backwards-timestamp `ClockSkew` check or changing `< self.limit` to `<= self.limit` escapes because `back_ts < base_ts` is never called and active hits never reach `limit`.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Exercise `limit + 1` consecutive hits at the same timestamp and test backwards `base_ts - skew` asserting `Err(RateError::ClockSkew)` with unchanged `last_ts()` and `remaining()`.

### R1-F3 — `[NON-BLOCKING-MEDIUM]` Claimed `RateLimiter::new(0, 10)` returns `Err(RateError::ZeroWindow)`

0. **Explore Ref**: `V1 / L3`
1. **Claim challenged**: `src/lib.rs:26-36`
2. **Authority / checklist ID**: `VER-001` + `src/lib.rs:25`
3. **Smallest legal witness or concrete escaping mutant**: Reviewer suspects `RateLimiter::new(0, 10)` fails with `Err(RateError::ZeroWindow)` when `limit == 0`.
4. **Evidence status**: `proposed experiment`
5. **Smallest general repair**: Verify whether `limit == 0` with `window_ms > 0` succeeds as documented.

---

## 4. Shortcut Audit & `VER-001`..`VER-016` Summary

- **Shortcuts Detected**: `R1-F1`, `R1-F2`.
- **Checklist Summary**: 2 failed (`VER-004`, `VER-013`).

---

## 5. Mutation Evidence Audit & Residual Escaping Mutants

- **Residual Escaping Mutant Scan**: `> self.window_ms`, disabled `ClockSkew`, and `<= self.limit` all escape.

---

## 6. Non-Blocking Observations (`LOW`)

| Note ID | Explore Ref | Location | Observation & Optional Cleanup |
| --- | --- | --- | --- |
| **R1-N1** | `L2` | `tests/rate_window_verifier.rs` | Assert `sut.last_ts() == m.last_ts` after every step and raise case budget to `64`. |
