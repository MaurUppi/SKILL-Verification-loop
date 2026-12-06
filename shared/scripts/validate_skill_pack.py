#!/usr/bin/env python3
"""Validate SKILL-Verification-loop pack or standalone skill integrity:
1. Every SKILL.md has valid YAML frontmatter (`name` <= 64 chars, `description` <= 1024 chars).
2. Byte & line budgets protect Claude Code (24,000 B SKILL body / 29,243 B core bundle)
   and Antigravity (<= 16,000 B single supporting doc / <= 400 lines per SKILL.md).
3. Zero broken relative markdown links and zero broken backtick code-span skill paths.
4. Zero symlinks escaping their skill root (ensures vercel-labs/skills compatibility).
5. Zero forbidden legacy terminology (default: `oracle`) or hardcoded machine paths.
6. Optional shared/ <-> skills/ SHA-256 sync verification when validating the full pack.
"""

from __future__ import annotations

import argparse
import os
import pathlib
import re
import subprocess
import sys

sys.dont_write_bytecode = True

SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
CODE_SPAN_RE = re.compile(r"(`+)([^`\n]+)\1")
SKILL_PATH_RE = re.compile(
    r"(?:^|[\s(\"'`])(\./(?:scripts|docs|templates|references)/[\w./-]+)"
)
FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n(.*)", re.DOTALL)
HARDCODED_PATH_RE = re.compile(r"(?:/Volumes/|/Users/[A-Za-z0-9._-]+/)")

MAX_SKILL_NAME_CHARS = 64
MAX_DESCRIPTION_CHARS = 1024
MAX_SKILL_BODY_BYTES = 24_000
MAX_SKILL_BODY_LINES = 400
MAX_SINGLE_DOC_BYTES = 16_000
MAX_CORE_BUNDLE_BYTES = 29_243

# Core per-stage supporting bundles that an agent may co-load at the same step.
STAGE_CORE_BUNDLES: dict[str, list[str]] = {
    "verification-explore": [
        "docs/checklist.md",
        "docs/glossary.md",
        "references/rust-patterns.md",
    ],
    "verification-review": [
        "docs/checklist.md",
        "docs/glossary.md",
        "references/rust-review-audit.md",
    ],
    "verification-resolve": [
        "docs/checklist.md",
        "docs/glossary.md",
        "templates/resolve-report-template.md",
    ],
}


def is_external_link(target: str) -> bool:
    return target.startswith(("http://", "https://", "mailto:", "file://", "#"))


def os_walk_no_symlink_loop(root: pathlib.Path):
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames if not d.startswith(".") and d != "__pycache__"
        )
        yield pathlib.Path(dirpath), dirnames, filenames


def discover_skill_files(root: pathlib.Path) -> list[pathlib.Path]:
    found: list[pathlib.Path] = []
    for candidate in (
        list(root.glob("SKILL.md"))
        + list(root.glob("*/SKILL.md"))
        + list(root.glob("skills/*/SKILL.md"))
    ):
        if candidate not in found:
            found.append(candidate)
    return sorted(found)


def parse_frontmatter_fields(fm: str) -> tuple[str | None, str | None]:
    name_m = re.search(r"^name:\s*(\S+)\s*$", fm, re.MULTILINE)
    name = name_m.group(1).strip("\"'") if name_m else None

    desc: str | None = None
    lines = fm.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("description:"):
            rest = line[len("description:") :].strip()
            if rest in (">-", ">", "|", "|-"):
                parts: list[str] = []
                for nxt in lines[i + 1 :]:
                    if nxt.startswith((" ", "\t")):
                        parts.append(nxt.strip())
                    else:
                        break
                desc = " ".join(parts)
            else:
                desc = rest.strip("\"'")
            break
    return name, desc


def validate_skill_pack(
    root: pathlib.Path, forbidden: list[str], check_sync: bool = True
) -> int:
    root = root.resolve()
    errors: list[str] = []

    # 1. Check SKILL.md frontmatter and byte/line budgets
    skill_files = discover_skill_files(root)
    if not skill_files:
        errors.append(f"No SKILL.md files found under {root}")

    for sf in skill_files:
        rel_sf = sf.relative_to(root)
        text = sf.read_text(encoding="utf-8")
        m = FRONTMATTER_RE.match(text)
        if not m:
            errors.append(f"{rel_sf}: missing YAML frontmatter")
            continue
        fm, body = m.group(1), m.group(2)
        name, desc = parse_frontmatter_fields(fm)
        if not name:
            errors.append(f"{rel_sf}: frontmatter missing 'name:'")
        else:
            if not SKILL_NAME_RE.match(name):
                errors.append(
                    f"{rel_sf}: skill name '{name}' must be lowercase letters/digits joined by single hyphens"
                )
            if len(name) > MAX_SKILL_NAME_CHARS:
                errors.append(
                    f"{rel_sf}: skill name length {len(name)} exceeds {MAX_SKILL_NAME_CHARS}"
                )
        if not desc:
            errors.append(f"{rel_sf}: frontmatter missing 'description:'")
        elif len(desc) > MAX_DESCRIPTION_CHARS:
            errors.append(
                f"{rel_sf}: description length {len(desc)} exceeds {MAX_DESCRIPTION_CHARS}"
            )

        body_bytes = len(body.encode("utf-8"))
        body_lines = len(body.splitlines())
        if body_bytes > MAX_SKILL_BODY_BYTES:
            errors.append(
                f"{rel_sf}: body is {body_bytes} bytes, exceeds {MAX_SKILL_BODY_BYTES} bytes"
            )
        if body_lines > MAX_SKILL_BODY_LINES:
            errors.append(
                f"{rel_sf}: body is {body_lines} lines, exceeds {MAX_SKILL_BODY_LINES} lines"
            )

        # Per-stage supporting single-file and core-bundle byte budgets
        skill_dir = sf.parent.resolve()
        for dirpath, _, filenames in os_walk_no_symlink_loop(skill_dir):
            for fn in sorted(filenames):
                if fn.endswith(".md") and not (dirpath == skill_dir and fn == "SKILL.md"):
                    doc = dirpath / fn
                    doc_bytes = doc.stat().st_size
                    if doc_bytes > MAX_SINGLE_DOC_BYTES:
                        errors.append(
                            f"{doc.relative_to(root)}: {doc_bytes} bytes exceeds single-doc budget {MAX_SINGLE_DOC_BYTES} bytes"
                        )

        bundle_paths = STAGE_CORE_BUNDLES.get(skill_dir.name)
        if bundle_paths:
            total_bytes = 0
            missing_bundle = []
            for bp in bundle_paths:
                full = skill_dir / bp
                if full.is_file():
                    total_bytes += full.stat().st_size
                else:
                    missing_bundle.append(bp)
            if missing_bundle:
                errors.append(
                    f"{skill_dir.relative_to(root)}: missing core bundle file(s): {missing_bundle}"
                )
            elif total_bytes > MAX_CORE_BUNDLE_BYTES:
                errors.append(
                    f"{skill_dir.relative_to(root)}: core bundle ({', '.join(bundle_paths)}) is "
                    f"{total_bytes} bytes, exceeds {MAX_CORE_BUNDLE_BYTES} bytes"
                )

    # 2. Check no symlink escapes its skill root
    for sf in skill_files:
        skill_dir = sf.parent.resolve()
        for dirpath, dirnames, filenames in os_walk_no_symlink_loop(skill_dir):
            for name in list(dirnames) + list(filenames):
                p = dirpath / name
                if p.is_symlink():
                    try:
                        real_target = p.resolve(strict=True)
                    except OSError:
                        errors.append(f"{p.relative_to(root)}: broken symlink")
                        continue
                    if not (
                        real_target == skill_dir
                        or str(real_target).startswith(str(skill_dir) + os.sep)
                    ):
                        errors.append(
                            f"{p.relative_to(root)}: symlink escapes skill root {skill_dir.name}"
                        )

    # 3. Check all markdown relative links & code-span skill paths
    link_count = 0
    code_path_count = 0
    md_files: list[pathlib.Path] = []
    for dirpath, _, filenames in os_walk_no_symlink_loop(root):
        for fn in sorted(filenames):
            if fn.endswith(".md"):
                md_files.append(dirpath / fn)

    skill_roots = {sf.parent.resolve() for sf in skill_files}

    for md in md_files:
        text = md.read_text(encoding="utf-8")
        # Determine owning skill dir if this markdown lives inside a skill
        owner_skill: pathlib.Path | None = None
        md_resolved = md.resolve()
        for sr in skill_roots:
            if md_resolved == sr / "SKILL.md" or str(md_resolved).startswith(str(sr) + os.sep):
                owner_skill = sr
                break

        for lineno, line in enumerate(text.splitlines(), start=1):
            for match in LINK_RE.finditer(line):
                raw_target = match.group(1).strip()
                if not raw_target or is_external_link(raw_target):
                    continue
                target_path = raw_target.split("#", 1)[0]
                if not target_path:
                    continue
                link_count += 1
                resolved = md.parent / target_path
                if not resolved.exists():
                    errors.append(
                        f"{md.relative_to(root)}:{lineno}: broken relative link -> {raw_target}"
                    )

            if owner_skill is not None:
                for cm in CODE_SPAN_RE.finditer(line):
                    span = cm.group(2)
                    for pm in SKILL_PATH_RE.finditer(span):
                        raw_p = pm.group(1).rstrip(".,;:")
                        if "*" in raw_p or "<" in raw_p or ">" in raw_p:
                            continue
                        code_path_count += 1
                        target = (owner_skill / raw_p).resolve()
                        if not target.exists():
                            errors.append(
                                f"{md.relative_to(root)}:{lineno}: broken code-span skill path -> {raw_p}"
                            )

    # 4. Check forbidden terms & machine-specific paths across all text files
    forbidden_res = [
        (term, re.compile(re.escape(term), re.IGNORECASE)) for term in forbidden
    ]
    checked_files = 0
    for dirpath, _, filenames in os_walk_no_symlink_loop(root):
        for fn in sorted(filenames):
            if fn.endswith((".md", ".py", ".json", ".txt", ".toml")):
                p = dirpath / fn
                if p.is_symlink():
                    continue
                checked_files += 1
                if p.name == "validate_skill_pack.py":
                    continue
                for lineno, line in enumerate(
                    p.read_text(encoding="utf-8").splitlines(), start=1
                ):
                    is_root_readme = p.parent.resolve() == root and p.name.startswith("README")
                    if not is_root_readme:
                        for term, regex in forbidden_res:
                            if regex.search(line):
                                errors.append(
                                    f"{p.relative_to(root)}:{lineno}: forbidden term '{term}' -> {line.strip()}"
                                )
                    if HARDCODED_PATH_RE.search(line):
                        errors.append(
                            f"{p.relative_to(root)}:{lineno}: hardcoded machine path -> {line.strip()}"
                        )

    # 5. Optional shared/ <-> skills/ sync parity check when validating repo root
    sync_script = root / "scripts" / "sync_shared.py"
    if check_sync and sync_script.is_file():
        proc = subprocess.run(
            [sys.executable, "-B", str(sync_script), "--check", "--root", str(root)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            errors.append(
                f"sync_shared.py --check failed: {(proc.stdout + proc.stderr).strip()}"
            )

    if errors:
        print(f"VALIDATION FAILED ({len(errors)} error(s)):")
        for err in errors:
            print(f"  - {err}")
        return 1

    print(
        f"VALIDATION PASSED: {len(skill_files)} SKILL.md files (<= {MAX_SKILL_BODY_BYTES}B body / "
        f"<= {MAX_CORE_BUNDLE_BYTES}B core bundle), {link_count} markdown links, "
        f"{code_path_count} code-span paths, {checked_files} files clean."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a verification skill pack.")
    parser.add_argument(
        "root",
        nargs="?",
        type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parent.parent,
        help="Path to the skill pack or single skill directory.",
    )
    parser.add_argument(
        "--forbidden",
        action="append",
        default=None,
        help="Forbidden term (case-insensitive). Defaults to ['oracle'].",
    )
    parser.add_argument(
        "--skip-sync",
        action="store_true",
        help="Skip shared/ <-> skills/ SHA-256 parity check.",
    )
    args = parser.parse_args(argv)
    forbidden = args.forbidden if args.forbidden is not None else ["oracle"]
    return validate_skill_pack(args.root, forbidden, check_sync=not args.skip_sync)


if __name__ == "__main__":
    sys.exit(main())
