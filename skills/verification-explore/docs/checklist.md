# Rust Reference-Verifier Checklist

Version 1 (Rust adaptation). Cite requirements as `VER-NNN (checklist v1)`.

This is the complete list of requirements for a Rust reference-model verifier built with
`proptest` and mutation gap checks. `verification-review` reads it in full before judging
anything. `verification-explore` cites it by ID. Other guides explain techniques; they do
not add requirements unless they cite an ID here.

## How to read a requirement

`MUST` / `SHALL` is required when its trigger applies. `SHOULD` is expected unless a review accepts
an explicit, technically grounded reason to do otherwise. `MAY` is optional.

Only these uppercase words inside a requirement block create a requirement.

An **important generated property** is a `proptest!` verifier property that protects a
reusable law, claims coverage beyond named examples, or demonstrates a bug-class repair.
A fixed regression or bounded enumeration is not one merely because it loops over data.

Score the stated obligation. Do not score the presence of a heading, comment template, or
helper.

## There are no exits

No requirement here can be met by declaring something out of reach.

- **There are no equivalent mutants.** A surviving mutant shows a missing history, missing
  observation, missing/loose law, dead/redundant code, or a flawed mutant operator. Never
  dismiss a survivor as "equivalent" or subtract it from the denominator.
- **No unobservable effect.** An effect that no check observes means the driver does not
  record it. Record it at its checkpoint, or remove the dead code that causes it.
- **No quiet exclusions.** A test already failing (RED) on the baseline cannot judge
  mutants; isolate and disclose failing laws explicitly so they never cause false kills.
- **Invalid mutant reporting.** If a mutation tool generates an impossible mutant that no
  verifier could detect, record its exact edit and evidence as a tooling defect — never
  count it as a closed gap.

---

### VER-001: Contract authority and limits

- **Trigger:** A verifier computes or constrains an expected product result.
- **Obligation:** The verifier MUST identify the promised law, its **authority**, and the
  **limits** of the claimed result.
- **Rust practice:** State `Owns`, `Adopted Laws` (each citing `file:line`, spec section,
  formal model such as TLA+/Lean 4/Kani, or developer decision with date), and `Limits` in
  the opening module doc-comment (`//!`).
- **Acceptance evidence:** A reviewer can trace every expected result to an approved
  authority without consulting production output. Production output is evidence; it is
  never authority.
- **Formal models first + Freshness check:** `verification-loop` does NOT require the
  repository to contain pre-existing `proptest`, TLA+, Lean 4, or Kani models. However,
  when TLA+, Lean 4, or Kani models exist for the owned module, check them before claiming
  a doc/code mismatch — AND verify whether each model is synchronized with current `HEAD`
  using `scripts/check_formal_freshness.py` (or `git log <sync_sha>..HEAD -- <sources>`
  against the model header's `Source read at <commit>`):
  - **Fresh** (no source commits since sync): cite as current primary authority.
  - **Drifted — Case A (implementation-only commits, no contract change evidence)**: the
    formal property/invariant still holds as authority; a real probe violating it is a
    Defect candidate (also record a `resync-stale-model` handoff).
  - **Drifted — Case B (commit/doc/test explicitly changed the contract)**: downgrade the
    old model to `Stale Formal Model (superseded by <sha>)`, follow the latest authority,
    and record a `resync-stale-model` handoff.
  - **Drifted — Case C (ambiguous history)**: keep as an `Open Design Question` presenting
    both the old model's prediction and current code behavior for developer decision.

### VER-002: Independent judgment

- **Trigger:** A verifier compares production with an expected result.
- **Obligation:** The expected result MUST be derived independently of the production
  semantic machinery that it judges.
- **Author:** The model reads only the generated `plan` (inputs/actions) — **never**
  production outputs or production helper methods (e.g. never feed `sut.parsed_items()`
  into the model for `sut.supports_item()`).
- **Acceptance evidence:** The model uses a structurally simpler or differently formulated
  representation (e.g. 128-bit exact arithmetic, abstract sample-to-byte map instead of
  copying production `VecDeque`, event-history evaluator instead of mirroring state structs,
  or standard test vectors for CRC/hash routines).
- **Not required:** Independence of the driver. The driver calls the real public Rust API.

### VER-003: Distinguishable verifier responsibilities

- **Trigger:** Any verifier file (`tests/<spot>_verifier.rs`).
- **Obligation:** The verifier MUST be a literate program with clearly separated parts:
  - Opening module prose (`//!`) MUST state the laws, authorities, and limits before code.
  - Prose beside `mod model` MUST explain why the independent rule predicts the contract.
  - Generators (`histories`), `driver`, and `check` MUST remain clearly distinguishable.
  - Any edit to executable laws MUST update opening prose in the same change.
- **Does not satisfy:** Ghost laws documented in prose without executable checks, or
  explanations that exist only in chat or PR text.

### VER-004: Generated-history grammar controls

- **Trigger:** A generated `proptest!` property claims coverage of a legal history or input
  grammar.
- **Obligation:** The verifier MUST account for **reconstruction**, **ablation**,
  **range**, and **exclusion** for that grammar:
  - **Reconstruction:** every known valid witness within scope can be generated.
  - **Ablation:** each generator axis has a stated semantic contribution.
  - **Range:** bounded domains and edge values are explicit (all protocol code tables,
    multi-byte encoding thresholds, `None`/`Some`, exact saturation points, large offsets).
  - **Exclusion:** nearby invalid inputs/histories are named and handled explicitly.
- **Contract changes:** Narrowing a generator, `prop_assume!`, or filter removes histories
  from the claim. It is a contract change and MUST state what it excludes and why.

### VER-005: Production path and observation

- **Trigger:** Any verifier used as product evidence.
- **Obligation:** The driver MUST exercise the named public entry point and MUST record
  and compare every promised public observation at every promised **checkpoint** — not
  only at the end of a history and not only via coarse summaries (such as byte length
  without byte content, or only the first frame of a multi-frame batch).
- **No masking artifacts:** When decoding or inspecting outputs, do not inject fallback
  or synthetic container/stream headers that mask missing or zeroed fields in the emitted
  frames.
- **Information sufficiency:** A green check at a later checkpoint MUST NOT be cited as
  proof of an observation owed at an earlier checkpoint.

### VER-006: Checker calibration and mutant outcomes

- **Trigger:** An important generated property, or a claimed verifier repair.
- **Obligation:** The evidence MUST name at least one plausible wrong answer or semantic
  mutant and show that the relevant law rejects it at the intended checkpoint.
- **Mutant outcome classification:** Every executed production mutant MUST be classified
  as one of:
  1. `assertion failure` (true kill at the intended law/checkpoint)
  2. `compile/syntax error` (NOT a kill — fix the mutant edit)
  3. `timeout` (NOT a kill)
  4. `setup/baseline failure` (NOT a kill — false kill risk if baseline is RED)
  5. `runtime panic outside intended comparison` (record separately)
  6. `unreached/skipped` (NOT a kill — fix match context or reach)
  7. `survival` (a **gap** — see *There are no exits*)
- **Persistence:** Mutation scripts and before/after logs MUST be persisted inside
  `<scratch>` so every claimed kill count is directly reproducible.
- **Historical fix replay:** When `git log` shows past `fix` commits in owned code,
  the mutation suite SHALL replay each relevant fix as a mutant (tagging the commit's
  short SHA in the mutant ID) to prove the verifier rejects that historical regression.

### VER-007: Fixed and random campaigns with direct replay

- **Trigger:** An important generated property.
- **Obligation:** Each `proptest!` property MUST be replayable from its failing seed or
  minimal shrunk input (`proptest-regressions` saved inside `<scratch>`, never polluting
  the read-only target repository).
- **Budget separation:** Expensive properties (e.g. heavy codec calls) and cheap pure
  properties MUST use separate `ProptestConfig::with_cases(...)` blocks so cheap laws are
  never starved by a low shared budget.

### VER-008: Stateful-model minimality

- **Trigger:** A change introduces, removes, combines, or splits state in a stateful model.
- **Obligation:** Explain whether a legal continuation (one or more actions) can
  distinguish states treated as equal, by a later observation or by which actions are
  legal. Retain state only with a distinguishing history; remove unused state.

### VER-009: Vocabulary mapping

- **Trigger:** A model combines or splits production concepts, or introduces a model-only
  term.
- **Obligation:** Map differing concepts explicitly in prose. Use the crate's own terms
  for domain concepts and [glossary.md](./glossary.md) terms for verification concepts.
  Aligned names never justify copied logic.

### VER-010: Failure fidelity and cleanup

- **Trigger:** Shrinking, panic catching, or temporary-copy mutation scripts run.
- **Obligation:** Shrinking MUST preserve the violated law and checkpoint (use explicit
  format arguments in `prop_assert_eq!` naming the law, inputs, expected, and observed).
  Temporary-copy mutation scripts MUST restore `<scratch>/Cargo.toml` and copied source
  files in `try ... finally` blocks, and target repository `git status --porcelain` MUST
  remain clean.

### VER-011: Independent second formulation

- **Trigger:** A reviewer names a plausible semantic fault that production and the model
  could share, and a meaningfully different formulation could distinguish it.
- **Obligation:** The verifier SHOULD add that formulation (e.g. comparing custom CRC
  against standard check vectors, or validating stream frames via an independent parser
  and decoder), or state the risk explicitly in `Limits`.

### VER-012: Review evidence and bug-class closure

- **Trigger:** A change claims a verifier is new, repaired, or audited against this
  checklist.
- **Obligation:** Record the outcome of every applicable requirement (`VER-001`..`VER-016`)
  and name non-applicable ones with trigger-based reasons.
- **Bug-class closure:** Claiming closure of a bug class requires naming:
  `contract × history × production path × observation boundary`, the original and nearby
  distinguishing witnesses, RED before fix, GREEN after fix, and mutant kill evidence.
  Separate **Defects** (breaking an accepted contract) from **Proposals** (changing or
  completing a contract).

### VER-013: Distinguishing witness for a reusable boundary law

- **Trigger:** A verifier claims to protect a reusable conditional, threshold, or range
  law beyond named examples.
- **Obligation:** Provide a legal witness reaching the law's premise and a nearby
  in-domain witness that distinguishes the law from a plausible wrong threshold (e.g.
  `65_535` vs `65_536`, `u64::MAX / 3` exact saturation, `0x7f` vs `0x80` UTF-8 boundary).
  If unavailable, restrict the claim to tested cases in `Limits`.

### VER-014: Controlled-premise handoff

- **Trigger:** A mock/controlled peer, synthetic clock, or test double supplies a premise
  cited as evidence for real-peer or hardware behavior.
- **Obligation:** Identify the controlled premise and either point to a real-provider
  witness supplying the same premise or record the cross-boundary assumption as unresolved
  in `Limits`.

### VER-015: Declared reach

- **Trigger:** A verifier adds or changes an important generated property, its histories,
  or its driver.
- **Obligation:** Declare the key states/regimes the laws depend on (e.g. multi-frame
  batching, post-error continuation, multi-byte UTF-8 frame numbers, budget eviction,
  saturation) and verify reach — either via constructed histories that force entry into
  each required state or measured reach counters asserted in the campaign. A state never
  entered by the generator (e.g. `next_frame >= 0x80` when max ops yields 14 frames) is a
  reach defect.
- **Non-vacuity:** Conditional assertions (`if cond { prop_assert_eq!(...) }`) and
  filtered properties (`prop_assume!`) MUST demonstrate that their premise is satisfied
  on non-empty inputs; a green check that skips its assertion vacuously is not coverage.

### VER-016: Law-only verifier files

- **Trigger:** Any `tests/<spot>_verifier.rs` file.
- **Obligation:** The file MUST NOT contain ordinary example-based unit tests with
  hardcoded expected answers. Fixed regressions and constructed edge histories MUST run
  through the **same model, driver, and check** as the generated campaign (or test a
  parameterized property, such as parameterized panic bounds), without duplicating
  hardcoded answers.
