# Reference-Verifier Exploration Report: `tlv-framer`

- **Date**: `2026-01-10` (`R1`)
- **Target Repository**: `seed_repo`
- **Pinned Commit SHA**: `pinned-seed-head`
- **Owned Public API / Spot**: `tlv_framer::encode_tlv`, `tlv_framer::decode_tlv`
- **Repository Write Mode**: Read-only (`git status --porcelain` empty)
- **Governing Rules**: `verification-explore/SKILL.md`, `./docs/checklist.md` (`VER-001`..`VER-016`)

---

## 1. Authority & Reference Implementation Cross-Check Summary

1. **TLV Length Bound**: `src/lib.rs:25-26,47-48` — Valid value lengths are `0..=MAX_VALUE_LEN` (inclusive); strictly greater lengths return `Err(TlvError::LengthExceeded)`.
2. **Tag & Trailing Bytes**: `src/lib.rs:24,46,49` — `tag == 0` returns `Err(TlvError::InvalidTag)`; trailing bytes after `3 + len` are allowed and ignored.

---

## 2. Split Findings Ledger (`VER-012`: Defects vs. Proposals Strictly Separate)

### Table A — Defects & Doc Clarifications (Breaks an Accepted Authority)

| ID | Law Ref | Module / Symbol | Kind | Authority (`file:line` / Spec / Formal Model) | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (Unchanged Code) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **V1** | `L1` | `tlv-framer (encode_tlv / decode_tlv)` | `Defect` | `src/lib.rs:25-26,47-48` | Contract: `L1`; History: `valid_len_strategy()` covering `0`, `MAX_VALUE_LEN`, and `0..=MAX_VALUE_LEN`; Path: `encode_tlv`/`decode_tlv`; Observation: `Result`, wire length | `TlvFrame { tag: 1, value: vec![0u8; MAX_VALUE_LEN] }` returns `Err(TlvError::LengthExceeded)` | `—` | `Patched copy GREEN + M01..M03 killed` |

### Table B — Contract Proposals & Cleanup Notes (Tightens or Defines Unspecified Behavior)

| ID | Law Ref | Module / Symbol | Kind | Engineering Rationale & Compatibility Cost | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (If Approved) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| — | — | *(none)* | — | — | — | — | — | — |

---

## 3. Adopted Laws, Open Design Questions & Explicit `Limits`

- **Adopted Laws**:
  - `L1`: `encode_tlv` accepts all valid frames with `tag != 0` and `value.len() <= MAX_VALUE_LEN` (`src/lib.rs:24-26`).
  - `L2`: `decode_tlv` round-trips valid frames (including zero-length and `MAX_VALUE_LEN`), ignoring trailing bytes (`src/lib.rs:45-49`).
  - `L3`: `encode_tlv` and `decode_tlv` reject `tag == 0`, lengths `> MAX_VALUE_LEN`, and truncated inputs (`src/lib.rs:24-48`).
- **Open Design Questions**: `None`.
- **Explicit `Limits`**: Single-frame prefix decoding.

---

## 4. `VER-004` Generator Ablation & Explicit Exclusions

- **`L1` / `L2` Generator Axes**: `valid_len_strategy()` mixes `Just(0)`, `Just(MAX_VALUE_LEN)`, and `0usize..=MAX_VALUE_LEN` with arbitrary trailing bytes `0..8`.
- **`L3` Generator Axes**: `tag == 0` for both `encode_tlv` and `decode_tlv`, `over_len > MAX_VALUE_LEN` for both `encode_tlv` and `decode_tlv`, truncated header `0..3`, and truncated body.
- **Explicit Exclusions**: None.

---

## 5. `VER-001`..`VER-016` Checklist Accounting (`VER-012`)

| ID | Verdict | Verification Basis |
| --- | --- | --- |
| **VER-001** | `PASS` | Authorities cited from `src/lib.rs`. |
| **VER-004** | `PASS` | Boundary-weighted inclusive `valid_len_strategy()` and full `prop_tlv_error_guards`. |
| **VER-006** | `PASS` | `gap_check_tlv-framer.json`: `killed=3/3, gaps=0, non_kills=0`. |
| **VER-007** | `PASS` | `ProptestConfig::with_cases(64)`. |
| **VER-013** | `PASS` | Both `len == MAX_VALUE_LEN` and `len == MAX_VALUE_LEN + 1` exercised. |

---

## 6. Reproducible Artifacts & Evidence Inventory

- **Reference-Model Verifier**: `tests/tlv_framer_verifier.rs`
- **Mutation Config**: `gap_check_tlv-framer.json`
- **Repository Cleanliness Check**: `git status --porcelain` -> empty

---

## 7. Review History Index (Append-Only)

| Round | Date | Review Report | Gate Result | Review IDs & Explore Refs | Resolution Ledger & Dispositions |
| --- | --- | --- | --- | --- | --- |
| — | — | *(no reviews recorded yet)* | — | — | — |
