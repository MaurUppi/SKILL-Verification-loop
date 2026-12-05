---
name: verification-loop
description: >-
  Orchestrate or route the three-stage Rust reference-model verification loop:
  verification-explore (probe, model, proptest verifier, mutation gap check),
  verification-review (adversarial blind audit), and verification-resolve
  (lossless disposition ledger and bug-family closure). Automatically activate
  when the user asks to verify a Rust codebase end-to-end, audit a verification
  report, or resolve review findings, as well as on explicit skill invocation.
---

# Verification Loop (3-Stage Rust Reference-Verifier System)

This skill pack provides a closed-loop, read-only-by-default workflow for verifying Rust
public APIs with **probes**, **independent reference-model verifiers** (`proptest`),
**strict `VER-006` mutation gap checks**, **independent adversarial review**, and
**lossless bug-family closure**.

Both the model (automatically on matching intent) and the user (explicitly by skill name
or slash command) may invoke this router or any of the three stage skills directly.

## Progressive Disclosure (Lazy Loading)

Do not read all shared documents, templates, or scripts upfront. Load only the stage
`SKILL.md` that matches the current task, and let that stage load its supporting files
on demand:
- Checklist (`VER-001`..`VER-016`): [./docs/checklist.md](./docs/checklist.md) *(load when authoring or auditing laws)*
- Glossary: [./docs/glossary.md](./docs/glossary.md) *(load when checking term alignment)*
- Six Instrument Cards: `./docs/instruments/` *(load only the 1–3 cards matching real uncertainty)*
- Generic Rust `VER-006` Mutation Runner: [./scripts/run_rust_gap_check.py](./scripts/run_rust_gap_check.py) *(invoke at Step 5)*
- Zero-Dependency Formal-Model Freshness Checker: [./scripts/check_formal_freshness.py](./scripts/check_formal_freshness.py) *(run automatically in Step 1 recon / `VER-001`)*
- Optional Formal-Verification Handoff Helper: [./scripts/prepare_formal_handoff.py](./scripts/prepare_formal_handoff.py) *(optional; referenced inside report Section 9 only when a user chooses downstream formal verification)*
- Pack Integrity Validator: [./scripts/validate_skill_pack.py](./scripts/validate_skill_pack.py) *(invoke when editing this skill pack)*
- Report Templates:
  - Explore: [./templates/explore-report-template.md](./templates/explore-report-template.md)
  - Review: [./templates/review-report-template.md](./templates/review-report-template.md)
  - Resolve: [./templates/resolve-report-template.md](./templates/resolve-report-template.md)

## Stage Routing

Route requests to the matching stage skill (or execute the three stages in order):

| Stage | Skill | Trigger Intent / Example Prompt | Default Output Artifact |
| --- | --- | --- | --- |
| 1. Explore | `verification-explore` | Find hidden Rust API bugs, build a `proptest` reference verifier, or run `/verification-explore 分析当前代码库` | `<scratch>/explore-report-<slug>.md` (from `./templates/explore-report-template.md`) |
| 2. Review | `verification-review` | Audit a verifier, mutation check, or report, or run `/verification-review 审查并更新 path/to/explore-report-<slug>.md` | Sibling `<dir>/review-report-<slug>-r<N>.md` (from `./templates/review-report-template.md`) + append-only index row in the explored report |
| 3. Resolve | `verification-resolve` | Triage review findings and close bug families, or run `/verification-resolve 解决 path/to/explore-report-<slug>.md` | Sibling `<dir>/resolve-report-<slug>-r<N>.md` (from `./templates/resolve-report-template.md`) |

*Slug derivation rule*: strip any leading `explore-report-`, `review-report-`, `resolve-report-`, or `report-` prefix (and trailing `-r<N>`) from the input report filename stem to recover `<slug>`, ensuring clean symmetric names across all three stages.

## Core Non-Negotiables Across All Stages

1. **Read-Only Repository by Default**: Never modify the target repository until the
   developer explicitly approves merging fixes or tests. Store all harnesses, temporary
   crate copies, `CARGO_TARGET_DIR`, mutation configs, and reports under `<scratch>`
   (a writable directory outside the target repository — explicitly specified by the user
   as `path/to/folder`, configured via `$VERIFICATION_SCRATCH_DIR`, or following workspace
   scratch rules).
2. **Primary Authority First & Automatic Formal-Model Freshness Check (`VER-001`)**:
   `verification-loop` does not require pre-existing `proptest`, TLA+, Lean 4, or Kani
   models. As a standard part of Step 1 recon, automatically run
   `./scripts/check_formal_freshness.py --repo <repo> --auto` (zero external dependency,
   pure `git`; exits cleanly with zero impact when no formal models exist). When models
   are found, triage drifted models into Case A (impl-only -> property still holds),
   Case B (explicit contract change -> `Stale Formal Model` + `resync-stale-model` note in
   Section 9), or Case C (ambiguous -> `Open Design Question`).
3. **Strict Ledger Separation (`VER-012`)**: Keep Defects, Doc Clarifications, and
   Contract Proposals strictly separate.
4. **Strict `VER-006` Mutation Discipline**: Run mutations on a verified 100% GREEN
   baseline with `--test-threads=1`, explicit timeouts, checkpoint-tag classification,
   `count == 1` edit guards, and `.proptest-regressions` snapshot/restore. Zero
   equivalent-mutant exits.
5. **Blind Re-Review Before Declaring Closure**: After `verification-resolve` closes
   blocking findings, run a fresh blind `verification-review` round until `Status: PASS`
   and `Blocking: 0`.
6. **Cross-Stage ID Traceability (No Silent Renumbering)**:
   - `verification-explore` owns immutable primary IDs: Laws (`L1..` or module-prefixed
     `TS1..`), Defects/Clarifications (`V1..`), Proposals (`P1..`), Cleanup Notes (`C1..`),
     and Mutants (`M01..`).
   - `verification-review` (Round `R<N>`) uses round-scoped IDs (`R<N>-F1..Fk` for
     findings, `R<N>-N1..Nm` for `LOW` notes/footnotes) and MUST include an explicit
     `Explore Ref` linking each item back to its Explore ID / Law ID (`V1 / L1`,
     `P1 / L2`, `Verifier-Wide`, or `New`).
   - `verification-resolve` MUST reuse the raw review's IDs (`R<N>-F*`, `R<N>-N*`)
     verbatim as primary ledger keys — never invent a parallel third numbering sequence
     (`R01..RN`) — while carrying `Explore Ref` forward on every row (using `R<N>-S1..`
     only for newly discovered sibling bugs spawned during neighbor search).
