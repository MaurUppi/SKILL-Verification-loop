#!/usr/bin/env python3
"""Deterministic stratified train/test splitter for Evals v2/v3."""

from __future__ import annotations

import argparse
import json
import pathlib
import random
import sys
from types import MappingProxyType
from typing import Any

sys.dont_write_bytecode = True

EVALS_ROOT = pathlib.Path(__file__).resolve().parent
if str(EVALS_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALS_ROOT))

import suite_schema  # noqa: E402
import task_schema  # noqa: E402

BENCHMARK_NAME = "skill-verification-loop-v2"
SUITE_BENCHMARK_NAMES = MappingProxyType(
    {
        "explore": BENCHMARK_NAME,
        "resolve": "skill-verification-loop-v3-resolve",
        "review": "skill-verification-loop-v3-review",
    }
)
VALID_SUITES = frozenset(SUITE_BENCHMARK_NAMES.keys())
VALID_SPLITS = frozenset({"all", "train", "test"})


def _require_suite(suite: str) -> str:
    if suite not in SUITE_BENCHMARK_NAMES:
        raise ValueError(f"invalid suite {suite!r}; expected one of {sorted(VALID_SUITES)}")
    return SUITE_BENCHMARK_NAMES[suite]


def _group_units_by_domain(
    tasks: dict[str, Any], suite: str
) -> dict[str, list[list[str]]]:
    if suite != "review":
        by_domain: dict[str, list[list[str]]] = {}
        for tid, meta in sorted(tasks.items()):
            by_domain.setdefault(meta.domain, []).append([tid])
        return by_domain

    by_domain_pair: dict[str, dict[str, list[str]]] = {}
    for tid, meta in sorted(tasks.items()):
        by_domain_pair.setdefault(meta.domain, {}).setdefault(meta.pair_id, []).append(tid)
    return {
        domain: [pairs[pid] for pid in sorted(pairs)]
        for domain, pairs in sorted(by_domain_pair.items())
    }


def compute_stratified_split(
    tasks: dict[str, Any],
    *,
    seed: int = 42,
    train_fraction: float = 0.5,
    suite: str = "explore",
) -> dict[str, Any]:
    benchmark_name = _require_suite(suite)
    if not (0.0 < train_fraction < 1.0):
        raise ValueError(f"train_fraction must satisfy 0 < f < 1, got {train_fraction!r}")

    units_by_domain = _group_units_by_domain(tasks, suite)
    train_ids: list[str] = []
    test_ids: list[str] = []
    for domain in sorted(units_by_domain):
        units = list(units_by_domain[domain])
        rng = random.Random(f"{seed}:{domain}")
        rng.shuffle(units)
        if len(units) < 2:
            for unit in units:
                train_ids.extend(unit)
            continue
        n_train = max(1, min(len(units) - 1, int(round(len(units) * train_fraction))))
        for unit in units[:n_train]:
            train_ids.extend(unit)
        for unit in units[n_train:]:
            test_ids.extend(unit)

    return {
        "benchmark": benchmark_name,
        "seed": seed,
        "train_fraction": train_fraction,
        "train": sorted(train_ids),
        "test": sorted(test_ids),
    }


def _validate_id_list(raw: Any, key: str, known_ids: set[str]) -> list[str]:
    if not isinstance(raw, list) or not all(isinstance(x, str) and x.strip() for x in raw):
        raise ValueError(f"split file '{key}' must be a list of non-empty strings")
    if len(set(raw)) != len(raw):
        raise ValueError(f"split file '{key}' contains duplicate task IDs")
    unknown = [tid for tid in raw if tid not in known_ids]
    if unknown:
        raise ValueError(f"split file '{key}' contains unknown task IDs: {unknown}")
    return list(raw)


def _load_validated_split(
    split_file: pathlib.Path,
    known_ids: set[str],
    *,
    benchmark_name: str = BENCHMARK_NAME,
) -> tuple[list[str], list[str]]:
    raw = json.loads(split_file.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("split file top-level JSON must be an object")
    if raw.get("benchmark") != benchmark_name:
        raise ValueError(
            f"split file benchmark mismatch: expected {benchmark_name!r}, got {raw.get('benchmark')!r}"
        )
    train_ids = _validate_id_list(raw.get("train"), "train", known_ids)
    test_ids = _validate_id_list(raw.get("test"), "test", known_ids)
    overlap = sorted(set(train_ids) & set(test_ids))
    if overlap:
        raise ValueError(f"split file train/test overlap detected: {overlap}")
    return train_ids, test_ids


def _assert_no_review_pair_split(
    tasks: dict[str, Any], train_ids: list[str], test_ids: list[str]
) -> None:
    members_by_pair: dict[str, set[str]] = {}
    for tid, meta in tasks.items():
        pid = getattr(meta, "pair_id", None)
        if not isinstance(pid, str) or not pid.strip():
            raise ValueError(f"review task {tid!r} missing non-empty pair_id")
        members_by_pair.setdefault(pid, set()).add(tid)

    train_set = set(train_ids)
    test_set = set(test_ids)
    train_pairs = {tasks[tid].pair_id for tid in train_set}
    test_pairs = {tasks[tid].pair_id for tid in test_set}
    pair_overlap = sorted(train_pairs & test_pairs)
    if pair_overlap:
        raise ValueError(
            f"split file splits review pair_id(s) across train and test: {pair_overlap}"
        )
    for label, chosen_set, chosen_pairs in (
        ("train", train_set, train_pairs),
        ("test", test_set, test_pairs),
    ):
        incomplete = sorted(
            pid for pid in chosen_pairs if not members_by_pair[pid].issubset(chosen_set)
        )
        if incomplete:
            raise ValueError(
                f"split file '{label}' has incomplete review pair_id(s): {incomplete}"
            )


def select_split(
    tasks: dict[str, Any],
    split: str,
    split_file: pathlib.Path | None,
    *,
    suite: str = "explore",
) -> dict[str, Any]:
    benchmark_name = _require_suite(suite)
    if split not in VALID_SPLITS:
        raise ValueError(f"invalid split {split!r}; expected one of {sorted(VALID_SPLITS)}")
    if split != "all" and split_file is None:
        raise ValueError(f"split {split!r} requires a split_file path")
    train_ids: list[str] = []
    test_ids: list[str] = []
    if split_file is not None:
        train_ids, test_ids = _load_validated_split(
            split_file, set(tasks.keys()), benchmark_name=benchmark_name
        )
        if suite == "review":
            _assert_no_review_pair_split(tasks, train_ids, test_ids)
    if split == "all":
        return dict(sorted(tasks.items()))
    chosen = train_ids if split == "train" else test_ids
    return {tid: tasks[tid] for tid in chosen}


def discover_suite_tasks(
    suite: str, evals_root: pathlib.Path = EVALS_ROOT
) -> dict[str, Any]:
    _require_suite(suite)
    if suite == "explore":
        return task_schema.discover_tasks(evals_root)
    if suite == "resolve":
        return suite_schema.discover_resolve_tasks(evals_root)
    return suite_schema.discover_review_tasks(evals_root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate a deterministic stratified train/test split JSON file."
    )
    parser.add_argument(
        "--suite",
        choices=tuple(SUITE_BENCHMARK_NAMES),
        default="explore",
        help="Evaluation suite to split (default: explore).",
    )
    parser.add_argument("--seed", type=int, default=42, help="Random seed (default: 42).")
    parser.add_argument(
        "--train-fraction",
        type=float,
        default=0.5,
        help="Fraction of tasks per domain assigned to train (0 < f < 1, default: 0.5).",
    )
    parser.add_argument(
        "--output",
        type=pathlib.Path,
        required=True,
        help="Output JSON path (refuses to overwrite an existing file).",
    )
    args = parser.parse_args(argv)

    tasks = discover_suite_tasks(args.suite)
    payload = compute_stratified_split(
        tasks, seed=args.seed, train_fraction=args.train_fraction, suite=args.suite
    )
    out_path = args.output.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with out_path.open("x", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, indent=2) + "\n")
    except FileExistsError:
        print(f"ERROR: refusing to overwrite existing split file: {out_path.as_posix()}", file=sys.stderr)
        return 1

    print(f"SPLIT_WRITTEN: {out_path.as_posix()} (train={len(payload['train'])}, test={len(payload['test'])})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
