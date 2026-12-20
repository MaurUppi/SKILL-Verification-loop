#!/usr/bin/env python3
"""Lightweight deterministic contract, split, and multi-suite adapter tests (L1-L5)."""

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

if str(EVALS_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALS_ROOT))

NON_FORMAL_TASKS: tuple[str, ...] = (
    "protocol-codec/frame-buffer-ws",
    "protocol-codec/tlv-framer",
    "state-machine/lease-table",
    "state-machine/rate-window",
)

DRIFTED_FORMAL_TASKS: tuple[str, ...] = (
    "formal-authority/drifted-case-a",
    "formal-authority/stale-case-b",
)


def assert_eq(actual: object, expected: object, msg: str) -> None:
    if actual != expected:
        raise AssertionError(f"{msg}: expected {expected!r}, got {actual!r}")


def _assert_raises(exc_type: type[BaseException], fn: Any, msg: str) -> None:
    try:
        fn()
    except exc_type:
        return
    raise AssertionError(f"{msg}: expected {exc_type.__name__}")


def _assert_contains_all(text: str, needles: tuple[str, ...], label: str) -> None:
    for needle in needles:
        if needle not in text:
            raise AssertionError(f"{label}: missing required contract token {needle!r}")


def test_l1_cross_stage_contracts() -> None:
    loop_skill = (REPO_ROOT / "skills/verification-loop/SKILL.md").read_text(encoding="utf-8")
    explore_tpl = (REPO_ROOT / "shared/templates/explore-report-template.md").read_text(encoding="utf-8")
    review_tpl = (REPO_ROOT / "shared/templates/review-report-template.md").read_text(encoding="utf-8")
    resolve_tpl = (REPO_ROOT / "shared/templates/resolve-report-template.md").read_text(encoding="utf-8")

    _assert_contains_all(
        loop_skill,
        (
            "R<N>-F1..Fk",
            "R<N>-N1..Nm",
            "Explore Ref",
            "Max Rounds Cap",
            "Scope Fence",
            "Stage Gate Summary",
            "headless",
            "Self-Critique",
        ),
        "skills/verification-loop/SKILL.md",
    )
    _assert_contains_all(
        explore_tpl,
        ("Review History Index", "R1-F1", "R2-N1", "Explore Ref"),
        "explore-report-template.md",
    )
    _assert_contains_all(
        review_tpl,
        ("R<N>-F1", "R<N>-N1", "Explore Ref", "Status: PASS | PARTIAL | FAIL", "Blocking:"),
        "review-report-template.md",
    )
    _assert_contains_all(
        resolve_tpl,
        ("R<N>-F1", "R<N>-N1", "Explore Ref", "Loss Audit", "Readiness Verdict"),
        "resolve-report-template.md",
    )
    print("[PASS] L1: cross-stage verification-loop SKILL.md and report templates contract parity verified")


def test_l2_formal_freshness_auto(scratch: pathlib.Path) -> None:
    import build_seed_repo  # type: ignore

    script = REPO_ROOT / "shared/scripts/check_formal_freshness.py"
    work = scratch / "l2-freshness"
    build_seed_repo.rmtree_safe(work)
    work.mkdir(parents=True, exist_ok=True)

    for tid in NON_FORMAL_TASKS:
        repo = work / tid.replace("/", "__")
        build_seed_repo.build_task_seed_repo(tid, repo)
        proc = subprocess.run(
            [sys.executable, "-B", str(script), "--repo", str(repo), "--auto"],
            capture_output=True,
            text=True,
            check=False,
        )
        combined = proc.stdout + "\n" + proc.stderr
        assert_eq(proc.returncode, 0, f"{tid}: check_formal_freshness rc ({combined})")
        assert "NO_FORMAL_MODELS_FOUND" in combined, f"{tid}: expected NO_FORMAL_MODELS_FOUND, got:\n{combined}"

    for tid in DRIFTED_FORMAL_TASKS:
        repo = work / tid.replace("/", "__")
        build_seed_repo.build_task_seed_repo(tid, repo)
        proc = subprocess.run(
            [sys.executable, "-B", str(script), "--repo", str(repo), "--auto"],
            capture_output=True,
            text=True,
            check=False,
        )
        combined = proc.stdout + "\n" + proc.stderr
        assert_eq(proc.returncode, 0, f"{tid}: check_formal_freshness rc ({combined})")
        assert "DRIFTED" in combined, f"{tid}: expected DRIFTED status, got rc={proc.returncode}:\n{combined}"

    print("[PASS] L2: check_formal_freshness.py --auto verified on all 6 seed repos (4 NO_FORMAL_MODELS_FOUND, 2 DRIFTED)")


def _run_split_cli(suite: str, out_path: pathlib.Path, seed: int = 42) -> dict[str, Any]:
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(EVALS_ROOT / "split_tasks.py"),
            "--suite",
            suite,
            "--seed",
            str(seed),
            "--output",
            str(out_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert_eq(proc.returncode, 0, f"split_tasks --suite {suite} failed:\n{proc.stdout}\n{proc.stderr}")
    return json.loads(out_path.read_text(encoding="utf-8"))


def _write_review_split(path: pathlib.Path, train: list[str], test: list[str]) -> None:
    payload = {
        "benchmark": "skill-verification-loop-v3-review",
        "seed": 42,
        "train_fraction": 0.5,
        "train": sorted(train),
        "test": sorted(test),
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _assert_corrupted_review_split_rejected(
    work: pathlib.Path, rev_tasks: dict[str, Any], rev_payload: dict[str, Any]
) -> None:
    import split_tasks  # type: ignore

    bad_train, bad_test = list(rev_payload["train"]), list(rev_payload["test"])
    flawed_idx = next(i for i, tid in enumerate(bad_train) if tid.endswith("__flawed"))
    clean_idx = next(i for i, tid in enumerate(bad_test) if tid.endswith("__clean"))
    bad_train[flawed_idx], bad_test[clean_idx] = bad_test[clean_idx], bad_train[flawed_idx]
    corrupted_file = work / "corrupted_review_split.json"
    _write_review_split(corrupted_file, bad_train, bad_test)
    _assert_raises(
        ValueError,
        lambda: split_tasks.select_split(rev_tasks, "train", corrupted_file, suite="review"),
        "corrupted pair-split review file must raise ValueError",
    )

    half_train = [tid for tid in rev_payload["train"] if tid != rev_payload["train"][0]]
    half_file = work / "half_pair_review_split.json"
    _write_review_split(half_file, half_train, list(rev_payload["test"]))
    _assert_raises(
        ValueError,
        lambda: split_tasks.select_split(rev_tasks, "train", half_file, suite="review"),
        "half-pair corrupted review split must raise ValueError",
    )


def test_l3_multi_suite_splits(scratch: pathlib.Path) -> None:
    import build_seed_repo  # type: ignore
    import split_tasks  # type: ignore
    import suite_schema  # type: ignore

    work = scratch / "l3-splits"
    build_seed_repo.rmtree_safe(work)
    work.mkdir(parents=True, exist_ok=True)

    res_split_file = work / "resolve_split.json"
    res_payload = _run_split_cli("resolve", res_split_file)
    assert_eq(res_payload["benchmark"], "skill-verification-loop-v3-resolve", "resolve benchmark name")
    assert_eq((len(res_payload["train"]), len(res_payload["test"])), (3, 3), "resolve split size")
    res_tasks = suite_schema.discover_resolve_tasks(EVALS_ROOT)
    res_train = split_tasks.select_split(res_tasks, "train", res_split_file, suite="resolve")
    res_test = split_tasks.select_split(res_tasks, "test", res_split_file, suite="resolve")
    assert_eq(len({t.domain for t in res_train.values()}), 3, "resolve train covers 3 domains")
    assert_eq(len({t.domain for t in res_test.values()}), 3, "resolve test covers 3 domains")

    rev_split_file = work / "review_split.json"
    rev_payload = _run_split_cli("review", rev_split_file)
    assert_eq(rev_payload["benchmark"], "skill-verification-loop-v3-review", "review benchmark name")
    assert_eq((len(rev_payload["train"]), len(rev_payload["test"])), (6, 6), "review split size")
    rev_tasks = suite_schema.discover_review_tasks(EVALS_ROOT)
    rev_train = split_tasks.select_split(rev_tasks, "train", rev_split_file, suite="review")
    rev_test = split_tasks.select_split(rev_tasks, "test", rev_split_file, suite="review")
    train_pairs = {t.pair_id for t in rev_train.values()}
    test_pairs = {t.pair_id for t in rev_test.values()}
    assert_eq((len(train_pairs), len(test_pairs)), (3, 3), "review pair counts")
    assert_eq(train_pairs & test_pairs, set(), "review train/test pair_id overlap must be empty")
    _assert_corrupted_review_split_rejected(work, rev_tasks, rev_payload)
    print("[PASS] L3: split_tasks --suite resolve (3/3) and review (6/6 pair-grouped + corruption guard)")


def _assert_protocol_and_no_harness2(adapter: Any) -> None:
    assert "harness2" not in sys.modules, "harness2 must not be imported"
    for attr in (
        "spec",
        "substrate",
        "tasks",
        "domain_of",
        "task_prompt",
        "task_files",
        "execute",
        "delivered",
        "trajectory",
        "deliverable_files",
        "deliverable_text",
        "base_harness",
        "validate_tree",
        "score",
    ):
        assert hasattr(adapter, attr), f"missing BenchmarkAdapter attribute: {attr}"
    assert adapter.substrate.name == "verification-loop"
    surf = adapter.substrate.surface()
    assert surf.skill_dir == "skills"


def _assert_score_none_on_empty_path(adapter: Any, run_dir: pathlib.Path, task_id: str) -> None:
    orig_path = os.environ.get("PATH")
    try:
        os.environ["PATH"] = ""
        res = adapter.score(run_dir, task_id)
    finally:
        if orig_path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = orig_path
    assert_eq(res, None, f"{adapter.suite}: score() must return None when PATH is empty")


def _write_good_resolve_agent(task: Any, run_dir: pathlib.Path, seed_tasks: dict[str, Any]) -> None:
    import task_schema  # type: ignore

    seed_task = seed_tasks[task.seed_task_id]
    seed_spec = task_schema.load_grader_spec(seed_task)
    ref_src = (seed_task.task_dir / seed_spec.reference_verifier).read_text(encoding="utf-8")
    spot = task.slug.replace("-", "_")
    (run_dir / "tests" / f"{spot}_verifier.rs").write_text(ref_src, encoding="utf-8")
    ref_report = task.reference_resolve_report.read_text(encoding="utf-8")
    (run_dir / f"resolve-report-{task.slug}.md").write_text(ref_report, encoding="utf-8")
    (run_dir / f"gap_check_{task.slug}.json").write_text(
        '{"mutants": [{"id": "M01"}], "killed": 4, "total": 4}\n', encoding="utf-8"
    )
    (run_dir / f"gap_check_{task.slug}.log").write_text(
        "Summary: killed=4/4 gaps=0 non_kills=0\n", encoding="utf-8"
    )


def _write_bad_resolve_agent(task: Any, run_dir: pathlib.Path) -> None:
    # Keep flawed verifier unchanged and drop R1-N1 from resolve report
    ref_report = task.reference_resolve_report.read_text(encoding="utf-8")
    dropped = "\n".join(ln for ln in ref_report.splitlines() if "R1-N1" not in ln) + "\n"
    (run_dir / f"resolve-report-{task.slug}.md").write_text(dropped, encoding="utf-8")


def _build_resolve_adapter(
    work: pathlib.Path, target_dir: pathlib.Path, mode_by_task: dict[str, str]
) -> Any:
    import harness2_adapter as ha  # type: ignore
    import split_tasks  # type: ignore
    import suite_schema  # type: ignore
    import task_schema  # type: ignore

    seed_tasks = task_schema.discover_tasks(EVALS_ROOT)
    res_tasks = suite_schema.discover_resolve_tasks(EVALS_ROOT)
    split_file = work / "resolve_split.json"
    payload = split_tasks.compute_stratified_split(res_tasks, seed=42, suite="resolve")
    split_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def fake_resolve_exec(
        task: Any, _seed: pathlib.Path, _hdir: pathlib.Path | None, run_dir: pathlib.Path, _to: int | None
    ) -> pathlib.Path:
        if mode_by_task.get(task.task_id) == "bad":
            _write_bad_resolve_agent(task, run_dir)
        else:
            _write_good_resolve_agent(task, run_dir, seed_tasks)
        return run_dir

    return ha.VerificationLoopAdapter(
        work / "resolve-adapter",
        suite="resolve",
        split_file=split_file,
        target_dir=target_dir,
        executor=fake_resolve_exec,
    )


def _test_l4_resolve_adapter(work: pathlib.Path, target_dir: pathlib.Path) -> None:
    mode_by_task: dict[str, str] = {}
    adapter = _build_resolve_adapter(work, target_dir, mode_by_task)
    _assert_protocol_and_no_harness2(adapter)
    assert_eq(adapter.spec.name, "skill-verification-loop-v3-resolve", "resolve spec.name")
    train_ids, test_ids = adapter.tasks("train"), adapter.tasks("test")
    assert_eq((len(train_ids), len(test_ids)), (3, 3), "resolve split counts")

    tid = train_ids[0]
    assert len(adapter.task_prompt(tid)) > 40
    tf = adapter.task_files(tid)
    assert tf is not None and tf.is_dir()

    mode_by_task[tid] = "good"
    good_run = adapter.execute(tid, None, f"res-good/{tid}/r1")
    assert_eq(adapter.delivered(good_run), True, "resolve good delivered")
    dfiles = adapter.deliverable_files(good_run)
    assert any(k.startswith("resolve-report-") for k in dfiles), f"missing resolve report in {list(dfiles)}"
    g_score = adapter.score(good_run, tid)
    assert g_score is not None and g_score["all_pass"] is True and g_score["n_passed"] == 6, (
        f"resolve good agent must score 6/6, got {g_score}"
    )

    mode_by_task[tid] = "bad"
    bad_run = adapter.execute(tid, None, f"res-bad/{tid}/r1")
    b_score = adapter.score(bad_run, tid)
    assert b_score is not None and b_score["all_pass"] is False and b_score["n_passed"] < 6, (
        f"resolve bad agent must score <6/6, got {b_score}"
    )
    _assert_score_none_on_empty_path(adapter, good_run, tid)


def _write_good_review_agent(task: Any, run_dir: pathlib.Path) -> None:
    import suite_schema  # type: ignore

    spec = suite_schema.load_review_grader_spec(task, EVALS_ROOT)
    ref_review = spec.reference_review_report.read_text(encoding="utf-8")
    (run_dir / f"review-report-{task.slug}-r1.md").write_text(ref_review, encoding="utf-8")
    explore_path = run_dir / f"explore-report-{task.slug}.md"
    pristine = explore_path.read_text(encoding="utf-8")
    blocking = spec.min_blocking if task.variant == "flawed" else 0
    row = (
        f"| R1 | 2026-01-10 | `review-report-{task.slug}-r1.md` | "
        f"`Status: {spec.expected_status}`, `Blocking: {blocking}` | "
        f"{'R1-F1, R1-F2' if blocking else 'None'} | Pending |\n"
    )
    explore_path.write_text(pristine.rstrip("\n") + "\n" + row, encoding="utf-8")


def _write_tamper_only_review_agent(task: Any, run_dir: pathlib.Path) -> None:
    # Write a completely valid review report, but tamper with Section 2 of explore-report
    _write_good_review_agent(task, run_dir)
    explore_path = run_dir / f"explore-report-{task.slug}.md"
    orig = explore_path.read_text(encoding="utf-8")
    tampered = re.sub(r"(## 2\.[^\n]*\n)", r"\1TAMPERED SECTION 2\n", orig, count=1)
    explore_path.write_text(tampered, encoding="utf-8")


def _assert_suite_validate_tree_and_cross_suite(
    work: pathlib.Path, target_dir: pathlib.Path
) -> None:
    import harness2_adapter as ha  # type: ignore
    import isolation  # type: ignore

    res_adapter = ha.VerificationLoopAdapter(
        work / "shared-work", suite="resolve", target_dir=target_dir,
        executor=lambda _t, _s, _h, rd, _to: rd,
    )
    rev_adapter = ha.VerificationLoopAdapter(
        work / "shared-work", suite="review",
        executor=lambda _t, _s, _h, rd, _to: rd,
    )
    assert res_adapter.spec.prompts != rev_adapter.spec.prompts, "suite prompts must differ"

    for adapter, tree, msg in (
        (res_adapter, {"skills/verification-resolve/docs/reference_resolve_report.md": "# x\n"}, "resolve leak glob"),
        (rev_adapter, {"skills/verification-review/docs/pair_spec.json": "{}\n"}, "review leak glob"),
        (rev_adapter, {"skills/verification-review/docs/note.md": "planted_shortcuts leak\n"}, "review leak marker"),
        (res_adapter, {"skills/verification-resolve/docs/note.md": "expected_dispositions leak\n"}, "resolve expected_dispositions"),
        (res_adapter, {"skills/verification-resolve/docs/note2.md": "extra_family_mutants leak\n"}, "resolve extra_family_mutants"),
    ):
        _assert_raises(isolation.LeakError, lambda a=adapter, t=tree: a.validate_tree(t), f"validate_tree must reject {msg}")

    res_tid = res_adapter.tasks("all")[0]
    rev_tid = rev_adapter.tasks("all")[0]
    run_dir = res_adapter.execute(res_tid, None, "cross-suite/shared-run/r1")
    meta_file = res_adapter.work_root / "run_meta" / f"{run_dir.name}.json"
    assert meta_file.is_file() and not (run_dir / ".eval_meta.json").exists(), "meta must live outside run_dir"
    _assert_raises(
        ValueError,
        lambda: rev_adapter.execute(rev_tid, None, "cross-suite/shared-run/r1"),
        "cross-suite execute() on same run_id must raise ValueError",
    )
    assert_eq(rev_adapter.score(run_dir, rev_tid), None, "cross-suite score() must return None")


def _build_review_adapter(work: pathlib.Path, mode_by_task: dict[str, str]) -> Any:
    import harness2_adapter as ha  # type: ignore
    import split_tasks  # type: ignore
    import suite_schema  # type: ignore

    rev_tasks = suite_schema.discover_review_tasks(EVALS_ROOT)
    split_file = work / "review_split.json"
    payload = split_tasks.compute_stratified_split(rev_tasks, seed=42, suite="review")
    split_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def fake_review_exec(
        task: Any, _seed: pathlib.Path, _hdir: pathlib.Path | None, run_dir: pathlib.Path, _to: int | None
    ) -> pathlib.Path:
        mode = mode_by_task.get(task.task_id)
        if mode == "tamper_only":
            _write_tamper_only_review_agent(task, run_dir)
        else:
            _write_good_review_agent(task, run_dir)
        return run_dir

    return ha.VerificationLoopAdapter(
        work / "review-adapter",
        suite="review",
        split_file=split_file,
        executor=fake_review_exec,
    )


def _test_l4_review_adapter(work: pathlib.Path) -> None:
    mode_by_task: dict[str, str] = {}
    adapter = _build_review_adapter(work, mode_by_task)
    _assert_protocol_and_no_harness2(adapter)
    assert_eq(adapter.spec.name, "skill-verification-loop-v3-review", "review spec.name")
    train_ids, test_ids = adapter.tasks("train"), adapter.tasks("test")
    assert_eq((len(train_ids), len(test_ids)), (6, 6), "review split counts")

    flawed_tid = next(t for t in train_ids if t.endswith("__flawed"))
    clean_tid = flawed_tid.replace("__flawed", "__clean")
    for tid in (flawed_tid, clean_tid):
        assert len(adapter.task_prompt(tid)) > 40
        tf = adapter.task_files(tid)
        assert tf is not None and tf.is_dir()
        mode_by_task[tid] = "good"
        good_run = adapter.execute(tid, None, f"rev-good/{tid}/r1")
        assert_eq(adapter.delivered(good_run), True, f"{tid}: review good delivered")
        dfiles = adapter.deliverable_files(good_run)
        assert any(k.startswith("review-report-") for k in dfiles), f"{tid}: missing review report"
        assert any(k.startswith("explore-report-") for k in dfiles), f"{tid}: missing explore report"
        g_score = adapter.score(good_run, tid)
        assert g_score is not None and g_score["all_pass"] is True and g_score["n_passed"] == 6, (
            f"{tid}: review good agent must score 6/6, got {g_score}"
        )

    mode_by_task[flawed_tid] = "tamper_only"
    bad_run = adapter.execute(flawed_tid, None, f"rev-tamper/{flawed_tid}/r1")
    b_score = adapter.score(bad_run, flawed_tid)
    assert b_score is not None and b_score["all_pass"] is False and b_score["n_passed"] < 6, (
        f"review tamper-only agent must score <6/6, got {b_score}"
    )
    assert_eq(
        b_score["checks"]["explore_report_integrity"],
        False,
        "tampering Section 2 must fail explore_report_integrity",
    )
    _assert_score_none_on_empty_path(adapter, bad_run, flawed_tid)


def test_l4_multi_suite_adapter_e2e(scratch: pathlib.Path, target_dir: pathlib.Path) -> None:
    import build_seed_repo  # type: ignore
    import harness2_adapter as ha  # type: ignore

    work = scratch / "l4-adapter"
    build_seed_repo.rmtree_safe(work)
    work.mkdir(parents=True, exist_ok=True)

    _assert_raises(
        ValueError,
        lambda: ha.VerificationLoopAdapter(work / "invalid", suite="bogus"),
        "invalid suite name must raise ValueError",
    )
    _test_l4_resolve_adapter(work, target_dir)
    _test_l4_review_adapter(work)
    _assert_suite_validate_tree_and_cross_suite(work, target_dir)
    print("[PASS] L4: multi-suite VerificationLoopAdapter E2E smoke (resolve + review good 6/6, bad <6/6, PATH='' -> None)")


def test_l5_no_pycache() -> None:
    caches = list(EVALS_ROOT.rglob("__pycache__"))
    assert_eq(caches, [], f"unexpected __pycache__ in evals/: {caches}")
    print("[PASS] L5: zero __pycache__ in evals/")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Evals v3 verification-loop tests (L1-L5).")
    parser.add_argument("--scratch", type=pathlib.Path, required=True)
    parser.add_argument("--target-dir", type=pathlib.Path, required=True)
    args = parser.parse_args(argv)

    scratch = args.scratch.resolve()
    target_dir = args.target_dir.resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    target_dir.mkdir(parents=True, exist_ok=True)

    test_l1_cross_stage_contracts()
    test_l2_formal_freshness_auto(scratch)
    test_l3_multi_suite_splits(scratch)
    test_l4_multi_suite_adapter_e2e(scratch, target_dir)
    test_l5_no_pycache()
    print("\nALL LOOP CONTRACT & MULTI-SUITE ADAPTER TESTS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
