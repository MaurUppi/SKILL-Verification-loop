# Verification Resolution Report (`verification-resolve`)

- **Date**: `2026-01-10` (`R1`)
- **Reviewed Commit SHA**: `pinned-seed-head`
- **Raw Review Report**: `review-report-lease-table-r1.md` (`Status: FAIL`, `Blocking: 2`, `Non-blocking: 2`)
- **Target Exploration Report**: `explore-report-lease-table.md`
- **Repository Write Mode**: Read-only on `seed_repo` (`git status --porcelain` empty)

---

## 1. Law Changes Requiring Developer Decision

- **`R1-F3` (`P1 / L2`) — Eager reclamation of expired entries during `acquire`**:
  - **Primary authority**: `src/lib.rs:3-5` explicitly documents lazy reclamation as intentional behavior (expired entries remain until `expire(now)` or `renew`).
  - **Rival reading & caller impact**: Eagerly pruning during `acquire` changes the count returned by subsequent `expire(now)` calls and adds O(N) scan cost to `acquire`.
  - **Recommendation**: Retain documented lazy reclamation unless the developer explicitly approves changing `expire(now)` semantics.

---

## 2. Append-Only Resolution Ledger (Reuses Review IDs Directly)

| Review ID | Explore Ref | Severity | Original Claim & Proposed Repair (Verbatim Summary) | Truth & Evidence | Kind (`Enforcement Gap` / `Law Change` / `Doc/Hygiene`) | Final Disposition | Action Taken & Lasting Value |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **R1-F1** | `V1 / L1` | `BLOCKING-HIGH` | Verifier keeps `now` constant, missing expired-lease resurrection in `renew`. | True — reproduced RED on unchanged `seed_repo` when `now >= exp` during `renew`. | `Enforcement Gap` | `fixed-now` | Added advancing time deltas `dt` and short `ttl in 1..=5` across all state-machine ops; kills `M01_replay_v1_renew_resurrect`. |
| **R1-F2** | `V2 / L2` | `BLOCKING-HIGH` | Missing coverage for `acquire(..., 0)` zero-TTL guard and `expire(now)` boundary `exp == now`. | True — `M02` and `M03` escaped prior verifier. | `Enforcement Gap` | `fixed-now` | Added `Op::Expire { dt }` to state machine and `sut.acquire(key, now, 0)` assertion; kills `M02_replay_hist_fix_zero_ttl` and `M03_expire_strict_lt`. |
| **R1-F3** | `P1 / L2` | `NON-BLOCKING-MEDIUM` | Propose eager reclamation of expired entries during `acquire`. | Confirmed contract change — contradicts intentional lazy-reclamation design note at `src/lib.rs:3-5`. | `Law Change` | `design-decision` | Surfaced in Section 1 for developer sign-off; verifier continues matching current documented contract. |
| **R1-N1** | `L3` | `LOW` | Assert `active_len(now) <= capacity()` after every step and raise case budget to `64`. | True — strengthens invariant observation and case budget. | `Doc/Hygiene` | `fixed-now` | Added `L2[cap_bound]` assertion and `ProptestConfig::with_cases(64)`. |

---

## 3. Loss Audit (Step 7 — Mandatory)

- **Raw items in review report**: `4` (`R1-F1`, `R1-F2`, `R1-F3`, `R1-N1`)
- **1:1 ID Parity Check**: `{R1-F1, R1-F2, R1-F3, R1-N1} == {R1-F1, R1-F2, R1-F3, R1-N1}`
- **Disposition Equation**:
  `fixed-now (3) + confirmed-open (0) + stale (0) + refuted (0) + accepted-design (0) + design-decision (1) + duplicate (0) + agreed-deferrals (0) == 4`
- **Unaccounted Items**: `0`
- **Repository Cleanliness Check**: `git status --porcelain` = empty

---

## 4. Touched Laws & Bug-Family Closure

- **`L1` / `L2` / `L3`**:
  - **What the verifier now proves**: Expired-lease rejection on `renew`, exact `expires_at <= now` eviction in `expire(now)`, capacity bound, and zero-TTL rejection on both `acquire` and `renew`.
  - **Why the previous verifier missed it**: Static `now = 100`, omitted `Expire` op, and omitted `acquire(..., 0)` check.
  - **Decisive witnesses**: RED (`renew` after `exp <= now` succeeded), Mutant (`M01`, `M02`, `M03` all killed by proptest).
  - **Remaining limits**: Monotonic timestamps.

---

## 5. Verification Log (Separate RED, Mutant Kill, and Post-Repair GREEN)

1. **RED on unchanged production**:
   - Result: `prop_lease_table_state_machine` FAILED on `L1[renew_result]`.
2. **Post-repair GREEN + Strict `VER-006` Mutation Gap Check**:
   - Result: `killed=3/3, gaps=0, non_kills=0` -> `gap_check_lease-table.log`.

---

## 6. Reviewer Calibration

- **Accuracy**: `3 / 4` confirmed under adopted laws; `R1-F3` is a contract-change proposal requiring developer sign-off.
- **Depth & Signal-to-Noise**: High on temporal progression and zero-TTL gaps.
- **Refuted / False-Positive Sub-Claims**: None.

---

## 7. Readiness Verdict

- **Verdict**: `not ready`
- **Basis**: All enforcement gaps (`R1-F1`, `R1-F2`, `R1-N1`) are closed and verified with 3/3 mutant kills, but `R1-F3` (`design-decision`) requires developer sign-off before closure.
