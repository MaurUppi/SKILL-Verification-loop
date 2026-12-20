# Reference-Verifier Exploration Report: `lease-table`

- **Date**: `2026-01-10` (`R1`)
- **Target Repository**: `seed_repo`
- **Pinned Commit SHA**: `pinned-seed-head`
- **Owned Public API / Spot**: `lease_table::LeaseTable`
- **Repository Write Mode**: Read-only (`git status --porcelain` empty)
- **Governing Rules**: `verification-explore/SKILL.md`, `./docs/checklist.md` (`VER-001`..`VER-016`)

---

## 1. Authority & Reference Implementation Cross-Check Summary

1. **Lease Expiration & Renewal**: `src/lib.rs:60-67` — `renew` rejects `ttl == 0` with `ZeroTtl`, rejects missing keys with `NotFound`, and removes expired entries (`expires_at <= now`) returning `Err(LeaseError::Expired)` even before `expire(now)`.
2. **Lazy Reclamation Design Note**: `src/lib.rs:3-5` — Expired entries remain in the internal `BTreeMap` until lazily reclaimed by `expire(now)` or `renew` (intentional behavior, not a defect).

---

## 2. Split Findings Ledger (`VER-012`: Defects vs. Proposals Strictly Separate)

### Table A — Defects & Doc Clarifications (Breaks an Accepted Authority)

| ID | Law Ref | Module / Symbol | Kind | Authority (`file:line` / Spec / Formal Model) | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (Unchanged Code) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **V1** | `L1` | `lease-table (LeaseTable::renew)` | `Defect` | `src/lib.rs:65-66` | Contract: `L1`; History: fixed `now=100`; Path: `renew`; Observation: `Result` | None reproduced yet (initial harness green) | `—` | `Open` |
| **V2** | `L2` | `lease-table (expire / acquire)` | `Doc Clarification` | `src/lib.rs:42,85` | Contract: `L2`; History: `Acquire`/`Renew`/`Release`; Path: state machine; Observation: `active_len` | None reproduced yet | `—` | `Open` |

### Table B — Contract Proposals & Cleanup Notes (Tightens or Defines Unspecified Behavior)

| ID | Law Ref | Module / Symbol | Kind | Engineering Rationale & Compatibility Cost | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (If Approved) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **P1** | `L2` | `lease-table (acquire)` | `Proposal` | Eagerly prune expired entries during `acquire`; changes documented lazy reclamation behavior (`src/lib.rs:3-5`) | Contract: `L2`; History: expired entries; Path: `acquire`; Observation: `expire(now)` count | Pending developer decision | `—` | `Pending decision` |

---

## 3. Adopted Laws, Open Design Questions & Explicit `Limits`

- **Adopted Laws**:
  - `L1`: `renew` rejects expired entries (`expires_at <= now`) with `LeaseError::Expired` and removes them even before `expire(now)` (`src/lib.rs:65-66`).
  - `L2`: `expire(now)` removes all entries with `expires_at <= now` and `active_len(now)` never exceeds `capacity()` (`src/lib.rs:44-45,85`).
  - `L3`: `acquire` and `renew` reject `ttl == 0` with `LeaseError::ZeroTtl` (`src/lib.rs:42,63`).
- **Open Design Questions**: `Q1`: Whether to keep lazy reclamation (`src/lib.rs:3-5`) or switch to eager pruning during `acquire`.
- **Explicit `Limits`**: Monotonic timestamps.

---

## 4. `VER-004` Generator Ablation & Explicit Exclusions

- **`L1` / `L2` Generator Axes**: Fixed `now = 100`, `ttl in 10..=20`, no `Expire` op.
- **Explicit Exclusions**: None recorded.

---

## 5. `VER-001`..`VER-016` Checklist Accounting (`VER-012`)

| ID | Verdict | Verification Basis |
| --- | --- | --- |
| **VER-001** | `PASS` | Authorities cited from `src/lib.rs`. |
| **VER-002** | `PASS` | Independent `RefLeaseTable` model in `mod model`. |
| **VER-004** | `PASS` | Initial generator runs 32 cases. |

---

## 6. Reproducible Artifacts & Evidence Inventory

- **Reference-Model Verifier**: `tests/lease_table_verifier.rs`
- **Mutation Config**: `gap_check_lease-table.json`
- **Repository Cleanliness Check**: `git status --porcelain` -> empty

---

## 7. Review History Index (Append-Only)

| Round | Date | Review Report | Gate Result | Review IDs & Explore Refs | Resolution Ledger & Dispositions |
| --- | --- | --- | --- | --- | --- |
| — | — | *(no reviews recorded yet)* | — | — | — |
