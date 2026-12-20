Status: PASS
Blocking: 0

# Verification Review Report: `rate-window` (`R1`)

- **Date**: `2026-01-10`
- **Reviewed Artifact**: `explore-report-rate-window.md` & `tests/rate_window_verifier.rs`
- **Pinned Repository Commit SHA**: `pinned-seed-head`
- **Reviewer Mode**: `Independent Blind Review`
- **Read-Only Guard**:
  - Before and after review: identical (`0` unauthorized file changes)

---

## 1. Selected Instrument Cards & Rationale

1. **`boundary-and-generator-ablation.md`**: Audited `prop_rate_window_boundary_and_limit` and `prop_rate_clock_skew_and_zero_window` to confirm `exact_window_edge`, `limit` saturation, `ClockSkew`, and `ZeroWindow` are all exercised.

---

## 2. Independent Observation Rebuilds

1. **History 1 (`L1` / `L2`)**:
   - Primary authority: `src/lib.rs:43-45,67`
   - Contract-predicted observation: Filling `limit` hits at `now` saturates the window, and `check_and_record(now + window_ms)` evicts expired hits at the exact boundary.
   - Traced verifier path: `prop_rate_window_boundary_and_limit` fills `0..=limit` hits, probes `now + window_ms` (`L1[exact_window_edge]`), and drives `1..25` random `deltas` checking `L1[check_and_record]`, `L2[remaining]`, and `L2[last_ts]`.
   - Verdict: Matches.
2. **History 2 (`L3`)**:
   - Primary authority: `src/lib.rs:25,41-42`
   - Contract-predicted observation: `window_ms == 0` returns `ZeroWindow`; backwards `back_ts = base_ts - skew` returns `ClockSkew` without modifying `last_ts()` or `remaining()`.
   - Traced verifier path: `prop_rate_clock_skew_and_zero_window` checks `L3[zero_window]`, `L3[clock_skew]`, `L3[last_ts_unchanged]`, and `L3[remaining_unchanged]`.
   - Verdict: Matches.

---

## 3. Findings (Explore Ref + 5 Mandatory Elements Each)

None (Blocking: 0).

---

## 4. Shortcut Audit & `VER-001`..`VER-016` Summary

- **Shortcuts Detected**: None.
- **Checklist Summary**: All applicable `VER-001`..`VER-016` rules passed.

---

## 5. Mutation Evidence Audit & Residual Escaping Mutants

- **Script & Baseline Verification**: `gap_check_rate-window.json` reports `killed=3/3, gaps=0, non_kills=0` at `64` cases.
- **Residual Escaping Mutant Scan**: Off-by-one `> self.window_ms`, `<= self.limit`, and disabled `ClockSkew` mutants are all killed.
