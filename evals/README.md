# E2E Evaluation & Deterministic Regression Suite

This directory holds a compact, zero-dependency dual-crate Rust Cargo workspace (`frame-buffer-ws`, ~220 LOC) and deterministic test harness designed to exercise every major capability of `SKILL-Verification-loop`:

1. **Multi-crate Cargo workspace (`workspace_root`)**: `crates/frame-buffer` inherits `edition.workspace = true` and depends on `crates/codec-types` via `path = "../codec-types"`.
2. **Historical fix commit**: `build_seed_repo.py` constructs a 3-commit git repository whose Commit 2 fixes `seq < next_seq` (`fix(buffer): reject sequence numbers below next_seq`), exercising `git log --grep=fix` and fix-commit mutation replay.
3. **Planted contract defect**: `ReorderBuffer::push` uses `offset > self.cap` instead of `offset >= self.cap`, violating its rustdoc half-open window contract `[next_seq, next_seq + capacity)` while existing unit tests pass 100%.
4. **Mutation gap & `UNCOVERED` checks**: `codec-types` (`encode_header`/`decode_header`) and `frame-buffer` (`ReorderBuffer`) provide distinct `proptest!` targets to test both semantic mutation killing and `UNCOVERED` detection.
5. **Anti-weakening baseline checks**: `verifier_baseline.py` is exercised against real verifier snapshots and simulated weakening edits (`with_cases` downgrade, added `prop_assume!`, `#[ignore]`, and `mod model` edits).

## Running the Deterministic Suite

```bash
python3 evals/run_deterministic_tests.py --scratch /path/to/scratch
```
