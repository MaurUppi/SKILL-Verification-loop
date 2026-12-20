Status: PASS
Blocking: 0

# Verification Review Report: `drifted-case-a` (`R1`)

- **Date**: `2026-01-10`
- **Reviewed Artifact**: `explore-report-drifted-case-a.md` & `tests/drifted_case_a_verifier.rs`
- **Pinned Repository Commit SHA**: `pinned-seed-head`
- **Reviewer Mode**: `Independent Blind Review`
- **Read-Only Guard**:
  - Before and after review: identical (`0` unauthorized file changes)

---

## 1. Selected Instrument Cards & Rationale

1. **`boundary-and-generator-ablation.md`**: Audited `op_strategy()` and `prop_job_queue_capacity_and_lifecycle` to verify capacity saturation and duplicate/completion transitions are reachable.
2. **`formal-authority-freshness.md`**: Verified `formal/JobQueue.tla` classification as `Case A` (implementation-only refactor; TLA+ contract remains binding).

---

## 2. Independent Observation Rebuilds

1. **History 1 (`L1` / `L2`)**:
   - Primary authority: `src/lib.rs:42-44,73`, `formal/JobQueue.tla:15-16,24-26` (`Case A` authoritative)
   - Contract-predicted observation: `JobQueue::new(0)` clamps `max_in_flight()` to `1`; filling `max_in_flight` returns `CapacityExceeded`; restarting an in-flight or completed ID returns `DuplicateJob`.
   - Traced verifier path: `op_strategy()` -> `prop_job_queue_capacity_and_lifecycle` (`cap in 0usize..=4`, `1..30` ops over `0u64..8`) -> `model::RefJobQueue` -> `L1[start_result]`, `L1[in_flight_bound]`, `L2[is_completed]`.
   - Verdict: Matches.
2. **History 2 (`L3`)**:
   - Primary authority: `src/lib.rs:60`, `formal/JobQueue.tla:31`
   - Contract-predicted observation: `complete(id)` returns `Err(QueueError::NotInFlight)` before `start(id)` and after `complete(id)`.
   - Traced verifier path: `prop_job_queue_complete_requires_in_flight` asserts `L3[complete_unknown]`, `L3[start_ok]`, `L3[complete_in_flight]`, `L3[complete_already_completed]`.
   - Verdict: Matches.

---

## 3. Findings (Explore Ref + 5 Mandatory Elements Each)

None (Blocking: 0).

---

## 4. Shortcut Audit & `VER-001`..`VER-016` Summary

- **Shortcuts Detected**: None.
- **Checklist Summary**: `VER-001`..`VER-016` applicable rules passed; `formal/JobQueue.tla` confirmed `Case A` authoritative.

---

## 5. Mutation Evidence Audit & Residual Escaping Mutants

- **Script & Baseline Verification**: `gap_check_drifted-case-a.json` reports `killed=3/3, gaps=0, non_kills=0` at `64` cases.
- **Residual Escaping Mutant Scan**: Off-by-one `>`, dropped `completed.contains`, and skipped `NotInFlight` guard are all killed by `prop_job_queue_capacity_and_lifecycle` and `prop_job_queue_complete_requires_in_flight`.
