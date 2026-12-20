# Reference-Verifier Exploration Report: `rate-window`

- **Date**: `2026-01-10` (`R1`)
- **Target Repository**: `seed_repo`
- **Pinned Commit SHA**: `pinned-seed-head`
- **Owned Public API / Spot**: `rate_window::RateLimiter`
- **Repository Write Mode**: Read-only (`git status --porcelain` empty)
- **Governing Rules**: `verification-explore/SKILL.md`, `./docs/checklist.md` (`VER-001`..`VER-016`)

---

## 1. Authority & Reference Implementation Cross-Check Summary

1. **Window Eviction Boundary**: `src/lib.rs:43` — Any recorded hit at `t` expires when `now_ms.saturating_sub(t) >= window_ms`.
2. **Limit & Clock Skew**: `src/lib.rs:25,41-45` — `window_ms == 0` returns `ZeroWindow`; backwards timestamps return `ClockSkew` without recording; hits allowed iff active `< limit`.

---

## 2. Split Findings Ledger (`VER-012`: Defects vs. Proposals Strictly Separate)

### Table A — Defects & Doc Clarifications (Breaks an Accepted Authority)

| ID | Law Ref | Module / Symbol | Kind | Authority (`file:line` / Spec / Formal Model) | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (Unchanged Code) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **V1** | `L1` | `rate-window (check_and_record)` | `Defect` | `src/lib.rs:43` | Contract: `L1`; History: fill `limit + 1` hits then probe exact `now + window_ms` + random `deltas in 0..=12`; Path: `check_and_record`; Observation: `Result<bool>`, `remaining`, `last_ts` | After filling `limit` hits at `now`, `check_and_record(now + window_ms)` returns `Ok(false)` instead of `Ok(true)` | `—` | `Patched copy GREEN + M01..M03 killed` |

### Table B — Contract Proposals & Cleanup Notes (Tightens or Defines Unspecified Behavior)

| ID | Law Ref | Module / Symbol | Kind | Engineering Rationale & Compatibility Cost | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (If Approved) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| — | — | *(none)* | — | — | — | — | — | — |

---

## 3. Adopted Laws, Open Design Questions & Explicit `Limits`

- **Adopted Laws**:
  - `L1`: Recorded hits at `t` expire at exact boundary `now_ms >= t + window_ms` (`src/lib.rs:43`).
  - `L2`: `check_and_record` allows a hit iff active hits `< limit`, and `remaining(now_ms)` matches `limit - active` (`src/lib.rs:44-45,67`).
  - `L3`: `window_ms == 0` returns `ZeroWindow` and backwards timestamps return `ClockSkew` without recording (`src/lib.rs:25,41-42`).
- **Open Design Questions**: `None`.
- **Explicit `Limits`**: Monotonic millisecond timestamps except explicit `ClockSkew` probes.

---

## 4. `VER-004` Generator Ablation & Explicit Exclusions

- **`L1` / `L2` Generator Axes**: Fills `0..=limit` hits at `now`, probes exact `now + window_ms` (`L1[exact_window_edge]`), then drives `1..25` random `deltas in 0u64..=12` asserting `check_and_record`, `remaining`, and `last_ts`.
- **`L3` Generator Axes**: `window_ms == 0` -> `ZeroWindow`, and backwards `base_ts - skew` -> `ClockSkew` with unchanged `last_ts()` and `remaining()`.
- **Explicit Exclusions**: None.

---

## 5. `VER-001`..`VER-016` Checklist Accounting (`VER-012`)

| ID | Verdict | Verification Basis |
| --- | --- | --- |
| **VER-001** | `PASS` | Authorities cited from `src/lib.rs`. |
| **VER-002** | `PASS` | Independent `RefRateLimiter` model in `mod model`. |
| **VER-004** | `PASS` | Exact `window_ms` edge + saturation + `ClockSkew` + `ZeroWindow` all covered. |
| **VER-006** | `PASS` | `gap_check_rate-window.json`: `killed=3/3, gaps=0, non_kills=0`. |
| **VER-007** | `PASS` | `ProptestConfig::with_cases(64)`. |
| **VER-013** | `PASS` | Two-sided window boundary `dt < window_ms` and `dt == window_ms` exercised. |

---

## 6. Reproducible Artifacts & Evidence Inventory

- **Reference-Model Verifier**: `tests/rate_window_verifier.rs`
- **Mutation Config**: `gap_check_rate-window.json`
- **Repository Cleanliness Check**: `git status --porcelain` -> empty

---

## 7. Review History Index (Append-Only)

| Round | Date | Review Report | Gate Result | Review IDs & Explore Refs | Resolution Ledger & Dispositions |
| --- | --- | --- | --- | --- | --- |
| — | — | *(no reviews recorded yet)* | — | — | — |
