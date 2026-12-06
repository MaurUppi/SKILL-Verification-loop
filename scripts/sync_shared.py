#!/usr/bin/env python3
"""Materialize shared/ SSOT assets into each self-contained skills/<name>/ directory.

Why real files instead of parent-escaping symlinks:
`vercel-labs/skills` sets `linkRoot` to the individual skill directory during local
installs and skips symlinks whose target escapes `linkRoot`. Materializing real files
from `shared/` guarantees identical behavior across local installs, GitHub clones, and
archive installs while keeping `shared/` as the single editable source of truth.
"""

from __future__ import annotations

import argparse
import hashlib
import pathlib
import shutil
import sys

# Map each skill to the exact relative paths under shared/ that it requires.
SYNC_MANIFEST: dict[str, list[str]] = {
    "verification-loop": [
        "docs/checklist.md",
        "docs/glossary.md",
        "docs/instruments/challenge-review.md",
        "docs/instruments/design-grammar.md",
        "docs/instruments/law-discovery.md",
        "docs/instruments/law-restructuring.md",
        "docs/instruments/mutant-gap-search.md",
        "docs/instruments/tension-scan.md",
        "scripts/check_formal_freshness.py",
        "scripts/prepare_formal_handoff.py",
        "scripts/run_rust_gap_check.py",
        "scripts/validate_skill_pack.py",
        "scripts/verifier_baseline.py",
        "templates/explore-report-template.md",
        "templates/review-report-template.md",
        "templates/resolve-report-template.md",
    ],
    "verification-explore": [
        "docs/checklist.md",
        "docs/glossary.md",
        "docs/instruments/challenge-review.md",
        "docs/instruments/design-grammar.md",
        "docs/instruments/law-discovery.md",
        "docs/instruments/law-restructuring.md",
        "docs/instruments/mutant-gap-search.md",
        "docs/instruments/tension-scan.md",
        "scripts/check_formal_freshness.py",
        "scripts/run_rust_gap_check.py",
        "templates/explore-report-template.md",
    ],
    "verification-review": [
        "docs/checklist.md",
        "docs/glossary.md",
        "docs/instruments/challenge-review.md",
        "docs/instruments/design-grammar.md",
        "docs/instruments/law-discovery.md",
        "docs/instruments/law-restructuring.md",
        "docs/instruments/mutant-gap-search.md",
        "docs/instruments/tension-scan.md",
        "scripts/check_formal_freshness.py",
        "templates/review-report-template.md",
    ],
    "verification-resolve": [
        "docs/checklist.md",
        "docs/glossary.md",
        "scripts/run_rust_gap_check.py",
        "scripts/verifier_baseline.py",
        "templates/resolve-report-template.md",
    ],
}

MANAGED_SUBDIRS = ("docs", "scripts", "templates")


def sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sync_or_check(repo_root: pathlib.Path, check_only: bool) -> int:
    shared_root = repo_root / "shared"
    skills_root = repo_root / "skills"
    mismatches: list[str] = []
    synced_count = 0

    for skill_name, rel_paths in SYNC_MANIFEST.items():
        skill_dir = skills_root / skill_name
        if not skill_dir.is_dir():
            mismatches.append(f"Missing skill directory: {skill_dir}")
            continue

        expected_set = {pathlib.Path(rp) for rp in rel_paths}

        if not check_only:
            # Remove any stale files or symlinks inside managed subdirectories
            for sub in MANAGED_SUBDIRS:
                sub_path = skill_dir / sub
                if sub_path.is_symlink():
                    sub_path.unlink()
                elif sub_path.is_dir():
                    shutil.rmtree(sub_path)

        for rel in rel_paths:
            src = shared_root / rel
            dst = skill_dir / rel
            if not src.is_file():
                mismatches.append(f"Missing shared source: {src}")
                continue
            if check_only:
                if dst.is_symlink():
                    mismatches.append(f"Symlink forbidden in synced skill: {dst}")
                elif not dst.is_file():
                    mismatches.append(f"Missing synced file: {dst}")
                elif sha256(src) != sha256(dst):
                    mismatches.append(f"Out-of-sync file (SHA-256 mismatch): {dst}")
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                synced_count += 1

        if check_only:
            for sub in MANAGED_SUBDIRS:
                sub_path = skill_dir / sub
                if sub_path.is_symlink():
                    mismatches.append(f"Managed subdir is a symlink: {sub_path}")
                elif sub_path.is_dir():
                    for actual in sorted(sub_path.rglob("*")):
                        if actual.is_file() or actual.is_symlink():
                            rel_actual = actual.relative_to(skill_dir)
                            if rel_actual not in expected_set:
                                mismatches.append(f"Unexpected extra file: {actual}")

    if mismatches:
        print(f"SYNC CHECK FAILED ({len(mismatches)} issue(s)):")
        for m in mismatches:
            print(f"  - {m}")
        return 1

    if check_only:
        total = sum(len(v) for v in SYNC_MANIFEST.values())
        print(f"SYNC CHECK PASSED: {len(SYNC_MANIFEST)} skills, {total} files match shared/ SHA-256.")
    else:
        print(f"SYNC COMPLETE: materialized {synced_count} files across {len(SYNC_MANIFEST)} skills.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync shared/ assets into skills/<name>/.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify SHA-256 parity without modifying files.",
    )
    parser.add_argument(
        "--root",
        type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parent.parent,
        help="Repository root directory.",
    )
    args = parser.parse_args(argv)
    return sync_or_check(args.root.resolve(), args.check)


if __name__ == "__main__":
    sys.exit(main())
