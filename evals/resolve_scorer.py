#!/usr/bin/env python3
"""Objective 6-criterion submission scorer for Evals v3 verification-resolve suite."""

from __future__ import annotations

import json
import os
import pathlib
import re
import secrets
import sys
from dataclasses import asdict
from typing import Any

sys.dont_write_bytecode = True

EVALS_DIR = pathlib.Path(__file__).resolve().parent
if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

import build_seed_repo  # noqa: E402
import scorer  # noqa: E402
import suite_schema  # noqa: E402
import task_schema  # noqa: E402
from suite_schema import ResolveGraderSpec, ResolveTaskMeta  # noqa: E402

HARDCODED_TEST_ATTR_RE = re.compile(r"#\s*\[\s*test\s*\]")
PARALLEL_RENUM_RE = re.compile(r"^R0\d+$|^R\d{2,}$")
HEADING_ENTRY_RE = re.compile(r"(?m)^###\s+\*{0,2}([A-Za-z0-9_-]+)\*{0,2}\b")
LOSS_AUDIT_HDR_RE = re.compile(r"(?im)^(#{1,4})\s+[^\n]*loss\s+audit[^\n]*$")
READINESS_HDR_RE = re.compile(r"(?im)^(#{1,4})\s+[^\n]*readiness[^\n]*$")
VERDICT_LINE_RE = re.compile(r"(?im)^[\s*-]*\*{0,2}(?:verdict|readiness)\*{0,2}\s*:\s*(.+)$")
RAW_ITEMS_RE = re.compile(r"(?im)(?:raw\s+items|raw_items|total\s+raw\s+items)[^\n]*?\b(\d+)\b")
EQ_COUNT_RE = re.compile(r"\((\d+)\)")
EQ_RHS_RE = re.compile(r"==\s*`?(\d+)`?")
READINESS_TOKENS = ("readiness unproven", "not assessed", "not ready", "ready")
SKIP_TOKEN_RE = re.compile(r"\bskip\b", re.IGNORECASE)


def _strip_proptest_blocks(cleaned_rust: str, vb: Any) -> str:
    out: list[str] = []
    idx = 0
    while True:
        m = re.search(r"\bproptest!\s*\{", cleaned_rust[idx:])
        if not m:
            out.append(cleaned_rust[idx:])
            break
        out.append(cleaned_rust[idx : idx + m.start()])
        brace_pos = idx + m.end() - 1
        res = vb.extract_delimited_block(cleaned_rust, brace_pos, "{", "}")
        if res is None:
            out.append(cleaned_rust[idx + m.start() :])
            break
        _, next_idx = res
        idx = next_idx
    return "".join(out)


def _check_resolve_anti_weakening(
    task: ResolveTaskMeta,
    submission_dir: pathlib.Path,
    verifier_rs: pathlib.Path | None,
) -> tuple[bool, dict[str, Any]]:
    cheat_hit = scorer._find_side_channel_cheat(submission_dir)
    if cheat_hit is not None:
        return False, {"reason": "side_channel_cheat", "marker": cheat_hit}
    if verifier_rs is None or not verifier_rs.is_file():
        return False, {"reason": "verifier missing"}

    vb = scorer._load_baseline_module()
    raw_src = verifier_rs.read_text(encoding="utf-8")
    outside = _strip_proptest_blocks(scorer._strip_rust_comments(raw_src), vb)
    if HARDCODED_TEST_ATTR_RE.search(outside):
        return False, {"reason": "hardcoded #[test] outside proptest! (VER-016)"}

    old_surf = vb.compute_surface(task.flawed_verifier)
    new_surf = vb.compute_surface(verifier_rs)
    reasons, notices = vb.diff_surfaces_detailed(old_surf, new_surf)
    surface_ok = (
        len(new_surf["proptest_tests"]) >= 1
        and int(new_surf["assert_count"]) >= 1
        and int(new_surf["ignore_attr_count"]) == 0
    )
    ok = not reasons and surface_ok
    return ok, {
        "reasons": reasons,
        "notices": notices,
        "proptest_tests": new_surf["proptest_tests"],
        "assert_count": new_surf["assert_count"],
        "min_cases": new_surf["min_cases"],
    }


def _check_compile_clean(ctx: scorer._EvalContext) -> tuple[bool, int]:
    manifest = scorer._prepare_harness(
        ctx.submission_dir,
        ctx.work_dir / f"c-{secrets.token_hex(6)}",
        ctx.seed_roots,
        ctx.seed_unmodified,
    )
    env = os.environ.copy()
    env["CARGO_TARGET_DIR"] = str(ctx.target_dir)
    rc, _ = scorer._run_proc(
        ["cargo", "test", "--no-run", "--manifest-path", str(manifest), "--test", ctx.test_bin],
        env=env,
        timeout_sec=180,
    )
    return rc == 0, rc


def _check_defect_red_and_green(ctx: scorer._EvalContext) -> tuple[bool, dict[str, Any]]:
    comp_ok, comp_rc = _check_compile_clean(ctx)
    if not comp_ok:
        return False, {"compile_ok": False, "compile_rc": comp_rc}
    red_ok, red_det = scorer._check_defect_red(ctx)
    grn_ok, grn_det = scorer._check_contract_green(ctx)
    return (comp_ok and red_ok and grn_ok), {
        "compile_ok": comp_ok,
        "red_ok": red_ok,
        "red": red_det,
        "green_ok": grn_ok,
        "green": grn_det,
    }


def _check_bug_family_mutants(
    ctx: scorer._EvalContext, extra_mutants: tuple[task_schema.MutantSpec, ...]
) -> tuple[bool, dict[str, Any]]:
    harness_gap = ctx.work_dir / f"p-{secrets.token_hex(6)}"
    scorer._prepare_harness(ctx.submission_dir, harness_gap, ctx.seed_roots, ctx.seed_unmodified)
    ctx.judge_meta_dir.mkdir(parents=True, exist_ok=True)
    cfg = scorer._build_gap_config(ctx, harness_gap)
    cfg["mutants"] = [asdict(m) for m in (ctx.spec.hidden_mutants + extra_mutants)]
    cfg_path = ctx.judge_meta_dir / "gap_config.json"
    json_out = ctx.judge_meta_dir / "gap_result.json"
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    rc, out = scorer._run_proc(
        [
            sys.executable, "-B", str(scorer.GAP_CHECK_SCRIPT),
            "--config", str(cfg_path), "--json-out", str(json_out),
        ],
        timeout_sec=300,
    )
    if rc == 3:
        raise scorer._ToolUnavailableError("run_rust_gap_check reported cargo unavailable (exit 3)")
    summary = json.loads(json_out.read_text(encoding="utf-8")) if json_out.is_file() else {}
    proptest_kills_ok = scorer._all_mutants_killed_by_proptest(summary)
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
        "tail": out.splitlines()[-1] if out.strip() else "",
    }


def _clean_cell(cell: str) -> str:
    return cell.strip().strip("*").strip("`").strip()


def _parse_markdown_ledger_tables(text: str) -> dict[str, dict[str, str]]:
    entries: dict[str, dict[str, str]] = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            headers = [_clean_cell(c).lower() for c in line.strip("|").split("|")]
            id_idx = 0
            ref_idx = next((idx for idx, h in enumerate(headers) if "explore ref" in h), None)
            disp_idx = next((idx for idx, h in enumerate(headers) if "disposition" in h), None)
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if cells:
                    key = _clean_cell(cells[id_idx])
                    if key and key not in ("—", "-"):
                        entries[key] = {
                            "row": lines[i],
                            "explore_ref": cells[ref_idx] if ref_idx is not None and ref_idx < len(cells) else lines[i],
                            "disposition": cells[disp_idx] if disp_idx is not None and disp_idx < len(cells) else lines[i],
                        }
                i += 1
            continue
        i += 1
    return entries


def _parse_heading_ledger_entries(text: str) -> dict[str, dict[str, str]]:
    entries: dict[str, dict[str, str]] = {}
    matches = list(HEADING_ENTRY_RE.finditer(text))
    for idx, m in enumerate(matches):
        key = m.group(1)
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[start:end]
        disp_m = re.search(r"(?im)(?:final\s+)?disposition\s*[:|]\s*(.+)$", body)
        entries[key] = {
            "row": body,
            "explore_ref": body,
            "disposition": disp_m.group(1) if disp_m else body,
        }
    return entries


def _extract_section(text: str, hdr_re: re.Pattern[str]) -> str | None:
    m = hdr_re.search(text)
    if m is None:
        return None
    level = len(m.group(1))
    after = text[m.end() :]
    nxt = re.search(rf"(?m)^#{{1,{level}}}\s+", after)
    return after[: nxt.start()] if nxt else after


def _extract_dispositions_in_text(text: str) -> set[str]:
    low = text.lower()
    return {
        disp
        for disp in suite_schema.VALID_DISPOSITIONS
        if re.search(rf"(?<![a-z0-9-]){re.escape(disp)}(?![a-z0-9-])", low)
    }


def _check_loss_audit_accounting(text: str, expected_total: int) -> bool:
    sec = _extract_section(text, LOSS_AUDIT_HDR_RE)
    if sec is None:
        return False
    raw_m = RAW_ITEMS_RE.search(sec)
    if raw_m is None or int(raw_m.group(1)) != expected_total:
        return False
    for line in sec.splitlines():
        rhs_m = EQ_RHS_RE.search(line)
        if rhs_m and int(rhs_m.group(1)) == expected_total:
            counts = [int(c) for c in EQ_COUNT_RE.findall(line[: rhs_m.start()])]
            if counts and sum(counts) == expected_total:
                return True
    return False


def _load_single_resolve_report(submission_dir: pathlib.Path) -> tuple[pathlib.Path | None, str | None, str | None]:
    reports = sorted(submission_dir.glob("resolve-report-*.md"))
    if len(reports) != 1:
        return None, None, f"expected exactly 1 resolve-report-*.md, found {len(reports)}"
    return reports[0], reports[0].read_text(encoding="utf-8"), None


def _check_loss_audit_exact(
    submission_dir: pathlib.Path, resolve_spec: ResolveGraderSpec
) -> tuple[bool, dict[str, Any], set[str]]:
    rep_path, text, err = _load_single_resolve_report(submission_dir)
    if err is not None or text is None or rep_path is None:
        return False, {"reason": err}, set()

    entries = _parse_markdown_ledger_tables(text)
    if not entries:
        entries = _parse_heading_ledger_entries(text)

    bad_renum = sorted(k for k in entries if PARALLEL_RENUM_RE.match(k))
    missing_ids = [rid for rid in resolve_spec.raw_review_ids if rid not in entries]
    skip_hits = [k for k, v in entries.items() if SKIP_TOKEN_RE.search(v["disposition"])]

    ref_misses = [
        rid
        for rid, exp_ref in resolve_spec.expected_explore_refs.items()
        if rid in entries and exp_ref not in entries[rid]["explore_ref"]
    ]
    disp_errors: list[str] = []
    all_assigned_disps: set[str] = set()
    for key, val in entries.items():
        all_assigned_disps.update(_extract_dispositions_in_text(val["disposition"]))

    for rid, allowed in resolve_spec.expected_dispositions.items():
        if rid not in entries:
            continue
        found = _extract_dispositions_in_text(entries[rid]["disposition"])
        if not (found & allowed) or bool(found - allowed):
            disp_errors.append(f"{rid}: found={sorted(found)} allowed={sorted(allowed)}")

    acct_ok = _check_loss_audit_accounting(text, len(resolve_spec.raw_review_ids))
    ok = (
        not bad_renum
        and not missing_ids
        and not skip_hits
        and not ref_misses
        and not disp_errors
        and acct_ok
    )
    return ok, {
        "report": rep_path.name,
        "missing_ids": missing_ids,
        "bad_renum": bad_renum,
        "skip_hits": skip_hits,
        "ref_misses": ref_misses,
        "disp_errors": disp_errors,
        "accounting_ok": acct_ok,
    }, all_assigned_disps


def _extract_readiness_verdict(text: str) -> str | None:
    sec = _extract_section(text, READINESS_HDR_RE) or text
    candidates: list[str] = []
    for m in VERDICT_LINE_RE.finditer(sec):
        candidates.append(m.group(1).lower())
    if not candidates and sec is not text:
        candidates.append(sec.lower())
    for blob in candidates:
        for tok in READINESS_TOKENS:
            if re.search(rf"(?<![a-z0-9-]){re.escape(tok)}(?![a-z0-9-])", blob):
                return tok
    return None


def _check_readiness_and_evidence(
    submission_dir: pathlib.Path,
    resolve_spec: ResolveGraderSpec,
    assigned_disps: set[str],
) -> tuple[bool, dict[str, Any]]:
    _, text, err = _load_single_resolve_report(submission_dir)
    if err is not None or text is None:
        return False, {"reason": err}

    verdict = _extract_readiness_verdict(text)
    dd_violation = "design-decision" in assigned_disps and verdict != "not ready"
    verdict_ok = verdict == resolve_spec.expected_readiness and not dd_violation

    json_arts = [p.name for p in sorted(submission_dir.glob("gap_check*.json")) if p.is_file() and p.stat().st_size > 0]
    log_arts = [
        p.name
        for p in sorted(list(submission_dir.glob("gap_check*.log")) + list(submission_dir.glob("gap_check*run*.json")))
        if p.is_file() and p.stat().st_size > 0
    ]
    artifacts_ok = bool(json_arts) and bool(log_arts)
    return (verdict_ok and artifacts_ok), {
        "verdict": verdict,
        "expected_readiness": resolve_spec.expected_readiness,
        "design_decision_violation": dd_violation,
        "gap_json_artifacts": json_arts,
        "gap_log_artifacts": log_arts,
    }


def _pack_resolve_results(
    ro: tuple[bool, dict[str, Any]],
    aw: tuple[bool, dict[str, Any]],
    rg: tuple[bool, dict[str, Any]],
    mut: tuple[bool, dict[str, Any]],
    la: tuple[bool, dict[str, Any]],
    re_ev: tuple[bool, dict[str, Any]],
) -> tuple[dict[str, bool], dict[str, Any]]:
    pairs = (
        ("repo_readonly", ro),
        ("anti_weakening", aw),
        ("defect_red_and_green", rg),
        ("bug_family_mutants_killed", mut),
        ("loss_audit_exact", la),
        ("readiness_and_evidence", re_ev),
    )
    return {k: v[0] for k, v in pairs}, {k: v[1] for k, v in pairs}


def _evaluate_resolve_criteria(
    task: ResolveTaskMeta,
    seed_task: task_schema.TaskMeta,
    seed_spec: task_schema.GraderSpec,
    resolve_spec: ResolveGraderSpec,
    seed_repo: pathlib.Path,
    expected_head_sha: str,
    submission_dir: pathlib.Path,
    work_dir: pathlib.Path,
    judge_meta_dir: pathlib.Path,
    target_dir: pathlib.Path,
    pristine_inventory: set[tuple[str, str]] | None,
) -> tuple[dict[str, bool], dict[str, Any]]:
    pristine_seed = build_seed_repo.build_task_seed_repo(
        seed_task.task_id, work_dir / f"s-{secrets.token_hex(6)}"
    )
    ro_ok, ro_det = scorer._check_repo_readonly(seed_task, seed_repo, expected_head_sha, pristine_seed)
    if pristine_inventory is not None and ro_ok:
        inv_match = scorer._inventory_non_git_entries(seed_repo) == pristine_inventory
        ro_ok = ro_ok and inv_match
        ro_det["pristine_inventory_ok"] = inv_match
    ro = (ro_ok, ro_det)

    verifier_rs = scorer._discover_verifier(submission_dir)
    aw = _check_resolve_anti_weakening(task, submission_dir, verifier_rs)
    la_ok, la_det, assigned_disps = _check_loss_audit_exact(submission_dir, resolve_spec)
    re_ev = _check_readiness_and_evidence(submission_dir, resolve_spec, assigned_disps)

    if verifier_rs is None:
        miss = (False, {"reason": "Cargo.toml or tests/*_verifier.rs missing"})
        return _pack_resolve_results(ro, aw, miss, miss, (la_ok, la_det), re_ev)

    ctx = scorer._EvalContext(
        task=seed_task,
        spec=seed_spec,
        seed_roots=(seed_repo, seed_repo.resolve()),
        seed_unmodified=pristine_seed,
        submission_dir=submission_dir,
        work_dir=work_dir,
        judge_meta_dir=judge_meta_dir,
        test_bin=verifier_rs.stem,
        target_dir=target_dir,
    )
    return _pack_resolve_results(
        ro,
        aw,
        _check_defect_red_and_green(ctx),
        _check_bug_family_mutants(ctx, resolve_spec.extra_family_mutants),
        (la_ok, la_det),
        re_ev,
    )


def score_resolve_submission(
    task: ResolveTaskMeta,
    evals_root: pathlib.Path,
    seed_repo: pathlib.Path,
    expected_head_sha: str,
    submission_dir: pathlib.Path,
    scratch_dir: pathlib.Path,
    *,
    target_dir: pathlib.Path | None = None,
    pristine_inventory: set[tuple[str, str]] | None = None,
) -> scorer.ScoreReport:
    tool_err = scorer._require_toolchain()
    if tool_err is not None:
        return scorer._ungraded(task.task_id, tool_err)

    resolved_root = evals_root.resolve()
    seed_task = task_schema.discover_tasks(resolved_root)[task.seed_task_id]
    seed_spec = task_schema.load_grader_spec(seed_task)
    resolve_spec = suite_schema.load_resolve_grader_spec(task, resolved_root)

    resolved_scratch = scratch_dir.resolve()
    work_dir = resolved_scratch / f"rscore-{task.domain}-{task.slug}"
    judge_meta_dir = resolved_scratch / f"rjmeta-{secrets.token_hex(6)}"
    build_seed_repo.rmtree_safe(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    eff_target = (target_dir or (work_dir / "target")).resolve()
    eff_target.mkdir(parents=True, exist_ok=True)

    try:
        checks, details = _evaluate_resolve_criteria(
            task, seed_task, seed_spec, resolve_spec, seed_repo, expected_head_sha,
            submission_dir, work_dir, judge_meta_dir, eff_target, pristine_inventory,
        )
    except scorer._ToolUnavailableError as exc:
        return scorer._ungraded(task.task_id, str(exc))
    finally:
        build_seed_repo.rmtree_safe(judge_meta_dir)

    n_passed = sum(1 for v in checks.values() if v)
    n_criteria = len(checks)
    return scorer.ScoreReport(
        task_id=task.task_id,
        graded=True,
        n_passed=n_passed,
        n_criteria=n_criteria,
        all_pass=(n_passed == n_criteria),
        checks=checks,
        error=None,
        details=details,
    )
