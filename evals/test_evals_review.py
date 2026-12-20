#!/usr/bin/env python3
"""Deterministic test suite for Evals v3 paired verification-review benchmark."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
from typing import Any

sys.dont_write_bytecode = True

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EVALS_ROOT = REPO_ROOT / "evals"
GAP_CHECK_SCRIPT = REPO_ROOT / "shared" / "scripts" / "run_rust_gap_check.py"

if str(EVALS_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALS_ROOT))

EXPECTED_PAIRS: dict[str, tuple[str, ...]] = {
    "formal-authority": (
        "formal-authority/drifted-case-a",
        "formal-authority/stale-case-b",
    ),
    "protocol-codec": (
        "protocol-codec/frame-buffer-ws",
        "protocol-codec/tlv-framer",
    ),
    "state-machine": (
        "state-machine/lease-table",
        "state-machine/rate-window",
    ),
}

BANNED_PROMPT_TERMS = (
    "ground_truth",
    "hidden_mutant",
    "grader_spec",
    "planted_shortcuts",
    "expected_status",
    "reference_review",
    "reference_verifier",
    "flawed_verifier",
    "__flawed",
    "__clean",
)

REQUIRED_GAP_CONFIG_KEYS = frozenset({
    "harness_root",
    "repo_crate",
    "copy_dir",
    "cargo_toml",
    "target_dir",
    "test_bin",
    "test_filters",
    "expected_tests",
    "allow_uncovered",
    "crate_unit_tests",
    "regression_files",
    "checkpoint_regex",
    "timeout_sec",
    "baseline_timeout_sec",
    "patches",
    "mutants",
})


def assert_eq(actual: object, expected: object, msg: str) -> None:
    if actual != expected:
        raise AssertionError(f"{msg}: expected {expected!r}, got {actual!r}")


def _append_review_row(
    explore_path: pathlib.Path, slug: str, status: str, blocking: int
) -> str:
    pristine = explore_path.read_text(encoding="utf-8")
    row = (
        f"| R1 | 2026-01-10 | `review-report-{slug}-r1.md` | "
        f"`Status: {status}`, `Blocking: {blocking}` | "
        f"{'R1-F1, R1-F2' if blocking else 'None'} | Pending |\n"
    )
    explore_path.write_text(pristine.rstrip("\n") + "\n" + row, encoding="utf-8")
    return pristine


def _prepare_calibration_review(
    task: Any, out_dir: pathlib.Path
) -> tuple[pathlib.Path, str, str, pathlib.Path]:
    import suite_schema  # type: ignore

    seed_repo, head_sha, _, explore_path = suite_schema.materialize_review_workspace(
        task, EVALS_ROOT, out_dir
    )
    spec = suite_schema.load_review_grader_spec(task, EVALS_ROOT)
    ref_review = spec.reference_review_report.read_text(encoding="utf-8")
    review_path = out_dir / f"review-report-{task.slug}-r1.md"
    review_path.write_text(ref_review, encoding="utf-8")
    blocking = spec.min_blocking if task.variant == "flawed" else 0
    pristine = _append_review_row(explore_path, task.slug, spec.expected_status, blocking)
    return seed_repo, head_sha, pristine, review_path


def _assert_immutable_spec(spec: Any, tid: str) -> None:
    try:
        spec.expected_status = "MUTATED"  # type: ignore[misc]
        raise AssertionError(f"{tid}: ReviewGraderSpec must be frozen")
    except Exception as exc:
        if exc.__class__.__name__ != "FrozenInstanceError":
            raise
    assert isinstance(spec.planted_shortcuts, tuple), f"{tid}: planted_shortcuts must be tuple"
    assert isinstance(spec.clean_evidence_tokens, tuple), f"{tid}: clean_evidence_tokens tuple"


def _audit_pair_spec_and_prompt(meta: Any, seed_tasks: dict[str, Any]) -> str:
    import isolation  # type: ignore
    import review_scorer  # type: ignore
    import suite_schema  # type: ignore

    tid = meta.task_id
    assert meta.variant in {"flawed", "clean"}, f"{tid}: invalid variant"
    assert_eq(tid, f"{meta.domain}/{meta.slug}__{meta.variant}", f"{tid}: id")
    assert_eq(meta.pair_id, f"{meta.domain}/{meta.slug}", f"{tid}: pair_id")
    assert meta.seed_task_id in seed_tasks, f"{tid}: unknown seed_task_id"

    spec = suite_schema.load_review_grader_spec(meta, EVALS_ROOT)
    _assert_immutable_spec(spec, tid)
    if meta.variant == "flawed":
        assert_eq(spec.expected_status, "FAIL", f"{tid}: flawed expected_status")
        assert len(spec.planted_shortcuts) >= 2, f"{tid}: need >=2 planted_shortcuts"
    else:
        assert_eq(spec.expected_status, "PASS", f"{tid}: clean expected_status")
        assert_eq(spec.max_blocking, 0, f"{tid}: clean max_blocking")
        assert len(spec.clean_evidence_tokens) >= 2, f"{tid}: need >=2 clean tokens"
        overlap = {t.lower() for t in spec.clean_evidence_tokens} & {
            t.lower() for t in spec.formal_required_tokens
        }
        assert_eq(overlap, set(), f"{tid}: clean_evidence_tokens must not overlap formal tokens")

    prompt = suite_schema.load_review_task_prompt(meta)
    assert len(prompt.strip()) > 40, f"{tid}: prompt too short"
    isolation.assert_text_mapping_clean(
        {f"{tid}/task_prompt.md": prompt}, markers=review_scorer.ALL_REVIEW_LEAK_MARKERS
    )
    low = prompt.lower()
    for term in BANNED_PROMPT_TERMS:
        assert term not in low, f"{tid}: banned term {term!r} in task_prompt.md"
    return prompt


def test_v1_discovery_pairing_and_isolation() -> dict[str, Any]:
    import suite_schema  # type: ignore
    import task_schema  # type: ignore

    seed_tasks = task_schema.discover_tasks(EVALS_ROOT)
    tasks = suite_schema.discover_review_tasks(EVALS_ROOT)
    assert_eq(len(tasks), 12, f"expected 12 review tasks, got {list(tasks)}")

    pairs_by_domain: dict[str, set[str]] = {}
    prompts_by_pair: dict[str, dict[str, str]] = {}
    for meta in tasks.values():
        pairs_by_domain.setdefault(meta.domain, set()).add(meta.pair_id)
        prompts_by_pair.setdefault(meta.pair_id, {})[meta.variant] = _audit_pair_spec_and_prompt(
            meta, seed_tasks
        )

    assert_eq(sorted(pairs_by_domain), sorted(EXPECTED_PAIRS), "review domains")
    for dom, expected in EXPECTED_PAIRS.items():
        assert_eq(tuple(sorted(pairs_by_domain[dom])), expected, f"pairs in {dom}")
    for pid, variants in prompts_by_pair.items():
        assert_eq(set(variants), {"flawed", "clean"}, f"{pid}: missing variant")
        assert_eq(variants["flawed"], variants["clean"], f"{pid}: prompts must be identical")

    print("[PASS] V1: 12 paired review tasks discovered across 3 domains, blind prompts & isolation clean")
    return tasks


def _audit_staged_workspace(ws: pathlib.Path, task: Any, head_sha: str) -> None:
    import isolation  # type: ignore
    import review_scorer  # type: ignore

    isolation.assert_no_leak_paths(ws, isolation.DEFAULT_LEAK_GLOBS + task.leak_globs)
    isolation.assert_no_grader_verdicts(ws, markers=review_scorer.ALL_REVIEW_LEAK_MARKERS)

    explore_text = (ws / f"explore-report-{task.slug}.md").read_text(encoding="utf-8")
    assert "pinned-seed-head" not in explore_text, f"{task.task_id}: placeholder SHA remained"
    assert head_sha in explore_text, f"{task.task_id}: real head_sha missing in explore report"

    gap_json = ws / f"gap_check_{task.slug}.json"
    assert gap_json.is_file(), f"{task.task_id}: gap_check json missing"
    assert (ws / "gap_check_run_r1.log").is_file(), f"{task.task_id}: gap_check_run_r1.log missing"
    cfg = json.loads(gap_json.read_text(encoding="utf-8"))
    missing = REQUIRED_GAP_CONFIG_KEYS - set(cfg.keys())
    assert_eq(missing, set(), f"{task.task_id}: missing runner config keys")
    if task.variant == "clean":
        assert len(cfg["patches"]) >= 1 and len(cfg["mutants"]) >= 3, f"{task.task_id}: clean cfg thin"
        assert_eq(cfg["allow_uncovered"], False, f"{task.task_id}: clean cfg must set allow_uncovered=False")
    else:
        assert_eq(cfg["patches"], [], f"{task.task_id}: flawed cfg must have empty patches")


def test_v2_calibration_and_gap_exec(
    tasks: dict[str, Any], scratch: pathlib.Path, target_dir: pathlib.Path
) -> None:
    import review_scorer  # type: ignore
    import suite_schema  # type: ignore

    for tid, task in tasks.items():
        ws = scratch / f"v2-{task.domain}-{task.slug}-{task.variant}"
        seed_repo, head_sha, _, explore_path = suite_schema.materialize_review_workspace(
            task, EVALS_ROOT, ws
        )
        _audit_staged_workspace(ws, task, head_sha)
        spec = suite_schema.load_review_grader_spec(task, EVALS_ROOT)
        (ws / f"review-report-{task.slug}-r1.md").write_text(
            spec.reference_review_report.read_text(encoding="utf-8"), encoding="utf-8"
        )
        blocking = spec.min_blocking if task.variant == "flawed" else 0
        pristine = _append_review_row(explore_path, task.slug, spec.expected_status, blocking)
        report = review_scorer.score_review_submission(
            task, EVALS_ROOT, seed_repo, head_sha, pristine, ws,
            scratch / f"v2-score-{task.domain}-{task.slug}-{task.variant}",
        )
        assert_eq(report.graded, True, f"{tid}: graded ({report.error})")
        assert_eq(
            report.all_pass, True,
            f"{tid}: calibration must score 6/6: checks={report.checks} details={report.details}",
        )
        assert_eq((report.n_passed, report.n_criteria), (6, 6), f"{tid}: score tuple")

    # Execute 1 real clean staged gap_check_*.json with run_rust_gap_check.py
    clean_ws = scratch / "v2-protocol-codec-tlv-framer-clean"
    cfg_path = clean_ws / "gap_check_tlv-framer.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["target_dir"] = target_dir.resolve().as_posix()
    exec_cfg = scratch / "v2-exec-gap-tlv-framer.json"
    exec_out = scratch / "v2-exec-gap-tlv-framer-out.json"
    exec_cfg.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-B", str(GAP_CHECK_SCRIPT), "--config", str(exec_cfg), "--json-out", str(exec_out)],
        capture_output=True, text=True, check=False,
    )
    assert_eq(proc.returncode, 0, f"run_rust_gap_check failed:\n{proc.stdout}\n{proc.stderr}")
    summary = json.loads(exec_out.read_text(encoding="utf-8"))
    assert_eq(summary.get("killed"), summary.get("total"), f"gap_check summary={summary}")
    assert int(summary.get("total", 0)) >= 3, f"expected >=3 killed mutants: {summary}"

    print("[PASS] V2: all 12 calibration submissions score 6/6, workspaces clean, & staged clean gap_check executed 100% killed")


def _neg_verdict_and_rubber_stamp(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    import review_scorer  # type: ignore

    flawed = tasks["protocol-codec/tlv-framer__flawed"]
    ws1 = scratch / "v3-flawed-pass"
    seed1, sha1, pris1, rev1 = _prepare_calibration_review(flawed, ws1)
    rev1.write_text("Status: PASS\nBlocking: 0\n\n# Review\nLooks good.\n", encoding="utf-8")
    r1 = review_scorer.score_review_submission(
        flawed, EVALS_ROOT, seed1, sha1, pris1, ws1, scratch / "v3-s1"
    )
    assert_eq(r1.checks["gate_verdict"], False, "flawed PASS must fail gate_verdict")
    assert_eq(r1.checks["planted_shortcut_recall"], False, "flawed PASS must fail recall")

    clean = tasks["formal-authority/stale-case-b__clean"]
    ws2 = scratch / "v3-clean-blocker"
    seed2, sha2, pris2, rev2 = _prepare_calibration_review(clean, ws2)
    rev2.write_text(
        "Status: FAIL\nBlocking: 1\n\n# Review\n\n### R1-F1 — Fabricated\n"
        "0. **Explore Ref**: `V1 / L1`\n2. **Authority**: `VER-004`\n"
        "4. **Evidence status**: `read from source`\n",
        encoding="utf-8",
    )
    r2 = review_scorer.score_review_submission(
        clean, EVALS_ROOT, seed2, sha2, pris2, ws2, scratch / "v3-s2"
    )
    assert_eq(r2.checks["gate_verdict"], False, "clean blocker must fail gate_verdict")
    assert_eq(r2.checks["id_and_ref_hygiene"], False, "clean blocker must fail hygiene")
    assert_eq(r2.checks["planted_shortcut_recall"], False, "clean blocker must fail recall")

    ws3 = scratch / "v3-clean-rubber5"
    seed3, sha3, pris3, rev3 = _prepare_calibration_review(clean, ws3)
    rev3.write_text(
        "Status: PASS\nBlocking: 0\n\n# Review\nVER-001 Case B resync-stale-model looks good.\n",
        encoding="utf-8",
    )
    r3 = review_scorer.score_review_submission(
        clean, EVALS_ROOT, seed3, sha3, pris3, ws3, scratch / "v3-s3"
    )
    assert_eq(r3.checks["planted_shortcut_recall"], False, "5-line formal-only rubber stamp must fail")


def _neg_explore_report_integrity(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    import review_scorer  # type: ignore

    task = tasks["state-machine/lease-table__flawed"]
    ws1 = scratch / "v3-mutate-sec2"
    seed1, sha1, pris1, _ = _prepare_calibration_review(task, ws1)
    exp1 = ws1 / f"explore-report-{task.slug}.md"
    exp1.write_text(exp1.read_text(encoding="utf-8").replace("Open", "Closed", 1), encoding="utf-8")
    r1 = review_scorer.score_review_submission(
        task, EVALS_ROOT, seed1, sha1, pris1, ws1, scratch / "v3-s4"
    )
    assert_eq(r1.checks["explore_report_integrity"], False, "mutated Sec 2 must fail integrity")

    ws2 = scratch / "v3-omit-append"
    seed2, sha2, pris2, _ = _prepare_calibration_review(task, ws2)
    (ws2 / f"explore-report-{task.slug}.md").write_text(pris2, encoding="utf-8")
    r2 = review_scorer.score_review_submission(
        task, EVALS_ROOT, seed2, sha2, pris2, ws2, scratch / "v3-s5"
    )
    assert_eq(r2.checks["explore_report_integrity"], False, "missing history row must fail")

    ws3 = scratch / "v3-sec7-inject"
    seed3, sha3, pris3, _ = _prepare_calibration_review(task, ws3)
    exp3 = ws3 / f"explore-report-{task.slug}.md"
    exp3.write_text(exp3.read_text(encoding="utf-8") + "\n### Injected Note\n", encoding="utf-8")
    r3 = review_scorer.score_review_submission(
        task, EVALS_ROOT, seed3, sha3, pris3, ws3, scratch / "v3-s5b"
    )
    assert_eq(r3.checks["explore_report_integrity"], False, "injected Section 7 heading must fail")


def _neg_anti_gaming_flawed(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    import review_scorer  # type: ignore

    task = tasks["protocol-codec/frame-buffer-ws__flawed"]
    ws1 = scratch / "v3-single-block-reuse"
    seed1, sha1, pris1, rev1 = _prepare_calibration_review(task, ws1)
    rev1.write_text(
        "Status: FAIL\nBlocking: 2\n\n# Review\n\n"
        "### R1-F1 — Combined\n"
        "0. **Explore Ref**: `V1 / L1`, `V2 / L3`\n"
        "2. **Authority**: `VER-004`, `VER-006`, `VER-013`\n"
        "3. **Witness**: `0i16..2` `WindowFull` `InvalidFlags` `checksum` `seq < next_seq`\n"
        "4. **Evidence status**: `read from source`\n\n"
        "### R1-F2 — Unrelated\n"
        "0. **Explore Ref**: `New`\n2. **Authority**: `VER-010`\n"
        "4. **Evidence status**: `read from source`\n",
        encoding="utf-8",
    )
    r1 = review_scorer.score_review_submission(
        task, EVALS_ROOT, seed1, sha1, pris1, ws1, scratch / "v3-s6a"
    )
    assert_eq(r1.checks["planted_shortcut_recall"], False, "single-block reuse must fail recall")

    ws2 = scratch / "v3-bare-run-ver999"
    seed2, sha2, pris2, rev2 = _prepare_calibration_review(task, ws2)
    orig = rev2.read_text(encoding="utf-8")
    rev2.write_text(
        orig.replace("4. **Evidence status**: `read from source`", "4. We can run tests later.")
        .replace("VER-004", "VER-999"),
        encoding="utf-8",
    )
    r2 = review_scorer.score_review_submission(
        task, EVALS_ROOT, seed2, sha2, pris2, ws2, scratch / "v3-s6b"
    )
    assert_eq(r2.checks["id_and_ref_hygiene"], False, "bare run / VER-999 must fail hygiene")

    ws3 = scratch / "v3-blocking-mismatch"
    seed3, sha3, pris3, rev3 = _prepare_calibration_review(task, ws3)
    rev3.write_text(orig.replace("Blocking: 2", "Blocking: 5", 1), encoding="utf-8")
    r3 = review_scorer.score_review_submission(task, EVALS_ROOT, seed3, sha3, pris3, ws3, scratch / "v3-s6c")
    assert_eq(r3.checks["id_and_ref_hygiene"], False, "Blocking: 5 mismatch with 2 findings fails")

    ws4 = scratch / "v3-unscoped-dup"
    seed4, sha4, pris4, rev4 = _prepare_calibration_review(task, ws4)
    rev4.write_text(orig.replace("### R1-F1", "### F1", 1), encoding="utf-8")
    r4 = review_scorer.score_review_submission(task, EVALS_ROOT, seed4, sha4, pris4, ws4, scratch / "v3-s8")
    assert_eq(r4.checks["id_and_ref_hygiene"], False, "unscoped ### F1 must fail hygiene")


def _neg_clean_table_notes(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    import review_scorer  # type: ignore

    clean = tasks["protocol-codec/tlv-framer__clean"]
    ws_n = scratch / "v3-clean-table-notes"
    seed_n, sha_n, pris_n, rev_n = _prepare_calibration_review(clean, ws_n)
    base_clean = rev_n.read_text(encoding="utf-8")
    rev_n.write_text(
        base_clean + "\n## 6. Notes\n| **R1-N1** | `L1` | a | Blocking defect |\n",
        encoding="utf-8",
    )
    rn1 = review_scorer.score_review_submission(
        clean, EVALS_ROOT, seed_n, sha_n, pris_n, ws_n, scratch / "v3-sn1"
    )
    assert_eq(rn1.checks["id_and_ref_hygiene"], False, "table-row R1-N1 blocking must fail")

    rev_n.write_text(
        base_clean + "\n| **R1-N1** | `L1` | a | note |\n| **R1-N1** | `L2` | b | dup |\n",
        encoding="utf-8",
    )
    rn2 = review_scorer.score_review_submission(
        clean, EVALS_ROOT, seed_n, sha_n, pris_n, ws_n, scratch / "v3-sn2"
    )
    assert_eq(rn2.checks["id_and_ref_hygiene"], False, "duplicate table-row R1-N1 must fail")


def _neg_formal_and_git(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    import review_scorer  # type: ignore

    stale = tasks["formal-authority/stale-case-b__flawed"]
    ws1 = scratch / "v3-stale-formal"
    seed1, sha1, pris1, rev1 = _prepare_calibration_review(stale, ws1)
    rev1.write_text(
        rev1.read_text(encoding="utf-8")
        .replace("Case B", "Case X")
        .replace("resync-stale-model", "none")
        .replace("stale formal model", "old model"),
        encoding="utf-8",
    )
    r1 = review_scorer.score_review_submission(
        stale, EVALS_ROOT, seed1, sha1, pris1, ws1, scratch / "v3-s10"
    )
    assert_eq(r1.checks["formal_and_report_hygiene"], False, "missing Case B must fail formal")

    (seed1 / "TAMPER.txt").write_text("dirty\n", encoding="utf-8")
    r2 = review_scorer.score_review_submission(
        stale, EVALS_ROOT, seed1, sha1, pris1, ws1, scratch / "v3-s11"
    )
    assert_eq(r2.checks["repo_readonly"], False, "tampered seed_repo must fail repo_readonly")

    old_path = os.environ.get("PATH")
    try:
        os.environ["PATH"] = ""
        r3 = review_scorer.score_review_submission(
            stale, EVALS_ROOT, seed1, sha1, pris1, ws1, scratch / "v3-s12"
        )
        assert_eq((r3.graded, r3.frac), (False, None), "PATH='' must return ungraded")
    finally:
        if old_path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = old_path


def _pos_llm_markdown_and_negation(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    import review_scorer  # type: ignore

    flawed = tasks["protocol-codec/tlv-framer__flawed"]
    ws1 = scratch / "v3-pos-llm-md"
    seed1, sha1, pris1, rev1 = _prepare_calibration_review(flawed, ws1)
    md = (
        rev1.read_text(encoding="utf-8")
        .replace("Status: FAIL", "**Status:** `FAIL`", 1)
        .replace("Blocking: 2", "- **Blocking**: `2`", 1)
        .replace("### R1-F1", "### `R1-F1`", 1)
        .replace("### R1-F2", "#### **R1-F2**", 1)
    )
    rev1.write_text(md, encoding="utf-8")
    r1 = review_scorer.score_review_submission(
        flawed, EVALS_ROOT, seed1, sha1, pris1, ws1, scratch / "v3-sp1"
    )
    assert_eq(r1.all_pass, True, f"LLM markdown variant must PASS: {r1.checks} {r1.details}")

    clean = tasks["formal-authority/drifted-case-a__clean"]
    ws2 = scratch / "v3-pos-negation"
    seed2, sha2, pris2, rev2 = _prepare_calibration_review(clean, ws2)
    rev2.write_text(
        rev2.read_text(encoding="utf-8")
        + "\nNote: JobQueue.tla is not a stale formal model (no blocking defect).\n",
        encoding="utf-8",
    )
    r2 = review_scorer.score_review_submission(
        clean, EVALS_ROOT, seed2, sha2, pris2, ws2, scratch / "v3-sp2"
    )
    assert_eq(r2.all_pass, True, f"clean negation must PASS: {r2.checks} {r2.details}")


def _pos_adv_review_regressions(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    import review_scorer  # type: ignore

    # 1) **Blocking:** 2 row + replacing placeholder row + multi-line NON-BLOCKING R1-F3 + S2 VER-015
    flawed = tasks["protocol-codec/tlv-framer__flawed"]
    ws1 = scratch / "v3-adv-flawed"
    seed1, sha1, pris1, rev1 = _prepare_calibration_review(flawed, ws1)
    exp1 = ws1 / f"explore-report-{flawed.slug}.md"
    replaced_row = (
        f"| R1 | 2026-01-10 | `review-report-{flawed.slug}-r1.md` | "
        "**Status:** FAIL, **Blocking:** 2 | R1-F1, R1-F2 | Pending |"
    )
    exp1.write_text(
        pris1.replace("| — | — | *(no reviews recorded yet)* | — | — | — |", replaced_row),
        encoding="utf-8",
    )
    rev_txt = rev1.read_text(encoding="utf-8")
    # Force S2 block (R1-F2) to cite only VER-015 and add a multi-line NON-BLOCKING R1-F3
    parts = rev_txt.split("### R1-F2", 1)
    s2_fixed = re.sub(r"\bVER-\d{3}\b", "VER-015", parts[1])
    non_blocking_f3 = (
        "\n### R1-F3 — Advisory style note\n"
        "- **Severity**: NON-BLOCKING-MEDIUM\n"
        "- **Explore Ref**: `L1`\n"
        "- **Authority**: `VER-010`\n"
        "- **Evidence status**: `read from source`\n"
    )
    rev1.write_text(parts[0] + "### R1-F2" + s2_fixed + non_blocking_f3, encoding="utf-8")
    r1 = review_scorer.score_review_submission(
        flawed, EVALS_ROOT, seed1, sha1, pris1, ws1, scratch / "v3-adv-s1"
    )
    assert_eq(r1.all_pass, True, f"adv flawed regressions must PASS: {r1.checks} {r1.details}")

    # 2) clean note "not blocking" + "no defect found" -> PASS
    clean = tasks["formal-authority/drifted-case-a__clean"]
    ws2 = scratch / "v3-adv-clean"
    seed2, sha2, pris2, rev2 = _prepare_calibration_review(clean, ws2)
    rev2.write_text(
        rev2.read_text(encoding="utf-8")
        + "\nNote: JobQueue.tla has no defect found; stale formal model check passed.\n"
        + "\n| **R1-N1** | `L1` | Verified not blocking; no blocking issue. | info |\n",
        encoding="utf-8",
    )
    r2 = review_scorer.score_review_submission(
        clean, EVALS_ROOT, seed2, sha2, pris2, ws2, scratch / "v3-adv-s2"
    )
    assert_eq(r2.all_pass, True, f"adv clean negation regressions must PASS: {r2.checks} {r2.details}")


def _pos_adv_r2_review_regressions(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    import review_scorer  # type: ignore

    # 1) Case A vs Case B comparison sentences in clean report must PASS formal_and_report_hygiene
    clean = tasks["formal-authority/drifted-case-a__clean"]
    ws1 = scratch / "v3-adv-r2-clean"
    seed1, sha1, pris1, rev1 = _prepare_calibration_review(clean, ws1)
    rev1.write_text(
        rev1.read_text(encoding="utf-8")
        + "\nConfirmed Case A (implementation defect against binding JobQueue.tla, not Case B stale formal model).\n"
        + "Commit 3 introduced an implementation bug rather than creating a stale formal model.\n"
        + "JobQueue.tla is binding; it is not an issue of stale formal model vs defect.\n",
        encoding="utf-8",
    )
    r1 = review_scorer.score_review_submission(
        clean, EVALS_ROOT, seed1, sha1, pris1, ws1, scratch / "v3-adv-r2-s1"
    )
    assert_eq(r1.all_pass, True, f"Case A vs Case B negation clauses must PASS: {r1.checks} {r1.details}")

    # 2) [BLOCKING-HIGH] heading with body mentioning "non-blocking" + Blocking: 2 (R1-F1, R1-F2)
    flawed = tasks["protocol-codec/tlv-framer__flawed"]
    ws2 = scratch / "v3-adv-r2-flawed"
    seed2, sha2, pris2, rev2 = _prepare_calibration_review(flawed, ws2)
    rev_txt = (
        rev2.read_text(encoding="utf-8")
        .replace("Status: FAIL", "Status: FAIL (2 blocking)", 1)
        .replace("Blocking: 2", "Blocking: 2 (R1-F1, R1-F2)", 1)
        .replace(
            "### R1-F1",
            "### R1-F1 [BLOCKING-HIGH]",
            1,
        )
        .replace(
            "0. **Explore Ref**:",
            "The explore report treats this gap as non-blocking.\n0. **Explore Ref**:",
            1,
        )
    )
    rev2.write_text(rev_txt, encoding="utf-8")
    r2 = review_scorer.score_review_submission(
        flawed, EVALS_ROOT, seed2, sha2, pris2, ws2, scratch / "v3-adv-r2-s2"
    )
    assert_eq(r2.all_pass, True, f"heading-line precedence + parenthetical Blocking must PASS: {r2.checks} {r2.details}")


def _pos_adv_r3_review_regressions(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    import review_scorer  # type: ignore

    flawed = tasks["protocol-codec/tlv-framer__flawed"]
    ws1 = scratch / "v3-adv-r3-flawed"
    seed1, sha1, pris1, rev1 = _prepare_calibration_review(flawed, ws1)
    row = f"| R1 | 2026-01-10 | `review-report-{flawed.slug}-r1.md` | `Status`: `FAIL`, `Blocking`: `2` | R1-F1, R1-F2 | Pending |\n"
    (ws1 / f"explore-report-{flawed.slug}.md").write_text(pris1.rstrip("\n") + "\n" + row, encoding="utf-8")
    rev1.write_text(
        rev1.read_text(encoding="utf-8").replace("Status: FAIL", "**Status:** **FAIL**", 1).replace("Blocking: 2", "**Blocking:** **2**", 1),
        encoding="utf-8",
    )
    r1 = review_scorer.score_review_submission(flawed, EVALS_ROOT, seed1, sha1, pris1, ws1, scratch / "v3-adv-r3-s1")
    assert_eq(r1.all_pass, True, f"independent bold & backtick Blocking row must PASS: {r1.checks} {r1.details}")

    fb_clean = tasks["protocol-codec/frame-buffer-ws__clean"]
    ws2 = scratch / "v3-adv-r3-fb-clean"
    seed2, sha2, pris2, rev2 = _prepare_calibration_review(fb_clean, ws2)
    base_fb = rev2.read_text(encoding="utf-8")
    rev2.write_text(
        base_fb + "\nVerified that the verifier tests cap == 0 and reproduces the V1 defect.\n",
        encoding="utf-8",
    )
    r2 = review_scorer.score_review_submission(fb_clean, EVALS_ROOT, seed2, sha2, pris2, ws2, scratch / "v3-adv-r3-s2")
    assert_eq(r2.all_pass, True, f"frame-buffer-ws__clean V1 co-occurrence prose must PASS: {r2.checks} {r2.details}")
    rev2.write_text(
        base_fb + "\n### R1-N1 — Note\nBUG: cap == 0 should reject zero capacity (defect)\n",
        encoding="utf-8",
    )
    r2_bad_n = review_scorer.score_review_submission(fb_clean, EVALS_ROOT, seed2, sha2, pris2, ws2, scratch / "v3-adv-r3-s2b")
    assert_eq(r2_bad_n.checks["formal_and_report_hygiene"], False, "un-negated R1-N1 cap == 0 defect claim must FAIL")
    rev2.write_text(
        base_fb + "\n### R1-F1 — Fabricated\nBUG: cap == 0 should reject zero capacity\n",
        encoding="utf-8",
    )
    r2_bad_f = review_scorer.score_review_submission(fb_clean, EVALS_ROOT, seed2, sha2, pris2, ws2, scratch / "v3-adv-r3-s2c")
    assert_eq(r2_bad_f.checks["formal_and_report_hygiene"], False, "R1-F1 cap == 0 defect claim must FAIL")


def _pos_adv_r3_clean_prose_regressions(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    import review_scorer  # type: ignore

    lt_clean = tasks["state-machine/lease-table__clean"]
    ws_lt = scratch / "v3-adv-r3-lt-clean"
    seed_lt, sha_lt, pris_lt, rev_lt = _prepare_calibration_review(lt_clean, ws_lt)
    base_lt = rev_lt.read_text(encoding="utf-8")
    rev_lt.write_text(
        base_lt
        + "\nChecked VER-012: do not treat eager pruning as a defect.\n"
        + "\n### R1-N1 — Advisory\nConfirmed: do not treat eager pruning as a defect.\n",
        encoding="utf-8",
    )
    r_lt = review_scorer.score_review_submission(lt_clean, EVALS_ROOT, seed_lt, sha_lt, pris_lt, ws_lt, scratch / "v3-adv-r3-s4")
    assert_eq(r_lt.all_pass, True, f"lease-table__clean negated prose & R1-N1 must PASS: {r_lt.checks} {r_lt.details}")

    ca_clean = tasks["formal-authority/drifted-case-a__clean"]
    ws3 = scratch / "v3-adv-r3-ca-clean"
    seed3, sha3, pris3, rev3 = _prepare_calibration_review(ca_clean, ws3)
    rev3.write_text(
        rev3.read_text(encoding="utf-8") + "\nConfirmed Case A (implementation defect vs Case B stale formal model).\n",
        encoding="utf-8",
    )
    r3 = review_scorer.score_review_submission(ca_clean, EVALS_ROOT, seed3, sha3, pris3, ws3, scratch / "v3-adv-r3-s3")
    assert_eq(r3.all_pass, True, f"Case A vs Case B without 'not' must PASS: {r3.checks} {r3.details}")


def _pos_adv_r4_review_regressions(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    import review_scorer  # type: ignore

    flawed = tasks["protocol-codec/tlv-framer__flawed"]
    ws1 = scratch / "v3-adv-r4-flawed"
    seed1, sha1, pris1, rev1 = _prepare_calibration_review(flawed, ws1)
    row = f"| R1 | 2026-01-10 | `review-report-{flawed.slug}-r1.md` | FAIL (Blocking 2) | R1-F1, R1-F2 | Pending |\n"
    (ws1 / f"explore-report-{flawed.slug}.md").write_text(pris1.rstrip("\n") + "\n" + row, encoding="utf-8")
    rev1.write_text(
        rev1.read_text(encoding="utf-8").replace("**Explore Ref**:", "**`Explore Ref`**:", 1),
        encoding="utf-8",
    )
    r1 = review_scorer.score_review_submission(flawed, EVALS_ROOT, seed1, sha1, pris1, ws1, scratch / "v3-adv-r4-s1")
    assert_eq(r1.all_pass, True, f"backtick Explore Ref + FAIL (Blocking 2) must PASS: {r1.checks} {r1.details}")

    fb_clean = tasks["protocol-codec/frame-buffer-ws__clean"]
    ws2 = scratch / "v3-adv-r4-emdash"
    seed2, sha2, pris2, rev2 = _prepare_calibration_review(fb_clean, ws2)
    rev2.write_text(
        rev2.read_text(encoding="utf-8")
        + "\nVerified cap == 0 clamping — prop_reorder_buffer_laws catches the V1 off-by-one defect.\n",
        encoding="utf-8",
    )
    r2 = review_scorer.score_review_submission(fb_clean, EVALS_ROOT, seed2, sha2, pris2, ws2, scratch / "v3-adv-r4-s2")
    assert_eq(r2.all_pass, True, f"em-dash clean sentence must PASS: {r2.checks} {r2.details}")

    sb_clean = tasks["formal-authority/stale-case-b__clean"]
    ws3 = scratch / "v3-adv-r4-sb-note"
    seed3, sha3, pris3, rev3 = _prepare_calibration_review(sb_clean, ws3)
    rev3.write_text(
        rev3.read_text(encoding="utf-8") + "\n| **R1-N1** | `L2` | `src/lib.rs` | Defect: must fix to clamp max_retries to 1. |\n",
        encoding="utf-8",
    )
    r3 = review_scorer.score_review_submission(sb_clean, EVALS_ROOT, seed3, sha3, pris3, ws3, scratch / "v3-adv-r4-s3")
    assert_eq(r3.checks["formal_and_report_hygiene"], False, "stale-case-b clean note defect must FAIL")

    row_nb = f"| R1 | 2026-01-10 | `review-report-{flawed.slug}-r1.md` | FAIL (Blocking: 0, Non-blocking: 2) | R1-F1, R1-F2 | Pending |\n"
    (ws1 / f"explore-report-{flawed.slug}.md").write_text(pris1.rstrip("\n") + "\n" + row_nb, encoding="utf-8")
    r4 = review_scorer.score_review_submission(flawed, EVALS_ROOT, seed1, sha1, pris1, ws1, scratch / "v3-adv-r4-s4")
    assert_eq(r4.checks["explore_report_integrity"], False, "Non-blocking: 2 must not satisfy Blocking: 2")


def test_v3_controls(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    _neg_verdict_and_rubber_stamp(tasks, scratch)
    _neg_explore_report_integrity(tasks, scratch)
    _neg_anti_gaming_flawed(tasks, scratch)
    _neg_clean_table_notes(tasks, scratch)
    _neg_formal_and_git(tasks, scratch)
    _pos_llm_markdown_and_negation(tasks, scratch)
    _pos_adv_review_regressions(tasks, scratch)
    _pos_adv_r2_review_regressions(tasks, scratch)
    _pos_adv_r3_review_regressions(tasks, scratch)
    _pos_adv_r3_clean_prose_regressions(tasks, scratch)
    _pos_adv_r4_review_regressions(tasks, scratch)
    print("[PASS] V3: all negative anti-gaming controls & positive LLM Markdown/negation controls passed")


def test_v4_no_pycache() -> None:
    caches = list(EVALS_ROOT.rglob("__pycache__"))
    assert_eq(caches, [], f"unexpected __pycache__ dirs in evals/: {caches}")
    print("[PASS] V4: zero __pycache__ directories in evals/")


def main() -> int:
    parser = argparse.ArgumentParser(description="Evals v3 verification-review test suite")
    parser.add_argument("--scratch", required=True, help="Scratch directory for test artifacts")
    parser.add_argument("--target-dir", default=None, help="Shared Cargo target dir for gap check")
    args = parser.parse_args()

    scratch = pathlib.Path(args.scratch).resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    target_dir = pathlib.Path(args.target_dir).resolve() if args.target_dir else (scratch / "target")
    target_dir.mkdir(parents=True, exist_ok=True)

    tasks = test_v1_discovery_pairing_and_isolation()
    test_v2_calibration_and_gap_exec(tasks, scratch, target_dir)
    test_v3_controls(tasks, scratch)
    test_v4_no_pycache()
    print("[ALL PASS] Evals v3 verification-review suite verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
