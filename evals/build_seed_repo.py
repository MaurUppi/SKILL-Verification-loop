#!/usr/bin/env python3
"""Build deterministic 3-commit git seed repositories for Evals v2 tasks."""

from __future__ import annotations

import argparse
import os
import pathlib
import shutil
import stat
import subprocess
import sys
from typing import Callable

sys.dont_write_bytecode = True

EVALS_ROOT = pathlib.Path(__file__).resolve().parent
DEFAULT_TASK_ID = "protocol-codec/frame-buffer-ws"

FIXED_ENV = {
    "GIT_AUTHOR_NAME": "Eval Fixture",
    "GIT_AUTHOR_EMAIL": "eval@example.invalid",
    "GIT_COMMITTER_NAME": "Eval Fixture",
    "GIT_COMMITTER_EMAIL": "eval@example.invalid",
    "GIT_AUTHOR_DATE": "2026-01-10T10:00:00Z",
    "GIT_COMMITTER_DATE": "2026-01-10T10:00:00Z",
}


def _git_env(date_offset_sec: int) -> dict[str, str]:
    env = os.environ.copy()
    env.update(FIXED_ENV)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    if date_offset_sec:
        ts = f"2026-01-10T10:0{date_offset_sec}:00Z"
        env["GIT_AUTHOR_DATE"] = ts
        env["GIT_COMMITTER_DATE"] = ts
    return env


def git(repo: pathlib.Path, *args: str, date_offset_sec: int = 0) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        env=_git_env(date_offset_sec),
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )


def _git_stdout(repo: pathlib.Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        env=_git_env(0),
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise ValueError(f"{label}: expected 1 match, found {count}")
    return text.replace(old, new, 1)


def _handle_remove_readonly(func: Callable[..., object], path: str, _exc: BaseException) -> None:
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    func(path)


def rmtree_safe(path: pathlib.Path) -> None:
    if path.exists():
        shutil.rmtree(path, onexc=_handle_remove_readonly)


def _copy_fixture(
    fixture_dir: pathlib.Path, out_dir: pathlib.Path, extra_ignores: tuple[str, ...] = ()
) -> None:
    rmtree_safe(out_dir)
    shutil.copytree(
        fixture_dir,
        out_dir,
        ignore=shutil.ignore_patterns("target", ".git", "Cargo.lock", ".DS_Store", *extra_ignores),
    )


def _commit_stage(repo: pathlib.Path, message: str, offset: int) -> str:
    git(repo, "add", ".")
    git(repo, "-c", "commit.gpgsign=false", "commit", "-m", message, date_offset_sec=offset)
    return _git_stdout(repo, "rev-parse", "HEAD")


def build_seed_repo(fixture_dir: pathlib.Path, out_dir: pathlib.Path) -> pathlib.Path:
    """Build the 3-commit seed repo for `protocol-codec/frame-buffer-ws`."""
    _copy_fixture(fixture_dir, out_dir)
    fb_lib = out_dir / "crates" / "frame-buffer" / "src" / "lib.rs"
    final_src = fb_lib.read_text(encoding="utf-8")

    v1_src = _replace_once(
        final_src,
        "        if seq < self.next_seq {\n"
        "            return Err(CodecError::OutOfOrder);\n"
        "        }\n"
        "        let offset = (seq - self.next_seq) as usize;\n"
        "        if offset > self.cap {\n"
        "            return Err(CodecError::WindowFull);\n"
        "        }\n",
        "        let _offset = seq.wrapping_sub(self.next_seq) as usize;\n",
        "frame-buffer v1 push",
    )
    v1_src = _replace_once(
        v1_src,
        "    #[test]\n"
        "    fn rejects_seq_below_next() {\n"
        "        let mut buf = ReorderBuffer::new(4, 10);\n"
        "        assert_eq!(buf.push(9, vec![]), Err(CodecError::OutOfOrder));\n"
        "    }\n",
        "",
        "frame-buffer v1 test",
    )
    v2_src = _replace_once(
        final_src,
        "        let offset = (seq - self.next_seq) as usize;\n"
        "        if offset > self.cap {\n"
        "            return Err(CodecError::WindowFull);\n"
        "        }\n",
        "        let _offset = (seq - self.next_seq) as usize;\n",
        "frame-buffer v2 push",
    )

    git(out_dir, "init", "-b", "main")
    fb_lib.write_text(v1_src, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "feat(buffer): add codec-types and initial ReorderBuffer", 0)
    fb_lib.write_text(v2_src, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "fix(buffer): reject sequence numbers below next_seq", 1)
    fb_lib.write_text(final_src, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "feat(buffer): enforce capacity upper bound on push", 2)
    return out_dir


def _build_tlv_framer(fixture_dir: pathlib.Path, out_dir: pathlib.Path) -> pathlib.Path:
    _copy_fixture(fixture_dir, out_dir)
    lib_rs = out_dir / "src" / "lib.rs"
    final_src = lib_rs.read_text(encoding="utf-8")

    v2_src = _replace_once(
        final_src,
        "    if frame.value.len() >= MAX_VALUE_LEN {",
        "    if frame.value.len() > MAX_VALUE_LEN {",
        "tlv v2 encode",
    )
    v2_src = _replace_once(
        v2_src,
        "    if len >= MAX_VALUE_LEN {",
        "    if len > MAX_VALUE_LEN {",
        "tlv v2 decode",
    )
    v1_src = _replace_once(
        v2_src,
        "    if input.len() < 3 + len {",
        "    if len == 0 || input.len() < 3 + len {",
        "tlv v1 zero-len",
    )
    v1_src = _replace_once(
        v1_src,
        "\n    #[test]\n"
        "    fn roundtrip_empty_value() {\n"
        "        let frame = TlvFrame {\n"
        "            tag: 3,\n"
        "            value: Vec::new(),\n"
        "        };\n"
        "        let wire = encode_tlv(&frame).unwrap();\n"
        "        let (decoded, consumed) = decode_tlv(&wire).unwrap();\n"
        "        assert_eq!(decoded, frame);\n"
        "        assert_eq!(consumed, 3);\n"
        "    }\n",
        "\n",
        "tlv v1 test",
    )

    git(out_dir, "init", "-b", "main")
    lib_rs.write_text(v1_src, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "feat(tlv): add initial TLV frame encoder and decoder", 0)
    lib_rs.write_text(v2_src, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "fix(tlv): allow zero-length values without false truncation", 1)
    lib_rs.write_text(final_src, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "feat(tlv): tighten maximum value length guard", 2)
    return out_dir


def _lease_v2_src(final_src: str) -> str:
    return _replace_once(
        final_src,
        "        let Some(exp) = self.entries.get_mut(&key) else {\n"
        "            return Err(LeaseError::NotFound);\n"
        "        };\n"
        "        let new_exp = now.saturating_add(ttl);\n"
        "        *exp = new_exp;\n"
        "        Ok(new_exp)",
        "        let Some(&exp) = self.entries.get(&key) else {\n"
        "            return Err(LeaseError::NotFound);\n"
        "        };\n"
        "        if exp <= now {\n"
        "            self.entries.remove(&key);\n"
        "            return Err(LeaseError::Expired);\n"
        "        }\n"
        "        let new_exp = now.saturating_add(ttl);\n"
        "        self.entries.insert(key, new_exp);\n"
        "        Ok(new_exp)",
        "lease v2 renew",
    )


def _build_lease_table(fixture_dir: pathlib.Path, out_dir: pathlib.Path) -> pathlib.Path:
    _copy_fixture(fixture_dir, out_dir)
    lib_rs = out_dir / "src" / "lib.rs"
    final_src = lib_rs.read_text(encoding="utf-8")
    v2_src = _lease_v2_src(final_src)
    v1_src = v2_src.replace(
        "        if ttl == 0 {\n            return Err(LeaseError::ZeroTtl);\n        }\n",
        "",
    )
    v1_src = _replace_once(
        v1_src,
        "\n    #[test]\n"
        "    fn rejects_zero_ttl() {\n"
        "        let mut tbl = LeaseTable::new(2);\n"
        "        assert_eq!(tbl.acquire(1, 10, 0), Err(LeaseError::ZeroTtl));\n"
        "        tbl.acquire(1, 10, 5).unwrap();\n"
        "        assert_eq!(tbl.renew(1, 11, 0), Err(LeaseError::ZeroTtl));\n"
        "    }\n",
        "\n",
        "lease v1 test",
    )

    git(out_dir, "init", "-b", "main")
    lib_rs.write_text(v1_src, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "feat(lease): add bounded lease table", 0)
    lib_rs.write_text(v2_src, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "fix(lease): reject zero ttl on acquire and renew", 1)
    lib_rs.write_text(final_src, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "refactor(lease): simplify renew lookup path", 2)
    return out_dir


def _build_rate_window(fixture_dir: pathlib.Path, out_dir: pathlib.Path) -> pathlib.Path:
    _copy_fixture(fixture_dir, out_dir)
    lib_rs = out_dir / "src" / "lib.rs"
    final_src = lib_rs.read_text(encoding="utf-8")

    v2_src = _replace_once(
        final_src,
        "            if now_ms.saturating_sub(oldest) > self.window_ms {",
        "            if now_ms.saturating_sub(oldest) >= self.window_ms {",
        "rate v2 eviction",
    )
    v1_src = _replace_once(
        v2_src,
        "        if self.last_ts.is_some_and(|prev| now_ms < prev) {\n"
        "            return Err(RateError::ClockSkew);\n"
        "        }\n",
        "",
        "rate v1 clock skew",
    )
    v1_src = _replace_once(
        v1_src,
        "\n    #[test]\n"
        "    fn rejects_backwards_clock() {\n"
        "        let mut rl = RateLimiter::new(2, 10).unwrap();\n"
        "        assert_eq!(rl.check_and_record(50), Ok(true));\n"
        "        assert_eq!(rl.check_and_record(49), Err(RateError::ClockSkew));\n"
        "        assert_eq!(rl.last_ts(), Some(50));\n"
        "    }\n",
        "\n",
        "rate v1 test",
    )

    git(out_dir, "init", "-b", "main")
    lib_rs.write_text(v1_src, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "feat(rate): add sliding window rate limiter", 0)
    lib_rs.write_text(v2_src, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "fix(rate): reject backwards clock timestamps with ClockSkew", 1)
    lib_rs.write_text(final_src, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "refactor(rate): adjust eviction loop condition", 2)
    return out_dir


def _build_drifted_case_a(fixture_dir: pathlib.Path, out_dir: pathlib.Path) -> pathlib.Path:
    _copy_fixture(fixture_dir, out_dir, extra_ignores=("formal",))
    lib_rs = out_dir / "src" / "lib.rs"
    final_src = lib_rs.read_text(encoding="utf-8")
    v1_src = _replace_once(
        final_src,
        "        if self.in_flight.len() > self.max_in_flight {",
        "        if self.in_flight.len() >= self.max_in_flight {",
        "job-queue v1 cap",
    )

    git(out_dir, "init", "-b", "main")
    lib_rs.write_text(v1_src, encoding="utf-8", newline="\n")
    commit1_sha = _commit_stage(out_dir, "feat(queue): add bounded job queue", 0)

    tla_src = (fixture_dir / "formal" / "JobQueue.tla").read_text(encoding="utf-8")
    tla_synced = _replace_once(tla_src, "__COMMIT1_SHA__", commit1_sha, "JobQueue.tla sha")
    (out_dir / "formal").mkdir(parents=True, exist_ok=True)
    (out_dir / "formal" / "JobQueue.tla").write_text(tla_synced, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "docs(formal): add JobQueue TLA+ model synced to commit 1", 1)

    lib_rs.write_text(final_src, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "refactor(queue): streamline start capacity check", 2)
    return out_dir


def _stale_case_b_v1_src(final_src: str) -> str:
    v1_src = _replace_once(
        final_src,
        "    /// Contract:\n"
        "    /// - `max_retries == 0` disables retries and starts the gate open immediately\n"
        "    ///   (`is_open() == true`, `max_retries() == 0`).\n"
        "    /// - `max_retries >= 1` starts closed (`is_open() == false`) with `failures() == 0`.\n"
        "    pub fn new(max_retries: u32) -> Self {\n"
        "        Self {\n"
        "            max_retries,\n"
        "            failures: 0,\n"
        "            open: max_retries == 0,\n"
        "        }\n"
        "    }",
        "    /// Contract:\n"
        "    /// - `max_retries == 0` is clamped to `1`.\n"
        "    /// - Starts closed (`is_open() == false`) with `failures() == 0`.\n"
        "    pub fn new(max_retries: u32) -> Self {\n"
        "        Self {\n"
        "            max_retries: max_retries.max(1),\n"
        "            failures: 0,\n"
        "            open: false,\n"
        "        }\n"
        "    }",
        "retry-gate v1 new",
    )
    v1_src = _replace_once(
        v1_src,
        "    pub fn record_success(&mut self) {\n"
        "        self.failures = 0;\n"
        "    }",
        "    pub fn record_success(&mut self) {\n"
        "        self.failures = 0;\n"
        "        self.open = false;\n"
        "    }",
        "retry-gate v1 record_success",
    )
    return _replace_once(
        v1_src,
        "\n    #[test]\n"
        "    fn zero_max_retries_opens_immediately() {\n"
        "        let gate = RetryGate::new(0);\n"
        "        assert_eq!(gate.max_retries(), 0);\n"
        "        assert!(gate.is_open());\n"
        "    }\n",
        "\n",
        "retry-gate v1 test",
    )


def _build_stale_case_b(fixture_dir: pathlib.Path, out_dir: pathlib.Path) -> pathlib.Path:
    _copy_fixture(fixture_dir, out_dir, extra_ignores=("formal",))
    lib_rs = out_dir / "src" / "lib.rs"
    final_src = lib_rs.read_text(encoding="utf-8")

    git(out_dir, "init", "-b", "main")
    lib_rs.write_text(_stale_case_b_v1_src(final_src), encoding="utf-8", newline="\n")
    commit1_sha = _commit_stage(
        out_dir, "feat(retry): add retry gate clamping zero max_retries to 1", 0
    )

    tla_src = (fixture_dir / "formal" / "RetryGate.tla").read_text(encoding="utf-8")
    tla_synced = _replace_once(tla_src, "__COMMIT1_SHA__", commit1_sha, "RetryGate.tla sha")
    (out_dir / "formal").mkdir(parents=True, exist_ok=True)
    (out_dir / "formal" / "RetryGate.tla").write_text(tla_synced, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "docs(formal): add RetryGate TLA+ model synced to commit 1", 1)

    lib_rs.write_text(final_src, encoding="utf-8", newline="\n")
    _commit_stage(out_dir, "feat(retry): allow max_retries == 0 to disable retries", 2)
    return out_dir


TASK_BUILDERS: dict[str, tuple[pathlib.Path, Callable[[pathlib.Path, pathlib.Path], pathlib.Path]]] = {
    "protocol-codec/frame-buffer-ws": (EVALS_ROOT / "frame-buffer-ws", build_seed_repo),
    "protocol-codec/tlv-framer": (
        EVALS_ROOT / "tasks" / "protocol-codec" / "tlv-framer" / "fixture",
        _build_tlv_framer,
    ),
    "state-machine/lease-table": (
        EVALS_ROOT / "tasks" / "state-machine" / "lease-table" / "fixture",
        _build_lease_table,
    ),
    "state-machine/rate-window": (
        EVALS_ROOT / "tasks" / "state-machine" / "rate-window" / "fixture",
        _build_rate_window,
    ),
    "formal-authority/drifted-case-a": (
        EVALS_ROOT / "tasks" / "formal-authority" / "drifted-case-a" / "fixture",
        _build_drifted_case_a,
    ),
    "formal-authority/stale-case-b": (
        EVALS_ROOT / "tasks" / "formal-authority" / "stale-case-b" / "fixture",
        _build_stale_case_b,
    ),
}


def build_task_seed_repo(task_id: str, out_dir: pathlib.Path) -> pathlib.Path:
    if task_id not in TASK_BUILDERS:
        valid = ", ".join(sorted(TASK_BUILDERS))
        raise ValueError(f"Unknown task_id {task_id!r}; expected one of: {valid}")
    fixture_dir, builder = TASK_BUILDERS[task_id]
    return builder(fixture_dir, out_dir.resolve())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Materialize a deterministic 3-commit Rust seed repository."
    )
    parser.add_argument(
        "--task",
        default=DEFAULT_TASK_ID,
        help=f"Task ID (<domain>/<slug>), default: {DEFAULT_TASK_ID}",
    )
    parser.add_argument(
        "--out",
        type=pathlib.Path,
        required=True,
        help="Destination directory for the materialized git repository.",
    )
    args = parser.parse_args(argv)
    repo = build_task_seed_repo(args.task, args.out)
    print(f"SEED_REPO_READY: {repo}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
