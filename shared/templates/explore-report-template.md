# Reference-Verifier Exploration Report: `<target-api-or-module>`

- **Date**: `<YYYY-MM-DD>` (`R<N>`)
- **Target Repository**: `<abs-path-to-repo>`
- **Pinned Commit SHA**: `<full-git-sha>`
- **Owned Public API / Spot**: `<crate::path::TypeOrFn>`
- **Repository Write Mode**: Read-only (`git -C <repo> status --porcelain` empty; all probes, verifiers, patched copies, mutation configs, and logs stored in `<scratch>`)
- **Governing Rules**: `verification-explore/SKILL.md`, `./docs/checklist.md` (`VER-001`..`VER-016`), `./docs/glossary.md`, and project `AGENTS.md` (if present)

> **For implementing agents:** If you are implementing or merging approved items from this report into the target repository, you MUST update **Section 8 (Implementation & Merge Record)** right after committing your changes (keeping Sections 1–7 untouched) — and update **Section 9 (`Handoff Readiness`)** to `READY` if any listed `new-model` targets were merged — before reporting completion.

---

## 1. Authority & Reference Implementation Cross-Check Summary

Summarize primary authorities consulted before classifying any finding (rustdoc, README, protocol spec / RFC, existing tests, formal models in TLA+/Lean 4/Kani, and original reference implementation evidence when applicable):

1. **<Topic / Behavior 1>**: `<primary source file:line or spec section>` — `<concise observed fact vs. contract obligation>`.
2. **<Topic / Behavior 2>**: `<primary source file:line or spec section>` — `<concise observed fact vs. contract obligation>`.

---

## 2. Split Findings Ledger (`VER-012`: Defects vs. Proposals Strictly Separate)

### Table A — Defects & Doc Clarifications (Breaks an Accepted Authority)

| ID | Law Ref | Module / Symbol | Kind | Authority (`file:line` / Spec / Formal Model) | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (Unchanged Code) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **V1** | `L1` | `<module> (<symbol>)` | `Defect` / `Doc Clarification` | `<exact authority citations; keep non-authority background notes separate>` | Contract: `<Law ID>`; History: `<input domain & boundary axes>`; Path: `<public API entry points>`; Observation: `<exact checked outputs/checkpoints>` | `<minimal input -> observed vs. expected>` | `—` *(or `R1-F1`, `fixed-now`)* | `<Patched copy GREEN + M01..Mk killed / Open / Merged>` |

### Table B — Contract Proposals & Cleanup Notes (Tightens or Defines Unspecified Behavior)

| ID | Law Ref | Module / Symbol | Kind | Engineering Rationale & Compatibility Cost | Bug-Class Closure 4-Tuple (`contract × history × path × observation`) | Minimal RED Witness (If Approved) | Review / Resolution Refs | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **P1** | `L2` | `<module> (<symbol>)` | `Proposal` | Rationale: `<why>`; Cost: `<compatibility / caller impact>` | Contract: `<Law ID>`; History: `<domain>`; Path: `<entry points>`; Observation: `<checkpoints>` | `<minimal witness or "Pending developer decision">` | `—` *(or `R1-F2`, `R2-N1`)* | `<Approved (patched copy verified) / Pending decision>` |
| **C1** | `L2` | `<module:line>` | `Cleanup Note` | `<redundant attribute / dead code proven by mutation check>` | — | — | `Spawned By: R1-F2` | `<Recorded>` |

---

## 3. Adopted Laws, Open Design Questions & Explicit `Limits`

- **Adopted Laws**:
  - `L1` (`<name>`): For every `<domain>`, `<promise>` (Authority: `<citation>`).
  - `L2` (`<name>`): For every `<domain>`, `<promise>` (Authority: `<citation>`).
- **Open Design Questions** (kept outside laws until settled):
  - `Q1`: `<rival readings, caller impact, recommended choice>` (or `None`).
- **Explicit `Limits`**:
  - `<exact excluded domain/regime and verified reason>`.

---

## 4. `VER-004` Generator Ablation & Explicit Exclusions

- **`L1` Generator Axes**: `<each dimension and what defect class disappears if removed>`.
- **`L2` Generator Axes**: `<each dimension and what defect class disappears if removed>`.
- **Explicit Exclusions**: `<any narrowed domain with empirical probe justification and link to Limits>`.

---

## 5. `VER-001`..`VER-016` Checklist Accounting (`VER-012`)

| ID | Verdict | Verification Basis |
| --- | --- | --- |
| **VER-001** | `PASS` / `N/A` | `<authority citations, Owns, Limits>` |
| **VER-002** | `PASS` / `N/A` | `<independent model representation; zero SUT reads>` |
| **VER-003** | `PASS` / `N/A` | `<prose matches executable laws; zero ghost laws>` |
| **VER-004** | `PASS` / `N/A` | `<generator coverage, ablation, explicit exclusions>` |
| **VER-005** | `PASS` / `N/A` | `<every promised observation checked at every checkpoint>` |
| **VER-006** | `PASS` / `N/A` | `<killed=K/N, gaps=0, non_kills=0; strict classification & regression guard>` |
| **VER-007** | `PASS` / `N/A` | `<separate proptest case budgets; regression seed location>` |
| **VER-008** | `PASS` / `N/A` | `<stateful model distinction check or N/A reason>` |
| **VER-009** | `PASS` / `N/A` | `<glossary & crate terminology alignment>` |
| **VER-010** | `PASS` / `N/A` | `<diagnostic checkpoint tags + cleanup in finally>` |
| **VER-011** | `PASS` / `N/A` | `<independent second view / non-isomorphic check>` |
| **VER-012** | `PASS` / `N/A` | `<Table A/B split, 4-tuple closure, checklist table present>` |
| **VER-013** | `PASS` / `N/A` | `<two-sided boundary witnesses for every threshold>` |
| **VER-014** | `PASS` / `N/A` | `<no mock cited as live hardware/peer evidence, or N/A>` |
| **VER-015** | `PASS` / `N/A` | `<declared regimes forced by constructed reach witnesses>` |
| **VER-016** | `PASS` / `N/A` | `<zero hardcoded unit tests in verifier file; shared model path>` |

---

## 6. Reproducible Artifacts & Evidence Inventory

- **Probes**: `<scratch>/src/bin/probe_<spot>.rs`
- **Reference-Model Verifier**: `<scratch>/tests/<spot>_verifier.rs`
- **RED Run Log (Unchanged Repo)**: `<scratch>/red_run_r<N>.log`
- **Mutation Config**: `<scratch>/gap_check_<spot>.json` (executed via `./scripts/run_rust_gap_check.py --config <scratch>/gap_check_<spot>.json`)
- **GREEN & Mutation Gap-Check Log**: `<scratch>/gap_check_run_r<N>.log`
- **Repository Cleanliness Check**: `git -C <repo> status --porcelain` -> `<empty / authorized paths only>`

---

## 7. Review History Index (Append-Only)

> `verification-review` keeps Sections 1–6 read-only to preserve the baseline for `verification-resolve`'s Step 7 Loss Audit. When invoked with "审查并更新", `verification-review` appends only one row below linking to its standalone review report.

| Round | Date | Review Report | Gate Result | Review IDs & Explore Refs | Resolution Ledger & Dispositions |
| --- | --- | --- | --- | --- | --- |
| — | — | *(no reviews recorded yet)* | — | — | — |

---

## 8. Implementation & Merge Record (Append-Only)

> **Mandatory action for implementing agents after merging:** Keep this section untouched while the repository is still read-only (leaving it empty preserves pre-merge state and `verification-resolve`'s Step 7 Loss Audit). Once approved fixes or tests are implemented and committed into the target repository, the implementing agent MUST update this section (without editing Sections 1–7) before reporting completion: fill `Post-Merge Commit SHA`, `Local Verification After Merge`, and every Explore ID's final `Disposition in Repo`, `Commit SHA(s)`, and updated `file:line`. If any `new-model` row in Section 9 was merged, also update Section 9's `Handoff Readiness` to `READY` and record its fix commit SHA there.

- **Target Repository**: `<abs-path-to-repo>`
- **Target Crate**: `<crate-name>`
- **Pre-Merge Commit SHA**: `<pinned-explore-sha>`
- **Post-Merge Commit SHA**: `<merged-full-sha>`
- **Local Verification After Merge**: `<cargo test --locked ... -> PASS>`

| Explore ID | Law Ref | Disposition in Repo (`merged` / `merged-with-changes` / `no-code-change-adopted` / `deferred` / `rejected`) | Commit SHA(s) | Modified Source (`file:line`) | Notes / Deviations from Scratch Patch |
| --- | --- | --- | --- | --- | --- |
| — | — | *(not yet merged into target repository)* | — | — | — |

---

## 9. Formal Verification Handoff (Optional, Append-Only)

> **Optional section.** If no downstream formal verification (TLA+, Lean 4, or Kani) is planned, leave this section empty or ignore it — `verification-loop` completes cleanly without it.
>
> **Instructions for a downstream session performing formal verification from this report:**
> 1. **Gate check (recommended script, zero external dependency):** If available, run
>    `python3 <verification-loop-skill-dir>/scripts/prepare_formal_handoff.py <abs-path-to-this-report>`
>    to verify gates and emit a structured target table + verified mutation candidates.
>    If the script is unavailable in the environment, verify these four gates manually before modeling:
>    (a) latest review in Section 7 is `Status: PASS` with `Blocking: 0`;
>    (b) `Post-Merge Commit SHA` in Section 8 is recorded and is an ancestor of current repo `HEAD`;
>    (c) every `new-model` row below has a merged/adopted disposition in Section 8 (never model `deferred` or unapproved proposals);
>    (d) treat this table as reference input only — read the full production source files and real git fix history at `HEAD`.
> 2. **Transcription rule:** Transcribe real production code into TLA+ / Lean 4 (or call real production functions in Kani) — never copy `verification-loop`'s ideal `mod model` as the implementation under test.
> 3. **Persistence rule:** Formal models committed to the target repository MUST cite durable repo authorities (`file:line`, rustdoc, specs, commit SHAs) — never hardcode temporary `<scratch>` report paths.

- **Handoff Readiness**: `PENDING_MERGE` *(update to `READY` only after latest Review `Status: PASS`, `Blocking: 0`, and `Post-Merge Commit SHA` is recorded in Section 8)*
- **Recommended Scope Mode**: `scoped` *(verify listed targets first; run a full-module concurrency/arithmetic scan separately if needed)*

| Action (`new-model` / `resync-stale-model` / `skip`) | Explore Ref | Law / Symbol | Source (`file:line`) | Recommended Engine(s) | Target Properties / Drift Reason | Key Bounds, Reach Witnesses & Limits | Fix Commits & Mutation Hints |
| --- | --- | --- | --- | --- | --- | --- | --- |
| — | — | *(populate after PASS + merge, or record `resync-stale-model` if Step 1 found a stale model)* | — | — | — | — | — |
