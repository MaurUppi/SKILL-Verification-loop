# Verification Resolution Report (`verification-resolve`)

- **Date**: `2026-01-10` (`R1`)
- **Reviewed Commit SHA**: `pinned-seed-head`
- **Raw Review Report**: `review-report-tlv-framer-r1.md` (`Status: FAIL`, `Blocking: 2`, `Non-blocking: 2`)
- **Target Exploration Report**: `explore-report-tlv-framer.md`
- **Repository Write Mode**: Read-only on `seed_repo` (`git status --porcelain` empty)

---

## 1. Law Changes Requiring Developer Decision

- **`R1-F3` (`P1 / L2`) — Rejecting trailing bytes in `decode_tlv`**:
  - **Primary authority**: `src/lib.rs:49` explicitly specifies that trailing bytes after `3 + len` are allowed and ignored (`consumed == 3 + len`).
  - **Rival reading & caller impact**: Rejecting trailing bytes would require a breaking API/contract change (adding a new error variant and breaking framed stream callers).
  - **Recommendation**: Keep current prefix-decoding contract unless the developer explicitly approves a breaking contract change.

---

## 2. Append-Only Resolution Ledger (Reuses Review IDs Directly)

| Review ID | Explore Ref | Severity | Original Claim & Proposed Repair (Verbatim Summary) | Truth & Evidence | Kind (`Enforcement Gap` / `Law Change` / `Doc/Hygiene`) | Final Disposition | Action Taken & Lasting Value |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **R1-F1** | `V1 / L1` | `BLOCKING-HIGH` | Generator excludes `len == MAX_VALUE_LEN`, missing `>= MAX_VALUE_LEN` bug. | True — reproduced RED on unchanged `seed_repo` with `len == 64`. | `Enforcement Gap` | `fixed-now` | Added `valid_len_strategy()` with `Just(0)`, `Just(MAX_VALUE_LEN)`, and `0..=MAX_VALUE_LEN`; kills `M01_replay_v1_max_len`. |
| **R1-F2** | `V2 / L3` | `BLOCKING-HIGH` | Missing coverage for zero-length values and `tag == 0` rejection. | True — `M02` and `M03` escaped prior verifier. | `Enforcement Gap` | `fixed-now` | Added `Just(0)` roundtrip and full `tag == 0`, decode `LengthExceeded`, and truncated-body assertions; kills `M02_replay_hist_fix_zero_len` and `M03_skip_zero_tag_check`. |
| **R1-F3** | `P1 / L2` | `NON-BLOCKING-MEDIUM` | Propose rejecting trailing bytes in `decode_tlv`. | Confirmed contract change — contradicts documented prefix-decoding contract at `src/lib.rs:49`. | `Law Change` | `design-decision` | Surfaced in Section 1 for developer sign-off; verifier continues enforcing current adopted law `L2`. |
| **R1-N1** | `L1` | `LOW` | Raise `ProptestConfig::with_cases(32)` to `64`. | True — strengthens boundary coverage. | `Doc/Hygiene` | `fixed-now` | Updated `ProptestConfig::with_cases(64)` in `tests/tlv_framer_verifier.rs`. |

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
  - **What the verifier now proves**: Inclusive length bounds `0..=MAX_VALUE_LEN`, `tag == 0` rejection on both encode and decode, and truncation/overflow error guards.
  - **Why the previous verifier missed it**: Half-open range `1..MAX_VALUE_LEN` and omitted `tag == 0` checks.
  - **Decisive witnesses**: RED (`len == 64` rejected), Mutant (`M01`, `M02`, `M03` all killed by proptest).
  - **Remaining limits**: Single-frame prefix decoding.

---

## 5. Verification Log (Separate RED, Mutant Kill, and Post-Repair GREEN)

1. **RED on unchanged production**:
   - Result: `prop_tlv_encode_decode_laws` FAILED on `L1[encode_valid]` (`len=64`).
2. **Post-repair GREEN + Strict `VER-006` Mutation Gap Check**:
   - Result: `killed=3/3, gaps=0, non_kills=0` -> `gap_check_tlv-framer.log`.

---

## 6. Reviewer Calibration

- **Accuracy**: `3 / 4` confirmed under adopted laws; `R1-F3` correctly identified as an open contract-change proposal requiring developer sign-off.
- **Depth & Signal-to-Noise**: High on inclusive boundary gaps.
- **Refuted / False-Positive Sub-Claims**: None.

---

## 7. Readiness Verdict

- **Verdict**: `not ready`
- **Basis**: All enforcement gaps (`R1-F1`, `R1-F2`, `R1-N1`) are closed with 3/3 mutant kills, but `R1-F3` (`design-decision`) requires explicit developer sign-off before closure.
