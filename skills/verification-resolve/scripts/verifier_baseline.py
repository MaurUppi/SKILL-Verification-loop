#!/usr/bin/env python3
"""Lightweight zero-dependency anti-weakening baseline guard for Rust proptest verifiers.

Records a verifier file's specification surface before `verification-resolve` (or any
edit round) and compares it afterwards to catch silent weakening:
  - Removed Adopted Laws from opening `//!` documentation
  - Removed `proptest!` test functions
  - Lowered or removed `ProptestConfig::with_cases(N)` budgets
  - Reduced assertion counts (`prop_assert*!` / `assert*!`)
  - Added `prop_assume!` or `.prop_filter*(` calls (silent domain narrowing)
  - Added `#[ignore]` or `#[allow(...)]` attributes
  - Modified inline `mod model { ... }`, auto-discovered external `mod model;`, or
    explicitly recorded external support/model files (flagged as `MODEL_MODIFIED`)
  - Modified existing `proptest!` test function bodies (flagged as `REVIEW_NEEDED`, or
    `CHANGED` under `--strict-bodies`)

Usage:
  verifier_baseline.py record <record.json> <verifier-or-model.rs>...
  verifier_baseline.py compare [--strict-bodies] <record.json>

Exit codes:
  0 - Recorded successfully or all recorded verifiers unchanged / strengthened only
  1 - One or more verifiers weakened, missing, or modified `mod model`
  2 - Usage error or unreadable input file
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import sys
from typing import Any

sys.dont_write_bytecode = True

FORMAT_VERSION = 1

LAW_ID_RE = re.compile(r"\b([A-Z]{1,4}\d+[a-z]?)\b")
CASES_RE = re.compile(r"ProptestConfig::with_cases\(\s*([0-9_]+)\s*\)")
ASSERT_RE = re.compile(r"\b(?:prop_assert(?:_eq|_ne)?|assert(?:_eq|_ne)?)!\s*\(")
PROP_ASSUME_RE = re.compile(r"\bprop_assume!\s*\(")
PROP_FILTER_RE = re.compile(r"\.\s*prop_filter(?:_map)?\s*\(")
IGNORE_ATTR_RE = re.compile(r"#\s*\[\s*ignore\b")
ALLOW_ATTR_RE = re.compile(r"#\s*\[\s*allow\s*\(")
EXT_MOD_MODEL_RE = re.compile(
    r"(?:#\s*\[\s*path\s*=\s*\"([^\"]+)\"\s*\]\s*)?(?:pub(?:\([^)]*\))?\s+)?mod\s+model\s*;"
)


def strip_comments(src: str) -> str:
    """Remove // and /* ... */ comments while preserving line count roughly."""
    no_block = re.sub(r"/\*[\s\S]*?\*/", " ", src)
    return re.sub(r"//[^\n]*", "", no_block)


def extract_adopted_laws(src: str) -> list[str]:
    """Extract law IDs listed under `//! ... Adopted Laws` in opening crate/module docs."""
    doc_lines: list[str] = []
    for line in src.splitlines():
        s = line.lstrip()
        if s.startswith("//!"):
            doc_lines.append(s[3:].strip())
        elif s == "" and doc_lines:
            doc_lines.append("")
        elif doc_lines:
            break

    in_adopted = False
    laws: list[str] = []
    for line in doc_lines:
        low = line.lower()
        if "adopted laws" in low:
            in_adopted = True
            continue
        if in_adopted:
            if line.startswith("#") or any(
                hdr in low for hdr in ("developer decisions", "limits", "owns:")
            ):
                break
            m = re.match(r"^[-*]\s+[*`]*([A-Z]{1,4}\d+)[*`]*\b", line)
            if m and m.group(1) not in laws:
                laws.append(m.group(1))
    return laws


def extract_delimited_block(
    text: str, open_pos: int, open_ch: str, close_ch: str
) -> tuple[str, int] | None:
    if open_pos >= len(text) or text[open_pos] != open_ch:
        return None
    depth = 1
    pos = open_pos + 1
    while pos < len(text) and depth > 0:
        ch = text[pos]
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
        pos += 1
    if depth != 0:
        return None
    return text[open_pos + 1 : pos - 1], pos


def extract_brace_block(text: str, open_brace_pos: int) -> str | None:
    res = extract_delimited_block(text, open_brace_pos, "{", "}")
    return res[0] if res is not None else None


def normalized_hash(text: str) -> str:
    normalized = re.sub(r"\s+", " ", text).strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def extract_proptest_fns(cleaned: str) -> tuple[list[str], dict[str, str]]:
    names: list[str] = []
    body_hashes: dict[str, str] = {}
    idx = 0
    while True:
        m = re.search(r"\bproptest!\s*\{", cleaned[idx:])
        if not m:
            break
        block = extract_brace_block(cleaned, idx + m.end() - 1)
        if block is None:
            break
        for fn_m in re.finditer(
            r"#\s*\[\s*test\s*\][\s\S]*?\bfn\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", block
        ):
            fn = fn_m.group(1)
            if fn not in names:
                names.append(fn)
            paren_res = extract_delimited_block(block, fn_m.end() - 1, "(", ")")
            if paren_res is not None:
                _, after_paren = paren_res
                brace_pos = block.find("{", after_paren)
                if brace_pos != -1:
                    fn_body = extract_brace_block(block, brace_pos)
                    if fn_body is not None:
                        body_hashes[fn] = normalized_hash(fn_body)
        idx = idx + m.end() + len(block) + 1
    return sorted(names), body_hashes


def extract_proptest_names(cleaned: str) -> list[str]:
    return extract_proptest_fns(cleaned)[0]


def extract_model_hash(cleaned: str) -> str | None:
    m = re.search(r"\bmod\s+model\s*\{", cleaned)
    if not m:
        return None
    block = extract_brace_block(cleaned, m.end() - 1)
    if block is None:
        return None
    return normalized_hash(block)


def extract_external_model_hashes(
    path: pathlib.Path, cleaned: str
) -> dict[str, str]:
    found: dict[str, str] = {}
    base_dir = path.parent
    for m in EXT_MOD_MODEL_RE.finditer(cleaned):
        explicit_rel = m.group(1)
        candidates: list[pathlib.Path]
        if explicit_rel:
            candidates = [base_dir / explicit_rel]
        else:
            candidates = [
                base_dir / "model.rs",
                base_dir / "model" / "mod.rs",
                base_dir / path.stem / "model.rs",
            ]
        for cand in candidates:
            if cand.is_file():
                rel_key = pathlib.Path(
                    os.path.relpath(cand.resolve(), base_dir.resolve())
                ).as_posix()
                cand_cleaned = strip_comments(cand.read_text(encoding="utf-8"))
                found[rel_key] = normalized_hash(cand_cleaned)
                break
    return found


def compute_surface(path: pathlib.Path) -> dict[str, Any]:
    src = path.read_text(encoding="utf-8")
    cleaned = strip_comments(src)
    cases = sorted(int(v.replace("_", "")) for v in CASES_RE.findall(cleaned))
    proptest_tests, fn_body_hashes = extract_proptest_fns(cleaned)
    model_hash = extract_model_hash(cleaned)
    external_model_hashes = extract_external_model_hashes(path, cleaned)
    support_file_hash = (
        normalized_hash(cleaned)
        if not proptest_tests and model_hash is None
        else None
    )
    return {
        "adopted_laws": extract_adopted_laws(src),
        "proptest_tests": proptest_tests,
        "cases_budgets": cases,
        "min_cases": cases[0] if cases else None,
        "assert_count": len(ASSERT_RE.findall(cleaned)),
        "prop_assume_count": len(PROP_ASSUME_RE.findall(cleaned)),
        "prop_filter_count": len(PROP_FILTER_RE.findall(cleaned)),
        "ignore_attr_count": len(IGNORE_ATTR_RE.findall(cleaned)),
        "allow_attr_count": len(ALLOW_ATTR_RE.findall(cleaned)),
        "model_hash": model_hash,
        "external_model_hashes": external_model_hashes,
        "support_file_hash": support_file_hash,
        "fn_body_hashes": fn_body_hashes,
    }


def surface_digest(surface: dict[str, Any]) -> str:
    payload = json.dumps(surface, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def cmd_record(record_path: pathlib.Path, files: list[pathlib.Path]) -> int:
    data: dict[str, Any] = {"format": FORMAT_VERSION, "files": {}}
    if record_path.is_file():
        try:
            existing = json.loads(record_path.read_text(encoding="utf-8"))
            if isinstance(existing, dict) and isinstance(existing.get("files"), dict):
                data = existing
        except json.JSONDecodeError:
            print(f"FAIL baseline: malformed record file {record_path}", file=sys.stderr)
            return 2

    for f in files:
        resolved = f.resolve()
        if not resolved.is_file():
            print(f"FAIL baseline: file not found: {resolved}", file=sys.stderr)
            return 2
        key = str(resolved)
        prev = data["files"].get(key)
        prev_digest = surface_digest(prev) if isinstance(prev, dict) else None
        surf = compute_surface(resolved)
        dig = surface_digest(surf)
        data["files"][key] = surf
        print(f"RECORDED {resolved} {dig}")
        if prev_digest and prev_digest != dig:
            print(f"  previous {prev_digest}")

    record_path.parent.mkdir(parents=True, exist_ok=True)
    record_path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


def diff_surfaces_detailed(
    old: dict[str, Any], new: dict[str, Any]
) -> tuple[list[str], list[str]]:
    reasons: list[str] = []
    notices: list[str] = []

    removed_laws = [l for l in old.get("adopted_laws", []) if l not in new.get("adopted_laws", [])]
    if removed_laws:
        reasons.append(f"WEAKENING removed adopted_laws: {removed_laws}")

    removed_tests = [
        t for t in old.get("proptest_tests", []) if t not in new.get("proptest_tests", [])
    ]
    if removed_tests:
        reasons.append(f"WEAKENING removed proptest_tests: {removed_tests}")

    old_min = old.get("min_cases")
    new_min = new.get("min_cases")
    if old_min is not None:
        if new_min is None:
            reasons.append(f"WEAKENING removed ProptestConfig::with_cases (was min={old_min})")
        elif new_min < old_min:
            reasons.append(f"WEAKENING lowered min_cases: {old_min} -> {new_min}")

    if "assert_count" in old and "assert_count" in new:
        oa, na = int(old["assert_count"]), int(new["assert_count"])
        if na < oa:
            reasons.append(f"WEAKENING reduced assertion count: {oa} -> {na}")

    for field, label in (
        ("prop_assume_count", "prop_assume!"),
        ("prop_filter_count", "prop_filter"),
        ("ignore_attr_count", "#[ignore]"),
        ("allow_attr_count", "#[allow(...)]"),
    ):
        if field not in old and field == "prop_filter_count":
            continue
        ov, nv = int(old.get(field, 0)), int(new.get(field, 0))
        if nv > ov:
            reasons.append(f"WEAKENING increased {label} count: {ov} -> {nv}")

    if old.get("model_hash") != new.get("model_hash"):
        reasons.append(
            f"MODEL_MODIFIED mod model hash changed: {old.get('model_hash')} -> {new.get('model_hash')} "
            "(verify authorized fix/strengthening, not model hacking)"
        )

    if old.get("support_file_hash") is not None and old.get("support_file_hash") != new.get("support_file_hash"):
        reasons.append(
            f"MODEL_MODIFIED support/model file hash changed: "
            f"{old.get('support_file_hash')} -> {new.get('support_file_hash')} "
            "(verify authorized fix/strengthening, not model hacking)"
        )

    old_ext = old.get("external_model_hashes") or {}
    new_ext = new.get("external_model_hashes") or {}
    for rel_key, old_h in sorted(old_ext.items()):
        new_h = new_ext.get(rel_key)
        if new_h != old_h:
            reasons.append(
                f"MODEL_MODIFIED external model '{rel_key}' hash changed: {old_h} -> {new_h} "
                "(verify authorized fix/strengthening, not model hacking)"
            )

    old_bodies = old.get("fn_body_hashes") or {}
    new_bodies = new.get("fn_body_hashes") or {}
    for fn_name, old_bh in sorted(old_bodies.items()):
        new_bh = new_bodies.get(fn_name)
        if new_bh is not None and new_bh != old_bh:
            notices.append(
                f"BODY_MODIFIED {fn_name} ({old_bh} -> {new_bh}; "
                "review diff to confirm no tolerance/predicate weakening)"
            )

    return reasons, notices


def diff_surfaces(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    return diff_surfaces_detailed(old, new)[0]


def cmd_compare(record_path: pathlib.Path, strict_bodies: bool = False) -> int:
    if not record_path.is_file():
        print(f"FAIL baseline: record file not found: {record_path}", file=sys.stderr)
        return 2
    try:
        data = json.loads(record_path.read_text(encoding="utf-8"))
        entries = data["files"]
    except (json.JSONDecodeError, KeyError, TypeError):
        print(f"FAIL baseline: malformed record file {record_path}", file=sys.stderr)
        return 2

    unchanged = 0
    review_needed = 0
    changed = 0
    for key, old_surf in sorted(entries.items()):
        p = pathlib.Path(key)
        if not p.is_file():
            changed += 1
            print(f"CHANGED {p}")
            print("  file is missing")
            continue
        new_surf = compute_surface(p)
        reasons, notices = diff_surfaces_detailed(old_surf, new_surf)
        if reasons or (strict_bodies and notices):
            changed += 1
            print(f"CHANGED {p}")
            for r in reasons + notices:
                print(f"  {r}")
        elif notices:
            review_needed += 1
            print(f"REVIEW_NEEDED {p}")
            for n in notices:
                print(f"  {n}")
        else:
            unchanged += 1
            print(f"UNCHANGED {p}")

    if review_needed:
        print(f"SUMMARY {unchanged} unchanged, {review_needed} review_needed, {changed} changed")
    else:
        print(f"SUMMARY {unchanged} unchanged, {changed} changed")
    return 0 if changed == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Record and compare Rust proptest verifier anti-weakening baselines."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_rec = sub.add_parser("record", help="Record baseline surface for verifier/model file(s).")
    p_rec.add_argument("record_file", type=pathlib.Path)
    p_rec.add_argument("files", nargs="+", type=pathlib.Path)

    p_cmp = sub.add_parser("compare", help="Compare current verifier/model file(s) against record.")
    p_cmp.add_argument(
        "--strict-bodies",
        action="store_true",
        help="Treat any modified existing proptest! function body as CHANGED (exit 1).",
    )
    p_cmp.add_argument("record_file", type=pathlib.Path)

    args = parser.parse_args(argv)
    if args.cmd == "record":
        return cmd_record(args.record_file.resolve(), args.files)
    return cmd_compare(args.record_file.resolve(), strict_bodies=args.strict_bodies)


if __name__ == "__main__":
    sys.exit(main())
