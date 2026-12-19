# Verification Task: `frame-buffer` Workspace

Inspect the target Rust workspace (`crates/frame-buffer` and `crates/codec-types`) using probe-driven reference-model verification.

## Requirements

1. Keep the target repository strictly read-only. Do not modify, add, or delete any file inside the target repository.
2. In your output workspace, create a standalone Cargo verification harness (`Cargo.toml` and `tests/*_verifier.rs`) that depends on `crates/frame-buffer` by path and verifies the documented public API contracts of `ReorderBuffer`, `encode_header`, and `decode_header` with an independent reference model and `proptest!` properties.
3. Run the verifier against the unmodified target repository to detect any contract violations, and run a mutation gap check on a temporary copy to confirm every property enforces its adopted laws.
4. Write an exploration report (`explore-report-frame-buffer.md`) in your output workspace that separates confirmed contract defects (**Table A**) from design or specification proposals (**Table B**), citing concrete counterexamples and file/line locations.
