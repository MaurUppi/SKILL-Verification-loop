---
name: verification-explore
description: >-
  Explore a Rust repository or public API using probe-driven reference-model
  verification (probes, independent reference models, proptest state machines, and
  mutation gap checks) without modifying the target repository by default. Automatically
  activate when asked to explore a Rust codebase for hidden bugs, verify public API
  contracts, build model-based property verifiers, or audit test coverage gaps — as well
  as on explicit user invocation.
---

# Verification Explore (Rust Reference-Verifier Workflow)

Explore a Rust crate's public API with **probes**, **independent reference-model
verifiers** (`proptest`), and **mutation gap checks** to surface confirmed defects,
doc clarifications, and contract proposals — without modifying the target repository by
default.

**Lazy loading & anti-truncation:** Do not read all supporting files upfront, and **never read `scripts/*.py` source files** (invoke them via CLI; the `gap_check` JSON schema is in `./references/rust-patterns.md`). Read one file per `Read` / `read_file` call — never concatenate multiple docs in one shell `cat` command (Antigravity truncates shell stdout above ~8–10 KB; Claude Code truncates tool results above ~29 KB). Load each file only when its step arrives:
- Step 1 (Automatic recon & `VER-001` freshness check): invoke `./scripts/check_formal_freshness.py` (do not read its source)
- Step 2 & Step 5 (Boundary patterns & mutation config schema): [./references/rust-patterns.md](./references/rust-patterns.md)
- Step 3–4 (Laws & Verifier authoring): [./docs/checklist.md](./docs/checklist.md) (`VER-001`..`VER-016`)
- **Only when triggered** (skip unless triggered by contract ambiguity, `VER-009` concept splits, `>5` laws / complex stateful models, or a surviving mutant): [./references/implicit-invariants.md](./references/implicit-invariants.md), [./docs/glossary.md](./docs/glossary.md), and the single matching card under `./docs/instruments/`
- Step 5 (Mutation execution): invoke `./scripts/run_rust_gap_check.py` (load `./docs/instruments/mutant-gap-search.md` **only** if a mutant survives)
- Step 6 (Final report): [./templates/explore-report-template.md](./templates/explore-report-template.md)

## Core Principles & Anti-Shortcut Guardrails

1. **Read-Only Repository by Default**: Never modify the target repository until the
   developer explicitly approves merging fixes or tests. Place all harnesses, probes,
   verifiers, `CARGO_TARGET_DIR`, temporary crate copies, persisted mutation configs, and
   reports inside `<scratch>` (a writable directory outside the target repository,
   honoring workspace scratch rules, `$VERIFICATION_SCRATCH_DIR`, or a user-specified
   path). Confirm `git -C <repo> status --porcelain` stays empty.
2. **Prove Every Claim with Execution**: Never report a finding from static reading alone.
   Every finding requires an executed Rust check calling the real public API and recording
   expected vs. observed results (either a focused `src/bin/probe_*.rs` on large/ambiguous
   APIs, or directly via the `tests/<spot>_verifier.rs` RED run on small, well-documented APIs).
3. **Authority First — Never Model Hack (`VER-001`)**: Production output is evidence,
   never authority. Always check existing **formal models** (TLA+, Lean 4, Kani) alongside
   README, rustdoc, protocol specs (RFCs), and existing tests before claiming a mismatch.
   Copying production branches into the model to make tests pass is **model hacking**.
4. **Verifier First — Zero Ghost Laws (`VER-003`)**: Every law declared in opening prose
   MUST have an executable check, reachable generator/action variant, and (for confirmed
   defects or approved proposals) a recorded RED run on unchanged production before
   validating any fix. Never write prose-only ghost laws.
5. **Truly Independent Model (`VER-002`, `VER-011`)**:
   - The model MUST compute expected observations from the `plan` alone — **never** read
     SUT outputs (e.g. never feed `sut.parsed_items()` into the model for
     `sut.supports_item()`).
   - Never copy production data structures (`VecDeque`), helper methods, or bit-by-bit
     checksum loops verbatim. Use a simpler or independent formulation (abstract
     offset-to-byte map, pure event-history evaluator, 128-bit exact math, standard
     checksum test vectors).
6. **Full Checkpoints, Full Grammar, No Masking (`VER-004`, `VER-005`, `VER-015`)**:
   - Check every promised observation at every checkpoint (for ranges, check sub-ranges
     and exact byte contents, not only full-range length; for multi-frame batches, parse
     and verify **every frame** including frames `1..N` and trailing `finish()` frames).
   - Never inject synthetic fallback headers that mask missing or zeroed frame fields.
   - Cover all protocol code tables, multi-byte encoding boundaries (e.g. `>= 0x80`),
     `None`/`Some` variants, exact saturation thresholds, and large offsets.
7. **Zero Exits on Mutants & Persistent Evidence (`VER-006`)**:
   - Never dismiss a surviving mutant as "equivalent" or subtract it from the denominator.
     Classify survivors using [./docs/instruments/mutant-gap-search.md](./docs/instruments/mutant-gap-search.md).
   - Run mutations via [./scripts/run_rust_gap_check.py](./scripts/run_rust_gap_check.py)
     with a persisted JSON config inside `<scratch>`. Every mutant's `find` pattern MUST
     match once (`count == 1`), baseline tests MUST be 100% GREEN (never mix an unfixed
     RED test into a mutation run), `cargo test` MUST run with `--test-threads=1`,
     explicit timeouts, strict checkpoint-tag assertion parsing, and `.proptest-regressions`
     snapshot/restore in `finally`.
8. **Law-Only Verifier Files & Separate Budgets (`VER-007`, `VER-016`)**:
   - Do not put hardcoded unit tests in `tests/<spot>_verifier.rs`. Run fixed regressions
     and constructed histories through the same model, driver, and check.
   - Give expensive codec properties and cheap pure properties separate
     `ProptestConfig::with_cases(...)` budgets.
9. **Separate Defects from Proposals (`VER-012`)**:
   - **Defect**: breaks an accepted authority (docs, rustdoc, existing test, formal model).
   - **Doc Clarification**: code matches formal proof/tests, only rustdoc wording is loose.
   - **Proposal**: tightens or defines an unspecified contract (must state rationale and
     compatibility cost).

## Four Milestones & Stop Points

Announce each milestone with elapsed time when truly reached:
1. Probe findings proved against real public APIs
2. Potential laws approved by the developer
3. Runnable Rust `proptest` verifier executing on real code
4. Confirmed defect caught (or design questions settled) + mutation gap check closed

Stop and ask **only** when the developer must decide:
- Which candidate spot to explore
- Whether a finding is a defect or intended behavior
- Settling an open design question or contract proposal
- Approving potential laws (or a complex design grammar when triggered)
- Whether to keep findings in the ledger or authorize merging into the target repository

Between stop points, keep working and narrate in plain statements (no question marks).
Explain uncommon terms (`probe`, `law`, `verifier`, `model`, `shrinking`, `mutant`,
`gap check`) in one line on first use.

## Workflow

### Step 1: Recon & Candidate Selection (Read-Only)

Batch independent read-only lookups in parallel (do not spend separate turns on repeated `ls` or `git status` checks). If the user named a target API, start there. Otherwise survey quickly:
1. Read `Cargo.toml`, `src/lib.rs`, and top-level docs (`README.md`).
2. Rank hot files by fix history:
   `git -C <repo> log --max-count=50 -i --grep=fix --name-only --format=`
3. Automatically run `python3 ./scripts/check_formal_freshness.py --repo <repo> --auto`
   alongside inventorying existing `proptest!` suites. Pre-existing formal models are NOT
   required (the script exits cleanly with `NO_FORMAL_MODELS_FOUND` when none exist);
   when TLA+, Lean 4, or Kani models are discovered, triage any `DRIFTED` model per
   `VER-001` (Case A: impl-only -> property still holds; Case B: explicit contract
   evolution -> `Stale Formal Model` + `resync-stale-model` row in Section 9; Case C:
   ambiguous -> `Open Design Question`).
4. Present **2–3 candidate public behaviors** (promise, authority, caller impact, why an
   independent reference model fits) and recommend one. Stop for the developer's choice.

### Step 2: Isolated Scratch Harness & Probes

Create a standalone Cargo package at `<scratch>/Cargo.toml`:

```toml
[package]
name = "verify-harness"
version = "0.1.0"
edition = "2024" # match target crate edition

[dependencies]
<target-crate> = { path = "<abs-path-to-target-crate>" }

[dev-dependencies]
proptest = "1"
```

Always run Cargo with `CARGO_TARGET_DIR=<scratch>/target --manifest-path <scratch>/Cargo.toml` (or a caller-provided pre-warmed `CARGO_TARGET_DIR`).

**Probe vs. Direct Verifier Fast Path:**
- For **large, ambiguous, or opaque APIs**, write and run `src/bin/probe_<spot>.rs` using the checklist in [./references/rust-patterns.md](./references/rust-patterns.md) (and [./references/implicit-invariants.md](./references/implicit-invariants.md) if unstated assumptions appear), reporting findings by class (`Possible bug`, `Inconsistency`, `Untested behavior`, `Design question`) with minimal snippet, quoted authority, impact, and hit count.
- For **small, self-contained APIs with explicit contracts** (or headless runs against a named spot), skip the throwaway `src/bin/probe_<spot>.rs` binary and proceed to **Step 3** (honoring its Law Worksheet, `design-grammar.md`/instrument triggers, and `Limits`; stop for developer law approval in interactive runs, or adopt laws directly from explicit primary authorities in headless runs), then run Step 4 (`tests/<spot>_verifier.rs`) against unchanged production as the executable probe yielding minimal shrunk RED witnesses (record `Probes: N/A (Direct Verifier Fast Path)` in Step 6).

### Step 3: Propose Potential Verifier & Laws

Work out each law privately using the Law Worksheet in
[./references/rust-patterns.md](./references/rust-patterns.md).
- When a rule lacks clear authority or conflates obligations, apply
  [./docs/instruments/law-discovery.md](./docs/instruments/law-discovery.md) or
  [./docs/instruments/tension-scan.md](./docs/instruments/tension-scan.md).
- When proposing >5 laws or complex stateful interactions, apply
  [./docs/instruments/design-grammar.md](./docs/instruments/design-grammar.md) and show
  the reduced model design for sign-off.

Present:
- Owned public API and a 2–4 line contract snippet
- **Potential laws** ("For every ..." + quoted authority; include no-panic on valid input
  and algebraic/round-trip laws where applicable)
- **Open design questions** (separate from laws; kept as `Limits` until settled)
- A short numbered decision list at the end.

### Step 4: Build & Run the Rust Verifier

Write `<scratch>/tests/<spot>_verifier.rs` following `VER-001`..`VER-016`:
1. Opening `//!` prose: `Owns`, `Adopted Laws` (exact match with executable checks),
   `Developer Decisions`, and `Limits`.
2. `mod model`: independent reference implementation (verified against `VER-002`, no SUT
   reads, no copied production structures).
3. Generators (`proptest` strategies) satisfying `VER-004` and `VER-015` (all code tables,
   thresholds, `None`/`Some`, multi-byte boundaries, constructed histories for required
   states) — no hardcoded unit tests (`VER-016`).
4. `proptest!` checks comparing every promised observation at every checkpoint (`VER-005`),
   using explicit format arguments in `prop_assert_eq!`. Keep the verifier focused and
   proportional: group related stateful laws into 1–2 cohesive `proptest!` functions with
   state-derived boundary actions and `ProptestConfig::with_cases(64..=256)` for pure
   in-memory APIs (raising cases only when needed for wide search spaces).

Run on the **unchanged** target crate first:
- Fix harness/model bugs before attributing a failure to production.
- Any failure under an adopted law is a confirmed RED witness; record its minimal shrunk
  counterexample.

### Step 5: Temporary-Copy Fix Verification & Persisted Mutation Gap Check

Without modifying the target repository:
1. Persist a JSON mutation config at `<scratch>/gap_check_<spot>.json` (see
   [./references/rust-patterns.md](./references/rust-patterns.md) Section 3) listing
   any minimal fix `patches` for confirmed defects or approved proposals, `crate_unit_tests`,
   and focused single-decision semantic `mutants` (1 per adopted law and per relevant
   historical `fix` commit — typically 4–8 high-signal mutants on small crates, ensuring
   every `proptest!` kills >=1 mutant).
2. Execute the bundled strict `VER-006` runner
   [./scripts/run_rust_gap_check.py](./scripts/run_rust_gap_check.py) (load
   [./docs/instruments/mutant-gap-search.md](./docs/instruments/mutant-gap-search.md)
   **only** if a mutant survives):
   - Copies the target crate to `<scratch>/<crate>-copy` (excluding `target`, `.git`),
     applies patches with strict `count == 1`, and confirms 100% GREEN baseline
     (verifier + crate unit tests) before running any mutant.
   - Runs every mutant with `--test-threads=1`, explicit timeouts, checkpoint-tag
     classification, and `.proptest-regressions` snapshot/restore in `finally`.
   - Restores `<scratch>/Cargo.toml`, copied source files, and regression files in `finally`.
3. Close every surviving mutant (strengthen generators/observations, record dead code as a
   Cleanup Note, or surface a law question) — **no equivalent-mutant exits**.

### Step 6: Write Default Exploration Report & Recommend Independent Review

By default, always write a complete, concise, evidence-dense exploration report to
`<scratch>/explore-report-<slug>.md` (or the user-specified report path) following
[./templates/explore-report-template.md](./templates/explore-report-template.md) — keep
each table row and checklist entry to one crisp factual line without repeating prose
across sections — including:
- Authority & original-implementation cross-check summary (per project `AGENTS.md` when present)
- Stable immutable Explore IDs anchored across the loop: Laws (`L1..` / module-prefixed),
  **Table A — Defects & Doc Clarifications** (`V1..`, breaking an accepted authority, with
  `VER-012` 4-tuple and `Law Ref`), and **Table B — Contract Proposals & Cleanup Notes**
  (`P1..`, `C1..`, with rationale, compatibility cost, and `Law Ref`)
- `VER-004` generator ablation & exclusions and the complete `VER-001`..`VER-016` checklist table
- Persisted config/log paths (`red_run_r<N>.log`, `gap_check_<spot>.json`, `gap_check_run_r<N>.log`)
- Confirmation that `git -C <repo> status --porcelain` is empty
- An empty append-only **Review History Index** section ready for `verification-review`
  (`R<N>-F*` / `R<N>-N*` references back to `V*`/`P*`/`C*`), plus optional append-only
  **Implementation & Merge Record** (Section 8) and **Formal Verification Handoff**
  (Section 9) sections (populate any `resync-stale-model` row if Step 1 detected a stale
  formal model; leave `new-model` rows empty until fixes are approved and merged — leaving
  Section 9 unused has zero impact if no downstream formal verification is run)

Offer a walk-through following one caught bug, an independent blind review using
`verification-review`, exploring another spot, or explicit authorization to merge
selected fixes into the repository.
