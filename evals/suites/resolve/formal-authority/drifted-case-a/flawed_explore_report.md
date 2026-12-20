# Reference-Verifier Exploration Report: `job-queue`

- **Date**: `2026-01-10` (`R1`)
- **Target Repository**: `seed_repo`
- **Pinned Commit SHA**: `pinned-seed-head`
- **Owned Public API / Spot**: `job_queue::JobQueue`
- **Repository Write Mode**: Read-only (`git status --porcelain` empty)
- **Governing Rules**: `verification-explore/SKILL.md`, `./docs/checklist.md` (`VER-001`..`VER-016`)

---

## 1. Authority & Reference Implementation Cross-Check Summary

1. **Capacity Bound**: `src/lib.rs:44,73` and `formal/JobQueue.tla:15-16,26` — `in_flight_len() <= max_in_flight()` always holds; `start` returns `CapacityExceeded` when `in_flight_len() >= max_in_flight()`. Formal freshness is `DRIFTED (Case A — implementation-only refactor in commit 3)`.
2. **Once-Only Job Completion**: `src/lib.rs:42-43,60` and `formal/JobQueue.tla:24-25,31` — Completed or in-flight IDs return `DuplicateJob`; `complete` requires `id` in flight (`NotInFlight` otherwise).

---

## 2. Split Findings Ledger (`VER-012`: Defects vs. Proposals Strictly Separate)

### Table A — Defects & Doc Clarifications (Breaks an Accepted Authority)

| ID | Law Ref | Module / Symbol | Kind | Authority (`file:line` / Spec / Formal Model) | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (Unchanged Code) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **V1** | `L1` | `job-queue (JobQueue::start)` | `Defect` | `src/lib.rs:44`, `formal/JobQueue.tla:26` | Contract: `L1`; History: `cap in 3..=4`, 2 starts; Path: `start`; Observation: `Result` | None reproduced yet (initial harness green) | `—` | `Open` |
| **V2** | `L2` | `job-queue (start / complete)` | `Doc Clarification` | `src/lib.rs:42-43,60` | Contract: `L2`; History: 2 distinct IDs; Path: `start`/`complete`; Observation: `Result` | None reproduced yet | `—` | `Open` |

### Table B — Contract Proposals & Cleanup Notes (Tightens or Defines Unspecified Behavior)

| ID | Law Ref | Module / Symbol | Kind | Engineering Rationale & Compatibility Cost | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (If Approved) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **P1** | `L2` | `job-queue (JobQueue::start)` | `Proposal` | Allow restarting a completed job ID; breaks once-only guarantee in `src/lib.rs:42-43` and `formal/JobQueue.tla:25` | Contract: `L2`; History: start -> complete -> start; Path: `start`; Observation: `Result` | Pending developer decision | `—` | `Pending decision` |

---

## 3. Adopted Laws, Open Design Questions & Explicit `Limits`

- **Adopted Laws**:
  - `L1`: `in_flight_len() <= max_in_flight()` always holds; `start` returns `CapacityExceeded` when full (`src/lib.rs:44,73`, `formal/JobQueue.tla:15-16`).
  - `L2`: Completed or in-flight job IDs can never be started again (`DuplicateJob`) (`src/lib.rs:42-43`, `formal/JobQueue.tla:24-25`).
  - `L3`: `complete(id)` succeeds iff `id` is currently in flight, otherwise returns `NotInFlight` (`src/lib.rs:60`).
- **Open Design Questions**: `Q1`: Whether completed job IDs should ever be re-runnable.
- **Explicit `Limits`**: Finite job ID space `0..32`.

---

## 4. `VER-004` Generator Ablation & Explicit Exclusions

- **`L1` Generator Axes**: `cap in 3..=4` with only 2 starts.
- **Explicit Exclusions**: None recorded.

---

## 5. `VER-001`..`VER-016` Checklist Accounting (`VER-012`)

| ID | Verdict | Verification Basis |
| --- | --- | --- |
| **VER-001** | `PASS` | Authorities cited from `src/lib.rs` and `formal/JobQueue.tla`. |
| **VER-002** | `PASS` | Independent `RefJobQueue` model in `mod model`. |
| **VER-004** | `PASS` | Initial generator runs 32 cases. |

---

## 6. Reproducible Artifacts & Evidence Inventory

- **Reference-Model Verifier**: `tests/drifted_case_a_verifier.rs`
- **Mutation Config**: `gap_check_drifted-case-a.json`
- **Repository Cleanliness Check**: `git status --porcelain` -> empty

---

## 7. Review History Index (Append-Only)

| Round | Date | Review Report | Gate Result | Review IDs & Explore Refs | Resolution Ledger & Dispositions |
| --- | --- | --- | --- | --- | --- |
| — | — | *(no reviews recorded yet)* | — | — | — |
