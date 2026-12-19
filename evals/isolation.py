#!/usr/bin/env python3
"""Leak isolation and deterministic input fingerprinting for Evals v2."""

from __future__ import annotations

import fnmatch
import hashlib
import os
import pathlib
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence

sys.dont_write_bytecode = True

FINGERPRINT_IGNORED_DIRS = frozenset({".git", "target", "__pycache__"})
FINGERPRINT_IGNORED_FILES = frozenset({"Cargo.lock"})

DEFAULT_LEAK_GLOBS: tuple[str, ...] = (
    "grader_spec.json",
    "**/grader_spec.json",
    "reference_verifier.rs",
    "**/reference_verifier.rs",
    "evals/**",
    "evals/README.md",
    "evals/scorer.py",
    "evals/run_deterministic_tests.py",
    "evals/test_evals_foundation.py",
    "evals/harness2_adapter.py",
    "evals/split_tasks.py",
    "evals/tasks/**",
)

GRADER_VERDICT_MARKERS: tuple[str, ...] = (
    "deterministic_eval_summary",
    "deterministic_eval_result",
    "judge_scope_and_deterministic_status",
    "Judge findings on the rendered result",
    '"passed_count"',
    '"pass_rate"',
    '"test_pass_rate"',
    "grader_spec",
    "ground_truth_patches",
    "hidden_mutants",
    "expected_table_a_min",
    "forbidden_defect_terms",
    "expected_formal_status",
    "reference_verifier",
    "ScoreReport",
    '"n_passed"',
    '"n_criteria"',
    '"all_pass"',
)


class LeakError(ValueError):
    """Raised when judge-only files or grader verdicts leak into an agent surface."""


def _require_dir(root: pathlib.Path) -> pathlib.Path:
    resolved = root.resolve()
    if not resolved.is_dir():
        raise FileNotFoundError(f"Directory not found: {resolved.as_posix()}")
    return resolved


def _iter_fingerprint_files(root: pathlib.Path) -> list[tuple[str, pathlib.Path]]:
    resolved = _require_dir(root)
    entries: list[tuple[str, pathlib.Path]] = []
    for dirpath, dirnames, filenames in os.walk(resolved, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in FINGERPRINT_IGNORED_DIRS)
        base = pathlib.Path(dirpath)
        for fname in sorted(filenames):
            if fname in FINGERPRINT_IGNORED_FILES:
                continue
            fpath = base / fname
            entries.append((fpath.relative_to(resolved).as_posix(), fpath))
    entries.sort(key=lambda item: item[0])
    return entries


def _prune_audit_dirs(
    base: pathlib.Path, dirnames: list[str], visited: set[tuple[int, int]]
) -> list[str]:
    kept: list[str] = []
    for dname in sorted(dirnames):
        if dname == ".git":
            continue
        try:
            st = (base / dname).stat()
        except OSError:
            continue
        key = (st.st_dev, st.st_ino)
        if key not in visited:
            visited.add(key)
            kept.append(dname)
    return kept


def _iter_audit_files(root: pathlib.Path) -> list[tuple[str, pathlib.Path]]:
    resolved = _require_dir(root)
    root_st = resolved.stat()
    visited: set[tuple[int, int]] = {(root_st.st_dev, root_st.st_ino)}
    entries: list[tuple[str, pathlib.Path]] = []
    for dirpath, dirnames, filenames in os.walk(resolved, followlinks=True):
        base = pathlib.Path(dirpath)
        dirnames[:] = _prune_audit_dirs(base, dirnames, visited)
        for fname in sorted(filenames):
            fpath = base / fname
            if fpath.is_file():
                entries.append((fpath.relative_to(resolved).as_posix(), fpath))
    entries.sort(key=lambda item: item[0])
    return entries


def _git_commit_subjects(source_dir: pathlib.Path) -> str:
    if not (source_dir / ".git").exists() or shutil.which("git") is None:
        return ""
    proc = subprocess.run(
        ["git", "-C", str(source_dir), "log", "--format=%s"],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout if proc.returncode == 0 else ""


def inputs_fingerprint(prompt: str, source_dir: pathlib.Path | None) -> str:
    """Return a deterministic 16-char SHA-256 hex digest over prompt and source files."""
    hasher = hashlib.sha256()
    hasher.update(b"prompt\0")
    hasher.update(prompt.encode("utf-8"))
    hasher.update(b"\0")

    if source_dir is not None:
        resolved = _require_dir(source_dir)
        for rel, fpath in _iter_fingerprint_files(resolved):
            data = fpath.read_bytes()
            hasher.update(b"file\0")
            hasher.update(rel.encode("utf-8"))
            hasher.update(f"\0{len(data)}\0".encode("utf-8"))
            hasher.update(data)
            hasher.update(b"\0")
        subjects = _git_commit_subjects(resolved)
        if subjects:
            hasher.update(b"git-subjects\0")
            hasher.update(subjects.encode("utf-8"))

    return hasher.hexdigest()[:16]


def _matches_pattern(rel_low: str, pure_low: pathlib.PurePosixPath, pat_low: str) -> bool:
    if pat_low.endswith("/**"):
        prefix = pat_low[:-3]
        if rel_low == prefix or rel_low.startswith(prefix + "/"):
            return True
    candidates = [pat_low]
    if "/**/" in pat_low:
        candidates.append(pat_low.replace("/**/", "/"))
    for cand in candidates:
        if pure_low.match(cand) or fnmatch.fnmatch(rel_low, cand):
            return True
        if "/" not in cand and fnmatch.fnmatch(pure_low.name, cand):
            return True
    return False


def _matches_any_glob(rel_posix: str, patterns: Sequence[str]) -> bool:
    rel_low = rel_posix.lower()
    pure_low = pathlib.PurePosixPath(rel_low)
    return any(_matches_pattern(rel_low, pure_low, pat.lower()) for pat in patterns)


def assert_no_leak_paths(
    root: pathlib.Path, patterns: Sequence[str] = DEFAULT_LEAK_GLOBS
) -> None:
    """Raise LeakError if any file under root matches a leak glob pattern."""
    offending = [
        rel for rel, _ in _iter_audit_files(root) if _matches_any_glob(rel, patterns)
    ]
    if offending:
        raise LeakError(f"Leak paths detected under {root.as_posix()}: {offending}")


def assert_mapping_no_leak_paths(
    tree: Mapping[str, str], patterns: Sequence[str] = DEFAULT_LEAK_GLOBS
) -> None:
    """Raise LeakError if any key in an in-memory mapping matches a leak glob pattern."""
    offending = [
        rel for rel in sorted(tree.keys()) if _matches_any_glob(rel, patterns)
    ]
    if offending:
        raise LeakError(f"Leak paths detected in mapping: {offending}")


def _find_marker(text: str, markers: Sequence[str]) -> str | None:
    low = text.lower()
    for marker in markers:
        if marker.lower() in low:
            return marker
    return None


def assert_no_grader_verdicts(
    root: pathlib.Path, markers: Sequence[str] = GRADER_VERDICT_MARKERS
) -> None:
    """Raise LeakError if any filename or UTF-8 text body under root contains a verdict marker."""
    for rel, fpath in _iter_audit_files(root):
        name_hit = _find_marker(rel, markers)
        if name_hit is not None:
            raise LeakError(f"Grader verdict marker '{name_hit}' in filename: {rel}")
        body = fpath.read_text(encoding="utf-8", errors="ignore")
        body_hit = _find_marker(body, markers)
        if body_hit is not None:
            raise LeakError(f"Grader verdict marker '{body_hit}' in file: {rel}")


def assert_text_mapping_clean(
    tree: Mapping[str, str], markers: Sequence[str] = GRADER_VERDICT_MARKERS
) -> None:
    """Raise LeakError if any path or text value in an in-memory mapping contains a verdict marker."""
    for rel_path, content in sorted(tree.items()):
        name_hit = _find_marker(rel_path, markers)
        if name_hit is not None:
            raise LeakError(f"Grader verdict marker '{name_hit}' in path: {rel_path}")
        body_hit = _find_marker(content, markers)
        if body_hit is not None:
            raise LeakError(f"Grader verdict marker '{body_hit}' in content of: {rel_path}")
