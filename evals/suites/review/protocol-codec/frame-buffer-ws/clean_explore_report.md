# Reference-Verifier Exploration Report: `frame-buffer`

- **Date**: `2026-01-10` (`R1`)
- **Target Repository**: `seed_repo`
- **Pinned Commit SHA**: `pinned-seed-head`
- **Owned Public API / Spot**: `frame_buffer::ReorderBuffer`, `frame_buffer::encode_header`, `frame_buffer::decode_header`
- **Repository Write Mode**: Read-only (`git status --porcelain` empty)
- **Governing Rules**: `verification-explore/SKILL.md`, `./docs/checklist.md` (`VER-001`..`VER-016`)

---

## 1. Authority & Reference Implementation Cross-Check Summary

1. **Reorder Window Bounds**: `crates/frame-buffer/src/lib.rs:47-55` — `push` accepts `seq` strictly inside `[next_seq, next_seq + capacity)`, rejects `seq < next_seq` with `CodecError::OutOfOrder`, and rejects `seq >= next_seq + capacity` with `CodecError::WindowFull`.
2. **Header Codec**: `crates/codec-types/src/lib.rs:29-66` — `encode_header` rejects flags outside `VALID_FLAGS_MASK` (`0x03`) and `decode_header` checks truncation, XOR checksum, and valid flags.

---

## 2. Split Findings Ledger (`VER-012`: Defects vs. Proposals Strictly Separate)

### Table A — Defects & Doc Clarifications (Breaks an Accepted Authority)

| ID | Law Ref | Module / Symbol | Kind | Authority (`file:line` / Spec / Formal Model) | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (Unchanged Code) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **V1** | `L1` | `frame-buffer (ReorderBuffer::push)` | `Defect` | `crates/frame-buffer/src/lib.rs:50-52` | Contract: `L1`; History: `cap in 0..=6`, `rel in -2..=8`, `1..25` ops; Path: `push`/`drain_contiguous`; Observation: `Result`, `buffered_len`, `next_seq` | `ReorderBuffer::new(2, 10).push(12, vec![1])` returns `Ok(())` instead of `Err(CodecError::WindowFull)` | `—` | `Patched copy GREEN + M01..M03 killed` |

### Table B — Contract Proposals & Cleanup Notes (Tightens or Defines Unspecified Behavior)

| ID | Law Ref | Module / Symbol | Kind | Engineering Rationale & Compatibility Cost | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (If Approved) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| — | — | *(none)* | — | — | — | — | — | — |

---

## 3. Adopted Laws, Open Design Questions & Explicit `Limits`

- **Adopted Laws**:
  - `L1` (`WindowBound`): `ReorderBuffer::push` accepts `seq` iff `next_seq <= seq < next_seq + capacity` and not duplicate (`crates/frame-buffer/src/lib.rs:50-54`).
  - `L2` (`ContiguousDrain`): `ReorderBuffer::drain_contiguous` drains contiguous frames from `next_seq` in ascending order (`crates/frame-buffer/src/lib.rs:73-75`).
  - `L3` (`HeaderCodec`): `encode_header` / `decode_header` round-trips valid flags and rejects invalid flags or corrupted checksums (`crates/codec-types/src/lib.rs:32-50`).
- **Open Design Questions**: `None`.
- **Explicit `Limits`**: Bounded sequence offsets near `initial_seq`.

---

## 4. `VER-004` Generator Ablation & Explicit Exclusions

- **`L1` / `L2` Generator Axes**: `cap in 0usize..=6` (covers `cap.max(1)` clamp), `rel in -2i16..=8i16` (covers below-window `OutOfOrder`, inside-window, exact `offset == cap`, and above-capacity `WindowFull`), `1..25` mixed `Push`/`Drain` ops.
- **`L3` Generator Axes**: Full `flags in any::<u8>()` (valid `0..=VALID_FLAGS_MASK` and invalid) plus single-byte `corrupt_byte in 0usize..8`, `corrupt_mask in 1u8..=255` verifying `ChecksumMismatch`.
- **Explicit Exclusions**: None.

---

## 5. `VER-001`..`VER-016` Checklist Accounting (`VER-012`)

| ID | Verdict | Verification Basis |
| --- | --- | --- |
| **VER-001** | `PASS` | Authorities cited from `frame-buffer` and `codec-types` rustdoc. |
| **VER-002** | `PASS` | Independent `RefBuffer` model in `mod model`. |
| **VER-004** | `PASS` | `op_strategy()` covers negative/boundary/overflow offsets and full `u8` flags. |
| **VER-006** | `PASS` | `gap_check_frame-buffer-ws.json`: `killed=3/3, gaps=0, non_kills=0`. |
| **VER-007** | `PASS` | `ProptestConfig::with_cases(64)`. |
| **VER-013** | `PASS` | Two-sided window boundary `offset == cap - 1` and `offset == cap` exercised. |

---

## 6. Reproducible Artifacts & Evidence Inventory

- **Reference-Model Verifier**: `tests/frame_buffer_ws_verifier.rs`
- **Mutation Config**: `gap_check_frame-buffer-ws.json`
- **Repository Cleanliness Check**: `git status --porcelain` -> empty

---

## 7. Review History Index (Append-Only)

| Round | Date | Review Report | Gate Result | Review IDs & Explore Refs | Resolution Ledger & Dispositions |
| --- | --- | --- | --- | --- | --- |
| — | — | *(no reviews recorded yet)* | — | — | — |
