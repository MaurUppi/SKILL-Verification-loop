# Challenge review

**Use when:** a model, reference verifier, or proposed law needs a concrete adversarial
challenge.

**Inputs:** one artifact or candidate (`explore-report-<slug>.md`, `tests/*_verifier.rs`,
or a proposed law), its authorities (rustdoc, README, protocol spec, formal models such as
TLA+/Lean 4/Kani, existing tests), claimed domain, and success criterion. Prefer a fresh
blind reviewer that has not seen the author's desired verdict. Without that separation,
label the output a self-critique rather than independent validation.

## Operation

Start with a plausible way this account could be wrong. Select the relevant levels; they
are different questions, not a mandatory sequence:

| Level | Challenge |
| --- | --- |
| **Enforcement** | Find a legal history or wrong output that the model, `proptest` generator, driver, or check cannot distinguish (e.g. a model reading SUT outputs, a batch check inspecting only frame 0, or a range check checking length without byte content). Can the intended production path remain unexercised while the verifier passes? |
| **Formulation** | Find an omitted precondition, excessive guarantee, wrong checkpoint, or ambiguous observation. Try a correct alternative implementation as well as a wrong one. |
| **Suitability** | Question whether the promised behavior is desirable, safe, or conventional (e.g. RFC compliance, memory bounds, panic safety). Name the external contract, standard, user consequence, or engineering reason that makes the objection applicable. |
| **Composition** | Find obligations that conflict, duplicate each other, or require a shared ordering or authority rule. Use [tension-scan.md](./tension-scan.md) or [law-restructuring.md](./law-restructuring.md) when that is the material uncertainty. |
| **Concepts** | Question the chosen identity, state, ownership, or boundary distinctions. Describe the same case without relying on current struct/method names and check what is lost or becomes visible. |

For a suspected information gap, use [law-discovery.md](./law-discovery.md) step 5.

### Locate the repair

The level names what to challenge. Once evidence shows a problem, locate the repair:

| Finding or question | Possible repair location |
| --- | --- |
| Production disagrees with an accepted law. | Production code. |
| The reference predicts behavior the accepted law does not allow. | Reference model. |
| An accepted law over-promises, under-promises, or conflicts with another law (or formal proof). | Authorized contract decision (or doc clarification), then model and verifier updates. |
| The law needs information the production path lacks at the promised checkpoint. | Provider, protocol, architecture, or an authorized contract decision. |
| The check rejects an allowed intermediate observation or accepts a wrong one. | Evaluation: checkpoint, history grammar, driver, recorder, or check assertions. |
| Correct behavior still fails the user's need. | Requirement and its suitability for the intended use (Proposal, not Defect). |

These locations can overlap. Name the evidence for each before choosing a repair; an
assertion change cannot resolve a code defect or supply missing information.

For each material challenge, name the broken claim and construct a small legal history or
concrete failure scene. State the competing expected observations, the evidence that could
decide between them, and a possible repair condition. Check that the challenge is within
scope and that its standard actually applies. An outside-domain case may motivate a scope
change; label it as a **Proposal**, not a **Defect**.

When execution is authorized and practical, run the discriminating experiment (in
`<scratch>` without modifying the target repository). A wrong-answer control must reach
the intended comparison to demonstrate rejection. Use `VER-006` outcome classification in
[checklist.md](../checklist.md). For a systematic search across plausible wrong
implementations, use [mutant-gap-search.md](./mutant-gap-search.md).

**Return:** supported defects, doc clarifications, design proposals, and untested
hypotheses as separate kinds of finding, with authorities (`file:line`), witnesses,
outcomes, and repair conditions. For bugs, identify the verifier gap that permitted the
class of failure.

**Control:** explain what would refute the criticism. Check whether the challenge would
also reject a valid implementation or depend on a condition the contract excludes. Do not
presume a defect merely because the stance is critical.

**Distortion:** generic pessimism, irrelevant external standards, author capture, ignoring
existing formal proofs (TLA+/Lean 4), or treating a preferred design as evidence of a
current correctness bug.

**Stop when:** the material challenges have evidence or an explicit unresolved experiment.
No supported finding is a valid result. Challenging a law does not silently replace it.
