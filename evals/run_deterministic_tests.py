#!/usr/bin/env python3
"""Deterministic regression & Before/After test suite for SKILL-Verification-loop.

Covers P0 (byte budgets, code-span paths, sync parity, no __pycache__, exit code 3),
P1 (workspace_root support, process-group timeout cleanup, UNCOVERED test detection),
and P2 (verifier_baseline.py anti-weakening guard + dual-crate Rust seed workspace).
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time

sys.dont_write_bytecode = True

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


VERIFIER_RS = r'''//! Owns: `frame_buffer::ReorderBuffer`, `frame_buffer::encode_header`, `frame_buffer::decode_header`
//!
//! Adopted Laws:
//! - **L1**: `ReorderBuffer::push` accepts `seq` iff `next_seq <= seq < next_seq + capacity` and not duplicate.
//! - `L2`: `ReorderBuffer::drain_contiguous` drains all contiguous frames from `next_seq` in order.
//! - L3: `encode_header` / `decode_header` round-trips valid flags and rejects invalid flags or corrupted checksums.
//!
//! Developer Decisions:
//! - Adopted directly from rustdoc contracts.
//!
//! Limits:
//! - Bounded sequence offsets near `initial_seq`.

use frame_buffer::{decode_header, encode_header, CodecError, FrameHeader, ReorderBuffer, VALID_FLAGS_MASK};
use proptest::prelude::*;
use std::collections::BTreeMap;

mod model {
    use super::*;

    #[derive(Debug, Clone)]
    pub struct RefBuffer {
        pub cap: usize,
        pub next_seq: u32,
        pub slots: BTreeMap<u32, Vec<u8>>,
    }

    impl RefBuffer {
        pub fn new(cap: usize, initial_seq: u32) -> Self {
            Self {
                cap: cap.max(1),
                next_seq: initial_seq,
                slots: BTreeMap::new(),
            }
        }

        pub fn push(&mut self, seq: u32, payload: Vec<u8>) -> Result<(), CodecError> {
            if seq < self.next_seq {
                return Err(CodecError::OutOfOrder);
            }
            let offset = (seq - self.next_seq) as usize;
            if offset >= self.cap {
                return Err(CodecError::WindowFull);
            }
            if self.slots.contains_key(&seq) {
                return Err(CodecError::OutOfOrder);
            }
            self.slots.insert(seq, payload);
            Ok(())
        }

        pub fn drain_contiguous(&mut self) -> Vec<(u32, Vec<u8>)> {
            let mut out = Vec::new();
            while let Some(p) = self.slots.remove(&self.next_seq) {
                out.push((self.next_seq, p));
                self.next_seq = self.next_seq.saturating_add(1);
            }
            out
        }
    }
}

#[derive(Debug, Clone)]
enum Op {
    Push { rel: i16, payload: Vec<u8> },
    Drain,
}

fn op_strategy() -> impl Strategy<Value = Op> {
    prop_oneof![
        (-2i16..=8i16, prop::collection::vec(any::<u8>(), 0..8))
            .prop_map(|(rel, payload)| Op::Push { rel, payload }),
        Just(Op::Drain),
    ]
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(64))]

    #[test]
    fn prop_reorder_buffer_laws(
        cap in 0usize..=6,
        initial_seq in 10u32..1000,
        ops in prop::collection::vec(op_strategy(), 1..25),
    ) {
        let mut sut = ReorderBuffer::new(cap, initial_seq);
        let mut m = model::RefBuffer::new(cap, initial_seq);
        prop_assert_eq!(sut.capacity(), m.cap, "L1[cap_init]");
        for op in ops {
            match op {
                Op::Push { rel, payload } => {
                    let seq = if rel < 0 {
                        m.next_seq.saturating_sub((-rel) as u32)
                    } else {
                        m.next_seq.saturating_add(rel as u32)
                    };
                    let got = sut.push(seq, payload.clone());
                    let exp = m.push(seq, payload);
                    prop_assert_eq!(got, exp, "L1[push_result] seq={} next={} cap={}", seq, m.next_seq, m.cap);
                    prop_assert_eq!(sut.buffered_len(), m.slots.len(), "L1[buffered_len]");
                    prop_assert!(sut.buffered_len() <= sut.capacity(), "L1[cap_bound]");
                }
                Op::Drain => {
                    let got = sut.drain_contiguous();
                    let exp = m.drain_contiguous();
                    prop_assert_eq!(got, exp, "L2[drain_items]");
                    prop_assert_eq!(sut.next_seq(), m.next_seq, "L2[next_seq]");
                }
            }
        }
    }

    #[test]
    fn prop_header_roundtrip_laws(
        seq in any::<u32>(),
        payload_len in any::<u16>(),
        flags in any::<u8>(),
        corrupt_byte in 0usize..8,
        corrupt_mask in 1u8..=255,
    ) {
        let hdr = FrameHeader { seq, payload_len, flags };
        let valid = (flags & !VALID_FLAGS_MASK) == 0;
        let enc = encode_header(hdr);
        if !valid {
            prop_assert_eq!(enc, Err(CodecError::InvalidFlags(flags)), "L3[reject_invalid_flags]");
        } else {
            let wire = enc.expect("L3[encode_valid]");
            let dec = decode_header(&wire);
            prop_assert_eq!(dec, Ok(hdr), "L3[decode_roundtrip]");

            let mut bad = wire;
            bad[corrupt_byte] ^= corrupt_mask;
            prop_assert_eq!(decode_header(&bad), Err(CodecError::ChecksumMismatch), "L3[checksum_detect]");
        }
    }
}
'''


def run(cmd: list[str], cwd: pathlib.Path | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, check=False)


def assert_eq(actual, expected, msg: str) -> None:
    if actual != expected:
        raise AssertionError(f"{msg}: expected {expected!r}, got {actual!r}")


def test_p0_validator_and_budgets(scratch: pathlib.Path) -> None:
    # 1. Real repo must pass
    r = run([sys.executable, "-B", str(REPO_ROOT / "shared/scripts/validate_skill_pack.py"), str(REPO_ROOT)])
    assert_eq(r.returncode, 0, f"validate_skill_pack on repo failed: {r.stdout}\n{r.stderr}")

    # 2. Synthetic negative cases (oversized SKILL body, oversized single doc, broken code-span)
    tmp_skill = scratch / "neg-skill-test"
    if tmp_skill.exists():
        shutil.rmtree(tmp_skill)
    shutil.copytree(REPO_ROOT / "skills/verification-resolve", tmp_skill)

    # 2a. Broken code-span path must fail
    sk = tmp_skill / "SKILL.md"
    orig = sk.read_text(encoding="utf-8")
    sk.write_text(orig + "\nRun `./scripts/nonexistent_helper.py`.\n", encoding="utf-8")
    r_bad_code = run([sys.executable, "-B", str(REPO_ROOT / "shared/scripts/validate_skill_pack.py"), "--skip-sync", str(tmp_skill)])
    assert_eq(r_bad_code.returncode, 1, "broken code-span path should fail validator")
    assert "broken code-span skill path" in r_bad_code.stdout

    # 2b. Oversized SKILL body (> 24,000 B) must fail
    sk.write_text(orig + "\n" + ("x" * 25_000) + "\n", encoding="utf-8")
    r_big_skill = run([sys.executable, "-B", str(REPO_ROOT / "shared/scripts/validate_skill_pack.py"), "--skip-sync", str(tmp_skill)])
    assert_eq(r_big_skill.returncode, 1, "oversized SKILL body should fail validator")
    assert "exceeds 24000 bytes" in r_big_skill.stdout

    # 2c. Oversized single supporting doc (> 16,000 B) must fail
    sk.write_text(orig, encoding="utf-8")
    (tmp_skill / "docs/glossary.md").write_text("a" * 17_000, encoding="utf-8")
    r_big_doc = run([sys.executable, "-B", str(REPO_ROOT / "shared/scripts/validate_skill_pack.py"), "--skip-sync", str(tmp_skill)])
    assert_eq(r_big_doc.returncode, 1, "oversized single doc should fail validator")
    assert "exceeds single-doc budget 16000 bytes" in r_big_doc.stdout

    # 3. Exit code 3 when git is unavailable
    no_git_env = {k: v for k, v in os.environ.items() if k.upper() != "PATH"}
    no_git_env["PATH"] = ""
    r_nogit = run([sys.executable, "-B", str(REPO_ROOT / "shared/scripts/check_formal_freshness.py"), "--repo", str(REPO_ROOT)], env=no_git_env)
    assert_eq(r_nogit.returncode, 3, f"missing git should return exit 3, got {r_nogit.returncode}")
    print("[PASS] T1: P0 validator budgets, code-span checks, and exit code 3")


def test_p1_workspace_and_uncovered(scratch: pathlib.Path, baseline_runner: pathlib.Path | None) -> None:
    seed_repo = scratch / "det-seed-repo"
    r_seed = run([sys.executable, "-B", str(REPO_ROOT / "evals/build_seed_repo.py"), "--out", str(seed_repo)])
    assert_eq(r_seed.returncode, 0, f"build_seed_repo failed: {r_seed.stderr}")

    harness = scratch / "det-harness"
    if harness.exists():
        shutil.rmtree(harness)
    (harness / "tests").mkdir(parents=True)
    (harness / "Cargo.toml").write_text(
        f"""[package]
name = "eval-verify-harness"
version = "0.1.0"
edition = "2021"

[dependencies]
frame-buffer = {{ path = "{(seed_repo / 'crates/frame-buffer').as_posix()}" }}

[dev-dependencies]
proptest = "1"
""",
        encoding="utf-8",
    )
    verifier_file = harness / "tests/frame_buffer_verifier.rs"
    verifier_file.write_text(VERIFIER_RS, encoding="utf-8")

    # Ensure unchanged seed repo triggers RED on L1 (offset == cap bug)
    env = os.environ.copy()
    env["CARGO_TARGET_DIR"] = str(scratch / "det-target")
    r_red = run(
        ["cargo", "test", "--manifest-path", str(harness / "Cargo.toml"), "--test", "frame_buffer_verifier", "--", "--test-threads=1"],
        env=env,
    )
    assert r_red.returncode != 0 and "L1[push_result]" in (r_red.stdout + r_red.stderr), (
        "Expected RED failure on planted off-by-one bug V1"
    )

    base_cfg = {
        "harness_root": str(harness),
        "repo_crate": str(seed_repo / "crates/frame-buffer"),
        "copy_dir": "ws-copy",
        "cargo_toml": "Cargo.toml",
        "target_dir": str(scratch / "det-target"),
        "test_bin": "frame_buffer_verifier",
        "crate_unit_tests": ["happy_path_reorder", "rejects_seq_below_next"],
        "timeout_sec": 60,
        "baseline_timeout_sec": 120,
        "patches": [
            {
                "label": "FIX_V1_OFF_BY_ONE",
                "file": "src/lib.rs",
                "find": "        if offset > self.cap {",
                "replace": "        if offset >= self.cap {",
            }
        ],
        "mutants": [
            {
                "id": "M01_replay_v1_off_by_one",
                "file": "src/lib.rs",
                "find": "        if offset >= self.cap {",
                "replace": "        if offset > self.cap {",
                "intent": "accept offset == cap (V1)",
            },
            {
                "id": "M02_replay_hist_fix_seq_lt",
                "file": "src/lib.rs",
                "find": "        if seq < self.next_seq {\n            return Err(CodecError::OutOfOrder);\n        }\n        let offset = (seq - self.next_seq) as usize;",
                "replace": "        let offset = seq.wrapping_sub(self.next_seq) as usize;",
                "intent": "replay historical fix commit (wrapping_sub returns WindowFull instead of OutOfOrder)",
            },
        ],
    }

    # BEFORE check: old runner without workspace_root fails on dual-crate workspace
    if baseline_runner and baseline_runner.is_file():
        cfg_before = harness / "gap_before.json"
        cfg_before.write_text(json.dumps(base_cfg, indent=2), encoding="utf-8")
        r_before = run([sys.executable, "-B", str(baseline_runner), "--config", str(cfg_before)])
        assert r_before.returncode != 0, "Baseline runner without workspace_root should fail on dual-crate workspace"
        print("[PASS] T2a (Before): baseline run_rust_gap_check.py reproduces workspace copy failure")

    # AFTER check 1: with workspace_root, but missing codec-types mutant -> must catch UNCOVERED prop_header_roundtrip_laws!
    after_cfg = dict(base_cfg)
    after_cfg["workspace_root"] = str(seed_repo)
    cfg_uncovered = harness / "gap_uncovered.json"
    cfg_uncovered.write_text(json.dumps(after_cfg, indent=2), encoding="utf-8")
    r_uncov = run([sys.executable, "-B", str(REPO_ROOT / "shared/scripts/run_rust_gap_check.py"), "--config", str(cfg_uncovered)])
    assert_eq(r_uncov.returncode, 2, f"Expected exit 2 for UNCOVERED test, got {r_uncov.returncode}\n{r_uncov.stdout}")
    assert "[UNCOVERED] prop_header_roundtrip_laws" in r_uncov.stdout, f"Missing UNCOVERED tag:\n{r_uncov.stdout}"

    # AFTER check 2: add codec-types mutant across workspace -> 3/3 killed, 0 uncovered -> exit 0!
    after_cfg["mutants"] = list(after_cfg["mutants"]) + [
        {
            "id": "M03_codec_skip_flag_check",
            "file": "crates/codec-types/src/lib.rs",
            "find": "    if hdr.flags & !VALID_FLAGS_MASK != 0 {\n        return Err(CodecError::InvalidFlags(hdr.flags));\n    }",
            "replace": "    if false && hdr.flags & !VALID_FLAGS_MASK != 0 {\n        return Err(CodecError::InvalidFlags(hdr.flags));\n    }",
            "intent": "allow invalid flags in encode_header",
        }
    ]
    cfg_full = harness / "gap_full.json"
    json_out = harness / "gap_full_out.json"
    cfg_full.write_text(json.dumps(after_cfg, indent=2), encoding="utf-8")
    r_full = run([
        sys.executable, "-B", str(REPO_ROOT / "shared/scripts/run_rust_gap_check.py"),
        "--config", str(cfg_full),
        "--json-out", str(json_out),
    ])
    assert_eq(r_full.returncode, 0, f"Full workspace gap check failed:\n{r_full.stdout}\n{r_full.stderr}")
    summary = json.loads(json_out.read_text(encoding="utf-8"))
    assert_eq(summary["killed"], 3, "killed count")
    assert_eq(summary["uncovered_tests"], [], "uncovered tests")
    print("[PASS] T2b (After): workspace_root copy, 3/3 kills across 2 crates, and UNCOVERED detection")

    # Regression for double-replace bug when copy_dir shares workspace_root prefix (e.g. ws -> wsm)
    ws_dir = scratch / "ws"
    if ws_dir.exists():
        shutil.rmtree(ws_dir)
    shutil.copytree(seed_repo, ws_dir, ignore=shutil.ignore_patterns("target", ".git"))
    ws_harness = scratch / "ws-prefix-harness"
    if ws_harness.exists():
        shutil.rmtree(ws_harness)
    (ws_harness / "tests").mkdir(parents=True)
    (ws_harness / "Cargo.toml").write_text(
        f"""[package]
name = "ws-prefix-harness"
version = "0.1.0"
edition = "2021"

[dependencies]
frame-buffer = {{ path = "{(ws_dir / 'crates/frame-buffer').as_posix()}" }}
codec-types = {{ path = "{(ws_dir / 'crates/codec-types').as_posix()}" }}

[dev-dependencies]
proptest = "1"
""",
        encoding="utf-8",
    )
    (ws_harness / "tests/frame_buffer_verifier.rs").write_text(VERIFIER_RS, encoding="utf-8")
    ws_cfg = dict(after_cfg)
    ws_cfg["harness_root"] = str(ws_harness)
    ws_cfg["workspace_root"] = str(ws_dir)
    ws_cfg["repo_crate"] = str(ws_dir / "crates/frame-buffer")
    ws_cfg["copy_dir"] = str(scratch / "wsm")
    ws_cfg_path = ws_harness / "gap_ws_prefix.json"
    ws_cfg_path.write_text(json.dumps(ws_cfg, indent=2), encoding="utf-8")
    r_ws = run([
        sys.executable,
        "-B",
        str(REPO_ROOT / "shared/scripts/run_rust_gap_check.py"),
        "--config",
        str(ws_cfg_path),
    ])
    assert_eq(
        r_ws.returncode,
        0,
        f"Prefix-sharing copy_dir (ws -> wsm) failed:\n{r_ws.stdout}\n{r_ws.stderr}",
    )

    # Unit checks for path-boundary rewrite & alphanumeric law suffix checkpoint tags
    sys.path.insert(0, str(REPO_ROOT / "shared/scripts"))
    import run_rust_gap_check as runner  # type: ignore

    sample_toml = (
        f'a = {{ path = "{ws_dir.as_posix()}/crates/a" }}\n'
        f'sibling = {{ path = "{(scratch / "ws2").as_posix()}/crates/b" }}\n'
    )
    rewritten = runner.rewrite_manifest_paths(sample_toml, ws_dir, scratch / "wsm")
    assert f'{(scratch / "wsm").as_posix()}/crates/a' in rewritten, rewritten
    assert "wsmm" not in rewritten, f"double replace occurred: {rewritten}"
    assert f'{(scratch / "ws2").as_posix()}/crates/b' in rewritten, f"sibling path corrupted: {rewritten}"

    single_src = scratch / "crate"
    single_dst = scratch / "crate-copy"
    single_toml = f'dep = {{ path = "{single_src.as_posix()}" }}\n'
    single_out = runner.rewrite_manifest_paths(single_toml, single_src, single_dst)
    assert f'path = "{single_dst.as_posix()}"' in single_out, single_out
    assert "crate-copy-copy" not in single_out, single_out

    default_cp_re = re.compile(runner.DEFAULT_CHECKPOINT_REGEX)
    cat, detail, _ = runner.classify_outcome(
        101,
        "thread 'law_l5b' panicked at tests/r128_verifier.rs:42:\nL5b[tp_reverse] mismatch\nfailures:\n    law_l5b\n\ntest result: FAILED",
        False,
        default_cp_re,
        re.compile(r"at (tests/[^\s:]+\.rs:\d+)"),
    )
    assert_eq(cat, "assertion failure", f"Expected L5b checkpoint kill, got {cat}: {detail}")
    assert "L5b[tp_reverse]" in detail, detail
    print("[PASS] T2c: prefix-sharing copy_dir (ws -> wsm), sibling boundary, and L5b checkpoint tag")


def test_p1_timeout_process_group(scratch: pathlib.Path) -> None:
    sys.path.insert(0, str(REPO_ROOT / "shared/scripts"))
    import run_rust_gap_check as runner  # type: ignore

    t0 = time.monotonic()
    cmd = (
        [sys.executable, "-c", "import time; time.sleep(30)"]
        if os.name == "nt"
        else ["sh", "-c", "sleep 30 & wait"]
    )
    rc, _, timed_out = runner.run_cmd(cmd, scratch / "timeout-target", timeout_sec=1)
    elapsed = time.monotonic() - t0
    assert_eq(timed_out, True, "expected timeout")
    assert_eq(rc, -1, "expected rc=-1 on timeout")
    assert elapsed < 5.0, f"process group kill took too long ({elapsed:.2f}s)"
    print(f"[PASS] T3: process-group timeout cleanup completed in {elapsed:.2f}s")


def test_p2_verifier_baseline(scratch: pathlib.Path) -> None:
    vdir = scratch / "baseline-test"
    if vdir.exists():
        shutil.rmtree(vdir)
    vdir.mkdir(parents=True)
    vf = vdir / "frame_buffer_verifier.rs"
    rec = vdir / "baseline.json"
    vf.write_text(VERIFIER_RS, encoding="utf-8")
    script = str(REPO_ROOT / "shared/scripts/verifier_baseline.py")

    r_rec = run([sys.executable, "-B", script, "record", str(rec), str(vf)])
    assert_eq(r_rec.returncode, 0, f"record failed: {r_rec.stderr}")
    assert "RECORDED " in r_rec.stdout

    # Unchanged -> exit 0
    r_same = run([sys.executable, "-B", script, "compare", str(rec)])
    assert_eq(r_same.returncode, 0, f"unchanged compare failed: {r_same.stdout}")

    # Strengthening (raise cases 64 -> 128) -> exit 0
    vf.write_text(VERIFIER_RS.replace("with_cases(64)", "with_cases(128)"), encoding="utf-8")
    r_stronger = run([sys.executable, "-B", script, "compare", str(rec)])
    assert_eq(r_stronger.returncode, 0, f"strengthening should pass compare: {r_stronger.stdout}")

    # Weakening 1: lower cases 64 -> 16
    vf.write_text(VERIFIER_RS.replace("with_cases(64)", "with_cases(16)"), encoding="utf-8")
    r_low = run([sys.executable, "-B", script, "compare", str(rec)])
    assert_eq(r_low.returncode, 1, "lowered with_cases must fail compare")
    assert "WEAKENING lowered min_cases: 64 -> 16" in r_low.stdout

    # Weakening 2: add prop_assume!
    vf.write_text(VERIFIER_RS.replace("let mut sut =", "prop_assume!(cap > 0);\n        let mut sut ="), encoding="utf-8")
    r_assume = run([sys.executable, "-B", script, "compare", str(rec)])
    assert_eq(r_assume.returncode, 1, "added prop_assume! must fail compare")
    assert "WEAKENING increased prop_assume! count: 0 -> 1" in r_assume.stdout

    # Weakening 3: modify mod model
    vf.write_text(VERIFIER_RS.replace("if offset >= self.cap {", "if offset > self.cap {"), encoding="utf-8")
    r_mod = run([sys.executable, "-B", script, "compare", str(rec)])
    assert_eq(r_mod.returncode, 1, "modified mod model must fail compare")
    assert "MODEL_MODIFIED" in r_mod.stdout

    # Weakening 4: reduce assertion count
    no_assert = VERIFIER_RS.replace('prop_assert_eq!(dec, Ok(hdr), "L3[decode_roundtrip]");', "let _ = dec;")
    assert no_assert != VERIFIER_RS
    vf.write_text(no_assert, encoding="utf-8")
    r_assert = run([sys.executable, "-B", script, "compare", str(rec)])
    assert_eq(r_assert.returncode, 1, "removed assertion must fail compare")
    assert "WEAKENING reduced assertion count" in r_assert.stdout, r_assert.stdout

    # Weakening 5: add prop_filter domain narrowing
    with_filter = VERIFIER_RS.replace("cap in 0usize..=6", 'cap in (0usize..=6).prop_filter("nonzero", |&c| c > 0)')
    assert with_filter != VERIFIER_RS
    vf.write_text(with_filter, encoding="utf-8")
    r_filt = run([sys.executable, "-B", script, "compare", str(rec)])
    assert_eq(r_filt.returncode, 1, "added prop_filter must fail compare")
    assert "WEAKENING increased prop_filter count" in r_filt.stdout, r_filt.stdout

    # Body audit: changing predicate inside proptest fn without lowering assert_count flags REVIEW_NEEDED
    body_weak = VERIFIER_RS.replace(
        'prop_assert_eq!(got, exp, "L1[push_result] seq={} next={} cap={}", seq, m.next_seq, m.cap);',
        'prop_assert_eq!(got.is_ok(), exp.is_ok(), "L1[push_result] seq={} next={} cap={}", seq, m.next_seq, m.cap);',
    )
    assert body_weak != VERIFIER_RS
    vf.write_text(body_weak, encoding="utf-8")
    r_body = run([sys.executable, "-B", script, "compare", str(rec)])
    assert "REVIEW_NEEDED" in r_body.stdout and "BODY_MODIFIED prop_reorder_buffer_laws" in r_body.stdout, (
        f"Expected BODY_MODIFIED notice:\n{r_body.stdout}"
    )
    r_strict = run([sys.executable, "-B", script, "compare", "--strict-bodies", str(rec)])
    assert_eq(r_strict.returncode, 1, "--strict-bodies must fail on modified test body")

    # External model / support file tracking (both explicit support file and auto-discovered `mod model;`)
    ext_dir = vdir / "external-model"
    ext_dir.mkdir()
    ext_verifier = ext_dir / "ext_verifier.rs"
    ext_model = ext_dir / "model.rs"
    ext_support = ext_dir / "support_model.rs"
    ext_rec = ext_dir / "baseline.json"
    ext_model.write_text("pub fn expected(x: i32) -> i32 { x + 1 }\n", encoding="utf-8")
    ext_support.write_text("pub fn helper(x: i32) -> i32 { x * 2 }\n", encoding="utf-8")
    ext_verifier.write_text(
        "//! Adopted Laws:\n//! - L1: exact.\nmod model;\nproptest! {\n    #[test]\n    fn prop_l1(x in 0i32..10) { prop_assert_eq!(model::expected(x), x + 1); }\n}\n",
        encoding="utf-8",
    )
    r_ext_rec = run([sys.executable, "-B", script, "record", str(ext_rec), str(ext_verifier), str(ext_support)])
    assert_eq(r_ext_rec.returncode, 0, f"ext record failed: {r_ext_rec.stderr}")
    assert_eq(
        run([sys.executable, "-B", script, "compare", str(ext_rec)]).returncode,
        0,
        "unchanged external model baseline must pass",
    )

    # Mutate auto-discovered external `mod model;` file
    ext_model.write_text("pub fn expected(x: i32) -> i32 { x + 2 }\n", encoding="utf-8")
    r_ext_m = run([sys.executable, "-B", script, "compare", str(ext_rec)])
    assert_eq(r_ext_m.returncode, 1, "modified external mod model file must fail compare")
    assert "MODEL_MODIFIED" in r_ext_m.stdout, r_ext_m.stdout
    ext_model.write_text("pub fn expected(x: i32) -> i32 { x + 1 }\n", encoding="utf-8")

    # Mutate explicitly recorded external support file
    ext_support.write_text("pub fn helper(x: i32) -> i32 { x * 3 }\n", encoding="utf-8")
    r_ext_s = run([sys.executable, "-B", script, "compare", str(ext_rec)])
    assert_eq(r_ext_s.returncode, 1, "modified support model file must fail compare")
    assert "MODEL_MODIFIED" in r_ext_s.stdout, r_ext_s.stdout

    # Parent-relative #[path = "../parent_model.rs"] mod model; must not crash on relative_to
    sub_dir = ext_dir / "nested"
    sub_dir.mkdir()
    parent_model = ext_dir / "parent_model.rs"
    parent_model.write_text("pub fn f() -> i32 { 1 }\n", encoding="utf-8")
    nested_v = sub_dir / "nested_verifier.rs"
    nested_v.write_text(
        '#[path = "../parent_model.rs"]\nmod model;\nproptest! {\n    #[test]\n    fn prop_p(x in 0..2i32) { prop_assert_eq!(model::f() + x, 1 + x); }\n}\n',
        encoding="utf-8",
    )
    nested_rec = sub_dir / "baseline.json"
    assert_eq(
        run([sys.executable, "-B", script, "record", str(nested_rec), str(nested_v)]).returncode,
        0,
        "parent-relative #[path] record must succeed",
    )
    parent_model.write_text("pub fn f() -> i32 { 2 }\n", encoding="utf-8")
    r_parent = run([sys.executable, "-B", script, "compare", str(nested_rec)])
    assert_eq(r_parent.returncode, 1, "parent-relative #[path] model edit must fail compare")
    assert "MODEL_MODIFIED" in r_parent.stdout, r_parent.stdout

    print("[PASS] T4: verifier_baseline.py catches weakening, body edits & external model edits while allowing strengthening")


def test_no_pycache() -> None:
    caches = list((REPO_ROOT / "shared/scripts").glob("__pycache__"))
    assert_eq(caches, [], f"unexpected __pycache__ in shared/scripts: {caches}")
    print("[PASS] T5: zero __pycache__ pollution in shared/scripts")


def test_t6_foundation_and_corpus(scratch: pathlib.Path, target_dir: pathlib.Path) -> None:
    evals_dir = str(REPO_ROOT / "evals")
    if evals_dir not in sys.path:
        sys.path.insert(0, evals_dir)
    import test_evals_corpus  # type: ignore
    import test_evals_foundation  # type: ignore

    rc_f = test_evals_foundation.main(
        ["--scratch", str(scratch / "t6-foundation"), "--target-dir", str(target_dir)]
    )
    assert_eq(rc_f, 0, "T6 foundation suite failed")
    rc_c = test_evals_corpus.main(
        ["--scratch", str(scratch / "t6-corpus"), "--target-dir", str(target_dir)]
    )
    assert_eq(rc_c, 0, "T6 corpus suite failed")
    print("[PASS] T6: Evals v2 foundation (F1-F9) and 6-task corpus calibration (C1-C5)")


def test_t7_t8_adapter_suite(scratch: pathlib.Path, target_dir: pathlib.Path) -> None:
    evals_dir = str(REPO_ROOT / "evals")
    if evals_dir not in sys.path:
        sys.path.insert(0, evals_dir)
    import test_evals_adapter  # type: ignore

    test_evals_adapter.test_t7_adapter_boundaries(scratch)
    test_evals_adapter.test_t8_adapter_e2e_smoke(scratch, target_dir)


def _run_eval_script(
    script_name: str, scratch_sub: pathlib.Path, target_dir: pathlib.Path, label: str
) -> None:
    cmd = [
        sys.executable,
        "-B",
        str(REPO_ROOT / "evals" / script_name),
        "--scratch",
        str(scratch_sub),
        "--target-dir",
        str(target_dir),
    ]
    proc = subprocess.run(cmd, check=False)
    assert_eq(proc.returncode, 0, f"{label} ({script_name}) failed with rc={proc.returncode}")
    print(f"[PASS] {label}")


def _run_selected_suites(
    suite: str,
    scratch: pathlib.Path,
    target_dir: pathlib.Path,
    baseline_runner: pathlib.Path | None,
) -> None:
    if suite in ("explore", "all"):
        test_p0_validator_and_budgets(scratch)
        test_p1_workspace_and_uncovered(scratch, baseline_runner)
        test_p1_timeout_process_group(scratch)
        test_p2_verifier_baseline(scratch)
        test_no_pycache()
        test_t6_foundation_and_corpus(scratch, target_dir)
        test_t7_t8_adapter_suite(scratch, target_dir)
    if suite in ("resolve", "all"):
        _run_eval_script(
            "test_evals_resolve.py",
            scratch / "t9-resolve",
            target_dir,
            "T9: Evals v3 verification-resolve suite (R1-R5)",
        )
    if suite in ("review", "all"):
        _run_eval_script(
            "test_evals_review.py",
            scratch / "t10-review",
            target_dir,
            "T10: Evals v3 paired verification-review suite (V1-V4)",
        )
    if suite in ("loop", "all"):
        _run_eval_script(
            "test_evals_loop.py",
            scratch / "t11-loop",
            target_dir,
            "T11: Evals v3 verification-loop contracts, splits & multi-suite adapter (L1-L5)",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run deterministic tests for SKILL-Verification-loop.")
    parser.add_argument("--scratch", type=pathlib.Path, required=True, help="Writable scratch directory.")
    parser.add_argument(
        "--suite",
        choices=("explore", "resolve", "review", "loop", "all"),
        default="all",
        help="Deterministic test suite to run (default: all).",
    )
    parser.add_argument(
        "--baseline-runner",
        type=pathlib.Path,
        default=None,
        help="Optional path to baseline (pre-P1) run_rust_gap_check.py to verify Before failure.",
    )
    args = parser.parse_args(argv)
    scratch = args.scratch.resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    target_dir = scratch / "det-target"
    target_dir.mkdir(parents=True, exist_ok=True)

    _run_selected_suites(args.suite, scratch, target_dir, args.baseline_runner)
    print("\nALL DETERMINISTIC TESTS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
