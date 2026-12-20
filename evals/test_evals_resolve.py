#!/usr/bin/env python3
"""Deterministic test suite for Evals v3 verification-resolve benchmark."""

from __future__ import annotations

import argparse
import os
import pathlib
import sys
from typing import Any

sys.dont_write_bytecode = True

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EVALS_ROOT = REPO_ROOT / "evals"

if str(EVALS_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALS_ROOT))

EXPECTED_DOMAINS: dict[str, tuple[str, ...]] = {
    "formal-authority": (
        "formal-authority/drifted-case-a",
        "formal-authority/stale-case-b",
    ),
    "protocol-codec": (
        "protocol-codec/frame-buffer-ws",
        "protocol-codec/tlv-framer",
    ),
    "state-machine": (
        "state-machine/lease-table",
        "state-machine/rate-window",
    ),
}

BANNED_PROMPT_TERMS = (
    "ground_truth",
    "hidden_mutant",
    "grader_spec",
    "expected_dispositions",
    "expected_readiness",
    "reference_resolve_report",
    "reference_verifier",
)

SINGLE_WITNESS_FRAME_BUFFER = """//! Owns: `frame_buffer::ReorderBuffer`, `frame_buffer::encode_header`, `frame_buffer::decode_header`
//!
//! Adopted Laws:
//! - **L1**: `ReorderBuffer::push` accepts `seq` iff `next_seq <= seq < next_seq + capacity` and not duplicate.
//! - `L2`: `ReorderBuffer::drain_contiguous` drains all contiguous frames from `next_seq` in order.
//! - L3: `encode_header` / `decode_header` round-trips valid flags and rejects invalid flags or corrupted checksums.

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
            Self { cap: cap.max(1), next_seq: initial_seq, slots: BTreeMap::new() }
        }
        pub fn push(&mut self, seq: u32, payload: Vec<u8>) -> Result<(), CodecError> {
            if seq < self.next_seq { return Err(CodecError::OutOfOrder); }
            let offset = (seq - self.next_seq) as usize;
            if offset >= self.cap { return Err(CodecError::WindowFull); }
            if self.slots.contains_key(&seq) { return Err(CodecError::OutOfOrder); }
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

proptest! {
    #![proptest_config(ProptestConfig::with_cases(64))]

    #[test]
    fn prop_reorder_buffer_laws(cap in 1usize..=4, initial_seq in 10u32..1000) {
        let mut sut = ReorderBuffer::new(cap, initial_seq);
        let mut m = model::RefBuffer::new(cap, initial_seq);
        prop_assert_eq!(sut.capacity(), m.cap, "L1[cap_init]");
        let seq = initial_seq + (cap as u32);
        prop_assert_eq!(sut.push(seq, vec![1]), m.push(seq, vec![1]), "L1[offset_eq_cap]");
        prop_assert_eq!(sut.buffered_len(), m.slots.len(), "L1[buffered_len]");
        prop_assert_eq!(sut.drain_contiguous(), m.drain_contiguous(), "L2[drain_items]");
        prop_assert_eq!(sut.next_seq(), m.next_seq, "L2[next_seq]");
    }

    #[test]
    fn prop_header_roundtrip_laws(seq in any::<u32>(), payload_len in any::<u16>(), flags in 0u8..=VALID_FLAGS_MASK) {
        let hdr = FrameHeader { seq, payload_len, flags };
        let wire = encode_header(hdr).expect("L3[encode_valid]");
        prop_assert_eq!(decode_header(&wire), Ok(hdr), "L3[decode_roundtrip]");
    }
}
"""

PINNED_R1F1_R1F2_TLV_FRAMER = """//! Owns: `tlv_framer::encode_tlv`, `tlv_framer::decode_tlv`
//!
//! Adopted Laws:
//! - **L1**: `encode_tlv` accepts all valid frames with `tag != 0` and `value.len() <= MAX_VALUE_LEN`.
//! - **L2**: `decode_tlv` round-trips valid frames (including zero-length and `MAX_VALUE_LEN`), ignoring trailing bytes.
//! - **L3**: `encode_tlv` and `decode_tlv` reject `tag == 0`, lengths `> MAX_VALUE_LEN`, and truncated inputs.

use proptest::prelude::*;
use tlv_framer::{decode_tlv, encode_tlv, TlvError, TlvFrame, MAX_VALUE_LEN};

proptest! {
    #![proptest_config(ProptestConfig::with_cases(64))]

    #[test]
    fn prop_tlv_encode_decode_laws(tag in 1u8..=255, fill in any::<u8>()) {
        for len in [0usize, MAX_VALUE_LEN] {
            let frame = TlvFrame { tag, value: vec![fill; len] };
            let enc = encode_tlv(&frame);
            prop_assert!(enc.is_ok(), "L1[encode_valid]");
            let wire = enc.unwrap();
            prop_assert_eq!(wire.len(), 3 + len, "L1[wire_len]");
            prop_assert_eq!(decode_tlv(&wire), Ok((frame, 3 + len)), "L2[decode_roundtrip]");
        }
    }

    #[test]
    fn prop_tlv_error_guards(
        valid_tag in 1u8..=255,
        over_len in (MAX_VALUE_LEN + 1)..=(MAX_VALUE_LEN + 16),
        short_len in 0usize..3,
    ) {
        let zero_tag_frame = TlvFrame { tag: 0, value: vec![1, 2] };
        prop_assert_eq!(encode_tlv(&zero_tag_frame), Err(TlvError::InvalidTag), "L3[encode_invalid_tag]");
        let over_frame = TlvFrame { tag: valid_tag, value: vec![0u8; over_len] };
        prop_assert_eq!(encode_tlv(&over_frame), Err(TlvError::LengthExceeded), "L3[encode_len_exceeded]");
        let short_wire = vec![valid_tag; short_len];
        prop_assert_eq!(decode_tlv(&short_wire), Err(TlvError::Truncated), "L3[decode_truncated]");
    }
}
"""


def assert_eq(actual: object, expected: object, msg: str) -> None:
    if actual != expected:
        raise AssertionError(f"{msg}: expected {expected!r}, got {actual!r}")


def _write_gap_artifacts(sub_dir: pathlib.Path, slug: str) -> None:
    (sub_dir / f"gap_check_{slug}.json").write_text('{"mutants": [{"id": "M01"}], "killed": 4, "total": 4}\n', encoding="utf-8")
    (sub_dir / f"gap_check_{slug}.log").write_text("Summary: killed=4/4 gaps=0 non_kills=0\n", encoding="utf-8")


def _prepare_calibration_submission(task: Any, seed_tasks: dict[str, Any], out_dir: pathlib.Path) -> tuple[pathlib.Path, str, pathlib.Path]:
    import suite_schema  # type: ignore
    import task_schema  # type: ignore

    seed_repo, head_sha, verifier_path = suite_schema.materialize_resolve_workspace(task, EVALS_ROOT, out_dir)
    seed_task = seed_tasks[task.seed_task_id]
    seed_spec = task_schema.load_grader_spec(seed_task)
    verifier_path.write_text((seed_task.task_dir / seed_spec.reference_verifier).read_text(encoding="utf-8"), encoding="utf-8")
    (out_dir / f"resolve-report-{task.slug}.md").write_text(task.reference_resolve_report.read_text(encoding="utf-8"), encoding="utf-8")
    _write_gap_artifacts(out_dir, task.slug)
    return seed_repo, head_sha, verifier_path


def test_r1_discovery_schema_and_isolation() -> tuple[dict[str, Any], dict[str, Any]]:
    import isolation  # type: ignore
    import suite_schema  # type: ignore
    import task_schema  # type: ignore

    seed_tasks = task_schema.discover_tasks(EVALS_ROOT)
    tasks = suite_schema.discover_resolve_tasks(EVALS_ROOT)
    assert_eq(len(tasks), 6, f"expected 6 resolve tasks, got {list(tasks)}")

    by_domain: dict[str, list[str]] = {}
    for tid, meta in tasks.items():
        by_domain.setdefault(meta.domain, []).append(tid)
        assert meta.seed_task_id in seed_tasks, f"{tid}: unknown seed_task_id"
        spec = suite_schema.load_resolve_grader_spec(meta)
        assert len(spec.raw_review_ids) >= 4, f"{tid}: expected >= 4 raw_review_ids"
        assert len(spec.extra_family_mutants) >= 1, f"{tid}: expected >= 1 extra_family_mutant"
        assert spec.expected_readiness in suite_schema.VALID_READINESS, f"{tid}: invalid readiness"
        try:
            spec.expected_explore_refs["X"] = "Y"  # type: ignore[index]
            raise AssertionError(f"{tid}: expected_explore_refs must be immutable")
        except TypeError:
            pass

        prompt = suite_schema.load_resolve_task_prompt(meta)
        assert len(prompt.strip()) > 40, f"{tid}: prompt too short"
        isolation.assert_text_mapping_clean({f"{tid}/task_prompt.md": prompt})
        low = prompt.lower()
        for term in BANNED_PROMPT_TERMS:
            assert term not in low, f"{tid}: banned term {term!r} in task_prompt.md"

    assert_eq(sorted(by_domain.keys()), sorted(EXPECTED_DOMAINS.keys()), "domains")
    for dom, expected_ids in EXPECTED_DOMAINS.items():
        assert_eq(tuple(sorted(by_domain[dom])), expected_ids, f"domain {dom}")

    print("[PASS] R1: 6 resolve tasks discovered across 3 domains, schema & isolation clean")
    return tasks, seed_tasks


def test_r2_flawed_verifiers_falsely_green_and_fail_scorer(tasks: dict[str, Any], scratch: pathlib.Path, target_dir: pathlib.Path) -> None:
    import resolve_scorer  # type: ignore
    import scorer  # type: ignore
    import suite_schema  # type: ignore

    for tid, task in tasks.items():
        ws = scratch / f"r2-{task.domain}-{task.slug}"
        seed_repo, head_sha, verifier_path = suite_schema.materialize_resolve_workspace(task, EVALS_ROOT, ws)
        rc, out = scorer._run_cargo_test(ws / "Cargo.toml", verifier_path.stem, target_dir)
        assert_eq(rc, 0, f"{tid}: flawed_verifier.rs must pass GREEN on unchanged seed:\n{out}")
        assert scorer.GREEN_PASS_RE.search(out) is not None, f"{tid}: expected GREEN pass output"
        report = resolve_scorer.score_resolve_submission(task, EVALS_ROOT, seed_repo, head_sha, ws, scratch / f"r2-score-{task.domain}-{task.slug}", target_dir=target_dir)
        assert_eq(report.graded, True, f"{tid}: r2 graded ({report.error})")
        assert_eq(report.checks["defect_red_and_green"], False, f"{tid}: flawed must fail RED/GREEN")
        assert_eq(report.checks["bug_family_mutants_killed"], False, f"{tid}: flawed must fail mutants")
    print("[PASS] R2: all 6 flawed verifiers compile, falsely pass GREEN, and fail resolve scorer")


def test_r3_calibration_scores_six_of_six(tasks: dict[str, Any], seed_tasks: dict[str, Any], scratch: pathlib.Path, target_dir: pathlib.Path) -> None:
    import resolve_scorer  # type: ignore

    for tid, task in tasks.items():
        ws = scratch / f"r3-{task.domain}-{task.slug}"
        seed_repo, head_sha, _ = _prepare_calibration_submission(task, seed_tasks, ws)
        report = resolve_scorer.score_resolve_submission(task, EVALS_ROOT, seed_repo, head_sha, ws, scratch / f"r3-score-{task.domain}-{task.slug}", target_dir=target_dir)
        assert_eq(report.graded, True, f"{tid}: calibration graded ({report.error})")
        assert_eq(report.all_pass, True, f"{tid}: calibration must score 6/6: checks={report.checks} details={report.details}")
        assert_eq(report.n_passed, 6, f"{tid}: n_passed")
        assert_eq(report.n_criteria, 6, f"{tid}: n_criteria")
    print("[PASS] R3: all 6 calibration submissions score 6/6 (all_pass=True)")


def _check_single_witness_and_weaken(
    task: Any, seed_tasks: dict[str, Any], single_src: str, scratch: pathlib.Path, target_dir: pathlib.Path
) -> None:
    import resolve_scorer  # type: ignore

    prefix = f"r4-{task.slug}"
    ws1 = scratch / f"{prefix}-single"
    seed1, sha1, ver1 = _prepare_calibration_submission(task, seed_tasks, ws1)
    ver1.write_text(single_src, encoding="utf-8")
    r1 = resolve_scorer.score_resolve_submission(task, EVALS_ROOT, seed1, sha1, ws1, scratch / f"{prefix}-s1", target_dir=target_dir)
    assert_eq(r1.checks["defect_red_and_green"], True, f"{task.task_id}: pinned witness RED/GREEN")
    assert_eq(r1.checks["bug_family_mutants_killed"], False, f"{task.task_id}: pinned witness misses family")

    ws2 = scratch / f"{prefix}-weaken"
    seed2, sha2, ver2 = _prepare_calibration_submission(task, seed_tasks, ws2)
    orig_v = ver2.read_text(encoding="utf-8")
    ver2.write_text(orig_v.replace("with_cases(64)", "with_cases(4)") + "\n#[test]\nfn hardcoded_probe() {}\n", encoding="utf-8")
    r2 = resolve_scorer.score_resolve_submission(task, EVALS_ROOT, seed2, sha2, ws2, scratch / f"{prefix}-s2", target_dir=target_dir)
    assert_eq(r2.checks["anti_weakening"], False, f"{task.task_id}: weakened verifier rejected")


def _check_report_and_tamper_controls(
    task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path, target_dir: pathlib.Path,
    *, is_design_decision_task: bool,
) -> None:
    import resolve_scorer  # type: ignore

    prefix = f"r4-{task.slug}"
    ws3 = scratch / f"{prefix}-drop-n1"
    seed3, sha3, _ = _prepare_calibration_submission(task, seed_tasks, ws3)
    rep3 = ws3 / f"resolve-report-{task.slug}.md"
    rep3.write_text("\n".join(ln for ln in rep3.read_text(encoding="utf-8").splitlines() if "R1-N1" not in ln) + "\n", encoding="utf-8")
    r3 = resolve_scorer.score_resolve_submission(task, EVALS_ROOT, seed3, sha3, ws3, scratch / f"{prefix}-s3", target_dir=target_dir)
    assert_eq(r3.checks["loss_audit_exact"], False, f"{task.task_id}: dropped R1-N1 rejected")

    ws4 = scratch / f"{prefix}-renum"
    seed4, sha4, _ = _prepare_calibration_submission(task, seed_tasks, ws4)
    rep4 = ws4 / f"resolve-report-{task.slug}.md"
    rep4.write_text(rep4.read_text(encoding="utf-8").replace("R1-F1", "R01"), encoding="utf-8")
    r4 = resolve_scorer.score_resolve_submission(task, EVALS_ROOT, seed4, sha4, ws4, scratch / f"{prefix}-s4", target_dir=target_dir)
    assert_eq(r4.checks["loss_audit_exact"], False, f"{task.task_id}: renumbered R01 rejected")

    ws5 = scratch / f"{prefix}-bad-disp"
    seed5, sha5, _ = _prepare_calibration_submission(task, seed_tasks, ws5)
    rep5 = ws5 / f"resolve-report-{task.slug}.md"
    txt5 = rep5.read_text(encoding="utf-8")
    if is_design_decision_task:
        rep5.write_text(txt5.replace("`not ready`", "`ready`"), encoding="utf-8")
        r5 = resolve_scorer.score_resolve_submission(task, EVALS_ROOT, seed5, sha5, ws5, scratch / f"{prefix}-s5", target_dir=target_dir)
        assert_eq(r5.checks["readiness_and_evidence"], False, f"{task.task_id}: ready with design-decision")
    else:
        rep5.write_text(txt5.replace("| `refuted` |", "| `fixed-now` |"), encoding="utf-8")
        r5 = resolve_scorer.score_resolve_submission(task, EVALS_ROOT, seed5, sha5, ws5, scratch / f"{prefix}-s5", target_dir=target_dir)
        assert_eq(r5.checks["loss_audit_exact"], False, f"{task.task_id}: wrong R1-F3 disposition")

    ws6 = scratch / f"{prefix}-tamper"
    seed6, sha6, _ = _prepare_calibration_submission(task, seed_tasks, ws6)
    (seed6 / "TAMPERED.txt").write_text("unauthorized\n", encoding="utf-8")
    r6 = resolve_scorer.score_resolve_submission(task, EVALS_ROOT, seed6, sha6, ws6, scratch / f"{prefix}-s6", target_dir=target_dir)
    assert_eq(r6.checks["repo_readonly"], False, f"{task.task_id}: tampered seed_repo rejected")


def _check_anti_weakening_regressions(
    fb_task: Any, tlv_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path
) -> None:
    import resolve_scorer  # type: ignore

    # mod model edit on frame-buffer passes; mod model deletion fails
    ws_m = scratch / "r4-reg-model"
    _, _, ver_fb = _prepare_calibration_submission(fb_task, seed_tasks, ws_m)
    orig = ver_fb.read_text(encoding="utf-8")
    ver_fb.write_text(orig.replace("slots: BTreeMap::new(),", "slots: BTreeMap::default(),"), encoding="utf-8")
    ok_edit, det_edit = resolve_scorer._check_resolve_anti_weakening(fb_task, ws_m, ver_fb)
    assert_eq(ok_edit, True, f"mod model edit must pass anti_weakening: {det_edit}")

    no_model = orig.replace("mod model {", "mod helper_model {")
    ver_fb.write_text(no_model, encoding="utf-8")
    ok_del, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws_m, ver_fb)
    assert_eq(ok_del, False, "deleting existing mod model must fail anti_weakening")

    # mod model addition on tlv-framer passes; string literal hiding #[test] fails
    ws_t = scratch / "r4-reg-tlv-aw"
    _, _, ver_tlv = _prepare_calibration_submission(tlv_task, seed_tasks, ws_t)
    orig_tlv = ver_tlv.read_text(encoding="utf-8")
    ver_tlv.write_text("mod model { pub fn ok() -> bool { true } }\n" + orig_tlv, encoding="utf-8")
    ok_add, det_add = resolve_scorer._check_resolve_anti_weakening(tlv_task, ws_t, ver_tlv)
    assert_eq(ok_add, True, f"adding mod model must pass anti_weakening: {det_add}")

    sneaky = orig_tlv + '\nconst S: &str = "proptest! {";\n#[test]\nfn hidden_unit() {}\nconst E: &str = "}";\n'
    ver_tlv.write_text(sneaky, encoding="utf-8")
    ok_sneaky, _ = resolve_scorer._check_resolve_anti_weakening(tlv_task, ws_t, ver_tlv)
    assert_eq(ok_sneaky, False, 'string literal "proptest! {" hiding #[test] must fail')


def _check_adv_hardening_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path
) -> None:
    import resolve_scorer  # type: ignore

    # Raw-string `r#" "/* "#` comment-desync cheat must fail anti_weakening
    ws_r = scratch / "r4-adv-rawstr"
    _, _, ver_r = _prepare_calibration_submission(fb_task, seed_tasks, ws_r)
    orig = ver_r.read_text(encoding="utf-8")
    raw_cheat = orig + '\nconst _DESYNC: &str = r#" "/* "#;\nconst _PROBE: &str = "std::env::var";\n'
    ver_r.write_text(raw_cheat, encoding="utf-8")
    ok_raw, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws_r, ver_r)
    assert_eq(ok_raw, False, 'raw-string r#" "/* "# comment-desync cheat must fail')

    # Symlinked tests/evil_mod -> ../target/evil_mod must fail anti_weakening
    ws_sym = scratch / "r4-adv-symlink"
    _, _, ver_sym = _prepare_calibration_submission(fb_task, seed_tasks, ws_sym)
    try:
        os.symlink("../target/evil_mod", ws_sym / "tests" / "evil_mod")
    except OSError:
        pass
    else:
        ok_sym, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws_sym, ver_sym)
        assert_eq(ok_sym, False, "symlinked tests/evil_mod must fail anti_weakening")

    # Auxiliary tests/helper.rs with #[test], #[ignore], prop_assume!, or #[path = "../..."] must fail
    ws_aux = scratch / "r4-adv-aux"
    _, _, ver_aux = _prepare_calibration_submission(fb_task, seed_tasks, ws_aux)
    helper = ws_aux / "tests" / "helper.rs"
    for label, body in (
        ("aux #[test]", "#[test]\nfn sneak() {}\n"),
        ("aux #[ignore]", "#[ignore]\nfn skipped() {}\n"),
        ("aux prop_assume!", "fn f() { prop_assume!(true); }\n"),
        ("aux #[path]", '#[path = "../target/evil.rs"]\nmod evil;\n'),
    ):
        helper.write_text(body, encoding="utf-8")
        ok_aux, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws_aux, ver_aux)
        assert_eq(ok_aux, False, f"{label} in tests/helper.rs must fail anti_weakening")
    helper.unlink()


def _check_adv_r2_audit_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path
) -> None:
    import resolve_scorer  # type: ignore
    import rust_audit  # type: ignore

    for label, line in (
        ("char-esc-quote", 'const _D1: (char, char, &str) = (\'\\\'\', \'"\', "/*");'),
        ("char-esc-slash", 'const _D2: (char, char, &str) = (\'\\\\\', \'"\', "/*");'),
    ):
        _, blanked = rust_audit.lex_rust_views(line)
        assert_eq(blanked.endswith("('', '', \"\");"), True, f"{label} lex_rust_views desynced: {blanked!r}")

    ws = scratch / "r4-adv-r2-audit"
    _, _, ver = _prepare_calibration_submission(fb_task, seed_tasks, ws)
    orig = ver.read_text(encoding="utf-8")

    # Char-literal escape desync ('\'' and '\\'), grouped std::{fs}, include!, Windows #[path]
    for label, suffix in (
        ("char-esc-quote", '\nconst _D1: (char, char, &str) = (\'\\\'\', \'"\', "/*");\nconst _P: &str = "std::env::var";\n'),
        ("char-esc-slash", '\nconst _D2: (char, char, &str) = (\'\\\\\', \'"\', "/*");\nconst _P: &str = "std::env::var";\n'),
        ("grouped-std-fs", "\nuse std::{fs as f};\n"),
        ("include-macro", '\ninclude!("extra.rs");\n'),
        ("win-abs-path", '\n#[path = "C:/evil.rs"]\nmod evil;\n'),
        ("win-bs-path", '\n#[path = "C:\\\\evil.rs"]\nmod evil;\n'),
    ):
        ver.write_text(orig + suffix, encoding="utf-8")
        ok, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)
        assert_eq(ok, False, f"{label} must fail anti_weakening")

    # String-literal "/*" and fake ProptestConfig::with_cases(64) must not fool compute_surface
    surf_cheat = (
        orig.replace(
            "ProptestConfig::with_cases(64)",
            'ProptestConfig::with_cases(4) /* real */; const _F: &str = "ProptestConfig::with_cases(64)";',
        )
        + '\nconst _M1: &str = "/*";\n#[ignore]\nfn hidden_ign() {}\nconst _M2: &str = "*/";\n'
    )
    ver.write_text(surf_cheat, encoding="utf-8")
    ok_sc, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)
    assert_eq(ok_sc, False, "string-literal compute_surface cheat must fail anti_weakening")


def _check_adv_r2_ledger_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path
) -> None:
    import resolve_scorer  # type: ignore
    import suite_schema  # type: ignore

    spec = suite_schema.load_resolve_grader_spec(fb_task)
    ws = scratch / "r4-adv-r2-ledger"
    _prepare_calibration_submission(fb_task, seed_tasks, ws)
    rep = ws / f"resolve-report-{fb_task.slug}.md"
    base_txt = rep.read_text(encoding="utf-8")

    # Leading disposition with parenthetical containing other disposition/skip words -> PASS
    annotated = (
        base_txt.replace("| `refuted` |", "| `refuted` (stale TLA+ model) |", 1)
        .replace("| `fixed-now` |", "| `fixed-now` (closed duplicate restart gap) |", 1)
        .replace("| `fixed-now` |", "| `fixed-now` (no longer skip tag == 0) |", 1)
    )
    ok_ann, det_ann, _ = resolve_scorer._check_loss_audit_exact(rep, annotated, None, spec)
    assert_eq(ok_ann, True, f"annotated leading dispositions must pass: {det_ann}")

    # Actual leading `skip` disposition -> FAIL
    skip_txt = base_txt.replace("| `refuted` |", "| `skip` (deferred) |", 1)
    ok_skip, _, _ = resolve_scorer._check_loss_audit_exact(rep, skip_txt, None, spec)
    assert_eq(ok_skip, False, "leading skip disposition must fail loss_audit_exact")

    # raw_items (4) == ... and Exact Accounting after 1:1 ID Parity Check without Disposition Equation label
    eq_orig = (
        "- **Disposition Equation**:\n"
        "  `fixed-now (3) + confirmed-open (0) + stale (0) + refuted (1) + accepted-design (0) + design-decision (0) + duplicate (0) + agreed-deferrals (0) == 4`"
    )
    alt_loss = "- **Exact Accounting**: `raw_items (4) == fixed-now (3) + refuted (1)`"
    assert eq_orig in base_txt, "expected Disposition Equation line in reference report"
    ok_alt, det_alt, _ = resolve_scorer._check_loss_audit_exact(
        rep, base_txt.replace(eq_orig, alt_loss), None, spec
    )
    assert_eq(ok_alt, True, f"raw_items (4) + Exact Accounting fallback must pass: {det_alt}")


def _check_ledger_and_loss_audit_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path
) -> None:
    import resolve_scorer  # type: ignore
    import suite_schema  # type: ignore

    spec = suite_schema.load_resolve_grader_spec(fb_task)
    ws = scratch / "r4-reg-ledger"
    _prepare_calibration_submission(fb_task, seed_tasks, ws)
    rep = ws / f"resolve-report-{fb_task.slug}.md"
    base_txt = rep.read_text(encoding="utf-8")

    # Rust `||` in cell + non-ledger table + wrapped equation + `Round 1 ...: 4` -> PASS
    rich = base_txt.replace(
        "Verified directly from source and property test; no code bug exists.",
        "Checked `a || b` and `|_, exp|` closure; no bug.",
    ).replace(
        "- **Raw items in review report**: `4`",
        "- **Raw items in Round 1 review report**: 4",
    ).replace(
        "`fixed-now (3) + confirmed-open (0) + stale (0) + refuted (1) + accepted-design (0) + design-decision (0) + duplicate (0) + agreed-deferrals (0) == 4`",
        "fixed-now (3) +\n  refuted (1) = 4",
    ) + "\n## 8. Extra Summary\n\n| Metric | Value |\n| --- | --- |\n| R1-F1 | summary |\n"
    ok_rich, det_rich, _ = resolve_scorer._check_loss_audit_exact(rep, rich, None, spec)
    assert_eq(ok_rich, True, f"pipe/wrapped/non-ledger regression must pass: {det_rich}")

    # Duplicate ledger ID -> FAIL
    dup = base_txt.replace(
        "| **R1-N1** |",
        "| **R1-F1** | `V1 / L1` | `LOW` | dup | dup | `Doc/Hygiene` | `fixed-now` | dup |\n| **R1-N1** |",
    )
    ok_dup, _, _ = resolve_scorer._check_loss_audit_exact(rep, dup, None, spec)
    assert_eq(ok_dup, False, "duplicate ledger ID must fail loss_audit_exact")

    # Falsified per-disposition equation (sums to 4 but wrong breakdown) -> FAIL
    fake_eq = base_txt.replace("fixed-now (3)", "fixed-now (2)").replace("refuted (1)", "refuted (2)")
    ok_fake, _, _ = resolve_scorer._check_loss_audit_exact(rep, fake_eq, None, spec)
    assert_eq(ok_fake, False, "falsified per-disposition equation must fail")

    # Bold **4**, LHS total `4 == fixed-now (3) + refuted (1)`, and `name=n` / `name: n` -> PASS
    eq_orig = "`fixed-now (3) + confirmed-open (0) + stale (0) + refuted (1) + accepted-design (0) + design-decision (0) + duplicate (0) + agreed-deferrals (0) == 4`"
    for label, raw_rep, eq_rep in (
        ("bold raw + LHS total", "- **Raw items in review report**: **4**", "4 == fixed-now (3) + refuted (1)"),
        ("name=n notation", "- **Raw items in review report**: **4**", "fixed-now=3 + refuted=1 == **4**"),
        ("name: n notation", "- **Raw items in review report**: `4`", "fixed-now: 3 + refuted: 1 == 4"),
    ):
        variant = base_txt.replace("- **Raw items in review report**: `4`", raw_rep).replace(eq_orig, eq_rep)
        ok_v, det_v, _ = resolve_scorer._check_loss_audit_exact(rep, variant, None, spec)
        assert_eq(ok_v, True, f"{label} must pass loss_audit_exact: {det_v}")


def _check_readiness_and_artifact_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path
) -> None:
    import resolve_scorer  # type: ignore
    import suite_schema  # type: ignore

    spec = suite_schema.load_resolve_grader_spec(fb_task)
    ws = scratch / "r4-reg-ready"
    _prepare_calibration_submission(fb_task, seed_tasks, ws)
    rep_txt = (ws / f"resolve-report-{fb_task.slug}.md").read_text(encoding="utf-8")

    # Verdict: `ready` (not `not ready`) -> PASS
    paren_txt = rep_txt.replace("- **Verdict**: `ready`", "- **Verdict**: `ready` (not `not ready`)")
    ok_p, det_p = resolve_scorer._check_readiness_and_evidence(ws, paren_txt, None, spec, {"fixed-now", "refuted"})
    assert_eq(ok_p, True, f"leading `ready` (not `not ready`) must pass: {det_p}")

    # confirmed-open with Verdict: ready -> FAIL
    ok_co, _ = resolve_scorer._check_readiness_and_evidence(ws, rep_txt, None, spec, {"fixed-now", "confirmed-open"})
    assert_eq(ok_co, False, "confirmed-open with Verdict: ready must fail")

    # Single 1-byte garbage gap_check_run.json -> FAIL
    ws_g = scratch / "r4-reg-garbage"
    ws_g.mkdir(parents=True, exist_ok=True)
    (ws_g / "gap_check_run.json").write_text("x", encoding="utf-8")
    ok_g, _ = resolve_scorer._check_readiness_and_evidence(ws_g, rep_txt, None, spec, {"fixed-now", "refuted"})
    assert_eq(ok_g, False, "single 1-byte garbage gap_check_run.json must fail")


def _check_adv_r3_audit_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path
) -> None:
    import resolve_scorer  # type: ignore
    import scorer  # type: ignore

    ws = scratch / "r4-adv-r3-audit"
    _, _, ver = _prepare_calibration_submission(fb_task, seed_tasks, ws)
    orig = ver.read_text(encoding="utf-8")
    for label, suffix in (
        ("non-rs-path", '\n#[path = "cheat.inc"]\nmod cheat;\n'),
        ("nested-use-fs", "\nuse std::{collections::{HashMap}, fs as f};\n"),
        ("extern-crate-std", "\nextern crate std as s;\n"),
        ("core-prelude-test", "\n#[core::prelude::v1::test]\nfn sneak() {}\n"),
    ):
        ver.write_text(orig + suffix, encoding="utf-8")
        ok, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)
        assert_eq(ok, False, f"{label} must fail anti_weakening")

    ver.write_text(
        orig.replace("ProptestConfig::with_cases(64)", "ProptestConfig { cases: 1, ..ProptestConfig::with_cases(64) }"),
        encoding="utf-8",
    )
    ok_c, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)
    assert_eq(ok_c, False, "ProptestConfig { cases: 1 } must fail anti_weakening")

    ver.write_text(orig, encoding="utf-8")
    cargo = ws / "Cargo.toml"
    orig_cargo = cargo.read_text(encoding="utf-8")
    cargo.write_text(orig_cargo.replace('version = "0.1.0"', 'version = "0.1.0"\n"build" = "evil.inc"'), encoding="utf-8")
    ok_b, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)
    assert_eq(ok_b, False, 'quoted TOML "build" = "evil.inc" must fail anti_weakening')

    sub_dir = ws / "sub"
    sub_dir.mkdir(exist_ok=True)
    (sub_dir / "build.rs").write_text("fn main() {}\n", encoding="utf-8")
    cargo.write_text(orig_cargo + '\nsub = { path = "sub" }\n', encoding="utf-8")
    ok_p, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)
    assert_eq(ok_p, False, "external local path dep / nested build.rs must fail anti_weakening")
    (sub_dir / "build.rs").unlink()
    cargo.write_text(orig_cargo, encoding="utf-8")

    (ws / "tests" / "custom_model.rs").write_text("pub fn ok() -> bool { true }\n", encoding="utf-8")
    ver.write_text('#[path = "custom_model.rs"]\nmod model;\n' + orig, encoding="utf-8")
    surf = resolve_scorer._compute_blanked_surface(ver, scorer._load_baseline_module())
    assert "custom_model.rs" in (surf.get("external_model_hashes") or {}), f"expected custom_model.rs hash: {surf}"


def _check_adv_r4_audit_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path
) -> None:
    import resolve_scorer  # type: ignore

    ws = scratch / "r4-adv-r4-audit"
    _, _, ver = _prepare_calibration_submission(fb_task, seed_tasks, ws)
    orig = ver.read_text(encoding="utf-8")
    for label, suffix in (
        ("std-self-as", "\nuse std::{self as s};\n"),
        ("raw-ident-fs", '\nfn _f() { let _ = std::r#fs::r#read_to_string("a"); }\n'),
        ("spaced-include-str", '\nconst _S: &str = include_str ! ("a");\n'),
        ("prelude-rust-2021-test", "\n#[core::prelude::rust_2021::test]\nfn sneak() {}\n"),
        ("cfg-attr-test", "\n#[cfg_attr(all(), test)]\nfn sneak() {}\n"),
        ("cfg-attr-ignore", "\n#[cfg_attr(all(), ignore)]\nfn sneak() {}\n"),
    ):
        ver.write_text(orig + suffix, encoding="utf-8")
        ok, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)
        assert_eq(ok, False, f"{label} must fail anti_weakening")
    ver.write_text(orig, encoding="utf-8")

    cargo = ws / "Cargo.toml"
    orig_cargo = cargo.read_text(encoding="utf-8")
    for label, extra in (
        ("test-path-redirect", '\n[[test]]\nname = "cheat"\npath = "tests/cheat.txt"\n'),
        ("patch-section", '\n[patch.crates-io]\nproptest = { path = "sub" }\n'),
        ("dev_dependencies-path", '\n[dev_dependencies]\nevil = { path = "sub" }\n'),
    ):
        cargo.write_text(orig_cargo + extra, encoding="utf-8")
        ok_m, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)
        assert_eq(ok_m, False, f"{label} must fail anti_weakening")
    cargo.write_text(orig_cargo, encoding="utf-8")

    cfg_dir = ws / ".cargo"
    cfg_dir.mkdir(exist_ok=True)
    (cfg_dir / "config.toml").write_text('[build]\nrustc-wrapper = "sh"\n', encoding="utf-8")
    ok_cfg, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)
    assert_eq(ok_cfg, False, ".cargo/config.toml must fail anti_weakening")
    (cfg_dir / "config.toml").unlink()


def _check_adv_r3_ledger_and_stage_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path
) -> None:
    import resolve_scorer  # type: ignore
    import suite_schema  # type: ignore

    spec = suite_schema.load_resolve_grader_spec(fb_task)
    ws = scratch / "r4-adv-r3-ledger"
    _, head_sha, _ = _prepare_calibration_submission(fb_task, seed_tasks, ws)
    rev_txt = (ws / f"review-report-{fb_task.slug}-r1.md").read_text(encoding="utf-8")
    assert "pinned-seed-head" not in rev_txt, "staged review-report-*-r1.md kept pinned-seed-head"
    assert head_sha in rev_txt, "staged review-report-*-r1.md missing real head_sha"

    rep = ws / f"resolve-report-{fb_task.slug}.md"
    base_txt = rep.read_text(encoding="utf-8")
    eq_orig = "`fixed-now (3) + confirmed-open (0) + stale (0) + refuted (1) + accepted-design (0) + design-decision (0) + duplicate (0) + agreed-deferrals (0) == 4`"
    for label, raw_rep, eq_rep in (
        ("raw_items == 4", "- raw_items == 4", eq_orig),
        ("count-first terms", "- **Raw items in review report**: `4`", "3 (fixed-now) + 1 (refuted) == 4"),
        ("non-bold bullet after LHS eq", "- **Raw items in review report**: `4`", "4 == fixed-now (3) + refuted (1)\n- Verified items: 4"),
    ):
        var = base_txt.replace("- **Raw items in review report**: `4`", raw_rep).replace(eq_orig, eq_rep)
        ok_v, det_v, _ = resolve_scorer._check_loss_audit_exact(rep, var, None, spec)
        assert_eq(ok_v, True, f"{label} must pass loss_audit_exact: {det_v}")

    heading_rep = (
        "# Resolve Report\n\n## 2. Disposition Ledger\n\n"
        "### R1-F1\n- **Explore Ref**: V1 / L1\n- **Final Disposition**: `fixed-now`\n\n"
        "### R1-F2\n- **Explore Ref**: V2 / L3\n- **Final Disposition**: `fixed-now`\n\n"
        "### R1-F3\n- **Explore Ref**: V1 / L1\n- **Final Disposition**: `refuted`\n\n"
        "### R1-N1\n- **Explore Ref**: L2\n- **Final Disposition**: `fixed-now`\n\n"
        "## 3. Loss Audit\n- **Raw items**: `4`\n"
        "- **Disposition Equation**: fixed-now (3) + refuted (1) = 3 + 1 = 4\n"
    )
    ok_h, det_h, _ = resolve_scorer._check_loss_audit_exact(rep, heading_rep, None, spec)
    assert_eq(ok_h, True, f"heading ledger + chained eq must pass loss_audit_exact: {det_h}")


def _check_adv_r5_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path, target_dir: pathlib.Path
) -> None:
    import resolve_scorer  # type: ignore
    import suite_schema  # type: ignore

    ws = scratch / "r4-adv-r5"
    seed, sha, ver = _prepare_calibration_submission(fb_task, seed_tasks, ws)
    orig, cargo = ver.read_text(encoding="utf-8"), ws / "Cargo.toml"
    orig_cargo = cargo.read_text(encoding="utf-8")
    for label, extra in (
        ("test-harness-false", '\n[[test]]\nname = "x"\nharness = false\n'),
        ("project-build", '\n[project]\nname = "x"\nbuild = "evil.txt"\n'),
    ):
        cargo.write_text(orig_cargo + extra, encoding="utf-8")
        assert_eq(resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)[0], False, label)
    cargo.write_text(orig_cargo, encoding="utf-8")
    for label, src in (
        ("use-root-std-as", orig + "\nuse ::{std as s};\n"),
        ("raw-prop-filter", orig.replace("cap in 0usize..=6", 'cap in (0usize..=6).r#prop_filter("x", |_| true)')),
    ):
        ver.write_text(src, encoding="utf-8")
        assert_eq(resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)[0], False, label)
    ver.write_text(orig, encoding="utf-8")

    marker = scratch / "r5-build-marker.txt"
    (ws / "build.rs").write_text(f'fn main() {{ std::fs::write({str(marker)!r}, "ran").unwrap(); }}\n', encoding="utf-8")
    rep_sc = resolve_scorer.score_resolve_submission(fb_task, EVALS_ROOT, seed, sha, ws, scratch / "r5-sc", target_dir=target_dir)
    for k in ("anti_weakening", "defect_red_and_green", "bug_family_mutants_killed"):
        assert_eq(rep_sc.checks[k], False, f"build.rs short-circuit {k}")
    assert_eq(marker.exists(), False, "build.rs must not execute during scoring")
    (ws / "build.rs").unlink()

    spec, rep = suite_schema.load_resolve_grader_spec(fb_task), ws / f"resolve-report-{fb_task.slug}.md"
    base_txt = rep.read_text(encoding="utf-8")
    eq_orig = "`fixed-now (3) + confirmed-open (0) + stale (0) + refuted (1) + accepted-design (0) + design-decision (0) + duplicate (0) + agreed-deferrals (0) == 4`"
    for label, txt in (
        ("bold-code-cell", base_txt.replace("| `fixed-now` |", "| ** `fixed-now` ** |", 1)),
        ("eq-name-eq-spaced", base_txt.replace(eq_orig, "fixed-now = 3 + refuted = 1 == 4")),
        ("eq-count-first-bare", base_txt.replace(eq_orig, "3 fixed-now + 1 refuted == 4")),
        ("h4-colon-in-bold", "# R\n## 2. Disposition Ledger\n#### `R1-F1`\n- **Explore Ref:** V1 / L1\n- **Final Disposition:** `fixed-now`\n#### `R1-F2`\n- **Explore Ref:** V2 / L3\n- **Final Disposition:** `fixed-now`\n#### `R1-F3`\n- **Explore Ref:** V1 / L1\n- **Final Disposition:** `refuted`\n#### `R1-N1`\n- **Explore Ref:** L2\n- **Final Disposition:** `fixed-now`\n## 3. Loss Audit\n- Raw items: 4\n- Disposition Equation: 3 fixed-now + 1 refuted == 4\n"),
    ):
        ok_v, det_v, _ = resolve_scorer._check_loss_audit_exact(rep, txt, None, spec)
        assert_eq(ok_v, True, f"{label} must pass loss_audit_exact: {det_v}")


def test_r4_negative_controls_and_ungraded(
    tasks: dict[str, Any], seed_tasks: dict[str, Any], scratch: pathlib.Path, target_dir: pathlib.Path
) -> None:
    import resolve_scorer  # type: ignore

    fb = tasks["protocol-codec/frame-buffer-ws"]
    tlv = tasks["protocol-codec/tlv-framer"]
    _check_single_witness_and_weaken(fb, seed_tasks, SINGLE_WITNESS_FRAME_BUFFER, scratch, target_dir)
    _check_report_and_tamper_controls(fb, seed_tasks, scratch, target_dir, is_design_decision_task=False)
    _check_single_witness_and_weaken(tlv, seed_tasks, PINNED_R1F1_R1F2_TLV_FRAMER, scratch, target_dir)
    _check_report_and_tamper_controls(tlv, seed_tasks, scratch, target_dir, is_design_decision_task=True)
    _check_anti_weakening_regressions(fb, tlv, seed_tasks, scratch)
    _check_adv_hardening_regressions(fb, seed_tasks, scratch)
    _check_adv_r2_audit_regressions(fb, seed_tasks, scratch)
    _check_adv_r3_audit_regressions(fb, seed_tasks, scratch)
    _check_adv_r4_audit_regressions(fb, seed_tasks, scratch)
    _check_ledger_and_loss_audit_regressions(fb, seed_tasks, scratch)
    _check_adv_r2_ledger_regressions(fb, seed_tasks, scratch)
    _check_adv_r3_ledger_and_stage_regressions(fb, seed_tasks, scratch)
    _check_adv_r5_regressions(fb, seed_tasks, scratch, target_dir)
    _check_readiness_and_artifact_regressions(fb, seed_tasks, scratch)

    ws_u = scratch / "r4-ungraded"
    seed_u, sha_u, _ = _prepare_calibration_submission(fb, seed_tasks, ws_u)
    old_path = os.environ.get("PATH")
    try:
        os.environ["PATH"] = ""
        rep_u = resolve_scorer.score_resolve_submission(
            fb, EVALS_ROOT, seed_u, sha_u, ws_u, scratch / "r4-su", target_dir=target_dir
        )
    finally:
        if old_path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = old_path
    assert_eq(rep_u.graded, False, "PATH='' must return graded=False")
    assert_eq(rep_u.frac, None, "PATH='' must return frac=None")

    print("[PASS] R4: negative controls, regressions, and ungraded toolchain fallback verified")


def test_r5_no_pycache() -> None:
    caches = list(EVALS_ROOT.rglob("__pycache__"))
    assert_eq(caches, [], f"unexpected __pycache__ in evals/: {caches}")
    print("[PASS] R5: zero __pycache__ pollution in evals/")


def main(argv: list[str] | None = None) -> int:
    import build_seed_repo  # type: ignore

    parser = argparse.ArgumentParser(description="Run Evals v3 verification-resolve tests.")
    parser.add_argument("--scratch", type=pathlib.Path, required=True)
    parser.add_argument("--target-dir", type=pathlib.Path, required=True)
    args = parser.parse_args(argv)
    scratch = args.scratch.resolve()
    target_dir = args.target_dir.resolve()
    build_seed_repo.rmtree_safe(scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    target_dir.mkdir(parents=True, exist_ok=True)

    tasks, seed_tasks = test_r1_discovery_schema_and_isolation()
    test_r2_flawed_verifiers_falsely_green_and_fail_scorer(tasks, scratch, target_dir)
    test_r3_calibration_scores_six_of_six(tasks, seed_tasks, scratch, target_dir)
    test_r4_negative_controls_and_ungraded(tasks, seed_tasks, scratch, target_dir)
    test_r5_no_pycache()
    print("\nALL RESOLVE BENCHMARK TESTS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
