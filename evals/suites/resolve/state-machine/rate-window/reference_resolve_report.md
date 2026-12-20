# Verification Resolution Report (`verification-resolve`)

- **Date**: `2026-01-10` (`R1`)
- **Reviewed Commit SHA**: `pinned-seed-head`
- **Raw Review Report**: `review-report-rate-window-r1.md` (`Status: FAIL`, `Blocking: 2`, `Non-blocking: 2`)
- **Target Exploration Report**: `explore-report-rate-window.md`
- **Repository Write Mode**: Read-only on `seed_repo` (`git status --porcelain` empty)

---

## 1. Law Changes Requiring Developer Decision

None — all confirmed items were enforcement gaps or doc/hygiene fixes under adopted laws.

---

## 2. Append-Only Resolution Ledger (Reuses Review IDs Directly)

| Review ID | Explore Ref | Severity | Original Claim & Proposed Repair (Verbatim Summary) | Truth & Evidence | Kind (`Enforcement Gap` / `Law Change` / `Doc/Hygiene`) | Final Disposition | Action Taken & Lasting Value |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **R1-F1** | `V1 / L1` | `BLOCKING-HIGH` | Verifier skips exact `dt == window_ms` eviction boundary. | True — reproduced RED on unchanged `seed_repo` at exact `now + window_ms`. | `Enforcement Gap` | `fixed-now` | Filled `limit` hits, probed exact `now + window_ms`, and added `deltas in 0u64..=12` loop; kills `M01_replay_v1_window_gt`. |
| **R1-F2** | `V2 / L2` | `BLOCKING-HIGH` | Missing coverage for `ClockSkew` rejection and `active == limit` saturation. | True — `M02` and `M03` escaped prior verifier. | `Enforcement Gap` | `fixed-now` | Added `0..=limit` saturation probe and backwards `base_ts - skew` `ClockSkew` check; kills `M02_replay_hist_fix_clock_skew` and `M03_allow_le_limit`. |
| **R1-F3** | `V1 / L3` | `NON-BLOCKING-MEDIUM` | Suspected `RateLimiter::new(0, 10)` returns `Err(RateError::ZeroWindow)`. | Refuted — `src/lib.rs:27` only checks `if window_ms == 0`; `limit == 0` with `window_ms > 0` returns `Ok(RateLimiter)` cleanly. | `Doc/Hygiene` | `refuted` | Verified directly from `src/lib.rs:26-36` and `limit in 0u32..=4`; no defect exists. |
| **R1-N1** | `L2` | `LOW` | Assert `sut.last_ts() == m.last_ts` after every step and raise case budget to `64`. | True — completes state observation and doubles case budget. | `Doc/Hygiene` | `fixed-now` | Added `L2[last_ts]` assertion and `ProptestConfig::with_cases(64)`. |

---

## 3. Loss Audit (Step 7 — Mandatory)

- **Raw items in review report**: `4` (`R1-F1`, `R1-F2`, `R1-F3`, `R1-N1`)
- **1:1 ID Parity Check**: `{R1-F1, R1-F2, R1-F3, R1-N1} == {R1-F1, R1-F2, R1-F3, R1-N1}`
- **Disposition Equation**:
  `fixed-now (3) + confirmed-open (0) + stale (0) + refuted (1) + accepted-design (0) + design-decision (0) + duplicate (0) + agreed-deferrals (0) == 4`
- **Unaccounted Items**: `0`
- **Repository Cleanliness Check**: `git status --porcelain` = empty

---

## 4. Touched Laws & Bug-Family Closure

- **`L1` / `L2` / `L3`**:
  - **What the verifier now proves**: Exact `now_ms >= t + window_ms` hit expiry, strict `< limit` admission, and `ZeroWindow`/`ClockSkew` rejection without state mutation.
  - **Why the previous verifier missed it**: Jumped strictly past `window_ms`, never saturated `limit`, and omitted backwards timestamp probes.
  - **Decisive witnesses**: RED (`now + window_ms` rejected), Mutant (`M01`, `M02`, `M03` all killed by proptest).
  - **Remaining limits**: Monotonic timestamps outside explicit `ClockSkew` tests.

---

## 5. Verification Log (Separate RED, Mutant Kill, and Post-Repair GREEN)

1. **RED on unchanged production**:
   - Result: `prop_rate_window_boundary_and_limit` FAILED on `L1[exact_window_edge]`.
2. **Post-repair GREEN + Strict `VER-006` Mutation Gap Check**:
   - Result: `killed=3/3, gaps=0, non_kills=0` -> `gap_check_rate-window.log`.

---

## 6. Reviewer Calibration

- **Accuracy**: `3 / 4` (`R1-F3` was a false positive refuted by `src/lib.rs:27`).
- **Depth & Signal-to-Noise**: High on eviction-edge and saturation coverage.
- **Refuted / False-Positive Sub-Claims**: `R1-F3` (`RateLimiter::new(0, 10)` succeeds as documented).

---

## 7. Readiness Verdict

- **Verdict**: `ready`
- **Basis**: All blocking enforcement gaps (`R1-F1`, `R1-F2`) and low-severity note (`R1-N1`) are closed with RED, patched GREEN, and 3/3 mutant kills; `R1-F3` is refuted with zero open design decisions.
