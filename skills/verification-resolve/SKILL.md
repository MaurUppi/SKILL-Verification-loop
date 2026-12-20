---
name: verification-resolve
description: >-
  Act as the reviewed party (triage, remediation, and closure) when findings arrive from
  verification-review for Rust reference-model verifiers or owned code. Build a lossless
  append-only disposition ledger, verify every claim with evidence, expand single reported
  bugs into bug families, close enforcement gaps with RED/GREEN/mutant proofs, and surface
  law changes for developer sign-off. Automatically activate when asked to resolve, fix,
  or triage verification review findings — as well as on explicit user invocation.
---

# Verification Resolve (Review Disposition & Bug-Class Closure)

Act as the **reviewed party** when findings arrive from `verification-review`. Use a
review to close the **entire class of bug** it reveals, not merely the single reported
case. A complete ledger or a standalone reproduction is only diagnosis; closure requires
a reference verifier that rejects the original failure and its neighbors.

**Lazy loading & anti-truncation:** Do not read optional supporting files upfront, and **never read `scripts/*.py` source files** or run `--help`/`--init-example` (exact CLI usage and `gap_check` JSON schema are below). Read one supporting file per `Read` / `read_file` call — never concatenate multiple docs or reports in one shell `cat` command (Antigravity truncates shell stdout above ~8–10 KB; Claude Code truncates tool results above ~29 KB). Read long review/exploration reports by section/line range so Step 7 Loss Audit never misses tail `LOW` notes. Load supporting files only when needed:
- Step 1 & Step 8 (Ledger & Final Report): [./templates/resolve-report-template.md](./templates/resolve-report-template.md)
- Only when checking `VER-NNN` obligations or glossary terms: [./docs/checklist.md](./docs/checklist.md) and [./docs/glossary.md](./docs/glossary.md)
- Anti-Weakening Guard (invoke via CLI once before editing any verifier and once after the final verifier edit — do not re-run `compare` or re-read `Cargo.toml` if the verifier did not change after `gap_check`, and do not read the script source): [./scripts/verifier_baseline.py](./scripts/verifier_baseline.py)
  ```bash
  python3 <skill-dir>/scripts/verifier_baseline.py record <scratch>/baseline.json <verifier.rs> [external_model.rs ...]
  python3 <skill-dir>/scripts/verifier_baseline.py compare <scratch>/baseline.json
  ```
- Step 5 Mutation closure runner (invoke via CLI in place on the existing working harness — do not copy the harness to a second directory or read the script source): [./scripts/run_rust_gap_check.py](./scripts/run_rust_gap_check.py)
  ```bash
  python3 <skill-dir>/scripts/run_rust_gap_check.py --config <scratch>/gap_check_<spot>.json --json-out <scratch>/gap_check_run_r1.json 2>&1 | tee <scratch>/gap_check_run_r1.log
  ```
  Minimal JSON keys: `harness_root` (existing working harness dir), optional `workspace_root` (for multi-crate workspaces only), `repo_crate` (abs path to target crate), `copy_dir` (`"crate-copy"`), `cargo_toml` (`"Cargo.toml"`), `target_dir` (`CARGO_TARGET_DIR`), `test_bin` (`"<spot>_verifier"`), `test_filters` (`[]`), `expected_tests` (`[]`), `allow_uncovered` (`false`), `crate_unit_tests` (`[...]`), `regression_files` (`["tests/<spot>_verifier.proptest-regressions"]`), `checkpoint_regex` (`"([A-Z]+[0-9]+[a-z]?\\[[^\\]]+\\])"`), `timeout_sec` (`60`), `baseline_timeout_sec` (`120`), `patches` (`[{"label","file","find","replace"}]`), `mutants` (`[{"id","file","find","replace","intent"}]`).

Maintain read-only discipline on the target repository unless the developer explicitly
approves modifying it (otherwise execute RED/GREEN/mutant closure on
`<scratch>/<crate>-copy`).

## Input Resolution & Default Output Report

- Derive `<slug>` from the input report filename stem by stripping any leading
  `explore-report-`, `review-report-`, `resolve-report-`, or `report-` prefix (and any
  trailing `-r<N>`).
- If invoked as `/verification-resolve 解决 path/to/explore-report-<slug>.md` (or with any
  exploration report path):
  - Locate the latest review report linked in its **Review History Index** (or sibling
    `review-report-<slug>-r*.md` / `review-*.md`). If no review report exists yet, inform
    the user and recommend running `verification-review` first.
  - If the input path is already a review report, use it directly as the raw review input.
- Write **exactly one** combined ledger and resolution report: use the exact filename
  requested by the user/task when specified (e.g. `resolve-report-<slug>.md`), otherwise
  default to `<dir>/resolve-report-<slug>-r<N>.md` (never write duplicate copies under
  both names), following
  [./templates/resolve-report-template.md](./templates/resolve-report-template.md).

## 1. Track a Lossless Append-Only Ledger First

Before testing or editing anything, list every raw item from the review verbatim (for large
reviews >15 items or multi-session runs, write the initial skeleton to the report file
immediately; for compact reviews <=15 items, hold the verbatim item map and write the
completed report once in Step 8 after Step 7 Loss Audit — do not commit it unless asked):

- **Reuse the raw review's round-scoped IDs verbatim** (`R<N>-F1..Fk` for findings,
  `R<N>-N1..Nm` for `LOW` notes/footnotes) as the primary Ledger ID — **do not invent a
  parallel third numbering sequence (`R01`, `R02`, ...)**. If a raw review left footnotes or
  testing ideas unnumbered, assign `R<N>-N1..` in source order referencing their exact
  section/line. For brand-new sibling bugs discovered during Step 4 neighbor search,
  append `R<N>-S1..` with `Spawned By: R<N>-Fk`.
- **Carry `Explore Ref` forward on every row** (`V1 / L1`, `P1 / L2`, etc., plus any
  newly spawned Explore ID such as `spawns C1`) so Explore ↔ Review ↔ Resolve remain
  bidirectionally traceable.
- Preserve the reviewer's original claim and proposed repair verbatim. Do not merge
  overlapping items; cross-reference them instead.
- Record file, line, severity, and the pinned commit SHA (`git -C <repo> rev-parse HEAD`).

Keep three judgments strictly separate for every item:
1. **Truth**: Is the claim true on the reviewed commit?
2. **Action**: Fix now, already fixed, ask developer for a decision, or no action?
3. **Lasting value**: A new generator dimension, a law, a doc clarification, dead-code
   cleanup, or a follow-up investigation?

Use **only** these seven dispositions (there is **no `skip`**):
- `fixed-now` — both the minimal repair (verified via persisted `gap_check` `patches` on
  `<scratch>/<crate>-copy` when the target repository is read-only, or applied directly to
  the repository when write-authorized) AND expanded verifier coverage (RED on unchanged
  production → GREEN on patched copy → 100% mutant kills) are complete; note in Action
  Taken when repository merge awaits developer approval
- `confirmed-open` — confirmed in-scope issue whose repair or RED → GREEN → mutant closure
  was **not** completed in this round (remains open until fixed or explicitly deferred by
  developer)
- `stale` — superseded by a newer commit (record any surviving test/design idea)
- `refuted` — disproved by an executed probe reaching the exact path and preconditions
- `accepted-design` — reviewer alleged *existing* behavior is a bug, but that behavior is
  already required by an adopted law, formal proof (TLA+/Lean 4/Kani), or explicit
  recorded decision, with no open contract-change proposal
- `design-decision` — reviewer raises an open contract/law-change proposal (including `P*`
  proposals or any item asking to decide between rival contract semantics, even when
  current behavior is documented); state the exact question, rival readings, and cost, and
  leave the contract unchanged pending developer sign-off
- `duplicate` — linked to another ledger ID, preserving any unique details

Deferral is rare and requires explicit developer consent, recording: open work, why it
cannot be done now, remaining risk, owner, and resume condition.

## 2. Sort Confirmed Findings: Enforcement Gap vs. Law Change

For each confirmed behavioral finding, classify its kind:

- **Enforcement gap — fix directly, do not stop to ask.** The adopted law is right, but
  the verifier failed to enforce it or production broke it:
  - circular check (`model` reading SUT output) or isomorphic copy-paste model
  - missing generator dimension (`VER-004`), unreached regime (`VER-015`), or pinned-only
    inputs
  - coarse/late/masked checkpoint (`VER-005`: length without bytes, frame 0 only,
    synthetic header masking)
  - ghost law without executable checks (`VER-003`) or hardcoded unit tests (`VER-016`)
  - invalid/skipped mutant scripts, false kills on RED baseline, or "equivalent mutant"
    exits (`VER-006`)
  - production defect breaking an adopted law
- **Law change — present and wait for developer approval.** The finding questions what
  the contract promises: a new law, tightening or narrowing a law, a new checkpoint,
  splitting a Proposal out of a Defect, or resolving a conflict between authorities.
  Present the candidate law, its rival, authorities (including formal models), caller
  impact, and your recommendation.

A single finding may contain both: fix the enforcement gap immediately and present the
law question separately.

## 3. Plan Verifier Changes Holistically Before Editing

Review all findings together before editing individual tests — separate findings often
share one missing history dimension, model abstraction, or observation:

1. Group findings by shared state, boundary, generator axis, or checkpoint.
2. Name the exact verifier change that would have caught each finding and why the prior
   verifier missed it.
3. Choose the smallest general set of verifier changes that catches every finding and its
   neighbors (prefer one generator axis or independent model redesign over per-finding
   pinned cases).
4. Apply the verifier changes **first** and run on **unchanged** production. Record which
   findings reproduce as RED, which miss, and any newly discovered counterexamples. A miss
   means the plan has a gap — revise the plan before touching production/copy.
5. Only then apply production fixes (on `<scratch>/<crate>-copy` in read-only mode, or on
   the repository if authorized) with the expanded verifier giving simultaneous feedback.

## 4. Turn Each Confirmed Bug into a Bug Family

A reviewer's witness is one concrete input; the verifier must catch the entire family:

- **Write the causal condition** as one sentence over histories (e.g. "For every
  `supported_formats` entry containing at least one valid and one malformed channel token,
  `parse_supported_formats` must skip the entire entry"). Write a second distinct witness
  predicted by that sentence and run it.
- **Generalize the grammar**: add a `proptest` generator dimension or constructed history
  varying incidental details while preserving the causal condition. Keep the reviewer's
  original witness as a regression running through the same model/driver/check (`VER-016`).
- **Search the neighbors**: run the expanded verifier and log any sibling failures as new
  ledger items.
- **Keep a nearby passing witness**: ensure valid adjacent histories still pass so the
  repair does not over-reject legal behavior.

## 5. Evidence Standards

Never accept or refute a behavioral claim from reading code alone:

| Claim type | Required evidence |
| --- | --- |
| Wrong production behavior | Failing verifier history (RED) or focused probe on the same path |
| Check passes when it should fail | Concrete semantic mutant or corrupted trace accepted by the old check and rejected by the new check |
| Missing generator coverage | Reach counter or sample proving the regime was unreachable before and reached after |
| Formal-authority / doc mismatch | Direct citation to TLA+/Lean 4/Kani theorems and differential test vectors + exact rustdoc lines |
| Mutation hygiene / false kill | Persisted `<scratch>/gap_check_<spot>.json` executed via [./scripts/run_rust_gap_check.py](./scripts/run_rust_gap_check.py) with verified GREEN baseline, `--test-threads=1`, `.proptest-regressions` restore, and `count == 1` per mutant |

Mark a claim `refuted` **only** when an executed check reaches the exact code path and
preconditions and disproves it. When a passing `proptest!` in `tests/<spot>_verifier.rs`
already executes that exact path and preconditions, cite its executed run directly — do
not create a separate throwaway `probe_*` Cargo package.

For every confirmed code defect:
1. **RED**: expanded verifier fails on unchanged production.
2. **Fix**: smallest change enforcing the law across the whole family (on temporary copy
   when repo is read-only).
3. **GREEN**: expanded verifier, neighbors, and crate unit tests all pass.
4. **Mutant**: original defect (or semantic mutant) is killed by the intended assertion.
5. **Gap check**: run persisted mutation check on owned code and close every survivor
   (`VER-006`, zero equivalent-mutant exits).

Mark an item `fixed-now` **only** when both the repair and expanded verifier coverage are
complete.

## 6. Account for Every Touched Law

For each law touched by the review, verify:
- Fully represented in an independent model (`VER-002`) and reachable histories (`VER-015`)
- Checked at every promised checkpoint (`VER-005`)
- Calibrated by a concrete mutant killed at the intended assertion (`VER-006`)
- Neighboring laws remain green and unaffected

If the target commit moves mid-resolution, mark prior evidence `stale` and rerun affected
items on the new commit.

## 7. Loss Audit (Mandatory Before Final Report)

Return to the **raw review** (not a summary) and verify:
1. Every raw item (`R<N>-F1..Fk`, `R<N>-N1..Nm`, including footnotes and non-blocking
   notes) appears in `<dir>/resolve-report-<slug>-r<N>.md` under its exact verbatim review
   ID with `Explore Ref` preserved (1:1 ID parity, zero silent renumbering).
2. Every item's disposition matches the actual diff and test outputs.
3. Exact accounting holds:
   `raw_items == fixed-now + confirmed-open + stale + refuted + accepted-design + design-decision + duplicate (+ agreed_deferrals)`
4. `git -C <repo> status --porcelain` matches the authorized write mode (empty if
   read-only).

## 8. Final Resolution Report (Default Output)

Write the single completed report to the user/task-specified report filename (or default
`<dir>/resolve-report-<slug>-r<N>.md`) using
[./templates/resolve-report-template.md](./templates/resolve-report-template.md) — keep
each ledger row and section crisp and evidence-dense without repeating prose across
sections. Lead with any **law changes requiring developer decisions**, then report:
- **Laws**: for each touched law, what the verifier now proves, decisive witnesses
  (RED, neighbor, mutant), why the previous verifier missed it, and any remaining limits.
- **Ledger summary**: every `R<N>-F*` / `R<N>-N*` (and any spawned `R<N>-S*`) item with
  its `Explore Ref`, disposition, action taken, and lasting value.
- **Reviewer calibration**: accuracy, depth, signal-to-noise, and false-positive rate of
  the review, with concrete evidence.
- **Verification log**: separate RED results, mutant kill results, and post-repair GREEN
  results with exact commands and persisted config/log paths.
- **Loss audit**: exact counts by disposition and any remaining open coverage gaps.
- **Readiness verdict** (when asked whether work is ready to merge): `ready` (all confirmed
  items closed via `fixed-now`/`refuted`/`accepted-design`/`stale`/`duplicate` — including
  verified `<scratch>/<crate>-copy` patch closure in read-only mode — with zero
  `confirmed-open` and zero open `design-decision` items), `not ready` (any
  `confirmed-open` defect or open `design-decision` blocks readiness), `readiness unproven`
  (missing decisive witness), or `not assessed`.

When the developer subsequently approves and merges fixes into the target repository,
append the merge outcomes to **Section 8 (Implementation & Merge Record)** — and, if
downstream formal verification (TLA+, Lean 4, or Kani) is desired, optionally populate
**Section 9 (Formal Verification Handoff)** of `explore-report-<slug>.md` (keeping
Sections 1–7 untouched). Section 9 is self-describing and entirely optional: if the user
does not run formal verification afterward, leaving it empty has zero impact.
