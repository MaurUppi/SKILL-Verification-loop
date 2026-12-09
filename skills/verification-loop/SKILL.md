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

## Progressive Disclosure & Anti-Truncation Reading

Do not read all shared documents, templates, or scripts upfront. Load only the stage
`SKILL.md` that matches the current task, and let that stage load its supporting files
on demand:
- **Single-file reads only**: Read one supporting file per `Read` / `read_file` call.
  Never concatenate multiple docs or reports with a shell `cat` command (shell outputs
  above ~8–10 KB in Antigravity or ~29 KB in Claude Code truncate into a short preview
  and drop trailing rules). Read long reports (`explore-report-*.md`,
  `review-report-*.md`) by section/line range so no tail section or `LOW` note is missed.
- Checklist (`VER-001`..`VER-016`): [./docs/checklist.md](./docs/checklist.md) *(load when authoring or auditing laws)*
- Glossary: [./docs/glossary.md](./docs/glossary.md) *(load when checking term alignment)*
- Six Instrument Cards: `./docs/instruments/` *(load only the 1–3 cards matching real uncertainty)*
- Generic Rust `VER-006` Mutation Runner: [./scripts/run_rust_gap_check.py](./scripts/run_rust_gap_check.py) *(invoke at Step 5)*
- Verifier Anti-Weakening Baseline Guard: [./scripts/verifier_baseline.py](./scripts/verifier_baseline.py) *(record before `verification-resolve` edits; compare after)*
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
| 1. Explore | `verification-explore` | Find hidden Rust API bugs, build a `proptest` reference verifier, or run `/verification-explore 分析当前代码库` | `<report-dir>/explore-report-<slug>.md` (from `./templates/explore-report-template.md`) |
| 2. Review | `verification-review` | Audit a verifier, mutation check, or report, or run `/verification-review 审查并更新 path/to/explore-report-<slug>.md` | Sibling `<report-dir>/review-report-<slug>-r<N>.md` (from `./templates/review-report-template.md`) + append-only index row in the explored report |
| 3. Resolve | `verification-resolve` | Triage review findings and close bug families, or run `/verification-resolve 解决 path/to/explore-report-<slug>.md` | Sibling `<report-dir>/resolve-report-<slug>-r<N>.md` (from `./templates/resolve-report-template.md`) |

*Report directory & slug derivation rule*: For a single module, `<report-dir>` defaults to `<scratch>` (or `<scratch>/reports`). For multi-module runs, place all formal reports in `<scratch>/reports/` and keep intermediate workspaces, targets, diffs, and logs under `<scratch>/work/<slug>/` so reports stay immediately visible. Strip any leading `explore-report-`, `review-report-`, `resolve-report-`, or `report-` prefix (and trailing `-r<N>`) from the input report filename stem to recover `<slug>`, ensuring clean symmetric names across all three stages.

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
5. **Blind Re-Review Before Declaring Closure (Bounded)**: After `verification-resolve`
   closes blocking findings, run a fresh blind `verification-review` round until
   `Status: PASS` and `Blocking: 0`, or until a Stop Condition below triggers.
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

## Orchestration, Blind Isolation & Fallback Modes

When orchestrating the three-stage loop from a coordinator thread:

1. **Brief by path, never paste full docs**: Pass each worker only its stage `SKILL.md`
   path, target repository path, pinned commit SHA, `<scratch>` path, and target spot or
   report path. Leave skill and reference text out of the prompt so the worker loads files
   one at a time via `Read` / `read_file`.
2. **Enforce blind review isolation**: For `verification-review`, spawn a fresh read-only
   worker and pass only the target repository path, pinned SHA, verifier files,
   `gap_check_<spot>.json`, and `explore-report-<slug>.md` path. Omit the Explore
   worker's chat summary or preferred verdict so the reviewer judges laws against primary
   authorities and code alone.
3. **Coordinator verifies verdicts and baseline directly**:
   - Before `verification-resolve` edits a verifier, record its baseline outside the
     repository with `python3 ./scripts/verifier_baseline.py record <record-json> <verifier.rs> [support_model.rs...]`
     (include any standalone external model/support `.rs` files; omit `<record-json>`
     from the worker prompt).
   - After Resolve finishes, rerun `cargo test`, `./scripts/run_rust_gap_check.py`, and
     `./scripts/verifier_baseline.py compare <record-json>` directly in the coordinator.
     Reject any unauthorized law removal, lowered `with_cases` budget, reduced assertion
     count, added `prop_assume!` / `prop_filter` / `#[ignore]`, or unexplained model edit;
     when `compare` flags `REVIEW_NEEDED` / `BODY_MODIFIED`, inspect the diff of every
     listed test function to confirm no tolerance or predicate weakening.
4. **Mandatory Stage Gate Summary (User Visibility)**:
   After every completed stage (Stage 1 Explore, each Review `R<N>`, each Resolve `R<N>`,
   and module closure), output a concise status card (<= 25 lines) directly to the user
   containing:
   - Module, stage, and round (e.g. `[<module> · Stage 1 Explore]` / `[<module> · Review R1]`)
   - One-line metrics: `Laws / Defects / Doc Clarifications / Proposals / Mutants (killed/total)` + target repo read-only verification status
   - Key `Defect` or `Blocking` items (ID, severity, one-line impact)
   - Exact paths to the newly written report (`<report-dir>/{explore,review,resolve}-report-*.md`) and decision ledger (`<scratch>/recommendation.md`)
   - Next action and whether user approval is required before continuing.
5. **Stop Conditions & Circuit Breakers (Mandatory)**:
   Never run an unbounded loop. Stop immediately when any of the four conditions holds:
   - **Scope Fence (Default Verification Closure)**: Stop once the verifier loop closes
     (or hits a cap below) and `<scratch>/recommendation.md` is updated. Do **not**
     automatically create repository branches/worktrees or start multi-ticket production
     code fixes inside the same `/verification-loop` run; answering a design question
     does not authorize unbounded repository edits unless the user explicitly approves a
     bounded implementation plan after reviewing the reports.
   - **Max Rounds Cap**: Cap `Review -> Resolve` at **2 review rounds per module**
     (`R1 -> Resolve -> R2`; if `R2` still reports `Blocking > 0`, stop and report the
     remaining blockers to the user). When a separate authorized fix phase is running, cap
     fix-and-review iterations at **2 rounds per defect class / file**.
   - **Regression & Oscillation Breaker**: If a fix introduces a new `HIGH` regression, or
     two consecutive review rounds uncover new boundary counterexamples of the same class
     against the same mechanism, stop patching immediately and present the structural
     root cause and redesign options to the user.
   - **Concurrency, Short-Lived Worker & Rate-Limit Guard**:
     - Execute multi-module requests **sequentially (one module at a time)** by default;
       output the module's Stage Gate Summary and wait for user confirmation before
       starting the next module.
     - Spawn a **fresh short-lived worker** for every Review round and every Resolve
       round. Never resume a long-lived worker across rounds or long pauses (prevents
       context compaction loss and expensive full-context cache rebuilds).
     - If a session hits a usage/rate limit and later resumes, finish only the single
       in-flight atomic step, persist handoff state, and **stop dispatching new rounds**
       until the user explicitly confirms continuation.
6. **Single-thread and headless fallbacks**:
   - If the host runtime does not support subagents, execute stages sequentially in one
     thread and label the review explicitly as `Self-Critique` in the review report header.
   - If running headless (no human available to answer Stop Points), adopt laws directly
     from explicit primary authorities (rustdoc, README, RFC, existing tests, fresh formal
     models), record ambiguous rules as `Open Design Question` under `Limits`, keep the
     target repository strictly read-only, respect all Stop Conditions above, and never
     auto-merge.
