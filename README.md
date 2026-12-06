# Verification loop

English | [简体中文](./README_CHS.md)

A closed-loop, read-only-by-default Rust reference-model verification skill pack compatible with [vercel-labs/skills](https://github.com/vercel-labs/skills) (`npx skills`).

All four skills support **model auto-invocation** (progressive disclosure / lazy loading) as well as explicit user invocation.

## Goal

### What It Can Do
- **Read-only Rust API verification**: Explore a Rust crate's public API with runnable probes (`src/bin/probe_*.rs`), independent `proptest` reference models, and strict `VER-006` semantic mutation gap checks on temporary copies (supporting single crates and multi-crate Cargo workspaces via `workspace_root`, per-test `UNCOVERED` coverage enforcement, and process-group timeout cleanup) without touching the target repository.
- **Authority-backed defect vs. proposal separation**: Cross-check every finding against primary authorities (rustdoc, README, RFC/protocol specs, existing tests, and formal models) — automatically running a zero-dependency `git` freshness check (`check_formal_freshness.py`) whenever TLA+, Lean 4, or Kani models exist so stale models never cause false defects — and strictly separate confirmed defects (`Table A`) from contract-tightening proposals and cleanup notes (`Table B`).
- **Closed-loop blind review, anti-weakening baseline, and lossless bug-family resolution**: Support coordinator orchestration and blind-review isolation (with single-thread and headless fallbacks), independent blind adversarial reviews (`VER-001`..`VER-016` + selective Instrument Cards, with optional executable `Proposed Executable Mutants (JSON)` blocks), anti-weakening verifier baseline checks (`verifier_baseline.py`), lossless reviewed-party resolution with end-to-end ID traceability (`V*/P*/C*` ↔ `R<N>-F*` / `R<N>-N*`) and symmetric stage report naming (`explore-report-<slug>.md` → `review-report-<slug>-r<N>.md` → `resolve-report-<slug>-r<N>.md`), and optional append-only merge & formal-verification handoff sections (Sections 8–9) that stay zero-impact if unused.

### What It Cannot / Does Not Do
- **Not a formal prover or concurrency model checker**: It does not replace TLA+/TLC (async/concurrent interleaving state machines), Lean 4 (unbounded mathematical proofs), or Kani (bounded symbolic `unsafe`/UB checks); it complements them at the Rust public API, serialization, and boundary-contract layer.
- **No automatic production edits**: The target repository stays read-only by default; merging verified patches or tests into production requires explicit developer approval.
- **No direct hardware or live-peer verification**: It cannot prove real hardware timing, live network-peer behavior, or weak-memory-order CPU races (controlled premises must be recorded in `Limits` per `VER-014`).
- **Rust / Cargo scope**: The bundled `proptest` patterns and `VER-006` mutation runner target Rust (`Cargo`) crates rather than arbitrary non-Rust runtimes.

## Included Skills

| Skill | Role | Default Output |
| --- | --- | --- |
| `verification-loop` | Three-stage router, coordinator orchestration & blind-review isolation protocol, single-thread/headless fallbacks, and shared contract rules | Routes or orchestrates one or all three stages |
| `verification-explore` | Read-only recon, runnable Rust probes, independent `proptest` reference models, strict `VER-006` mutation gap checks (with `workspace_root` & `UNCOVERED` gates) | `<scratch>/explore-report-<slug>.md` |
| `verification-review` | Independent blind adversarial audit using `VER-001`..`VER-016` and selective Instrument Cards (supports executable mutant JSON output) | Sibling `review-report-<slug>-r<N>.md` (+ optional append-only index row) |
| `verification-resolve` | Reviewed-party lossless disposition ledger (reuses `R<N>-F*`/`R<N>-N*` IDs with `Explore Ref`), `verifier_baseline.py` anti-weakening guard, bug-family closure, RED/GREEN/mutant verification, and Loss Audit | Sibling `resolve-report-<slug>-r<N>.md` |

## Installation (`npx skills`)

Install globally using the default `npx skills` multi-agent configuration (installs canonical copies into `~/.agents/skills/` and symlinks detected agents such as Antigravity `~/.gemini/config/skills/`, Claude Code, Codex, Cursor, etc.):

```bash
# Install from GitHub (interactive agent selection / default detected agents)
npx skills add MaurUppi/SKILL-Verification-loop -g

# Non-interactive install of all skills using npx skills defaults
npx skills add MaurUppi/SKILL-Verification-loop -g -s '*' -y

# Or install from a local clone
npx skills add /path/to/SKILL-Verification-loop -g -s '*' -y

# List discoverable skills without installing
npx skills add MaurUppi/SKILL-Verification-loop --list
```

## How to Use (End-to-End Example)

You can trigger any stage either by describing your intent in natural language (the model loads the matching skill automatically) or by invoking its slash command explicitly. `<scratch>` is any writable directory outside the target repository — you can specify it explicitly as `path/to/folder` in your prompt (e.g. `output to path/to/folder`) or configure `$VERIFICATION_SCRATCH_DIR`.

Below is a complete read-only verification loop for a target spot (`<slug> = my-api`), ending with handoff to production merge:

### 1. Explore (`verification-explore`)

```text
/verification-explore Explore this Rust repository and verify its public API contracts (scratch: path/to/folder)
```

- Runs probes, builds an independent `proptest` reference verifier, verifies minimal fixes on a temporary crate copy, and runs a strict `VER-006` mutation gap check while keeping the target repository read-only.
- **Outputs** (in `<scratch>/verify-my-api/`):
  - `explore-report-my-api.md` — primary ledger (`V1`, `P1`, `P2`, laws `L1`–`L4`)
  - `tests/my_api_verifier.rs` — `proptest` reference-model verifier
  - `gap_check_my_api.json` — persisted mutation & minimal-patch config

### 2. Independent Blind Review — Round 1 (`verification-review`)

```text
/verification-review Review and update <scratch>/verify-my-api/explore-report-my-api.md
```

- Audits the verifier and report read-only against `VER-001`..`VER-016` and selective Instrument Cards.
- **Outputs**:
  - `review-report-my-api-r1.md` (`Status: FAIL`, `Blocking: N`, findings `R1-F1`–`R1-Fk` each tagged with `Explore Ref`, e.g. `P1 / L2`; optionally includes a structured `Proposed Executable Mutants (JSON)` block ready to merge into `gap_check_my_api.json`)
  - Appends one index row to the **Review History Index** at the bottom of `explore-report-my-api.md` (without editing Sections 1–6).

### 3. Reviewed-Party Resolution (`verification-resolve`)

```text
/verification-resolve Resolve <scratch>/verify-my-api/explore-report-my-api.md
```

- Auto-locates the latest linked review report (`review-report-my-api-r1.md`); records the verifier baseline with `verifier_baseline.py record` before editing, fixes every enforcement gap and bug family on the scratch verifier/copy, verifies RED → GREEN → 100% mutant kills (`gaps = 0`, `non_kills = 0`, `uncovered = 0`), and runs `verifier_baseline.py compare` afterwards to block unauthorized law removals, lowered case budgets, or silent weakening.
- **Outputs**:
  - `resolve-report-my-api-r1.md` — reuses `R1-F1`–`R1-Fk` verbatim as primary keys (with `Explore Ref`), records any spawned cleanup note (`C1`), and completes the 1:1 Step 7 Loss Audit.

### 4. Independent Blind Re-Review — Round 2 (`verification-review`)

```text
/verification-review Review and update <scratch>/verify-my-api/explore-report-my-api.md
```

- Re-checks every `R1-F1`–`R1-Fk` item blindly and scans for residual escaping mutants.
- **Outputs**:
  - `review-report-my-api-r2.md` (`Status: PASS`, `Blocking: 0`, plus optional non-blocking notes `R2-N1`–`R2-Nm`)
  - Appends the R2 `PASS` row to `explore-report-my-api.md`.

### 5. Which File to Use When Merging into Production

Once you explicitly approve merging verified fixes and tests into the target repository:

| Artifact | Role During Production Merge |
| --- | --- |
| `explore-report-my-api.md` | **Primary spec & merge checklist** — defines what to change (`V1`, `P1`, `P2`, optional `C1`), authorities, and RED witnesses; after committing approved changes, the implementing agent updates Section 8 (and Section 9 readiness if formal verification follows). |
| `review-report-my-api-r2.md` | **Gate sign-off & merge caveats** — confirms `Status: PASS, Blocking: 0` and lists any `R2-N*` notes to preserve when editing production files. |
| `gap_check_my_api.json` + `tests/my_api_verifier.rs` | **Patch & test blueprints** — reference patches and `proptest` contract tests ready to adapt into the crate's `src/` and `tests/`. |
| `review-report-*-r1.md` & `resolve-report-*-r1.md` | **Audit trail only** — no action needed during merge unless revisiting a past tradeoff. |

## Repository Structure & Single Source of Truth

```text
SKILL-Verification-loop/
├── .github/workflows/ci.yml     # 3-OS CI (Ubuntu, macOS, Windows) for pack validation & evals
├── README.md
├── README_CHS.md
├── CHANGELOG.md
├── LICENSE
├── evals/                       # Seed dual-crate Rust workspace and deterministic regression suite
│   ├── frame-buffer-ws/         # ~220-LOC zero-dependency dual-crate workspace (planted bug + fix commit)
│   ├── build_seed_repo.py       # Materializes a deterministic 3-commit git seed repository
│   └── run_deterministic_tests.py
├── shared/                      # Single Source of Truth (edit shared docs/scripts/templates here)
│   ├── docs/                    # checklist.md (VER-001..VER-016), glossary.md, instruments/*.md
│   ├── scripts/                 # run_rust_gap_check.py, verifier_baseline.py, check_formal_freshness.py, prepare_formal_handoff.py, validate_skill_pack.py
│   └── templates/               # explore/review/resolve report templates
├── scripts/
│   └── sync_shared.py           # Materializes shared/ into self-contained skills/<name>/ copies
└── skills/
    ├── verification-loop/
    ├── verification-explore/
    ├── verification-review/
    └── verification-resolve/
```

`vercel-labs/skills` rejects parent-escaping symlinks when installing from local directories (`linkRoot` boundary). Therefore, shared files live in `shared/` and are materialized as real files inside each `skills/<name>/` directory by `scripts/sync_shared.py`.

<details>
<summary>Maintenance &amp; Verification</summary>

After editing anything under `shared/` or `skills/`:

```bash
# 1. Sync shared/ into each self-contained skill directory
python3 scripts/sync_shared.py

# 2. Validate frontmatter, byte/line budgets (Claude Code & Antigravity), links, code-span paths, sync parity, and forbidden terms
python3 shared/scripts/validate_skill_pack.py .

# 3. Run the deterministic regression suite on the dual-crate seed workspace (budgets, workspace_root, UNCOVERED, timeout cleanup, baseline guard)
python3 evals/run_deterministic_tests.py --scratch /path/to/scratch
```

</details>

## Acknowledgments

Thanks to the upstream open-source project [TanStack/oracles](https://github.com/TanStack/oracles) for the core verification-loop ideas, instrument-card framework, and templates that inspired this Rust adaptation.

## License

This project is licensed under the [MIT License](./LICENSE).
