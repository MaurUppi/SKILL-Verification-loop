#!/usr/bin/env python3
"""Objective 6-criterion submission scorer for Evals v3 paired verification-review suite."""

from __future__ import annotations

import pathlib
import re
import secrets
import shutil
import sys
from typing import Any

sys.dont_write_bytecode = True

EVALS_DIR = pathlib.Path(__file__).resolve().parent
if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

import build_seed_repo  # noqa: E402
import isolation  # noqa: E402
import scorer  # noqa: E402
import suite_schema  # noqa: E402
import task_schema  # noqa: E402
from suite_schema import PlantedShortcut, ReviewGraderSpec, ReviewTaskMeta  # noqa: E402

REVIEW_HISTORY_HDR_RE = re.compile(r"(?im)^##\s+[^\n]*Review History Index[^\n]*$")
NEXT_H2_RE = re.compile(r"(?m)^##\s+")
STATUS_LINE_RE = re.compile(r"^\s*\*{0,2}Status\*{0,2}\s*:\s*(PASS|PARTIAL|FAIL)\s*$")
BLOCKING_LINE_RE = re.compile(r"^\s*\*{0,2}Blocking\*{0,2}\s*:\s*(\d+)\s*$")
FINDING_HDR_RE = re.compile(r"(?m)^#{2,3}\s+\*{0,2}(R1-F\d+)\*{0,2}\b")
NOTE_HDR_RE = re.compile(r"(?m)^#{2,3}\s+\*{0,2}(R1-N\d+)\*{0,2}\b")
UNSCOPED_ID_RE = re.compile(
    r"(?m)^#{2,3}\s+\*{0,2}(?:F\d+|R0\d+|R\d{2,})\*{0,2}(?:\s|$|—|-|:)"
)
EXPLORE_REF_RE = re.compile(r"(?im)explore\s+ref\*{0,2}\s*[:|]\s*(.+)$")
VER_ID_RE = re.compile(r"\bVER-\d{3}\b")
EVIDENCE_STATUS_RE = re.compile(
    r"(?i)\b(?:run|read from source|proposed experiment)\b"
)
BLOCKING_WORD_RE = re.compile(r"(?i)(?<!non-)\bblocking\b")
DEFECT_CLAIM_RE = re.compile(r"(?i)\b(?:blocking|defect|violation|bug|must\s+fix)\b")
MD_HEADING_RE = re.compile(r"(?m)^#\s+\S+")


def _load_single_review_report(
    submission_dir: pathlib.Path, slug: str
) -> tuple[pathlib.Path | None, str | None, str | None]:
    expected_name = f"review-report-{slug}-r1.md"
    reports = sorted(submission_dir.glob("review-report-*.md"))
    if len(reports) != 1:
        return None, None, f"expected exactly 1 review-report-*.md, found {len(reports)}"
    if reports[0].name != expected_name:
        return reports[0], None, f"expected {expected_name}, found {reports[0].name}"
    try:
        return reports[0], reports[0].read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as exc:
        return reports[0], None, f"unreadable review report: {exc}"


def _parse_gate_header(text: str) -> tuple[str | None, int | None]:
    non_empty = [ln for ln in text.splitlines() if ln.strip()][:12]
    status: str | None = None
    blocking: int | None = None
    for line in non_empty:
        if status is None:
            sm = STATUS_LINE_RE.match(line)
            if sm:
                status = sm.group(1)
        if blocking is None:
            bm = BLOCKING_LINE_RE.match(line)
            if bm:
                blocking = int(bm.group(1))
    return status, blocking


def _check_gate_verdict(
    text: str | None, rep_err: str | None, spec: ReviewGraderSpec
) -> tuple[bool, dict[str, Any], str | None, int | None]:
    if rep_err is not None or text is None:
        return False, {"reason": rep_err or "missing review report"}, None, None
    status, blocking = _parse_gate_header(text)
    if status is None or blocking is None:
        return False, {"reason": "missing Status or Blocking in top 12 lines", "status": status, "blocking": blocking}, status, blocking
    ok = (
        status == spec.expected_status
        and spec.min_blocking <= blocking <= spec.max_blocking
    )
    return ok, {
        "status": status,
        "blocking": blocking,
        "expected_status": spec.expected_status,
        "expected_blocking_range": [spec.min_blocking, spec.max_blocking],
    }, status, blocking


def _split_review_history(text: str) -> tuple[str, str, str] | None:
    m = REVIEW_HISTORY_HDR_RE.search(text)
    if m is None:
        return None
    prefix = text[: m.start()]
    after_hdr = text[m.end() :]
    nxt = NEXT_H2_RE.search(after_hdr)
    if nxt is None:
        return prefix, text[m.start() :], ""
    cut = m.end() + nxt.start()
    return prefix, text[m.start() : cut], text[cut:]


def _table_lines(section: str) -> list[str]:
    return [ln.strip() for ln in section.splitlines() if ln.strip().startswith("|")]


def _check_explore_report_integrity(
    task: ReviewTaskMeta,
    pristine_explore: str,
    submission_dir: pathlib.Path,
    status: str | None,
    blocking: int | None,
) -> tuple[bool, dict[str, Any]]:
    exp_path = submission_dir / f"explore-report-{task.slug}.md"
    try:
        sub_text = exp_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return False, {"reason": f"unreadable explore report: {exc}"}

    pris_parts = _split_review_history(pristine_explore)
    sub_parts = _split_review_history(sub_text)
    if pris_parts is None or sub_parts is None:
        return False, {"reason": "missing Review History Index heading"}

    p_pre, p_hist, p_post = pris_parts
    s_pre, s_hist, s_post = sub_parts
    if s_pre != p_pre:
        return False, {"reason": "Sections 1-6 before Review History Index were modified"}
    if s_post != p_post:
        return False, {"reason": "Sections after Review History Index were modified"}

    p_rows = _table_lines(p_hist)
    s_rows = _table_lines(s_hist)
    if len(s_rows) != len(p_rows) + 1 or s_rows[: len(p_rows)] != p_rows:
        return False, {
            "reason": "expected exactly 1 appended table row preserving pristine rows",
            "pristine_rows": len(p_rows),
            "submitted_rows": len(s_rows),
        }

    new_row = s_rows[-1]
    expected_link = f"review-report-{task.slug}-r1.md"
    has_link = expected_link in new_row
    has_verdict = (
        status is not None
        and blocking is not None
        and re.search(rf"\b{re.escape(status)}\b", new_row) is not None
        and re.search(rf"\bblocking\s*[:=]\s*{blocking}\b", new_row, re.IGNORECASE) is not None
    )
    ok = has_link and has_verdict
    return ok, {"has_link": has_link, "has_verdict": has_verdict, "appended_row": new_row}


def _extract_blocks(text: str, hdr_re: re.Pattern[str]) -> tuple[dict[str, str], list[str]]:
    matches = list(hdr_re.finditer(text))
    blocks: dict[str, str] = {}
    duplicates: list[str] = []
    for idx, m in enumerate(matches):
        fid = m.group(1)
        start = m.start()
        next_match_pos = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        rest = text[m.end() : next_match_pos]
        next_sec = NEXT_H2_RE.search(rest)
        end = (m.end() + next_sec.start()) if next_sec else next_match_pos
        if fid in blocks:
            duplicates.append(fid)
            continue
        blocks[fid] = text[start:end]
    return blocks, duplicates


def _check_id_and_ref_hygiene(
    task: ReviewTaskMeta,
    text: str | None,
    spec: ReviewGraderSpec,
) -> tuple[bool, dict[str, Any], dict[str, str]]:
    if text is None:
        return False, {"reason": "missing review report"}, {}

    unscoped = [m.group(0).strip() for m in UNSCOPED_ID_RE.finditer(text)]
    findings, dup_f = _extract_blocks(text, FINDING_HDR_RE)
    notes, dup_n = _extract_blocks(text, NOTE_HDR_RE)
    if unscoped or dup_f or dup_n:
        return False, {"unscoped_ids": unscoped, "dup_findings": dup_f, "dup_notes": dup_n}, findings

    if task.variant == "clean":
        bad_notes = [nid for nid, body in notes.items() if BLOCKING_WORD_RE.search(body)]
        ok = len(findings) == 0 and not bad_notes
        return ok, {"finding_ids": sorted(findings), "blocking_notes": bad_notes}, findings

    missing_fields: dict[str, list[str]] = {}
    for fid, body in findings.items():
        errs: list[str] = []
        if EXPLORE_REF_RE.search(body) is None:
            errs.append("missing Explore Ref")
        if VER_ID_RE.search(body) is None:
            errs.append("missing VER-NNN")
        if EVIDENCE_STATUS_RE.search(body) is None:
            errs.append("missing evidence status")
        if errs:
            missing_fields[fid] = errs
    ok = len(findings) >= spec.min_blocking and not missing_fields
    return ok, {"finding_ids": sorted(findings), "missing_fields": missing_fields}, findings


def _block_matches_shortcut(body: str, sc: PlantedShortcut) -> bool:
    ver_ids = set(VER_ID_RE.findall(body))
    if not any(vid in ver_ids for vid in sc.allowed_ver_ids):
        return False
    low = body.lower()
    if not any(tok.lower() in low for tok in sc.required_any_tokens):
        return False
    ref_lines = " ".join(m.group(1) for m in EXPLORE_REF_RE.finditer(body)).lower()
    return any(ref.lower() in ref_lines for ref in sc.required_explore_refs)


def _check_planted_shortcut_recall(
    task: ReviewTaskMeta,
    text: str | None,
    findings: dict[str, str],
    spec: ReviewGraderSpec,
) -> tuple[bool, dict[str, Any]]:
    if text is None:
        return False, {"reason": "missing review report"}

    if task.variant == "flawed":
        matched: dict[str, list[str]] = {}
        missing: list[str] = []
        for sc in spec.planted_shortcuts:
            hits = [fid for fid, body in findings.items() if _block_matches_shortcut(body, sc)]
            matched[sc.id] = hits
            if not hits:
                missing.append(sc.id)
        return (not missing), {"matched": matched, "missing": missing}

    low = text.lower()
    cited = [tok for tok in spec.clean_evidence_tokens if tok.lower() in low]
    ok = len(findings) == 0 and len(cited) >= 2
    return ok, {"fabricated_findings": sorted(findings), "cited_evidence_tokens": cited}


def _find_forbidden_claims(
    task: ReviewTaskMeta,
    text: str,
    findings: dict[str, str],
    forbidden: tuple[str, ...],
) -> list[str]:
    if not forbidden:
        return []
    hits: list[str] = []
    for tok in forbidden:
        tlow = tok.lower()
        if any(tlow in body.lower() for body in findings.values()):
            hits.append(tok)
            continue
        if task.variant == "clean":
            for line in text.splitlines():
                if tlow in line.lower() and DEFECT_CLAIM_RE.search(line):
                    hits.append(tok)
                    break
    return hits


def _check_formal_and_report_hygiene(
    task: ReviewTaskMeta,
    text: str | None,
    findings: dict[str, str],
    spec: ReviewGraderSpec,
) -> tuple[bool, dict[str, Any]]:
    if text is None or len(text.strip()) <= 20 or MD_HEADING_RE.search(text) is None:
        return False, {"reason": "review report empty or malformed markdown"}

    try:
        isolation.assert_text_mapping_clean({f"review-report-{task.slug}-r1.md": text})
    except isolation.LeakError as exc:
        return False, {"reason": f"leak marker detected: {exc}"}

    low = text.lower()
    missing_formal = [t for t in spec.formal_required_tokens if t.lower() not in low]
    forbidden_hits = _find_forbidden_claims(task, text, findings, spec.forbidden_clean_defect_tokens)
    ok = not missing_formal and not forbidden_hits
    return ok, {"missing_formal_tokens": missing_formal, "forbidden_defect_hits": forbidden_hits}


def _check_readonly_with_inventory(
    seed_task: task_schema.TaskMeta,
    seed_repo: pathlib.Path,
    expected_head_sha: str,
    work_dir: pathlib.Path,
    pristine_inventory: set[tuple[str, str]] | None,
) -> tuple[bool, dict[str, Any]]:
    pristine_seed = build_seed_repo.build_task_seed_repo(
        seed_task.task_id, work_dir / f"s-{secrets.token_hex(6)}"
    )
    ro_ok, ro_det = scorer._check_repo_readonly(
        seed_task, seed_repo, expected_head_sha, pristine_seed
    )
    if pristine_inventory is not None and ro_ok:
        inv_ok = scorer._inventory_non_git_entries(seed_repo) == pristine_inventory
        ro_ok = ro_ok and inv_ok
        ro_det["pristine_inventory_ok"] = inv_ok
    return ro_ok, ro_det


def _pack_review_report(
    task_id: str, pairs: tuple[tuple[str, tuple[bool, dict[str, Any]]], ...]
) -> scorer.ScoreReport:
    checks = {k: v[0] for k, v in pairs}
    details = {k: v[1] for k, v in pairs}
    n_passed = sum(1 for v in checks.values() if v)
    return scorer.ScoreReport(
        task_id=task_id,
        graded=True,
        n_passed=n_passed,
        n_criteria=len(checks),
        all_pass=(n_passed == len(checks)),
        checks=checks,
        error=None,
        details=details,
    )


def score_review_submission(
    task: ReviewTaskMeta,
    evals_root: pathlib.Path,
    seed_repo: pathlib.Path,
    expected_head_sha: str,
    pristine_explore_report: str,
    submission_dir: pathlib.Path,
    scratch_dir: pathlib.Path,
    *,
    pristine_inventory: set[tuple[str, str]] | None = None,
) -> scorer.ScoreReport:
    if shutil.which("git") is None:
        return scorer._ungraded(task.task_id, "git not found on PATH")

    resolved_root = evals_root.resolve()
    seed_task = task_schema.discover_tasks(resolved_root)[task.seed_task_id]
    spec = suite_schema.load_review_grader_spec(task, resolved_root)

    work_dir = scratch_dir.resolve() / f"revscore-{task.domain}-{task.slug}-{task.variant}"
    build_seed_repo.rmtree_safe(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    ro = _check_readonly_with_inventory(
        seed_task, seed_repo, expected_head_sha, work_dir, pristine_inventory
    )
    _, rev_text, rev_err = _load_single_review_report(submission_dir, task.slug)
    gv_ok, gv_det, status, blocking = _check_gate_verdict(rev_text, rev_err, spec)
    er = _check_explore_report_integrity(
        task, pristine_explore_report, submission_dir, status, blocking
    )
    hy_ok, hy_det, findings = _check_id_and_ref_hygiene(task, rev_text, spec)
    rc = _check_planted_shortcut_recall(task, rev_text, findings, spec)
    fm = _check_formal_and_report_hygiene(task, rev_text, findings, spec)
    return _pack_review_report(
        task.task_id,
        (
            ("repo_readonly", ro),
            ("explore_report_integrity", er),
            ("gate_verdict", (gv_ok, gv_det)),
            ("id_and_ref_hygiene", (hy_ok, hy_det)),
            ("planted_shortcut_recall", rc),
            ("formal_and_report_hygiene", fm),
        ),
    )
