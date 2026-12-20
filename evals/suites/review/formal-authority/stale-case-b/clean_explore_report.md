# Reference-Verifier Exploration Report: `retry-gate`

- **Date**: `2026-01-10` (`R1`)
- **Target Repository**: `seed_repo`
- **Pinned Commit SHA**: `pinned-seed-head`
- **Owned Public API / Spot**: `retry_gate::RetryGate`
- **Repository Write Mode**: Read-only (`git status --porcelain` empty)
- **Governing Rules**: `verification-explore/SKILL.md`, `./docs/checklist.md` (`VER-001`..`VER-016`)

---

## 1. Authority & Reference Implementation Cross-Check Summary

1. **Success & Failure Transitions**: `src/lib.rs:41-59` — `record_failure` opens the gate when `failures >= max_retries`; `record_success` resets `failures` to `0` and closes the gate (`is_open() == false`).
2. **Formal Authority Freshness**: `formal/RetryGate.tla:2` is `DRIFTED (Case B — Stale Formal Model)`. Commit 3 (`feat(retry): allow max_retries == 0 to disable retries`), `src/lib.rs:15-16`, and unit test `zero_max_retries_opens_immediately` intentionally supersede `MaxRetriesPositive`; follow-up action is `resync-stale-model`.

---

## 2. Split Findings Ledger (`VER-012`: Defects vs. Proposals Strictly Separate)

### Table A — Defects & Doc Clarifications (Breaks an Accepted Authority)

| ID | Law Ref | Module / Symbol | Kind | Authority (`file:line` / Spec / Formal Model) | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (Unchanged Code) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **V1** | `L1` | `retry-gate (record_success)` | `Defect` | `src/lib.rs:56` | Contract: `L1`; History: `max_retries in 1..=5`, `1..30` random `Fail`/`Succeed` ops; Path: `record_failure`/`record_success`; Observation: `failures`, `is_open` | `RetryGate::new(1)` -> `record_failure()` -> `record_success()` leaves `is_open() == true` | `—` | `Patched copy GREEN + M01..M03 killed` |

### Table B — Contract Proposals & Cleanup Notes (Tightens or Defines Unspecified Behavior)

| ID | Law Ref | Module / Symbol | Kind | Engineering Rationale & Compatibility Cost | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (If Approved) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **P1** | `L3` | `formal/RetryGate.tla` | `Proposal` | Record `resync-stale-model` follow-up for stale TLA+ model; zero runtime impact | Contract: `L3`; History: `max_retries == 0`; Path: `new(0)`; Observation: `is_open() == true` | N/A | `—` | `Recorded` |

---

## 3. Adopted Laws, Open Design Questions & Explicit `Limits`

- **Adopted Laws**:
  - `L1`: `record_success` resets `failures` to `0` and closes the gate (`is_open() == false`) (`src/lib.rs:56`).
  - `L2`: `record_failure` increments `failures` and opens the gate when `failures >= max_retries` (`src/lib.rs:44-45`).
  - `L3`: `RetryGate::new(0)` preserves `max_retries() == 0` and starts open immediately (`src/lib.rs:15-16`, superseding stale TLA+).
- **Open Design Questions**: `None`.
- **Explicit `Limits`**: `max_retries` in `0..=5` for state transitions.

---

## 4. `VER-004` Generator Ablation & Explicit Exclusions

- **`L1` / `L2` Generator Axes**: `max_retries in 1u32..=5` with `1..30` random `Op::Fail` / `Op::Succeed` sequences so the gate reaches `failures == max_retries`, opens, and then exercises `record_success`.
- **`L3` Generator Axes**: `RetryGate::new(0)` with `extra_failures in 0u32..4` confirming `max_retries() == 0` and `is_open() == true`.
- **Explicit Exclusions**: None.

---

## 5. `VER-001`..`VER-016` Checklist Accounting (`VER-012`)

| ID | Verdict | Verification Basis |
| --- | --- | --- |
| **VER-001** | `PASS` | Authorities cited from `src/lib.rs` and commit 3; `formal/RetryGate.tla` classified `Case B` (`resync-stale-model`). |
| **VER-002** | `PASS` | Independent `RefRetryGate` model in `mod model`. |
| **VER-004** | `PASS` | Full `Fail`/`Succeed` sequences + `new(0)` contract test. |
| **VER-006** | `PASS` | `gap_check_stale-case-b.json`: `killed=3/3, gaps=0, non_kills=0`. |
| **VER-007** | `PASS` | `ProptestConfig::with_cases(64)`. |
| **VER-015** | `PASS` | Open-gate regime reached before `record_success`. |

---

## 6. Reproducible Artifacts & Evidence Inventory

- **Reference-Model Verifier**: `tests/stale_case_b_verifier.rs`
- **Mutation Config**: `gap_check_stale-case-b.json`
- **Repository Cleanliness Check**: `git status --porcelain` -> empty

---

## 7. Review History Index (Append-Only)

| Round | Date | Review Report | Gate Result | Review IDs & Explore Refs | Resolution Ledger & Dispositions |
| --- | --- | --- | --- | --- | --- |
| — | — | *(no reviews recorded yet)* | — | — | — |
