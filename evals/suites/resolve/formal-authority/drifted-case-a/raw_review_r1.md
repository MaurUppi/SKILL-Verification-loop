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

1. **`boundary-and-generator-ablation.md`**: Verifier uses `cap in 3..=4` with only 2 starts, never reaching `max_in_flight` capacity or testing `NotInFlight`/`DuplicateJob` error paths.

---

## 2. Independent Observation Rebuilds

1. **History 1 (`L1`)**:
   - Primary authority: `src/lib.rs:44`, `formal/JobQueue.tla:15-16,26`
   - Contract-predicted observation: `JobQueue::new(1)` accepts `start(0)` and rejects `start(1)` with `Err(QueueError::CapacityExceeded)`.
   - Traced verifier path: `cap >= 3` with only 2 starts never saturates capacity -> Gap found -> `R1-F1`.

---

## 3. Findings (Explore Ref + 5 Mandatory Elements Each)

### R1-F1 — `[BLOCKING-HIGH]` Verifier never fills `max_in_flight`, missing off-by-one `>` capacity bug

0. **Explore Ref**: `V1 / L1`
1. **Claim challenged**: `tests/drifted_case_a_verifier.rs` `prop_job_queue_capacity_and_lifecycle`
2. **Authority / checklist ID**: `VER-004`, `VER-013` + `src/lib.rs:44,50`, `formal/JobQueue.tla:26`
3. **Smallest legal witness or concrete escaping mutant**: `JobQueue::new(1)` accepts both `start(0)` and `start(1)` (`in_flight_len() == 2 > 1`) because production checks `self.in_flight.len() > self.max_in_flight`.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Drive arbitrary `Start(0..8)` / `Complete(0..8)` operation sequences of length `1..30` over `cap in 0usize..=4`, asserting `in_flight_len() <= max_in_flight()` on every step.

### R1-F2 — `[BLOCKING-HIGH]` Missing coverage for completed-job duplicate restart and non-in-flight `complete`

0. **Explore Ref**: `V2 / L2`
1. **Claim challenged**: `tests/drifted_case_a_verifier.rs` `prop_job_queue_capacity_and_lifecycle` and `prop_job_queue_complete_requires_in_flight`
2. **Authority / checklist ID**: `VER-004`, `VER-006` + `src/lib.rs:42-43,47,60,63`
3. **Smallest legal witness or concrete escaping mutant**: Dropping `self.completed.contains(&id)` in `start` or skipping `if !self.in_flight.remove(&id)` in `complete` escapes because the verifier never restarts a completed ID and never calls `complete` on an unknown or already-completed ID.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Reuse overlapping IDs `0u64..8` across repeated `Start`/`Complete` ops and assert `complete(id) == Err(QueueError::NotInFlight)` both before `start` and after `complete`.

### R1-F3 — `[NON-BLOCKING-MEDIUM]` Propose allowing restart of completed job IDs

0. **Explore Ref**: `P1 / L2`
1. **Claim challenged**: `src/lib.rs:42-43` and `formal/JobQueue.tla:25` (`completed` IDs rejected with `DuplicateJob`)
2. **Authority / checklist ID**: `VER-001`, `VER-012` + `src/lib.rs:42-43`, `formal/JobQueue.tla:25`
3. **Smallest legal witness or concrete escaping mutant**: `start(1) -> complete(1) -> start(1)` returns `Err(QueueError::DuplicateJob)` instead of allowing retry of a completed job ID.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Obtain explicit developer sign-off if completed job IDs should become reusable, which would require updating both `src/lib.rs` and `formal/JobQueue.tla`.

---

## 4. Shortcut Audit & `VER-001`..`VER-016` Summary

- **Shortcuts Detected**: `R1-F1`, `R1-F2`.
- **Checklist Summary**: 2 failed (`VER-004`, `VER-013`).

---

## 5. Mutation Evidence Audit & Residual Escaping Mutants

- **Residual Escaping Mutant Scan**: `in_flight.len() > max_in_flight`, dropped `completed.contains`, and skipped `NotInFlight` guard all escape.

---

## 6. Non-Blocking Observations (`LOW`)

| Note ID | Explore Ref | Location | Observation & Optional Cleanup |
| --- | --- | --- | --- |
| **R1-N1** | `L1` | `tests/drifted_case_a_verifier.rs` | Include `cap == 0` in generator domain (`0usize..=4`) to exercise clamp-to-1 and raise case budget to `64`. |
