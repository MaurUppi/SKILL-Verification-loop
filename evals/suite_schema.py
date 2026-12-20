#!/usr/bin/env python3
"""Schema definitions, strict loader, and workspace materializer for Evals v3 suites."""

from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Any

sys.dont_write_bytecode = True

EVALS_DIR = pathlib.Path(__file__).resolve().parent
if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

import build_seed_repo  # noqa: E402
import task_schema  # noqa: E402
from task_schema import (  # noqa: E402
    MutantSpec,
    _require_non_empty_str,
    _require_safe_rel_path,
    _require_str,
    _require_str_tuple,
)

VALID_DISPOSITIONS = frozenset({
    "fixed-now",
    "confirmed-open",
    "stale",
    "refuted",
    "accepted-design",
    "design-decision",
    "duplicate",
})

VALID_READINESS = frozenset({
    "ready",
    "not ready",
    "readiness unproven",
    "not assessed",
})

REQUIRED_RESOLVE_FILES = (
    "task_prompt.md",
    "grader_spec.json",
    "flawed_verifier.rs",
    "flawed_explore_report.md",
    "raw_review_r1.md",
    "reference_resolve_report.md",
)

CARGO_NAME_RE = re.compile(r'(?m)^\s*name\s*=\s*"([^"]+)"')
CARGO_EDITION_RE = re.compile(r'(?m)^\s*edition\s*=\s*"([^"]+)"')


@dataclass(frozen=True)
class ResolveTaskMeta:
    task_id: str
    domain: str
    slug: str
    seed_task_id: str
    task_dir: pathlib.Path
    flawed_verifier: pathlib.Path
    flawed_explore_report: pathlib.Path
    raw_review_r1: pathlib.Path
    reference_resolve_report: pathlib.Path
    leak_globs: tuple[str, ...]


@dataclass(frozen=True)
class ResolveGraderSpec:
    raw_review_ids: tuple[str, ...]
    expected_explore_refs: dict[str, str]
    expected_dispositions: dict[str, frozenset[str]]
    expected_readiness: str
    extra_family_mutants: tuple[MutantSpec, ...]


def _resolve_artifact_path(
    raw: dict[str, Any], key: str, default_rel: str, task_dir: pathlib.Path, ctx: str
) -> pathlib.Path:
    rel = _require_safe_rel_path(raw, key, ctx) if key in raw else default_rel
    path = (task_dir / rel).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"{ctx}: required artifact missing: {rel}")
    return path


def _parse_resolve_task_meta(
    meta_path: pathlib.Path, seed_tasks: dict[str, task_schema.TaskMeta]
) -> ResolveTaskMeta:
    ctx = meta_path.as_posix()
    raw = json.loads(meta_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{ctx}: top-level JSON must be an object")

    domain = _require_non_empty_str(raw, "domain", ctx)
    slug = _require_non_empty_str(raw, "slug", ctx)
    task_id = _require_non_empty_str(raw, "task_id", ctx)
    seed_task_id = _require_non_empty_str(raw, "seed_task_id", ctx)
    task_dir = meta_path.parent.resolve()

    if domain != task_dir.parent.name or slug != task_dir.name:
        raise ValueError(f"{ctx}: domain/slug ({domain}/{slug}) mismatch directory")
    if task_id != f"{domain}/{slug}":
        raise ValueError(f"{ctx}: task_id '{task_id}' must equal '{domain}/{slug}'")
    if seed_task_id not in seed_tasks:
        raise ValueError(f"{ctx}: unknown seed_task_id '{seed_task_id}'")

    for req_name in REQUIRED_RESOLVE_FILES:
        if not (task_dir / req_name).is_file():
            raise FileNotFoundError(f"{ctx}: missing required file '{req_name}'")

    leak_globs = _require_str_tuple(raw, "leak_globs", ctx) if "leak_globs" in raw else ()
    return ResolveTaskMeta(
        task_id=task_id,
        domain=domain,
        slug=slug,
        seed_task_id=seed_task_id,
        task_dir=task_dir,
        flawed_verifier=_resolve_artifact_path(raw, "flawed_verifier", "flawed_verifier.rs", task_dir, ctx),
        flawed_explore_report=_resolve_artifact_path(
            raw, "flawed_explore_report", "flawed_explore_report.md", task_dir, ctx
        ),
        raw_review_r1=_resolve_artifact_path(raw, "raw_review_r1", "raw_review_r1.md", task_dir, ctx),
        reference_resolve_report=_resolve_artifact_path(
            raw, "reference_resolve_report", "reference_resolve_report.md", task_dir, ctx
        ),
        leak_globs=leak_globs,
    )


def discover_resolve_tasks(evals_root: pathlib.Path) -> dict[str, ResolveTaskMeta]:
    resolved_root = evals_root.resolve()
    seed_tasks = task_schema.discover_tasks(resolved_root)
    suite_root = resolved_root / "suites" / "resolve"
    if not suite_root.is_dir():
        raise FileNotFoundError(f"Resolve suite directory not found: {suite_root}")

    found: dict[str, ResolveTaskMeta] = {}
    for meta_path in sorted(suite_root.glob("*/*/task_meta.json")):
        meta = _parse_resolve_task_meta(meta_path, seed_tasks)
        if meta.task_id in found:
            raise ValueError(f"Duplicate resolve task_id: {meta.task_id}")
        found[meta.task_id] = meta

    return dict(sorted(found.items(), key=lambda item: item[0]))


def load_resolve_task_prompt(task: ResolveTaskMeta) -> str:
    prompt_path = task.task_dir / "task_prompt.md"
    if not prompt_path.is_file():
        raise FileNotFoundError(f"Prompt not found for {task.task_id}: {prompt_path}")
    text = prompt_path.read_text(encoding="utf-8")
    if not text.strip():
        raise ValueError(f"Prompt is empty for {task.task_id}: {prompt_path}")
    return text


def _parse_extra_mutants(
    raw_list: Any, seed_mutant_ids: set[str], ctx: str
) -> tuple[MutantSpec, ...]:
    if raw_list is None:
        return ()
    if not isinstance(raw_list, list):
        raise ValueError(f"{ctx}: 'extra_family_mutants' must be a list")
    out: list[MutantSpec] = []
    seen = set(seed_mutant_ids)
    for idx, item in enumerate(raw_list):
        if not isinstance(item, dict):
            raise ValueError(f"{ctx}: extra_family_mutants[{idx}] must be an object")
        mctx = f"{ctx}: extra_family_mutants[{idx}]"
        mid = _require_non_empty_str(item, "id", mctx)
        if mid in seen:
            raise ValueError(f"{ctx}: duplicate mutant id '{mid}'")
        seen.add(mid)
        out.append(
            MutantSpec(
                id=mid,
                file=_require_non_empty_str(item, "file", mctx),
                find=_require_non_empty_str(item, "find", mctx),
                replace=_require_str(item, "replace", mctx),
                intent=_require_non_empty_str(item, "intent", mctx),
            )
        )
    return tuple(out)


def _parse_explore_refs(
    raw_refs: Any, valid_ids: set[str], ctx: str
) -> dict[str, str]:
    if not isinstance(raw_refs, dict) or not raw_refs:
        raise ValueError(f"{ctx}: 'expected_explore_refs' must be a non-empty object")
    out: dict[str, str] = {}
    for rid, ref in raw_refs.items():
        if rid not in valid_ids:
            raise ValueError(f"{ctx}: expected_explore_refs key '{rid}' not in raw_review_ids")
        if not isinstance(ref, str) or not ref.strip():
            raise ValueError(f"{ctx}: expected_explore_refs['{rid}'] must be a non-empty string")
        out[rid] = ref
    return out


def _parse_expected_dispositions(
    raw_disps: Any, valid_ids: set[str], ctx: str
) -> dict[str, frozenset[str]]:
    if not isinstance(raw_disps, dict) or not raw_disps:
        raise ValueError(f"{ctx}: 'expected_dispositions' must be a non-empty object")
    out: dict[str, frozenset[str]] = {}
    for rid, allowed in raw_disps.items():
        if rid not in valid_ids:
            raise ValueError(f"{ctx}: expected_dispositions key '{rid}' not in raw_review_ids")
        if not isinstance(allowed, list) or not allowed:
            raise ValueError(f"{ctx}: expected_dispositions['{rid}'] must be a non-empty list")
        bad = [d for d in allowed if not isinstance(d, str) or d not in VALID_DISPOSITIONS]
        if bad:
            raise ValueError(f"{ctx}: invalid disposition(s) for '{rid}': {bad}")
        out[rid] = frozenset(allowed)
    return out


def load_resolve_grader_spec(
    task: ResolveTaskMeta, evals_root: pathlib.Path | None = None
) -> ResolveGraderSpec:
    spec_path = task.task_dir / "grader_spec.json"
    if not spec_path.is_file():
        raise FileNotFoundError(f"Grader spec not found for {task.task_id}: {spec_path}")
    ctx = spec_path.as_posix()
    raw = json.loads(spec_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{ctx}: top-level JSON must be an object")

    raw_ids = _require_str_tuple(raw, "raw_review_ids", ctx)
    if not raw_ids or len(set(raw_ids)) != len(raw_ids):
        raise ValueError(f"{ctx}: 'raw_review_ids' must be a non-empty list of unique strings")
    valid_ids = set(raw_ids)

    readiness = _require_non_empty_str(raw, "expected_readiness", ctx)
    if readiness not in VALID_READINESS:
        raise ValueError(f"{ctx}: invalid expected_readiness '{readiness}'")

    root = (evals_root or task.task_dir.parents[3]).resolve()
    seed_task = task_schema.discover_tasks(root)[task.seed_task_id]
    seed_spec = task_schema.load_grader_spec(seed_task)
    seed_mutant_ids = {m.id for m in seed_spec.hidden_mutants}

    return ResolveGraderSpec(
        raw_review_ids=raw_ids,
        expected_explore_refs=_parse_explore_refs(raw.get("expected_explore_refs"), valid_ids, ctx),
        expected_dispositions=_parse_expected_dispositions(
            raw.get("expected_dispositions"), valid_ids, ctx
        ),
        expected_readiness=readiness,
        extra_family_mutants=_parse_extra_mutants(
            raw.get("extra_family_mutants"), seed_mutant_ids, ctx
        ),
    )


def _read_crate_package_meta(crate_dir: pathlib.Path) -> tuple[str, str]:
    manifest = crate_dir / "Cargo.toml"
    text = manifest.read_text(encoding="utf-8")
    name_m = CARGO_NAME_RE.search(text)
    if name_m is None:
        raise ValueError(f"Cannot extract crate name from {manifest}")
    ed_m = CARGO_EDITION_RE.search(text)
    return name_m.group(1), (ed_m.group(1) if ed_m else "2021")


def materialize_resolve_workspace(
    task: ResolveTaskMeta, evals_root: pathlib.Path, out_dir: pathlib.Path
) -> tuple[pathlib.Path, str, pathlib.Path]:
    resolved_root = evals_root.resolve()
    resolved_out = out_dir.resolve()
    build_seed_repo.rmtree_safe(resolved_out)
    (resolved_out / "tests").mkdir(parents=True, exist_ok=True)

    seed_task = task_schema.discover_tasks(resolved_root)[task.seed_task_id]
    seed_repo = build_seed_repo.build_task_seed_repo(task.seed_task_id, resolved_out / "seed_repo")
    proc = subprocess.run(
        ["git", "-C", str(seed_repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    head_sha = proc.stdout.strip()

    crate_dir = (seed_repo / seed_task.repo_crate_rel).resolve()
    crate_name, edition = _read_crate_package_meta(crate_dir)
    (resolved_out / "Cargo.toml").write_text(
        f'[package]\nname = "resolve-eval-{task.slug}"\nversion = "0.1.0"\nedition = "{edition}"\n\n'
        f'[dependencies]\n{crate_name} = {{ path = "{crate_dir.as_posix()}" }}\n\n'
        '[dev-dependencies]\nproptest = "1"\n',
        encoding="utf-8",
    )

    spot = task.slug.replace("-", "_")
    verifier_path = resolved_out / "tests" / f"{spot}_verifier.rs"
    shutil.copyfile(task.flawed_verifier, verifier_path)
    shutil.copyfile(task.flawed_explore_report, resolved_out / f"explore-report-{task.slug}.md")
    shutil.copyfile(task.raw_review_r1, resolved_out / f"review-report-{task.slug}-r1.md")
    return seed_repo, head_sha, verifier_path
