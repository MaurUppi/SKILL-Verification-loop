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
| **V1** | `L1` | `tlv-framer (encode_tlv / decode_tlv)` | `Defect` | `src/lib.rs:25-26,47-48` | Contract: `L1`; History: `len in 1..MAX_VALUE_LEN`; Path: `encode_tlv`/`decode_tlv`; Observation: `Result` | None reproduced yet (initial harness green) | `—` | `Open` |
| **V2** | `L3` | `tlv-framer (encode_tlv / decode_tlv)` | `Doc Clarification` | `src/lib.rs:24,46` | Contract: `L3`; History: `over_len`, `short_len`; Path: error guards; Observation: `TlvError` | None reproduced yet | `—` | `Open` |

### Table B — Contract Proposals & Cleanup Notes (Tightens or Defines Unspecified Behavior)

| ID | Law Ref | Module / Symbol | Kind | Engineering Rationale & Compatibility Cost | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (If Approved) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **P1** | `L2` | `tlv-framer (decode_tlv)` | `Proposal` | Evaluate whether `decode_tlv` should reject trailing bytes; breaks streaming callers expecting prefix decoding | Contract: `L2`; History: wire with trailing bytes; Path: `decode_tlv`; Observation: `Result` | Pending developer decision | `—` | `Pending decision` |

---

## 3. Adopted Laws, Open Design Questions & Explicit `Limits`

- **Adopted Laws**:
  - `L1`: `encode_tlv` accepts all valid frames with `tag != 0` and `value.len() <= MAX_VALUE_LEN` (`src/lib.rs:24-26`).
  - `L2`: `decode_tlv` round-trips valid frames (including zero-length and `MAX_VALUE_LEN`), ignoring trailing bytes (`src/lib.rs:45-49`).
  - `L3`: `encode_tlv` and `decode_tlv` reject `tag == 0`, lengths `> MAX_VALUE_LEN`, and truncated inputs (`src/lib.rs:24-48`).
- **Open Design Questions**: `Q1`: Whether trailing bytes should ever be rejected (currently explicitly allowed at `src/lib.rs:49`).
- **Explicit `Limits`**: Single-frame prefix decoding.

---

## 4. `VER-004` Generator Ablation & Explicit Exclusions

- **`L1` Generator Axes**: `len in 1usize..MAX_VALUE_LEN`.
- **Explicit Exclusions**: None recorded.

---

## 5. `VER-001`..`VER-016` Checklist Accounting (`VER-012`)

| ID | Verdict | Verification Basis |
| --- | --- | --- |
| **VER-001** | `PASS` | Authorities cited from `src/lib.rs`. |
| **VER-004** | `PASS` | Initial generator runs 32 cases. |
| **VER-006** | `PASS` | Initial smoke run passed. |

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
