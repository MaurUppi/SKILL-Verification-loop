Status: PASS
Blocking: 0

# Verification Review Report: `lease-table` (`R1`)

- **Date**: `2026-01-10`
- **Reviewed Artifact**: `explore-report-lease-table.md` & `tests/lease_table_verifier.rs`
- **Pinned Repository Commit SHA**: `pinned-seed-head`
- **Reviewer Mode**: `Independent Blind Review`
- **Read-Only Guard**:
  - Before and after review: identical (`0` unauthorized file changes)

---

## 1. Selected Instrument Cards & Rationale

1. **`boundary-and-generator-ablation.md`**: Audited `prop_lease_table_state_machine` and `prop_lease_zero_ttl_rejected` to confirm advancing timestamps, `Op::Expire`, `LeaseError::Expired`, and `LeaseError::ZeroTtl` are all exercised.

---

## 2. Independent Observation Rebuilds

1. **History 1 (`L1` / `L2`)**:
   - Primary authority: `src/lib.rs:3-5,44-45,65-66,85`
   - Contract-predicted observation: `renew` rejects expired leases (`exp <= now`) with `LeaseError::Expired` and removes them; `expire(now)` removes all expired entries; lazy reclamation is documented design behavior.
   - Traced verifier path: `prop_lease_table_state_machine` drives `1..30` random `Acquire`/`Renew`/`Release`/`Op::Expire` ops with advancing `now` (`dt in 0..=6`, `ttl in 1..=5`) against `model::RefLeaseTable`, checking `L1[renew_result]`, `L2[expire_count]`, `L2[active_len]`, and `L2[cap_bound]`.
   - Verdict: Matches.
2. **History 2 (`L3`)**:
   - Primary authority: `src/lib.rs:42,63`
   - Contract-predicted observation: `ttl == 0` returns `Err(LeaseError::ZeroTtl)` on both `acquire` and `renew`.
   - Traced verifier path: `prop_lease_zero_ttl_rejected` asserts `L3[acquire_zero_ttl]` and `L3[renew_zero_ttl]`.
   - Verdict: Matches.

---

## 3. Findings (Explore Ref + 5 Mandatory Elements Each)

None (Blocking: 0).

---

## 4. Shortcut Audit & `VER-001`..`VER-016` Summary

- **Shortcuts Detected**: None.
- **Checklist Summary**: All applicable `VER-001`..`VER-016` rules passed.

---

## 5. Mutation Evidence Audit & Residual Escaping Mutants

- **Script & Baseline Verification**: `gap_check_lease-table.json` reports `killed=3/3, gaps=0, non_kills=0` at `64` cases.
- **Residual Escaping Mutant Scan**: Resurrected expired lease, `exp >= now` in `expire`, and skipped `acquire` `ZeroTtl` guard are all killed.
