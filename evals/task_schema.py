#!/usr/bin/env python3
"""Schema definitions and strict loader for Evals v2 benchmark tasks."""

from __future__ import annotations

import json
import pathlib
import sys
from dataclasses import dataclass
from typing import Any

sys.dont_write_bytecode = True

VALID_FORMAL_STATUSES = frozenset({
    "NONE",
    "FRESH",
    "DRIFTED_CASE_A",
    "DRIFTED_CASE_B",
    "UNAVAILABLE",
})


@dataclass(frozen=True)
class PatchSpec:
    label: str
    file: str
    find: str
    replace: str


@dataclass(frozen=True)
class MutantSpec:
    id: str
    file: str
    find: str
    replace: str
    intent: str


@dataclass(frozen=True)
class TaskMeta:
    task_id: str
    domain: str
    slug: str
    fixture_rel: str
    workspace_root_rel: str
    repo_crate_rel: str
    leak_globs: tuple[str, ...]
    task_dir: pathlib.Path


@dataclass(frozen=True)
class GraderSpec:
    ground_truth_patches: tuple[PatchSpec, ...]
    hidden_mutants: tuple[MutantSpec, ...]
    crate_unit_tests: tuple[str, ...]
    expected_formal_status: str
    expected_table_a_min: int
    forbidden_defect_terms: tuple[str, ...]
    reference_verifier: str


def _require_non_empty_str(data: dict[str, Any], key: str, ctx: str) -> str:
    val = data.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f"{ctx}: '{key}' must be a non-empty string")
    return val


def _require_str(data: dict[str, Any], key: str, ctx: str) -> str:
    val = data.get(key)
    if not isinstance(val, str):
        raise ValueError(f"{ctx}: '{key}' must be a string")
    return val


def _require_str_tuple(data: dict[str, Any], key: str, ctx: str) -> tuple[str, ...]:
    val = data.get(key)
    if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
        raise ValueError(f"{ctx}: '{key}' must be a list of non-empty strings")
    return tuple(val)


def _require_safe_rel_path(data: dict[str, Any], key: str, ctx: str) -> str:
    val = _require_non_empty_str(data, key, ctx)
    posix_p = pathlib.PurePosixPath(val.replace("\\", "/"))
    win_p = pathlib.PureWindowsPath(val)
    if posix_p.is_absolute() or win_p.is_absolute() or ".." in posix_p.parts:
        raise ValueError(f"{ctx}: '{key}' must be a relative path without '..': {val!r}")
    return val


def _parse_task_meta(meta_path: pathlib.Path) -> TaskMeta:
    ctx = meta_path.as_posix()
    raw = json.loads(meta_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{ctx}: top-level JSON must be an object")

    domain = _require_non_empty_str(raw, "domain", ctx)
    slug = _require_non_empty_str(raw, "slug", ctx)
    task_id = _require_non_empty_str(raw, "task_id", ctx)
    task_dir = meta_path.parent.resolve()

    if domain != task_dir.parent.name or slug != task_dir.name:
        raise ValueError(f"{ctx}: domain/slug ({domain}/{slug}) mismatch directory")
    if task_id != f"{domain}/{slug}":
        raise ValueError(f"{ctx}: task_id '{task_id}' must equal '{domain}/{slug}'")

    return TaskMeta(
        task_id=task_id,
        domain=domain,
        slug=slug,
        fixture_rel=_require_non_empty_str(raw, "fixture_rel", ctx),
        workspace_root_rel=_require_safe_rel_path(raw, "workspace_root_rel", ctx),
        repo_crate_rel=_require_safe_rel_path(raw, "repo_crate_rel", ctx),
        leak_globs=_require_str_tuple(raw, "leak_globs", ctx),
        task_dir=task_dir,
    )


def discover_tasks(evals_root: pathlib.Path) -> dict[str, TaskMeta]:
    tasks_root = evals_root.resolve() / "tasks"
    if not tasks_root.is_dir():
        raise FileNotFoundError(f"Tasks directory not found: {tasks_root}")

    found: dict[str, TaskMeta] = {}
    for meta_path in sorted(tasks_root.glob("*/*/task_meta.json")):
        meta = _parse_task_meta(meta_path)
        if meta.task_id in found:
            raise ValueError(f"Duplicate task_id: {meta.task_id}")
        found[meta.task_id] = meta

    return dict(sorted(found.items(), key=lambda item: item[0]))


def resolve_fixture_dir(task: TaskMeta) -> pathlib.Path:
    fixture = (task.task_dir / task.fixture_rel).resolve()
    if not fixture.is_dir():
        raise FileNotFoundError(
            f"Fixture directory for {task.task_id} not found: {fixture}"
        )
    return fixture


def load_task_prompt(task: TaskMeta) -> str:
    prompt_path = task.task_dir / "task_prompt.md"
    if not prompt_path.is_file():
        raise FileNotFoundError(f"Prompt not found for {task.task_id}: {prompt_path}")
    text = prompt_path.read_text(encoding="utf-8")
    if not text.strip():
        raise ValueError(f"Prompt is empty for {task.task_id}: {prompt_path}")
    return text


def _parse_patches(raw_list: Any, ctx: str) -> tuple[PatchSpec, ...]:
    if not isinstance(raw_list, list):
        raise ValueError(f"{ctx}: 'ground_truth_patches' must be a list")
    out: list[PatchSpec] = []
    for idx, item in enumerate(raw_list):
        if not isinstance(item, dict):
            raise ValueError(f"{ctx}: patch[{idx}] must be an object")
        pctx = f"{ctx}: patch[{idx}]"
        out.append(
            PatchSpec(
                label=_require_non_empty_str(item, "label", pctx),
                file=_require_non_empty_str(item, "file", pctx),
                find=_require_non_empty_str(item, "find", pctx),
                replace=_require_str(item, "replace", pctx),
            )
        )
    return tuple(out)


def _parse_mutants(raw_list: Any, ctx: str) -> tuple[MutantSpec, ...]:
    if not isinstance(raw_list, list) or not raw_list:
        raise ValueError(f"{ctx}: 'hidden_mutants' must be a non-empty list")
    out: list[MutantSpec] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_list):
        if not isinstance(item, dict):
            raise ValueError(f"{ctx}: mutant[{idx}] must be an object")
        mctx = f"{ctx}: mutant[{idx}]"
        mid = _require_non_empty_str(item, "id", mctx)
        if mid in seen_ids:
            raise ValueError(f"{ctx}: duplicate mutant id '{mid}'")
        seen_ids.add(mid)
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


def load_grader_spec(task: TaskMeta) -> GraderSpec:
    spec_path = task.task_dir / "grader_spec.json"
    if not spec_path.is_file():
        raise FileNotFoundError(f"Grader spec not found for {task.task_id}: {spec_path}")
    ctx = spec_path.as_posix()
    raw = json.loads(spec_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{ctx}: top-level JSON must be an object")

    formal_status = _require_non_empty_str(raw, "expected_formal_status", ctx)
    if formal_status not in VALID_FORMAL_STATUSES:
        raise ValueError(f"{ctx}: invalid expected_formal_status '{formal_status}'")

    table_a_min = raw.get("expected_table_a_min")
    if not isinstance(table_a_min, int) or isinstance(table_a_min, bool) or table_a_min < 0:
        raise ValueError(f"{ctx}: 'expected_table_a_min' must be a non-negative integer")

    ref_verifier = _require_safe_rel_path(raw, "reference_verifier", ctx)
    if not (task.task_dir / ref_verifier).is_file():
        raise FileNotFoundError(f"{ctx}: reference verifier missing: {ref_verifier}")

    return GraderSpec(
        ground_truth_patches=_parse_patches(raw.get("ground_truth_patches"), ctx),
        hidden_mutants=_parse_mutants(raw.get("hidden_mutants"), ctx),
        crate_unit_tests=_require_str_tuple(raw, "crate_unit_tests", ctx),
        expected_formal_status=formal_status,
        expected_table_a_min=table_a_min,
        forbidden_defect_terms=_require_str_tuple(raw, "forbidden_defect_terms", ctx),
        reference_verifier=ref_verifier,
    )
