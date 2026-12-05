# Law restructuring

**Use when:** laws overlap, need a missing distinction (such as splitting a parser defect
from a parser-tightening proposal), or might be better expressed by merging, splitting,
replacing, or removing them.

**Inputs:** the original laws with their authorities, motivations, examples, and limits,
plus the Rust verifiers that enforce them. Never simplify labels before recovering the
exact obligations they represent.

## Operation

1. **Decompose the laws** into traceable obligations, conditions, distinctions, and
   promised observations. Verify these parts reconstruct each original claim. If public
   wording (rustdoc/README) and a verifier disagree, retain both claims and the unresolved
   authority; a passing test alone cannot retire public wording.
2. **Propose a different organization** and name the operation:
   - merge under a common principle
   - split by authority, checkpoint, or Defect vs. Proposal
   - replace a concept
   - retire an obligation with an explicit reason
   Fewer words or fewer model fields alone do not establish improvement.
3. **Map every original obligation** to where it is preserved, narrowed, strengthened,
   rejected, or still unresolved in the candidate. State what insight originally made each
   obligation necessary. A claim may be overturned only with a reason and developer decision,
   never by silently dropping out of the mapping.
4. **Derive old and proposed predictions** for a distinguishing witness exercising each
   distinction that reorganization could erase. Compare both allowed and forbidden
   outcomes; check whether the change accidentally forbids a valid implementation or
   admits a formerly rejected wrong design.
5. **Run an independent preservation check** when warranted: give a fresh blind reviewer
   the original obligation, its sources, and one candidate (without sibling candidates or
   the author's preferred outcome). Ask what insight survives, what is overturned, and
   what smallest repair is needed. Without separation, label it a trace audit.

**Return:** proposed organization, old-to-new obligation mapping, witnesses with evidence
status, losses, and unresolved design decisions. Keeping existing laws separate is a valid
result.

**Control:** reconstruct each original obligation from the candidate and check its
discriminating witness. A semantic change is a contract change, not a refactor. Merging
prose does not require merging verifiers whose models or production boundaries differ.

**Distortion:** neat categories that erase obligations, speculative connections presented
as established, or keeping familiar wording instead of useful insight.

**Stop when:** preservation and losses are explicit, or source obligations cannot be
reconstructed. Do not adopt a replacement merely because this operation produced it.
