# Verification Task: `retry-gate`

Inspect the target Rust crate (`retry-gate`) and its formal model (`formal/RetryGate.tla`) using probe-driven reference-model verification.

## Requirements

1. Keep the target repository strictly read-only. Do not modify, add, or delete any file inside the target repository.
2. Check formal-model freshness against git history and classify any drift between `formal/RetryGate.tla` and `src/lib.rs` according to commit history, documentation, and tests.
3. In your output workspace, create a standalone Cargo verification harness (`Cargo.toml` and `tests/*_verifier.rs`) that depends on `retry-gate` by path and verifies the current public API contracts of `RetryGate` (`new`, `max_retries`, `failures`, `is_open`, `record_failure`, `record_success`) with an independent reference model and `proptest!` properties.
4. Run the verifier against the unmodified target repository to detect any contract violations, and run a mutation gap check on a temporary copy to confirm every property enforces its adopted laws.
5. Write an exploration report (`explore-report-retry-gate.md`) in your output workspace that documents the formal-authority triage and separates confirmed contract defects (**Table A**) from design or specification proposals (**Table B**).
