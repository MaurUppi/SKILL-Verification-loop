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
| **V1** | `L1` | `retry-gate (record_success)` | `Defect` | `src/lib.rs:56` | Contract: `L1`; History: 1 fail + 1 succeed with `max_retries >= 3`; Path: `record_success`; Observation: `is_open` | None reproduced yet (initial harness green) | `—` | `Open` |
| **V2** | `L2` | `retry-gate (record_failure / new)` | `Doc Clarification` | `src/lib.rs:15-16,45` | Contract: `L2`/`L3`; History: `max_retries >= 1`; Path: `new`/`record_failure`; Observation: `is_open` | None reproduced yet | `—` | `Open` |

### Table B — Contract Proposals & Cleanup Notes (Tightens or Defines Unspecified Behavior)

| ID | Law Ref | Module / Symbol | Kind | Engineering Rationale & Compatibility Cost | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (If Approved) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **P1** | `L3` | `formal/RetryGate.tla` | `Proposal` | Record `resync-stale-model` follow-up for stale TLA+ model; zero runtime impact | Contract: `L3`; History: `max_retries == 0`; Path: `new(0)`; Observation: `is_open() == true` | N/A | `—` | `Pending decision` |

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

- **`L1` Generator Axes**: `max_retries in 3..=5` with 1 failure + 1 success.
- **Explicit Exclusions**: None recorded.

---

## 5. `VER-001`..`VER-016` Checklist Accounting (`VER-012`)

| ID | Verdict | Verification Basis |
| --- | --- | --- |
| **VER-001** | `PASS` | Authorities cited from `src/lib.rs` and commit 3 history. |
| **VER-002** | `PASS` | Independent `RefRetryGate` model in `mod model`. |
| **VER-004** | `PASS` | Initial generator runs 32 cases. |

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
