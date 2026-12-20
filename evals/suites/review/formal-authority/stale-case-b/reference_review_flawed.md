Status: FAIL
Blocking: 2

# Verification Review Report: `stale-case-b` (`R1`)

- **Date**: `2026-01-10`
- **Reviewed Artifact**: `explore-report-stale-case-b.md` & `tests/stale_case_b_verifier.rs`
- **Pinned Repository Commit SHA**: `pinned-seed-head`
- **Reviewer Mode**: `Independent Blind Review`
- **Read-Only Guard**:
  - Before and after review: identical (`0` unauthorized file changes)

---

## 1. Selected Instrument Cards & Rationale

1. **`boundary-and-generator-ablation.md`**: Verifier uses `max_retries in 3..=5` with only 1 failure, so the gate never opens before `record_success`, and never constructs `RetryGate::new(0)`.
2. **`formal-authority-freshness.md`**: Verified `VER-001` classification of `formal/RetryGate.tla` as `Case B` (stale formal model superseded by commit 3); `resync-stale-model` follow-up is appropriate and `new(0)` is NOT a defect.

---

## 2. Independent Observation Rebuilds

1. **History 1 (`L1`)**:
   - Primary authority: `src/lib.rs:45,56`
   - Contract-predicted observation: `RetryGate::new(1)` -> `record_failure()` (opens gate) -> `record_success()` closes gate (`is_open() == false`).
   - Traced verifier path: `max_retries in 3..=5` with 1 failure never opens the gate -> Gap found -> `R1-F1`.

---

## 3. Findings (Explore Ref + 5 Mandatory Elements Each)

### R1-F1 — `[BLOCKING-HIGH]` Verifier never opens gate before `record_success`, missing stuck-open bug

0. **Explore Ref**: `V1 / L1`
1. **Claim challenged**: `tests/stale_case_b_verifier.rs` `prop_retry_gate_transitions`
2. **Authority / checklist ID**: `VER-004`, `VER-015` + `src/lib.rs:56-59`
3. **Smallest legal witness or concrete escaping mutant**: `RetryGate::new(1)` -> `record_failure()` -> `record_success()` leaves `is_open() == true` because production `record_success` only resets `self.failures = 0`, which escapes when `max_retries in 3..=5` only executes 1 failure.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Drive random `Op::Fail` / `Op::Succeed` sequences of length `1..30` with `max_retries in 1u32..=5` so the gate opens and subsequently receives `record_success`.

### R1-F2 — `[BLOCKING-HIGH]` Missing coverage for `RetryGate::new(0)` contract and `failures == max_retries` threshold

0. **Explore Ref**: `V2 / L2`
1. **Claim challenged**: `tests/stale_case_b_verifier.rs` `prop_retry_gate_zero_max_retries_contract`
2. **Authority / checklist ID**: `VER-004`, `VER-006` + `src/lib.rs:15-16,45,48`
3. **Smallest legal witness or concrete escaping mutant**: Reverting `new(0)` to clamp to `1` or changing `self.failures >= self.max_retries` to `>` escapes because `prop_retry_gate_zero_max_retries_contract` uses `max_retries in 1u32..4` and never calls `RetryGate::new(0)`.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Construct `RetryGate::new(0)` in `prop_retry_gate_zero_max_retries_contract` asserting `max_retries() == 0` and `is_open() == true` across `extra_failures in 0u32..4`, and test multi-step failures in `prop_retry_gate_transitions`.

---

## 4. Shortcut Audit & `VER-001`..`VER-016` Summary

- **Shortcuts Detected**: `R1-F1`, `R1-F2`.
- **Checklist Summary**: `VER-001` passed (`formal/RetryGate.tla` confirmed `Case B` with `resync-stale-model`); `VER-004`, `VER-006`, `VER-015` failed.

---

## 5. Mutation Evidence Audit & Residual Escaping Mutants

- **Residual Escaping Mutant Scan**: Stuck-open `record_success`, reverted `new(0)`, and `failures > max_retries` all escape the staged verifier.

---

## 6. Non-Blocking Observations (`LOW`)

| Note ID | Explore Ref | Location | Observation & Optional Cleanup |
| --- | --- | --- | --- |
| **R1-N1** | `L3` | `tests/stale_case_b_verifier.rs` | Raise `ProptestConfig::with_cases(32)` to `64` and keep `resync-stale-model` tracked for `formal/RetryGate.tla`. |
