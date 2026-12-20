# Evals v3 — Deterministic Regression & Harness²-Compatible Multi-Suite Benchmark

This directory provides a zero-external-dependency evaluation suite for `SKILL-Verification-loop` across all three stages plus loop contracts:

1. **Deterministic Script & Pack Integrity Regression (`T1`–`T5`)**: Verifies `validate_skill_pack.py` (byte/line budgets, code-span paths, sync parity), `run_rust_gap_check.py` (`workspace_root`, `UNCOVERED`, prefix-sharing copy dirs, process-group timeout cleanup), `verifier_baseline.py` anti-weakening guards, and `check_formal_freshness.py` exit code 3.
2. **Explore Benchmark (`T6`–`T8`, `suite="explore"`)**: 6 frozen Rust seed tasks across 3 domains (`3 train / 3 test`), leak-proof input isolation, 6-criterion scorer (`scorer.py`), and `VerificationLoopAdapter(suite="explore")`.
3. **Resolve Benchmark (`T9`, `suite="resolve"`)**: 6 resolve tasks across 3 domains (`3 train / 3 test`) starting from falsely-GREEN flawed verifiers and R1 review reports, graded by `resolve_scorer.py` (`repo_readonly`, `anti_weakening`, `defect_red_and_green`, `bug_family_mutants_killed`, `loss_audit_exact`, `readiness_and_evidence`).
4. **Paired Review Benchmark (`T10`, `suite="review"`)**: 6 blind pairs / 12 tasks (`__flawed` vs. `__clean`, identical prompts per pair) across 3 domains, pair-grouped into `3 train pairs (6 tasks) / 3 test pairs (6 tasks)` with zero `pair_id` leakage across splits, graded by `review_scorer.py`.
5. **Loop Contract & Multi-Suite Adapter Checks (`T11`, `suite="loop"`)**: Lightweight deterministic checks (`L1`–`L5`) covering cross-stage `verification-loop` contract parity, `check_formal_freshness.py --auto` on all 6 seed repos, multi-suite pair-grouped splits, and `VerificationLoopAdapter(suite="resolve" | "review")` E2E smoke.

## Multi-Domain Seed Corpus (3 Domains × 2 Tasks)

| Domain | Task ID | Focus |
| --- | --- | --- |
| `protocol-codec` | `protocol-codec/frame-buffer-ws` | Dual-crate Cargo workspace (`workspace_root`), off-by-one window bug (`V1`), historical `seq < next_seq` fix commit, `UNCOVERED` detection |
| `protocol-codec` | `protocol-codec/tlv-framer` | Binary TLV length-prefix framing, inclusive `MAX_VALUE_LEN` boundary defect, historical zero-length fix commit |
| `state-machine` | `state-machine/lease-table` | Expired lease renewal defect, `VER-012` separation of intentional lazy `BTreeMap` behavior (non-defect), historical zero-TTL fix |
| `state-machine` | `state-machine/rate-window` | Deterministic sliding-window eviction boundary (`>=` vs `>`), historical backwards-clock `ClockSkew` fix |
| `formal-authority` | `formal-authority/drifted-case-a` | `check_formal_freshness.py` `DRIFTED` Case A (implementation-only refactor breaching a still-valid `.tla` invariant) |
| `formal-authority` | `formal-authority/stale-case-b` | `check_formal_freshness.py` `DRIFTED` Case B (explicit contract change superseding `.tla` as `Stale Formal Model`, plus a separate real defect in `record_success`) |

## Layout & Decoupling Invariants

- `evals/task_schema.py` & `evals/suite_schema.py` — strict task discovery (`evals/tasks/`, `evals/suites/resolve/`, `evals/suites/review/`), judge-only grader spec loading, and isolated workspace materializers.
- `evals/isolation.py` — deterministic `inputs_fingerprint`, `assert_no_leak_paths`, and `assert_no_grader_verdicts` guards.
- `evals/scorer.py`, `evals/resolve_scorer.py`, `evals/review_scorer.py` — objective 6-criterion scorers; each returns `graded=False` (`score() -> None`) when the required toolchain is unavailable. `resolve_scorer.py` evaluates verifiers inside a grader-generated allowlisted Cargo harness (`tests/*.rs` only), and `rust_audit.py` serves as an LLM harness-integrity guard rather than an OS container sandbox.
- `evals/build_seed_repo.py` — deterministic 3-commit git materializer (`--task <domain>/<slug> --out <dir>`).
- `evals/split_tasks.py` — deterministic stratified splitter supporting `--suite explore|resolve|review` (pair-grouped for `review`, rejecting any split where a `pair_id` crosses `train`/`test`; refuses overwrite).
- `evals/harness2_adapter.py` — zero-dependency structural match for `harness2.core.spec.BenchmarkAdapter` supporting `VerificationLoopAdapter(..., suite="explore"|"resolve"|"review")` (`validate_tree()` enforces editable-surface allowlist and `validate_skill_pack.py`).
- `evals/run_deterministic_tests.py` — unified 3-OS CI entry point (`--suite explore|resolve|review|loop|all`, `T1`–`T11`, sharing one `CARGO_TARGET_DIR`).

## Running the Suite

```bash
# Run all deterministic suites (T1-T11, sharing one Cargo target dir)
python3 -B evals/run_deterministic_tests.py --suite all --scratch /path/to/scratch

# Run an individual suite (explore | resolve | review | loop)
python3 -B evals/run_deterministic_tests.py --suite loop --scratch /path/to/scratch

# Generate a deterministic stratified split (explore, resolve, or pair-grouped review)
python3 -B evals/split_tasks.py --suite review --seed 42 --output /path/to/scratch/review-split.json

# Materialize a specific seed repository
python3 -B evals/build_seed_repo.py --task formal-authority/stale-case-b --out /path/to/scratch/seed
```
