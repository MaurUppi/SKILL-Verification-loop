#!/usr/bin/env python3
"""Validate SKILL-Verification-loop pack or standalone skill integrity:
1. Every SKILL.md has valid YAML frontmatter (`name` and `description`).
2. Zero broken relative markdown links.
3. Zero symlinks escaping their skill root (ensures vercel-labs/skills compatibility).
4. Zero forbidden legacy terminology (default: `oracle`) or hardcoded machine paths.
"""

from __future__ import annotations

import argparse
import os
import pathlib
import re
import sys

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
HARDCODED_PATH_RE = re.compile(r"(?:/Volumes/|/Users/[A-Za-z0-9._-]+/)")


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


def validate_skill_pack(root: pathlib.Path, forbidden: list[str]) -> int:
    root = root.resolve()
    errors: list[str] = []

    # 1. Check SKILL.md frontmatter
    skill_files = discover_skill_files(root)
    if not skill_files:
        errors.append(f"No SKILL.md files found under {root}")

    for sf in skill_files:
        text = sf.read_text()
        m = FRONTMATTER_RE.match(text)
        if not m:
            errors.append(f"{sf.relative_to(root)}: missing YAML frontmatter")
            continue
        fm = m.group(1)
        if not re.search(r"^name:\s+\S+", fm, re.MULTILINE):
            errors.append(f"{sf.relative_to(root)}: frontmatter missing 'name:'")
        if not re.search(r"^description:\s+", fm, re.MULTILINE):
            errors.append(f"{sf.relative_to(root)}: frontmatter missing 'description:'")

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

    # 3. Check all markdown relative links
    link_count = 0
    md_files: list[pathlib.Path] = []
    for dirpath, _, filenames in os_walk_no_symlink_loop(root):
        for fn in sorted(filenames):
            if fn.endswith(".md"):
                md_files.append(dirpath / fn)

    for md in md_files:
        text = md.read_text()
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
                for lineno, line in enumerate(p.read_text().splitlines(), start=1):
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

    if errors:
        print(f"VALIDATION FAILED ({len(errors)} error(s)):")
        for err in errors:
            print(f"  - {err}")
        return 1

    print(
        f"VALIDATION PASSED: {len(skill_files)} SKILL.md files, "
        f"{link_count} relative markdown links checked, "
        f"{checked_files} files clean of forbidden terms {forbidden} and hardcoded paths."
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
    args = parser.parse_args(argv)
    forbidden = args.forbidden if args.forbidden is not None else ["oracle"]
    return validate_skill_pack(args.root, forbidden)


if __name__ == "__main__":
    sys.exit(main())
