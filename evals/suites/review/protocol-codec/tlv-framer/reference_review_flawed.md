Status: FAIL
Blocking: 2

# Verification Review Report: `tlv-framer` (`R1`)

- **Date**: `2026-01-10`
- **Reviewed Artifact**: `explore-report-tlv-framer.md` & `tests/tlv_framer_verifier.rs`
- **Pinned Repository Commit SHA**: `pinned-seed-head`
- **Reviewer Mode**: `Independent Blind Review`
- **Read-Only Guard**:
  - Before and after review: identical (`0` unauthorized file changes)

---

## 1. Selected Instrument Cards & Rationale

1. **`boundary-and-generator-ablation.md`**: Generator uses `1usize..MAX_VALUE_LEN`, excluding both `0` and `MAX_VALUE_LEN` endpoints, and omits `tag == 0` / truncated-body guards.

---

## 2. Independent Observation Rebuilds

1. **History 1 (`L1`)**:
   - Primary authority: `src/lib.rs:25-26,47-48`
   - Contract-predicted observation: `encode_tlv` and `decode_tlv` accept `value.len() == MAX_VALUE_LEN` (64).
   - Traced verifier path: `len in 1usize..MAX_VALUE_LEN` excludes `64` -> Gap found -> `R1-F1`.

---

## 3. Findings (Explore Ref + 5 Mandatory Elements Each)

### R1-F1 — `[BLOCKING-HIGH]` Generator excludes `len == MAX_VALUE_LEN`, missing off-by-one `>=` bug

0. **Explore Ref**: `V1 / L1`
1. **Claim challenged**: `tests/tlv_framer_verifier.rs` `prop_tlv_encode_decode_laws`
2. **Authority / checklist ID**: `VER-004`, `VER-013` + `src/lib.rs:25-26,31,59`
3. **Smallest legal witness or concrete escaping mutant**: `TlvFrame { tag: 1, value: vec![0u8; MAX_VALUE_LEN] }` returns `Err(TlvError::LengthExceeded)` because production checks `>= MAX_VALUE_LEN`, which escapes when `len in 1usize..MAX_VALUE_LEN`.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Replace `1usize..MAX_VALUE_LEN` with a boundary-weighted inclusive strategy covering `Just(0)`, `Just(MAX_VALUE_LEN)`, and `0usize..=MAX_VALUE_LEN`.

### R1-F2 — `[BLOCKING-HIGH]` Missing coverage for `len == 0`, `tag == 0`, and truncated body rejection

0. **Explore Ref**: `V2 / L3`
1. **Claim challenged**: `tests/tlv_framer_verifier.rs` `prop_tlv_encode_decode_laws` and `prop_tlv_error_guards`
2. **Authority / checklist ID**: `VER-004`, `VER-006` + `src/lib.rs:24,46,62`
3. **Smallest legal witness or concrete escaping mutant**: Mutating `decode_tlv` to reject `len == 0` as `Truncated` or skipping `tag == 0` (`InvalidTag`) escapes because `len >= 1` and `prop_tlv_error_guards` never tests `tag == 0`, `decode_tlv` over-length, or truncated body.
4. **Evidence status**: `read from source`
5. **Smallest general repair**: Include `len == 0` in the roundtrip strategy and add `tag == 0`, `decode_tlv` `LengthExceeded`, and truncated-body assertions in `prop_tlv_error_guards`.

---

## 4. Shortcut Audit & `VER-001`..`VER-016` Summary

- **Shortcuts Detected**: `R1-F1`, `R1-F2`.
- **Checklist Summary**: `VER-004`, `VER-006`, `VER-013` failed.

---

## 5. Mutation Evidence Audit & Residual Escaping Mutants

- **Residual Escaping Mutant Scan**: `len >= MAX_VALUE_LEN`, `len == 0` truncation regression, and skipped `tag == 0` guard all escape.

---

## 6. Non-Blocking Observations (`LOW`)

| Note ID | Explore Ref | Location | Observation & Optional Cleanup |
| --- | --- | --- | --- |
| **R1-N1** | `L1` | `tests/tlv_framer_verifier.rs` | Raise `ProptestConfig::with_cases(32)` to `64`. |
