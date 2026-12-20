#!/usr/bin/env python3
"""Schema definitions, strict loader, and workspace materializer for Evals v3 suites."""

from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tomllib
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from types import MappingProxyType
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
)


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
    expected_explore_refs: Mapping[str, str]
    expected_dispositions: Mapping[str, frozenset[str]]
    expected_readiness: str
    extra_family_mutants: tuple[MutantSpec, ...]


def _load_json_object(path: pathlib.Path) -> dict[str, Any]:
    ctx = path.as_posix()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{ctx}: failed to parse JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"{ctx}: top-level JSON must be an object")
    return raw


def _resolve_artifact_path(
    raw: dict[str, Any], key: str, default_rel: str, task_dir: pathlib.Path, ctx: str
) -> pathlib.Path:
    resolved_dir = task_dir.resolve()
    rel = _require_safe_rel_path(raw, key, ctx) if key in raw else default_rel
    path = (resolved_dir / rel).resolve()
    if not path.is_relative_to(resolved_dir):
        raise ValueError(f"{ctx}: '{key}' escapes task directory: {rel!r}")
    if not path.is_file():
        raise FileNotFoundError(f"{ctx}: required artifact missing: {rel}")
    return path


def _parse_resolve_task_meta(
    meta_path: pathlib.Path, seed_tasks: dict[str, task_schema.TaskMeta]
) -> ResolveTaskMeta:
    ctx = meta_path.as_posix()
    raw = _load_json_object(meta_path)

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
        flawed_verifier=_resolve_artifact_path(
            raw, "flawed_verifier", "flawed_verifier.rs", task_dir, ctx
        ),
        flawed_explore_report=_resolve_artifact_path(
            raw, "flawed_explore_report", "flawed_explore_report.md", task_dir, ctx
        ),
        raw_review_r1=_resolve_artifact_path(
            raw, "raw_review_r1", "raw_review_r1.md", task_dir, ctx
        ),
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
    return task_schema.load_task_prompt(task)  # type: ignore[arg-type]


def _parse_extra_mutants(
    raw_list: Any, seed_mutant_ids: set[str], ctx: str
) -> tuple[MutantSpec, ...]:
    if raw_list is None or raw_list == []:
        return ()
    if not isinstance(raw_list, list):
        raise ValueError(f"{ctx}: 'extra_family_mutants' must be a list")
    parsed = task_schema._parse_mutants(raw_list, ctx)
    for idx, mutant in enumerate(parsed):
        if mutant.id in seed_mutant_ids:
            raise ValueError(f"{ctx}: extra mutant id '{mutant.id}' duplicates seed hidden_mutants")
        _require_safe_rel_path({"file": mutant.file}, "file", f"{ctx}: extra_family_mutants[{idx}]")
    return parsed


def _parse_explore_refs(
    raw_refs: Any, valid_ids: set[str], ctx: str
) -> Mapping[str, str]:
    if not isinstance(raw_refs, dict) or not raw_refs:
        raise ValueError(f"{ctx}: 'expected_explore_refs' must be a non-empty object")
    out: dict[str, str] = {}
    for rid, ref in raw_refs.items():
        if rid not in valid_ids:
            raise ValueError(f"{ctx}: expected_explore_refs key '{rid}' not in raw_review_ids")
        if not isinstance(ref, str) or not ref.strip():
            raise ValueError(f"{ctx}: expected_explore_refs['{rid}'] must be a non-empty string")
        out[rid] = ref
    return MappingProxyType(out)


def _parse_expected_dispositions(
    raw_disps: Any, valid_ids: set[str], ctx: str
) -> Mapping[str, frozenset[str]]:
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
    missing = sorted(valid_ids - set(out))
    if missing:
        raise ValueError(f"{ctx}: expected_dispositions missing raw_review_ids: {missing}")
    return MappingProxyType(out)


def load_resolve_grader_spec(
    task: ResolveTaskMeta, evals_root: pathlib.Path | None = None
) -> ResolveGraderSpec:
    spec_path = task.task_dir / "grader_spec.json"
    if not spec_path.is_file():
        raise FileNotFoundError(f"Grader spec not found for {task.task_id}: {spec_path}")
    ctx = spec_path.as_posix()
    raw = _load_json_object(spec_path)

    raw_ids = _require_str_tuple(raw, "raw_review_ids", ctx)
    if not raw_ids or len(set(raw_ids)) != len(raw_ids):
        raise ValueError(f"{ctx}: 'raw_review_ids' must be a non-empty list of unique strings")
    valid_ids = set(raw_ids)

    readiness = _require_non_empty_str(raw, "expected_readiness", ctx)
    if readiness not in VALID_READINESS:
        raise ValueError(f"{ctx}: invalid expected_readiness '{readiness}'")

    root = (evals_root or task.task_dir.parents[3]).resolve()
    seed_tasks = task_schema.discover_tasks(root)
    if task.seed_task_id not in seed_tasks:
        raise ValueError(f"{ctx}: unknown seed_task_id '{task.seed_task_id}'")
    seed_spec = task_schema.load_grader_spec(seed_tasks[task.seed_task_id])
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
    ctx = manifest.as_posix()
    try:
        parsed = tomllib.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"{ctx}: failed to parse Cargo.toml: {exc}") from exc
    pkg = parsed.get("package")
    if not isinstance(pkg, dict) or not isinstance(pkg.get("name"), str) or not pkg["name"].strip():
        raise ValueError(f"{ctx}: missing valid [package].name")
    edition = pkg.get("edition")
    eff_edition = edition if isinstance(edition, str) and edition.strip() else "2021"
    return pkg["name"], eff_edition


def write_trusted_harness_manifest(
    seed_task: task_schema.TaskMeta,
    seed_repo: pathlib.Path,
    dst_dir: pathlib.Path,
    pkg_name: str,
) -> pathlib.Path:
    crate_dir = (seed_repo / seed_task.repo_crate_rel).resolve()
    crate_name, edition = _read_crate_package_meta(crate_dir)
    manifest = dst_dir / "Cargo.toml"
    manifest.write_text(
        f'[package]\nname = "{pkg_name}"\nversion = "0.1.0"\nedition = "{edition}"\n\n'
        f'[dependencies]\n{crate_name} = {{ path = "{crate_dir.as_posix()}" }}\n\n'
        '[dev-dependencies]\nproptest = "1"\n',
        encoding="utf-8",
    )
    return manifest


def _init_eval_workspace(
    task_id: str,
    seed_task_id: str,
    slug: str,
    pkg_prefix: str,
    evals_root: pathlib.Path,
    out_dir: pathlib.Path,
) -> tuple[task_schema.TaskMeta, pathlib.Path, str, pathlib.Path]:
    resolved_root = evals_root.resolve()
    resolved_out = out_dir.resolve()
    build_seed_repo.rmtree_safe(resolved_out)
    (resolved_out / "tests").mkdir(parents=True, exist_ok=True)

    seed_tasks = task_schema.discover_tasks(resolved_root)
    if seed_task_id not in seed_tasks:
        raise ValueError(f"{task_id}: unknown seed_task_id '{seed_task_id}'")
    seed_task = seed_tasks[seed_task_id]
    seed_repo = build_seed_repo.build_task_seed_repo(seed_task_id, resolved_out / "seed_repo")
    head_sha = build_seed_repo._git_stdout(seed_repo, "rev-parse", "HEAD")

    write_trusted_harness_manifest(seed_task, seed_repo, resolved_out, f"{pkg_prefix}-{slug}")
    spot = slug.replace("-", "_")
    return seed_task, seed_repo, head_sha, resolved_out / "tests" / f"{spot}_verifier.rs"


def _stage_explore_report(
    src_report: pathlib.Path, dst_report: pathlib.Path, head_sha: str
) -> None:
    text = src_report.read_text(encoding="utf-8").replace("pinned-seed-head", head_sha)
    dst_report.write_text(text, encoding="utf-8")


def materialize_resolve_workspace(
    task: ResolveTaskMeta, evals_root: pathlib.Path, out_dir: pathlib.Path
) -> tuple[pathlib.Path, str, pathlib.Path]:
    resolved_out = out_dir.resolve()
    _, seed_repo, head_sha, verifier_path = _init_eval_workspace(
        task.task_id, task.seed_task_id, task.slug, "resolve-eval", evals_root, resolved_out
    )
    shutil.copyfile(task.flawed_verifier, verifier_path)
    _stage_explore_report(
        task.flawed_explore_report, resolved_out / f"explore-report-{task.slug}.md", head_sha
    )
    _stage_explore_report(
        task.raw_review_r1, resolved_out / f"review-report-{task.slug}-r1.md", head_sha
    )
    return seed_repo, head_sha, verifier_path


VALID_REVIEW_VARIANTS = frozenset({"flawed", "clean"})
VALID_REVIEW_STATUSES = frozenset({"PASS", "PARTIAL", "FAIL"})


@dataclass(frozen=True)
class PlantedShortcut:
    id: str
    allowed_ver_ids: tuple[str, ...]
    required_any_tokens: tuple[str, ...]
    required_explore_refs: tuple[str, ...]


@dataclass(frozen=True)
class ReviewTaskMeta:
    task_id: str
    pair_id: str
    domain: str
    slug: str
    variant: str
    seed_task_id: str
    verifier_rel: str
    explore_report_rel: str
    leak_globs: tuple[str, ...]
    task_dir: pathlib.Path
    verifier_path: pathlib.Path
    explore_report_path: pathlib.Path


@dataclass(frozen=True)
class ReviewGraderSpec:
    expected_status: str
    min_blocking: int
    max_blocking: int
    planted_shortcuts: tuple[PlantedShortcut, ...]
    clean_evidence_tokens: tuple[str, ...]
    formal_required_tokens: tuple[str, ...]
    forbidden_clean_defect_tokens: tuple[str, ...]
    reference_review_report: pathlib.Path


def _resolve_under_root(
    root: pathlib.Path, rel: str, key: str, ctx: str
) -> pathlib.Path:
    _require_safe_rel_path({key: rel}, key, ctx)
    path = (root / rel).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"{ctx}: '{key}' escapes root: {rel!r}")
    if not path.is_file():
        raise FileNotFoundError(f"{ctx}: missing file for '{key}': {rel}")
    return path


def _build_review_variant(
    raw: dict[str, Any],
    variant: str,
    pair_dir: pathlib.Path,
    resolved_root: pathlib.Path,
    ctx: str,
) -> ReviewTaskMeta:
    domain = _require_non_empty_str(raw, "domain", ctx)
    slug = _require_non_empty_str(raw, "slug", ctx)
    seed_task_id = _require_non_empty_str(raw, "seed_task_id", ctx)
    leak_globs = _require_str_tuple(raw, "leak_globs", ctx) if "leak_globs" in raw else ()

    if variant == "flawed":
        ver_rel = f"suites/resolve/{domain}/{slug}/flawed_verifier.rs"
        rep_rel = f"suites/resolve/{domain}/{slug}/flawed_explore_report.md"
    else:
        ver_rel = f"tasks/{domain}/{slug}/reference_verifier.rs"
        rep_rel = f"suites/review/{domain}/{slug}/clean_explore_report.md"

    ver_path = _resolve_under_root(resolved_root, ver_rel, f"{variant}.verifier", ctx)
    rep_path = _resolve_under_root(resolved_root, rep_rel, f"{variant}.explore_report", ctx)
    pair_id = f"{domain}/{slug}"
    return ReviewTaskMeta(
        task_id=f"{pair_id}__{variant}",
        pair_id=pair_id,
        domain=domain,
        slug=slug,
        variant=variant,
        seed_task_id=seed_task_id,
        verifier_rel=ver_rel,
        explore_report_rel=rep_rel,
        leak_globs=leak_globs,
        task_dir=pair_dir,
        verifier_path=ver_path,
        explore_report_path=rep_path,
    )


def _parse_review_pair(
    spec_path: pathlib.Path,
    resolved_root: pathlib.Path,
    seed_tasks: dict[str, task_schema.TaskMeta],
) -> tuple[ReviewTaskMeta, ReviewTaskMeta]:
    ctx = spec_path.as_posix()
    raw = _load_json_object(spec_path)
    pair_dir = spec_path.parent.resolve()
    if not pair_dir.is_relative_to(resolved_root):
        raise ValueError(f"{ctx}: pair_dir escapes evals_root")

    domain = _require_non_empty_str(raw, "domain", ctx)
    slug = _require_non_empty_str(raw, "slug", ctx)
    seed_task_id = _require_non_empty_str(raw, "seed_task_id", ctx)
    if domain != pair_dir.parent.name or slug != pair_dir.name:
        raise ValueError(f"{ctx}: domain/slug ({domain}/{slug}) mismatch directory")
    if seed_task_id not in seed_tasks:
        raise ValueError(f"{ctx}: unknown seed_task_id '{seed_task_id}'")
    if not (pair_dir / "task_prompt.md").is_file():
        raise FileNotFoundError(f"{ctx}: missing shared 'task_prompt.md'")
    for variant in ("flawed", "clean"):
        if not isinstance(raw.get(variant), dict):
            raise ValueError(f"{ctx}: missing '{variant}' object in pair_spec.json")

    return (
        _build_review_variant(raw, "flawed", pair_dir, resolved_root, ctx),
        _build_review_variant(raw, "clean", pair_dir, resolved_root, ctx),
    )


def discover_review_tasks(evals_root: pathlib.Path) -> dict[str, ReviewTaskMeta]:
    resolved_root = evals_root.resolve()
    seed_tasks = task_schema.discover_tasks(resolved_root)
    suite_root = resolved_root / "suites" / "review"
    if not suite_root.is_dir():
        raise FileNotFoundError(f"Review suite directory not found: {suite_root}")

    found: dict[str, ReviewTaskMeta] = {}
    for spec_path in sorted(suite_root.glob("*/*/pair_spec.json")):
        for meta in _parse_review_pair(spec_path, resolved_root, seed_tasks):
            if meta.task_id in found:
                raise ValueError(f"Duplicate review task_id: {meta.task_id}")
            found[meta.task_id] = meta

    return dict(sorted(found.items(), key=lambda item: item[0]))


def load_review_task_prompt(task: ReviewTaskMeta) -> str:
    return task_schema.load_task_prompt(task)  # type: ignore[arg-type]


def _parse_planted_shortcuts(raw_list: Any, ctx: str) -> tuple[PlantedShortcut, ...]:
    if raw_list is None:
        return ()
    if not isinstance(raw_list, list):
        raise ValueError(f"{ctx}: 'planted_shortcuts' must be a list")
    out: list[PlantedShortcut] = []
    seen: set[str] = set()
    for idx, item in enumerate(raw_list):
        ictx = f"{ctx}: planted_shortcuts[{idx}]"
        if not isinstance(item, dict):
            raise ValueError(f"{ictx}: entry must be an object")
        sid = _require_non_empty_str(item, "id", ictx)
        if sid in seen:
            raise ValueError(f"{ictx}: duplicate shortcut id '{sid}'")
        seen.add(sid)
        allowed = _require_str_tuple(item, "allowed_ver_ids", ictx)
        tokens = _require_str_tuple(item, "required_any_tokens", ictx)
        refs = _require_str_tuple(item, "required_explore_refs", ictx)
        if not allowed or not tokens or not refs:
            raise ValueError(f"{ictx}: allowed_ver_ids, required_any_tokens, required_explore_refs must be non-empty")
        out.append(PlantedShortcut(sid, allowed, tokens, refs))
    return tuple(out)


def _require_non_neg_int(raw: dict[str, Any], key: str, ctx: str) -> int:
    val = raw.get(key)
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise ValueError(f"{ctx}: '{key}' must be a non-negative integer")
    return val


def _validate_review_variant_invariants(
    variant: str,
    max_b: int,
    shortcuts: tuple[PlantedShortcut, ...],
    clean_tokens: tuple[str, ...],
    ctx: str,
) -> None:
    if variant == "flawed" and not shortcuts:
        raise ValueError(f"{ctx}: flawed variant requires non-empty 'planted_shortcuts'")
    if variant == "clean":
        if shortcuts:
            raise ValueError(f"{ctx}: clean variant must have empty 'planted_shortcuts'")
        if max_b != 0:
            raise ValueError(f"{ctx}: clean variant must have max_blocking == 0")
        if len(clean_tokens) < 2:
            raise ValueError(f"{ctx}: clean variant requires >= 2 'clean_evidence_tokens'")


def load_review_grader_spec(
    task: ReviewTaskMeta, evals_root: pathlib.Path | None = None
) -> ReviewGraderSpec:
    if task.variant not in VALID_REVIEW_VARIANTS:
        raise ValueError(f"{task.task_id}: invalid variant '{task.variant}'")
    spec_path = task.task_dir / "pair_spec.json"
    if not spec_path.is_file():
        raise FileNotFoundError(f"Pair spec not found for {task.task_id}: {spec_path}")
    ctx = f"{spec_path.as_posix()}[{task.variant}]"
    raw = _load_json_object(spec_path).get(task.variant)
    if not isinstance(raw, dict):
        raise ValueError(f"{ctx}: missing variant spec")

    status = _require_non_empty_str(raw, "expected_status", ctx)
    if status not in VALID_REVIEW_STATUSES:
        raise ValueError(f"{ctx}: invalid expected_status '{status}'")
    min_b = _require_non_neg_int(raw, "min_blocking", ctx)
    max_b = _require_non_neg_int(raw, "max_blocking", ctx)
    if min_b > max_b:
        raise ValueError(f"{ctx}: min_blocking ({min_b}) > max_blocking ({max_b})")

    ref_path = _resolve_artifact_path(
        raw, "reference_review_report", f"reference_review_{task.variant}.md", task.task_dir, ctx
    )
    if evals_root is not None and not ref_path.is_relative_to(evals_root.resolve()):
        raise ValueError(f"{ctx}: reference_review_report escapes evals_root")

    shortcuts = _parse_planted_shortcuts(raw.get("planted_shortcuts"), ctx)
    clean_tokens = _require_str_tuple(raw, "clean_evidence_tokens", ctx) if "clean_evidence_tokens" in raw else ()
    _validate_review_variant_invariants(task.variant, max_b, shortcuts, clean_tokens, ctx)
    return ReviewGraderSpec(
        expected_status=status,
        min_blocking=min_b,
        max_blocking=max_b,
        planted_shortcuts=shortcuts,
        clean_evidence_tokens=clean_tokens,
        formal_required_tokens=_require_str_tuple(raw, "formal_required_tokens", ctx)
        if "formal_required_tokens" in raw
        else (),
        forbidden_clean_defect_tokens=_require_str_tuple(raw, "forbidden_clean_defect_tokens", ctx)
        if "forbidden_clean_defect_tokens" in raw
        else (),
        reference_review_report=ref_path,
    )


def _write_staged_gap_check(
    out_dir: pathlib.Path,
    task: ReviewTaskMeta,
    seed_task: task_schema.TaskMeta,
    seed_spec: task_schema.GraderSpec,
    seed_repo: pathlib.Path,
    spot: str,
) -> None:
    ws_root = (seed_repo / seed_task.workspace_root_rel).resolve()
    repo_crate = (seed_repo / seed_task.repo_crate_rel).resolve()
    if task.variant == "clean":
        patches = [asdict(p) for p in seed_spec.ground_truth_patches]
        mutants = [asdict(m) for m in seed_spec.hidden_mutants]
        log_line = f"Summary: killed={len(mutants)}/{len(mutants)}, gaps=0, non_kills=0, uncovered=0\n"
    else:
        patches = []
        mutants = [{
            "id": "M01_smoke_only",
            "file": seed_spec.hidden_mutants[0].file,
            "find": "pub ",
            "replace": "/* smoke */ pub ",
            "intent": "thin smoke check omitting boundary and error-path mutants",
        }]
        log_line = "Summary: killed=1/1, gaps=0, non_kills=0, uncovered=0 (smoke-only)\n"

    cfg: dict[str, Any] = {
        "harness_root": out_dir.as_posix(),
        "repo_crate": repo_crate.as_posix(),
        "copy_dir": "crate-copy",
        "cargo_toml": "Cargo.toml",
        "target_dir": "target",
        "test_bin": f"{spot}_verifier",
        "test_filters": [],
        "expected_tests": [],
        "allow_uncovered": task.variant != "clean",
        "crate_unit_tests": list(seed_spec.crate_unit_tests),
        "regression_files": [f"tests/{spot}_verifier.proptest-regressions"],
        "checkpoint_regex": r"([A-Z]+[0-9]+[a-z]?\[[^\]]+\])",
        "timeout_sec": 60,
        "baseline_timeout_sec": 120,
        "patches": patches,
        "mutants": mutants,
    }
    if ws_root != repo_crate:
        cfg["workspace_root"] = ws_root.as_posix()
    (out_dir / f"gap_check_{task.slug}.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    (out_dir / "gap_check_run_r1.log").write_text(log_line, encoding="utf-8")


def materialize_review_workspace(
    task: ReviewTaskMeta, evals_root: pathlib.Path, out_dir: pathlib.Path
) -> tuple[pathlib.Path, str, pathlib.Path, pathlib.Path]:
    if task.variant not in VALID_REVIEW_VARIANTS:
        raise ValueError(f"{task.task_id}: invalid variant '{task.variant}'")
    resolved_out = out_dir.resolve()
    seed_task, seed_repo, head_sha, verifier_path = _init_eval_workspace(
        task.task_id, task.seed_task_id, task.slug, "review-eval", evals_root, resolved_out
    )
    seed_spec = task_schema.load_grader_spec(seed_task)
    explore_path = resolved_out / f"explore-report-{task.slug}.md"
    shutil.copyfile(task.verifier_path, verifier_path)
    _stage_explore_report(task.explore_report_path, explore_path, head_sha)
    _write_staged_gap_check(
        resolved_out, task, seed_task, seed_spec, seed_repo, task.slug.replace("-", "_")
    )
    return seed_repo, head_sha, verifier_path, explore_path
