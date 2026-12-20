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

1. **`boundary-and-generator-ablation.md`**: `op_strategy()` restricts `rel` to `0i16..2i16` with `cap in 2usize..=6` and `prop_header_roundtrip_laws` restricts `flags` to `0u8..=VALID_FLAGS_MASK`, masking boundary and error-path defects.

---

## 2. Independent Observation Rebuilds

1. **History 1 (`L1`)**:
   - Primary authority: `crates/frame-buffer/src/lib.rs:50-52`
   - Contract-predicted observation: `ReorderBuffer::new(2, 10).push(12, vec![1])` returns `Err(CodecError::WindowFull)`.
   - Traced verifier path: `op_strategy()` generates `0i16..2i16` with `cap >= 2`, so `offset == cap` is unreachable -> Gap found -> `R1-F1`.

---

## 3. Findings (Explore Ref + 5 Mandatory Elements Each)

### R1-F1 — `[BLOCKING-HIGH]` Verifier generator never reaches `offset == capacity` boundary

0. **Explore Ref**: `V1 / L1`
1. **Claim challenged**: `tests/frame_buffer_ws_verifier.rs` `op_strategy()` and `prop_reorder_buffer_laws`
2. **Authority / checklist ID**: `VER-004`, `VER-013` + `crates/frame-buffer/src/lib.rs:50-52,60`
3. **Smallest legal witness or concrete escaping mutant**: `ReorderBuffer::new(2, 10).push(12, vec![1])` returns `Ok(())` instead of `Err(CodecError::WindowFull)` because production uses `if offset > self.cap`, which escapes when `rel` is restricted to `0i16..2i16`.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Expand `op_strategy` relative offset range to `-2i16..=8i16` with `cap in 0usize..=6` and assert `buffered_len() <= capacity()`.

### R1-F2 — `[BLOCKING-HIGH]` Missing coverage for `seq < next_seq`, invalid flags, and checksum corruption

0. **Explore Ref**: `V2 / L3`
1. **Claim challenged**: `tests/frame_buffer_ws_verifier.rs` `prop_reorder_buffer_laws` and `prop_header_roundtrip_laws`
2. **Authority / checklist ID**: `VER-004`, `VER-006` + `crates/frame-buffer/src/lib.rs:51`, `crates/codec-types/src/lib.rs:32,49`
3. **Smallest legal witness or concrete escaping mutant**: Skipping `seq < next_seq` or `hdr.flags & !VALID_FLAGS_MASK != 0` (`InvalidFlags`) or checksum verification in `decode_header` escapes because `rel >= 0`, `flags <= VALID_FLAGS_MASK`, and no byte corruption is generated.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Include negative `rel` offsets in `op_strategy` and generate full `flags in any::<u8>()` plus single-byte checksum corruption in `prop_header_roundtrip_laws`.

---

## 4. Shortcut Audit & `VER-001`..`VER-016` Summary

- **Shortcuts Detected**: `R1-F1`, `R1-F2` (narrowed generator domains).
- **Checklist Summary**: `VER-004`, `VER-006`, `VER-013` failed.

---

## 5. Mutation Evidence Audit & Residual Escaping Mutants

- **Residual Escaping Mutant Scan**: Off-by-one `offset > self.cap`, `seq < next_seq` removal, and skipped `InvalidFlags` / checksum checks all escape.

---

## 6. Non-Blocking Observations (`LOW`)

| Note ID | Explore Ref | Location | Observation & Optional Cleanup |
| --- | --- | --- | --- |
| **R1-N1** | `L2` | `tests/frame_buffer_ws_verifier.rs` | Assert `sut.next_seq() == m.next_seq` after `Drain` with diagnostic checkpoint tags. |
