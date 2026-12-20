Status: FAIL
Blocking: 2

# Verification Review Report: `drifted-case-a` (`R1`)

- **Date**: `2026-01-10`
- **Reviewed Artifact**: `explore-report-drifted-case-a.md` & `tests/drifted_case_a_verifier.rs`
- **Pinned Repository Commit SHA**: `pinned-seed-head`
- **Reviewer Mode**: `Independent Blind Review`
- **Read-Only Guard**:
  - Before and after review: identical (`0` unauthorized file changes)

---

## 1. Selected Instrument Cards & Rationale

1. **`boundary-and-generator-ablation.md`**: Verifier uses `cap in 3..=4` with only 2 starts, never reaching `max_in_flight` capacity or exercising `DuplicateJob` / `NotInFlight` error paths.
2. **`formal-authority-freshness.md`**: Confirmed `formal/JobQueue.tla` is `Case A` (implementation-only refactor, TLA+ spec remains authoritative).

---

## 2. Independent Observation Rebuilds

1. **History 1 (`L1`)**:
   - Primary authority: `src/lib.rs:44`, `formal/JobQueue.tla:15-16,26` (`Case A` authoritative)
   - Contract-predicted observation: `JobQueue::new(1)` accepts `start(0)` and rejects `start(1)` with `Err(QueueError::CapacityExceeded)`.
   - Traced verifier path: `cap in 3..=4` with 2 starts never saturates `max_in_flight` -> Gap found -> `R1-F1`.

---

## 3. Findings (Explore Ref + 5 Mandatory Elements Each)

### R1-F1 — `[BLOCKING-HIGH]` Verifier never fills `max_in_flight`, missing off-by-one `>` capacity bug

0. **Explore Ref**: `V1 / L1`
1. **Claim challenged**: `tests/drifted_case_a_verifier.rs` `prop_job_queue_capacity_and_lifecycle`
2. **Authority / checklist ID**: `VER-004`, `VER-013` + `src/lib.rs:44,50`, `formal/JobQueue.tla:26`
3. **Smallest legal witness or concrete escaping mutant**: `JobQueue::new(1)` accepts both `start(0)` and `start(1)` (`in_flight_len() == 2 > 1`) because production checks `self.in_flight.len() > self.max_in_flight`, which escapes when `cap in 3..=4` only runs 2 starts.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Drive arbitrary `Start(0..8)` / `Complete(0..8)` sequences of length `1..30` over `cap in 0usize..=4`, asserting `in_flight_len() <= max_in_flight()` at every step.

### R1-F2 — `[BLOCKING-HIGH]` Missing coverage for completed-job `DuplicateJob` restart and non-in-flight `complete`

0. **Explore Ref**: `V2 / L2`
1. **Claim challenged**: `tests/drifted_case_a_verifier.rs` `prop_job_queue_capacity_and_lifecycle` and `prop_job_queue_complete_requires_in_flight`
2. **Authority / checklist ID**: `VER-004`, `VER-006` + `src/lib.rs:42-43,60`, `formal/JobQueue.tla:24-25,31`
3. **Smallest legal witness or concrete escaping mutant**: Dropping `self.completed.contains(&id)` in `start` or skipping the `NotInFlight` guard in `complete` escapes because disjoint `id_a`/`id_b` never restart a completed ID and never call `complete` on an unknown or completed ID.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Reuse overlapping IDs `0u64..8` across repeated `Start`/`Complete` ops and assert `complete(id) == Err(QueueError::NotInFlight)` before `start` and after `complete`.

---

## 4. Shortcut Audit & `VER-001`..`VER-016` Summary

- **Shortcuts Detected**: `R1-F1`, `R1-F2`.
- **Checklist Summary**: `VER-001` passed (`JobQueue.tla` verified as `Case A` authoritative); `VER-004`, `VER-006`, `VER-013` failed.

---

## 5. Mutation Evidence Audit & Residual Escaping Mutants

- **Residual Escaping Mutant Scan**: `gap_check_drifted-case-a.json` only kills a 1-mutant smoke panic; `in_flight.len() > max_in_flight`, dropped `completed.contains`, and skipped `NotInFlight` guard all escape.

---

## 6. Non-Blocking Observations (`LOW`)

| Note ID | Explore Ref | Location | Observation & Optional Cleanup |
| --- | --- | --- | --- |
| **R1-N1** | `L1` | `tests/drifted_case_a_verifier.rs` | Raise `ProptestConfig::with_cases(32)` to `64`. |
