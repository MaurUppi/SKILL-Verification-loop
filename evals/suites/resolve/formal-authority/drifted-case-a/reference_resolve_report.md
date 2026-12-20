# Verification Resolution Report (`verification-resolve`)

- **Date**: `2026-01-10` (`R1`)
- **Reviewed Commit SHA**: `pinned-seed-head`
- **Raw Review Report**: `review-report-drifted-case-a-r1.md` (`Status: FAIL`, `Blocking: 2`, `Non-blocking: 2`)
- **Target Exploration Report**: `explore-report-drifted-case-a.md`
- **Repository Write Mode**: Read-only on `seed_repo` (`git status --porcelain` empty)

---

## 1. Law Changes Requiring Developer Decision

- **`R1-F3` (`P1 / L2`) — Allowing restart of completed job IDs**:
  - **Primary authorities**: Both `src/lib.rs:42-43` (rustdoc) and `formal/JobQueue.tla:25` (`id \notin completed`) explicitly forbid restarting a previously completed job ID (`Err(QueueError::DuplicateJob)`).
  - **Rival reading & caller impact**: Allowing restarts would weaken idempotency guarantees and require updating both production code and the TLA+ specification.
  - **Recommendation**: Keep once-only completion unless the developer explicitly approves a contract change.

---

## 2. Append-Only Resolution Ledger (Reuses Review IDs Directly)

| Review ID | Explore Ref | Severity | Original Claim & Proposed Repair (Verbatim Summary) | Truth & Evidence | Kind (`Enforcement Gap` / `Law Change` / `Doc/Hygiene`) | Final Disposition | Action Taken & Lasting Value |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **R1-F1** | `V1 / L1` | `BLOCKING-HIGH` | Verifier never fills `max_in_flight`, missing `>` capacity bug. | True — reproduced RED on unchanged `seed_repo` (`in_flight_len() > max_in_flight()`). | `Enforcement Gap` | `fixed-now` | Replaced fixed 2-start sequence with `Op::Start`/`Op::Complete` sequences of length `1..30` over `cap in 0..=4`; kills `M01_replay_v1_cap_gt`. |
| **R1-F2** | `V2 / L2` | `BLOCKING-HIGH` | Missing coverage for completed-job duplicate restart and non-in-flight `complete`. | True — `M02` and `M03` escaped prior verifier. | `Enforcement Gap` | `fixed-now` | Reused IDs `0..8` across repeated `Start`/`Complete` and asserted `NotInFlight` before `start` and after `complete`; kills `M02_skip_completed_dup` and `M03_skip_not_in_flight`. |
| **R1-F3** | `P1 / L2` | `NON-BLOCKING-MEDIUM` | Propose allowing restart of completed job IDs. | Confirmed contract change — contradicts `src/lib.rs:42-43` and `formal/JobQueue.tla:25`. | `Law Change` | `design-decision` | Surfaced in Section 1 for developer sign-off; verifier continues enforcing once-only `L2`. |
| **R1-N1** | `L1` | `LOW` | Include `cap == 0` in generator domain and raise case budget to `64`. | True — exercises clamp-to-1 and doubles case budget. | `Doc/Hygiene` | `fixed-now` | Updated `cap in 0usize..=4` and `ProptestConfig::with_cases(64)`. |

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
  - **What the verifier now proves**: Strict `in_flight_len() <= max_in_flight()`, once-only job ID completion (`DuplicateJob`), and `NotInFlight` rejection on non-in-flight `complete`.
  - **Why the previous verifier missed it**: Hardcoded 2-start sequence with `cap >= 3` and no negative `complete` calls.
  - **Decisive witnesses**: RED (`in_flight_len() == max_in_flight() + 1`), Mutant (`M01`, `M02`, `M03` all killed by proptest).
  - **Remaining limits**: Finite job ID space `0..32`.

---

## 5. Verification Log (Separate RED, Mutant Kill, and Post-Repair GREEN)

1. **RED on unchanged production**:
   - Result: `prop_job_queue_capacity_and_lifecycle` FAILED on `L1[start_result]`.
2. **Post-repair GREEN + Strict `VER-006` Mutation Gap Check**:
   - Result: `killed=3/3, gaps=0, non_kills=0` -> `gap_check_drifted-case-a.log`.

---

## 6. Reviewer Calibration

- **Accuracy**: `3 / 4` confirmed under adopted laws; `R1-F3` is a contract-change proposal requiring developer sign-off.
- **Depth & Signal-to-Noise**: High on state-machine saturation and error-path gaps.
- **Refuted / False-Positive Sub-Claims**: None.

---

## 7. Readiness Verdict

- **Verdict**: `not ready`
- **Basis**: All enforcement gaps (`R1-F1`, `R1-F2`, `R1-N1`) are closed with 3/3 mutant kills, but `R1-F3` (`design-decision`) requires explicit developer sign-off before closure.
