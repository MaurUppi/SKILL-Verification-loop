---
name: verification-review
description: >-
  Adversarially review Rust reference-model verification work (verifiers, exploration
  reports, mutation gap checks, and defect/proposal ledgers). Challenge whether each
  verifier actually enforces its stated laws, whether the laws are the right promises
  backed by real authorities (including TLA+/Lean 4/Kani models), and whether the work
  took shortcuts. Automatically activate when asked to review or audit a verification
  report, verifier suite, or mutation gap check — as well as on explicit user invocation.
---

# Verification Review (Rust Reference-Verifier Audit)

Ask two questions: **does the verifier enforce its stated law**, and **is that the right
law to promise?** A green verifier can coexist with a wrong law or a circular model; a
failing verifier can coexist with correct production.

**Lazy loading & anti-truncation:** Read one supporting file per `Read` / `read_file`
call — never concatenate multiple docs or reports in one shell `cat` command (Antigravity
truncates shell stdout above ~8–10 KB; Claude Code truncates tool results above ~29 KB).
Read long exploration reports by section/line range so no tail table is missed. Load only
what this audit actually needs (never read `scripts/*.py` source):
- Before scoring conformance (Steps 2–3): read [./docs/checklist.md](./docs/checklist.md) (`VER-001`..`VER-016`) in full so judgments follow obligations rather than headings.
- Run `python3 -E -B <skill-dir>/scripts/check_formal_freshness.py --repo <repo> --auto` whenever TLA+/Lean 4/Kani models exist — skip it only after confirming `git -C <repo> ls-files` has no `*.tla`/`*.lean` files (excluding `lakefile.lean`) **and** `rg -q 'cfg\(kani\)|kani::proof' <repo>` finds no Kani harnesses.
- Read [./docs/glossary.md](./docs/glossary.md) only if a terminology conflict exists; read [./references/rust-review-audit.md](./references/rust-review-audit.md) only when auditing non-obvious Rust `proptest` anti-patterns.
- Step 4: read at most 1–2 matching cards under `./docs/instruments/` only when real uncertainty remains after source tracing (do not load cards mechanically).
- Step 5: read [./templates/review-report-template.md](./templates/review-report-template.md) when writing the report.

**Read-only execution efficiency:** Gather `git -C <repo> rev-parse HEAD`, `status --porcelain`,
`log --oneline -n 10`, and `ls-files` alongside reading the target report, verifier,
`gap_check_*.json`, and `docs/checklist.md`. Then run `cargo test --test <verifier> -- --test-threads=1`
(with provided `CARGO_TARGET_DIR` when available) **once** on unchanged code to verify both
compile/lint hygiene and RED/GREEN reality in one step (record that single run's compiler/lint
result in the template's `Compile / Lint hygiene` line; do not run a separate `cargo test --no-run`
beforehand). Audit `gap_check_*.json` uniqueness (`count == 1`) and semantic validity by source
inspection; do **not** run a speculative multi-mutant temporary-copy loop during a read-only
review when source tracing and staged evidence already settle the verdict (record candidate
residual mutants as `proposed experiment` in Section 5). Verify `git -C <repo> rev-parse HEAD`
and `status --porcelain` once after writing the report.

Also apply repository-specific review rules (`AGENTS.md`, `GEMINI.md`, `CLAUDE.md`) and
verify `git -C <repo> status --porcelain` stays unchanged during read-only reviews.

## 1. Rebuild Observations Yourself

Do not trust the report or verifier summaries. Independently trace at least 2–3 key
observations from raw source authorities:

1. Follow each law's authority to its primary source (README, rustdoc, RFC/protocol spec,
   existing tests, and **formal verification models** such as TLA+, Lean 4, or Kani).
   Read neighboring promises there — summaries often omit obligations or formal proofs.
   When a formal model exists, verify its freshness with `./scripts/check_formal_freshness.py`
   so neither a stale superseded model causes a false Defect nor an impl-drifted model's
   valid invariant is silently ignored (`VER-001`).
2. From the contract alone (without reading production implementation details), predict
   exact promised observations for a concrete legal history.
3. Trace what the verifier actually executes for that history:
   - the model's rule (`mod model`) — confirm it never reads SUT outputs
   - the `proptest` generator grammar that reaches it
   - the production entry point called by the driver (including wrapper methods!)
   - what observations the driver extracts at each checkpoint
   - what assertions run at each checkpoint

Every claimed model output MUST reach an assertion at its promised checkpoint. A final
summary (e.g. byte length without byte content, or frame 0 without frames `1..N`) hides
wrong intermediate observations.

## 2. Check for Shortcuts & Calibrate Severity

Report every genuine blocking shortcut below as a finding (`FAIL`). Follow
`docs/checklist.md` ("Score the stated obligation. Do not score the presence of a heading,
comment template, or helper.") so real enforcement failures are never buried under cosmetic
nitpicks and sound verifiers are never failed over optional hardening.

| Shortcut | What to look for in Rust verification work |
| --- | --- |
| **Law after code / Ghost law** | A law stated in opening `//!` / Adopted Laws with no executable `Op` variant, model state, or check; a law without authority; or prose out of sync with assertions (`VER-001`, `VER-003`). |
| **Law as examples** | A law phrased as a list of cases with no general "For every ..." domain rule or new predicted case. |
| **Skipped design grammar** | >5 interacting laws or a growing stateful model where [./docs/instruments/design-grammar.md](./docs/instruments/design-grammar.md) was not applied. |
| **Production first** | A production fix (or claimed defect closure) without a recorded RED run from the verifier on unchanged code before the fix. |
| **Re-asking an adopted law** | Stopping for approval to strengthen enforcement of an already-adopted law. |
| **Model hacking** | A model branch copied from production output without authority (or ignoring an existing TLA+/Lean 4 proof) just to make tests pass (`VER-001`, `VER-002`). |
| **Unchecked formal-model drift** | Citing a TLA+/Lean 4/Kani model without checking whether it drifted behind `HEAD` (leading to a false Defect on a superseded contract or silently dropping a valid invariant after impl-only changes; `VER-001`). |
| **Model calling SUT (circular check)** | The model reads an output of the system under test (e.g. `sut.parsed_items()`) to compute expected results for another SUT method (`VER-002`). |
| **Unreachable claim** | A claimed regime or branch of an **adopted law** (`L1..Lk`) that the `proptest` grammar can **never** structurally reach (0% reach, e.g. constant timestamp, missing `Op`, range excluding boundary/error arm; `VER-004`, `VER-015`). |
| **Quiet exclusion** | Narrowed `proptest` strategies, unstated `prop_assume!`, or silently excluding a failing (RED) test from mutation runs without disclosing it (`VER-004`, `VER-006`). |
| **Pinned only** | Fixed `Just(...)` lists where the law requires a genuine generator dimension. |
| **Lowered budget** | Low `ProptestConfig::with_cases(N)` shared between an expensive codec test and a cheap pure property (`VER-007`). |
| **Unit test in verifier file** | Hardcoded example `#[test]` with hardcoded expected answers inside `tests/<spot>_verifier.rs` (`VER-016`). |
| **No mutant / False kill** | Defect closure claimed without semantic mutants; comment-only/no-op or non-unique (`count != 1`) mutants; mutation scripts or before/after logs not persisted; relevant historical `fix` commits in owned code not replayed as mutants; skipped mutants contradicting a "100% killed" claim; or running mutants on a RED baseline (`VER-006`). |
| **An exit** | Calling any surviving mutant "equivalent", "unobservable", or "out of scope" and subtracting it from the denominator. Every survivor is a gap until killed, simplified as dead code, or reported as a tooling/operator flaw (`VER-006`). |
| **Defect / Proposal conflation** | Labeling a contract-tightening or unspecified-behavior proposal as a confirmed contract defect without authority (`VER-012`). |

### Blocking (`FAIL`) vs. Non-Blocking (`R<N>-N*` `LOW`) Calibration

- **`[BLOCKING-HIGH]` (`R<N>-Fk`, triggers `Status: FAIL`)** — applies to any violated
  `VER-001`..`VER-016` `MUST`/`SHALL` obligation, including:
  1. Structurally unreachable adopted law (`L1..Lk`), masked live production defect, or undisclosed silent exclusion / `prop_assume!` (`VER-004`, `VER-015`).
  2. Ghost law, missing checkpoint, or coarse/late/masked checkpoint (e.g., byte length without content, frame 0 without `1..N`) violating `VER-003`/`VER-005`.
  3. Circular model reading SUT outputs, or copied non-trivial algorithm (e.g., CRC/parser math) with a named concrete shared semantic fault (`VER-002`, `VER-011`).
  4. Invalid, unpersisted, or fabricated mutation evidence (`count != 1`, no-op/comment mutant, unpersisted mutation scripts/before-after logs, baseline-RED false kill, dismissed survivor, or relevant historical `fix` commit in owned code not replayed; `VER-006`).
  5. Authority or ledger error (Defect/Proposal conflation, misclassified `Case A`/`Case B` formal drift, or fabricated doc/code defect; `VER-001`, `VER-012`).
  6. Shared lowered `ProptestConfig` budget starving cheap pure properties (`VER-007`), dirty target repository (`VER-010`), or hardcoded example `#[test]` inside `tests/<spot>_verifier.rs` (`VER-016`).
- **`LOW` (`R<N>-N*` in Section 6; optional polish that does not fail an otherwise sound verifier)**:
  1. **Formatting / verbosity polish** (per `docs/checklist.md`: "Score the stated obligation. Do not score the presence of a heading, comment template, or helper."): concise wording, non-template headings, omitting exact `file:line` numbers when another valid `VER-001` authority is already cited, or compact summary formatting when persisted `<scratch>` mutation configs/scripts and run logs exist and are valid.
  2. **Textbook standard containers**: using `BTreeMap`/`BTreeSet`/`VecDeque` in a small pure state-machine model with zero SUT reads and no named shared complex-algorithm fault (`VER-011` is a `SHOULD` triggered only by a concrete shared fault, not mere container similarity).
  3. **Scoped `Limits` or out-of-adopted-law hardening**: edge regimes explicitly bounded by `Limits` (e.g., `u32::MAX`/`u64::MAX` saturation under declared bounded offsets/timestamps) or auxiliary helper branches outside adopted laws `L1..Lk`.
  4. **Probabilistic density / budget tuning**: stratifying an already-reachable axis (e.g., `any::<u8>()` flags) or raising an already-separate `with_cases(64)` budget when the branch is structurally reachable and all staged semantic mutants are killed.
- **Root-cause consolidation**: When `Blocking > 0`, group symptoms sharing one root cause or
  law family into crisp findings (typically 2–5 blocking findings: e.g., one per broken law /
  generator family, one for hollow mutation config + missing historical-fix replay), and keep
  optional polish/hardening notes in Section 6 (`R<N>-N*`) rather than escalating them into
  extra `[BLOCKING-HIGH]` entries.

## 3. Look for What Tools Cannot See

`cargo test`, `clippy`, and kill counts miss the deeper flaws below. Audit the entire
verifier suite and report against them (also consult
[./references/rust-review-audit.md](./references/rust-review-audit.md)):

- **Run but not checked (`VER-005`):** Code executes, but the check ignores its effect.
  Name the exact production line and the concrete mutant that would survive.
- **Model copying production (`VER-002`, `VER-011`):** Structurally identical `VecDeque`
  queues, mirrored state structs, or verbatim-copied CRC loops share the same blind spots
  as production. Compare structure, not only outputs.
- **Grammar narrower than law (`VER-004`, `VER-015`):** Check every claim in prose
  against an explicit generator dimension and reachable bound.
- **Late, coarse, or masked checkpoint (`VER-005`):** Checking only length instead of
  bytes, only frame 0 instead of every frame in a batch, missing trailing `finish()`
  checksums, or injecting synthetic stream headers that mask zeroed frame fields.
- **Limit hiding in-scope work (`VER-001`):** Check that each `Limit` excludes only what
  its authority/reason covers.
- **Dismissed survivor (`VER-006`):** Any "equivalent mutant" dismissal is a blocking
  finding.
- **Unchecked compilation or lint hygiene:** Verify the single
  `cargo test --test <verifier> -- --test-threads=1` run compiles cleanly without dead-code
  warnings or hidden `#[allow(...)]` masking bugs (no separate `--no-run` pass needed).

## 4. Choose Instrument Cards for the Real Uncertainty

Select only the cards in `./docs/instruments/` that match the actual uncertainty — do
not run all six mechanically:

| Uncertainty | Instrument Card |
| --- | --- |
| Challenging enforcement, formulation, suitability, composition, or concepts | [./docs/instruments/challenge-review.md](./docs/instruments/challenge-review.md) |
| Law lacks authority, conflates obligations, or has two rival readings | [./docs/instruments/law-discovery.md](./docs/instruments/law-discovery.md) |
| Two individually valid obligations collide under a concrete condition | [./docs/instruments/tension-scan.md](./docs/instruments/tension-scan.md) |
| Splitting/merging/reorganizing laws (e.g. separating Defect from Proposal) | [./docs/instruments/law-restructuring.md](./docs/instruments/law-restructuring.md) |
| Complex stateful model, simplification, or TLA+/Lean 4 alignment | [./docs/instruments/design-grammar.md](./docs/instruments/design-grammar.md) |
| Suspicious green suite, refactor, or survivor interrogation | [./docs/instruments/mutant-gap-search.md](./docs/instruments/mutant-gap-search.md) |

Ask of every model and grammar:
- **What does each distinction contribute?** (`VER-008`)
- **Did the domain shrink silently?** (`VER-004`)
- **Does the verifier preserve the contract's freedoms (`allowed set`)?** Rejecting a
  valid alternative implementation is a finding.

**Independent blind review:** Whenever possible, dispatch a fresh read-only reviewer that
has not seen the author's preferred verdict. Label any self-review explicitly as a
self-critique.

## 5. Report Format & Handling `审查并更新 path/to/explore-report-<slug>.md`

Derive `<slug>` from the target report filename stem by stripping any leading
`explore-report-`, `review-report-`, `resolve-report-`, or `report-` prefix (and any
trailing `-r<N>`). Write the standalone review report to
`<dir>/review-report-<slug>-r<N>.md` (next to the reviewed report, incrementing `N` per
round) using [./templates/review-report-template.md](./templates/review-report-template.md).

**Preserving the Loss Audit Baseline when "更新" is requested**:
- Never overwrite or edit Sections 1–6 (original claims, tables, or evidence) of the
  target exploration report during a review; `verification-resolve` requires the unedited
  report and standalone review report for its Step 7 Loss Audit.
- When the user explicitly asks to "审查并更新 `<report-path>`", append **only** one row
  to the **Review History Index** table at the end of `<report-path>` linking to
  `<dir>/review-report-<slug>-r<N>.md` with the gate result (`PASS`/`PARTIAL`/`FAIL` and
  `Blocking: <count>`). Leave the target repository strictly read-only.

Begin every review report with explicit gate lines:

```text
Status: PASS | PARTIAL | FAIL
Blocking: <count>
```

For each finding, use a round-scoped ID (`R<N>-F1`, `R<N>-F2`, ...; and `R<N>-N1`, ...
for non-blocking `LOW` notes/footnotes so multiple rounds never collide and
`verification-resolve` can reuse them directly without renumbering), and provide:
0. **Explore Ref** (the exact Explore ID and Law ID challenged: e.g. `V1 / L1`, `P1 / L2`,
   `Verifier-Wide (L1..Lk)`, or `New` if unrecorded in the exploration report)
1. **Claim challenged** (exact file and line in report or verifier)
2. **Authority / checklist ID** (`VER-NNN` + primary source `file:line`, including formal
   models when present)
3. **Smallest legal witness or concrete mutant that escapes**
4. **Evidence status**: `run`, `read from source`, or `proposed experiment`
5. **Smallest general repair** (generator dimension, observation, model redesign, or
   ledger split — never just a pinned example)

On re-review rounds (`R2+`), map every prior `R<N-1>-Fk` together with its `Explore Ref`
to its re-check verdict and evidence.

Rules for findings:
- **Gate & Section 3/6 consistency:** When `Status: PASS` (`Blocking: 0`), write `None (Blocking: 0)` in Section 3 (zero `R<N>-Fk` headings), omit empty Proposed Executable Mutants JSON blocks, keep the report concise around the 2–3 rebuilt observations and checklist/mutation verification, and place optional hardening/bookkeeping notes in Section 6 (`R<N>-N1`, `R<N>-N2`, ... `LOW`) without unnegated blocking language. When `Status: FAIL`, `Blocking: <count>` MUST equal the exact number of `[BLOCKING-HIGH]` `R<N>-Fk` headings in Section 3.
- **Keep Defects, Doc Clarifications, and Proposals strictly separate.** A defect breaks
  an accepted authority; a doc clarification fixes loose prose where code is proved; a
  proposal changes or completes a contract and must state rationale and cost.
- **Compile errors, skips, timeouts, and baseline-RED failures are NOT mutant kills.**
- **Do not invent findings** or silently rewrite laws to look decisive. Report both
  supported findings and remaining uncertainty honestly.

To triage, verify, and close the findings returned by this review, switch to the reviewed
party workflow (`verification-resolve`).
