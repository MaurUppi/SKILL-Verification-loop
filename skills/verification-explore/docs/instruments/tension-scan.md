# Tension scan

**Use when:** individually sensible demands appear to collide (e.g. "accept arbitrary-length
raw byte chunks" vs. "reject unaligned structured frames", or "keep a clock/timer pure
without hidden high-water state" vs. "never report backward timestamps on negative clock
jumps"), or new evidence may have shifted an earlier conflict.

**Inputs:** the competing obligations and their authorities (rustdoc, README, protocol
spec, existing tests, formal models such as TLA+/Lean 4), the condition where they
interact, and any prior formulation. Tag each statement as accepted contract, user goal,
current behavior, or inference.

## Operation

1. **Establish why each demand matters independently.** If only one side has authority,
   report that asymmetry rather than manufacturing artificial balance.
2. **State the collision concretely:** "We need A and B, but under condition C, satisfying
   A undermines B through mechanism M." Walk through a concrete legal history or Rust API
   consequence — opposing slogans are insufficient.
3. **Search for a missing distinction** in scope, type/format variant (e.g. raw vs. framed
   `enum` variants), authority, ordering, ownership, or checkpoint. Recompute consequences
   with that distinction made explicit.
4. **Check whether both original obligations survive.** Deleting or weakening one
   guarantee is a proposed tradeoff (Proposal), not proof that the tension dissolved.
5. **On a recheck**, state the evidence that keeps the tension live, sharpens it, moves
   it, weakens it, or dissolves it against the original purpose.

**Return:** sourced demands, concrete collision and mechanism, possible missing
distinction, and current status — or no supported tension, naming what support is missing.
Preserve materially different interpretations whenever authority cannot decide between
them.

**Control:** restate the case without an A-vs-B framing and verify the conflict still
exists. Keep generated hypothetical collisions separate from probe-observed ones.

**Distortion:** invented symmetry, pretending a tension dissolved by silently deleting one
obligation, or inflating an ordinary doc clarification into a major architectural conflict.

**Stop when:** the collision or its dissolution is demonstrated at the stated scope, or a
specific missing fact or developer decision is identified.
