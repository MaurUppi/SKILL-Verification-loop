# Mutant gap search

**Use when:** a recent refactor, a suspicious green verifier, a surviving mutant whose
missing history is unclear, or an open review question leaves doubt that the verifier
would reject a plausible wrong Rust implementation. One carefully chosen mutant can answer
a decisive question.

**Inputs:**
- owned Rust production code and relevant commits
- claimed laws and their authorities
- verifier opening prose and `Limits`
- prior gap-check report and open review questions
- public observations that could distinguish a mistake

Draft candidate mutants **before** reading test assertions (if you inspect assertions
first, label the mutants as self-generated).

## Operation

1. **Design plausible semantic mistakes before reading the tests.**
   - Target real semantic, type-plausible edits across boundaries: a dropped operand, a
     wrong boundary operator (`<` vs `<=`, `div_ceil` vs `/`), a premature `clear`, a
     skipped alignment or bounds check, a broken wrapper (e.g. `Config::parsed_items`
     returning `Vec::new()`), a corrupted checksum polynomial, a wrong bitmask, or a dropped
     required wire/serialized field.
   - Turn every open review question into a candidate mutant.
   - If a branch is claimed dead/redundant (e.g. `v > u64::MAX as u128` vs `>=`), test
     removing or replacing it, AND add a true off-by-one mutant (`u64::MAX - 1`).
   - Spread candidates across all owned files and functions — do not cluster only where
     edits are easy.

2. **Make each edit replayable on a temporary copy (`<scratch>/<crate>-copy`).**
   - Never mutate the target repository; always run against `<scratch>/<crate>-copy` and
     restore `<scratch>/Cargo.toml` and source files in `try ... finally`.
   - Record each mutant in structured form:
     `{ id, source, find, replace, intent, author }`.
   - `find` MUST match **exactly once** in `source` at the pinned commit (`count == 1`). A
     skipped mutant (`count != 1`) is NOT a kill and MUST be fixed before reporting.
   - Change **one decision per mutant**.
   - **Baseline guard:** Verify the selected verifier test filter is **100% GREEN** on the
     unmutated copy before running mutants. Never run mutants against a test binary that
     already contains a failing (RED) law — that produces false kills.
   - Classify every outcome using `VER-006` in [checklist.md](../checklist.md):
     `assertion failure` (true kill), `compile/syntax error`, `timeout`,
     `setup/baseline failure`, `runtime panic outside intended comparison`,
     `unreached/skipped`, or `survival` (**gap**).

3. **Interrogate every survivor.** Every survivor is a gap. Classify which one it reveals:
   - **Missing history:** no legal history reaches the mutated decision under the
     condition where it matters (e.g. an unreached protocol code family, a multi-byte
     encoding boundary `>= 0x80`, an `Option::None` branch, or a strict sub-range
     `slice(from, to)`). Add the generator dimension or constructed history.
   - **Missing observation:** the mutant changes something the driver/check never inspects
     (e.g. only checking frame 0 of a multi-frame batch, checking slice length without
     byte contents, or ignoring a required serialized wire field). Record and check it at
     its checkpoint.
   - **Missing or loose law:** observed, but no law rejects it. Use
     [law-discovery.md](./law-discovery.md) to establish authority.
   - **Dead or redundant code:** no legal history can observe the branch (e.g. redundant
     bound check where both arms return identical values). Simplify/remove the dead code
     in production (or record as a cleanup proposal in read-only mode) — do NOT count it
     as a closed gap by calling it "equivalent".
   - **Allowed alternative:** observations differ and the adopted law explicitly permits
     both via an `allowed set` clause. Report separately with mutant ID, clause, and
     witness; never silently count as a kill.
   - **Law question:** observations differ and the contract only appears loose. Bring both
     observations and the witness history to the developer to decide.
   - **Tooling / mutant-design bug:** the mutant itself is semantically identical due to
     a bad operator choice or tooling flaw. Report its edit and replace with a valid
     semantic mutant; never claim "equivalent mutant = closed".

   There is **no "equivalent" exit** and no class where an agent silently accepts a
   survivor.

4. **Repair the verifier, when authorized.**
   - Extend the verifier with the missing history, observation, or law.
   - Show that the extension kills the motivating mutant and a nearby wrong design while
     still accepting valid alternatives.
   - Persist the exact mutation script and raw summary log inside `<scratch>`.

**Return:** for each mutant: pinned commit, exact edit, `VER-006` outcome category, step 3
classification, and distinguishing history.

**Control:** confirm the baseline passes cleanly; confirm each kill fails at the intended
law assertion (not a compile error or unrelated RED test).

**Distortion:** picking easy mutants that existing tests already kill; counting compile
errors or pre-existing RED failures as kills; hiding skipped mutants (`count != 1`);
dismissing survivors as "equivalent"; or inferring broad coverage from a kill ratio alone.

**Stop when:** every selected mutant has an executed kill, a dead-code simplification
record, an allowed-set citation, a developer law question, or a reported tooling defect.
