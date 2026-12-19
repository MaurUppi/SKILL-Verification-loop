# Rust Reference-Verifier Patterns & Templates

Reference material for `verification-explore`. Read on demand during Steps 2, 3, and 5.

## 1. Rust High-Risk Probe Checklist

Check these common blind spots when designing `src/bin/probe_<spot>.rs`:

### Parsers & String Handling
- **`filter_map` silently dropping malformed sub-items**: e.g. `"44100/16/2|abc"` parsed as
  `[2]` instead of skipping the malformed entry.
- **`u32::from_str` / `i64::from_str` accepting `+` signs**: `"+44100"` parses as `44100`
  unless ASCII-digit-only validation is enforced.
- **`str::trim()` accepting Unicode whitespace**: non-breaking spaces (`\u{00A0}`) are
  trimmed by `trim()`, whereas ASCII protocol fields usually intend `trim_ascii()`.
- **Zero-value entries bypassing empty-list fallbacks**: e.g. `"0/0/0"` producing a
  non-empty parsed list that flips a fallback-allow check into rejecting all valid values.
- **Duplicate tokens and trailing/leading delimiters**: `"1||2"`, `"|2"`, `"2|"`, `"2|2"`.
- **Wrapper pass-throughs**: test wrapper methods (e.g. `Config::parsed_items()` and
  `Config::supports_item()`) end-to-end against `None` and `Some(...)`, never only
  the underlying free function.

### Types, Constructors & `serde`
- **`#[non_exhaustive]` with `pub` fields + `Deserialize`**: callers can deserialize or
  mutate invalid field values (such as `0` or out-of-range fields) that constructors reject.
- **Derived JSON representations**: verify BOTH round-trip deserialization AND extra
  required wire fields (e.g. an explicit discriminator or default tag field) that
  `Deserialize` ignores.
  Note that `serde_derive` automatically defaults missing JSON object keys to `None`
  for `Option<T>` fields without `deserialize_with`; `#[serde(default)]` on such
  `Option<T>` fields is redundant (record as a Cleanup Note if caught by mutation).
- **Extreme valid constructor values**: `1`, `u32::MAX`, empty slices, zero capacity.

### Numeric Conversions, Slices & Buffers
- **Exact saturation thresholds**: include exact boundary quotients (e.g. `u64::MAX / 3`,
  `u64::MAX / 4`, `u64::MAX / 6`, `u64::MAX / 8`, `(u64::MAX - 16)..=u64::MAX`),
  `i64::MIN..=i64::MAX`, and `u32::MAX` multipliers.
- **Unaligned or sub-unit byte slices**: pushing lengths `< align_bytes()` or not a
  multiple of `align_bytes()` can leave unreachable "ghost bytes" counted in byte budgets
  while invisible to sample-indexed range queries.
- **Sub-range extraction**: test strict sub-ranges (`first < from < to < end`),
  cross-piece slices, out-of-bounds queries (`from < first`, `to > end`), and verify exact
  byte contents rather than length alone.
- **Buffer tail isolation & parameterized panic boundaries**: verify oversized output
  buffers leave tail sentinels untouched; test undersized output buffers and misaligned
  inputs across all packing functions via `std::panic::catch_unwind`.

### Stateful Streams, Codecs & State Machines
- **Formal authorities first**: check `docs/dev/verification/` (TLA+, Lean 4, Kani) before
  treating any state-machine edge behavior as a defect.
- **Multi-frame batches & trailing `finish()`**: parse and check EVERY frame in a batch
  (sync, non-zero rate/depth codes, sequential frame numbers, header CRC-8, frame CRC-16),
  never only frame 0; never mask missing header codes with synthetic metadata headers.
- **Full protocol code tables & multi-byte encodings**: generate all rate/block-size code
  families (e.g. standard table, kHz code 12, Hz code 13, 10Hz code 14) and streams long
  enough to cross multi-byte UTF-8 thresholds (`>= 0x80`).
- **Exact state-derived boundary steps (`VER-004`, `VER-015`)**: Do not rely on uniform random
  deltas alone to hit half-open or inclusive thresholds. Add explicit generator actions that
  target exact state-derived boundaries on the first write (e.g., `now == expires_at`,
  `seq == next_seq + capacity`, `len == MAX_LEN`, `in_flight == max_in_flight`, and `limit - 1`
  vs `limit`).
- **Post-error state pollution**: injecting invalid/unaligned calls mid-stream must not
  corrupt buffered state or sequence counters.
- **Post-`finish()` calls without `reset()`**: check whether calling `push()` after
  `finish()` violates framing invariants (both after a short tail frame and after an empty
  `finish() -> Ok(None)`).

---

## 2. Private Law Worksheet

Fill this out privately before proposing laws (do not paste raw labels into chat):

```markdown
### L<N> <short name>

- Examples: <concrete cases with source file:line>
- What varies, what stays: <inputs that vary vs. rule deciding output>
- Law: For every <domain>, <promise>.
- Domain edges: <where the domain stops>
- New case: <an input absent from docs/tests with its predicted result>
- Dynamics: <state transitions, or "none: pure function">
- Constraints: <invariants holding at every checkpoint>
- Boundary conditions: <edges getting explicit generators or constructed histories>
- Authority: <file:line, formal model, spec section, or developer decision + date>
- Backing: stated | observed | open
- Rival: <plausible alternative rule>
- Witness: <valid history where Law and Rival disagree>
- Checkpoint: <exact step where the contract owes the observation>
```

---

## 3. Persisted Temporary-Copy Mutation Gap Check (`VER-006`)

Do not hand-roll ad-hoc mutation loops, and **do not read the Python source of `run_rust_gap_check.py`** — the core config contract is documented below (`verifier_file_regex` and `skip_copy` use safe defaults; run `--init-example` only if needed). Use the bundled generic runner
[../scripts/run_rust_gap_check.py](../scripts/run_rust_gap_check.py) with a persisted
JSON config at `<scratch>/gap_check_<spot>.json`:

```bash
# 1. Generate a starter config
python3 <skill-dir>/scripts/run_rust_gap_check.py \
  --init-example <scratch>/gap_check_<spot>.json

# 2. Run strict VER-006 gap check and persist both text and JSON logs
python3 <skill-dir>/scripts/run_rust_gap_check.py \
  --config <scratch>/gap_check_<spot>.json \
  --json-out <scratch>/gap_check_run_r1.json \
  2>&1 | tee <scratch>/gap_check_run_r1.log
```

### Mandatory `VER-006` Anti-Pollution & Classification Guards

The runner enforces six hard invariants:
1. **Single-threaded attribution (`--test-threads=1`)**: Baseline/unit runs pass `-- --test-threads=1` and mutant runs pass `-- --test-threads=1 --nocapture`, so the failing test, checkpoint tag (`TS1[div_ceil]`), and `tests/...:<line>` match one thread.
2. **`.proptest-regressions` restore**: Snapshots `tests/<test_bin>.proptest-regressions` and `regression_files` before mutating and restores them in `finally`.
3. **100% GREEN baseline gate**: Aborts (exit `1`) if baseline tests (`test_filters` + `crate_unit_tests`) are RED.
4. **Strict `count == 1` edits**: Mutants matching `0` or `>= 2` times fail as `unreached/skipped`.
5. **7-category outcome classification**: Separates compile errors, timeouts (`timeout_sec`, default `60s`), runtime panics, and untagged assertions from `assertion failure` kills (`killed_by=<test> -> <checkpoint>`).
6. **Per-test `UNCOVERED` gate (exit `2`)**: Every `proptest!` in `test_bin` MUST kill >=1 mutant (unless `allow_uncovered: true`).

### Minimal JSON Config Example

Include `"workspace_root"` for multi-crate Cargo workspaces; omit it for single-crate repos.

```json
{
  "harness_root": "<abs-path-to-scratch>/verify-<slug>",
  "workspace_root": "<optional-abs-path-to-cargo-workspace-root>",
  "repo_crate": "<abs-path-to-target-crate>",
  "copy_dir": "crate-copy",
  "cargo_toml": "Cargo.toml",
  "target_dir": "<abs-path-to-target-dir>",
  "test_bin": "<spot>_verifier",
  "test_filters": [],
  "expected_tests": [],
  "allow_uncovered": false,
  "crate_unit_tests": ["module::tests"],
  "regression_files": ["tests/<spot>_verifier.proptest-regressions"],
  "checkpoint_regex": "([A-Z]+[0-9]+[a-z]?\\[[^\\]]+\\])",
  "timeout_sec": 60,
  "baseline_timeout_sec": 120,
  "patches": [
    {
      "label": "FIX_V1",
      "file": "src/lib.rs",
      "find": "old_unique_block",
      "replace": "new_minimal_fix"
    }
  ],
  "mutants": [
    {
      "id": "M01_off_by_one",
      "file": "src/lib.rs",
      "find": "x > 0",
      "replace": "x > 1",
      "intent": "reject boundary x == 1"
    }
  ]
}
```
