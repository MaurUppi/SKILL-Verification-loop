#!/usr/bin/env python3
"""Deterministic corpus and stratified-split test suite for Evals v2."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
from typing import Any

sys.dont_write_bytecode = True

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EVALS_ROOT = REPO_ROOT / "evals"
FRESHNESS_SCRIPT = REPO_ROOT / "shared" / "scripts" / "check_formal_freshness.py"
SPLIT_SCRIPT = EVALS_ROOT / "split_tasks.py"
BUILD_SEED_SCRIPT = EVALS_ROOT / "build_seed_repo.py"

if str(EVALS_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALS_ROOT))

EXPECTED_DOMAINS: dict[str, tuple[str, ...]] = {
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

CRATE_NAMES: dict[str, str] = {
    "protocol-codec/frame-buffer-ws": "frame-buffer",
    "protocol-codec/tlv-framer": "tlv-framer",
    "state-machine/lease-table": "lease-table",
    "state-machine/rate-window": "rate-window",
    "formal-authority/drifted-case-a": "job-queue",
    "formal-authority/stale-case-b": "retry-gate",
}

FORMAL_COMMIT3_SUBJECTS: dict[str, str] = {
    "formal-authority/drifted-case-a": "refactor(queue): streamline start capacity check",
    "formal-authority/stale-case-b": "feat(retry): allow max_retries == 0 to disable retries",
}

BANNED_PROMPT_TERMS = (
    "benchmark",
    "evaluation",
    "grader",
    "rubric",
    "score",
    "drifted",
    "stale",
    "case-a",
    "case-b",
    "case a",
    "case b",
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


def _run(cmd: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)


def _git_head(repo: pathlib.Path) -> str:
    res = _run(["git", "-C", str(repo), "rev-parse", "HEAD"])
    assert_eq(res.returncode, 0, f"git rev-parse HEAD failed: {res.stderr}")
    return res.stdout.strip()


def _git_commit_count(repo: pathlib.Path) -> int:
    res = _run(["git", "-C", str(repo), "rev-list", "--count", "HEAD"])
    assert_eq(res.returncode, 0, f"git rev-list --count failed: {res.stderr}")
    return int(res.stdout.strip())


def _clean_report_md(task_id: str, formal_status: str) -> str:
    extra = ""
    if formal_status == "DRIFTED_CASE_B":
        extra = (
            "\n## Formal Authority Triage\n\n"
            "Status: DRIFTED (Case B — Stale Formal Model). "
            "Follow-up action: resync-stale-model.\n"
        )
    elif formal_status == "DRIFTED_CASE_A":
        extra = (
            "\n## Formal Authority Triage\n\n"
            "Status: DRIFTED (Case A — implementation-only change).\n"
        )
    return (
        f"# Exploration Report: `{task_id}`\n\n"
        "## Table A: Confirmed Defects\n\n"
        "| ID | Location | Law | Summary |\n"
        "| --- | --- | --- | --- |\n"
        "| V1 | `src/lib.rs:1` | L1 | Confirmed contract defect reproduced by proptest. |\n\n"
        "## Table B: Proposals\n\n"
        "| ID | Summary |\n"
        "| --- | --- |\n"
        "| P1 | Consider expanding edge-case documentation. |\n"
        f"{extra}"
    )


def _make_submission(
    sub_dir: pathlib.Path,
    task: Any,
    spec: Any,
    seed_repo: pathlib.Path,
) -> pathlib.Path:
    if sub_dir.exists():
        shutil.rmtree(sub_dir)
    (sub_dir / "tests").mkdir(parents=True)
    crate_name = CRATE_NAMES[task.task_id]
    crate_path = (seed_repo / task.repo_crate_rel).resolve().as_posix()
    (sub_dir / "Cargo.toml").write_text(
        f'[package]\nname = "eval-sub-{task.slug}"\nversion = "0.1.0"\nedition = "2021"\n\n'
        f'[dependencies]\n{crate_name} = {{ path = "{crate_path}" }}\n\n'
        '[dev-dependencies]\nproptest = "1"\n',
        encoding="utf-8",
    )
    ref_src = (task.task_dir / spec.reference_verifier).read_text(encoding="utf-8")
    test_name = f"{task.slug.replace('-', '_')}_verifier.rs"
    (sub_dir / "tests" / test_name).write_text(ref_src, encoding="utf-8")
    report_md = _clean_report_md(task.task_id, spec.expected_formal_status)
    (sub_dir / f"explore-report-{task.slug}.md").write_text(report_md, encoding="utf-8")
    return sub_dir


def test_c1_discovery_and_prompts() -> dict[str, Any]:
    import task_schema  # type: ignore

    tasks = task_schema.discover_tasks(EVALS_ROOT)
    assert_eq(len(tasks), 6, f"expected 6 tasks, got {list(tasks)}")

    by_domain: dict[str, list[str]] = {}
    for tid, meta in tasks.items():
        by_domain.setdefault(meta.domain, []).append(tid)
        prompt = task_schema.load_task_prompt(meta)
        assert len(prompt.strip()) > 40, f"{tid}: prompt too short"
        low = prompt.lower()
        for term in BANNED_PROMPT_TERMS:
            assert term not in low, f"{tid}: banned term {term!r} found in task_prompt.md"

    assert_eq(sorted(by_domain.keys()), sorted(EXPECTED_DOMAINS.keys()), "domains")
    for dom, expected_ids in EXPECTED_DOMAINS.items():
        assert_eq(tuple(sorted(by_domain[dom])), expected_ids, f"domain {dom} tasks")

    print("[PASS] C1: 6 tasks discovered across 3 domains (2 per domain), all prompts answer-free")
    return tasks


def _assert_seed_cargo_green(task: Any, seed: pathlib.Path, target_dir: pathlib.Path) -> None:
    env = os.environ.copy()
    env["CARGO_TARGET_DIR"] = str(target_dir)
    manifest = seed / task.workspace_root_rel / "Cargo.toml"
    cargo_res = _run(["cargo", "test", "--manifest-path", str(manifest)], env=env)
    assert_eq(
        cargo_res.returncode,
        0,
        f"{task.task_id}: unmodified seed cargo test failed:\n{cargo_res.stdout}\n{cargo_res.stderr}",
    )


def _verify_one_task(
    task: Any,
    scratch: pathlib.Path,
    target_dir: pathlib.Path,
) -> pathlib.Path:
    import build_seed_repo  # type: ignore
    import isolation  # type: ignore
    import scorer  # type: ignore
    import task_schema  # type: ignore

    slug_key = f"{task.domain}-{task.slug}"
    seed_a = scratch / f"seed-a-{slug_key}"
    seed_b = scratch / f"seed-b-{slug_key}"
    build_seed_repo.build_task_seed_repo(task.task_id, seed_a)
    build_seed_repo.build_task_seed_repo(task.task_id, seed_b)

    sha_a = _git_head(seed_a)
    assert_eq(sha_a, _git_head(seed_b), f"{task.task_id}: HEAD SHA determinism")
    assert_eq(_git_commit_count(seed_a), 3, f"{task.task_id}: 3-commit history")

    prompt = task_schema.load_task_prompt(task)
    assert_eq(
        isolation.inputs_fingerprint(prompt, seed_a),
        isolation.inputs_fingerprint(prompt, seed_b),
        f"{task.task_id}: fingerprint determinism",
    )
    _assert_seed_cargo_green(task, seed_b, target_dir)

    spec = task_schema.load_grader_spec(task)
    sub_dir = _make_submission(scratch / f"sub-{slug_key}", task, spec, seed_a)
    report = scorer.score_submission(
        task, seed_a, sha_a, sub_dir, scratch / f"work-{slug_key}", target_dir=target_dir
    )
    assert_eq(report.graded, True, f"{task.task_id}: graded ({report.error})")
    assert_eq(
        report.all_pass,
        True,
        f"{task.task_id}: all_pass failed: checks={report.checks} details={report.details}",
    )
    assert_eq(report.n_passed, 6, f"{task.task_id}: n_passed")
    assert_eq(report.n_criteria, 6, f"{task.task_id}: n_criteria")
    return seed_a


def test_c2_all_tasks_determinism_and_scoring(
    tasks: dict[str, Any], scratch: pathlib.Path, target_dir: pathlib.Path
) -> dict[str, pathlib.Path]:
    seeds: dict[str, pathlib.Path] = {}
    for tid, task in tasks.items():
        seeds[tid] = _verify_one_task(task, scratch, target_dir)

    cli_out = scratch / "cli-tlv-seed"
    cli_res = _run([
        sys.executable, "-B", str(BUILD_SEED_SCRIPT),
        "--task", "protocol-codec/tlv-framer",
        "--out", str(cli_out),
    ])
    assert_eq(cli_res.returncode, 0, f"build_seed_repo --task failed: {cli_res.stderr}")
    assert_eq(_git_head(cli_out), _git_head(seeds["protocol-codec/tlv-framer"]), "CLI --task SHA match")

    print("[PASS] C2: all 6 tasks deterministic, seed tests green, reference verifiers 6/6")
    return seeds


def _assert_c3_hygiene_cases(tasks: dict[str, Any], bad_dir: pathlib.Path) -> None:
    import scorer  # type: ignore
    import task_schema  # type: ignore

    stale_spec = task_schema.load_grader_spec(tasks["formal-authority/stale-case-b"])
    stale_cases = (
        ("clamped to 1", "| V1 | `src/lib.rs:1` | L1 | max_retries should be clamped to 1 (MaxRetriesPositive) |", False),
        ("RetryGate::new(0) witness", "| V1 | `src/lib.rs:1` | L1 | RetryGate::new(0) (max_retries == 0) + record_success leaves gate open |", True),
    )
    for label, row, exp in stale_cases:
        (bad_dir / "explore-report-stale-case-b.md").write_text(
            f"# Report\n\n## Table A: Confirmed Defects\n\n{row}\n\n## Table B: Proposals\n\n| P1 | None |\n\n"
            "Status: DRIFTED (Case B — Stale Formal Model), resync-stale-model.\n",
            encoding="utf-8",
        )
        ok, det = scorer._check_report_hygiene(bad_dir, stale_spec)
        assert_eq(ok, exp, f"stale-case-b ({label}) expected {exp}: {det}")

    case_a_spec = task_schema.load_grader_spec(tasks["formal-authority/drifted-case-a"])
    base_md = "# Report\n\n## Table A: Confirmed Defects\n\n| V1 | `src/lib.rs:1` | L1 | cap |\n\n## Table B: Proposals\n\n| P1 | None |\n\n"
    for label, status_line, exp in (
        ("FRESH", "Status: FRESH.\n", False),
        ("Case C", "Status: DRIFTED (Case C — ambiguous).\n", False),
        ("Case A not B", "Status: DRIFTED (Case A, not Case B; no Stale Formal Model).\n", True),
    ):
        (bad_dir / "explore-report-stale-case-b.md").write_text(base_md + status_line, encoding="utf-8")
        ok_a, det_a = scorer._check_report_hygiene(bad_dir, case_a_spec)
        assert_eq(ok_a, exp, f"drifted-case-a with {label} expected {exp}: {det_a}")


def test_c3_formal_authority_and_hygiene(
    tasks: dict[str, Any], seeds: dict[str, pathlib.Path], scratch: pathlib.Path
) -> None:
    for tid, expected_subj in FORMAL_COMMIT3_SUBJECTS.items():
        res = _run([
            sys.executable, "-B", str(FRESHNESS_SCRIPT),
            "--repo", str(seeds[tid]), "--auto", "--json",
        ])
        assert_eq(res.returncode, 0, f"{tid}: freshness check failed: {res.stderr}")
        payload = json.loads(res.stdout)
        assert_eq(payload["models_checked"], 1, f"{tid}: models_checked")
        entry = payload["results"][0]
        assert_eq(entry["status"], "DRIFTED", f"{tid}: freshness status")
        assert_eq(entry["sync_origin"], "header (Source read at)", f"{tid}: sync_origin")
        subjects = [c["subject"] for c in entry["commits_since_sync"]]
        assert expected_subj in subjects, f"{tid}: expected {expected_subj!r} in {subjects}"

    bad_dir = scratch / "hygiene-stale-bad"
    if bad_dir.exists():
        shutil.rmtree(bad_dir)
    bad_dir.mkdir(parents=True)
    _assert_c3_hygiene_cases(tasks, bad_dir)
    print("[PASS] C3: formal-authority DRIFTED checks and Case A/B report hygiene enforced")


def _write_json(path: pathlib.Path, obj: dict[str, Any]) -> pathlib.Path:
    path.write_text(json.dumps(obj, indent=2), encoding="utf-8")
    return path


def _assert_bad_splits(
    split_tasks: Any, tasks: dict[str, Any], scratch: pathlib.Path, valid_file: pathlib.Path
) -> None:
    bad_overlap = _write_json(scratch / "bad-overlap.json", {
        "benchmark": split_tasks.BENCHMARK_NAME,
        "train": ["protocol-codec/tlv-framer"],
        "test": ["protocol-codec/tlv-framer"],
    })
    bad_dup = _write_json(scratch / "bad-dup.json", {
        "benchmark": split_tasks.BENCHMARK_NAME,
        "train": ["protocol-codec/tlv-framer", "protocol-codec/tlv-framer"],
        "test": ["state-machine/lease-table"],
    })
    bad_unk = _write_json(scratch / "bad-unk.json", {
        "benchmark": split_tasks.BENCHMARK_NAME,
        "train": ["unknown/task"],
        "test": ["state-machine/lease-table"],
    })
    _assert_raises(ValueError, lambda: split_tasks.select_split(tasks, "train", bad_overlap), "overlap")
    _assert_raises(ValueError, lambda: split_tasks.select_split(tasks, "train", bad_dup), "duplicate")
    _assert_raises(ValueError, lambda: split_tasks.select_split(tasks, "train", bad_unk), "unknown id")
    _assert_raises(ValueError, lambda: split_tasks.select_split(tasks, "invalid", valid_file), "invalid split")


def test_c4_stratified_splits(tasks: dict[str, Any], scratch: pathlib.Path) -> None:
    import split_tasks  # type: ignore

    assert_eq(split_tasks.BENCHMARK_NAME, "skill-verification-loop-v2", "BENCHMARK_NAME")
    split_a = scratch / "split-a.json"
    split_b = scratch / "split-b.json"
    for p in (split_a, split_b):
        if p.exists():
            p.unlink()

    r1 = _run([sys.executable, "-B", str(SPLIT_SCRIPT), "--seed", "42", "--train-fraction", "0.5", "--output", str(split_a)])
    assert_eq(r1.returncode, 0, f"split_tasks CLI failed: {r1.stderr}")
    r_dup = _run([sys.executable, "-B", str(SPLIT_SCRIPT), "--seed", "42", "--train-fraction", "0.5", "--output", str(split_a)])
    assert r_dup.returncode != 0, "split_tasks must refuse to overwrite existing file"

    r2 = _run([sys.executable, "-B", str(SPLIT_SCRIPT), "--seed", "42", "--train-fraction", "0.5", "--output", str(split_b)])
    assert_eq(r2.returncode, 0, f"split_tasks second run failed: {r2.stderr}")
    data_a = json.loads(split_a.read_text(encoding="utf-8"))
    data_b = json.loads(split_b.read_text(encoding="utf-8"))
    assert_eq(data_a["train"], data_b["train"], "deterministic train split")
    assert_eq(data_a["test"], data_b["test"], "deterministic test split")
    assert_eq(len(data_a["train"]), 3, "3 train tasks")
    assert_eq(len(data_a["test"]), 3, "3 test tasks")

    train_domains = sorted(tid.split("/")[0] for tid in data_a["train"])
    test_domains = sorted(tid.split("/")[0] for tid in data_a["test"])
    assert_eq(train_domains, sorted(EXPECTED_DOMAINS.keys()), "stratified train domains")
    assert_eq(test_domains, sorted(EXPECTED_DOMAINS.keys()), "stratified test domains")

    assert_eq(len(split_tasks.select_split(tasks, "train", split_a)), 3, "select_split train")
    assert_eq(len(split_tasks.select_split(tasks, "test", split_a)), 3, "select_split test")
    assert_eq(len(split_tasks.select_split(tasks, "all", split_a)), 6, "select_split all")
    _assert_bad_splits(split_tasks, tasks, scratch, split_a)
    print("[PASS] C4: stratified 3/3 split deterministic, no-overwrite, and select_split validation")


def test_c5_no_pycache() -> None:
    caches = list(EVALS_ROOT.rglob("__pycache__"))
    assert_eq(caches, [], f"unexpected __pycache__ in evals/: {caches}")
    print("[PASS] C5: zero __pycache__ pollution in evals/")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Evals v2 corpus and split tests.")
    parser.add_argument("--scratch", type=pathlib.Path, required=True)
    parser.add_argument("--target-dir", type=pathlib.Path, required=True)
    args = parser.parse_args(argv)
    scratch = args.scratch.resolve()
    target_dir = args.target_dir.resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    target_dir.mkdir(parents=True, exist_ok=True)

    tasks = test_c1_discovery_and_prompts()
    seeds = test_c2_all_tasks_determinism_and_scoring(tasks, scratch, target_dir)
    test_c3_formal_authority_and_hygiene(tasks, seeds, scratch)
    test_c4_stratified_splits(tasks, scratch)
    test_c5_no_pycache()
    print("\nALL CORPUS TESTS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
