#!/usr/bin/env python3
"""Optional read-only gate check and formal-verification target draft generator.

Reads a completed `explore-report-<slug>.md` (with Append-Only Implementation & Merge
Record and Formal Verification Handoff sections), validates handoff readiness gates
against the target git repository, and prints a tool-agnostic target table draft (plus
verified mutation candidates when a `gap_check_*.json` config is present).

Zero dependency on external formal-verification skills or plugins. Never modifies the
target repository or the input report.

Exit codes:
  0 - HANDOFF GATE: READY (all gates passed; safe to start formal verification)
  1 - HANDOFF GATE: BLOCKED (one or more mandatory gates failed)
  2 - HANDOFF GATE: PREVIEW_ONLY (--allow-unmerged used while gates are unmet)
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any

sys.dont_write_bytecode = True

HEX_SHA_RE = re.compile(r"\b([0-9a-fA-F]{7,40})\b")
META_LINE_RE = re.compile(r"^\s*-\s+\*\*(.+?)\*\*\s*[:：]\s*(.+?)\s*$")
MD_CODE_RE = re.compile(r"`([^`]+)`")
JSON_PATH_RE = re.compile(r"`?([^\s`\"']+/gap_check[^\s`\"']*\.json)`?")
PY_GAP_PATH_RE = re.compile(r"`?([^\s`\"']+/gap_check[^\s`\"']*\.py)`?")

MERGED_DISPOSITIONS = {
    "merged",
    "merged-with-changes",
    "no-code-change-adopted",
    "already-in-repo",
}


@dataclass
class GateIssue:
    gate: str
    severity: str  # "BLOCK" or "WARN"
    message: str


@dataclass
class ParsedReport:
    path: pathlib.Path
    meta: dict[str, str] = field(default_factory=dict)
    sections: dict[str, str] = field(default_factory=dict)
    review_rows: list[dict[str, str]] = field(default_factory=list)
    impl_rows: list[dict[str, str]] = field(default_factory=list)
    handoff_rows: list[dict[str, str]] = field(default_factory=list)
    gap_json_paths: list[pathlib.Path] = field(default_factory=list)
    gap_py_paths: list[pathlib.Path] = field(default_factory=list)


def strip_md(value: str) -> str:
    s = value.strip()
    s = re.sub(r"^\*\*(.+)\*\*$", r"\1", s).strip()
    if s.startswith("`") and s.endswith("`") and s.count("`") == 2:
        s = s[1:-1].strip()
    return s


def first_code_or_text(value: str) -> str:
    m = MD_CODE_RE.search(value)
    return m.group(1).strip() if m else strip_md(value)


def extract_sha(value: str) -> str | None:
    cleaned = value.strip()
    if "<" in cleaned and ">" in cleaned:
        return None
    m = HEX_SHA_RE.search(cleaned)
    return m.group(1) if m else None


def run_git(
    repo: pathlib.Path, *args: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def split_sections(text: str) -> tuple[str, dict[str, str]]:
    lines = text.splitlines()
    header_lines: list[str] = []
    sections: dict[str, list[str]] = {}
    current_title: str | None = None
    for line in lines:
        if line.startswith("## "):
            current_title = line[3:].strip()
            sections[current_title] = []
        elif current_title is None:
            header_lines.append(line)
        else:
            sections[current_title].append(line)
    return "\n".join(header_lines), {k: "\n".join(v) for k, v in sections.items()}


def parse_meta_block(text: str) -> dict[str, str]:
    meta: dict[str, str] = {}
    for line in text.splitlines():
        m = META_LINE_RE.match(line)
        if m:
            key = m.group(1).strip()
            val = m.group(2).strip()
            meta[key] = val
    return meta


def parse_markdown_table(section_text: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    lines = section_text.splitlines()
    idx = 0
    while idx < len(lines):
        line = lines[idx].strip()
        if line.startswith("|") and line.endswith("|") and idx + 1 < len(lines):
            sep = lines[idx + 1].strip()
            if sep.startswith("|") and set(sep.replace("|", "").replace(":", "").replace("-", "").strip()) == set():
                headers = [strip_md(c) for c in line.strip("|").split("|")]
                idx += 2
                while idx < len(lines):
                    rline = lines[idx].strip()
                    if not (rline.startswith("|") and rline.endswith("|")):
                        break
                    cells = [c.strip() for c in rline.strip("|").split("|")]
                    if len(cells) < len(headers):
                        cells += [""] * (len(headers) - len(cells))
                    row = {headers[i]: cells[i] for i in range(len(headers))}
                    # Ignore placeholder dash-only rows
                    non_empty = [
                        strip_md(v)
                        for v in row.values()
                        if strip_md(v) not in ("", "—", "-", "*(no reviews recorded yet)*")
                    ]
                    if non_empty:
                        rows.append(row)
                    idx += 1
                continue
        idx += 1
    return rows


def find_section(sections: dict[str, str], keywords: tuple[str, ...]) -> str:
    for title, body in sections.items():
        low = title.lower()
        if any(k.lower() in low for k in keywords):
            return body
    return ""


def get_meta(meta: dict[str, str], keys: tuple[str, ...]) -> str:
    for k, v in meta.items():
        low = k.lower()
        for target in keys:
            if target.lower() in low:
                return v
    return ""


def get_cell(row: dict[str, str], keys: tuple[str, ...]) -> str:
    for k, v in row.items():
        low = k.lower()
        for target in keys:
            if target.lower() in low:
                return v
    return ""


def parse_report(report_path: pathlib.Path) -> ParsedReport:
    text = report_path.read_text(encoding="utf-8")
    header_text, sections = split_sections(text)
    parsed = ParsedReport(path=report_path, sections=sections)
    parsed.meta.update(parse_meta_block(header_text))

    review_sec = find_section(
        sections, ("review history index", "评审与处置追踪索引", "评审索引")
    )
    impl_sec = find_section(
        sections, ("implementation & merge record", "implementation record", "实施落地记录")
    )
    handoff_sec = find_section(
        sections,
        (
            "formal verification handoff",
            "formal-verification handoff",
            "formal-verify handoff",
            "formal verify handoff",
            "交接清单",
        ),
    )

    if impl_sec:
        parsed.meta.update(parse_meta_block(impl_sec))
    if handoff_sec:
        parsed.meta.update(parse_meta_block(handoff_sec))

    if review_sec:
        parsed.review_rows = parse_markdown_table(review_sec)
    if impl_sec:
        parsed.impl_rows = parse_markdown_table(impl_sec)
    if handoff_sec:
        parsed.handoff_rows = parse_markdown_table(handoff_sec)

    for m in JSON_PATH_RE.finditer(text):
        p = pathlib.Path(m.group(1))
        if not p.is_absolute():
            p = (report_path.parent / p).resolve()
        if p not in parsed.gap_json_paths:
            parsed.gap_json_paths.append(p)

    for m in PY_GAP_PATH_RE.finditer(text):
        p = pathlib.Path(m.group(1))
        if not p.is_absolute():
            p = (report_path.parent / p).resolve()
        if p not in parsed.gap_py_paths:
            parsed.gap_py_paths.append(p)

    return parsed


def classify_action(row: dict[str, str]) -> str:
    raw_action = strip_md(get_cell(row, ("action", "动作"))).lower()
    if raw_action in ("new-model", "new", "create"):
        return "new-model"
    if raw_action in ("resync-stale-model", "resync", "sync", "refresh"):
        return "resync-stale-model"
    if raw_action in ("skip", "none", "proptest-only"):
        return "skip"
    # Fallback to Recommended Engine(s) column when Action column is omitted
    engine = strip_md(get_cell(row, ("recommended engine", "engine", "工具", "引擎"))).lower()
    if engine.startswith("skip") or engine == "none":
        return "skip"
    if "resync" in engine or "stale" in engine:
        return "resync-stale-model"
    return "new-model"


def extract_explore_ids(raw: str) -> list[str]:
    return re.findall(r"\b([VP]\d+|C\d+)\b", raw)


def extract_source_file(raw_source: str) -> str:
    cleaned = first_code_or_text(raw_source)
    return cleaned.split(":", 1)[0].strip()


def evaluate_gates(
    parsed: ParsedReport,
    repo_override: pathlib.Path | None,
) -> tuple[list[GateIssue], pathlib.Path | None, str | None, str | None]:
    issues: list[GateIssue] = []

    # G1: Latest review gate must be PASS with Blocking: 0
    if not parsed.review_rows:
        issues.append(
            GateIssue(
                "G1_REVIEW",
                "BLOCK",
                "No review round recorded in Review History Index; run verification-review first.",
            )
        )
    else:
        latest = parsed.review_rows[-1]
        gate_text = get_cell(latest, ("gate result", "门禁结果", "verdict", "status"))
        has_pass = re.search(r"\bPASS\b", gate_text) is not None
        blocking_m = re.search(r"Blocking\s*[:：]\s*(\d+)", gate_text, re.IGNORECASE)
        blocking_cnt = int(blocking_m.group(1)) if blocking_m else None
        if not has_pass or (blocking_cnt is not None and blocking_cnt > 0):
            issues.append(
                GateIssue(
                    "G1_REVIEW",
                    "BLOCK",
                    f"Latest review gate is not PASS with Blocking: 0 (found: '{gate_text}').",
                )
            )

    # G2: Target repository exists and is a git repo
    repo_raw = get_meta(parsed.meta, ("target repository", "目标仓库"))
    repo_path: pathlib.Path | None = None
    if repo_override is not None:
        repo_path = repo_override.resolve()
    elif repo_raw and not ("<" in repo_raw and ">" in repo_raw):
        repo_path = pathlib.Path(first_code_or_text(repo_raw)).resolve()

    head_sha: str | None = None
    if repo_path is None or not repo_path.is_dir():
        issues.append(
            GateIssue(
                "G2_REPO",
                "BLOCK",
                f"Target Repository is missing or does not exist (value='{repo_raw}'). "
                "Fill Section 8 (Implementation & Merge Record) or pass --repo.",
            )
        )
    else:
        chk = run_git(repo_path, "rev-parse", "--is-inside-work-tree")
        if chk.returncode != 0 or chk.stdout.strip() != "true":
            issues.append(
                GateIssue(
                    "G2_REPO",
                    "BLOCK",
                    f"Target Repository '{repo_path}' is not a valid git work tree.",
                )
            )
        else:
            head_proc = run_git(repo_path, "rev-parse", "HEAD")
            if head_proc.returncode == 0:
                head_sha = head_proc.stdout.strip()

    # G3: Post-Merge Commit SHA exists and is an ancestor of HEAD
    post_raw = get_meta(
        parsed.meta, ("post-merge commit sha", "merged commit sha", "实施后提交")
    )
    post_sha = extract_sha(post_raw) if post_raw else None
    if not post_sha:
        issues.append(
            GateIssue(
                "G3_MERGE_SHA",
                "BLOCK",
                "Missing valid Post-Merge Commit SHA in Implementation & Merge Record. "
                "Merge approved fixes into the target repository and record the commit SHA first.",
            )
        )
    elif repo_path is not None and head_sha is not None:
        anc = run_git(repo_path, "merge-base", "--is-ancestor", post_sha, "HEAD")
        if anc.returncode != 0:
            issues.append(
                GateIssue(
                    "G3_MERGE_SHA",
                    "BLOCK",
                    f"Post-Merge Commit SHA '{post_sha}' is not an ancestor of repo HEAD '{head_sha[:12]}'.",
                )
            )
        else:
            full_post = run_git(repo_path, "rev-parse", post_sha).stdout.strip()
            post_sha = full_post
            if full_post != head_sha:
                cnt_proc = run_git(
                    repo_path, "rev-list", "--count", f"{full_post}..HEAD"
                )
                ahead = cnt_proc.stdout.strip() if cnt_proc.returncode == 0 else "?"
                issues.append(
                    GateIssue(
                        "G3_MERGE_SHA",
                        "WARN",
                        f"Repo HEAD ({head_sha[:12]}) is {ahead} commit(s) ahead of Post-Merge SHA ({full_post[:12]}); "
                        "verify target source lines against current HEAD before modeling.",
                    )
                )

    # G4 & G5: Handoff table exists, has actionable targets, and new-model items are merged
    if not parsed.handoff_rows:
        issues.append(
            GateIssue(
                "G5_HANDOFF_TABLE",
                "BLOCK",
                "Missing Formal Verification Handoff table in report. Append Section 9 from explore-report-template.md.",
            )
        )
    else:
        impl_by_id: dict[str, str] = {}
        impl_by_law: dict[str, str] = {}
        for irow in parsed.impl_rows:
            eid = strip_md(get_cell(irow, ("explore id", "编号")))
            law_ref = strip_md(get_cell(irow, ("law ref", "定律编号")))
            disp = strip_md(
                get_cell(irow, ("disposition in repo", "disposition", "落地状态", "状态"))
            ).lower()
            if eid:
                impl_by_id[eid] = disp
            if law_ref:
                for tok in re.findall(r"[A-Za-z]+\d+", law_ref):
                    impl_by_law[tok] = disp

        actionable = 0
        for hrow in parsed.handoff_rows:
            action = classify_action(hrow)
            if action == "skip":
                continue
            actionable += 1
            if action == "new-model":
                ref_text = (
                    get_cell(hrow, ("explore ref", "explore id", "law / symbol", "定律"))
                    + " "
                    + get_cell(hrow, ("law / symbol", "symbol", "目标"))
                )
                eids = extract_explore_ids(ref_text)
                law_ids = re.findall(r"\b((?:TS|L)\d+)\b", ref_text)
                matched_disps: list[str] = []
                for eid in eids:
                    if eid in impl_by_id:
                        matched_disps.append(impl_by_id[eid])
                if not matched_disps:
                    for lid in law_ids:
                        if lid in impl_by_law:
                            matched_disps.append(impl_by_law[lid])

                if not parsed.impl_rows:
                    issues.append(
                        GateIssue(
                            "G4_ITEM_MERGED",
                            "BLOCK",
                            f"New-model target '{strip_md(get_cell(hrow, ('law / symbol', 'target', '目标')))}' "
                            "cannot be verified because Implementation & Merge Record table is missing.",
                        )
                    )
                elif matched_disps and not any(d in MERGED_DISPOSITIONS for d in matched_disps):
                    issues.append(
                        GateIssue(
                            "G4_ITEM_MERGED",
                            "BLOCK",
                            f"New-model target '{strip_md(get_cell(hrow, ('law / symbol', 'target', '目标')))}' "
                            f"has non-merged disposition(s): {matched_disps}.",
                        )
                    )
                elif not matched_disps:
                    issues.append(
                        GateIssue(
                            "G4_ITEM_MERGED",
                            "WARN",
                            f"Could not match target '{strip_md(get_cell(hrow, ('law / symbol', 'target', '目标')))}' "
                            "to a row in Implementation & Merge Record by Explore ID or Law ID; verify merge status manually.",
                        )
                    )

        if actionable == 0:
            issues.append(
                GateIssue(
                    "G5_HANDOFF_TABLE",
                    "BLOCK",
                    "Formal Verification Handoff table has zero actionable targets (all rows are 'skip').",
                )
            )

    return issues, repo_path, post_sha, head_sha


def check_mutation_candidates(
    repo: pathlib.Path | None,
    target_crate: str,
    target_files: set[str],
    json_paths: list[pathlib.Path],
) -> tuple[list[dict[str, Any]], list[str]]:
    candidates: list[dict[str, Any]] = []
    notes: list[str] = []
    if not json_paths:
        return candidates, notes

    for cfg_path in json_paths:
        if not cfg_path.is_file():
            notes.append(f"Referenced JSON mutation config not found on disk: {cfg_path}")
            continue
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            notes.append(f"Failed to parse mutation config {cfg_path}: {exc}")
            continue
        mutants = cfg.get("mutants", [])
        for mut in mutants:
            mfile = str(mut.get("file", "")).lstrip("./")
            # Match either crate-relative ("src/sink.rs") or repo-relative ("raat-client/src/sink.rs")
            candidate_rel_paths = [mfile]
            if target_crate and not mfile.startswith(target_crate + "/"):
                candidate_rel_paths.insert(0, f"{target_crate}/{mfile}")

            matched_target = None
            for crp in candidate_rel_paths:
                if not target_files or any(
                    tf == crp or tf.endswith("/" + mfile) or mfile.endswith("/" + tf)
                    for tf in target_files
                ):
                    matched_target = crp
                    break
            if matched_target is None:
                continue

            status = "UNCHECKED_NO_REPO"
            match_count: int | None = None
            resolved_rel = matched_target
            if repo is not None:
                disk_file: pathlib.Path | None = None
                for crp in candidate_rel_paths:
                    p = repo / crp
                    if p.is_file():
                        disk_file = p
                        resolved_rel = crp
                        break
                if disk_file is None:
                    status = "FILE_MISSING_IN_REPO"
                else:
                    src_text = disk_file.read_text(encoding="utf-8", errors="replace")
                    match_count = src_text.count(str(mut.get("find", "")))
                    status = (
                        "CANDIDATE"
                        if match_count == 1
                        else f"STALE (matches={match_count})"
                    )

            candidates.append(
                {
                    "id": mut.get("id", "unknown"),
                    "file": resolved_rel,
                    "status": status,
                    "find": mut.get("find", ""),
                    "replace": mut.get("replace", ""),
                    "intent": mut.get("intent", ""),
                    "config": str(cfg_path),
                }
            )
    return candidates, notes


def print_handoff_draft(
    parsed: ParsedReport,
    gate_label: str,
    issues: list[GateIssue],
    repo_path: pathlib.Path | None,
    post_sha: str | None,
    head_sha: str | None,
    scope_mode: str,
    mutation_candidates: list[dict[str, Any]],
    mutation_notes: list[str],
) -> None:
    print(f"HANDOFF GATE: {gate_label}")
    print(f"SOURCE_REPORT: {parsed.path}")
    print(f"TARGET_REPO: {repo_path or 'UNRESOLVED'}")
    print(f"POST_MERGE_SHA: {post_sha or 'MISSING'}")
    print(f"CURRENT_HEAD_SHA: {head_sha or 'UNKNOWN'}")
    print(f"SCOPE_MODE: {scope_mode}")
    print()

    if issues:
        print("## Gate Diagnostics")
        for iss in issues:
            print(f"- [{iss.severity}] `{iss.gate}`: {iss.message}")
        print()

    if gate_label == "BLOCKED":
        print(
            "Stop here. Resolve all `[BLOCK]` items above, update the Append-Only "
            "Implementation & Merge Record / Formal Verification Handoff sections, and rerun."
        )
        return

    new_targets = [r for r in parsed.handoff_rows if classify_action(r) == "new-model"]
    resync_targets = [
        r for r in parsed.handoff_rows if classify_action(r) == "resync-stale-model"
    ]
    skipped_targets = [r for r in parsed.handoff_rows if classify_action(r) == "skip"]

    print("## Formal Verification Target Draft")
    print()
    print(
        "> **Persistence Rule**: Cite only durable repository sources (`file:line`, "
        "rustdoc, specs, and commit SHAs) inside committed `.tla` / `.lean` / `#[cfg(kani)]` "
        "headers. Never hardcode temporary `<scratch>` report paths into the target repository."
    )
    print(
        "> **Transcription Rule**: Read the full production source file at current HEAD "
        "and transcribe real production code (never copy `verification-loop`'s ideal `mod model` "
        "as the implementation under test)."
    )
    print()

    if new_targets:
        print("### 1. New Formal Targets (`new-model`)")
        print(
            "| Target | Source (`file:line`) | Engine(s) | Properties | Bounds / Reach Witnesses | Fix Commits & Mutation Hints |"
        )
        print("| --- | --- | --- | --- | --- | --- |")
        for r in new_targets:
            print(
                f"| {get_cell(r, ('law / symbol', 'target', '目标'))} "
                f"| {get_cell(r, ('source', '源码'))} "
                f"| {get_cell(r, ('recommended engine', 'engine', '引擎', '工具'))} "
                f"| {get_cell(r, ('target properties', 'properties', '性质'))} "
                f"| {get_cell(r, ('bounds', 'reach', '边界'))} "
                f"| {get_cell(r, ('fix commits', 'mutation', '变异'))} |"
            )
        print()

    if resync_targets:
        print("### 2. Stale Formal Models to Resync (`resync-stale-model`)")
        print(
            "| Model / Target | Source (`file:line`) | Engine(s) | Drift Evidence / Reason | Expected Scope |"
        )
        print("| --- | --- | --- | --- | --- |")
        for r in resync_targets:
            print(
                f"| {get_cell(r, ('law / symbol', 'target', 'model', '目标'))} "
                f"| {get_cell(r, ('source', '源码'))} "
                f"| {get_cell(r, ('recommended engine', 'engine', '引擎', '工具'))} "
                f"| {get_cell(r, ('target properties', 'properties', 'reason', '性质'))} "
                f"| {get_cell(r, ('fix commits', 'mutation', 'bounds', '边界'))} |"
            )
        print()

    if skipped_targets:
        print("### 3. Explicitly Skipped Items (Remain Owned by `proptest`)")
        for r in skipped_targets:
            sym = strip_md(get_cell(r, ("law / symbol", "target", "目标")))
            reason = strip_md(get_cell(r, ("bounds", "reach", "target properties", "边界")))
            print(f"- `{sym}`: {reason}")
        print()

    print("### 4. Candidate Mutation Hints (For `.mutations` Authoring)")
    if mutation_candidates:
        print(
            "Verify and add explicit `detects <fully-qualified-harness-or-property>` lines "
            "after writing the formal model (never fabricate harness names beforehand):"
        )
        print()
        for mc in mutation_candidates:
            print(
                f"- `{mc['id']}` (`{mc['file']}`) -> **{mc['status']}** — {mc['intent']}"
            )
            if mc["status"] == "CANDIDATE":
                print(f"  - `- {mc['find']}`")
                print(f"  - `+ {mc['replace']}`")
    elif parsed.gap_py_paths:
        print(
            "No JSON mutation config found; reference legacy Python gap-check script(s) manually:"
        )
        for p in parsed.gap_py_paths:
            print(f"- `{p}`")
    else:
        print("None referenced in report.")
    for note in mutation_notes:
        print(f"- Note: {note}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Gate-check a completed explore-report and emit a tool-agnostic formal-verification target draft."
    )
    parser.add_argument(
        "report",
        type=pathlib.Path,
        help="Path to explore-report-<slug>.md.",
    )
    parser.add_argument(
        "--repo",
        type=pathlib.Path,
        default=None,
        help="Override target git repository path.",
    )
    parser.add_argument(
        "--mutation-config",
        action="append",
        type=pathlib.Path,
        default=[],
        help="Optional explicit gap_check_<spot>.json path(s) to verify against current repo source.",
    )
    parser.add_argument(
        "--scope",
        choices=("scoped", "full-module"),
        default=None,
        help="Override handoff scope mode (defaults to report value or 'scoped').",
    )
    parser.add_argument(
        "--allow-unmerged",
        action="store_true",
        help="Preview the handoff draft even if merge/review gates are unmet (exits 2, never READY).",
    )
    args = parser.parse_args(argv)

    if shutil.which("git") is None:
        print("UNAVAILABLE: 'git' executable not found on PATH.", file=sys.stderr)
        return 3

    report_path = args.report.resolve()
    if not report_path.is_file():
        print(f"ERROR: report file does not exist: {report_path}", file=sys.stderr)
        return 1

    parsed = parse_report(report_path)
    for extra in args.mutation_config:
        p = extra.resolve()
        if p not in parsed.gap_json_paths:
            parsed.gap_json_paths.append(p)

    issues, repo_path, post_sha, head_sha = evaluate_gates(parsed, args.repo)
    blocking = [i for i in issues if i.severity == "BLOCK"]

    scope_raw = get_meta(parsed.meta, ("recommended scope mode", "scope mode"))
    scope_mode = args.scope or (
        "full-module" if "full-module" in scope_raw.lower() else "scoped"
    )

    target_crate = first_code_or_text(
        get_meta(parsed.meta, ("target crate", "目标 crate"))
    )
    target_files = {
        extract_source_file(get_cell(r, ("source", "源码")))
        for r in parsed.handoff_rows
        if classify_action(r) != "skip"
    }
    target_files.discard("")

    mutation_candidates, mutation_notes = check_mutation_candidates(
        repo_path, target_crate, target_files, parsed.gap_json_paths
    )

    if not blocking:
        print_handoff_draft(
            parsed,
            "READY",
            issues,
            repo_path,
            post_sha,
            head_sha,
            scope_mode,
            mutation_candidates,
            mutation_notes,
        )
        return 0

    if args.allow_unmerged:
        print_handoff_draft(
            parsed,
            "PREVIEW_ONLY (NOT READY FOR FORMAL VERIFICATION)",
            issues,
            repo_path,
            post_sha,
            head_sha,
            scope_mode,
            mutation_candidates,
            mutation_notes,
        )
        return 2

    print_handoff_draft(
        parsed,
        "BLOCKED",
        issues,
        repo_path,
        post_sha,
        head_sha,
        scope_mode,
        mutation_candidates,
        mutation_notes,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
