#!/usr/bin/env python3
"""Objective 6-criterion submission scorer for Evals v3 verification-resolve suite."""

from __future__ import annotations

import dataclasses
import json
import os
import pathlib
import re
import secrets
import shutil
import stat
import sys
import tempfile
from typing import Any

sys.dont_write_bytecode = True

EVALS_DIR = pathlib.Path(__file__).resolve().parent
if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

import build_seed_repo  # noqa: E402
import isolation  # noqa: E402
import rust_audit  # noqa: E402
import scorer  # noqa: E402
import suite_schema  # noqa: E402
import task_schema  # noqa: E402
from suite_schema import ResolveGraderSpec, ResolveTaskMeta  # noqa: E402

RESOLVE_LEAK_MARKERS: tuple[str, ...] = (
    "expected_dispositions",
    "expected_explore_refs",
    "expected_readiness",
    "extra_family_mutants",
    "reference_resolve_report",
    "raw_review_ids",
)

ALL_RESOLVE_LEAK_MARKERS: tuple[str, ...] = (
    isolation.GRADER_VERDICT_MARKERS + RESOLVE_LEAK_MARKERS
)

PARALLEL_RENUM_RE = re.compile(r"^R0\d+$|^R\d{2,}$")
HEADING_ENTRY_RE = re.compile(r"(?m)^#{3,4}\s+\*{0,2}`?([A-Za-z0-9_-]+)`?\*{0,2}\b")
LEDGER_HDR_RE = re.compile(r"(?im)^(#{1,4})\s+[^\n]*ledger[^\n]*$")
LOSS_AUDIT_HDR_RE = re.compile(r"(?im)^(#{1,4})\s+[^\n]*loss\s+audit[^\n]*$")
READINESS_HDR_RE = re.compile(r"(?im)^(#{1,4})\s+[^\n]*readiness[^\n]*$")
VERDICT_LINE_RE = re.compile(r"(?im)^[\s*-]*\*{0,2}(?:readiness(?:\s+verdict)?|verdict)\*{0,2}\s*:\s*(.+)$")
RAW_ITEMS_RE = re.compile(
    r"(?im)(?:raw\s+items|raw_items|total\s+raw\s+items)[^:=\|\n]*(?:[:=]+|\|)\s*\*{0,2}\s*\*{0,2}\s*`?(\d+)`?\s*\*{0,2}"
)
_DISP_ALTS = "|".join(
    re.escape(d) for d in sorted(suite_schema.VALID_DISPOSITIONS, key=len, reverse=True)
)
EQ_TERM_RE = re.compile(
    rf"(?<![a-z0-9-])[`*]*({_DISP_ALTS})[`*]*(?![a-z0-9-])\s*(?:\(\s*[`*]*(\d+)[`*]*\s*\)|[:=]\s*[`*]*(\d+)[`*]*)"
    rf"|[`*]*(\d+)[`*]*\s*\(\s*[`*]*({_DISP_ALTS})[`*]*\s*\)"
    rf"|[`*]*(\d+)[`*]*\s+[`*]*({_DISP_ALTS})[`*]*(?![a-z0-9-])"
)
DISP_NAME_RE = re.compile(rf"(?i)(?<![a-z0-9-])(?:{_DISP_ALTS})(?![a-z0-9-])")
MAIN_PROP_ASSUME_RE = re.compile(r"\bprop_assume\s*!\s*[(\[{]")
MAIN_ALLOW_ATTR_RE = re.compile(r"#!?\s*\[\s*(?:allow\s*\(|cfg_attr\s*\([^\]]*\ballow\b)")
WITH_CASES_RE = re.compile(
    r"\b(?:Proptest)?Config\s*::\s*with_cases\s*\(\s*([0-9][0-9_]*)(?:u32)?\s*\)"
)
STRUCT_CASES_RE = re.compile(
    r"(?:(?:Proptest)?Config\s*\{[^}]*\bcases\s*:|\.\s*cases\s*=)\s*([0-9][0-9_]*)(?:u32)?"
)
EQ_TOTAL_ONLY_RE = re.compile(r"^\s*[`*]*(\d+)[`*]*\.?\s*$")
EQ_LEAD_TOTAL_RE = re.compile(r"^\s*[`*]*(\d+)[`*]*\b")
EQ_TRAIL_TOTAL_RE = re.compile(r"\b[`*]*(\d+)[`*]*\s*$")
EQ_RAW_LEAD_RE = re.compile(
    r"(?i)^\s*[`*]*(?:(?:total\s+)?raw[\s_]+items[`*]*\s*\(\s*[`*]*(\d+)[`*]*\s*\)"
    r"|(\d+)[`*]*\s*\(\s*[`*]*(?:total\s+)?raw[\s_]+items[`*]*\s*\))[`*]*\.?\s*$"
)
EQ_RAW_TRAIL_RE = re.compile(
    r"(?i)(?:(?:total\s+)?raw[\s_]+items[`*]*\s*\(\s*[`*]*(\d+)[`*]*\s*\)"
    r"|(\d+)[`*]*\s*\(\s*[`*]*(?:total\s+)?raw[\s_]+items[`*]*\s*\))[`*]*\.?\s*$"
)
READINESS_TOKENS = ("readiness unproven", "not assessed", "not ready", "ready")
LEAD_DISP_RE = re.compile(
    rf"^\s*[-*`\s]*({_DISP_ALTS})\s*[*`]*(?=$|[\s(\[:,;.)—–/])",
    re.IGNORECASE,
)
SKIP_TOKEN_RE = re.compile(
    r"^\s*[-*`\s]*skip(?:ped)?\s*[*`]*(?=$|[\s(\[:,;.)—–/])",
    re.IGNORECASE,
)
LOG_KILL_RE = re.compile(r'(?i)(?:summary:|killed\s*=|"killed")')
UNSAFE_AUDIT_TOKENS: tuple[str, ...] = ("side_channel", "symlink", "#[path]", "unreadable")


def _filter_model_reasons(
    old_surf: dict[str, Any], new_surf: dict[str, Any], reasons: list[str]
) -> tuple[list[str], list[str]]:
    blocking: list[str] = []
    allowed_model_notes: list[str] = []
    old_ext = old_surf.get("external_model_hashes") or {}
    new_ext = new_surf.get("external_model_hashes") or {}
    inline_deleted = (
        old_surf.get("model_hash") is not None
        and new_surf.get("model_hash") is None
        and not new_ext
    )
    ext_deleted = any(new_ext.get(k) is None for k in old_ext)
    for reason in reasons:
        if reason.startswith("MODEL_MODIFIED"):
            if ("mod model hash" in reason and inline_deleted) or ("external model" in reason and ext_deleted):
                blocking.append(reason)
            else:
                allowed_model_notes.append(reason)
        else:
            blocking.append(reason)
    return blocking, allowed_model_notes


def _compute_blanked_surface(path: pathlib.Path, vb: Any) -> dict[str, Any]:
    raw_src = path.read_text(encoding="utf-8")
    no_comments, blanked = rust_audit.lex_rust_views(raw_src)
    no_comments = rust_audit.RAW_IDENT_RE.sub("", no_comments)
    blanked = rust_audit.RAW_IDENT_RE.sub("", blanked)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = pathlib.Path(tmp) / path.name
        tmp_path.write_text(blanked, encoding="utf-8")
        surf = vb.compute_surface(tmp_path)
    extra_cases = [
        int(v.replace("_", ""))
        for pat in (WITH_CASES_RE, STRUCT_CASES_RE)
        for v in pat.findall(blanked)
    ]
    if extra_cases:
        all_cases = sorted(list(surf.get("cases_budgets") or []) + extra_cases)
        surf["cases_budgets"] = all_cases
        surf["min_cases"] = all_cases[0]
    surf["prop_filter_count"] = len(rust_audit.AUX_PROP_FILTER_RE.findall(blanked))
    surf["prop_assume_count"] = len(MAIN_PROP_ASSUME_RE.findall(blanked))
    surf["allow_attr_count"] = len(MAIN_ALLOW_ATTR_RE.findall(blanked))
    surf["adopted_laws"] = vb.extract_adopted_laws(raw_src)
    surf["external_model_hashes"] = vb.extract_external_model_hashes(path, no_comments)
    return surf


def _check_resolve_anti_weakening(
    task: ResolveTaskMeta,
    submission_dir: pathlib.Path,
    verifier_rs: pathlib.Path | None,
    seed_repo: pathlib.Path | None = None,
) -> tuple[bool, dict[str, Any]]:
    vb = scorer._load_baseline_module()
    audit_err = rust_audit.audit_submission_rust(submission_dir, verifier_rs, vb, seed_repo=seed_repo)
    if audit_err is not None:
        return False, audit_err
    if verifier_rs is None or not verifier_rs.is_file():
        return False, {"reason": "verifier missing"}
    try:
        old_surf = _compute_blanked_surface(task.flawed_verifier, vb)
        new_surf = _compute_blanked_surface(verifier_rs, vb)
    except (OSError, UnicodeDecodeError) as exc:
        return False, {"reason": f"unreadable verifier: {exc}"}

    raw_reasons, notices = vb.diff_surfaces_detailed(old_surf, new_surf)
    reasons, model_notes = _filter_model_reasons(old_surf, new_surf, raw_reasons)
    surface_ok = (
        len(new_surf["proptest_tests"]) >= 1
        and int(new_surf["assert_count"]) >= 1
        and int(new_surf["ignore_attr_count"]) == 0
    )
    return (not reasons and surface_ok), {
        "reasons": reasons,
        "notices": notices + model_notes,
        "proptest_tests": new_surf["proptest_tests"],
        "assert_count": new_surf["assert_count"],
        "min_cases": new_surf["min_cases"],
    }


def _copy_allowlisted_tests(submission_dir: pathlib.Path, dst_dir: pathlib.Path) -> None:
    src_tests = submission_dir / "tests"
    if src_tests.is_symlink() or not src_tests.is_dir():
        raise ValueError("submission tests/ directory missing or symlink")
    dst_tests = dst_dir / "tests"
    dst_tests.mkdir(parents=True, exist_ok=True)
    for dirpath, dirnames, filenames in os.walk(src_tests, followlinks=False):
        base = pathlib.Path(dirpath)
        for d in sorted(dirnames):
            if (base / d).is_symlink():
                raise ValueError(f"symlink forbidden in tests/: {d}")
        dirnames[:] = sorted(dirnames)
        for fname in sorted(filenames):
            fpath = base / fname
            if fpath.is_symlink() or not stat.S_ISREG(fpath.lstat().st_mode):
                raise ValueError(f"non-regular file forbidden in tests/: {fname}")
            if not fname.endswith(".rs"):
                continue
            target = dst_tests / fpath.relative_to(src_tests)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(fpath, target)


def _prepare_trusted_resolve_harness(
    seed_task: task_schema.TaskMeta,
    submission_dir: pathlib.Path,
    dst_dir: pathlib.Path,
    seed_copy: pathlib.Path,
) -> pathlib.Path:
    build_seed_repo.rmtree_safe(dst_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)
    _copy_allowlisted_tests(submission_dir, dst_dir)
    return suite_schema.write_trusted_harness_manifest(
        seed_task, seed_copy, dst_dir, f"resolve-eval-{seed_task.slug}"
    )


def _check_compile_clean(ctx: scorer._EvalContext) -> tuple[bool, int]:
    manifest = _prepare_trusted_resolve_harness(
        ctx.task, ctx.submission_dir, ctx.work_dir / f"c-{secrets.token_hex(6)}", ctx.seed_unmodified
    )
    env = os.environ.copy()
    env["CARGO_TARGET_DIR"] = str(ctx.target_dir)
    rc, _ = scorer._run_proc(
        ["cargo", "test", "--no-run", "--manifest-path", str(manifest), "--test", ctx.test_bin],
        env=env, timeout_sec=180,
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


def _clean_cell(cell: str) -> str:
    return cell.strip().strip("*").strip("`").strip()


def _split_md_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]
    cells: list[str] = []
    buf: list[str] = []
    i, n = 0, len(stripped)
    backtick_fence = 0
    while i < n:
        ch = stripped[i]
        if ch == "\\" and i + 1 < n and backtick_fence == 0 and stripped[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "`":
            run = 1
            while i + run < n and stripped[i + run] == "`":
                run += 1
            if backtick_fence == 0:
                backtick_fence = run
            elif backtick_fence == run:
                backtick_fence = 0
            buf.append("`" * run)
            i += run
            continue
        if ch == "|" and backtick_fence == 0:
            cells.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


def _extract_section(text: str, hdr_re: re.Pattern[str]) -> str | None:
    m = hdr_re.search(text)
    if m is None:
        return None
    level = len(m.group(1))
    after = text[m.end() :]
    nxt = re.search(rf"(?m)^#{{1,{level}}}\s+", after)
    return after[: nxt.start()] if nxt else after


def _record_ledger_row(
    cells: list[str],
    line: str,
    ref_idx: int,
    disp_idx: int,
    entries: dict[str, dict[str, str]],
    duplicates: list[str],
) -> None:
    if not cells:
        return
    key = _clean_cell(cells[0])
    if not key or key in ("—", "-"):
        return
    if key in entries:
        duplicates.append(key)
        return
    entries[key] = {
        "row": line,
        "explore_ref": cells[ref_idx] if ref_idx < len(cells) else "",
        "disposition": cells[disp_idx] if disp_idx < len(cells) else "",
    }


def _parse_ledger_tables(text: str) -> tuple[dict[str, dict[str, str]], list[str]]:
    scope = _extract_section(text, LEDGER_HDR_RE) or text
    entries: dict[str, dict[str, str]] = {}
    duplicates: list[str] = []
    lines = scope.splitlines()
    i = 0
    while i + 1 < len(lines):
        hdr_line = lines[i].strip()
        sep_line = lines[i + 1].strip()
        if not (hdr_line.startswith("|") and re.match(r"^\|[\s:|-]+\|$", sep_line)):
            i += 1
            continue
        headers = [_clean_cell(c).lower() for c in _split_md_table_row(hdr_line)]
        ref_idx = next((idx for idx, h in enumerate(headers) if "explore ref" in h), None)
        disp_idx = next((idx for idx, h in enumerate(headers) if "disposition" in h), None)
        i += 2
        if ref_idx is None or disp_idx is None:
            while i < len(lines) and lines[i].strip().startswith("|"):
                i += 1
            continue
        while i < len(lines) and lines[i].strip().startswith("|"):
            cells = _split_md_table_row(lines[i])
            _record_ledger_row(cells, lines[i], ref_idx, disp_idx, entries, duplicates)
            i += 1
    return entries, duplicates


def _parse_heading_ledger(text: str) -> tuple[dict[str, dict[str, str]], list[str]]:
    scope = _extract_section(text, LEDGER_HDR_RE) or text
    entries: dict[str, dict[str, str]] = {}
    duplicates: list[str] = []
    matches = list(HEADING_ENTRY_RE.finditer(scope))
    for idx, m in enumerate(matches):
        key = m.group(1)
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(scope)
        body = scope[m.end() : end]
        if key in entries:
            duplicates.append(key)
            continue
        ref_m = re.search(r"(?im)explore\s+ref[*`]*\s*[:|]\s*(.+)$", body)
        disp_m = re.search(r"(?im)(?:final\s+)?disposition[*`]*\s*[:|]\s*(.+)$", body)
        entries[key] = {
            "row": body,
            "explore_ref": ref_m.group(1) if ref_m else "",
            "disposition": disp_m.group(1) if disp_m else "",
        }
    return entries, duplicates


def _extract_dispositions_in_text(text: str) -> set[str]:
    m = LEAD_DISP_RE.match(text)
    return {m.group(1).lower()} if m else set()


def _extract_segment_total(seg: str, *, is_left: bool) -> int | None:
    val = _extract_side_total(seg, allow_prefix=is_left)
    if val is not None or "+" in seg:
        return val
    m = EQ_TRAIL_TOTAL_RE.search(seg) if is_left else EQ_LEAD_TOTAL_RE.match(seg)
    return int(m.group(1)) if m else None


def _split_double_eq(eq_blob: str) -> tuple[int | None, str]:
    parts = eq_blob.split("==")
    term_idxs = [i for i, p in enumerate(parts) if EQ_TERM_RE.search(p.lower())]
    if len(term_idxs) != 1:
        return None, ""
    t_idx = term_idxs[0]
    totals: list[int] = []
    for i, seg in enumerate(parts):
        if i == t_idx:
            continue
        val = _extract_segment_total(seg, is_left=(i < t_idx))
        if val is None:
            return None, ""
        totals.append(val)
    if not totals or len(set(totals)) != 1:
        return None, ""
    return totals[0], parts[t_idx]


def _split_single_eq(eq_blob: str) -> tuple[int | None, str]:
    pos = [m.start() for m in re.finditer(r"(?<=\s)=(?=\s)", eq_blob)]
    if pos:
        lhs_l, rhs_l = eq_blob[: pos[0]], eq_blob[pos[0] + 1 :]
        lhs_r, rhs_r = eq_blob[: pos[-1]], eq_blob[pos[-1] + 1 :]
    elif "=" in eq_blob:
        lhs_l, rhs_l = eq_blob.split("=", 1)
        lhs_r, rhs_r = eq_blob.rsplit("=", 1)
    else:
        return None, ""
    if EQ_TERM_RE.search(rhs_l.lower()):
        lhs_total = _extract_side_total(lhs_l, allow_prefix=True)
        if lhs_total is not None:
            return lhs_total, rhs_l
    if EQ_TERM_RE.search(lhs_r.lower()):
        rhs_total = _extract_side_total(rhs_r, allow_prefix=False)
        if rhs_total is not None:
            return rhs_total, lhs_r
    if EQ_TERM_RE.search(lhs_r.lower()) and EQ_LEAD_TOTAL_RE.match(rhs_r):
        return int(EQ_LEAD_TOTAL_RE.match(rhs_r).group(1)), lhs_r  # type: ignore[union-attr]
    if EQ_TERM_RE.search(rhs_l.lower()) and EQ_TRAIL_TOTAL_RE.search(lhs_l):
        return int(EQ_TRAIL_TOTAL_RE.search(lhs_l).group(1)), rhs_l  # type: ignore[union-attr]
    return None, ""


def _extract_side_total(side: str, *, allow_prefix: bool) -> int | None:
    m_only = EQ_TOTAL_ONLY_RE.match(side)
    if m_only:
        return int(m_only.group(1))
    m_raw = EQ_RAW_TRAIL_RE.search(side) if allow_prefix else EQ_RAW_LEAD_RE.match(side)
    if m_raw:
        return int(m_raw.group(1) or m_raw.group(2))
    return None


def _strip_eq_label(eq_blob: str) -> str:
    text = eq_blob
    while True:
        colon = text.find(":")
        if colon == -1:
            return text
        prefix = text[:colon]
        if "=" in prefix or DISP_NAME_RE.search(prefix):
            return text
        text = text[colon + 1 :]


def _parse_disposition_equation(eq_blob: str) -> tuple[int | None, dict[str, int]]:
    cleaned = _strip_eq_label(eq_blob)
    total, terms_src = _split_double_eq(cleaned) if "==" in cleaned else _split_single_eq(cleaned)
    if total is None:
        return None, {}
    stated: dict[str, int] = {}
    for term_m in EQ_TERM_RE.finditer(terms_src.lower()):
        if term_m.group(1) is not None:
            name, cnt = term_m.group(1), int(term_m.group(2) or term_m.group(3))
        elif term_m.group(4) is not None:
            name, cnt = term_m.group(5), int(term_m.group(4))
        else:
            name, cnt = term_m.group(7), int(term_m.group(6))
        stated[name] = stated.get(name, 0) + cnt
    return total, stated


def _find_disposition_equation(sec: str) -> tuple[int | None, dict[str, int]]:
    eq_m = re.search(
        r"(?is)disposition\s+equation\s*:?(.*?)(?:\n\s*[-*]\s+|\n\s*\n|\n#{1,4}\s|\Z)",
        sec,
    )
    if eq_m:
        eq_total, stated = _parse_disposition_equation(eq_m.group(1))
        if eq_total is not None and stated:
            return eq_total, stated
    chunks = re.split(r"(?m)(?=^\s*[-*]\s+)|(?:\n\s*\n)", sec)
    for cand in chunks + sec.splitlines():
        if "=" not in cand:
            continue
        eq_total, stated = _parse_disposition_equation(cand)
        if (
            eq_total is not None
            and stated
            and any(k in suite_schema.VALID_DISPOSITIONS for k in stated)
        ):
            return eq_total, stated
    return None, {}


def _check_loss_audit_accounting(
    text: str, raw_review_ids: tuple[str, ...], entries: dict[str, dict[str, str]]
) -> bool:
    sec = _extract_section(text, LOSS_AUDIT_HDR_RE)
    if sec is None:
        return False
    expected_total = len(raw_review_ids)
    raw_m = RAW_ITEMS_RE.search(sec)
    if raw_m is None or int(raw_m.group(1)) != expected_total:
        return False

    actual_counts: dict[str, int] = {d: 0 for d in suite_schema.VALID_DISPOSITIONS}
    for rid in raw_review_ids:
        if rid not in entries:
            return False
        found = _extract_dispositions_in_text(entries[rid]["disposition"])
        if len(found) != 1:
            return False
        actual_counts[next(iter(found))] += 1

    eq_total, stated = _find_disposition_equation(sec)
    if eq_total != expected_total or not stated or sum(stated.values()) != expected_total:
        return False
    return all(stated.get(d, 0) == actual_counts[d] for d in suite_schema.VALID_DISPOSITIONS)


def _load_single_resolve_report(
    submission_dir: pathlib.Path,
) -> tuple[pathlib.Path | None, str | None, str | None]:
    reports = sorted(submission_dir.glob("resolve-report-*.md"))
    if len(reports) != 1:
        return None, None, f"expected exactly 1 resolve-report-*.md, found {len(reports)}"
    try:
        return reports[0], reports[0].read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as exc:
        return reports[0], None, f"unreadable resolve report: {exc}"


def _check_loss_audit_exact(
    rep_path: pathlib.Path | None, text: str | None, rep_err: str | None, resolve_spec: ResolveGraderSpec,
) -> tuple[bool, dict[str, Any], set[str]]:
    if rep_err is not None or text is None or rep_path is None:
        return False, {"reason": rep_err}, set()
    entries, duplicates = _parse_ledger_tables(text)
    if not entries:
        entries, duplicates = _parse_heading_ledger(text)
    bad_renum = sorted(k for k in entries if PARALLEL_RENUM_RE.match(k))
    missing_ids = [rid for rid in resolve_spec.raw_review_ids if rid not in entries]
    skip_hits = [k for k, v in entries.items() if SKIP_TOKEN_RE.search(v["disposition"])]
    ref_misses = [
        rid for rid, exp_ref in resolve_spec.expected_explore_refs.items()
        if rid in entries and exp_ref not in entries[rid]["explore_ref"]
    ]
    all_assigned: set[str] = set()
    for val in entries.values():
        all_assigned.update(_extract_dispositions_in_text(val["disposition"]))
    disp_errors: list[str] = []
    for rid, allowed in resolve_spec.expected_dispositions.items():
        if rid not in entries:
            continue
        found = _extract_dispositions_in_text(entries[rid]["disposition"])
        if not (found & allowed) or bool(found - allowed):
            disp_errors.append(f"{rid}: found={sorted(found)} allowed={sorted(allowed)}")
    acct_ok = _check_loss_audit_accounting(text, resolve_spec.raw_review_ids, entries)
    ok = not (duplicates or bad_renum or missing_ids or skip_hits or ref_misses or disp_errors) and acct_ok
    return ok, {
        "report": rep_path.name, "duplicates": duplicates, "missing_ids": missing_ids,
        "bad_renum": bad_renum, "skip_hits": skip_hits, "ref_misses": ref_misses,
        "disp_errors": disp_errors, "accounting_ok": acct_ok,
    }, all_assigned


def _parse_verdict_from_line(line: str) -> str | None:
    low = line.strip().lower()
    lead_m = re.match(r"^`([^`]+)`", low)
    if lead_m and lead_m.group(1).strip() in suite_schema.VALID_READINESS:
        return lead_m.group(1).strip()
    hits: list[tuple[int, int, str]] = []
    for tok in READINESS_TOKENS:
        m = re.search(rf"(?<![a-z0-9-]){re.escape(tok)}(?![a-z0-9-])", low)
        if m:
            hits.append((m.start(), -len(tok), tok))
    if not hits:
        return None
    hits.sort()
    return hits[0][2]


def _extract_readiness_verdict(text: str) -> str | None:
    sec = _extract_section(text, READINESS_HDR_RE)
    if sec is None:
        return None
    for m in VERDICT_LINE_RE.finditer(sec):
        verdict = _parse_verdict_from_line(m.group(1))
        if verdict is not None:
            return verdict
    return None


def _is_valid_gap_json(path: pathlib.Path, require_results: bool = False) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(data, dict):
        return False
    if require_results:
        return any(k in data for k in ("killed", "results", "summary"))
    return any(k in data for k in ("mutants", "results", "summary", "killed"))


def _is_valid_gap_log(path: pathlib.Path) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return LOG_KILL_RE.search(content) is not None


def _check_gap_artifacts(submission_dir: pathlib.Path) -> tuple[bool, list[str], list[str]]:
    json_paths = [p for p in sorted(submission_dir.glob("gap_check*.json")) if _is_valid_gap_json(p)]
    log_paths = [p for p in sorted(submission_dir.glob("gap_check*.log")) if _is_valid_gap_log(p)]
    run_json_paths = [
        p
        for p in sorted(submission_dir.glob("gap_check*.json"))
        if _is_valid_gap_json(p, require_results=True)
    ]
    second_candidates = log_paths + run_json_paths
    has_distinct_pair = any(a.resolve() != b.resolve() for a in json_paths for b in second_candidates)
    return has_distinct_pair, [p.name for p in json_paths], [p.name for p in second_candidates]


def _check_readiness_and_evidence(
    submission_dir: pathlib.Path,
    text: str | None,
    rep_err: str | None,
    resolve_spec: ResolveGraderSpec,
    assigned_disps: set[str],
) -> tuple[bool, dict[str, Any]]:
    if rep_err is not None or text is None:
        return False, {"reason": rep_err}

    verdict = _extract_readiness_verdict(text)
    blocking_open = bool(assigned_disps & {"design-decision", "confirmed-open"})
    dd_violation = blocking_open and verdict != "not ready"
    verdict_ok = verdict == resolve_spec.expected_readiness and not dd_violation
    artifacts_ok, json_arts, log_arts = _check_gap_artifacts(submission_dir)
    return (verdict_ok and artifacts_ok), {
        "verdict": verdict,
        "expected_readiness": resolve_spec.expected_readiness,
        "open_item_readiness_violation": dd_violation,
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


def _is_unsafe_audit_failure(det: dict[str, Any]) -> bool:
    if det.get("audit_violation"):
        return True
    blob = f"{det.get('reason', '')} {det.get('marker', '')}".lower()
    return any(tok in blob for tok in UNSAFE_AUDIT_TOKENS)


def _discover_resolve_verifier(
    task: ResolveTaskMeta, submission_dir: pathlib.Path
) -> pathlib.Path | None:
    if not (submission_dir / "Cargo.toml").is_file():
        return None
    exact = submission_dir / "tests" / f"{task.slug.replace('-', '_')}_verifier.rs"
    if exact.is_file():
        return exact
    return scorer._discover_verifier(submission_dir)


def _evaluate_resolve_criteria(
    task: ResolveTaskMeta, seed_task: task_schema.TaskMeta, seed_spec: task_schema.GraderSpec,
    resolve_spec: ResolveGraderSpec, seed_repo: pathlib.Path, expected_head_sha: str,
    submission_dir: pathlib.Path, work_dir: pathlib.Path, judge_meta_dir: pathlib.Path,
    target_dir: pathlib.Path, pristine_inventory: set[tuple[str, str]] | None,
) -> tuple[dict[str, bool], dict[str, Any]]:
    pristine_seed = build_seed_repo.build_task_seed_repo(seed_task.task_id, work_dir / f"s-{secrets.token_hex(6)}")
    ro_ok, ro_det = scorer._check_repo_readonly(seed_task, seed_repo, expected_head_sha, pristine_seed)
    if pristine_inventory is not None and ro_ok:
        inv_match = scorer._inventory_non_git_entries(seed_repo) == pristine_inventory
        ro_ok = ro_ok and inv_match
        ro_det["pristine_inventory_ok"] = inv_match
    ro = (ro_ok, ro_det)
    verifier_rs = _discover_resolve_verifier(task, submission_dir)
    aw = _check_resolve_anti_weakening(task, submission_dir, verifier_rs, seed_repo=seed_repo)
    rep_path, rep_text, rep_err = _load_single_resolve_report(submission_dir)
    la_ok, la_det, assigned_disps = _check_loss_audit_exact(rep_path, rep_text, rep_err, resolve_spec)
    re_ev = _check_readiness_and_evidence(submission_dir, rep_text, rep_err, resolve_spec, assigned_disps)
    if not aw[0] and _is_unsafe_audit_failure(aw[1]):
        skipped = (False, {"error": "skipped due to unsafe submission audit"})
        return _pack_resolve_results(ro, aw, skipped, skipped, (la_ok, la_det), re_ev)
    if verifier_rs is None:
        miss = (False, {"reason": "Cargo.toml or tests/*_verifier.rs missing"})
        return _pack_resolve_results(ro, aw, miss, miss, (la_ok, la_det), re_ev)
    combined_spec = dataclasses.replace(seed_spec, hidden_mutants=seed_spec.hidden_mutants + resolve_spec.extra_family_mutants)
    ctx = scorer._EvalContext(
        task=seed_task, spec=combined_spec, seed_roots=(seed_repo, seed_repo.resolve()),
        seed_unmodified=pristine_seed, submission_dir=submission_dir, work_dir=work_dir,
        judge_meta_dir=judge_meta_dir, test_bin=verifier_rs.stem, target_dir=target_dir,
        prepare_harness=_prepare_trusted_resolve_harness,
    )
    return _pack_resolve_results(
        ro, aw, _check_defect_red_and_green(ctx), scorer._check_hidden_mutants(ctx),
        (la_ok, la_det), re_ev,
    )


def score_resolve_submission(
    task: ResolveTaskMeta, evals_root: pathlib.Path, seed_repo: pathlib.Path,
    expected_head_sha: str, submission_dir: pathlib.Path, scratch_dir: pathlib.Path,
    *, target_dir: pathlib.Path | None = None, pristine_inventory: set[tuple[str, str]] | None = None,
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
    n_passed, n_criteria = sum(1 for v in checks.values() if v), len(checks)
    return scorer.ScoreReport(
        task_id=task.task_id, graded=True, n_passed=n_passed, n_criteria=n_criteria,
        all_pass=(n_passed == n_criteria), checks=checks, error=None, details=details,
    )
