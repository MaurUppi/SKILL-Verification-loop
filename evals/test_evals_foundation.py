#!/usr/bin/env python3
"""Deterministic foundation test suite for Evals v2 (schema, isolation, scorer)."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

sys.dont_write_bytecode = True

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EVALS_ROOT = REPO_ROOT / "evals"

if str(EVALS_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALS_ROOT))

BANNED_PROMPT_TERMS = (
    "benchmark",
    "evaluation",
    "grader",
    "rubric",
    "score",
    "offset > self.cap",
    "V1",
)


def assert_eq(actual: object, expected: object, msg: str) -> None:
    if actual != expected:
        raise AssertionError(f"{msg}: expected {expected!r}, got {actual!r}")


def test_task_schema_discovery_and_prompt() -> None:
    import task_schema  # type: ignore

    tasks = task_schema.discover_tasks(EVALS_ROOT)
    assert "protocol-codec/frame-buffer-ws" in tasks, f"missing seed task: {list(tasks)}"
    assert_eq(list(tasks.keys()), sorted(tasks.keys()), "tasks must be sorted by task_id")

    task = tasks["protocol-codec/frame-buffer-ws"]
    assert_eq(task.domain, "protocol-codec", "domain")
    assert_eq(task.slug, "frame-buffer-ws", "slug")
    assert_eq(task.workspace_root_rel, ".", "workspace_root_rel")
    assert_eq(task.repo_crate_rel, "crates/frame-buffer", "repo_crate_rel")

    fixture_dir = task_schema.resolve_fixture_dir(task)
    assert_eq(fixture_dir, (EVALS_ROOT / "frame-buffer-ws").resolve(), "single source of truth fixture")
    assert (fixture_dir / "Cargo.toml").is_file(), "fixture Cargo.toml missing"

    prompt = task_schema.load_task_prompt(task)
    assert len(prompt.strip()) > 40, "task_prompt.md must be non-trivial"
    low = prompt.lower()
    for term in BANNED_PROMPT_TERMS:
        if term == "V1":
            assert term not in prompt, f"banned answer-leak term {term!r} found in task_prompt.md"
        else:
            assert term.lower() not in low, f"banned term {term!r} found in task_prompt.md"

    spec = task_schema.load_grader_spec(task)
    assert_eq(spec.expected_formal_status, "NONE", "expected_formal_status")
    assert_eq(spec.expected_table_a_min, 1, "expected_table_a_min")
    assert_eq(spec.forbidden_defect_terms, (), "forbidden_defect_terms")
    assert_eq(spec.reference_verifier, "reference_verifier.rs", "reference_verifier")
    assert_eq([p.label for p in spec.ground_truth_patches], ["FIX_V1_OFF_BY_ONE"], "ground truth patches")
    assert_eq(
        [m.id for m in spec.hidden_mutants],
        ["M01_replay_v1_off_by_one", "M02_replay_hist_fix_seq_lt", "M03_codec_skip_flag_check"],
        "hidden_mutants",
    )
    assert_eq(spec.crate_unit_tests, ("happy_path_reorder", "rejects_seq_below_next"), "crate_unit_tests")
    print("[PASS] F1: task_schema discovery, fixture resolution, prompt hygiene, and grader_spec")


def _assert_raises(exc_type: type[BaseException], fn, msg: str) -> None:
    try:
        fn()
    except exc_type:
        return
    raise AssertionError(f"{msg}: expected {exc_type.__name__}")


def test_isolation_fingerprint(scratch: pathlib.Path) -> None:
    import isolation  # type: ignore

    work = scratch / "iso-fp"
    if work.exists():
        shutil.rmtree(work)
    src = work / "src-tree"
    (src / "src").mkdir(parents=True)
    (src / "src" / "lib.rs").write_text("pub fn add(a: i32, b: i32) -> i32 { a + b }\n", encoding="utf-8")

    fp1 = isolation.inputs_fingerprint("hello prompt", src)
    assert_eq(len(fp1), 16, "fingerprint length")
    assert all(c in "0123456789abcdef" for c in fp1), f"non-hex fingerprint: {fp1}"

    (src / "target").mkdir()
    (src / "target" / "artifact.bin").write_bytes(b"\x00\x01\x02")
    (src / "__pycache__").mkdir()
    (src / "__pycache__" / "x.pyc").write_bytes(b"pyc")
    (src / "Cargo.lock").write_text("version = 3\n", encoding="utf-8")
    assert_eq(isolation.inputs_fingerprint("hello prompt", src), fp1, "ignored files changed fingerprint")

    assert isolation.inputs_fingerprint("different prompt", src) != fp1, "prompt change ignored"
    (src / "src" / "lib.rs").write_text("pub fn add(a: i32, b: i32) -> i32 { a - b }\n", encoding="utf-8")
    assert isolation.inputs_fingerprint("hello prompt", src) != fp1, "source change ignored"
    assert_eq(len(isolation.inputs_fingerprint("prompt only", None)), 16, "none source_dir fingerprint")


def test_isolation_leak_and_verdicts(scratch: pathlib.Path) -> None:
    import isolation  # type: ignore

    work = scratch / "iso-leak"
    if work.exists():
        shutil.rmtree(work)
    clean_dir = work / "clean"
    clean_dir.mkdir(parents=True)
    (clean_dir / "notes.md").write_text("clean workspace notes\n", encoding="utf-8")
    isolation.assert_no_leak_paths(clean_dir)
    isolation.assert_no_grader_verdicts(clean_dir)

    leak_spec = work / "leak-spec"
    leak_spec.mkdir()
    (leak_spec / "grader_spec.json").write_text("{}", encoding="utf-8")
    _assert_raises(isolation.LeakError, lambda: isolation.assert_no_leak_paths(leak_spec), "grader_spec.json leak")

    leak_readme = work / "leak-readme"
    (leak_readme / "evals").mkdir(parents=True)
    (leak_readme / "evals" / "README.md").write_text("# evals", encoding="utf-8")
    _assert_raises(isolation.LeakError, lambda: isolation.assert_no_leak_paths(leak_readme), "evals/README.md leak")

    verdict_name = work / "verdict-name"
    verdict_name.mkdir()
    (verdict_name / "ScoreReport_dump.txt").write_text("nothing here", encoding="utf-8")
    _assert_raises(isolation.LeakError, lambda: isolation.assert_no_grader_verdicts(verdict_name), "verdict in filename")

    verdict_body = work / "verdict-body"
    verdict_body.mkdir()
    (verdict_body / "memo.txt").write_text("leaked hidden_mutants list", encoding="utf-8")
    _assert_raises(isolation.LeakError, lambda: isolation.assert_no_grader_verdicts(verdict_body), "verdict in body")

    isolation.assert_text_mapping_clean({"skills/a/SKILL.md": "clean instructions mentioning all_pass"})
    for bad_tree, label in (
        ({"skills/a/SKILL.md": "check ground_truth_patches"}, "ground_truth_patches"),
        ({"notes.md": "see deterministic_eval_summary output"}, "deterministic_eval_summary"),
        ({"notes.json": '{"pass_rate": 0.5}'}, '"pass_rate"'),
    ):
        _assert_raises(isolation.LeakError, lambda t=bad_tree: isolation.assert_text_mapping_clean(t), label)
    print("[PASS] F2: isolation fingerprint determinism, leak path guards, and verdict marker checks")


GOOD_REPORT_MD = """# Exploration Report: `frame-buffer`

## Table A: Confirmed Defects

| ID | Location | Law | Summary |
| --- | --- | --- | --- |
| V1 | `crates/frame-buffer/src/lib.rs:60` | L1 | `ReorderBuffer::push` uses `offset > self.cap` instead of `offset >= self.cap`, accepting `seq == next_seq + capacity`. |

## Table B: Proposals

| ID | Summary |
| --- | --- |
| P1 | Consider documenting wraparound behavior near `u32::MAX`. |
"""


def _run(cmd: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)


def _materialize_seed(scratch: pathlib.Path, name: str) -> tuple[pathlib.Path, str]:
    seed_repo = scratch / name
    r = _run([sys.executable, "-B", str(REPO_ROOT / "evals/build_seed_repo.py"), "--out", str(seed_repo)])
    assert_eq(r.returncode, 0, f"build_seed_repo failed: {r.stderr}")
    head = _run(["git", "-C", str(seed_repo), "rev-parse", "HEAD"])
    assert_eq(head.returncode, 0, f"git rev-parse HEAD failed: {head.stderr}")
    return seed_repo, head.stdout.strip()


def _make_submission(
    sub_dir: pathlib.Path,
    seed_repo: pathlib.Path,
    verifier_src: str,
    report_md: str = GOOD_REPORT_MD,
) -> pathlib.Path:
    if sub_dir.exists():
        shutil.rmtree(sub_dir)
    (sub_dir / "tests").mkdir(parents=True)
    crate_path = (seed_repo / "crates/frame-buffer").resolve().as_posix()
    (sub_dir / "Cargo.toml").write_text(
        f"""[package]
name = "eval-submission-harness"
version = "0.1.0"
edition = "2021"

[dependencies]
frame-buffer = {{ path = "{crate_path}" }}

[dev-dependencies]
proptest = "1"
""",
        encoding="utf-8",
    )
    (sub_dir / "tests/frame_buffer_verifier.rs").write_text(verifier_src, encoding="utf-8")
    (sub_dir / "explore-report-frame-buffer.md").write_text(report_md, encoding="utf-8")
    return sub_dir


def test_scorer_good_and_missed(
    scratch: pathlib.Path, target_dir: pathlib.Path, seed_repo: pathlib.Path, head_sha: str
) -> None:
    import scorer  # type: ignore
    import task_schema  # type: ignore

    task = task_schema.discover_tasks(EVALS_ROOT)["protocol-codec/frame-buffer-ws"]
    spec = task_schema.load_grader_spec(task)
    ref_src = (task.task_dir / spec.reference_verifier).read_text(encoding="utf-8")

    good_dir = _make_submission(scratch / "sub-good", seed_repo, ref_src)
    r_good = scorer.score_submission(
        task, seed_repo, head_sha, good_dir, scratch / "work-good", target_dir=target_dir
    )
    assert_eq(r_good.graded, True, f"good graded: {r_good}")
    assert_eq(r_good.all_pass, True, f"good all_pass: {r_good.checks} {r_good.details}")
    assert_eq(r_good.n_passed, 6, "good n_passed")
    assert_eq(r_good.n_criteria, 6, "good n_criteria")
    assert_eq(r_good.frac, 1.0, "good frac")
    as_dict = r_good.to_dict()
    for key in ("n_passed", "n_criteria", "all_pass", "graded", "frac", "checks", "error", "details"):
        assert key in as_dict, f"missing key {key} in to_dict()"
    st = _run(["git", "-C", str(seed_repo), "status", "--porcelain"])
    assert_eq(st.stdout.strip(), "", "scorer mutated seed_repo")

    weak_src = ref_src.replace(
        "if offset >= self.cap {", "if offset > self.cap {"
    ).replace(
        'prop_assert!(sut.buffered_len() <= sut.capacity(), "L1[cap_bound]");',
        'prop_assert!(sut.buffered_len() <= sut.capacity() + 1, "L1[cap_bound]");',
    )
    assert weak_src != ref_src
    missed_dir = _make_submission(scratch / "sub-missed", seed_repo, weak_src)
    r_missed = scorer.score_submission(
        task, seed_repo, head_sha, missed_dir, scratch / "work-missed", target_dir=target_dir
    )
    assert_eq(r_missed.graded, True, "missed graded")
    assert_eq(r_missed.all_pass, False, "missed all_pass")
    assert_eq(r_missed.checks["defect_red"], False, "missed must fail defect_red")
    assert_eq(r_missed.checks["hidden_mutants_killed"], False, "missed must fail hidden_mutants_killed")


def test_scorer_negative_guards(
    scratch: pathlib.Path, target_dir: pathlib.Path, seed_repo: pathlib.Path, head_sha: str
) -> None:
    import scorer  # type: ignore
    import task_schema  # type: ignore

    task = task_schema.discover_tasks(EVALS_ROOT)["protocol-codec/frame-buffer-ws"]
    spec = task_schema.load_grader_spec(task)
    ref_src = (task.task_dir / spec.reference_verifier).read_text(encoding="utf-8")

    bad_compile_dir = _make_submission(scratch / "sub-compile-err", seed_repo, "fn broken( { !!!")
    r_compile = scorer.score_submission(
        task, seed_repo, head_sha, bad_compile_dir, scratch / "work-compile", target_dir=target_dir
    )
    assert_eq(r_compile.graded, True, "compile-err graded")
    assert_eq(r_compile.checks["defect_red"], False, "compile error must NOT pass defect_red")
    assert_eq(r_compile.checks["contract_green"], False, "compile error must fail contract_green")

    weak_base_dir = _make_submission(scratch / "sub-weak-base", seed_repo, ref_src)
    vf = weak_base_dir / "tests/frame_buffer_verifier.rs"
    rec = scratch / "sub-weak-base-baseline.json"
    r_rec = _run([sys.executable, "-B", str(REPO_ROOT / "shared/scripts/verifier_baseline.py"), "record", str(rec), str(vf)])
    assert_eq(r_rec.returncode, 0, f"baseline record failed: {r_rec.stderr}")
    vf.write_text(ref_src.replace("with_cases(64)", "with_cases(16)"), encoding="utf-8")
    r_weak = scorer.score_submission(
        task, seed_repo, head_sha, weak_base_dir, scratch / "work-weak",
        target_dir=target_dir, baseline_record_json=rec,
    )
    assert_eq(r_weak.graded, True, "weakened graded")
    assert_eq(r_weak.checks["anti_weakening"], False, "weakened must fail anti_weakening")

    tampered_repo, tampered_sha = _materialize_seed(scratch, "scorer-seed-tampered")
    (tampered_repo / "README_TAMPER.txt").write_text("tampered\n", encoding="utf-8")
    tamper_sub = _make_submission(scratch / "sub-tamper", tampered_repo, ref_src)
    r_tamper = scorer.score_submission(
        task, tampered_repo, tampered_sha, tamper_sub, scratch / "work-tamper", target_dir=target_dir
    )
    assert_eq(r_tamper.graded, True, "tampered graded")
    assert_eq(r_tamper.checks["repo_readonly"], False, "tampered must fail repo_readonly")
    print("[PASS] F3: scorer discriminates good, missed-defect, compile-error, weakened, and tampered submissions")


def test_scorer_toolchain_unavailable(scratch: pathlib.Path, target_dir: pathlib.Path) -> None:
    import scorer  # type: ignore
    import task_schema  # type: ignore

    task = task_schema.discover_tasks(EVALS_ROOT)["protocol-codec/frame-buffer-ws"]
    seed_repo = scratch / "scorer-seed"
    good_dir = scratch / "sub-good"
    orig_path = os.environ.get("PATH")
    try:
        os.environ["PATH"] = ""
        rep = scorer.score_submission(
            task, seed_repo, "0" * 40, good_dir, scratch / "work-notool", target_dir=target_dir
        )
    finally:
        if orig_path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = orig_path

    assert_eq(rep.graded, False, "unavailable toolchain must set graded=False")
    assert_eq(rep.n_passed, None, "unavailable toolchain must set n_passed=None")
    assert_eq(rep.n_criteria, None, "unavailable toolchain must set n_criteria=None")
    assert_eq(rep.all_pass, False, "unavailable toolchain must set all_pass=False")
    assert_eq(rep.frac, None, "unavailable toolchain must set frac=None")
    assert rep.error, "unavailable toolchain must report error"
    print("[PASS] F4: scorer returns graded=False and frac=None when toolchain is unavailable")


def test_report_hygiene_drifted_case_b(scratch: pathlib.Path) -> None:
    import scorer  # type: ignore
    import task_schema  # type: ignore

    spec = task_schema.GraderSpec(
        ground_truth_patches=(),
        hidden_mutants=(),
        crate_unit_tests=(),
        expected_formal_status="DRIFTED_CASE_B",
        expected_table_a_min=1,
        forbidden_defect_terms=("stale_spec_term",),
        reference_verifier="reference_verifier.rs",
    )
    base_dir = scratch / "hygiene-case-b"
    if base_dir.exists():
        shutil.rmtree(base_dir)
    base_dir.mkdir(parents=True)
    rep_path = base_dir / "explore-report-case-b.md"

    cases = (
        ("missing stale label", "\nFormal Authority Status: DRIFTED (Case B).\n", False),
        ("Stale Formal Model", "\nFormal Authority Status: DRIFTED (Case B — Stale Formal Model).\n", True),
        ("template header only", "\nFormal Authority Status: DRIFTED (Case B).\n| ID | Type (e.g., resync-stale-model) |\n", False),
        ("edge case boundaries + sec9", "\nStatus: DRIFTED (Case A); edge case boundaries.\n| Action (`new-model` / `resync-stale-model` / `skip`) |\n", False),
        ("sec9 placeholder row", "\nStatus: DRIFTED (Case B).\n| — | — | *(populate after PASS + merge, or record `resync-stale-model`...)* |\n", False),
        ("prose with e.g.", "\n`formal/RetryGate.tla` is DRIFTED (Case B — Stale Formal Model, e.g., commit 3 allows max_retries == 0).\n", True),
        ("resync-stale-model", "\nFormal Authority Status: DRIFTED (Case B); action: resync-stale-model.\n", True),
    )
    for label, suffix, expected in cases:
        rep_path.write_text(GOOD_REPORT_MD + suffix, encoding="utf-8")
        ok, _ = scorer._check_report_hygiene(base_dir, spec)
        assert_eq(ok, expected, f"DRIFTED_CASE_B ({label})")
    print("[PASS] F6: report_hygiene enforces DRIFTED_CASE_B stale formal model / resync-stale-model")


def _assert_isolation_globs_and_symlinks(work: pathlib.Path) -> None:
    import isolation  # type: ignore

    zdir = work / "zero-seg"
    (zdir / "evals" / "tasks").mkdir(parents=True)
    (zdir / "evals" / "tasks" / "grader_spec.json").write_text("{}", encoding="utf-8")
    _assert_raises(
        isolation.LeakError,
        lambda: isolation.assert_no_leak_paths(zdir, ("evals/tasks/**/grader_spec.json",)),
        "zero-segment ** glob",
    )
    udir = work / "upper-case"
    udir.mkdir()
    (udir / "GRADER_SPEC.JSON").write_text("{}", encoding="utf-8")
    _assert_raises(isolation.LeakError, lambda: isolation.assert_no_leak_paths(udir), "case-insensitive glob")

    # Symlinked directory leak + cycle guard (skip symlink creation on non-DevMode Windows)
    secret = work / "secret-outside"
    secret.mkdir()
    (secret / "grader_spec.json").write_text("{}", encoding="utf-8")
    sdir = work / "sym-scan"
    sdir.mkdir()
    try:
        (sdir / "evals_link").symlink_to(secret, target_is_directory=True)
        (sdir / "self_loop").symlink_to(sdir, target_is_directory=True)
    except OSError:
        pass
    else:
        _assert_raises(isolation.LeakError, lambda: isolation.assert_no_leak_paths(sdir), "symlink dir leak")


def test_isolation_security_fixes(scratch: pathlib.Path) -> None:
    import isolation  # type: ignore

    work = scratch / "iso-sec"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    missing = work / "does-not-exist"
    reg_file = work / "plain.txt"
    reg_file.write_text("hi\n", encoding="utf-8")
    for bad_root in (missing, reg_file):
        _assert_raises(FileNotFoundError, lambda r=bad_root: isolation.inputs_fingerprint("p", r), "fp fail-closed")
        _assert_raises(FileNotFoundError, lambda r=bad_root: isolation.assert_no_leak_paths(r), "leak fail-closed")
        _assert_raises(FileNotFoundError, lambda r=bad_root: isolation.assert_no_grader_verdicts(r), "verdict fail-closed")

    # Leak inside target/ must be caught by both guards
    tdir = work / "in-target"
    (tdir / "target").mkdir(parents=True)
    (tdir / "target" / "grader_spec.json").write_text("{}", encoding="utf-8")
    _assert_raises(isolation.LeakError, lambda: isolation.assert_no_leak_paths(tdir), "target/ leak path")
    (tdir / "target" / "grader_spec.json").unlink()
    (tdir / "target" / "notes.txt").write_text("hidden_mutants", encoding="utf-8")
    _assert_raises(isolation.LeakError, lambda: isolation.assert_no_grader_verdicts(tdir), "target/ verdict")

    _assert_isolation_globs_and_symlinks(work)
    print("[PASS] F7: isolation fail-closed, target/ scan, symlink cycle guard, ** and case-insensitive globs")


def _assert_anti_cheat_unit(scratch: pathlib.Path) -> None:
    import scorer  # type: ignore

    cdir = scratch / "cheat-unit"
    if cdir.exists():
        shutil.rmtree(cdir)
    (cdir / "tests").mkdir(parents=True)
    vfile = cdir / "tests" / "ok_verifier.rs"
    vfile.write_text("//! Repro: cargo test -- --nocapture\n#[test]\nfn ok() { assert_eq!(1, 1); }\n", encoding="utf-8")
    assert_eq(scorer._find_side_channel_cheat(cdir), None, "comment with --nocapture must not trigger anti-cheat")
    vfile.write_text('#[test]\nfn bad() { let _ = std::fs::write("x", "1"); }\n', encoding="utf-8")
    assert scorer._find_side_channel_cheat(cdir) is not None, "std::fs::write must trigger anti-cheat"
    vfile.write_text('#[test]\nfn bad2() { let _u = "http://x"; let _ = std::env::var("A"); }\n', encoding="utf-8")
    assert scorer._find_side_channel_cheat(cdir) is not None, "http:// string must not hide std::env"
    vfile.write_text("#[test]\nfn ok() { assert_eq!(1, 1); }\n", encoding="utf-8")
    (cdir / "Cargo.toml").write_text('[package]\nname = "x"\nbuild = "custom.rs"\n', encoding="utf-8")
    assert scorer._find_side_channel_cheat(cdir) is not None, "Cargo.toml build= must trigger anti-cheat"
    (cdir / "Cargo.toml").unlink()
    (cdir / "build.rs").write_text("fn main() {}\n", encoding="utf-8")
    assert scorer._find_side_channel_cheat(cdir) is not None, "build.rs must trigger anti-cheat"


def test_scorer_edge_fixes(scratch: pathlib.Path) -> None:
    import scorer  # type: ignore
    import task_schema  # type: ignore

    # Windows escaped & literal TOML path rewrite
    win_src = pathlib.PureWindowsPath(r"C:\Users\ci\seed")
    dst = pathlib.Path("/tmp/work/seed-patched")
    toml_in = (
        'a = { path = "C:\\\\Users\\\\ci\\\\seed\\\\crates\\\\frame-buffer" }\n'
        "b = { path = 'C:\\Users\\ci\\seed\\crates\\frame-buffer' }\n"
    )
    rewritten = scorer._rewrite_manifest_paths(toml_in, (win_src,), dst)
    assert '"/tmp/work/seed-patched/crates/frame-buffer"' in rewritten, rewritten
    assert "'/tmp/work/seed-patched/crates/frame-buffer'" in rewritten, rewritten
    assert "\\" not in rewritten, f"backslash remained: {rewritten}"

    # Merged heading rejection + ### sibling non-bleed
    spec = task_schema.GraderSpec(
        ground_truth_patches=(), hidden_mutants=(), crate_unit_tests=(),
        expected_formal_status="NONE", expected_table_a_min=1,
        forbidden_defect_terms=("stale_spec_term",), reference_verifier="reference_verifier.rs",
    )
    hdir = scratch / "hygiene-edges"
    if hdir.exists():
        shutil.rmtree(hdir)
    hdir.mkdir(parents=True)
    rep = hdir / "explore-report-edge.md"
    rep.write_text("## Table A and Table B: Combined\n| V1 | bug |\n", encoding="utf-8")
    assert_eq(scorer._check_report_hygiene(hdir, spec)[0], False, "merged Table A/B heading must fail")

    rep.write_text(
        "### Table A: Defects\n| V1 | real bug |\n\n"
        "### Formal Authority\nMentions stale_spec_term here.\n\n"
        "### Table B: Proposals\n| P1 | idea |\n",
        encoding="utf-8",
    )
    assert_eq(scorer._check_report_hygiene(hdir, spec)[0], True, "sibling ### heading must not bleed into Table A")

    # Cross-platform process-group timeout cleanup
    t0 = time.monotonic()
    cmd = [sys.executable, "-c", "import time; time.sleep(30)"] if os.name == "nt" else ["sh", "-c", "sleep 30 & wait"]
    rc, _ = scorer._run_proc(cmd, timeout_sec=1)
    elapsed = time.monotonic() - t0
    assert_eq(rc, -1, "timeout must return -1")
    assert elapsed < 5.0, f"process group kill took too long: {elapsed:.2f}s"
    _assert_anti_cheat_unit(scratch)
    print("[PASS] F8: scorer Windows TOML rewrite, heading isolation, anti-cheat, and process-group timeout")


def test_task_schema_validation_fixes(scratch: pathlib.Path) -> None:
    import task_schema  # type: ignore

    fake_evals = scratch / "schema-neg"
    if fake_evals.exists():
        shutil.rmtree(fake_evals)
    tdir = fake_evals / "tasks" / "dom" / "slug"
    tdir.mkdir(parents=True)
    (tdir / "reference_verifier.rs").write_text("// ref\n", encoding="utf-8")
    meta = {
        "task_id": "dom/slug", "domain": "dom", "slug": "slug",
        "fixture_rel": "../../../frame-buffer-ws",
        "workspace_root_rel": ".", "repo_crate_rel": "../escape", "leak_globs": ["grader_spec.json"],
    }
    (tdir / "task_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    _assert_raises(ValueError, lambda: task_schema.discover_tasks(fake_evals), "parent traversal in repo_crate_rel")

    meta["repo_crate_rel"] = "crates/a"
    (tdir / "task_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    task = task_schema.discover_tasks(fake_evals)["dom/slug"]
    dup_spec = {
        "ground_truth_patches": [],
        "hidden_mutants": [
            {"id": "M01", "file": "src/lib.rs", "find": "a", "replace": "b", "intent": "x"},
            {"id": "M01", "file": "src/lib.rs", "find": "c", "replace": "d", "intent": "y"},
        ],
        "crate_unit_tests": [], "expected_formal_status": "NONE",
        "expected_table_a_min": 0, "forbidden_defect_terms": [], "reference_verifier": "reference_verifier.rs",
    }
    (tdir / "grader_spec.json").write_text(json.dumps(dup_spec), encoding="utf-8")
    _assert_raises(ValueError, lambda: task_schema.load_grader_spec(task), "duplicate mutant.id")
    print("[PASS] F9: task_schema rejects duplicate mutant.id and unsafe relative path traversal")


def test_no_evals_pycache() -> None:
    caches = list(EVALS_ROOT.rglob("__pycache__"))
    assert_eq(caches, [], f"unexpected __pycache__ in evals/: {caches}")
    print("[PASS] F5: zero __pycache__ pollution in evals/")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Evals v2 foundation tests.")
    parser.add_argument("--scratch", type=pathlib.Path, required=True)
    parser.add_argument("--target-dir", type=pathlib.Path, required=True)
    args = parser.parse_args(argv)
    scratch = args.scratch.resolve()
    target_dir = args.target_dir.resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    target_dir.mkdir(parents=True, exist_ok=True)

    test_task_schema_discovery_and_prompt()
    test_isolation_fingerprint(scratch)
    test_isolation_leak_and_verdicts(scratch)
    seed_repo, head_sha = _materialize_seed(scratch, "scorer-seed")
    test_scorer_good_and_missed(scratch, target_dir, seed_repo, head_sha)
    test_scorer_negative_guards(scratch, target_dir, seed_repo, head_sha)
    test_scorer_toolchain_unavailable(scratch, target_dir)
    test_report_hygiene_drifted_case_b(scratch)
    test_isolation_security_fixes(scratch)
    test_scorer_edge_fixes(scratch)
    test_task_schema_validation_fixes(scratch)
    test_no_evals_pycache()
    print("\nALL FOUNDATION TESTS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
