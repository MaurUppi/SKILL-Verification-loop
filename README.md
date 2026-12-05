# Verification loop

English | [简体中文](./README_CHS.md)

A closed-loop, read-only-by-default Rust reference-model verification skill pack compatible with [vercel-labs/skills](https://github.com/vercel-labs/skills) (`npx skills`).

All four skills support **model auto-invocation** (progressive disclosure / lazy loading) as well as explicit user invocation.

## Goal

### What It Can Do
- **Read-only Rust API verification**: Explore a Rust crate's public API with runnable probes (`src/bin/probe_*.rs`), independent `proptest` reference models, and strict `VER-006` semantic mutation gap checks on temporary crate copies without touching the target repository.
- **Authority-backed defect vs. proposal separation**: Cross-check every finding against primary authorities (rustdoc, README, RFC/protocol specs, existing tests, and formal models) and strictly separate confirmed defects (`Table A`) from contract-tightening proposals and cleanup notes (`Table B`).
- **Closed-loop audit and bug-family resolution**: Run independent blind adversarial reviews (`VER-001`..`VER-016` + selective Instrument Cards) and lossless reviewed-party resolution with end-to-end ID traceability (`V*/P*/C*` ↔ `R<N>-F*` / `R<N>-N*`) and standardized stage report naming (`explore-report-<slug>.md` → `review-report-<slug>-r<N>.md` → `resolve-report-<slug>-r<N>.md`).

### What It Cannot / Does Not Do
- **Not a formal prover or concurrency model checker**: It does not replace TLA+/TLC (async/concurrent interleaving state machines), Lean 4 (unbounded mathematical proofs), or Kani (bounded symbolic `unsafe`/UB checks); it complements them at the Rust public API, serialization, and boundary-contract layer.
- **No automatic production edits**: The target repository stays read-only by default; merging verified patches or tests into production requires explicit developer approval.
- **No direct hardware or live-peer verification**: It cannot prove real hardware timing, live network-peer behavior, or weak-memory-order CPU races (controlled premises must be recorded in `Limits` per `VER-014`).
- **Rust / Cargo scope**: The bundled `proptest` patterns and `VER-006` mutation runner target Rust (`Cargo`) crates rather than arbitrary non-Rust runtimes.

## Included Skills

| Skill | Role | Default Output |
| --- | --- | --- |
| `verification-loop` | Three-stage router and shared contract rules | Routes to one or all three stages |
| `verification-explore` | Read-only recon, runnable Rust probes, independent `proptest` reference models, strict `VER-006` mutation gap checks | `<scratch>/explore-report-<slug>.md` |
| `verification-review` | Independent blind adversarial audit using `VER-001`..`VER-016` and selective Instrument Cards | Sibling `review-report-<slug>-r<N>.md` (+ optional append-only index row) |
| `verification-resolve` | Reviewed-party lossless disposition ledger (reuses `R<N>-F*`/`R<N>-N*` IDs with `Explore Ref`), bug-family closure, RED/GREEN/mutant verification, and Loss Audit | Sibling `resolve-report-<slug>-r<N>.md` |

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

## Repository Structure & Single Source of Truth

```text
SKILL-Verification-loop/
├── README.md
├── README_CHS.md
├── LICENSE
├── shared/                      # Single Source of Truth (edit shared docs/scripts/templates here)
│   ├── docs/                    # checklist.md (VER-001..VER-016), glossary.md, instruments/*.md
│   ├── scripts/                 # run_rust_gap_check.py, validate_skill_pack.py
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

# 2. Verify SHA-256 parity between shared/ and skills/*
python3 scripts/sync_shared.py --check

# 3. Validate frontmatter, relative links, zero escaping symlinks, and forbidden terms/paths
python3 shared/scripts/validate_skill_pack.py .
```

</details>

## Acknowledgments

Thanks to the upstream open-source project [TanStack/oracles](https://github.com/TanStack/oracles) for the core verification-loop ideas, instrument-card framework, and templates that inspired this Rust adaptation.

## License

This project is licensed under the [MIT License](./LICENSE).
