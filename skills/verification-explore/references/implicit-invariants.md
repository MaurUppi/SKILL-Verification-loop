# Implicit Invariant Scan Checklist (Rust)

On-demand scan checklist for `verification-explore` (Steps 2–3) to surface unstated
assumptions, cross-field relationships, and hidden invariants in owned Rust code.

## Authority Guard (`VER-001`, `VER-012`)

**Never turn an implicit invariant directly into an adopted assertion.** Production code
behavior is evidence, never authority (`VER-001`). For every candidate surfaced by this
checklist:

1. **Search primary authorities first** (rustdoc, README, RFC/spec, existing tests,
   TLA+/Lean 4/Kani models).
2. **If an authority already states it** and production breaks it, classify it as a
   **Defect** (`Table A`).
3. **If no authority states it**, record it ONLY as an **Open Design Question** (under
   `Limits`) or a **Contract Proposal** (`Table B`, stating engineering rationale and
   compatibility cost). Promote it to `Adopted Laws` only after developer approval.

Do not invent "observed" assertions that freeze accidental implementation details into
`mod model` (model hacking).

## Seven Implicit-Invariant Scan Axes

Scan owned public types, methods, and state transitions across these seven axes and verify
every candidate with a runnable probe (`src/bin/probe_<spot>.rs`):

| Axis | Code Signals to Inspect | Questions & Implicit Invariants to Probe |
| --- | --- | --- |
| **1. Type & Field Coherence** | `pub` fields, `#[non_exhaustive]`, `#[derive(Deserialize)]`, multi-field structs | Can deserialization or direct field mutation bypass constructor checks (e.g. `0`, `start > end`, `len > cap`, mismatched tag/payload)? |
| **2. Lifecycle & Post-Error State** | `finish()`, `close()`, `reset()`, `Result`-returning mutators | What happens when calling `push`/`write` after `finish()` without `reset()`? Does an `Err(...)` return leave buffered state, cursors, or sequence counters untouched (atomicity)? |
| **3. Conservation & Budget Bounds** | Ring buffers, queues, byte/item budgets, eviction, alignment | Does `input == buffered + drained + explicitly_dropped` hold at every checkpoint? Can unaligned chunks or ghost bytes consume budget without being observable? |
| **4. Monotonicity & Wrap Boundaries** | Sequence numbers, timestamps, offsets, frame counters | Are counters/timestamps monotonic across calls, negative deltas, or `u32::MAX`/`u64::MAX`/`i64::MIN..=i64::MAX` boundaries? Is saturation vs. wrap vs. error consistent? |
| **5. Algebraic & Chunking Invariance** | Encoders/decoders, streaming parsers, normalizers | Does `decode(encode(x)) == x` hold over the full domain? Does feeding input in 1-byte chunks produce the same observable output as feeding it in one slice? Is `normalize`/`reset` idempotent? |
| **6. Canonicalization & Empty/Zero Edges** | `trim()`, `from_str()`, delimiter splitting, fallback defaults | Do Unicode whitespace, `+` signs, duplicate/trailing delimiters, or `"0"` entries silently alter empty-list fallbacks or canonical representation? |
| **7. Cross-API & Panic Boundaries** | Convenience wrappers (`is_empty`, `len`, `supports_*`), slices, indexing | Do wrapper methods always agree with the underlying core API? Can any legal public input trigger arithmetic overflow, out-of-bounds indexing, or UTF-8 boundary panics? |

## Recording Format

For each candidate surfaced without existing authority:
- **Candidate invariant**: one-sentence `"For every <domain>, <invariant>"` statement.
- **Probe evidence**: minimal runnable input and observed behavior on unchanged code.
- **Authority check**: confirm primary authorities are silent or ambiguous (`file:line`).
- **Triage bucket**: `Open Design Question` (rival readings + impact) or `Proposal`
  (`Table B`, rationale + compatibility cost).
