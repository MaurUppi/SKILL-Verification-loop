# Law discovery

**Use when:** a bug, probe result, or implementation exists but the promised behavior is
unclear; several reports may share one law; or an existing law might conflate distinct
obligations (e.g. mixing a contract defect with a contract-tightening proposal).

**Inputs:** the question, contract sources (README, rustdoc, RFC/protocol spec, existing
tests, formal models such as TLA+/Lean 4), known examples, existing verifier and its
limits, and the public observation that matters. A missing authority is an input gap, not
permission to infer a promise from production output.

With several reports or examples, ask whether one caller-visible obligation predicts their
different symptoms. Name common preconditions. Check an apparent outlier and a nearby case
that the obligation should permit. If those cases need different promises, split them.

## Operation

1. **State the obligation in domain terms** before describing code machinery: for which
   legal inputs or histories, under which preconditions, what must be observable at which
   checkpoint? Include what can remain pending or unspecified.
2. **Trace its authority.** Separate:
   - accepted contract (docs, rustdoc, tests, formal models)
   - observed current production behavior (evidence only, NOT authority)
   - mathematical consequence (still requires an argument that it is the right API rule)
   - proposed design change (Proposal)
   Explain why the obligation matters to a caller.
3. **Form a plausible rival interpretation.** Derive both predictions for the smallest
   legal case that separates them without consulting production for the expected answer.
   If authority does not choose between them, retain a **Design question** instead of
   turning a guess into an assertion.
4. **Compare an ordinary case with a nearby boundary case.** Vary one condition
   (cardinality, alignment, ordering, identity, zero/max bounds, observation time) while
   holding others fixed. Confirm the boundary is inside the claimed domain.
5. **Check information sufficiency at the checkpoint.** Identify the exact checkpoint
   where the contract owes the result. Check whether the responsible production path has
   all facts needed to determine the result there. Look for two legal histories giving the
   path identical initial state and inputs through that checkpoint while requiring
   incompatible public observations. If they exist, name the missing information or
   provider obligation. Do not silently narrow an accepted promise without developer
   authority.
6. **Describe the smallest independent model** that enacts the obligation and limits from
   step 1 and makes the rival and boundary predictions from steps 3–4. For any proposed
   merge of model states, check whether a legal continuation distinguishes them. Map model
   abstractions to the crate's vocabulary (`VER-009`).

**Return:** candidate law and status (`adopted` / `observed` / `open`), authority, rival
predictions, concrete distinguishing witness, and next experiment or unresolved decision.

**Control:** try a legal alternative implementation — does the proposed law reject it only
because of representation or internal layout? Try a plausible wrong result — does the
proposed observation distinguish it?

**Distortion:** freezing an implementation accident into a law (model hacking); treating a
vivid edge case as representative; quoting an aligned-only test comment as authority for
unaligned inputs; or overstating what is owed at an intermediate checkpoint.

**Stop when:** the law is precise enough to enact independently, or a named missing
authority or fact prevents choosing between predictions.
