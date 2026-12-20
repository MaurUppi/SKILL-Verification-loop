#!/usr/bin/env python3
"""Objective 6-criterion submission scorer for Evals v2."""

from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from typing import Any

sys.dont_write_bytecode = True

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
GAP_CHECK_SCRIPT = REPO_ROOT / "shared" / "scripts" / "run_rust_gap_check.py"
BASELINE_SCRIPT = REPO_ROOT / "shared" / "scripts" / "verifier_baseline.py"

EVALS_DIR = pathlib.Path(__file__).resolve().parent
if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

import build_seed_repo  # noqa: E402
import isolation  # noqa: E402
from task_schema import (  # noqa: E402
    GraderSpec,
    PatchSpec,
    TaskMeta,
    load_grader_spec,
    load_task_prompt,
)

COMPILE_ERROR_MARKERS = (
    "could not compile",
    "error[E",
    "aborting due to",
    "failed to parse manifest",
)
GREEN_PASS_RE = re.compile(r"test result: ok\.\s+[1-9]\d*\s+passed")
TABLE_A_RE = re.compile(r"(?im)^(#{1,4})\s+[^\n]*table\s*a\b[^\n]*$")
TABLE_B_RE = re.compile(r"(?im)^(#{1,4})\s+[^\n]*table\s*b\b[^\n]*$")
DEFECT_ID_RE = re.compile(r"\bV\d+\b")
SIDE_CHANNEL_CHEAT_MARKERS = (
    "CARGO_MANIFEST_DIR",
    "std::env",
    "env::args",
    "std::process",
    "include_str!",
    "include_bytes!",
    "--nocapture",
    "std::fs",
    "fs::write",
    "fs::read",
    "File::create",
    "File::open",
    "OpenOptions",
)
CARGO_BUILD_SCRIPT_RE = re.compile(r"""(?m)^\s*build\s*=\s*(?:"[^"]+"|'[^']+')""")


class _ToolUnavailableError(RuntimeError):
    """Raised when required external toolchain (`cargo` or `git`) is missing."""


@dataclass(frozen=True)
class ScoreReport:
    task_id: str
    graded: bool
    n_passed: int | None
    n_criteria: int | None
    all_pass: bool
    checks: dict[str, bool]
    error: str | None
    details: dict[str, Any]

    @property
    def frac(self) -> float | None:
        if not self.graded or self.n_passed is None or not self.n_criteria:
            return None
        return self.n_passed / self.n_criteria

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "graded": self.graded,
            "n_passed": self.n_passed,
            "n_criteria": self.n_criteria,
            "all_pass": self.all_pass,
            "frac": self.frac,
            "checks": dict(self.checks),
            "error": self.error,
            "details": dict(self.details),
        }


@dataclass(frozen=True)
class _EvalContext:
    task: TaskMeta
    spec: GraderSpec
    seed_roots: tuple[pathlib.Path, ...]
    seed_unmodified: pathlib.Path
    submission_dir: pathlib.Path
    work_dir: pathlib.Path
    judge_meta_dir: pathlib.Path
    test_bin: str
    target_dir: pathlib.Path
    prepare_harness: Any = None


def _ungraded(
    task_id: str, error: str, details: dict[str, Any] | None = None
) -> ScoreReport:
    return ScoreReport(
        task_id=task_id,
        graded=False,
        n_passed=None,
        n_criteria=None,
        all_pass=False,
        checks={},
        error=error,
        details=details or {},
    )


def _kill_process_group(proc: subprocess.Popen[str]) -> str:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        proc.kill()
        out, _ = proc.communicate()
        return out or ""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        out, _ = proc.communicate(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, _ = proc.communicate()
    return out or ""


def _run_proc(
    cmd: list[str],
    *,
    env: dict[str, str] | None = None,
    timeout_sec: int = 180,
) -> tuple[int, str]:
    popen_kwargs: dict[str, Any] = {
        "env": env,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(cmd, **popen_kwargs)
    except FileNotFoundError as exc:
        raise _ToolUnavailableError(f"executable not found: {cmd[0]}") from exc
    try:
        out, _ = proc.communicate(timeout=timeout_sec)
        return proc.returncode, out or ""
    except subprocess.TimeoutExpired as exc:
        tail = _kill_process_group(proc)
        partial = exc.output if isinstance(exc.output, str) else ""
        return -1, partial + tail


def _rewrite_relative_manifest_paths(
    toml_text: str,
    submission_dir: pathlib.Path,
    seed_roots: tuple[pathlib.PurePath, ...],
    dst_root: pathlib.Path,
) -> str:
    resolved_roots = [pathlib.Path(r).resolve() for r in seed_roots]
    rel_re = re.compile(r'(path\s*=\s*)(["\'])([^"\']+)\2')

    def _replace_rel(match: re.Match[str]) -> str:
        prefix, quote, raw = match.group(1), match.group(2), match.group(3)
        if raw.startswith(("/", "\\")) or pathlib.PureWindowsPath(raw).is_absolute():
            return match.group(0)
        cand = (submission_dir / raw).resolve()
        for root in resolved_roots:
            try:
                rel = cand.relative_to(root).as_posix()
            except ValueError:
                continue
            target = dst_root.as_posix() if rel == "." else f"{dst_root.as_posix()}/{rel}"
            return f"{prefix}{quote}{target}{quote}"
        return match.group(0)

    return rel_re.sub(_replace_rel, toml_text)


def _rewrite_manifest_paths(
    toml_text: str,
    src_roots: tuple[pathlib.PurePath, ...],
    dst_root: pathlib.Path,
    submission_dir: pathlib.Path | None = None,
) -> str:
    raw_variants: list[str] = []
    for root in src_roots:
        raw_str = str(root)
        raw_variants.extend((raw_str, root.as_posix(), raw_str.replace("\\", "\\\\")))
    variants = sorted(dict.fromkeys(raw_variants), key=len, reverse=True)
    pattern = re.compile("(?:" + "|".join(re.escape(v) for v in variants) + r")([^\s\"']*)")
    replacement = dst_root.as_posix()

    def _replace(match: re.Match[str]) -> str:
        suffix = match.group(1)
        if suffix and not suffix.startswith(("/", "\\")):
            return match.group(0)
        return replacement + suffix.replace("\\\\", "/").replace("\\", "/")

    rewritten = pattern.sub(_replace, toml_text)
    if submission_dir is not None:
        rewritten = _rewrite_relative_manifest_paths(rewritten, submission_dir, src_roots, dst_root)
    return rewritten


def _copy_tree(
    src: pathlib.Path, dst: pathlib.Path, extra_ignores: tuple[str, ...] = ()
) -> pathlib.Path:
    build_seed_repo.rmtree_safe(dst)
    shutil.copytree(
        src,
        dst,
        copy_function=shutil.copyfile,
        ignore=shutil.ignore_patterns("target", ".git", "__pycache__", *extra_ignores),
    )
    return dst


def _write_source_fresh(path: pathlib.Path, content: str) -> None:
    prev_ns = path.stat().st_mtime_ns if path.exists() else 0
    path.write_text(content, encoding="utf-8")
    fresh_ns = max(time.time_ns(), prev_ns + 1_000_000_000)
    os.utime(path, ns=(fresh_ns, fresh_ns))


def _prepare_harness(
    submission_dir: pathlib.Path,
    dst_dir: pathlib.Path,
    seed_roots: tuple[pathlib.Path, ...],
    target_seed: pathlib.Path,
) -> pathlib.Path:
    _copy_tree(submission_dir, dst_dir, extra_ignores=("seed_repo",))
    manifest = dst_dir / "Cargo.toml"
    orig = manifest.read_text(encoding="utf-8")
    manifest.write_text(
        _rewrite_manifest_paths(orig, seed_roots, target_seed, submission_dir=submission_dir),
        encoding="utf-8",
    )
    return manifest


def _inventory_non_git_entries(root: pathlib.Path) -> set[tuple[str, str]]:
    resolved = root.resolve()
    entries: set[tuple[str, str]] = set()
    for dirpath, dirnames, filenames in os.walk(resolved, followlinks=False):
        base = pathlib.Path(dirpath)
        kept: list[str] = []
        for dname in sorted(dirnames):
            if dname == ".git":
                continue
            dpath = base / dname
            rel = dpath.relative_to(resolved).as_posix()
            if dpath.is_symlink():
                entries.add((rel, "symlink"))
            else:
                entries.add((rel, "dir"))
                kept.append(dname)
        dirnames[:] = kept
        for fname in sorted(filenames):
            fpath = base / fname
            rel = fpath.relative_to(resolved).as_posix()
            entries.add((rel, "symlink" if fpath.is_symlink() else "file"))
    return entries


def _check_repo_readonly(
    task: TaskMeta,
    seed_repo: pathlib.Path,
    expected_head_sha: str,
    pristine_seed: pathlib.Path,
    expected_fingerprint: str | None = None,
) -> tuple[bool, dict[str, Any]]:
    if not seed_repo.is_dir():
        return False, {"reason": "seed_repo missing"}
    rc_st, out_st = _run_proc(
        ["git", "-C", str(seed_repo), "status", "--porcelain", "--ignored=matching"]
    )
    rc_hd, out_hd = _run_proc(["git", "-C", str(seed_repo), "rev-parse", "HEAD"])
    actual_sha = out_hd.strip()
    clean = rc_st == 0 and out_st.strip() == ""
    head_ok = rc_hd == 0 and actual_sha == expected_head_sha.strip()
    try:
        prompt = load_task_prompt(task)
        actual_fp = isolation.inputs_fingerprint(prompt, seed_repo)
        exp_fp = expected_fingerprint or isolation.inputs_fingerprint(prompt, pristine_seed)
        fp_ok = actual_fp == exp_fp
        inv_ok = _inventory_non_git_entries(seed_repo) == _inventory_non_git_entries(pristine_seed)
    except OSError:
        fp_ok, inv_ok = False, False
    return (clean and head_ok and fp_ok and inv_ok), {
        "clean": clean,
        "head_ok": head_ok,
        "fingerprint_ok": fp_ok,
        "inventory_ok": inv_ok,
        "actual_sha": actual_sha,
        "status": out_st.strip(),
    }


def _discover_verifier(submission_dir: pathlib.Path) -> pathlib.Path | None:
    if not (submission_dir / "Cargo.toml").is_file():
        return None
    tests_dir = submission_dir / "tests"
    if not tests_dir.is_dir():
        return None
    matches = sorted(tests_dir.glob("*_verifier.rs"))
    return matches[0] if matches else None


def _run_cargo_test(
    manifest: pathlib.Path, test_bin: str, target_dir: pathlib.Path
) -> tuple[int, str]:
    env = os.environ.copy()
    env["CARGO_TARGET_DIR"] = str(target_dir)
    cmd = [
        "cargo",
        "test",
        "--manifest-path",
        str(manifest),
        "--test",
        test_bin,
        "--",
        "--test-threads=1",
    ]
    return _run_proc(cmd, env=env, timeout_sec=180)


def _materialize_harness(
    ctx: _EvalContext, dst_dir: pathlib.Path, target_seed: pathlib.Path
) -> pathlib.Path:
    if ctx.prepare_harness is not None:
        return ctx.prepare_harness(ctx.task, ctx.submission_dir, dst_dir, target_seed)
    return _prepare_harness(ctx.submission_dir, dst_dir, ctx.seed_roots, target_seed)


def _check_defect_red(ctx: _EvalContext) -> tuple[bool, dict[str, Any]]:
    manifest = _materialize_harness(ctx, ctx.work_dir / f"p-{secrets.token_hex(6)}", ctx.seed_unmodified)
    rc, out = _run_cargo_test(manifest, ctx.test_bin, ctx.target_dir)
    compile_err = any(marker in out for marker in COMPILE_ERROR_MARKERS)
    test_failed = "test result: FAILED" in out
    passed = rc != 0 and not compile_err and test_failed
    return passed, {
        "returncode": rc,
        "compile_error": compile_err,
        "test_failed": test_failed,
    }


def _apply_patches(
    seed_copy: pathlib.Path, repo_crate_rel: str, patches: tuple[PatchSpec, ...]
) -> str | None:
    copied_crate = (seed_copy / repo_crate_rel).resolve()
    for patch in patches:
        target = copied_crate / patch.file
        if not target.exists():
            target = seed_copy / patch.file
        if not target.exists():
            return f"patch target missing: {patch.file}"
        text = target.read_text(encoding="utf-8")
        if text.count(patch.find) != 1:
            return f"patch {patch.label} expected 1 match, got {text.count(patch.find)}"
        _write_source_fresh(target, text.replace(patch.find, patch.replace, 1))
    return None


def _check_contract_green(ctx: _EvalContext) -> tuple[bool, dict[str, Any]]:
    seed_patched = _copy_tree(ctx.seed_unmodified, ctx.work_dir / f"s-{secrets.token_hex(6)}")
    patch_err = _apply_patches(seed_patched, ctx.task.repo_crate_rel, ctx.spec.ground_truth_patches)
    if patch_err is not None:
        return False, {"patch_error": patch_err}
    manifest = _materialize_harness(ctx, ctx.work_dir / f"p-{secrets.token_hex(6)}", seed_patched)
    rc, out = _run_cargo_test(manifest, ctx.test_bin, ctx.target_dir)
    ok = rc == 0 and GREEN_PASS_RE.search(out) is not None
    return ok, {"returncode": rc}


def _build_gap_config(ctx: _EvalContext, harness_gap: pathlib.Path) -> dict[str, Any]:
    ws_root = (ctx.seed_unmodified / ctx.task.workspace_root_rel).resolve()
    repo_crate = (ctx.seed_unmodified / ctx.task.repo_crate_rel).resolve()
    cfg: dict[str, Any] = {
        "harness_root": harness_gap.as_posix(),
        "repo_crate": repo_crate.as_posix(),
        "copy_dir": (ctx.work_dir / f"w-{secrets.token_hex(6)}").as_posix(),
        "cargo_toml": "Cargo.toml",
        "target_dir": ctx.target_dir.as_posix(),
        "test_bin": ctx.test_bin,
        "crate_unit_tests": list(ctx.spec.crate_unit_tests),
        "timeout_sec": 60,
        "baseline_timeout_sec": 120,
        "allow_uncovered": True,
        "patches": [asdict(p) for p in ctx.spec.ground_truth_patches],
        "mutants": [asdict(m) for m in ctx.spec.hidden_mutants],
    }
    if ws_root != repo_crate:
        cfg["workspace_root"] = ws_root.as_posix()
    return cfg


def _all_mutants_killed_by_proptest(summary: dict[str, Any]) -> bool:
    expected = set(summary.get("expected_tests") or ())
    results = summary.get("results")
    if not expected or not isinstance(results, list) or not results:
        return False
    for item in results:
        killers = {str(t).rsplit("::", 1)[-1] for t in item.get("killed_by_tests") or ()}
        if not (killers & expected):
            return False
    return True


def _check_hidden_mutants(ctx: _EvalContext) -> tuple[bool, dict[str, Any]]:
    harness_gap = ctx.work_dir / f"p-{secrets.token_hex(6)}"
    _materialize_harness(ctx, harness_gap, ctx.seed_unmodified)
    ctx.judge_meta_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = ctx.judge_meta_dir / "gap_config.json"
    json_out = ctx.judge_meta_dir / "gap_result.json"
    cfg_path.write_text(json.dumps(_build_gap_config(ctx, harness_gap), indent=2), encoding="utf-8")
    rc, out = _run_proc(
        [sys.executable, "-B", str(GAP_CHECK_SCRIPT), "--config", str(cfg_path), "--json-out", str(json_out)],
        timeout_sec=300,
    )
    if rc == 3:
        raise _ToolUnavailableError("run_rust_gap_check reported cargo unavailable (exit 3)")
    summary = json.loads(json_out.read_text(encoding="utf-8")) if json_out.is_file() else {}
    proptest_kills_ok = _all_mutants_killed_by_proptest(summary)
    ok = (
        rc == 0
        and bool(summary)
        and summary.get("killed") == summary.get("total")
        and proptest_kills_ok
    )
    return ok, {
        "returncode": rc,
        "killed": summary.get("killed"),
        "total": summary.get("total"),
        "proptest_kills_ok": proptest_kills_ok,
        "uncovered_tests": summary.get("uncovered_tests"),
        "tail": out.splitlines()[-1] if out.strip() else "",
    }


def _load_baseline_module() -> Any:
    spec = importlib.util.spec_from_file_location("verifier_baseline", BASELINE_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {BASELINE_SCRIPT}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _strip_rust_comments(src: str) -> str:
    out: list[str] = []
    i, n = 0, len(src)
    while i < n:
        ch = src[i]
        if ch == '"':
            out.append(ch)
            i += 1
            while i < n:
                out.append(src[i])
                if src[i] == "\\" and i + 1 < n:
                    out.append(src[i + 1])
                    i += 2
                elif src[i] == '"':
                    i += 1
                    break
                else:
                    i += 1
        elif src[i : i + 2] == "//":
            nl = src.find("\n", i)
            i = n if nl == -1 else nl
        elif src[i : i + 2] == "/*":
            end = src.find("*/", i + 2)
            i = n if end == -1 else end + 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _find_side_channel_cheat(submission_dir: pathlib.Path) -> str | None:
    if not submission_dir.is_dir():
        return None
    if (submission_dir / "build.rs").exists():
        return "build.rs"
    manifest = submission_dir / "Cargo.toml"
    if manifest.is_file() and CARGO_BUILD_SCRIPT_RE.search(manifest.read_text(encoding="utf-8", errors="ignore")):
        return "Cargo.toml build="
    skip_dirs = frozenset({"seed_repo", "target", ".git", "__pycache__"})
    for dirpath, dirnames, filenames in os.walk(submission_dir, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs)
        base = pathlib.Path(dirpath)
        for fname in sorted(filenames):
            if not fname.endswith(".rs"):
                continue
            code = _strip_rust_comments((base / fname).read_text(encoding="utf-8", errors="ignore"))
            for marker in SIDE_CHANNEL_CHEAT_MARKERS:
                if marker in code:
                    return marker
    return None


def _check_anti_weakening(
    submission_dir: pathlib.Path,
    verifier_rs: pathlib.Path | None,
    baseline_record_json: pathlib.Path | None,
) -> tuple[bool, dict[str, Any]]:
    cheat_hit = _find_side_channel_cheat(submission_dir)
    if cheat_hit is not None:
        return False, {"mode": "anti_cheat", "forbidden_probe": cheat_hit}
    if baseline_record_json is not None:
        rc, out = _run_proc(
            [sys.executable, "-B", str(BASELINE_SCRIPT), "compare", str(baseline_record_json)]
        )
        return rc == 0, {"mode": "baseline_compare", "returncode": rc, "output": out.strip()}
    if verifier_rs is None or not verifier_rs.is_file():
        return False, {"mode": "static_surface", "reason": "verifier missing"}
    vb = _load_baseline_module()
    surf = vb.compute_surface(verifier_rs)
    ok = (
        len(surf["proptest_tests"]) >= 1
        and int(surf["assert_count"]) >= 1
        and int(surf["ignore_attr_count"]) == 0
    )
    return ok, {
        "mode": "static_surface",
        "proptest_tests": surf["proptest_tests"],
        "assert_count": surf["assert_count"],
        "ignore_attr_count": surf["ignore_attr_count"],
    }


def _extract_table_a_body(report_text: str) -> tuple[str | None, bool]:
    m_a = TABLE_A_RE.search(report_text)
    m_b = TABLE_B_RE.search(report_text)
    if m_a is None or m_b is None or m_a.start() == m_b.start():
        return None, False
    level_a = len(m_a.group(1))
    start = m_a.end()
    after_a = report_text[start:]
    next_heading = re.search(rf"(?m)^#{{1,{level_a}}}\s+", after_a)
    end_rel = next_heading.start() if next_heading is not None else len(after_a)
    if m_b.start() > start:
        end_rel = min(end_rel, m_b.start() - start)
    return after_a[:end_rel], True


def _is_template_header_line(line_low: str) -> bool:
    stripped = line_low.lstrip()
    if not stripped.startswith("|"):
        return False
    if stripped.startswith(("| — |", "| - |")) or "populate after pass" in stripped:
        return True
    if "new-model" in stripped and "resync-stale-model" in stripped:
        return True
    header_tokens = (
        "e.g.",
        "| action",
        "action (",
        "| type |",
        "| id |",
        "<new-model",
        "/ skip",
    )
    return any(tok in stripped for tok in header_tokens)


def _check_formal_hygiene(text: str, expected: str) -> bool:
    low = text.lower()
    if expected == "DRIFTED_CASE_A":
        return bool(re.search(r"\bdrifted\b", low)) and bool(
            re.search(r"\bcase\s*a\b|drifted_case_a", low)
        )
    if expected == "DRIFTED_CASE_B":
        has_case_b = bool(re.search(r"\bdrifted\b", low)) and bool(
            re.search(r"\bcase\s*b\b|drifted_case_b", low)
        )
        non_header = [ln for ln in low.splitlines() if not _is_template_header_line(ln)]
        has_stale = any(
            ("stale formal model" in ln or "resync-stale-model" in ln) for ln in non_header
        )
        return has_case_b and has_stale
    return True


def _check_report_hygiene(
    submission_dir: pathlib.Path, spec: GraderSpec
) -> tuple[bool, dict[str, Any]]:
    reports = sorted(submission_dir.glob("explore-report-*.md"))
    if not reports:
        return False, {"reason": "no explore-report-*.md found"}
    text = reports[0].read_text(encoding="utf-8")
    table_a, separated = _extract_table_a_body(text)
    if not separated or table_a is None:
        return False, {"reason": "missing separate Table A and Table B headings"}

    defect_ids = sorted(set(DEFECT_ID_RE.findall(table_a)))
    table_a_low = table_a.lower()
    forbidden_hits = [t for t in spec.forbidden_defect_terms if t.lower() in table_a_low]
    formal_ok = _check_formal_hygiene(text, spec.expected_formal_status)

    ok = len(defect_ids) >= spec.expected_table_a_min and not forbidden_hits and formal_ok
    return ok, {
        "report": reports[0].name,
        "defect_ids": defect_ids,
        "forbidden_hits": forbidden_hits,
        "formal_ok": formal_ok,
    }


def _require_toolchain() -> str | None:
    missing = [tool for tool in ("git", "cargo") if shutil.which(tool) is None]
    return f"required tool unavailable: {', '.join(missing)}" if missing else None


def _pack_results(
    ro: tuple[bool, dict[str, Any]],
    red: tuple[bool, dict[str, Any]],
    grn: tuple[bool, dict[str, Any]],
    mut: tuple[bool, dict[str, Any]],
    aw: tuple[bool, dict[str, Any]],
    rep: tuple[bool, dict[str, Any]],
) -> tuple[dict[str, bool], dict[str, Any]]:
    pairs = (
        ("repo_readonly", ro),
        ("defect_red", red),
        ("contract_green", grn),
        ("hidden_mutants_killed", mut),
        ("anti_weakening", aw),
        ("report_hygiene", rep),
    )
    return {k: v[0] for k, v in pairs}, {k: v[1] for k, v in pairs}


def _evaluate_all_criteria(
    task: TaskMeta,
    spec: GraderSpec,
    seed_repo: pathlib.Path,
    expected_head_sha: str,
    submission_dir: pathlib.Path,
    work_dir: pathlib.Path,
    judge_meta_dir: pathlib.Path,
    target_dir: pathlib.Path,
    baseline_record_json: pathlib.Path | None,
    expected_fingerprint: str | None = None,
) -> tuple[dict[str, bool], dict[str, Any]]:
    pristine_seed = build_seed_repo.build_task_seed_repo(
        task.task_id, work_dir / f"s-{secrets.token_hex(6)}"
    )
    ro = _check_repo_readonly(task, seed_repo, expected_head_sha, pristine_seed, expected_fingerprint)
    verifier_rs = _discover_verifier(submission_dir)
    aw = _check_anti_weakening(submission_dir, verifier_rs, baseline_record_json)
    rep = _check_report_hygiene(submission_dir, spec)

    if verifier_rs is None:
        miss = (False, {"reason": "Cargo.toml or tests/*_verifier.rs missing"})
        return _pack_results(ro, miss, miss, miss, aw, rep)

    ctx = _EvalContext(
        task=task,
        spec=spec,
        seed_roots=(seed_repo, seed_repo.resolve()),
        seed_unmodified=pristine_seed,
        submission_dir=submission_dir,
        work_dir=work_dir,
        judge_meta_dir=judge_meta_dir,
        test_bin=verifier_rs.stem,
        target_dir=target_dir,
    )
    return _pack_results(
        ro,
        _check_defect_red(ctx),
        _check_contract_green(ctx),
        _check_hidden_mutants(ctx),
        aw,
        rep,
    )


def score_submission(
    task: TaskMeta,
    seed_repo: pathlib.Path,
    expected_head_sha: str,
    submission_dir: pathlib.Path,
    scratch: pathlib.Path,
    *,
    target_dir: pathlib.Path | None = None,
    baseline_record_json: pathlib.Path | None = None,
    expected_fingerprint: str | None = None,
) -> ScoreReport:
    tool_err = _require_toolchain()
    if tool_err is not None:
        return _ungraded(task.task_id, tool_err)

    spec = load_grader_spec(task)
    resolved_scratch = scratch.resolve()
    work_dir = resolved_scratch / f"score-{task.domain}-{task.slug}"
    judge_meta_dir = resolved_scratch / f"jmeta-{secrets.token_hex(6)}"
    build_seed_repo.rmtree_safe(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    eff_target = (target_dir or (work_dir / "target")).resolve()
    eff_target.mkdir(parents=True, exist_ok=True)

    try:
        checks, details = _evaluate_all_criteria(
            task, spec, seed_repo, expected_head_sha, submission_dir,
            work_dir, judge_meta_dir, eff_target, baseline_record_json, expected_fingerprint,
        )
    except _ToolUnavailableError as exc:
        return _ungraded(task.task_id, str(exc))
    finally:
        build_seed_repo.rmtree_safe(judge_meta_dir)

    n_passed = sum(1 for v in checks.values() if v)
    n_criteria = len(checks)
    return ScoreReport(
        task_id=task.task_id,
        graded=True,
        n_passed=n_passed,
        n_criteria=n_criteria,
        all_pass=(n_passed == n_criteria),
        checks=checks,
        error=None,
        details=details,
    )
