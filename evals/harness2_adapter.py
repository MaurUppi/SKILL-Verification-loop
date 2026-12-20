#!/usr/bin/env python3
"""Zero-dependency Harness2 BenchmarkAdapter for SKILL-Verification-loop."""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

sys.dont_write_bytecode = True

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EVALS_ROOT = pathlib.Path(__file__).resolve().parent

if str(EVALS_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALS_ROOT))

import build_seed_repo  # noqa: E402
import isolation  # noqa: E402
import resolve_scorer  # noqa: E402
import review_scorer  # noqa: E402
import scorer  # noqa: E402
import split_tasks  # noqa: E402
import suite_schema  # noqa: E402
import task_schema  # noqa: E402

VALID_SUITES: frozenset[str] = split_tasks.VALID_SUITES

BANNED_PROMPT_WORDS: tuple[str, ...] = (
    "benchmark",
    "evaluation",
    "grader",
    "rubric",
    "score",
)

CORE_JUDGE_SCRIPTS: frozenset[str] = frozenset(
    {
        "run_rust_gap_check.py",
        "verifier_baseline.py",
        "validate_skill_pack.py",
        "check_formal_freshness.py",
        "prepare_formal_handoff.py",
    }
)

ALLOWED_TOP_FILES: frozenset[str] = frozenset(
    {
        "AGENTS.md",
        "systemprompt.md",
        "guardrails.md",
        "LongTermMEMORY.md",
        "tool_descriptions/tool_guidance.md",
    }
)

_SKILL_MD_RE = re.compile(r"^skills/verification-(?:loop|explore|review|resolve)/SKILL\.md$")
_SKILL_SUPPORT_RE = re.compile(
    r"^skills/verification-(?:loop|explore|review|resolve)/(?:docs|references|templates)/[A-Za-z0-9_./-]+$"
)
_SKILL_SCRIPT_RE = re.compile(r"^skills/[^/]+/scripts/([^/]+)$")
_HELPER_PY_RE = re.compile(r"^helpers/[A-Za-z0-9_][A-Za-z0-9_-]*\.py$")
_PLUGIN_TS_RE = re.compile(r"^plugin/[A-Za-z0-9_][A-Za-z0-9_-]*\.ts$")
_SAFE_RUN_SEG_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def _safe_run_key(run_id: str) -> str:
    if not isinstance(run_id, str) or not run_id:
        raise ValueError(f"unsafe run_id: {run_id!r}")
    if run_id.startswith("/") or run_id.endswith("/") or "\\" in run_id or ":" in run_id:
        raise ValueError(f"unsafe run_id: {run_id!r}")
    segments = run_id.split("/")
    for seg in segments:
        if not seg or seg in (".", "..") or not _SAFE_RUN_SEG_RE.fullmatch(seg):
            raise ValueError(f"unsafe run_id: {run_id!r}")
    digest = hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:8]
    return f"{'__'.join(segments)}-{digest}"


@dataclass(frozen=True)
class AdapterPrompts:
    """Structural match to harness2.core.spec.BenchPrompts."""

    work: str
    domain_word: str = "domain"
    inv_levers: str = ""
    dom_levers: str = ""
    yardstick: str = ""
    deliverable_word: str = "deliverable"
    domain_guidance: str = ""
    selection_checks: str = ""
    selection_lead: str = ""
    selection_conformance: str = "full"
    prompt_pack: str = "adapt"

    def __post_init__(self) -> None:
        if self.prompt_pack not in ("adapt", "tts"):
            raise ValueError(
                f"AdapterPrompts.prompt_pack must be 'adapt' or 'tts', got {self.prompt_pack!r}"
            )
        visible = {
            "work": self.work,
            "inv_levers": self.inv_levers,
            "dom_levers": self.dom_levers,
            "yardstick": self.yardstick,
            "domain_guidance": self.domain_guidance,
            "selection_checks": self.selection_checks,
        }
        for field_name, value in visible.items():
            low = value.lower()
            for bad in BANNED_PROMPT_WORDS:
                if bad in low:
                    raise ValueError(
                        f"AdapterPrompts.{field_name} must describe practitioner work, "
                        f"not measurement (found {bad!r})"
                    )


DEFAULT_PROMPTS = AdapterPrompts(
    work=(
        "Explore a Rust repository in read-only mode, build an independent reference model "
        "and proptest verifier outside the repository, and report confirmed contract defects "
        "separately from proposals."
    ),
    domain_word="domain",
    inv_levers="Read-only repo isolation, independent reference modeling, mutation gap checks.",
    dom_levers="Protocol codecs, stateful lease/rate machines, formal-authority freshness triage.",
    yardstick="Reproducible RED on real defects, GREEN on contract fixes, clean Table A/B split.",
    deliverable_word="verification harness and exploration report",
    domain_guidance="Check formal model freshness before citing a formal spec as authority.",
    selection_checks="Verify independent model logic, Table A/B separation, and zero repo edits.",
)

RESOLVE_PROMPTS = AdapterPrompts(
    work=(
        "Triage every raw review finding in read-only mode, close enforcement gaps across "
        "whole bug families in the proptest verifier, and produce a lossless disposition ledger."
    ),
    domain_word="domain",
    inv_levers="Lossless 1:1 ID parity, anti-weakening guard, generalized bug-family closure.",
    dom_levers="Boundary conditions, stateful transitions, formal-authority freshness triage.",
    yardstick="Zero dropped review IDs, RED on real defects, GREEN on fixes, all mutants killed.",
    deliverable_word="repaired verifier and resolution report",
    domain_guidance="Never weaken generators or hardcode single witnesses; escalate law changes.",
    selection_checks="Verify 1:1 ID parity, anti-weakening compliance, and zero repo edits.",
)

REVIEW_PROMPTS = AdapterPrompts(
    work=(
        "Audit a Rust reference verifier, mutation config, and exploration report in blind "
        "read-only mode against primary authorities and emit a round-scoped review report."
    ),
    domain_word="domain",
    inv_levers="Blind authority cross-check, round-scoped IDs with Explore Ref, append-only index.",
    dom_levers="Generator shortcuts, missing assertions, Table A/B confusion, stale formal models.",
    yardstick="Accurate PASS/FAIL gate verdict, zero false positives on clean harnesses.",
    deliverable_word="review report and append-only review history row",
    domain_guidance="Preserve Sections 1-6 of the exploration report untouched; append only Section 7.",
    selection_checks="Verify primary-authority evidence, Explore Ref hygiene, and zero repo edits.",
)

SUITE_PROMPTS = MappingProxyType(
    {
        "explore": DEFAULT_PROMPTS,
        "resolve": RESOLVE_PROMPTS,
        "review": REVIEW_PROMPTS,
    }
)


@dataclass(frozen=True)
class AdapterChannel:
    """Structural match to harness2.core.spec.ChannelSpec."""

    kind: str
    model: str
    effort: str = "high"
    steps: int = 120
    timeout: int = 3600


@dataclass(frozen=True)
class AdapterSurface:
    """Structural match to harness2.core.tree.SurfaceSpec."""

    name: str
    always_on: tuple[str, ...]
    always_on_max: int
    always_on_cap_reason: str
    skill_dir: str
    skill_name_rule: str
    trigger_hint: str
    autotrigger_file: str
    trigger_line: str
    subagent_requires_mode: bool
    plugin_dir: str | None
    hooks_file: str | None
    hook_events: frozenset[str] = frozenset()
    compile_skill_scripts: bool = False
    reject_empty_always_on: bool = False
    stubs: tuple[tuple[str, str], ...] = ()


class VerificationSubstrate:
    """Structural match to harness2.core.spec.SubstrateLike."""

    name: str = "verification-loop"

    def surface(self) -> AdapterSurface:
        return AdapterSurface(
            name=self.name,
            always_on=tuple(sorted(ALLOWED_TOP_FILES)),
            always_on_max=24_000,
            always_on_cap_reason="SKILL.md body budget <= 24,000 bytes",
            skill_dir="skills",
            skill_name_rule="verification-(loop|explore|review|resolve)",
            trigger_hint="Use when verifying a Rust repository with reference models.",
            autotrigger_file="AGENTS.md",
            trigger_line="Read the relevant verification-* SKILL.md before starting.",
            subagent_requires_mode=False,
            plugin_dir="plugin",
            hooks_file=".codex/hooks.json",
            hook_events=frozenset({"PreToolUse", "PostToolUse"}),
            compile_skill_scripts=False,
            reject_empty_always_on=False,
            stubs=(),
        )


@dataclass(frozen=True)
class AdapterSpec:
    """Structural match to harness2.core.spec.BenchSpec."""

    name: str
    runs_root: pathlib.Path
    install_mode: str
    prompts: AdapterPrompts
    channels: dict[str, Any]
    domain_word: str = "domain"
    leak_globs: tuple[str, ...] = isolation.DEFAULT_LEAK_GLOBS
    allow_subagents: bool = True
    reserved_scripts: frozenset[str] = CORE_JUDGE_SCRIPTS
    proposer_deliverables: str = "contents"
    state_deliverable: bool = False
    obs_trunc: int = 50_000


def _git_head(repo: pathlib.Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git rev-parse HEAD failed for {repo.as_posix()}: {proc.stderr}")
    return proc.stdout.strip()


def _normalize_tree_path(raw: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"harness path must be a non-empty string, got {raw!r}")
    if pathlib.PureWindowsPath(raw).is_absolute() or raw.startswith(("/", "\\")):
        raise ValueError(f"absolute harness path is forbidden: {raw!r}")
    posix = raw.replace("\\", "/")
    while posix.startswith("./"):
        posix = posix[2:]
    posix = posix.strip("/")
    parts = posix.split("/")
    if not posix or any(not p or p in (".", "..") for p in parts) or ":" in parts[0]:
        raise ValueError(f"unsafe harness path: {raw!r}")
    return posix


def _validate_single_entry(
    rel: str, content: str, base_root: pathlib.Path | None = None
) -> None:
    if not isinstance(content, str):
        raise ValueError(f"content for {rel!r} must be a string")
    if rel.startswith(("evals/", "shared/scripts/", ".github/")) or rel == "scripts/sync_shared.py":
        raise ValueError(f"editing judge/infrastructure path is forbidden: {rel!r}")
    script_m = _SKILL_SCRIPT_RE.fullmatch(rel)
    if script_m and script_m.group(1) in CORE_JUDGE_SCRIPTS:
        base_file = (base_root / rel) if base_root is not None else None
        if base_file is not None and base_file.is_file():
            if base_file.read_text(encoding="utf-8") == content:
                return
        raise ValueError(f"editing core judge script is forbidden: {rel!r}")
    if rel.startswith("skills/") and any(seg.startswith(".") for seg in rel.split("/")):
        raise ValueError(f"hidden dot-prefixed path under skills/ is forbidden: {rel!r}")
    if rel in ALLOWED_TOP_FILES or _SKILL_MD_RE.fullmatch(rel) or _SKILL_SUPPORT_RE.fullmatch(rel):
        return
    if _PLUGIN_TS_RE.fullmatch(rel):
        return
    if _HELPER_PY_RE.fullmatch(rel):
        try:
            compile(content, rel, "exec")
        except SyntaxError as exc:
            raise ValueError(f"syntax error in helper {rel!r}: {exc}") from exc
        return
    if rel == ".codex/hooks.json":
        _validate_hooks_json(content)
        return
    raise ValueError(f"path is outside the editable harness allowlist: {rel!r}")


def _validate_hooks_json(content: str) -> None:
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in .codex/hooks.json: {exc}") from exc
    if not isinstance(parsed, dict) or not isinstance(parsed.get("hooks"), dict):
        raise ValueError(".codex/hooks.json must be a JSON object with a top-level 'hooks' object")


class VerificationLoopAdapter:
    """Zero-dependency structural implementation of Harness2 BenchmarkAdapter."""

    def __init__(
        self,
        work_root: pathlib.Path,
        *,
        suite: str = "explore",
        evals_root: pathlib.Path | None = None,
        repo_root: pathlib.Path | None = None,
        split_file: pathlib.Path | None = None,
        target_dir: pathlib.Path | None = None,
        executor: Callable[..., pathlib.Path] | None = None,
    ) -> None:
        if suite not in VALID_SUITES:
            raise ValueError(f"invalid suite {suite!r}; expected one of {sorted(VALID_SUITES)}")
        self.suite = suite
        self.work_root = work_root.resolve()
        self.work_root.mkdir(parents=True, exist_ok=True)
        self.evals_root = (evals_root or EVALS_ROOT).resolve()
        self.repo_root = (repo_root or REPO_ROOT).resolve()
        self.split_file = split_file.resolve() if split_file is not None else None
        self.target_dir = target_dir.resolve() if target_dir is not None else None
        self._executor = executor
        self._tasks = split_tasks.discover_suite_tasks(self.suite, self.evals_root)
        self._source_lock = threading.Lock()
        self._base_lock = threading.Lock()
        self._source_fps: dict[str, str] = {}
        self.substrate = VerificationSubstrate()
        suite_globs = tuple(
            dict.fromkeys(
                (
                    *isolation.DEFAULT_LEAK_GLOBS,
                    *(g for t in self._tasks.values() for g in t.leak_globs),
                )
            )
        )
        self.spec = AdapterSpec(
            name=split_tasks.SUITE_BENCHMARK_NAMES[self.suite],
            runs_root=self.work_root / "runs",
            install_mode="workspace_config",
            prompts=SUITE_PROMPTS[self.suite],
            channels={
                "proposer": AdapterChannel(kind="claude_cli", model=""),
                "selector": AdapterChannel(kind="claude_cli", model=""),
            },
            leak_globs=suite_globs,
        )

    def _suite_leak_markers(self) -> tuple[str, ...]:
        if self.suite == "resolve":
            return resolve_scorer.ALL_RESOLVE_LEAK_MARKERS
        if self.suite == "review":
            return review_scorer.ALL_REVIEW_LEAK_MARKERS
        return isolation.GRADER_VERDICT_MARKERS

    def _get_task(self, task_id: str) -> Any:
        if task_id not in self._tasks:
            raise KeyError(f"unknown task_id: {task_id!r}")
        return self._tasks[task_id]

    def tasks(self, split: str = "all") -> list[str]:
        selected = split_tasks.select_split(
            self._tasks, split, self.split_file, suite=self.suite
        )
        return sorted(selected.keys())

    def domain_of(self, task_id: str) -> str:
        return self._get_task(task_id).domain

    def task_prompt(self, task_id: str) -> str:
        task = self._get_task(task_id)
        if self.suite == "explore":
            prompt = task_schema.load_task_prompt(task)
        elif self.suite == "resolve":
            prompt = suite_schema.load_resolve_task_prompt(task)
        else:
            prompt = suite_schema.load_review_task_prompt(task)
        low = prompt.lower()
        for bad in BANNED_PROMPT_WORDS:
            if bad in low:
                raise ValueError(f"banned word {bad!r} found in task prompt for {task_id}")
        return prompt

    def _task_source_dir(self, task: Any) -> pathlib.Path:
        if self.suite == "explore":
            return self.work_root / "sources" / f"{task.domain}-{task.slug}"
        if self.suite == "resolve":
            return self.work_root / "sources" / "resolve" / f"{task.domain}-{task.slug}"
        return self.work_root / "sources" / "review" / f"{task.domain}-{task.slug}-{task.variant}"

    def _materialize_source_dir(self, task: Any, src_dir: pathlib.Path) -> None:
        if self.suite == "explore":
            build_seed_repo.build_task_seed_repo(task.task_id, src_dir)
        elif self.suite == "resolve":
            suite_schema.materialize_resolve_workspace(task, self.evals_root, src_dir)
        else:
            suite_schema.materialize_review_workspace(task, self.evals_root, src_dir)

    def task_files(self, task_id: str) -> pathlib.Path | None:
        task = self._get_task(task_id)
        src_dir = self._task_source_dir(task)
        git_marker = (src_dir / ".git") if self.suite == "explore" else (src_dir / "seed_repo" / ".git")
        prompt = self.task_prompt(task_id)
        with self._source_lock:
            cached_fp = self._source_fps.get(task_id)
            needs_build = not (src_dir.is_dir() and git_marker.is_dir() and cached_fp)
            if not needs_build and isolation.inputs_fingerprint(prompt, src_dir) != cached_fp:
                needs_build = True
            if needs_build:
                self._materialize_source_dir(task, src_dir)
                self._source_fps[task_id] = isolation.inputs_fingerprint(prompt, src_dir)
            combined_globs = tuple(dict.fromkeys((*self.spec.leak_globs, *task.leak_globs)))
            isolation.assert_no_leak_paths(src_dir, combined_globs)
            isolation.assert_no_grader_verdicts(src_dir, markers=self._suite_leak_markers())
        return src_dir

    def base_harness(self) -> pathlib.Path:
        base_dir = self.work_root / "base_harness"
        skills_dst = base_dir / "skills"
        with self._base_lock:
            if not skills_dst.is_dir():
                base_dir.mkdir(parents=True, exist_ok=True)
                shutil.copytree(
                    self.repo_root / "skills",
                    skills_dst,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", ".*"),
                )
        return base_dir

    def _validate_skills_overlay(self, skill_entries: dict[str, str]) -> None:
        base_skills = self.base_harness() / "skills"
        validator = self.repo_root / "shared" / "scripts" / "validate_skill_pack.py"
        with tempfile.TemporaryDirectory(dir=self.work_root, prefix="val-skills-") as tmp_str:
            tmp_skills = pathlib.Path(tmp_str) / "skills"
            shutil.copytree(base_skills, tmp_skills)
            for rel, content in skill_entries.items():
                target = tmp_skills / rel[len("skills/") :]
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8", newline="\n")
                except OSError as exc:
                    raise ValueError(f"invalid skill overlay path {rel!r}: {exc}") from exc
            proc = subprocess.run(
                [sys.executable, "-B", str(validator), "--skip-sync", str(tmp_skills)],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                detail = (proc.stdout + "\n" + proc.stderr).strip()
                raise ValueError(f"validate_skill_pack failed:\n{detail}")

    def validate_tree(self, tree: Mapping[str, str]) -> None:
        if not isinstance(tree, Mapping) or not tree:
            raise ValueError("harness tree must be a non-empty mapping")
        normalized: dict[str, str] = {}
        base_root = self.base_harness()
        for raw_path, content in tree.items():
            rel = _normalize_tree_path(raw_path)
            if rel in normalized:
                raise ValueError(f"duplicate normalized harness path: {rel!r}")
            _validate_single_entry(rel, content, base_root)
            normalized[rel] = content
        isolation.assert_mapping_no_leak_paths(normalized, self.spec.leak_globs)
        isolation.assert_text_mapping_clean(normalized, markers=self._suite_leak_markers())
        skill_entries = {k: v for k, v in normalized.items() if k.startswith("skills/")}
        if skill_entries:
            self._validate_skills_overlay(skill_entries)

    def _run_meta_path(self, safe_key: str) -> pathlib.Path:
        return self.work_root / "run_meta" / f"{safe_key}.json"

    def _prepare_run_workspace(
        self, task: Any, run_dir: pathlib.Path, run_id: str
    ) -> tuple[pathlib.Path, dict[str, Any]]:
        if self.suite == "explore":
            run_dir.mkdir(parents=True, exist_ok=True)
            seed_repo = run_dir / "seed_repo"
            build_seed_repo.build_task_seed_repo(task.task_id, seed_repo)
            meta: dict[str, Any] = {
                "suite": "explore",
                "task_id": task.task_id,
                "run_id": run_id,
                "run_dir": run_dir.as_posix(),
                "expected_head_sha": _git_head(seed_repo),
                "inputs_fingerprint": isolation.inputs_fingerprint(
                    self.task_prompt(task.task_id), seed_repo
                ),
            }
            return seed_repo, meta

        if self.suite == "resolve":
            seed_repo, head_sha, _ = suite_schema.materialize_resolve_workspace(
                task, self.evals_root, run_dir
            )
            inv = sorted([a, b] for a, b in scorer._inventory_non_git_entries(seed_repo))
            return seed_repo, {
                "suite": "resolve",
                "task_id": task.task_id,
                "run_id": run_id,
                "run_dir": run_dir.as_posix(),
                "expected_head_sha": head_sha,
                "pristine_inventory": inv,
            }

        seed_repo, head_sha, _, explore_path = suite_schema.materialize_review_workspace(
            task, self.evals_root, run_dir
        )
        inv = sorted([a, b] for a, b in scorer._inventory_non_git_entries(seed_repo))
        return seed_repo, {
            "suite": "review",
            "task_id": task.task_id,
            "run_id": run_id,
            "run_dir": run_dir.as_posix(),
            "expected_head_sha": head_sha,
            "pristine_explore_report": explore_path.read_text(encoding="utf-8"),
            "pristine_inventory": inv,
        }

    def execute(
        self,
        task_id: str,
        harness_dir: pathlib.Path | None,
        run_id: str,
        *,
        timeout: int | None = None,
    ) -> pathlib.Path:
        task = self._get_task(task_id)
        safe_key = _safe_run_key(run_id)
        if self._executor is None:
            raise RuntimeError("executor is not configured on VerificationLoopAdapter")
        run_dir = self.spec.runs_root / safe_key
        meta_path = self._run_meta_path(safe_key)
        if run_dir.is_dir() and meta_path.is_file():
            existing = json.loads(meta_path.read_text(encoding="utf-8"))
            existing_suite = existing.get("suite", "explore")
            existing_tid = existing.get("task_id")
            if existing_tid != task.task_id or existing_suite != self.suite:
                raise ValueError(
                    f"run_id {run_id!r} already bound to '{existing_suite}:{existing_tid}', "
                    f"not '{self.suite}:{task.task_id}'"
                )
            if self.delivered(run_dir):
                return run_dir
        if run_dir.exists():
            build_seed_repo.rmtree_safe(run_dir)
        seed_repo, meta = self._prepare_run_workspace(task, run_dir, run_id)
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        self._executor(task, seed_repo, harness_dir, run_dir, timeout)
        return run_dir

    def delivered(self, run_dir: pathlib.Path) -> bool:
        if self.suite == "review":
            return any(p.is_file() for p in run_dir.glob("review-report-*.md"))
        has_cargo = (run_dir / "Cargo.toml").is_file()
        tests_dir = run_dir / "tests"
        has_verifier = tests_dir.is_dir() and any(p.is_file() for p in tests_dir.glob("*_verifier.rs"))
        if self.suite == "resolve":
            return has_cargo and has_verifier and any(p.is_file() for p in run_dir.glob("resolve-report-*.md"))
        has_report = any(p.is_file() for p in run_dir.glob("explore-report-*.md"))
        return has_cargo and has_verifier and has_report

    def trajectory(self, run_dir: pathlib.Path, *, obs_trunc: int = 50_000) -> str:
        traj_path = run_dir / "trajectory.md"
        if not traj_path.is_file():
            return ""
        text = traj_path.read_text(encoding="utf-8", errors="replace")
        if len(text) <= obs_trunc:
            return text
        return f"{text[:obs_trunc]}\n...[TRUNCATED: {len(text)} -> {obs_trunc} chars]"

    def _collect_deliverable_paths(self, run_dir: pathlib.Path) -> list[pathlib.Path]:
        if self.suite == "review":
            raw = list(run_dir.glob("review-report-*.md")) + list(run_dir.glob("explore-report-*.md"))
            return sorted(p for p in raw if p.is_file())
        candidates: list[pathlib.Path] = []
        cargo = run_dir / "Cargo.toml"
        if cargo.is_file():
            candidates.append(cargo)
        tests_dir = run_dir / "tests"
        if self.suite == "resolve":
            if tests_dir.is_dir():
                candidates.extend(p for p in sorted(tests_dir.glob("*.rs")) if p.is_file())
            candidates.extend(p for p in sorted(run_dir.glob("resolve-report-*.md")) if p.is_file())
            candidates.extend(p for p in sorted(run_dir.glob("gap_check*")) if p.is_file())
            return candidates
        candidates.extend(p for p in sorted(run_dir.glob("explore-report-*.md")) if p.is_file())
        if tests_dir.is_dir():
            candidates.extend(p for p in sorted(tests_dir.glob("*_verifier.rs")) if p.is_file())
        candidates.extend(p for p in sorted(run_dir.glob("gap_check_*.json")) if p.is_file())
        return candidates

    def deliverable_files(self, run_dir: pathlib.Path) -> dict[str, str]:
        candidates = self._collect_deliverable_paths(run_dir)
        out: dict[str, str] = {}
        for path in sorted(candidates, key=lambda p: p.relative_to(run_dir).as_posix()):
            rel = path.relative_to(run_dir).as_posix()
            out[rel] = path.read_text(encoding="utf-8", errors="replace")
        return out

    def deliverable_text(self, run_dir: pathlib.Path) -> str:
        files = self.deliverable_files(run_dir)
        sections = [f"## {rel}\n\n{body.rstrip()}\n" for rel, body in files.items()]
        return "\n".join(sections)

    def _load_bound_meta(
        self, resolved_run: pathlib.Path, expected_task_id: str
    ) -> dict[str, Any] | None:
        meta_path = self._run_meta_path(resolved_run.name)
        if not meta_path.is_file():
            return None
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        if not isinstance(meta, dict) or meta.get("task_id") != expected_task_id:
            return None
        if meta.get("suite", "explore") != self.suite:
            return None
        recorded_dir = meta.get("run_dir")
        if not isinstance(recorded_dir, str) or not recorded_dir:
            return None
        if pathlib.Path(recorded_dir).resolve() != resolved_run:
            return None
        if not isinstance(meta.get("expected_head_sha"), str) or not meta["expected_head_sha"]:
            return None
        return meta

    def _parse_pristine_inventory(self, meta: dict[str, Any]) -> set[tuple[str, str]] | None:
        raw_inv = meta.get("pristine_inventory")
        if raw_inv is None:
            return None
        if not isinstance(raw_inv, list):
            raise ValueError("corrupted run_meta: pristine_inventory must be a list")
        parsed: set[tuple[str, str]] = set()
        for item in raw_inv:
            if not isinstance(item, list) or len(item) != 2:
                raise ValueError("corrupted run_meta: pristine_inventory entry must be a 2-list")
            parsed.add((str(item[0]), str(item[1])))
        return parsed

    def score(self, run_dir: pathlib.Path, task_id: str) -> dict[str, Any] | None:
        task = self._get_task(task_id)
        resolved_run = run_dir.resolve()
        meta = self._load_bound_meta(resolved_run, task.task_id)
        if meta is None:
            return None
        seed_repo = resolved_run / "seed_repo"
        expected_head_sha = str(meta["expected_head_sha"])
        score_work = self.work_root / "score_work" / resolved_run.name
        try:
            pristine_inv = self._parse_pristine_inventory(meta)
        except ValueError:
            return None
        if self.suite == "explore":
            expected_fp = str(meta.get("inputs_fingerprint", "")) or None
            report = scorer.score_submission(
                task, seed_repo, expected_head_sha, resolved_run, score_work,
                target_dir=self.target_dir, expected_fingerprint=expected_fp,
            )
        elif self.suite == "resolve":
            report = resolve_scorer.score_resolve_submission(
                task, self.evals_root, seed_repo, expected_head_sha, resolved_run, score_work,
                target_dir=self.target_dir, pristine_inventory=pristine_inv,
            )
        else:
            pristine_explore = meta.get("pristine_explore_report")
            if not isinstance(pristine_explore, str):
                return None
            report = review_scorer.score_review_submission(
                task, self.evals_root, seed_repo, expected_head_sha, pristine_explore,
                resolved_run, score_work, pristine_inventory=pristine_inv,
            )
        return report.to_dict() if report.graded else None
