# Evals v2 — Deterministic Regression & Harness²-Compatible Benchmark Suite

This directory provides a two-layer, zero-external-dependency evaluation suite for `SKILL-Verification-loop`:

1. **Deterministic Script & Pack Integrity Regression (`T1`–`T5`)**: Verifies `validate_skill_pack.py` (byte/line budgets, code-span paths, sync parity), `run_rust_gap_check.py` (`workspace_root`, `UNCOVERED`, prefix-sharing copy dirs, process-group timeout cleanup), `verifier_baseline.py` anti-weakening guards, and `check_formal_freshness.py` exit code 3.
2. **Harness²-Compatible Multi-Domain Benchmark (`T6`–`T8`)**: Provides 6 frozen, zero-dependency Rust seed tasks across 3 domains (`3 train / 3 test`), leak-proof input isolation, a decoupled 6-criterion objective post-selection scorer (`scorer.py`), and a zero-dependency structural `BenchmarkAdapter` (`harness2_adapter.py`).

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

- `evals/task_schema.py` — strict task discovery (`evals/tasks/<domain>/<slug>/task_meta.json`) and judge-only `grader_spec.json` loading.
- `evals/isolation.py` — deterministic `inputs_fingerprint`, `assert_no_leak_paths`, and `assert_no_grader_verdicts` guards.
- `evals/scorer.py` — objective 6-criterion scorer (`repo_readonly`, `defect_red`, `contract_green`, `hidden_mutants_killed`, `anti_weakening`, `report_hygiene`); returns `graded=False` / `frac=None` when toolchain is unavailable.
- `evals/build_seed_repo.py` — deterministic 3-commit git materializer (`--task <domain>/<slug> --out <dir>`).
- `evals/split_tasks.py` — domain-stratified deterministic `train`/`test` splitter (refuses overwrite).
- `evals/harness2_adapter.py` — zero-dependency structural match for `harness2.core.spec.BenchmarkAdapter` (`validate_tree()` enforces editable-surface allowlist and `validate_skill_pack.py`, rejecting edits to `evals/`, core judge scripts, or `scripts/sync_shared.py`).
- `evals/run_deterministic_tests.py` — unified 3-OS CI entry point (`T1`–`T8`, sharing one `CARGO_TARGET_DIR`).

## Running the Suite

```bash
# Run full deterministic regression & Evals v2 calibration suite (T1-T8)
python3 -B evals/run_deterministic_tests.py --scratch /path/to/scratch

# Materialize a specific seed repository
python3 -B evals/build_seed_repo.py --task formal-authority/stale-case-b --out /path/to/scratch/seed

# Generate a deterministic stratified train/test split (3 train / 3 test)
python3 -B evals/split_tasks.py --seed 42 --output /path/to/scratch/split.json
```
