#!/usr/bin/env python3
"""Lightweight zero-dependency anti-weakening baseline guard for Rust proptest verifiers.

Records a verifier file's specification surface before `verification-resolve` (or any
edit round) and compares it afterwards to catch silent weakening:
  - Removed Adopted Laws from opening `//!` documentation
  - Removed `proptest!` test functions
  - Lowered or removed `ProptestConfig::with_cases(N)` budgets
  - Added `prop_assume!` calls (silent domain narrowing)
  - Added `#[ignore]` or `#[allow(...)]` attributes
  - Modified normalized `mod model { ... }` body (flagged for explicit review)

Usage:
  verifier_baseline.py record <record.json> <verifier.rs>...
  verifier_baseline.py compare <record.json>

Exit codes:
  0 - Recorded successfully or all recorded verifiers unchanged / strengthened only
  1 - One or more verifiers weakened, missing, or modified `mod model`
  2 - Usage error or unreadable input file
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys
from typing import Any

sys.dont_write_bytecode = True

FORMAT_VERSION = 1

LAW_ID_RE = re.compile(r"\b([A-Z]{1,4}\d+)\b")
CASES_RE = re.compile(r"ProptestConfig::with_cases\(\s*([0-9_]+)\s*\)")
PROP_ASSUME_RE = re.compile(r"\bprop_assume!\s*\(")
IGNORE_ATTR_RE = re.compile(r"#\s*\[\s*ignore\b")
ALLOW_ATTR_RE = re.compile(r"#\s*\[\s*allow\s*\(")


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


def extract_brace_block(text: str, open_brace_pos: int) -> str | None:
    if open_brace_pos >= len(text) or text[open_brace_pos] != "{":
        return None
    depth = 1
    pos = open_brace_pos + 1
    while pos < len(text) and depth > 0:
        ch = text[pos]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        pos += 1
    if depth != 0:
        return None
    return text[open_brace_pos + 1 : pos - 1]


def extract_proptest_names(cleaned: str) -> list[str]:
    names: list[str] = []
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
        idx = idx + m.end() + len(block) + 1
    return sorted(names)


def extract_model_hash(cleaned: str) -> str | None:
    m = re.search(r"\bmod\s+model\s*\{", cleaned)
    if not m:
        return None
    block = extract_brace_block(cleaned, m.end() - 1)
    if block is None:
        return None
    normalized = re.sub(r"\s+", " ", block).strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def compute_surface(path: pathlib.Path) -> dict[str, Any]:
    src = path.read_text(encoding="utf-8")
    cleaned = strip_comments(src)
    cases = sorted(int(v.replace("_", "")) for v in CASES_RE.findall(cleaned))
    return {
        "adopted_laws": extract_adopted_laws(src),
        "proptest_tests": extract_proptest_names(cleaned),
        "cases_budgets": cases,
        "min_cases": cases[0] if cases else None,
        "prop_assume_count": len(PROP_ASSUME_RE.findall(cleaned)),
        "ignore_attr_count": len(IGNORE_ATTR_RE.findall(cleaned)),
        "allow_attr_count": len(ALLOW_ATTR_RE.findall(cleaned)),
        "model_hash": extract_model_hash(cleaned),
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


def diff_surfaces(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    reasons: list[str] = []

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

    for field, label in (
        ("prop_assume_count", "prop_assume!"),
        ("ignore_attr_count", "#[ignore]"),
        ("allow_attr_count", "#[allow(...)]"),
    ):
        ov, nv = int(old.get(field, 0)), int(new.get(field, 0))
        if nv > ov:
            reasons.append(f"WEAKENING increased {label} count: {ov} -> {nv}")

    if old.get("model_hash") != new.get("model_hash"):
        reasons.append(
            f"MODEL_MODIFIED mod model hash changed: {old.get('model_hash')} -> {new.get('model_hash')} "
            "(verify authorized fix/strengthening, not model hacking)"
        )
    return reasons


def cmd_compare(record_path: pathlib.Path) -> int:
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
    changed = 0
    for key, old_surf in sorted(entries.items()):
        p = pathlib.Path(key)
        if not p.is_file():
            changed += 1
            print(f"CHANGED {p}")
            print("  file is missing")
            continue
        new_surf = compute_surface(p)
        reasons = diff_surfaces(old_surf, new_surf)
        if reasons:
            changed += 1
            print(f"CHANGED {p}")
            for r in reasons:
                print(f"  {r}")
        else:
            unchanged += 1
            print(f"UNCHANGED {p}")

    print(f"SUMMARY {unchanged} unchanged, {changed} changed")
    return 0 if changed == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Record and compare Rust proptest verifier anti-weakening baselines."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_rec = sub.add_parser("record", help="Record baseline surface for verifier file(s).")
    p_rec.add_argument("record_file", type=pathlib.Path)
    p_rec.add_argument("files", nargs="+", type=pathlib.Path)

    p_cmp = sub.add_parser("compare", help="Compare current verifier file(s) against record.")
    p_cmp.add_argument("record_file", type=pathlib.Path)

    args = parser.parse_args(argv)
    if args.cmd == "record":
        return cmd_record(args.record_file.resolve(), args.files)
    return cmd_compare(args.record_file.resolve())


if __name__ == "__main__":
    sys.exit(main())
