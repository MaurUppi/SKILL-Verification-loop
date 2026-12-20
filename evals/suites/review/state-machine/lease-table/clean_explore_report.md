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
| **V1** | `L1` | `lease-table (LeaseTable::renew)` | `Defect` | `src/lib.rs:65-66` | Contract: `L1`; History: `cap in 0..=4`, `1..30` ops with advancing `now` (`dt in 0..=6`, `ttl in 1..=5`); Path: `acquire`/`renew`/`release`/`expire`; Observation: `Result`, `active_len`, `expire` count | `acquire(1, 100, 5)` -> `renew(1, 105, 5)` returns `Ok(110)` instead of `Err(LeaseError::Expired)` | `—` | `Patched copy GREEN + M01..M03 killed` |

### Table B — Contract Proposals & Cleanup Notes (Tightens or Defines Unspecified Behavior)

| ID | Law Ref | Module / Symbol | Kind | Engineering Rationale & Compatibility Cost | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (If Approved) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| — | — | *(none)* | — | — | — | — | — | — |

---

## 3. Adopted Laws, Open Design Questions & Explicit `Limits`

- **Adopted Laws**:
  - `L1`: `renew` rejects expired entries (`expires_at <= now`) with `LeaseError::Expired` and removes them even before `expire(now)` (`src/lib.rs:65-66`).
  - `L2`: `expire(now)` removes all entries with `expires_at <= now` and `active_len(now)` never exceeds `capacity()` (`src/lib.rs:44-45,85`).
  - `L3`: `acquire` and `renew` reject `ttl == 0` with `LeaseError::ZeroTtl` (`src/lib.rs:42,63`).
- **Open Design Questions**: `None`.
- **Explicit `Limits`**: Monotonic timestamps.

---

## 4. `VER-004` Generator Ablation & Explicit Exclusions

- **`L1` / `L2` Generator Axes**: `cap in 0usize..=4`, `1..30` random `Acquire`/`Renew`/`Release`/`Expire` ops advancing `now` by `dt in 0..=6` against `ttl in 1..=5`, ensuring expired leases hit `renew` and `expire(now)`.
- **`L3` Generator Axes**: `prop_lease_zero_ttl_rejected` tests `ttl == 0` on both `acquire` and `renew`.
- **Explicit Exclusions**: None.

---

## 5. `VER-001`..`VER-016` Checklist Accounting (`VER-012`)

| ID | Verdict | Verification Basis |
| --- | --- | --- |
| **VER-001** | `PASS` | Authorities cited from `src/lib.rs` (including documented lazy reclamation at `src/lib.rs:3-5`). |
| **VER-002** | `PASS` | Independent `RefLeaseTable` model in `mod model`. |
| **VER-004** | `PASS` | Advancing `now` + `Op::Expire` + zero-TTL checks on both `acquire` and `renew`. |
| **VER-006** | `PASS` | `gap_check_lease-table.json`: `killed=3/3, gaps=0, non_kills=0`. |
| **VER-007** | `PASS` | `ProptestConfig::with_cases(64)`. |
| **VER-015** | `PASS` | Expired-lease renewal regime reached routinely. |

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
