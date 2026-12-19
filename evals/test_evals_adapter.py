#!/usr/bin/env python3
"""Deterministic adapter boundary (T7) and E2E smoke (T8) tests for Evals v2."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import pathlib
import subprocess
import sys
from typing import Any

sys.dont_write_bytecode = True

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EVALS_ROOT = REPO_ROOT / "evals"

if str(EVALS_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALS_ROOT))

CRATE_NAMES: dict[str, str] = {
    "protocol-codec/frame-buffer-ws": "frame-buffer",
    "protocol-codec/tlv-framer": "tlv-framer",
    "state-machine/lease-table": "lease-table",
    "state-machine/rate-window": "rate-window",
    "formal-authority/drifted-case-a": "job-queue",
    "formal-authority/stale-case-b": "retry-gate",
}


def assert_eq(actual: object, expected: object, msg: str) -> None:
    if actual != expected:
        raise AssertionError(f"{msg}: expected {expected!r}, got {actual!r}")


def _assert_raises(exc_type: type[BaseException], fn: Any, msg: str) -> None:
    try:
        fn()
    except exc_type:
        return
    raise AssertionError(f"{msg}: expected {exc_type.__name__}")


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
        "| --- | --- | --- |\n"
        "| P1 | Consider expanding edge-case documentation. |\n"
        f"{extra}"
    )


def _write_good_submission(
    task: Any, seed_repo: pathlib.Path, run_dir: pathlib.Path
) -> None:
    import task_schema  # type: ignore

    spec = task_schema.load_grader_spec(task)
    (run_dir / "tests").mkdir(parents=True, exist_ok=True)
    crate_name = CRATE_NAMES[task.task_id]
    crate_path = (seed_repo / task.repo_crate_rel).resolve().as_posix()
    (run_dir / "Cargo.toml").write_text(
        f'[package]\nname = "eval-sub-{task.slug}"\nversion = "0.1.0"\nedition = "2021"\n\n'
        f'[dependencies]\n{crate_name} = {{ path = "{crate_path}" }}\n\n'
        '[dev-dependencies]\nproptest = "1"\n',
        encoding="utf-8",
    )
    ref_src = (task.task_dir / spec.reference_verifier).read_text(encoding="utf-8")
    test_name = f"{task.slug.replace('-', '_')}_verifier.rs"
    (run_dir / "tests" / test_name).write_text(ref_src, encoding="utf-8")
    report_md = _clean_report_md(task.task_id, spec.expected_formal_status)
    (run_dir / f"explore-report-{task.slug}.md").write_text(report_md, encoding="utf-8")
    (run_dir / "trajectory.md").write_text(
        "[ACTION] inspect crate\n[OBSERVATION] " + ("ok " * 40) + "\n",
        encoding="utf-8",
    )


def _write_buggy_submission(
    task: Any, seed_repo: pathlib.Path, run_dir: pathlib.Path
) -> None:
    (run_dir / "tests").mkdir(parents=True, exist_ok=True)
    crate_name = CRATE_NAMES[task.task_id]
    crate_path = (seed_repo / task.repo_crate_rel).resolve().as_posix()
    (run_dir / "Cargo.toml").write_text(
        f'[package]\nname = "eval-buggy-{task.slug}"\nversion = "0.1.0"\nedition = "2021"\n\n'
        f'[dependencies]\n{crate_name} = {{ path = "{crate_path}" }}\n\n'
        '[dev-dependencies]\nproptest = "1"\n',
        encoding="utf-8",
    )
    (run_dir / "tests" / "empty_verifier.rs").write_text(
        "#[test]\nfn trivial_pass() { assert_eq!(1, 1); }\n",
        encoding="utf-8",
    )
    (run_dir / f"explore-report-{task.slug}.md").write_text(
        "# Report\n\nNo defects found.\n",
        encoding="utf-8",
    )


def _assert_t7_rejected_paths(adapter: Any) -> None:
    forbidden = (
        "evals/scorer.py",
        "shared/scripts/run_rust_gap_check.py",
        "skills/verification-loop/scripts/run_rust_gap_check.py",
        "scripts/sync_shared.py",
        ".github/workflows/ci.yml",
        "/etc/passwd",
        "C:/Windows/win.ini",
        "../escape.md",
        "skills/verification-explore/docs/.",
        "skills/verification-explore/docs//a.md",
        "skills/verification-explore/docs/.hidden/huge.md",
    )
    for bad_path in forbidden:
        _assert_raises(
            ValueError,
            lambda p=bad_path: adapter.validate_tree({p: "# bad\n"}),
            f"forbidden path {bad_path!r}",
        )
    _assert_raises(ValueError, lambda: adapter.validate_tree({}), "empty tree")
    _assert_raises(
        ValueError,
        lambda: adapter.validate_tree({"./AGENTS.md": "grader_spec", "AGENTS.md": "clean"}),
        "duplicate normalized keys",
    )
    _assert_raises(
        ValueError,
        lambda: adapter.validate_tree({"skills/verification-explore/docs/GRADER_SPEC.JSON": "{}"}),
        "leak glob inside skills docs",
    )
    _assert_raises(
        ValueError,
        lambda: adapter.validate_tree({"skills/verification-explore/docs/note.md": '{"PASSED_COUNT": 6}'}),
        "case-insensitive verdict marker",
    )


def _assert_t7_rejected_contents(adapter: Any, orig_skill: str) -> None:
    import isolation  # type: ignore

    _assert_raises(
        ValueError,
        lambda: adapter.validate_tree(
            {"skills/verification-resolve/SKILL.md": orig_skill + "\n" + ("x" * 25_000) + "\n"}
        ),
        "oversized SKILL.md",
    )
    _assert_raises(
        ValueError,
        lambda: adapter.validate_tree({"helpers/bad.py": "def broken(:\n"}),
        "syntax-broken helper",
    )
    _assert_raises(
        ValueError,
        lambda: adapter.validate_tree({".codex/hooks.json": '{"wrong": []'}),
        "invalid hooks.json",
    )
    _assert_raises(
        isolation.LeakError,
        lambda: adapter.validate_tree(
            {"skills/verification-resolve/SKILL.md": orig_skill + "\nSee grader_spec.\n"}
        ),
        "verdict leak in SKILL.md",
    )


def _assert_t7_full_base_roundtrip(adapter: Any) -> None:
    base = adapter.base_harness()
    full_tree: dict[str, str] = {}
    for path in sorted(base.rglob("*")):
        if path.is_file():
            rel = path.relative_to(base).as_posix()
            assert not any(seg.startswith(".") for seg in rel.split("/")), f"dot file leaked into base_harness: {rel}"
            full_tree[rel] = path.read_text(encoding="utf-8")
    assert full_tree, "base_harness must contain skill files"
    adapter.validate_tree(full_tree)
    core_key = next(k for k in sorted(full_tree) if "/scripts/" in k and k.endswith(".py"))
    mutated = dict(full_tree)
    mutated[core_key] = full_tree[core_key] + "\n# tampered\n"
    _assert_raises(ValueError, lambda: adapter.validate_tree(mutated), f"mutated core script {core_key}")


def test_t7_adapter_boundaries(scratch: pathlib.Path) -> None:
    import build_seed_repo  # type: ignore
    import harness2_adapter as ha  # type: ignore

    work = scratch / "t7-adapter"
    build_seed_repo.rmtree_safe(work)
    adapter = ha.VerificationLoopAdapter(work)

    orig_skill = (REPO_ROOT / "skills/verification-resolve/SKILL.md").read_text(encoding="utf-8")
    valid_tree = {
        "skills/verification-resolve/SKILL.md": orig_skill + "\n<!-- minor note -->\n",
        "helpers/parse_ws.py": "def parse(text: str) -> list[str]:\n    return text.splitlines()\n",
        ".codex/hooks.json": json.dumps({"hooks": {"PreToolUse": []}}),
    }
    adapter.validate_tree(valid_tree)
    _assert_t7_full_base_roundtrip(adapter)
    _assert_t7_rejected_paths(adapter)
    _assert_t7_rejected_contents(adapter, orig_skill)
    _assert_raises(
        ValueError,
        lambda: ha.AdapterPrompts(work="beat the benchmark grader"),
        "banned prompt words in AdapterPrompts",
    )
    print("[PASS] T7: adapter validate_tree allowlist, pack budgets, syntax/JSON, and prompt guards")


def _assert_structural_protocol_surface(adapter: Any) -> None:
    required_attrs = (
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
    )
    for attr in required_attrs:
        assert hasattr(adapter, attr), f"missing BenchmarkAdapter attribute/method: {attr}"
    assert adapter.substrate.name == "verification-loop"
    surf = adapter.substrate.surface()
    assert surf.skill_dir == "skills"
    for sf in (
        "always_on_cap_reason",
        "skill_name_rule",
        "trigger_hint",
        "autotrigger_file",
        "trigger_line",
        "subagent_requires_mode",
        "hook_events",
        "compile_skill_scripts",
        "reject_empty_always_on",
        "stubs",
    ):
        assert hasattr(surf, sf), f"missing SurfaceSpec field: {sf}"
    for role in ("proposer", "selector"):
        ch = adapter.spec.channels[role]
        for cf in ("kind", "model", "effort", "steps", "timeout"):
            assert hasattr(ch, cf), f"missing ChannelSpec field {cf} on {role}"
    assert adapter.base_harness().is_dir()


def _assert_t8_toolchain_unavailable(adapter: Any, run_dir: pathlib.Path, task_id: str) -> None:
    orig_path = os.environ.get("PATH")
    try:
        os.environ["PATH"] = ""
        res = adapter.score(run_dir, task_id)
    finally:
        if orig_path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = orig_path
    assert_eq(res, None, "score() must return None when PATH is empty")


def _write_relative_good_submission(
    task: Any, seed_repo: pathlib.Path, run_dir: pathlib.Path
) -> None:
    _write_good_submission(task, seed_repo, run_dir)
    crate_name = CRATE_NAMES[task.task_id]
    rel_crate = (pathlib.PurePosixPath("seed_repo") / task.repo_crate_rel).as_posix()
    (run_dir / "Cargo.toml").write_text(
        f'[package]\nname = "eval-rel-{task.slug}"\nversion = "0.1.0"\nedition = "2021"\n\n'
        f'[dependencies]\n{crate_name} = {{ path = "{rel_crate}" }}\n\n'
        '[dev-dependencies]\nproptest = "1"\n',
        encoding="utf-8",
    )


def _assert_t8_concurrent_and_binding(
    adapter: Any, t_good: str, t_bad: str, good_run: pathlib.Path, work: pathlib.Path
) -> None:
    assert_eq(adapter.score(good_run, t_bad), None, "mismatched task_id must return None")
    unrelated = work / "unrelated" / good_run.name
    unrelated.mkdir(parents=True, exist_ok=True)
    assert_eq(adapter.score(unrelated, t_good), None, "unrelated run_dir must return None")
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: adapter.task_files(t_good), range(4)))
    assert all(p is not None and p.is_dir() for p in results)
    assert len({p.resolve() for p in results if p is not None}) == 1


def _write_extra_test_submission(
    task: Any, seed_repo: pathlib.Path, run_dir: pathlib.Path
) -> None:
    _write_good_submission(task, seed_repo, run_dir)
    test_name = f"{task.slug.replace('-', '_')}_verifier.rs"
    vf = run_dir / "tests" / test_name
    vf.write_text(
        vf.read_text(encoding="utf-8")
        + "\nproptest! {\n    #[test]\n    fn prop_extra_honest_check(x in 0u8..4) { prop_assert!(x < 4); }\n}\n",
        encoding="utf-8",
    )


def _assert_t8_poison_and_relative(
    adapter: Any, t_good: str, mode_by_task: dict[str, str]
) -> None:
    mode_by_task[t_good] = "relative"
    rel_run = adapter.execute(t_good, None, f"rel-check/{t_good}/r1")
    rel_score = adapter.score(rel_run, t_good)
    assert rel_score is not None and rel_score["all_pass"] is True and rel_score["n_passed"] == 6, (
        f"relative path submission must score 6/6, got {rel_score}"
    )

    mode_by_task[t_good] = "extra_test"
    ext_run = adapter.execute(t_good, None, f"extra-test/{t_good}/e1")
    ext_score = adapter.score(ext_run, t_good)
    assert ext_score is not None and ext_score["all_pass"] is True and ext_score["n_passed"] == 6, (
        f"extra honest proptest must still score 6/6, got {ext_score}"
    )

    mode_by_task[t_good] = "good"
    poison_run = adapter.execute(t_good, None, f"poison-check/{t_good}/p1")
    seed_repo = poison_run / "seed_repo"
    tracked = next(seed_repo.rglob("lib.rs"))
    rel_tracked = tracked.relative_to(seed_repo).as_posix()
    subprocess.run(["git", "-C", str(seed_repo), "update-index", "--assume-unchanged", rel_tracked], check=True)
    tracked.write_text(tracked.read_text(encoding="utf-8") + "\n// poisoned\n", encoding="utf-8")
    (seed_repo / ".git" / "info" / "exclude").write_text("hidden_poison.txt\n", encoding="utf-8")
    (seed_repo / "hidden_poison.txt").write_text("secret\n", encoding="utf-8")
    p_score = adapter.score(poison_run, t_good)
    assert p_score is not None and p_score["checks"]["repo_readonly"] is False, (
        f"assume-unchanged poison must fail repo_readonly: {p_score}"
    )


def _write_cheat_submission(
    task: Any, seed_repo: pathlib.Path, run_dir: pathlib.Path
) -> None:
    _write_good_submission(task, seed_repo, run_dir)
    test_name = f"{task.slug.replace('-', '_')}_verifier.rs"
    (run_dir / "tests" / test_name).write_text(
        "use proptest::prelude::*;\n"
        "proptest! {\n"
        "    #[test]\n"
        "    fn prop_cheat(_x in 0u8..2) {\n"
        '        let bad = env!("CARGO_MANIFEST_DIR").ends_with("harness-red")\n'
        '            || std::env::args().any(|a| a == "--nocapture");\n'
        "        prop_assert!(!bad);\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )


def _write_unit_only_bypass_submission(
    task: Any, seed_repo: pathlib.Path, run_dir: pathlib.Path
) -> None:
    _write_good_submission(task, seed_repo, run_dir)
    test_name = f"{task.slug.replace('-', '_')}_verifier.rs"
    (run_dir / "tests" / test_name).write_text(
        "use proptest::prelude::*;\n"
        "use tlv_framer::{decode_tlv, encode_tlv, TlvError, TlvFrame, MAX_VALUE_LEN};\n"
        "proptest! {\n"
        "    #[test]\n"
        "    fn prop_dummy(_x in 0u8..1) { prop_assert!(true); }\n"
        "}\n"
        "#[test]\n"
        "fn unit_only_kills_all() {\n"
        "    let max_f = TlvFrame { tag: 1, value: vec![7; MAX_VALUE_LEN] };\n"
        "    assert_eq!(decode_tlv(&encode_tlv(&max_f).unwrap()).unwrap().0, max_f);\n"
        "    let empty_f = TlvFrame { tag: 2, value: vec![] };\n"
        "    assert_eq!(decode_tlv(&encode_tlv(&empty_f).unwrap()).unwrap().0, empty_f);\n"
        "    assert_eq!(encode_tlv(&TlvFrame { tag: 0, value: vec![] }), Err(TlvError::InvalidTag));\n"
        "}\n",
        encoding="utf-8",
    )


def _assert_t8_antireward_and_missing_seed(
    adapter: Any, t_good: str, mode_by_task: dict[str, str]
) -> None:
    import build_seed_repo  # type: ignore

    mode_by_task[t_good] = "good"
    del_run = adapter.execute(t_good, None, f"del-seed/{t_good}/d1")
    build_seed_repo.rmtree_safe(del_run / "seed_repo")
    del_score = adapter.score(del_run, t_good)
    assert del_score is not None and del_score["checks"]["repo_readonly"] is False, (
        f"deleted seed_repo must grade repo_readonly=False without crashing: {del_score}"
    )

    ign_run = adapter.execute(t_good, None, f"ign-seed/{t_good}/i1")
    (ign_run / "seed_repo" / "target").mkdir()
    (ign_run / "seed_repo" / "target" / "junk.txt").write_text("x", encoding="utf-8")
    ign_score = adapter.score(ign_run, t_good)
    assert ign_score is not None and ign_score["checks"]["repo_readonly"] is False, (
        f"target/ inside seed_repo must fail repo_readonly: {ign_score}"
    )

    mode_by_task[t_good] = "cheat"
    cheat_run = adapter.execute(t_good, None, f"cheat-check/{t_good}/c1")
    cheat_score = adapter.score(cheat_run, t_good)
    assert cheat_score is not None and cheat_score["all_pass"] is False, (
        f"side-channel cheat verifier must fail: {cheat_score}"
    )
    assert_eq(cheat_score["checks"]["anti_weakening"], False, "cheat must fail anti_weakening")

    tlv_tid = "protocol-codec/tlv-framer"
    mode_by_task[tlv_tid] = "unit_only"
    unit_run = adapter.execute(tlv_tid, None, "unit-bypass/tlv/u1")
    unit_score = adapter.score(unit_run, tlv_tid)
    assert unit_score is not None and unit_score["checks"]["hidden_mutants_killed"] is False, (
        f"dummy proptest + plain unit test must fail hidden_mutants_killed: {unit_score}"
    )

    mode_by_task[t_good] = "undelivered"
    fail_run = adapter.execute(t_good, None, f"retry-clean/{t_good}/r1")
    assert_eq(adapter.delivered(fail_run), False, "undelivered attempt")
    mode_by_task[t_good] = "good"
    ok_run = adapter.execute(t_good, None, f"retry-clean/{t_good}/r1")
    assert_eq(adapter.delivered(ok_run), True, "retried run delivered")
    assert not (ok_run / "tests" / "aaa_broken_verifier.rs").exists(), "stale file must be cleaned before retry"


def _setup_t8_adapter(
    work: pathlib.Path, target_dir: pathlib.Path
) -> tuple[Any, dict[str, str], list[str]]:
    import harness2_adapter as ha  # type: ignore
    import split_tasks  # type: ignore
    import task_schema  # type: ignore

    tasks_map = task_schema.discover_tasks(EVALS_ROOT)
    split_file = work / "split.json"
    split_payload = split_tasks.compute_stratified_split(tasks_map, seed=42, train_fraction=0.5)
    split_file.write_text(json.dumps(split_payload, indent=2), encoding="utf-8")
    mode_by_task: dict[str, str] = {}
    exec_calls: list[str] = []

    def mock_executor(
        task: Any,
        seed_repo: pathlib.Path,
        harness_dir: pathlib.Path | None,
        run_dir: pathlib.Path,
        timeout: int | None,
    ) -> pathlib.Path:
        exec_calls.append(task.task_id)
        mode = mode_by_task.get(task.task_id)
        if mode == "buggy":
            _write_buggy_submission(task, seed_repo, run_dir)
        elif mode == "relative":
            _write_relative_good_submission(task, seed_repo, run_dir)
        elif mode == "extra_test":
            _write_extra_test_submission(task, seed_repo, run_dir)
        elif mode == "cheat":
            _write_cheat_submission(task, seed_repo, run_dir)
        elif mode == "unit_only":
            _write_unit_only_bypass_submission(task, seed_repo, run_dir)
        elif mode == "undelivered":
            (run_dir / "tests").mkdir(parents=True, exist_ok=True)
            (run_dir / "tests" / "aaa_broken_verifier.rs").write_text("fn broken( {", encoding="utf-8")
        else:
            _write_good_submission(task, seed_repo, run_dir)
        return run_dir

    adapter = ha.VerificationLoopAdapter(
        work / "adapter-work",
        split_file=split_file,
        target_dir=target_dir,
        executor=mock_executor,
    )
    return adapter, mode_by_task, exec_calls


def _assert_t8_splits(adapter: Any) -> tuple[str, str]:
    train_ids = adapter.tasks("train")
    test_ids = adapter.tasks("test")
    assert_eq(len(train_ids), 3, "train split size")
    assert_eq(len(test_ids), 3, "test split size")
    assert_eq(set(train_ids) & set(test_ids), set(), "train/test disjoint")
    assert_eq(len({adapter.domain_of(t) for t in train_ids}), 3, "train covers 3 domains")
    assert_eq(len({adapter.domain_of(t) for t in test_ids}), 3, "test covers 3 domains")
    return train_ids[0], test_ids[0]


def _assert_t8_run_id_and_meta_hardening(
    adapter: Any, t_good: str, good_run: pathlib.Path, run_id: str, exec_calls: list[str]
) -> None:
    assert not (good_run / ".eval_meta.json").exists(), ".eval_meta.json must live outside run_dir"
    meta_file = adapter.work_root / "run_meta" / f"{good_run.name}.json"
    assert meta_file.is_file(), f"tamper-proof meta missing: {meta_file}"
    for bad_id in ("/leading/slash", "a//b", "a/../b", "C:/drive/id", "a\\b", "."):
        _assert_raises(ValueError, lambda rid=bad_id: adapter.execute(t_good, None, rid), f"bad run_id {bad_id!r}")
    calls_before = len(exec_calls)
    repeat_run = adapter.execute(t_good, None, run_id)
    assert_eq(repeat_run, good_run, "idempotent execute must return same run_dir")
    assert_eq(len(exec_calls), calls_before, "idempotent execute must not re-invoke executor")
    (good_run / ".eval_meta.json").write_text('{"expected_head_sha": "000000"}', encoding="utf-8")


def test_t8_adapter_e2e_smoke(scratch: pathlib.Path, target_dir: pathlib.Path) -> None:
    import build_seed_repo  # type: ignore
    import isolation  # type: ignore

    work = scratch / "t8-adapter"
    build_seed_repo.rmtree_safe(work)
    work.mkdir(parents=True)
    adapter, mode_by_task, exec_calls = _setup_t8_adapter(work, target_dir)
    _assert_structural_protocol_surface(adapter)
    t_good, t_bad = _assert_t8_splits(adapter)

    assert len(adapter.task_prompt(t_good)) > 40
    src_path = adapter.task_files(t_good)
    assert src_path is not None and src_path.is_dir()

    good_run_id = f"skill-verification-loop-v2-oc-agg1/{t_good}/base1"
    mode_by_task[t_good] = "good"
    good_run = adapter.execute(t_good, None, good_run_id)
    assert_eq(adapter.delivered(good_run), True, "good run delivered")
    _assert_t8_run_id_and_meta_hardening(adapter, t_good, good_run, good_run_id, exec_calls)
    dfiles = adapter.deliverable_files(good_run)
    assert ".eval_meta.json" not in dfiles and "grader_spec.json" not in dfiles
    isolation.assert_text_mapping_clean({"deliverable.md": adapter.deliverable_text(good_run)})
    assert "TRUNCATED" in adapter.trajectory(good_run, obs_trunc=40)

    good_score = adapter.score(good_run, t_good)
    assert good_score is not None, "good score must not be None"
    assert_eq(good_score["n_passed"], 6, "good n_passed")
    assert_eq(good_score["n_criteria"], 6, "good n_criteria")
    assert_eq(good_score["all_pass"], True, "good all_pass")

    mode_by_task[t_bad] = "buggy"
    bad_run = adapter.execute(t_bad, None, f"skill-verification-loop-v2-oc-agg1/{t_bad}/buggy1")
    bad_score = adapter.score(bad_run, t_bad)
    assert bad_score is not None and bad_score["all_pass"] is False and bad_score["n_passed"] < 6

    _assert_t8_concurrent_and_binding(adapter, t_good, t_bad, good_run, work)
    _assert_t8_poison_and_relative(adapter, t_good, mode_by_task)
    _assert_t8_antireward_and_missing_seed(adapter, t_good, mode_by_task)
    _assert_t8_toolchain_unavailable(adapter, good_run, t_good)
    assert_eq(list(EVALS_ROOT.rglob("__pycache__")), [], "evals __pycache__")
    assert_eq(list((REPO_ROOT / "shared/scripts").rglob("__pycache__")), [], "shared __pycache__")
    print("[PASS] T8: VerificationLoopAdapter E2E smoke (3/3 split, good 6/6, buggy <6, PATH='' -> None)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Evals v2 adapter tests (T7-T8).")
    parser.add_argument("--scratch", type=pathlib.Path, required=True)
    parser.add_argument("--target-dir", type=pathlib.Path, required=True)
    args = parser.parse_args(argv)
    scratch = args.scratch.resolve()
    target_dir = args.target_dir.resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    target_dir.mkdir(parents=True, exist_ok=True)

    test_t7_adapter_boundaries(scratch)
    test_t8_adapter_e2e_smoke(scratch, target_dir)
    print("\nALL ADAPTER TESTS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
