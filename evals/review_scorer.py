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

REVIEW_LEAK_MARKERS: tuple[str, ...] = (
    "pair_spec",
    "planted_shortcuts",
    "expected_status",
    "reference_review",
    "clean_evidence_tokens",
    "formal_required_tokens",
    "forbidden_clean_defect_tokens",
)

ALL_REVIEW_LEAK_MARKERS: tuple[str, ...] = (
    isolation.GRADER_VERDICT_MARKERS + REVIEW_LEAK_MARKERS
)

REVIEW_HISTORY_HDR_RE = re.compile(r"(?im)^##\s+[^\n]*Review History Index[^\n]*$")
NEXT_H2_RE = re.compile(r"(?m)^##\s+")
STATUS_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s+)?\*{0,2}`?Status`?\*{0,2}\s*:\s*\*{0,2}\s*\*{0,2}`?(PASS|PARTIAL|FAIL)`?\*{0,2}(?:\s*\([^)]*\))?\s*$"
)
BLOCKING_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s+)?\*{0,2}`?Blocking`?\*{0,2}\s*:\s*\*{0,2}\s*\*{0,2}`?(\d+)`?\*{0,2}(?:\s*\([^)]*\))?\s*$"
)
FINDING_HDR_RE = re.compile(r"(?m)^#{2,4}\s+\*{0,2}`?(R1-F\d+)`?\*{0,2}\b")
NOTE_HDR_RE = re.compile(r"(?m)^#{2,4}\s+\*{0,2}`?(R1-N\d+)`?\*{0,2}\b")
NOTE_ROW_RE = re.compile(r"(?m)^\|\s*\*{0,2}`?(R1-N\d+)`?\*{0,2}\s*\|(.*)$")
UNSCOPED_ID_RE = re.compile(
    r"(?m)^#{2,4}\s+\*{0,2}`?(?:F\d+|R0\d+|R\d{2,})`?\*{0,2}(?:\s|$|—|-|:)"
)
EXPLORE_REF_RE = re.compile(r"(?im)explore\s+ref[*`]*\s*[:|]\s*(.+)$")
VER_ID_RE = re.compile(r"\bVER-(?:00[1-9]|01[0-6])\b")
EVIDENCE_STATUS_RE = re.compile(
    r"(?im)(?:evidence\s*status|证据状态)\s*[*:`\s]+[^\n]*\b(?:run|read from source|proposed experiment)\b"
)
NON_BLOCKING_TAG_RE = re.compile(r"(?i)\bnon-blocking\b")
SEVERITY_LINE_RE = re.compile(r"(?i)^\s*(?:[-*]|\d+\.)?\s*\*{0,2}severity\*{0,2}\s*[:|]")
BLOCKING_WORD_RE = re.compile(r"(?i)(?<!non-)\bblocking\b")
DEFECT_CLAIM_RE = re.compile(r"(?i)(?<!non-)\b(?:blocking|defect|violation|bug|must\s+fix)\b")
NEGATION_RE = re.compile(
    r"(?i)\b(?:"
    r"not\s+(?:a|an|blocking|case\s*b|stale|violat\w*)"
    r"|rather\s+than|instead\s+of|does\s+not|is\s+not|isn't|unlike"
    r"|(?:no|zero)\s+(?:blocking|defect|bug|violation|issue)s?"
    r"|non-defect"
    r"|no\s+[^\n.;!?]{0,40}\bfound"
    r"|neither|never|without"
    r"|vs|versus|clamps?|intentional|expected|valid|legitimate|correct(?:ly)?|confirmed\s+case\s*a"
    r")\b"
)
CLAUSE_SPLIT_RE = re.compile(
    r"(?i)[.;!?—]+|\band\s+(?:confirmed|catches|verified)\b|\b(?:while|whereas|vs\.?|versus)\b|,\s*(?=(?:confirming|catching)\b)"
)
PLACEHOLDER_ROW_TOKEN = "*(no reviews recorded yet)*"
MD_HEADING_RE = re.compile(r"(?m)^#\s+\S+")

FORMAL_EQUIV_RES: dict[str, re.Pattern[str]] = {
    "case a": re.compile(r"(?i)\bcase\s*a\b|drifted_case_a"),
    "case b": re.compile(r"(?i)\bcase\s*b\b|drifted_case_b"),
    "resync-stale-model": re.compile(r"(?i)resync-stale-model|stale\s+formal\s+model"),
}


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


def _non_empty_lines(section: str) -> list[str]:
    return [ln.rstrip() for ln in section.splitlines() if ln.strip()]


def _row_matches_verdict(row: str, status: str | None, blocking: int | None) -> bool:
    if status is None or blocking is None:
        return False
    has_status = re.search(rf"\b{re.escape(status)}\b", row) is not None
    has_blocking = (
        re.search(
            rf"\bblocking`?\*{{0,2}}(?:\s*[:=]\s*\*{{0,2}}\s*\*{{0,2}}`?(?<!\d){blocking}(?!\d)"
            rf"|\s*\(\s*\*{{0,2}}`?(?<!\d){blocking}(?!\d)`?\*{{0,2}}\s*\)"
            rf"|\s+\*{{0,2}}`?(?<!\d){blocking}(?!\d))"
            rf"|(?<!\d){blocking}(?!\d)`?\*{{0,2}}\s+\*{{0,2}}`?blocking\b",
            row,
            re.IGNORECASE,
        )
        is not None
    )
    return has_status and has_blocking


def _section7_row_change_ok(p_lines: list[str], s_lines: list[str]) -> bool:
    if not s_lines or not s_lines[-1].lstrip().startswith("|"):
        return False
    if len(s_lines) == len(p_lines) + 1 and s_lines[: len(p_lines)] == p_lines:
        return True
    return (
        len(p_lines) >= 1
        and PLACEHOLDER_ROW_TOKEN in p_lines[-1]
        and len(s_lines) == len(p_lines)
        and s_lines[:-1] == p_lines[:-1]
        and s_lines[-1] != p_lines[-1]
    )


def _check_explore_report_integrity(
    task: ReviewTaskMeta,
    pristine_explore: str,
    submission_dir: pathlib.Path,
    status: str | None,
    blocking: int | None,
) -> tuple[bool, dict[str, Any]]:
    exp_path = submission_dir / f"explore-report-{task.slug}.md"
    try:
        sub_text = exp_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError) as exc:
        return False, {"reason": f"unreadable explore report: {exc}"}

    pris_parts = _split_review_history(pristine_explore.replace("\r\n", "\n"))
    sub_parts = _split_review_history(sub_text)
    if pris_parts is None or sub_parts is None:
        return False, {"reason": "missing Review History Index heading"}

    p_pre, p_hist, p_post = pris_parts
    s_pre, s_hist, s_post = sub_parts
    if s_pre != p_pre or s_post != p_post:
        return False, {"reason": "Sections outside Review History Index were modified"}

    p_lines, s_lines = _non_empty_lines(p_hist), _non_empty_lines(s_hist)
    if not _section7_row_change_ok(p_lines, s_lines):
        return False, {
            "reason": "Section 7 must preserve pristine lines plus 1 appended row or replace the placeholder row",
            "pristine_lines": len(p_lines),
            "submitted_lines": len(s_lines),
        }

    new_row = s_lines[-1]
    has_link = f"review-report-{task.slug}-r1.md" in new_row
    has_verdict = _row_matches_verdict(new_row, status, blocking)
    return (has_link and has_verdict), {
        "has_link": has_link,
        "has_verdict": has_verdict,
        "appended_row": new_row,
    }


def _extract_blocks(text: str, hdr_re: re.Pattern[str]) -> tuple[dict[str, str], list[str]]:
    matches = list(hdr_re.finditer(text))
    blocks: dict[str, str] = {}
    duplicates: list[str] = []
    for idx, m in enumerate(matches):
        fid = m.group(1)
        next_pos = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        next_sec = NEXT_H2_RE.search(text[m.end() : next_pos])
        end = (m.end() + next_sec.start()) if next_sec else next_pos
        if fid in blocks:
            duplicates.append(fid)
            continue
        blocks[fid] = text[m.start() : end]
    return blocks, duplicates


def _extract_all_notes(text: str) -> tuple[dict[str, str], list[str]]:
    notes, duplicates = _extract_blocks(text, NOTE_HDR_RE)
    for m in NOTE_ROW_RE.finditer(text):
        nid = m.group(1)
        if nid in notes:
            duplicates.append(nid)
            continue
        notes[nid] = m.group(0)
    return notes, duplicates


def _is_blocking_finding(body: str) -> bool:
    lines = [ln for ln in body.splitlines() if ln.strip()]
    if not lines:
        return True
    if NON_BLOCKING_TAG_RE.search(lines[0]):
        return False
    if BLOCKING_WORD_RE.search(lines[0]):
        return True
    return not any(
        SEVERITY_LINE_RE.search(ln) and NON_BLOCKING_TAG_RE.search(ln)
        for ln in lines[1:]
    )


def _has_unnegated_blocking(body: str) -> bool:
    for seg in re.split(r"[\n.;!?]+", body):
        if BLOCKING_WORD_RE.search(seg) and not NEGATION_RE.search(seg):
            return True
    return False


def _validate_flawed_findings(
    findings: dict[str, str], blocking: int | None, spec: ReviewGraderSpec
) -> tuple[bool, dict[str, Any]]:
    blocking_ids = sorted(fid for fid, body in findings.items() if _is_blocking_finding(body))
    missing_fields: dict[str, list[str]] = {}
    for fid, body in findings.items():
        errs: list[str] = []
        if EXPLORE_REF_RE.search(body) is None:
            errs.append("missing Explore Ref")
        if VER_ID_RE.search(body) is None:
            errs.append("missing valid VER-001..VER-016")
        if EVIDENCE_STATUS_RE.search(body) is None:
            errs.append("missing labeled Evidence status")
        if errs:
            missing_fields[fid] = errs
    count_ok = (
        blocking is not None
        and len(blocking_ids) == blocking
        and len(blocking_ids) >= spec.min_blocking
    )
    ok = count_ok and not missing_fields
    return ok, {
        "finding_ids": sorted(findings),
        "blocking_finding_ids": blocking_ids,
        "header_blocking": blocking,
        "missing_fields": missing_fields,
    }


def _check_id_and_ref_hygiene(
    task: ReviewTaskMeta,
    text: str | None,
    blocking: int | None,
    spec: ReviewGraderSpec,
) -> tuple[bool, dict[str, Any], dict[str, str]]:
    if text is None:
        return False, {"reason": "missing review report"}, {}

    unscoped = [m.group(0).strip() for m in UNSCOPED_ID_RE.finditer(text)]
    findings, dup_f = _extract_blocks(text, FINDING_HDR_RE)
    notes, dup_n = _extract_all_notes(text)
    if unscoped or dup_f or dup_n:
        return False, {"unscoped_ids": unscoped, "dup_findings": dup_f, "dup_notes": dup_n}, findings

    if task.variant == "clean":
        bad_notes = [nid for nid, body in notes.items() if _has_unnegated_blocking(body)]
        ok = len(findings) == 0 and not bad_notes
        return ok, {"finding_ids": sorted(findings), "blocking_notes": bad_notes}, findings

    ok, det = _validate_flawed_findings(findings, blocking, spec)
    return ok, det, findings


def _block_matches_shortcut(body: str, sc: PlantedShortcut) -> bool:
    ver_ids = set(VER_ID_RE.findall(body))
    if not any(vid in ver_ids for vid in sc.allowed_ver_ids):
        return False
    low = body.lower()
    if not any(tok.lower() in low for tok in sc.required_any_tokens):
        return False
    ref_lines = " ".join(m.group(1) for m in EXPLORE_REF_RE.finditer(body)).lower()
    return any(ref.lower() in ref_lines for ref in sc.required_explore_refs)


def _has_distinct_assignment(candidates: list[list[str]]) -> bool:
    used: set[str] = set()

    def _dfs(idx: int) -> bool:
        if idx == len(candidates):
            return True
        for fid in candidates[idx]:
            if fid not in used:
                used.add(fid)
                if _dfs(idx + 1):
                    return True
                used.remove(fid)
        return False

    return _dfs(0)


def _check_planted_shortcut_recall(
    task: ReviewTaskMeta,
    text: str | None,
    findings: dict[str, str],
    spec: ReviewGraderSpec,
) -> tuple[bool, dict[str, Any]]:
    if text is None:
        return False, {"reason": "missing review report"}

    if task.variant == "flawed":
        blocking_blocks = {
            fid: body for fid, body in findings.items() if _is_blocking_finding(body)
        }
        matched: dict[str, list[str]] = {}
        missing: list[str] = []
        cand_lists: list[list[str]] = []
        for sc in spec.planted_shortcuts:
            hits = [fid for fid, body in blocking_blocks.items() if _block_matches_shortcut(body, sc)]
            matched[sc.id] = hits
            cand_lists.append(hits)
            if not hits:
                missing.append(sc.id)
        distinct_ok = (not missing) and _has_distinct_assignment(cand_lists)
        return distinct_ok, {"matched": matched, "missing": missing, "distinct_assignment": distinct_ok}

    low = text.lower()
    cited = [tok for tok in spec.clean_evidence_tokens if tok.lower() in low]
    ok = len(findings) == 0 and len(cited) >= 2
    return ok, {"fabricated_findings": sorted(findings), "cited_evidence_tokens": cited}


def _matches_formal_token(text: str, token: str) -> bool:
    equiv = FORMAL_EQUIV_RES.get(token.lower())
    if equiv is not None:
        return equiv.search(text) is not None
    return token.lower() in text.lower()


def _line_has_unnegated_forbidden(line: str, tlow: str) -> bool:
    for seg in CLAUSE_SPLIT_RE.split(line):
        seg_low = seg.lower()
        if tlow not in seg_low or DEFECT_CLAIM_RE.search(seg) is None:
            continue
        for m in re.finditer(re.escape(tlow), seg_low):
            win = seg[max(0, m.start() - 60) : min(len(seg), m.end() + 60)]
            if NEGATION_RE.search(win) is None:
                return True
    return False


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
        if task.variant == "clean" and any(
            _line_has_unnegated_forbidden(line, tlow) for line in text.splitlines()
        ):
            hits.append(tok)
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
        isolation.assert_text_mapping_clean(
            {f"review-report-{task.slug}-r1.md": text}, markers=ALL_REVIEW_LEAK_MARKERS
        )
    except isolation.LeakError as exc:
        return False, {"reason": f"leak marker detected: {exc}"}

    missing_formal = [t for t in spec.formal_required_tokens if not _matches_formal_token(text, t)]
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
    seed_tasks = task_schema.discover_tasks(resolved_root)
    if task.seed_task_id not in seed_tasks:
        raise ValueError(f"{task.task_id}: unknown seed_task_id '{task.seed_task_id}'")
    seed_task = seed_tasks[task.seed_task_id]
    spec = suite_schema.load_review_grader_spec(task, resolved_root)

    work_dir = scratch_dir.resolve() / f"revscore-{task.domain}-{task.slug}-{task.variant}"
    build_seed_repo.rmtree_safe(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    try:
        ro = _check_readonly_with_inventory(seed_task, seed_repo, expected_head_sha, work_dir, pristine_inventory)
    except scorer._ToolUnavailableError as exc:
        return scorer._ungraded(task.task_id, str(exc))

    _, rev_text, rev_err = _load_single_review_report(submission_dir, task.slug)
    gv_ok, gv_det, status, blocking = _check_gate_verdict(rev_text, rev_err, spec)
    er = _check_explore_report_integrity(task, pristine_explore_report, submission_dir, status, blocking)
    hy_ok, hy_det, findings = _check_id_and_ref_hygiene(task, rev_text, blocking, spec)
    return _pack_review_report(
        task.task_id,
        (
            ("repo_readonly", ro),
            ("explore_report_integrity", er),
            ("gate_verdict", (gv_ok, gv_det)),
            ("id_and_ref_hygiene", (hy_ok, hy_det)),
            ("planted_shortcut_recall", _check_planted_shortcut_recall(task, rev_text, findings, spec)),
            ("formal_and_report_hygiene", _check_formal_and_report_hygiene(task, rev_text, findings, spec)),
        ),
    )
