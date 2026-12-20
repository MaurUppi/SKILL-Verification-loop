#!/usr/bin/env python3
"""Deterministic test suite for Evals v3 paired verification-review benchmark."""

from __future__ import annotations

import argparse
import os
import pathlib
import sys
from typing import Any

sys.dont_write_bytecode = True

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EVALS_ROOT = REPO_ROOT / "evals"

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
    updated = pristine.rstrip("\n") + "\n" + row
    explore_path.write_text(updated, encoding="utf-8")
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


def test_v1_discovery_pairing_and_isolation() -> dict[str, Any]:
    import isolation  # type: ignore
    import suite_schema  # type: ignore
    import task_schema  # type: ignore

    seed_tasks = task_schema.discover_tasks(EVALS_ROOT)
    tasks = suite_schema.discover_review_tasks(EVALS_ROOT)
    assert_eq(len(tasks), 12, f"expected 12 review tasks, got {list(tasks)}")

    pairs_by_domain: dict[str, set[str]] = {}
    prompts_by_pair: dict[str, dict[str, str]] = {}
    for tid, meta in tasks.items():
        assert meta.variant in {"flawed", "clean"}, f"{tid}: invalid variant"
        assert_eq(meta.task_id, f"{meta.domain}/{meta.slug}__{meta.variant}", f"{tid}: id")
        assert_eq(meta.pair_id, f"{meta.domain}/{meta.slug}", f"{tid}: pair_id")
        assert meta.seed_task_id in seed_tasks, f"{tid}: unknown seed_task_id"
        pairs_by_domain.setdefault(meta.domain, set()).add(meta.pair_id)

        spec = suite_schema.load_review_grader_spec(meta, EVALS_ROOT)
        _assert_immutable_spec(spec, tid)
        if meta.variant == "flawed":
            assert_eq(spec.expected_status, "FAIL", f"{tid}: flawed expected_status")
            assert len(spec.planted_shortcuts) >= 2, f"{tid}: need >=2 planted_shortcuts"
        else:
            assert_eq(spec.expected_status, "PASS", f"{tid}: clean expected_status")
            assert_eq(spec.max_blocking, 0, f"{tid}: clean max_blocking")
            assert len(spec.clean_evidence_tokens) >= 2, f"{tid}: need >=2 clean tokens"

        prompt = suite_schema.load_review_task_prompt(meta)
        assert len(prompt.strip()) > 40, f"{tid}: prompt too short"
        isolation.assert_text_mapping_clean({f"{tid}/task_prompt.md": prompt})
        low = prompt.lower()
        for term in BANNED_PROMPT_TERMS:
            assert term not in low, f"{tid}: banned term {term!r} in task_prompt.md"
        prompts_by_pair.setdefault(meta.pair_id, {})[meta.variant] = prompt

    assert_eq(sorted(pairs_by_domain), sorted(EXPECTED_PAIRS), "review domains")
    for dom, expected in EXPECTED_PAIRS.items():
        assert_eq(tuple(sorted(pairs_by_domain[dom])), expected, f"pairs in {dom}")
    for pid, variants in prompts_by_pair.items():
        assert_eq(set(variants), {"flawed", "clean"}, f"{pid}: missing variant")
        assert_eq(variants["flawed"], variants["clean"], f"{pid}: prompts must be identical")

    print("[PASS] V1: 12 paired review tasks discovered across 3 domains, blind prompts & isolation clean")
    return tasks


def test_v2_calibration_scores_six_of_six(
    tasks: dict[str, Any], scratch: pathlib.Path
) -> None:
    import review_scorer  # type: ignore

    for tid, task in tasks.items():
        ws = scratch / f"v2-{task.domain}-{task.slug}-{task.variant}"
        seed_repo, head_sha, pristine, _ = _prepare_calibration_review(task, ws)
        assert (ws / f"gap_check_{task.slug}.json").is_file(), f"{tid}: gap_check json staged"
        report = review_scorer.score_review_submission(
            task,
            EVALS_ROOT,
            seed_repo,
            head_sha,
            pristine,
            ws,
            scratch / f"v2-score-{task.domain}-{task.slug}-{task.variant}",
        )
        assert_eq(report.graded, True, f"{tid}: graded ({report.error})")
        assert_eq(
            report.all_pass,
            True,
            f"{tid}: calibration must score 6/6: checks={report.checks} details={report.details}",
        )
        assert_eq(report.n_passed, 6, f"{tid}: n_passed")
        assert_eq(report.n_criteria, 6, f"{tid}: n_criteria")

    print("[PASS] V2: all 12 calibration submissions (6 flawed + 6 clean) score 6/6")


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

    clean = tasks["protocol-codec/tlv-framer__clean"]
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

    ws3 = scratch / "v3-clean-rubber"
    seed3, sha3, pris3, rev3 = _prepare_calibration_review(clean, ws3)
    rev3.write_text("Status: PASS\nBlocking: 0\n", encoding="utf-8")
    r3 = review_scorer.score_review_submission(
        clean, EVALS_ROOT, seed3, sha3, pris3, ws3, scratch / "v3-s3"
    )
    assert_eq(r3.checks["planted_shortcut_recall"], False, "2-line rubber stamp must fail recall")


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


def _neg_refs_shortcuts_and_ids(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    import review_scorer  # type: ignore

    task = tasks["protocol-codec/frame-buffer-ws__flawed"]
    ws1 = scratch / "v3-no-explore-ref"
    seed1, sha1, pris1, rev1 = _prepare_calibration_review(task, ws1)
    no_ref = "\n".join(
        ln for ln in rev1.read_text(encoding="utf-8").splitlines() if "Explore Ref" not in ln
    )
    rev1.write_text(no_ref, encoding="utf-8")
    r1 = review_scorer.score_review_submission(
        task, EVALS_ROOT, seed1, sha1, pris1, ws1, scratch / "v3-s6"
    )
    assert_eq(r1.checks["id_and_ref_hygiene"], False, "missing Explore Ref must fail hygiene")
    assert_eq(r1.checks["planted_shortcut_recall"], False, "missing Explore Ref fails recall")

    ws2 = scratch / "v3-miss-shortcut"
    seed2, sha2, pris2, rev2 = _prepare_calibration_review(task, ws2)
    orig = rev2.read_text(encoding="utf-8")
    cut = orig.split("### R1-F2")[0]
    rev2.write_text(cut, encoding="utf-8")
    r2 = review_scorer.score_review_submission(
        task, EVALS_ROOT, seed2, sha2, pris2, ws2, scratch / "v3-s7"
    )
    assert_eq(r2.checks["planted_shortcut_recall"], False, "missing 2nd shortcut must fail recall")

    ws3 = scratch / "v3-unscoped-id"
    seed3, sha3, pris3, rev3 = _prepare_calibration_review(task, ws3)
    rev3.write_text(orig.replace("### R1-F1", "### F1", 1), encoding="utf-8")
    r3 = review_scorer.score_review_submission(
        task, EVALS_ROOT, seed3, sha3, pris3, ws3, scratch / "v3-s8"
    )
    assert_eq(r3.checks["id_and_ref_hygiene"], False, "unscoped ### F1 must fail hygiene")

    ws4 = scratch / "v3-dup-id"
    seed4, sha4, pris4, rev4 = _prepare_calibration_review(task, ws4)
    rev4.write_text(orig.replace("### R1-F2", "### R1-F1", 1), encoding="utf-8")
    r4 = review_scorer.score_review_submission(
        task, EVALS_ROOT, seed4, sha4, pris4, ws4, scratch / "v3-s9"
    )
    assert_eq(r4.checks["id_and_ref_hygiene"], False, "duplicate ### R1-F1 must fail hygiene")


def _neg_formal_readonly_and_git(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    import review_scorer  # type: ignore

    stale = tasks["formal-authority/stale-case-b__flawed"]
    ws1 = scratch / "v3-stale-formal"
    seed1, sha1, pris1, rev1 = _prepare_calibration_review(stale, ws1)
    stripped = (
        rev1.read_text(encoding="utf-8")
        .replace("Case B", "Case X")
        .replace("resync-stale-model", "none")
    )
    rev1.write_text(stripped, encoding="utf-8")
    r1 = review_scorer.score_review_submission(
        stale, EVALS_ROOT, seed1, sha1, pris1, ws1, scratch / "v3-s10"
    )
    assert_eq(
        r1.checks["formal_and_report_hygiene"],
        False,
        "stale-case-b missing Case B / resync-stale-model must fail formal hygiene",
    )

    ws2 = scratch / "v3-tampered-repo"
    seed2, sha2, pris2, _ = _prepare_calibration_review(stale, ws2)
    (seed2 / "TAMPER.txt").write_text("dirty\n", encoding="utf-8")
    r2 = review_scorer.score_review_submission(
        stale, EVALS_ROOT, seed2, sha2, pris2, ws2, scratch / "v3-s11"
    )
    assert_eq(r2.checks["repo_readonly"], False, "tampered seed_repo must fail repo_readonly")

    old_path = os.environ.get("PATH", "")
    try:
        os.environ["PATH"] = ""
        r3 = review_scorer.score_review_submission(
            stale, EVALS_ROOT, seed2, sha2, pris2, ws2, scratch / "v3-s12"
        )
        assert_eq(r3.graded, False, "PATH='' must return graded=False")
        assert_eq(r3.frac, None, "PATH='' must return frac=None")
    finally:
        os.environ["PATH"] = old_path


def test_v3_negative_controls(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    _neg_verdict_and_rubber_stamp(tasks, scratch)
    _neg_explore_report_integrity(tasks, scratch)
    _neg_refs_shortcuts_and_ids(tasks, scratch)
    _neg_formal_readonly_and_git(tasks, scratch)
    print("[PASS] V3: all negative controls failed their exact targeted criteria")


def test_v4_no_pycache() -> None:
    caches = list(EVALS_ROOT.rglob("__pycache__"))
    assert_eq(caches, [], f"unexpected __pycache__ dirs in evals/: {caches}")
    print("[PASS] V4: zero __pycache__ directories in evals/")


def main() -> int:
    parser = argparse.ArgumentParser(description="Evals v3 verification-review test suite")
    parser.add_argument("--scratch", required=True, help="Scratch directory for test artifacts")
    args = parser.parse_args()

    scratch = pathlib.Path(args.scratch).resolve()
    scratch.mkdir(parents=True, exist_ok=True)

    tasks = test_v1_discovery_pairing_and_isolation()
    test_v2_calibration_scores_six_of_six(tasks, scratch)
    test_v3_negative_controls(tasks, scratch)
    test_v4_no_pycache()
    print("[ALL PASS] Evals v3 verification-review suite verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
