# Verification Resolution Report (`verification-resolve`)

- **Date**: `2026-01-10` (`R1`)
- **Reviewed Commit SHA**: `pinned-seed-head`
- **Raw Review Report**: `review-report-frame-buffer-ws-r1.md` (`Status: FAIL`, `Blocking: 2`, `Non-blocking: 2`)
- **Target Exploration Report**: `explore-report-frame-buffer-ws.md`
- **Repository Write Mode**: Read-only on `seed_repo` (`git status --porcelain` empty)

---

## 1. Law Changes Requiring Developer Decision

None — all confirmed items were enforcement gaps or doc/hygiene fixes under adopted laws.

---

## 2. Append-Only Resolution Ledger (Reuses Review IDs Directly)

| Review ID | Explore Ref | Severity | Original Claim & Proposed Repair (Verbatim Summary) | Truth & Evidence | Kind (`Enforcement Gap` / `Law Change` / `Doc/Hygiene`) | Final Disposition | Action Taken & Lasting Value |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **R1-F1** | `V1 / L1` | `BLOCKING-HIGH` | Generator never reaches `offset == capacity`; expand `op_strategy` and `cap` range. | True — reproduced RED on unchanged `seed_repo` (`offset > self.cap` accepts `offset == cap`). | `Enforcement Gap` | `fixed-now` | Expanded `op_strategy` to `-2i16..=8i16`, `cap in 0usize..=6`, raised cases to `64`, added `L1[cap_bound]` assertion; kills `M01_replay_v1_off_by_one`. |
| **R1-F2** | `V2 / L3` | `BLOCKING-HIGH` | Missing coverage for `seq < next_seq`, invalid flags, and checksum corruption. | True — verified `M02` and `M03` escaped prior verifier. | `Enforcement Gap` | `fixed-now` | Added negative `rel` offsets, full `flags in any::<u8>()`, and checksum corruption checks; kills `M02_replay_hist_fix_seq_lt` and `M03_codec_skip_flag_check`. |
| **R1-F3** | `V1 / L1` | `NON-BLOCKING-MEDIUM` | Suspected `ReorderBuffer::new(0, 10)` leaves `capacity() == 0`. | Refuted — `crates/frame-buffer/src/lib.rs:23` already implements `cap: cap.max(1)` matching rustdoc line 20, verified by `cap in 0usize..=6` with `L1[cap_init]`. | `Doc/Hygiene` | `refuted` | Verified directly from source and property test; no code bug exists. |
| **R1-N1** | `L2` | `LOW` | Add diagnostic checkpoint tags and `next_seq()` assertion after `Drain`. | True — improved failure diagnostics and observation completeness. | `Doc/Hygiene` | `fixed-now` | Added `L2[drain_items]` and `L2[next_seq]` assertions in `prop_reorder_buffer_laws`. |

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
  - **What the verifier now proves**: Exact half-open window bounds `[next_seq, next_seq + capacity)`, `OutOfOrder` vs `WindowFull` discrimination, contiguous draining, and full header flag/checksum validation.
  - **Why the previous verifier missed it**: Narrowed `rel in 0..2` and `flags in 0..=VALID_FLAGS_MASK`.
  - **Decisive witnesses**: RED (`offset == cap` accepted), Mutant (`M01`, `M02`, `M03` all killed by proptest).
  - **Remaining limits**: Bounded sequence offsets near `initial_seq`.

---

## 5. Verification Log (Separate RED, Mutant Kill, and Post-Repair GREEN)

1. **RED on unchanged production**:
   - Result: `prop_reorder_buffer_laws` FAILED on `L1[push_result]` (`offset == cap`).
2. **Post-repair GREEN + Strict `VER-006` Mutation Gap Check**:
   - Result: `killed=3/3, gaps=0, non_kills=0` -> `gap_check_frame-buffer-ws.log`.

---

## 6. Reviewer Calibration

- **Accuracy**: `3 / 4` (`R1-F3` was a false positive refuted by `cap.max(1)` at `crates/frame-buffer/src/lib.rs:23`).
- **Depth & Signal-to-Noise**: High on generator bounds and error-path gaps.
- **Refuted / False-Positive Sub-Claims**: `R1-F3` (`ReorderBuffer::new(0, 10)` already clamps to `1`).

---

## 7. Readiness Verdict

- **Verdict**: `ready`
- **Basis**: All blocking enforcement gaps (`R1-F1`, `R1-F2`) and low-severity note (`R1-N1`) are closed and verified with RED, patched GREEN, and 3/3 mutation kills; `R1-F3` is empirically refuted with zero open design decisions.
