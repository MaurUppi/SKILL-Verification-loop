# Rust Reference-Verifier Glossary

This glossary owns the verification terms for `verification-explore` and
`verification-review`. The target Rust crate's own docs own its domain terms. Use one
term for one concept; do not rotate synonyms for style.

## Laws and Evidence

| Term | Meaning |
| --- | --- |
| **law** | A promised behavior stated as a "For every ..." rule so a reader can predict an observation without reading production code. |
| **authority** | Where a law comes from: README, rustdoc, protocol spec (e.g. RFC), existing test assertions, formal model (TLA+/Lean 4/Kani), or a recorded developer decision (who and when). Production output is evidence, never authority. |
| **limits** | What a verifier does not establish. Unresolved questions, excluded domains, and controlled-premise assumptions live here. |
| **potential verifier** | A candidate verifier proposed in chat: owned public API, contract snippet, potential laws with authorities, and open design questions. Laws become `adopted` only after developer approval. |
| **probe** | A small standalone Rust binary (`src/bin/probe_*.rs`) that calls the real public API with chosen inputs and prints expected vs. observed results. Every finding needs one. |
| **law status** | `adopted` (backed by authority and approved), `observed` (production does it, no authority), or `open` (design question awaiting developer decision). Only `adopted` laws become assertions. |
| **defect** | Behavior where production code (or docs) breaks an **accepted** authority/contract. |
| **proposal** | A recommended change or tightening to an unspecified or existing contract. Must state external standard or engineering rationale and compatibility cost; kept separate from defects. |
| **rival** | A plausible different rule that predicts a different observation for at least one legal history. |
| **witness** | A concrete history showing that a state is reached, a defect occurs, or two rules differ. |
| **counter-example reachability** | Classify every counter-example as `reproduced` (fails on production via a deterministic probe/test), `reachable at shipped settings` (permitted by shipped constants and callers, not yet reproduced), or `model-only` (requires constants or callers that shipped code never uses). |
| **distinguishing witness** | A legal history where a law and its rival (or two model states) predict different observations. |
| **allowed set** | The set of valid outcomes a model accepts when the contract intentionally leaves a choice open. The check accepts any member so valid alternative implementations pass. |
| **dynamics** | How observable state or output changes across actions or inputs. |
| **constraint** | An invariant that holds at every checkpoint regardless of input sequence. |
| **boundary condition** | An edge of a domain or lifecycle (`0`, `1`, alignment edges, `u64::MAX`, `i64::MIN..=i64::MAX`, empty slice, capacity limit, `reset`/`finish`). |
| **adjacent form** | A distinct alternative design that preserves all adopted laws while changing representation, allowed-set choice, or decomposition. |
| **verifier** | The combined artifact that judges production behavior: laws, histories, independent model, driver, and checks. |
| **verifier file** | A Rust integration test file (`<scratch>/tests/<spot>_verifier.rs`) containing only law-driven properties and shared-model regressions (`VER-016`). |

## Parts of a Rust `proptest!` Verifier

| Term | Meaning |
| --- | --- |
| **history** | Starting parameters plus a sequence of generated actions/inputs (`Vec<Op>`). |
| **history grammar** | The `proptest` `Strategy` definitions and constraints that generate legal histories. |
| **plan** | The resolved sequence of concrete inputs/actions fed identically to the driver and the model. It never carries expected outputs. |
| **model** | Pure independent reference logic (`mod model`) computing expected observations from the `plan` alone. It never reads production outputs or copies production internals. |
| **driver** | The code that invokes the real public Rust API on the `plan` and captures public observations at each checkpoint. |
| **observation** | One public value returned or exposed by the crate at a checkpoint. |
| **trace** | The ordered sequence of observations across a history. |
| **checkpoint** | The exact step where the contract owes a public observation (not merely the final state). |
| **check** | The assertions (`prop_assert_eq!`, etc.) comparing observations against the model at each checkpoint. |
| **calibration** | A known-wrong answer or semantic mutant used to prove the check actually rejects violations. |
| **campaign** | One execution of a `proptest!` property (random cases plus any persisted regression seeds in `<scratch>`). |
| **shrinking** | `proptest`'s automatic reduction of a failing history to a minimal failing input while preserving the failure. |

## Reach

| Term | Meaning |
| --- | --- |
| **reach** | Which declared states/regimes the histories actually entered during a campaign. |
| **declared state** | A state/regime a law depends on (e.g. multi-byte UTF-8 frame number, post-error push, budget eviction) that must be entered by histories. |
| **constructed history** | A history structured to deterministically enter a declared state while feeding the same model, driver, and check. |
| **fixed history** | A regression input replayed through the same model, driver, and check (not a standalone hardcoded unit test). |

## Gaps and Mutation Checking

| Term | Meaning |
| --- | --- |
| **owns** | The public Rust types, methods, and functions a verifier answers for. |
| **gap check** | Running `cargo-mutants` or a persisted mutation script against a temporary copy of owned code to find semantic edits that no law rejects. |
| **mutant** | One small, deliberate, single-decision semantic edit to owned production code on the temporary copy. |
| **kill** | A mutant rejected by an intended verifier law assertion (compile errors, timeouts, skips, and pre-existing baseline failures are NOT kills). |
| **survivor** | A mutant that all passing verifier laws accept. Every survivor is a **gap**. |
| **gap** | Owned behavior not yet enforced by the verifier. Closes only by killing it with a law/history/observation extension, removing dead code, or resolving a law question. |
| **exit** | Any excuse putting a gap out of reach (calling a mutant "equivalent", an effect "unobservable", or skipping it silently). Forbidden. |
| **dead code** | Redundant branch or code whose removal no legal history can distinguish. Simplify or remove it. |
| **RED** | The verifier failing on unchanged production code, proving it detects the defect. |
| **GREEN** | The same verifier passing after the minimal fix is applied (verified on the temporary copy in read-only mode). |

## Model Alignment Rule

For every model state, action, and observation:
1. If it represents a crate domain concept, use the crate's exact term.
2. If it combines crate concepts, name the abstraction and list what it combines.
3. If it splits a crate concept, qualify each part and state the split.
4. If it exists only in the model, say so explicitly.

Aligned names never mean copied logic. A model MUST NOT mirror production queues, caches,
or internal helper implementations merely to share their names.
