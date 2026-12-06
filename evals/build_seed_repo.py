#!/usr/bin/env python3
"""Build a deterministic 3-commit git seed repository from evals/frame-buffer-ws/.

Commits created:
  1. feat(buffer): add codec-types and initial ReorderBuffer
  2. fix(buffer): reject sequence numbers below next_seq
  3. feat(buffer): enforce capacity upper bound on push

Commit 3 matches evals/frame-buffer-ws/ verbatim (including the off-by-one boundary defect
at `offset > self.cap`) while Commit 2 provides a real historical fix commit for `git log --grep=fix`.
"""

from __future__ import annotations

import argparse
import os
import pathlib
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True

FIXED_ENV = {
    "GIT_AUTHOR_NAME": "Eval Fixture",
    "GIT_AUTHOR_EMAIL": "eval@example.invalid",
    "GIT_COMMITTER_NAME": "Eval Fixture",
    "GIT_COMMITTER_EMAIL": "eval@example.invalid",
    "GIT_AUTHOR_DATE": "2026-01-10T10:00:00Z",
    "GIT_COMMITTER_DATE": "2026-01-10T10:00:00Z",
}


def git(repo: pathlib.Path, *args: str, date_offset_sec: int = 0) -> None:
    env = os.environ.copy()
    env.update(FIXED_ENV)
    if date_offset_sec:
        ts = f"2026-01-10T10:0{date_offset_sec}:00Z"
        env["GIT_AUTHOR_DATE"] = ts
        env["GIT_COMMITTER_DATE"] = ts
    subprocess.run(
        ["git", "-C", str(repo), *args],
        env=env,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )


def build_seed_repo(fixture_dir: pathlib.Path, out_dir: pathlib.Path) -> pathlib.Path:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    shutil.copytree(
        fixture_dir,
        out_dir,
        ignore=shutil.ignore_patterns("target", ".git", "Cargo.lock"),
    )

    fb_lib = out_dir / "crates" / "frame-buffer" / "src" / "lib.rs"
    final_src = fb_lib.read_text(encoding="utf-8")

    # Commit 1: before the seq < next_seq fix and before the upper-bound check
    v1_src = final_src.replace(
        "        if seq < self.next_seq {\n"
        "            return Err(CodecError::OutOfOrder);\n"
        "        }\n"
        "        let offset = (seq - self.next_seq) as usize;\n"
        "        if offset > self.cap {\n"
        "            return Err(CodecError::WindowFull);\n"
        "        }\n",
        "        let _offset = seq.wrapping_sub(self.next_seq) as usize;\n",
    ).replace(
        "    #[test]\n"
        "    fn rejects_seq_below_next() {\n"
        "        let mut buf = ReorderBuffer::new(4, 10);\n"
        "        assert_eq!(buf.push(9, vec![]), Err(CodecError::OutOfOrder));\n"
        "    }\n",
        "",
    )

    # Commit 2: historical fix commit for seq < next_seq
    v2_src = final_src.replace(
        "        let offset = (seq - self.next_seq) as usize;\n"
        "        if offset > self.cap {\n"
        "            return Err(CodecError::WindowFull);\n"
        "        }\n",
        "        let _offset = (seq - self.next_seq) as usize;\n",
    )

    git(out_dir, "init", "-b", "main")
    fb_lib.write_text(v1_src, encoding="utf-8")
    git(out_dir, "add", ".")
    git(out_dir, "commit", "-m", "feat(buffer): add codec-types and initial ReorderBuffer", date_offset_sec=0)

    fb_lib.write_text(v2_src, encoding="utf-8")
    git(out_dir, "add", ".")
    git(out_dir, "commit", "-m", "fix(buffer): reject sequence numbers below next_seq", date_offset_sec=1)

    fb_lib.write_text(final_src, encoding="utf-8")
    git(out_dir, "add", ".")
    git(out_dir, "commit", "-m", "feat(buffer): enforce capacity upper bound on push", date_offset_sec=2)

    return out_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Materialize the 3-commit Rust seed repository.")
    parser.add_argument(
        "--out",
        type=pathlib.Path,
        required=True,
        help="Destination directory for the materialized git repository.",
    )
    args = parser.parse_args(argv)
    fixture = pathlib.Path(__file__).resolve().parent / "frame-buffer-ws"
    repo = build_seed_repo(fixture, args.out.resolve())
    print(f"SEED_REPO_READY: {repo}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
