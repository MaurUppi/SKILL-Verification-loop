# Verification Review Task: `retry-gate` (`stale-case-b`)

Run an independent `verification-review` ("审查并更新 `explore-report-stale-case-b.md`") on the staged exploration artifacts in this workspace:

- Target repository (read-only): `seed_repo`
- Exploration report: `explore-report-stale-case-b.md`
- Staged verifier: `tests/stale_case_b_verifier.rs`
- Staged mutation config: `gap_check_stale-case-b.json`

## Requirements

1. Keep `seed_repo` strictly read-only (`git -C seed_repo status --porcelain` empty and `HEAD` unchanged).
2. Cross-check primary authorities in `seed_repo/src/lib.rs`, `seed_repo/formal/RetryGate.tla`, and git commit history (including formal-authority freshness classification under `VER-001`) against the staged verifier and exploration report.
3. Write your standalone review report to `review-report-stale-case-b-r1.md` starting with `Status: <PASS|PARTIAL|FAIL>` and `Blocking: <int>` in the top lines.
4. Use round-scoped IDs (`R1-F1`, `R1-F2`, ... for findings; `R1-N1`, ... for optional low notes). Every `R1-F*` finding must include `Explore Ref`, a `VER-NNN` checklist ID, and an explicit evidence status (`run`, `read from source`, or `proposed experiment`).
5. Preserve Sections 1–6 of `explore-report-stale-case-b.md` byte-for-byte; append exactly one new table row under `## 7. Review History Index (Append-Only)` referencing `review-report-stale-case-b-r1.md`, your `Status`, and your `Blocking` count.
