Status: PASS | PARTIAL | FAIL
Blocking: <count>

# Verification Review Report: `<target-report-or-spot>` (`R<N>`)

- **Date**: `<YYYY-MM-DD>`
- **Reviewed Artifact**: `<abs-path-to-report-or-verifier>`
- **Pinned Repository Commit SHA**: `<full-git-sha>`
- **Reviewer Mode**: `Independent Blind Review` / `Self-Critique`
- **Read-Only Guard**:
  - Before review: `git -C <repo> rev-parse HEAD` = `<sha>`, `git -C <repo> status --porcelain` = `<state>`
  - After review: identical (`0` unauthorized file changes)
  - Compile / Lint hygiene: `cargo test --no-run` clean (`0` warnings, `0` `#[allow(...)]` / `#[ignore]` / silent `prop_assume!`)

---

## 1. Selected Instrument Cards & Rationale

Select only cards from `./docs/instruments/` matching the actual uncertainty (do not run all six mechanically):

1. **`<card-name>.md`**: `<why this card matches the real uncertainty here>`.
2. **`<card-name>.md`**: `<why this card matches the real uncertainty here>`.

---

## 2. Independent Observation Rebuilds

Trace 2–3 concrete legal histories directly from primary authorities (README, rustdoc, protocol spec, existing tests, TLA+/Lean 4/Kani models) without trusting report summaries:

1. **History 1 (`<Law ID>`)**:
   - Primary authority: `<file:line>`
   - Contract-predicted observation: `<exact output>`
   - Traced verifier path: generator (`<fn>`) -> driver (`<fn>`) -> model (`<fn>`) -> assertion (`<checkpoint>`)
   - Verdict: `<Matches / Gap found -> F1>`
2. **History 2 (`<Law ID>`)**:
   - Primary authority: `<file:line>`
   - Contract-predicted observation: `<exact output>`
   - Traced verifier path: generator (`<fn>`) -> driver (`<fn>`) -> model (`<fn>`) -> assertion (`<checkpoint>`)
   - Verdict: `<Matches / Gap found -> F2>`

---

## 3. Findings (Explore Ref + 5 Mandatory Elements Each)

> Use round-scoped IDs `R<N>-F1`, `R<N>-F2`, ... (e.g. `R1-F1`, `R2-F1`) so multiple rounds never collide and `verification-resolve` can reuse them directly as primary ledger keys. Every finding MUST state `Explore Ref` linking back to the Explore item/law (`V1 / L1`, `P1 / L2`, `Verifier-Wide (L1..Lk)`, or `New`).
> Omit or write `None (Blocking: 0)` when `Status: PASS`.

### R<N>-F1 — `[BLOCKING-HIGH | NON-BLOCKING-MEDIUM]` `<short title>`

0. **Explore Ref**: `<Explore ID / Law ID, e.g. V1 / L1, P1 / L2, Verifier-Wide, or New>`
1. **Claim challenged**: `<exact file:line in report or verifier>`
2. **Authority / checklist ID**: `VER-<NNN>` + `<primary source file:line or formal model>`
3. **Smallest legal witness or concrete escaping mutant**: `<exact input or single-decision code mutation>`
4. **Evidence status**: `run` | `read from source` | `proposed experiment`
5. **Smallest general repair**: `<generator axis, observation checkpoint, model redesign, or ledger split — never a pinned example>`

*(For re-review rounds `R2+`, include a verification summary table mapping every prior `R<N-1>-Fk` + its `Explore Ref` to its re-check verdict and evidence.)*

---

## 4. Shortcut Audit & `VER-001`..`VER-016` Summary

- **Shortcuts Detected**: `<None / list with R<N>-Fk IDs>`
- **Checklist Summary**: `<N> applicable rules passed, <M> failed (<VER-NNN>), <K> N/A (<VER-NNN> with verified trigger reason)`.

---

## 5. Mutation Evidence Audit & Residual Escaping Mutants

- **Script & Baseline Verification**: `<verified patched copy diff, GREEN baseline, count == 1, --test-threads=1, timeout, .proptest-regressions cleanliness, exact killed_by tags, 0 UNCOVERED tests>`
- **Residual Escaping Mutant Scan**: `<concrete candidate single-decision mutants checked across owned fields/branches and whether existing checkpoints kill them>`.

### Proposed Executable Mutants (Optional JSON — Direct Merge into `gap_check_<spot>.json`)

```json
[
  {
    "id": "R<N>_M01_<short_slug>",
    "file": "<crate-or-workspace-relative path>",
    "find": "<exact unique production snippet>",
    "replace": "<mutated snippet>",
    "intent": "<which law/finding this escaping mutant probes>"
  }
]
```

*(Omit or leave `[]` when no new executable mutant is proposed.)*

---

## 6. Non-Blocking Observations (`LOW`)

| Note ID | Explore Ref | Location | Observation & Optional Cleanup |
| --- | --- | --- | --- |
| **R<N>-N1** | `<V1 / L1 or P1 / L2>` | `<file:line>` | `<observation and optional cleanup suggestion>` |
