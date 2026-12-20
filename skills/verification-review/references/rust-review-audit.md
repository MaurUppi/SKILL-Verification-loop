# Rust Reference-Verifier Audit Cheatsheet

Targeted anti-patterns to check during `verification-review` of Rust `proptest` verifiers
and exploration reports.

## 1. Six High-Frequency Rust Verifier Failure Modes

### A. Circular Wrapper Verification (`VER-002`)
- **Pattern:** Free function `parse_x(&str)` is verified in `L4`, while wrapper
  `Config::supports_x(item)` in `L5` computes expected results by calling
  `cfg.parsed_x()` (the SUT's own wrapper!).
- **Test to expose:** Mentally mutate `Config::parsed_x(&self)` to return
  `Vec::new()`. If the entire verifier suite still passes, `L5` is circular.

### B. Isomorphic / Copy-Paste Models (`VER-002`, `VER-011`)
- **Pattern:** `mod model` copies a non-trivial production algorithm verbatim (e.g., a
  bit-banging `crc8`/`crc16` loop, custom wire parser/framer math, or a complex multi-field
  ring-buffer state machine) where a shared logic error would pass silently in both.
- **Calibration:** Using a textbook standard-library container (`BTreeMap`/`BTreeSet`) in a
  small pure state-machine model with zero SUT reads is **not** a blocking violation by
  itself (`VER-011` is a `SHOULD` triggered only when you name a concrete semantic fault that
  production and the model could share — otherwise record it as a `LOW` `R<N>-N*` note).
- **Test to expose:** Name the concrete shared logic fault and require an independent
  formulation (abstract byte map, pure history evaluator, standard CRC check vectors such as
  `"123456789"`).

### C. Coarse / Masked Checkpoints (`VER-005`)
- **Pattern 1 (Range slicing):** Calling `slice(first, end)` only over the full held
  range and checking `.concat().len() == len_bytes()` without checking byte values or
  strict sub-ranges (`first < from < to < end`).
- **Pattern 2 (Multi-frame batches):** Checking only `chunk[..]` frame 0 (which hits the
  `n == 0` fast path) and skipping frames `1..N` and trailing `finish()` checksums.
- **Pattern 3 (Metadata masking):** Prepending a freshly generated synthetic stream header
  before decoding emitted frames, masking zeroed frame-header rate/metadata codes.
- **Pattern 4 (Dropped wire JSON fields):** Checking `serde_json::from_value(to_wire_json())`
  when the target struct ignores unknown fields, letting required wire fields disappear
  undetected.

### D. Narrow Grammar & Unreached Code Paths (`VER-004`, `VER-015`)
- **Pattern:** Hardcoding a small sample table that misses one of the protocol's encoding
  families, capping `ops` so sequence numbers never reach multi-byte encoding thresholds
  (`>= 0x80`), never generating `Option::None`, or bounding `start` far below `i64::MAX`
  or saturation quotients (`u64::MAX / 3`).

### E. Ghost Laws & Unverified Proposals (`VER-003`, `VER-012`)
- **Pattern:** Adding a developer-approved law (e.g. `L3`) to opening `//!` comments and
  the report without adding the triggering `Op` variant, model state, check, or RED run.

### F. Mutation Hygiene & False Kills (`VER-006`)
- **Pattern 1 ("Equivalent mutant" exit):** Calling a surviving bound mutant (`>` vs `>=`
  on a saturation check) "equivalent" and dropping it from the denominator instead of
  identifying redundant code or replacing it with a true off-by-one mutant (`u64::MAX - 1`).
- **Pattern 2 (Silent `[SKIP]` contradiction):** Persisted config/script has `pattern count=2`
  causing `[SKIP]`, while report claims `100% killed`.
- **Pattern 3 (Baseline RED false kills):** Running mutants against a test binary that
  still has an unfixed RED test, making every mutant appear killed unless filtered and
  explicitly disclosed.

## 2. Formal Authority Verification Rule (Rust Crates)

Before accepting any report claim that production code disagrees with rustdoc:
1. Search the repository for formal verification artifacts:
   - `*.tla` / `*.cfg` (TLA+ / TLC)
   - `*.lean` (Lean 4 proofs)
   - `#[kani::proof]` (Kani bounded verification)
2. Cross-check the claimed edge case against proved theorems and differential test vectors
   in those files.
3. If the code matches the formal proof and existing tests while rustdoc is imprecise,
   reclassify the item as **Doc Clarification** (NOT a code defect).

## 3. Defect vs. Proposal Classification Matrix

| Ledger Category | Criteria | Required Evidence |
| --- | --- | --- |
| **Defect** | Production code breaks an **accepted** authority (rustdoc, README, RFC cited as implemented, existing test, or formal model). | Exact authority `file:line`, RED counterexample, root cause, verified minimal fix + mutant kill. |
| **Doc Clarification** | Code matches formal proof / intended design; only doc wording is incomplete or slightly loose. | Formal proof or unit-test authority + exact rustdoc lines to clarify. |
| **Proposal** | Tightens, adds, or defines behavior where existing authority is silent or permits current behavior. | External standard or engineering rationale, edge-case specification, compatibility cost, and explicit developer sign-off. |
