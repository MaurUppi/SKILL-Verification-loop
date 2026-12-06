#!/usr/bin/env python3
"""Zero-dependency formal-model freshness checker for VER-001 (TLA+, Lean 4, Kani).

Uses only Python stdlib and `git` (no cross-skill dependency) to check whether
existing formal verification models in a target repository are synchronized with
current HEAD, or have drifted behind subsequent source changes.

Outputs a deterministic status per model:
  - FRESH: valid sync baseline and zero commits touched covered sources since sync.
  - DRIFTED: source files changed after sync baseline; lists intermediate commits
    and prints the `git log -p` command for VER-001 3-way triage (Case A/B/C).
  - EMBEDDED_KANI_NO_HEADER: `#[cfg(kani)]` embedded in a production `.rs` file
    without a `Source read at <commit>` header; requires direct code/harness check.
  - NO_SOURCES_IDENTIFIED: valid baseline found, but no covered source paths were
    provided or inferred from the model header.
  - UNTRACKED_OR_NO_BASELINE: model has no valid ancestor sync commit in HEAD.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field

sys.dont_write_bytecode = True

HEADER_COMMIT_RE = re.compile(r"Source read at\s+([0-9a-fA-F]{7,40})\b")
KANI_CFG_RE = re.compile(r"#\s*\[\s*cfg\s*\(\s*kani\s*\)\s*\]")
SOURCE_HINT_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])([A-Za-z0-9_./-]+\.(?:rs|c|h|cc|cpp|hpp|go|py|ts|js|java))(?::\d+(?:-\d+)?)?"
)
SKIP_LEAN_CONFIGS = {"lakefile.lean"}
NON_SOURCE_EXTS = {
    ".tla",
    ".lean",
    ".md",
    ".txt",
    ".json",
    ".toml",
    ".yaml",
    ".yml",
    ".matrix",
    ".mutations",
    ".statements",
}


@dataclass
class CommitInfo:
    sha: str
    short_sha: str
    date: str
    subject: str


@dataclass
class FreshnessResult:
    model: str
    kind: str
    status: str
    sync_commit: str | None
    sync_origin: str
    covered_sources: list[str] = field(default_factory=list)
    sources_origin: str = "none"
    tracked_paths_with_renames: list[str] = field(default_factory=list)
    commits_since_sync: list[CommitInfo] = field(default_factory=list)
    symbol_hits: dict[str, list[str]] = field(default_factory=dict)
    read_command: str | None = None
    notes: list[str] = field(default_factory=list)
    triage_hint: str = ""


def run_git(
    repo: pathlib.Path, *args: str, check: bool = True
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc


def detect_kind(path: pathlib.Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".tla":
        return "tla"
    if suffix == ".lean":
        return "lean"
    if suffix == ".rs":
        return "kani"
    return "unknown"


def discover_models(repo: pathlib.Path) -> list[pathlib.Path]:
    proc = run_git(
        repo, "ls-files", "--cached", "--others", "--exclude-standard", "-z"
    )
    discovered: list[pathlib.Path] = []
    for rel in proc.stdout.split("\0"):
        if not rel:
            continue
        p = repo / rel
        if not p.is_file():
            continue
        suffix = p.suffix.lower()
        if suffix == ".tla":
            discovered.append(p)
        elif suffix == ".lean" and p.name not in SKIP_LEAN_CONFIGS:
            discovered.append(p)
        elif suffix == ".rs":
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if KANI_CFG_RE.search(text):
                discovered.append(p)
    return sorted(set(discovered))


def infer_sources_from_header(
    repo: pathlib.Path, model_path: pathlib.Path, max_lines: int = 80
) -> list[str]:
    try:
        lines = model_path.read_text(encoding="utf-8", errors="replace").splitlines()[
            :max_lines
        ]
    except OSError:
        return []
    model_rel = str(model_path.relative_to(repo))
    found: list[str] = []
    seen: set[str] = set()
    for line in lines:
        for m in SOURCE_HINT_RE.finditer(line):
            candidate = m.group(1).lstrip("./")
            if pathlib.Path(candidate).suffix.lower() in NON_SOURCE_EXTS:
                continue
            if candidate == model_rel:
                continue
            if candidate in seen:
                continue
            full = repo / candidate
            if full.is_file():
                seen.add(candidate)
                found.append(candidate)
                continue
            # Also accept paths that existed in git history (e.g. renamed later).
            hist = run_git(
                repo, "log", "-1", "--format=%H", "--", candidate, check=False
            )
            if hist.returncode == 0 and hist.stdout.strip():
                seen.add(candidate)
                found.append(candidate)
    return found


def expand_renames(
    repo: pathlib.Path, sync_sha: str, initial_paths: list[str]
) -> list[str]:
    if not initial_paths:
        return []
    proc = run_git(
        repo,
        "log",
        "-m",
        "-M",
        "--diff-filter=R",
        "--name-status",
        "--format=",
        "-z",
        f"{sync_sha}..HEAD",
        check=False,
    )
    if proc.returncode != 0:
        return sorted(set(initial_paths))
    fields = [f.lstrip("\n") for f in proc.stdout.split("\0")]
    pairs: list[tuple[str, str]] = []
    idx = 0
    while idx + 2 < len(fields):
        if re.fullmatch(r"R[0-9]*", fields[idx]):
            pairs.append((fields[idx + 1], fields[idx + 2]))
            idx += 3
        else:
            idx += 1
    paths = set(initial_paths)
    changed = True
    while changed:
        changed = False
        for old_path, new_path in pairs:
            if (old_path in paths) != (new_path in paths):
                paths.add(old_path)
                paths.add(new_path)
                changed = True
    return sorted(paths)


def resolve_sync_commit(
    repo: pathlib.Path,
    model_path: pathlib.Path,
    kind: str,
    embedded_kani: bool,
) -> tuple[str | None, str, list[str]]:
    notes: list[str] = []
    text = model_path.read_text(encoding="utf-8", errors="replace")
    m = HEADER_COMMIT_RE.search(text)
    if m:
        candidate = m.group(1)
        anc = run_git(
            repo, "merge-base", "--is-ancestor", candidate, "HEAD", check=False
        )
        if anc.returncode == 0:
            full_sha = run_git(repo, "rev-parse", candidate).stdout.strip()
            return full_sha, "header (Source read at)", notes
        notes.append(
            f"Header commit '{candidate}' is not an ancestor of HEAD; falling back."
        )
    elif "Source read at" in text:
        notes.append("Header mentions 'Source read at' without a valid commit hash.")

    rel = str(model_path.relative_to(repo))
    last = run_git(repo, "log", "-1", "--format=%H", "--", rel, check=False)
    last_sha = last.stdout.strip() if last.returncode == 0 else ""

    if embedded_kani and kind == "kani":
        if last_sha:
            notes.append(
                "Embedded #[cfg(kani)] file has no valid 'Source read at <commit>' header; "
                "last file commit may reflect production edits rather than harness sync."
            )
            return last_sha, "embedded-kani-last-file-commit", notes
        notes.append("Embedded #[cfg(kani)] file has no git commit history yet.")
        return None, "none", notes

    if last_sha:
        notes.append(
            "No valid 'Source read at <commit>' header; using last commit of model file."
        )
        return last_sha, "last-model-commit", notes

    notes.append("Model file is untracked or has no commit in HEAD history.")
    return None, "none", notes


def check_model(
    repo: pathlib.Path,
    model_path: pathlib.Path,
    explicit_sources: list[str],
    symbols: list[str],
) -> FreshnessResult:
    model_path = model_path.resolve()
    model_rel = str(model_path.relative_to(repo))
    kind = detect_kind(model_path)

    if explicit_sources:
        covered_sources = list(dict.fromkeys(explicit_sources))
        sources_origin = "explicit"
    else:
        inferred = infer_sources_from_header(repo, model_path)
        if kind == "kani" and not inferred:
            covered_sources = [model_rel]
            sources_origin = "embedded-self"
        elif inferred:
            covered_sources = inferred
            sources_origin = "inferred-header"
        else:
            covered_sources = []
            sources_origin = "none"

    embedded_kani = kind == "kani" and model_rel in covered_sources
    sync_sha, sync_origin, notes = resolve_sync_commit(
        repo, model_path, kind, embedded_kani
    )

    result = FreshnessResult(
        model=model_rel,
        kind=kind,
        status="UNTRACKED_OR_NO_BASELINE",
        sync_commit=sync_sha,
        sync_origin=sync_origin,
        covered_sources=covered_sources,
        sources_origin=sources_origin,
        notes=notes,
    )

    if sync_sha is None:
        result.triage_hint = (
            "Compare the formal model against current source code in full before "
            "citing it as VER-001 authority."
        )
        return result

    if embedded_kani and sync_origin != "header (Source read at)":
        result.status = "EMBEDDED_KANI_NO_HEADER"
        result.tracked_paths_with_renames = [model_rel]
        result.triage_hint = (
            "Embedded #[cfg(kani)] compiles directly against current code, but lacks a "
            "'Source read at <commit>' header. Inspect recent commits on this file or "
            "verify that harnesses still match the updated contract."
        )
        return result

    if not covered_sources:
        result.status = "NO_SOURCES_IDENTIFIED"
        result.triage_hint = (
            "Re-run with --source <rel-path> to check whether covered production code "
            "changed since the sync commit."
        )
        return result

    tracked = expand_renames(repo, sync_sha, covered_sources)
    result.tracked_paths_with_renames = tracked

    log_proc = run_git(
        repo,
        "log",
        "--format=%H\t%h\t%ad\t%s",
        "--date=short",
        f"{sync_sha}..HEAD",
        "--",
        *tracked,
        check=False,
    )
    commits: list[CommitInfo] = []
    if log_proc.returncode == 0:
        for line in log_proc.stdout.splitlines():
            parts = line.split("\t", 3)
            if len(parts) == 4:
                commits.append(
                    CommitInfo(
                        sha=parts[0],
                        short_sha=parts[1],
                        date=parts[2],
                        subject=parts[3],
                    )
                )
    result.commits_since_sync = commits

    for sym in symbols:
        sym_proc = run_git(
            repo,
            "log",
            "-S",
            sym,
            "--format=%h %s",
            f"{sync_sha}..HEAD",
            check=False,
        )
        hits = [ln.strip() for ln in sym_proc.stdout.splitlines() if ln.strip()]
        if hits:
            result.symbol_hits[sym] = hits

    if not commits and not result.symbol_hits:
        result.status = "FRESH"
        result.triage_hint = (
            "No covered source commits since sync baseline; safe to cite as current "
            "VER-001 primary authority."
        )
    else:
        result.status = "DRIFTED"
        result.read_command = shlex.join(
            ["git", "-C", str(repo), "log", "-p", f"{sync_sha}..HEAD", "--", *tracked]
        )
        result.triage_hint = (
            "Inspect intermediate commits via READ command and classify per VER-001: "
            "(A) implementation-only change -> formal property still holds (violation = Defect candidate); "
            "(B) explicit contract change in docs/tests/commit -> mark 'Stale Formal Model (superseded by <sha>)' "
            "and record a 'resync-stale-model' handoff; "
            "(C) ambiguous -> keep as Open Design Question."
        )

    return result


def normalize_sources(repo: pathlib.Path, raw_sources: list[str]) -> list[str]:
    normalized: list[str] = []
    for raw in raw_sources:
        p = pathlib.Path(raw)
        abs_p = p.resolve() if p.is_absolute() else (repo / p).resolve()
        try:
            rel = str(abs_p.relative_to(repo))
        except ValueError as exc:
            raise ValueError(f"--source '{raw}' is outside repository {repo}") from exc
        normalized.append(rel)
    return normalized


def print_text_report(repo: pathlib.Path, head_sha: str, results: list[FreshnessResult]) -> None:
    print(f"REPO: {repo}")
    print(f"HEAD: {head_sha}")
    print(f"MODELS_CHECKED: {len(results)}")
    if not results:
        print("STATUS: NO_FORMAL_MODELS_FOUND (zero-dependency mode; rely on rustdoc/README/RFC/tests).")
        return

    for res in results:
        print("-" * 72)
        print(f"MODEL:  {res.model} ({res.kind})")
        print(f"STATUS: {res.status}")
        print(f"SYNC:   {res.sync_commit or 'none'} [{res.sync_origin}]")
        if res.covered_sources:
            print(
                f"SOURCES ({res.sources_origin}): {', '.join(res.covered_sources)}"
            )
        if (
            res.tracked_paths_with_renames
            and res.tracked_paths_with_renames != res.covered_sources
        ):
            print(
                f"TRACKED_WITH_RENAMES: {', '.join(res.tracked_paths_with_renames)}"
            )
        for note in res.notes:
            print(f"NOTE:   {note}")
        if res.commits_since_sync:
            print(f"COMMITS_SINCE_SYNC ({len(res.commits_since_sync)}):")
            for c in res.commits_since_sync[:20]:
                print(f"  - {c.short_sha} ({c.date}) {c.subject}")
            if len(res.commits_since_sync) > 20:
                print(f"  ... ({len(res.commits_since_sync) - 20} more commits)")
        for sym, hits in res.symbol_hits.items():
            print(f"SYMBOL_CHANGES ({sym}): {'; '.join(hits[:10])}")
        if res.read_command:
            print(f"READ:   {res.read_command}")
        print(f"TRIAGE: {res.triage_hint}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Zero-dependency freshness checker for TLA+, Lean 4, and Kani models (VER-001)."
    )
    parser.add_argument(
        "--repo",
        type=pathlib.Path,
        default=pathlib.Path.cwd(),
        help="Path inside the target git repository (default: current directory).",
    )
    parser.add_argument(
        "models",
        nargs="*",
        type=pathlib.Path,
        help="Explicit model file paths (relative to --repo or absolute). Omit with --auto.",
    )
    parser.add_argument(
        "--auto",
        action="store_true",
        help="Auto-discover .tla, .lean, and #[cfg(kani)] .rs files in the repository.",
    )
    parser.add_argument(
        "--source",
        action="append",
        default=[],
        help="Covered production source path (relative to --repo or absolute). Repeatable.",
    )
    parser.add_argument(
        "--name",
        action="append",
        default=[],
        help="Covered symbol name to track via git log -S. Repeatable.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )
    args = parser.parse_args(argv)

    if shutil.which("git") is None:
        print("UNAVAILABLE: 'git' executable not found on PATH.", file=sys.stderr)
        return 3

    top = run_git(args.repo.resolve(), "rev-parse", "--show-toplevel", check=False)
    if top.returncode != 0:
        print(f"ERROR: '{args.repo}' is not inside a git repository.", file=sys.stderr)
        return 1
    repo = pathlib.Path(top.stdout.strip()).resolve()
    head_sha = run_git(repo, "rev-parse", "HEAD").stdout.strip()

    try:
        explicit_sources = normalize_sources(repo, args.source)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    model_paths: list[pathlib.Path] = []
    if args.models:
        for raw_m in args.models:
            p = raw_m.resolve() if raw_m.is_absolute() else (repo / raw_m).resolve()
            if not p.is_file():
                print(f"ERROR: model file does not exist: {p}", file=sys.stderr)
                return 1
            try:
                p.relative_to(repo)
            except ValueError:
                print(
                    f"ERROR: model file is outside repository {repo}: {p}",
                    file=sys.stderr,
                )
                return 1
            model_paths.append(p)
    elif args.auto:
        model_paths = discover_models(repo)
    else:
        parser.error("Provide one or more model paths or pass --auto.")

    results = [
        check_model(repo, mp, explicit_sources, args.name) for mp in model_paths
    ]

    if args.json:
        payload = {
            "repo": str(repo),
            "head": head_sha,
            "models_checked": len(results),
            "results": [asdict(r) for r in results],
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print_text_report(repo, head_sha, results)

    return 0


if __name__ == "__main__":
    sys.exit(main())
