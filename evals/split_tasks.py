#!/usr/bin/env python3
"""Deterministic stratified train/test splitter for Evals v2."""

from __future__ import annotations

import argparse
import json
import pathlib
import random
import sys
from typing import Any

sys.dont_write_bytecode = True

EVALS_ROOT = pathlib.Path(__file__).resolve().parent
if str(EVALS_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALS_ROOT))

import task_schema  # noqa: E402

BENCHMARK_NAME = "skill-verification-loop-v2"
VALID_SPLITS = frozenset({"all", "train", "test"})


def compute_stratified_split(
    tasks: dict[str, task_schema.TaskMeta],
    *,
    seed: int = 42,
    train_fraction: float = 0.5,
) -> dict[str, Any]:
    if not (0.0 < train_fraction < 1.0):
        raise ValueError(f"train_fraction must satisfy 0 < f < 1, got {train_fraction!r}")

    by_domain: dict[str, list[str]] = {}
    for tid, meta in sorted(tasks.items()):
        by_domain.setdefault(meta.domain, []).append(tid)

    train_ids: list[str] = []
    test_ids: list[str] = []
    for domain in sorted(by_domain):
        items = list(by_domain[domain])
        rng = random.Random(f"{seed}:{domain}")
        rng.shuffle(items)
        if len(items) < 2:
            train_ids.extend(items)
            continue
        n_train = max(1, min(len(items) - 1, int(round(len(items) * train_fraction))))
        train_ids.extend(items[:n_train])
        test_ids.extend(items[n_train:])

    return {
        "benchmark": BENCHMARK_NAME,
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
    split_file: pathlib.Path, known_ids: set[str]
) -> tuple[list[str], list[str]]:
    raw = json.loads(split_file.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("split file top-level JSON must be an object")
    if raw.get("benchmark") != BENCHMARK_NAME:
        raise ValueError(
            f"split file benchmark mismatch: expected {BENCHMARK_NAME!r}, got {raw.get('benchmark')!r}"
        )
    train_ids = _validate_id_list(raw.get("train"), "train", known_ids)
    test_ids = _validate_id_list(raw.get("test"), "test", known_ids)
    overlap = sorted(set(train_ids) & set(test_ids))
    if overlap:
        raise ValueError(f"split file train/test overlap detected: {overlap}")
    return train_ids, test_ids


def select_split(
    tasks: dict[str, task_schema.TaskMeta],
    split: str,
    split_file: pathlib.Path | None,
) -> dict[str, task_schema.TaskMeta]:
    if split not in VALID_SPLITS:
        raise ValueError(f"invalid split {split!r}; expected one of {sorted(VALID_SPLITS)}")
    if split == "all":
        if split_file is not None:
            _load_validated_split(split_file, set(tasks.keys()))
        return dict(sorted(tasks.items()))
    if split_file is None:
        raise ValueError(f"split {split!r} requires a split_file path")
    train_ids, test_ids = _load_validated_split(split_file, set(tasks.keys()))
    chosen = train_ids if split == "train" else test_ids
    return {tid: tasks[tid] for tid in chosen}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate a deterministic stratified train/test split JSON file."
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

    tasks = task_schema.discover_tasks(EVALS_ROOT)
    payload = compute_stratified_split(
        tasks, seed=args.seed, train_fraction=args.train_fraction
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
