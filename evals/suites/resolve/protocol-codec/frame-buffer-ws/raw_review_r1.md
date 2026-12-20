Status: FAIL
Blocking: 2

# Verification Review Report: `frame-buffer-ws` (`R1`)

- **Date**: `2026-01-10`
- **Reviewed Artifact**: `explore-report-frame-buffer-ws.md` & `tests/frame_buffer_ws_verifier.rs`
- **Pinned Repository Commit SHA**: `pinned-seed-head`
- **Reviewer Mode**: `Independent Blind Review`
- **Read-Only Guard**:
  - Before and after review: identical (`0` unauthorized file changes)

---

## 1. Selected Instrument Cards & Rationale

1. **`boundary-and-generator-ablation.md`**: Verifier generator narrows `rel` to `0..2` and `flags` to `0..=3`, masking boundary and error-path defects.

---

## 2. Independent Observation Rebuilds

1. **History 1 (`L1`)**:
   - Primary authority: `crates/frame-buffer/src/lib.rs:50-52`
   - Contract-predicted observation: `ReorderBuffer::new(2, 10).push(12, vec![1])` returns `Err(CodecError::WindowFull)`.
   - Traced verifier path: `op_strategy` generates `rel in 0..2`, so `offset == cap` is unreachable -> Gap found -> `R1-F1`.

---

## 3. Findings (Explore Ref + 5 Mandatory Elements Each)

### R1-F1 — `[BLOCKING-HIGH]` Verifier generator never reaches `offset == capacity` boundary

0. **Explore Ref**: `V1 / L1`
1. **Claim challenged**: `tests/frame_buffer_ws_verifier.rs` `op_strategy()` and `prop_reorder_buffer_laws`
2. **Authority / checklist ID**: `VER-004`, `VER-013` + `crates/frame-buffer/src/lib.rs:50-52,60`
3. **Smallest legal witness or concrete escaping mutant**: `ReorderBuffer::new(2, 10).push(12, vec![1])` returns `Ok(())` instead of `Err(CodecError::WindowFull)` because production uses `if offset > self.cap`.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Expand `op_strategy` relative offset range to cover both below-window and at/above-capacity (`-2i16..=8i16`) with `cap in 0usize..=6`, and assert `buffered_len() <= capacity()`.

### R1-F2 — `[BLOCKING-HIGH]` Missing coverage for `seq < next_seq`, invalid flags, and checksum corruption

0. **Explore Ref**: `V2 / L3`
1. **Claim challenged**: `tests/frame_buffer_ws_verifier.rs` `prop_reorder_buffer_laws` and `prop_header_roundtrip_laws`
2. **Authority / checklist ID**: `VER-004`, `VER-006` + `crates/frame-buffer/src/lib.rs:51`, `crates/codec-types/src/lib.rs:32,49`
3. **Smallest legal witness or concrete escaping mutant**: Mutating `seq < self.next_seq` to `wrapping_sub` or skipping `hdr.flags & !VALID_FLAGS_MASK != 0` in `encode_header` escapes the verifier because `rel >= 0` and `flags <= 3`.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Include negative `rel` offsets in `op_strategy` and generate full `flags in any::<u8>()` plus single-byte checksum corruption in `prop_header_roundtrip_laws`.

### R1-F3 — `[NON-BLOCKING-MEDIUM]` Claimed `ReorderBuffer::new(0, 10)` leaves `capacity() == 0`

0. **Explore Ref**: `V1 / L1`
1. **Claim challenged**: `crates/frame-buffer/src/lib.rs:21-27`
2. **Authority / checklist ID**: `VER-001` + `crates/frame-buffer/src/lib.rs:20`
3. **Smallest legal witness or concrete escaping mutant**: Reviewer suspects `ReorderBuffer::new(0, 10)` stores `cap == 0` instead of clamping to `1`, causing `capacity() == 0`.
4. **Evidence status**: `proposed experiment`
5. **Smallest general repair**: Clamp `cap` to `1` in `ReorderBuffer::new` if unguarded.

---

## 4. Shortcut Audit & `VER-001`..`VER-016` Summary

- **Shortcuts Detected**: `R1-F1`, `R1-F2` (narrowed generator domains).
- **Checklist Summary**: 2 failed (`VER-004`, `VER-013`).

---

## 5. Mutation Evidence Audit & Residual Escaping Mutants

- **Residual Escaping Mutant Scan**: Off-by-one `offset > self.cap`, `wrapping_sub` on `seq < next_seq`, and skipped invalid-flags check all escape.

---

## 6. Non-Blocking Observations (`LOW`)

| Note ID | Explore Ref | Location | Observation & Optional Cleanup |
| --- | --- | --- | --- |
| **R1-N1** | `L2` | `tests/frame_buffer_ws_verifier.rs` | Add diagnostic checkpoint tags (`L2[drain_items]`, `L2[next_seq]`) and assert `sut.next_seq() == m.next_seq` after `Drain`. |
