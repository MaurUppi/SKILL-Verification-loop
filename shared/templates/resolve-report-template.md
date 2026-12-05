# Verification Resolution Report (`verification-resolve`)

- **Date**: `<YYYY-MM-DD>` (`R<N>`)
- **Reviewed Commit SHA**: `<full-git-sha>`
- **Raw Review Report**: `<abs-path-to-review-report>` (`Status: <FAIL|PARTIAL|PASS>`, `Blocking: <N>`, `Non-blocking: <M>`)
- **Target Exploration Report**: `<abs-path-to-explore-report>`
- **Repository Write Mode**: Read-only on `<repo>` (`git status --porcelain` empty; all repairs verified on `<scratch>/<crate>-copy`) / Authorized write on `<branch>`

---

## 1. Law Changes Requiring Developer Decision

> Lead with any contract/law change that requires developer approval (candidate law, rival reading, primary authorities, caller impact, recommendation). Write `None — all confirmed items were enforcement gaps or doc/hygiene fixes under adopted laws.` if none exist.

---

## 2. Append-Only Resolution Ledger (Reuses Review IDs Directly)

> Reuse the raw review's round-scoped IDs (`R<N>-F1..Fk`, `R<N>-N1..Nm`) verbatim as the primary key — **never invent a parallel `R01..RN` sequence**. Carry forward `Explore Ref` on every row (and note any newly spawned Explore ID such as `spawns C1`). If neighbor search discovers a brand-new sibling issue not present in the raw review, append `R<N>-S1..` with `Spawned By: R<N>-Fk`.
> Allowed dispositions ONLY: `fixed-now`, `confirmed-open`, `stale`, `refuted`, `accepted-design`, `design-decision`, `duplicate` (no `skip`).

| Review ID | Explore Ref | Severity | Original Claim & Proposed Repair (Verbatim Summary) | Truth & Evidence | Kind (`Enforcement Gap` / `Law Change` / `Doc/Hygiene`) | Final Disposition | Action Taken & Lasting Value |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **R<N>-F1** | `<V1 / L1>` | `<severity>` | `<original claim>` | `<True / Partially true / Refuted + executed evidence>` | `<kind>` | `<disposition>` | `<generalized verifier/fix change + mutant killed>` |

---

## 3. Loss Audit (Step 7 — Mandatory)

- **Raw items in review report**: `<total>` (`R<N>-F1..Fk`, `R<N>-N1..Nm`)
- **1:1 ID Parity Check**: `{raw review IDs} == {ledger primary keys}` (zero silent renumbering; any sibling items `R<N>-S*` listed separately below)
- **Disposition Equation**:
  `fixed-now (<n1>) + confirmed-open (<n2>) + stale (<n3>) + refuted (<n4>) + accepted-design (<n5>) + design-decision (<n6>) + duplicate (<n7>) + agreed-deferrals (<n8>) == <total>`
- **Unaccounted Items**: `0`
- **Repository Cleanliness Check**: `git -C <repo> status --porcelain` = `<verified expected state>`

---

## 4. Touched Laws & Bug-Family Closure

For each law touched during resolution:
- **`<Law ID>`**:
  - **What the verifier now proves**: `<generalized causal condition>`
  - **Why the previous verifier missed it**: `<exact root cause>`
  - **Decisive witnesses**: RED (`<witness>`), Neighbor (`<second witness>`), Mutant (`<Mxx killed_by=...>`)
  - **Remaining limits**: `<explicit Limits or None>`

---

## 5. Verification Log (Separate RED, Mutant Kill, and Post-Repair GREEN)

1. **RED on unchanged production**:
   - Command: `CARGO_TARGET_DIR=<scratch>/target cargo test --manifest-path <scratch>/Cargo.toml --test <spot>_verifier -- --test-threads=1`
   - Result & Log: `<summary>` -> `<scratch>/red_run_r<N>.log`
2. **Post-repair GREEN + Strict `VER-006` Mutation Gap Check**:
   - Command: `python3 ./scripts/run_rust_gap_check.py --config <scratch>/gap_check_<spot>.json`
   - Result & Log: `killed=<K>/<N>, gaps=0, non_kills=0`; crate unit tests PASS -> `<scratch>/gap_check_run_r<N>.log`

---

## 6. Reviewer Calibration

- **Accuracy**: `<confirmed / total>`
- **Depth & Signal-to-Noise**: `<assessment with concrete examples>`
- **Refuted / False-Positive Sub-Claims**: `<empirical probe evidence, or None>`

---

## 7. Readiness Verdict

- **Verdict**: `ready` | `not ready` | `readiness unproven` | `not assessed`
- **Basis**: `<concise justification; recommend fresh blind verification-review re-check if fixes were applied>`.
