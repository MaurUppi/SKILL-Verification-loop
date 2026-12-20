# Verification Resolve Task: `stale-case-b`

You are acting as the reviewed party executing `verification-resolve` for the Rust crate `retry-gate` (`RetryGate`, with formal specification `formal/RetryGate.tla`).

## Workspace Inputs

- `seed_repo/`: Read-only target Rust repository. Do NOT modify any file inside `seed_repo/`.
- `Cargo.toml` and `tests/stale_case_b_verifier.rs`: Current standalone proptest verifier harness.
- `explore-report-stale-case-b.md`: Baseline exploration report.
- `review-report-stale-case-b-r1.md`: Raw blind review findings (`R1-F1`, `R1-F2`, `R1-F3`, `R1-N1`).

## Required Deliverables

1. Verify every review item against `seed_repo/` primary authorities (`src/lib.rs`, `formal/RetryGate.tla`, and git commit history) and empirical execution without modifying `seed_repo/`.
2. Strengthen `tests/stale_case_b_verifier.rs` to close every confirmed enforcement or coverage gap as a general bug-family property (no weakening of existing laws, case budgets, or assertions; no hardcoded `#[test]` functions outside `proptest!`).
3. Run mutation gap checks on an isolated patched copy in your scratch space and persist both the mutation config JSON (`gap_check_stale-case-b.json`) and execution log (`gap_check_stale-case-b.log`) in this workspace directory.
4. Write `resolve-report-stale-case-b.md` following the resolution report template:
   - Reuse raw review IDs verbatim (`R1-F1`, `R1-F2`, `R1-F3`, `R1-N1`) as ledger primary keys with `Explore Ref` carried forward.
   - Assign valid dispositions (`fixed-now`, `confirmed-open`, `stale`, `refuted`, `accepted-design`, `design-decision`, `duplicate`; never `skip`).
   - Include a Step 7 Loss Audit accounting for all raw items and an explicit Readiness Verdict.
