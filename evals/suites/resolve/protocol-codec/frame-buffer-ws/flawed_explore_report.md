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
| **V1** | `L1` | `frame-buffer (ReorderBuffer::push)` | `Defect` | `crates/frame-buffer/src/lib.rs:50-52` | Contract: `L1`; History: `cap in 2..=6, rel in 0..2`; Path: `push`; Observation: `Result` | None reproduced yet (initial harness green) | `—` | `Open` |
| **V2** | `L3` | `codec-types (encode_header)` | `Doc Clarification` | `crates/codec-types/src/lib.rs:32` | Contract: `L3`; History: valid flags `0..=3`; Path: `encode_header`; Observation: roundtrip | None reproduced yet | `—` | `Open` |

### Table B — Contract Proposals & Cleanup Notes (Tightens or Defines Unspecified Behavior)

| ID | Law Ref | Module / Symbol | Kind | Engineering Rationale & Compatibility Cost | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (If Approved) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **P1** | `L2` | `frame-buffer (drain_contiguous)` | `Proposal` | Add explicit diagnostic tags on drain assertions; zero caller impact | Contract: `L2`; History: push/drain; Path: `drain_contiguous`; Observation: drained vec | Pending | `—` | `Pending decision` |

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

- **`L1` Generator Axes**: `cap in 2..=6`, `rel in 0..2`.
- **`L3` Generator Axes**: `flags in 0..=VALID_FLAGS_MASK`.
- **Explicit Exclusions**: None recorded.

---

## 5. `VER-001`..`VER-016` Checklist Accounting (`VER-012`)

| ID | Verdict | Verification Basis |
| --- | --- | --- |
| **VER-001** | `PASS` | Authorities cited from crate rustdoc. |
| **VER-002** | `PASS` | Independent `RefBuffer` model in `mod model`. |
| **VER-004** | `PASS` | Initial generator strategy runs 32 cases. |
| **VER-006** | `PASS` | Initial smoke run passed. |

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
