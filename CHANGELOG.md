# Changelog

## Unreleased

### New features

- Add multi-crate Cargo workspace support (`workspace_root`) and per-test `UNCOVERED` coverage enforcement to `run_rust_gap_check.py`.
- Add `verifier_baseline.py` (`record` and `compare`) to detect unauthorized verifier weakening, lowered `ProptestConfig::with_cases` budgets, added `prop_assume!` or `#[ignore]`/`#[allow(...)]` attributes, and unreviewed `mod model` edits across resolution rounds.
- Add optional structured `Proposed Executable Mutants (JSON)` blocks to the review report template so escaping mutants proposed during review can be merged directly into `gap_check_<spot>.json`.
- Add a dual-crate Rust seed workspace and deterministic regression suite under `evals/` covering multi-crate mutation gap checks, `UNCOVERED` enforcement, process-group timeout cleanup, and anti-weakening baseline verification.

### Improvements

- Enforce byte and line budgets in `validate_skill_pack.py` (`SKILL.md` body `<= 24,000` bytes and `<= 400` lines, `description <= 1,024` characters, single supporting document `<= 16,000` bytes, per-stage core reference bundle `<= 29,243` bytes), verify backtick code-span skill paths, and check `shared/` to `skills/` SHA-256 sync parity by default.
- Require single-file reads and section-by-section reading of long reports across all four `SKILL.md` files to prevent tool-output truncation on Claude Code and Antigravity.
- Document coordinator orchestration, blind-review isolation, single-thread fallback, and headless Stop Point handling in `verification-loop/SKILL.md`.
- Disable Python bytecode generation (`sys.dont_write_bytecode`) across all helper scripts and return exit code `3` when required external tools (`cargo` or `git`) are unavailable.
- Bound the `verification-explore` fix-history `git log` command with `--max-count=50` so it complies with bounded-output pre-tool hooks.
- Require historical fix-commit mutation replay (`VER-006`), non-vacuous premise reach for filtered or conditional assertions (`VER-015`), and explicit counter-example reachability labels (`reproduced`, `reachable at shipped settings`, `model-only`) in `checklist.md` and `glossary.md`.

### Bug fixes

- `run_rust_gap_check.py` now parses failing test names from Rust `libtest`'s trailing `failures:` summary block under `--nocapture` instead of reporting `unknown_test`.
- `run_rust_gap_check.py` no longer allows Cargo incremental builds to reuse stale mutated `.rlib` artifacts when copying crates or running back-to-back mutations within the same second.
- `run_rust_gap_check.py` now runs `cargo test` in an isolated process group and terminates the entire group on timeout so orphan compiler or test processes do not remain running.
