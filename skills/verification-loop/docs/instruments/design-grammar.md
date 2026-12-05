# Design grammar

**Use when:** the laws have many interacting rules (e.g. >5 laws or shared state), the
model keeps growing, a simplification is proposed, or the laws make claims about state
machines, concurrency, retries, buffering, clocks, or ownership.

**Inputs:**
- approved potential laws and open questions
- owned Rust production code
- known examples: README, rustdoc, issues, existing tests, and formal models (TLA+/Lean 4)
- one nearby invalid history that the verifier must reject

Keep the invalid history and known examples fixed before you simplify anything. A case
that shaped the design is a regression case afterwards, not evidence of range.

## Operation

1. **State the preservation relation.** Say which one the work keeps:
   - **Reconstruction:** the model accounts for the documented behavior.
   - **Named laws:** the model keeps each adopted law; behavior no law names may change.
   - **Same observations:** under fixed assumptions, old and new models allow the same
     observations at the same checkpoints.

   Name the checkpoints, assumptions, and freedoms (`allowed set`) the contract leaves
   open.

2. **Separate what you found from what you added.** Each rule cites its authority, or is
   marked as added/proposed. Production output is evidence, never authority. Copying
   production's struct layout or branches freezes defects into the model.

3. **Admit a part only for a job.** A part is an action (`Op` variant), state field, or
   observation. Admit it only when it rebuilds a sourced behavior, decides legality, or
   keeps a named law. A renamed production helper is not a part.

4. **Record rules and conflicts.** Write each rule as one sentence. When two rules
   conflict, keep both and mark the conflict as an open question for the developer. Record
   a priority only when an authority gives one.

5. **Check overlaps.** Where two parts share state or timing (e.g. `finish()` + `push()`,
   `reset()` + `update()`, `trim()` + `append()`), check whether the interaction
   itself carries a law.

6. **Reconstruct, then simplify.**
   - Rebuild every known example with the histories and the model.
   - Remove each part and rule in turn. If nothing breaks (no example, no law, no rejected
     invalid history), remove it or demote it to a comment.
   - Try a different representation (e.g. replace a mirrored `VecDeque` ring buffer
     with an abstract offset-to-byte map; replace a mirrored state struct with a pure
     event-history evaluator; replace a case table with one general rule).
   - Count complexity moved into helpers or adapters; moving complexity does not remove it.

   Call the result a **reduced model**, not a minimal one.

7. **Compare every simplification in both directions.** Under the same assumptions and
   checkpoints, identify:
   - histories the new model allows that the old rejected (**weakening**)
   - histories the new model rejects that the old allowed (**strengthening**)

   Report weakening, strengthening, both, or no difference found within the stated scope
   (e.g. "500 sampled histories up to 25 ops"). No difference in a sample is not
   equivalence. Keep three kinds of change apart:
   - **Refactor:** allowed behavior stays the same.
   - **Refine:** the model adds a guarantee or narrows what it allows.
   - **Revise:** the contract itself changes (a law decision for the developer).

   Never change the law, a generator filter, and an observation in one step.

8. **Offer adjacent forms.** Sketch 2–4 meaningfully different forms that keep every
   adopted law (different representation, allowed-set choice, or split across verifiers),
   stating what each keeps, changes, and costs.

9. **Optionally cross-check with a formal model.** For consequential claims about state
   machines, concurrency, timing, or integer bounds, align with or translate the reduced
   model into TLA+ / TLC, Lean 4, or Kani:
   - Add state only where it changes allowed future behavior; write derived values as
     definitions.
   - Classify each obligation (state invariant, transition property, or liveness/progress
     with explicit fairness assumption).
   - Run both a passing config and a deliberately weakened config that produces the
     expected counterexample.
   - Report the exact mode (exhaustive finite model, bounded Kani unwind, or simulation).

   A passing formal model check proves the model's internal properties; the Rust
   `proptest` verifier connects the model to real production code.

**Return:** preservation relation, parts with jobs and witnesses, rules with authorities
and conflicts, reduced model with bidirectional simplification comparisons, adjacent
forms, formal-check mode (if run), and limits.

**Control:** keep known examples and the invalid history fixed during simplification.

**Distortion:** forcing elegance at the cost of earned rules, calling a reduced model
minimal, claiming equivalence from a finite sample, writing production behavior into the
law, or hiding observations in a mapping.

**Stop when:** every part has a job and witness, every simplification has its comparison,
and each open conflict is with the developer.
