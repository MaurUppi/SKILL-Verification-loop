#!/usr/bin/env python3
"""Generic strict VER-006 Rust mutation gap-check runner on a temporary crate/workspace copy.

Features:
- Keeps the target repository strictly read-only by copying the crate (or full Cargo
  workspace when `workspace_root` is configured) to a scratch copy.
- Applies optional minimal fix patches on the temporary copy with strict `count == 1`.
- Verifies 100% GREEN baseline (verifier + optional crate unit tests) before mutating.
- Runs `cargo test ... -- --test-threads=1 --nocapture` in an isolated process group with
  explicit timeout cleanup (`os.killpg`) so no orphan cargo/rustc/test processes linger.
- Classifies outcomes strictly per VER-006 (assertion failure with explicit checkpoint
  tag vs. survival vs. compile error vs. timeout vs. runtime panic vs. skipped).
- Enforces `UNCOVERED` coverage checks: every expected/discovered `proptest!` test must
  kill at least one mutant (unless `allow_uncovered: true`).
- Snapshots and restores `Cargo.toml`, mutated files, and `.proptest-regressions` in
  `finally` so mutant-induced seeds never pollute real RED regression files.

Exit codes:
  0 - All mutants killed and zero uncovered verifier tests
  1 - Configuration, patch, or GREEN baseline failure
  2 - Usage error, surviving gaps, non-kills, or uncovered verifier tests
  3 - Required external tool (`cargo`) is unavailable
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import time
from typing import Any

sys.dont_write_bytecode = True

DEFAULT_CHECKPOINT_REGEX = r"([A-Z]+[0-9]+[a-z]?\[[^\]]+\])"

EXAMPLE_CONFIG: dict[str, Any] = {
    "harness_root": "<abs-path-to-scratch>/verify-example",
    "workspace_root": "<optional-abs-path-to-cargo-workspace-root>",
    "repo_crate": "<abs-path-to-target-crate>",
    "copy_dir": "crate-copy",
    "cargo_toml": "Cargo.toml",
    "target_dir": "target",
    "test_bin": "example_verifier",
    "test_filters": [],
    "expected_tests": [],
    "allow_uncovered": False,
    "crate_unit_tests": [],
    "regression_files": ["tests/example_verifier.proptest-regressions"],
    "checkpoint_regex": DEFAULT_CHECKPOINT_REGEX,
    "verifier_file_regex": r"at (tests/[^\s:]+\.rs:\d+)",
    "timeout_sec": 60,
    "baseline_timeout_sec": 120,
    "patches": [
        {
            "label": "EXAMPLE_FIX",
            "file": "src/lib.rs",
            "find": "old_expr()",
            "replace": "new_expr()",
        }
    ],
    "mutants": [
        {
            "id": "M01_example_off_by_one",
            "file": "src/lib.rs",
            "find": "x > 0",
            "replace": "x > 1",
            "intent": "reject boundary x == 1",
        }
    ],
}

UNINTENDED_PANIC_MARKERS = (
    "attempt to add with overflow",
    "attempt to subtract with overflow",
    "attempt to multiply with overflow",
    "attempt to divide by zero",
    "attempt to calculate the remainder with a divisor of zero",
    "index out of bounds",
    "range end index",
    "byte index",
)


def resolve_path(base: pathlib.Path, value: str) -> pathlib.Path:
    p = pathlib.Path(value)
    return p if p.is_absolute() else (base / p)


def rewrite_manifest_paths(
    toml_text: str, src_root: pathlib.Path, dst_root: pathlib.Path
) -> str:
    """Replace src_root path references with dst_root once, respecting path boundaries."""
    variants = sorted(
        dict.fromkeys((str(src_root), src_root.as_posix())),
        key=len,
        reverse=True,
    )
    pattern = re.compile(
        "(?:" + "|".join(re.escape(v) for v in variants) + r")(?=[/\\\"'\s]|$)"
    )
    replacement = dst_root.as_posix()
    return pattern.sub(lambda _: replacement, toml_text)


def write_source_fresh(path: pathlib.Path, content: str) -> None:
    """Write source text and bump mtime so Cargo never reuses a stale incremental artifact."""
    prev_ns = path.stat().st_mtime_ns if path.exists() else 0
    path.write_text(content, encoding="utf-8")
    now_ns = time.time_ns()
    fresh_ns = max(now_ns, prev_ns + 1_000_000_000)
    os.utime(path, ns=(fresh_ns, fresh_ns))


def resolve_copied_file(
    copied_crate: pathlib.Path, copy_root: pathlib.Path, rel_file: str
) -> pathlib.Path:
    """Resolve a patch/mutant file path relative to the copied crate or workspace root."""
    p_crate = copied_crate / rel_file
    if p_crate.exists():
        return p_crate
    p_root = copy_root / rel_file
    if p_root.exists():
        return p_root
    return p_crate


def discover_proptest_names(verifier_path: pathlib.Path) -> list[str]:
    """Extract test function names declared inside `proptest! { ... }` blocks."""
    if not verifier_path.is_file():
        return []
    text = verifier_path.read_text(encoding="utf-8", errors="replace")
    # Strip // line comments before scanning blocks
    cleaned = re.sub(r"//[^\n]*", "", text)
    names: list[str] = []
    idx = 0
    while True:
        m = re.search(r"\bproptest!\s*\{", cleaned[idx:])
        if not m:
            break
        start = idx + m.end()
        depth = 1
        pos = start
        while pos < len(cleaned) and depth > 0:
            ch = cleaned[pos]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            pos += 1
        block = cleaned[start : pos - 1]
        for fn_m in re.finditer(r"#\s*\[\s*test\s*\][\s\S]*?\bfn\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", block):
            fn_name = fn_m.group(1)
            if fn_name not in names:
                names.append(fn_name)
        idx = pos
    return names


def run_cmd(
    cmd: list[str], target_dir: pathlib.Path, timeout_sec: int
) -> tuple[int, str, bool]:
    env = os.environ.copy()
    env["CARGO_TARGET_DIR"] = str(target_dir)
    popen_kwargs: dict[str, Any] = {
        "env": env,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, **popen_kwargs)
    try:
        out, _ = proc.communicate(timeout=timeout_sec)
        return proc.returncode, out or "", False
    except subprocess.TimeoutExpired as exc:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            proc.kill()
            out, _ = proc.communicate()
        else:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                out, _ = proc.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                out, _ = proc.communicate()
        partial = (exc.output or "") if isinstance(exc.output, str) else ""
        return -1, partial + (out or ""), True


def extract_failed_tests(out: str) -> list[str]:
    """Extract failing test names from `cargo test` output (works with and without --nocapture)."""
    names: list[str] = []
    # 1. Final libtest summary block: "failures:\n    test_name\n\ntest result: FAILED"
    summary_m = re.search(
        r"(?m)^failures:\n((?:[ \t]+\S+\n)+)\n?test result: FAILED", out
    )
    if summary_m:
        for line in summary_m.group(1).splitlines():
            tok = line.strip()
            if tok and tok not in names:
                names.append(tok)
    # 2. Inline status lines (when stdout was not interleaved by --nocapture)
    for tok in re.findall(r"test (\S+) \.\.\. FAILED", out):
        if tok not in names:
            names.append(tok)
    return names


def classify_outcome(
    rc: int,
    out: str,
    timed_out: bool,
    checkpoint_re: re.Pattern[str],
    verifier_file_re: re.Pattern[str],
) -> tuple[str, str, list[str]]:
    if timed_out:
        return "timeout", "exceeded timeout", []
    if rc == 0:
        return "survival", "no law rejected mutant", []
    if "could not compile" in out or "error[E" in out:
        return "compile/syntax error", "compilation failed", []

    failed_tests = extract_failed_tests(out)
    test_label = failed_tests[0] if failed_tests else "unknown_test"

    if any(marker in out for marker in UNINTENDED_PANIC_MARKERS):
        return "runtime panic outside intended comparison", test_label, failed_tests

    m_law = checkpoint_re.search(out)
    m_loc = verifier_file_re.search(out)
    if m_law:
        loc = m_loc.group(1) if m_loc else "verifier"
        return "assertion failure", f"{test_label} -> {m_law.group(1)} ({loc})", failed_tests

    return (
        "runtime panic outside intended comparison",
        f"{test_label} (no matching checkpoint tag)",
        failed_tests,
    )


def snapshot_files(paths: list[pathlib.Path]) -> dict[pathlib.Path, str | None]:
    return {p: (p.read_text(encoding="utf-8") if p.exists() else None) for p in paths}


def restore_files(snapshots: dict[pathlib.Path, str | None]) -> None:
    for p, content in snapshots.items():
        if content is not None:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        elif p.exists():
            p.unlink()


def discover_regression_files(
    harness_root: pathlib.Path, test_bin: str, explicit: list[str] | None
) -> list[pathlib.Path]:
    paths: list[pathlib.Path] = []
    if explicit:
        for rel in explicit:
            paths.append(resolve_path(harness_root, rel))
    default_file = harness_root / "tests" / f"{test_bin}.proptest-regressions"
    if default_file not in paths:
        paths.append(default_file)
    alt_dir = harness_root / "proptest-regressions"
    if alt_dir.exists():
        for p in sorted(alt_dir.rglob("*.txt")):
            if p not in paths:
                paths.append(p)
    return paths


def run_gap_check(cfg: dict[str, Any], json_out: pathlib.Path | None) -> int:
    if shutil.which("cargo") is None:
        print("UNAVAILABLE: 'cargo' executable not found on PATH.", file=sys.stderr)
        return 3

    harness_root = pathlib.Path(cfg["harness_root"]).resolve()
    repo_crate = pathlib.Path(cfg["repo_crate"]).resolve()
    ws_raw = cfg.get("workspace_root")
    workspace_root = pathlib.Path(ws_raw).resolve() if ws_raw else None
    copy_dir = resolve_path(harness_root, cfg.get("copy_dir", "crate-copy")).resolve()
    cargo_toml = resolve_path(harness_root, cfg.get("cargo_toml", "Cargo.toml")).resolve()
    target_dir = resolve_path(harness_root, cfg.get("target_dir", "target")).resolve()
    test_bin = str(cfg["test_bin"])
    test_filters = list(cfg.get("test_filters") or [])
    crate_unit_tests = list(cfg.get("crate_unit_tests") or [])
    timeout_sec = int(cfg.get("timeout_sec", 60))
    baseline_timeout_sec = int(cfg.get("baseline_timeout_sec", 120))
    skip_copy = bool(cfg.get("skip_copy", False))
    allow_uncovered = bool(cfg.get("allow_uncovered", False))
    patches = list(cfg.get("patches") or [])
    mutants = list(cfg.get("mutants") or [])

    checkpoint_re = re.compile(cfg.get("checkpoint_regex", DEFAULT_CHECKPOINT_REGEX))
    verifier_file_re = re.compile(
        cfg.get("verifier_file_regex", r"at (tests/[^\s:]+\.rs:\d+)")
    )

    if not cargo_toml.exists():
        print(f"ERROR: harness Cargo.toml not found: {cargo_toml}", file=sys.stderr)
        return 1

    copy_source = workspace_root if workspace_root is not None else repo_crate
    if workspace_root is not None:
        try:
            crate_rel = repo_crate.relative_to(workspace_root)
        except ValueError:
            print(
                f"ERROR: repo_crate '{repo_crate}' is not inside workspace_root '{workspace_root}'",
                file=sys.stderr,
            )
            return 1
        copied_crate = (copy_dir / crate_rel).resolve()
    else:
        copied_crate = copy_dir

    if not skip_copy:
        if not copy_source.exists():
            print(f"ERROR: source directory not found: {copy_source}", file=sys.stderr)
            return 1
        if copy_dir.exists():
            shutil.rmtree(copy_dir)
        shutil.copytree(
            copy_source,
            copy_dir,
            copy_function=shutil.copyfile,
            ignore=shutil.ignore_patterns("target", ".git"),
        )
    elif not copy_dir.exists():
        print(f"ERROR: skip_copy=true but copy_dir missing: {copy_dir}", file=sys.stderr)
        return 1

    for idx, patch in enumerate(patches, start=1):
        label = patch.get("label", f"PATCH_{idx}")
        rel_file = patch["file"]
        old = patch["find"]
        new = patch["replace"]
        target_file = resolve_copied_file(copied_crate, copy_dir, rel_file)
        if not target_file.exists():
            print(f"ERROR: patch {label} target not found: {target_file}", file=sys.stderr)
            return 1
        txt = target_file.read_text(encoding="utf-8")
        matches = txt.count(old)
        if matches != 1:
            print(
                f"ERROR: patch {label} in {rel_file} expected 1 match, got {matches}",
                file=sys.stderr,
            )
            return 1
        write_source_fresh(target_file, txt.replace(old, new, 1))

    orig_toml = cargo_toml.read_text(encoding="utf-8")
    repo_variants = (str(repo_crate), repo_crate.as_posix())
    if not any(v in orig_toml for v in repo_variants):
        print(
            f"ERROR: repo_crate path '{repo_crate}' not found in {cargo_toml}",
            file=sys.stderr,
        )
        return 1
    if workspace_root is not None:
        patched_toml = rewrite_manifest_paths(orig_toml, workspace_root, copy_dir)
    else:
        patched_toml = rewrite_manifest_paths(orig_toml, repo_crate, copied_crate)

    regr_paths = discover_regression_files(
        harness_root, test_bin, cfg.get("regression_files")
    )
    regr_snapshots = snapshot_files(regr_paths)

    explicit_expected = [str(t) for t in (cfg.get("expected_tests") or [])]
    if explicit_expected:
        expected_tests = explicit_expected
    else:
        expected_tests = discover_proptest_names(harness_root / "tests" / f"{test_bin}.rs")

    results: list[dict[str, Any]] = []
    killed, gaps, non_kills = 0, [], []
    covered_tests: set[str] = set()

    try:
        cargo_toml.write_text(patched_toml, encoding="utf-8")

        print("=== STEP 1: Verify 100% GREEN baseline on temporary copy ===")
        baseline_filters = test_filters if test_filters else [""]
        for flt in baseline_filters:
            cmd = [
                "cargo",
                "test",
                "--manifest-path",
                str(cargo_toml),
                "--test",
                test_bin,
            ]
            if flt:
                cmd.append(flt)
            cmd.extend(["--", "--test-threads=1"])
            rc_v, out_v, to_v = run_cmd(cmd, target_dir, baseline_timeout_sec)
            label = flt or "<all>"
            print(f"Verifier baseline ({label}): exit={rc_v}, timed_out={to_v}")
            if rc_v != 0 or to_v:
                print("BASELINE RED; aborting to prevent false kills.")
                print(out_v)
                return 1

        for unit_flt in crate_unit_tests:
            cmd = [
                "cargo",
                "test",
                "--quiet",
                "--manifest-path",
                str(copied_crate / "Cargo.toml"),
                "--lib",
                unit_flt,
                "--",
                "--test-threads=1",
            ]
            rc_u, out_u, to_u = run_cmd(cmd, target_dir, baseline_timeout_sec)
            print(f"Crate unit tests ({unit_flt}): exit={rc_u}, timed_out={to_u}")
            if rc_u != 0 or to_u:
                print("CRATE UNIT TEST BASELINE RED; aborting.")
                print(out_u)
                return 1

        restore_files(regr_snapshots)

        print(f"\n=== STEP 2: Strict VER-006 Mutation Gap Check ({len(mutants)} mutants) ===")
        for mutant in mutants:
            mid = str(mutant["id"])
            rel_file = str(mutant["file"])
            old = str(mutant["find"])
            new = str(mutant["replace"])
            intent = str(mutant.get("intent", ""))
            target_file = resolve_copied_file(copied_crate, copy_dir, rel_file)

            if not target_file.exists():
                non_kills.append((mid, f"unreached/skipped (missing file {rel_file})"))
                results.append(
                    {
                        "id": mid,
                        "status": "non-kill",
                        "category": "unreached/skipped",
                        "detail": f"missing file {rel_file}",
                        "intent": intent,
                    }
                )
                print(f"  [ERROR-SKIP] {mid}: missing file {rel_file}")
                continue

            base = target_file.read_text(encoding="utf-8")
            matches = base.count(old)
            if matches != 1:
                non_kills.append((mid, f"unreached/skipped (matches={matches})"))
                results.append(
                    {
                        "id": mid,
                        "status": "non-kill",
                        "category": "unreached/skipped",
                        "detail": f"matches={matches}",
                        "intent": intent,
                    }
                )
                print(f"  [ERROR-SKIP] {mid}: pattern matches={matches} (fix context)")
                continue

            write_source_fresh(target_file, base.replace(old, new, 1))
            try:
                cat, detail, killed_tests = "survival", "no law rejected mutant", []
                for flt in baseline_filters:
                    cmd = [
                        "cargo",
                        "test",
                        "--manifest-path",
                        str(cargo_toml),
                        "--test",
                        test_bin,
                    ]
                    if flt:
                        cmd.append(flt)
                    cmd.extend(["--", "--test-threads=1", "--nocapture"])
                    rc_m, out_m, to_m = run_cmd(cmd, target_dir, timeout_sec)
                    cat, detail, killed_tests = classify_outcome(
                        rc_m, out_m, to_m, checkpoint_re, verifier_file_re
                    )
                    if cat != "survival":
                        break
            finally:
                write_source_fresh(target_file, base)
                restore_files(regr_snapshots)

            if cat == "assertion failure":
                killed += 1
                for kt in killed_tests:
                    covered_tests.add(kt.split("::")[-1])
                results.append(
                    {
                        "id": mid,
                        "status": "killed",
                        "category": cat,
                        "detail": detail,
                        "killed_by_tests": killed_tests,
                        "intent": intent,
                    }
                )
                print(f"  [KILLED]   {mid} | killed_by={detail} | {intent}")
            elif cat == "survival":
                gaps.append(mid)
                results.append(
                    {
                        "id": mid,
                        "status": "gap",
                        "category": cat,
                        "detail": detail,
                        "intent": intent,
                    }
                )
                print(f"  [GAP]      {mid} | {intent}")
            else:
                non_kills.append((mid, f"{cat}: {detail}"))
                results.append(
                    {
                        "id": mid,
                        "status": "non-kill",
                        "category": cat,
                        "detail": detail,
                        "intent": intent,
                    }
                )
                print(f"  [NON-KILL] {mid} | {cat}: {detail}")

        uncovered = [
            t for t in expected_tests if t.split("::")[-1] not in covered_tests
        ]
        for u in uncovered:
            print(f"  [UNCOVERED] {u}: killed 0 mutants")

        summary = {
            "total": len(mutants),
            "killed": killed,
            "gaps": gaps,
            "non_kills": non_kills,
            "expected_tests": expected_tests,
            "covered_tests": sorted(covered_tests),
            "uncovered_tests": uncovered,
            "results": results,
        }
        if json_out is not None:
            json_out.parent.mkdir(parents=True, exist_ok=True)
            json_out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

        print(
            f"\nSummary: killed={killed}/{len(mutants)}, "
            f"gaps={len(gaps)}, non_kills={len(non_kills)}, "
            f"uncovered={len(uncovered)}"
        )
        if gaps:
            print("Surviving gaps:", gaps)
        if non_kills:
            print("Non-kills:", non_kills)
        if uncovered and not allow_uncovered:
            print("Uncovered tests:", uncovered)

        ok = not gaps and not non_kills and (allow_uncovered or not uncovered)
        return 0 if ok else 2
    finally:
        cargo_toml.write_text(orig_toml, encoding="utf-8")
        restore_files(regr_snapshots)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run a strict VER-006 Rust mutation gap check on a temporary crate or "
            "workspace copy using a JSON configuration file."
        )
    )
    parser.add_argument(
        "--config",
        type=pathlib.Path,
        help="Path to the JSON mutation config file.",
    )
    parser.add_argument(
        "--init-example",
        type=pathlib.Path,
        help="Write an example JSON config file to this path and exit.",
    )
    parser.add_argument(
        "--json-out",
        type=pathlib.Path,
        help="Optional path to write structured JSON results.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.init_example is not None:
        args.init_example.parent.mkdir(parents=True, exist_ok=True)
        args.init_example.write_text(json.dumps(EXAMPLE_CONFIG, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote example config to {args.init_example}")
        return 0
    if args.config is None:
        print("ERROR: provide --config <path.json> or --init-example <path.json>", file=sys.stderr)
        return 2
    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    return run_gap_check(cfg, args.json_out)


if __name__ == "__main__":
    sys.exit(main())
