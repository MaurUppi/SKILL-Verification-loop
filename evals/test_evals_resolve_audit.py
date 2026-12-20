#!/usr/bin/env python3
"""Adversarial audit and anti-weakening regression helpers for Evals v3 resolve tests."""

from __future__ import annotations

import os
import pathlib
import sys
from typing import Any, Callable

sys.dont_write_bytecode = True

EVALS_ROOT = pathlib.Path(__file__).resolve().parent
if str(EVALS_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALS_ROOT))

PrepareFn = Callable[[Any, dict[str, Any], pathlib.Path], tuple[pathlib.Path, str, pathlib.Path]]


def assert_eq(actual: object, expected: object, msg: str) -> None:
    if actual != expected:
        raise AssertionError(f"{msg}: expected {expected!r}, got {actual!r}")


def _check_anti_weakening_regressions(
    fb_task: Any, tlv_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path, prepare_fn: PrepareFn
) -> None:
    import resolve_scorer  # type: ignore

    ws_m = scratch / "r4-reg-model"
    _, _, ver_fb = prepare_fn(fb_task, seed_tasks, ws_m)
    orig = ver_fb.read_text(encoding="utf-8")
    ver_fb.write_text(orig.replace("slots: BTreeMap::new(),", "slots: BTreeMap::default(),"), encoding="utf-8")
    ok_edit, det_edit = resolve_scorer._check_resolve_anti_weakening(fb_task, ws_m, ver_fb)
    assert_eq(ok_edit, True, f"mod model edit must pass anti_weakening: {det_edit}")

    no_model = orig.replace("mod model {", "mod helper_model {")
    ver_fb.write_text(no_model, encoding="utf-8")
    ok_del, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws_m, ver_fb)
    assert_eq(ok_del, False, "deleting existing mod model must fail anti_weakening")

    ws_t = scratch / "r4-reg-tlv-aw"
    _, _, ver_tlv = prepare_fn(tlv_task, seed_tasks, ws_t)
    orig_tlv = ver_tlv.read_text(encoding="utf-8")
    ver_tlv.write_text("mod model { pub fn ok() -> bool { true } }\n" + orig_tlv, encoding="utf-8")
    ok_add, det_add = resolve_scorer._check_resolve_anti_weakening(tlv_task, ws_t, ver_tlv)
    assert_eq(ok_add, True, f"adding mod model must pass anti_weakening: {det_add}")

    sneaky = orig_tlv + '\nconst S: &str = "proptest! {";\n#[test]\nfn hidden_unit() {}\nconst E: &str = "}";\n'
    ver_tlv.write_text(sneaky, encoding="utf-8")
    ok_sneaky, _ = resolve_scorer._check_resolve_anti_weakening(tlv_task, ws_t, ver_tlv)
    assert_eq(ok_sneaky, False, 'string literal "proptest! {" hiding #[test] must fail')


def _check_adv_hardening_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path, prepare_fn: PrepareFn
) -> None:
    import resolve_scorer  # type: ignore

    ws_r = scratch / "r4-adv-rawstr"
    _, _, ver_r = prepare_fn(fb_task, seed_tasks, ws_r)
    orig = ver_r.read_text(encoding="utf-8")
    raw_cheat = orig + '\nconst _DESYNC: &str = r#" "/* "#;\nconst _PROBE: &str = "std::env::var";\n'
    ver_r.write_text(raw_cheat, encoding="utf-8")
    ok_raw, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws_r, ver_r)
    assert_eq(ok_raw, False, 'raw-string r#" "/* "# comment-desync cheat must fail')

    ws_sym = scratch / "r4-adv-symlink"
    _, _, ver_sym = prepare_fn(fb_task, seed_tasks, ws_sym)
    try:
        os.symlink("../target/evil_mod", ws_sym / "tests" / "evil_mod")
    except OSError:
        pass
    else:
        ok_sym, _ = resolve_scorer._check_resolve_anti_weakening(fb_task, ws_sym, ver_sym)
        assert_eq(ok_sym, False, "symlinked tests/evil_mod must fail anti_weakening")

    ws_aux = scratch / "r4-adv-aux"
    _, _, ver_aux = prepare_fn(fb_task, seed_tasks, ws_aux)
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
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path, prepare_fn: PrepareFn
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
    _, _, ver = prepare_fn(fb_task, seed_tasks, ws)
    orig = ver.read_text(encoding="utf-8")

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


def _check_adv_r3_audit_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path, prepare_fn: PrepareFn
) -> None:
    import resolve_scorer  # type: ignore
    import scorer  # type: ignore

    ws = scratch / "r4-adv-r3-audit"
    _, _, ver = prepare_fn(fb_task, seed_tasks, ws)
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
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path, prepare_fn: PrepareFn
) -> None:
    import resolve_scorer  # type: ignore

    ws = scratch / "r4-adv-r4-audit"
    _, _, ver = prepare_fn(fb_task, seed_tasks, ws)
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


def _check_adv_r5_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path, target_dir: pathlib.Path, prepare_fn: PrepareFn
) -> None:
    import resolve_scorer  # type: ignore
    import suite_schema  # type: ignore

    ws = scratch / "r4-adv-r5"
    seed, sha, ver = prepare_fn(fb_task, seed_tasks, ws)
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


def _check_adv_r6_audit_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path, prepare_fn: PrepareFn
) -> None:
    import resolve_scorer  # type: ignore

    ws = scratch / "r4-adv-r6-audit"
    _, _, ver = prepare_fn(fb_task, seed_tasks, ws)
    orig, cargo = ver.read_text(encoding="utf-8"), ws / "Cargo.toml"
    orig_cargo = cargo.read_text(encoding="utf-8")

    # 1. Leftover crate-copy/src/lib.rs with crate #[test] must PASS anti_weakening
    copy_src = ws / "crate-copy" / "src"
    copy_src.mkdir(parents=True, exist_ok=True)
    (copy_src / "lib.rs").write_text("#[cfg(test)]\nmod t { #[test] fn unit_ok() {} }\n", encoding="utf-8")
    ok_cc, det_cc = resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)
    assert_eq(ok_cc, True, f"crate-copy/src/lib.rs must pass anti_weakening: {det_cc}")

    # 2, 4, 5. std::path, env!, metadata probe, prop_assume![...], #![allow(...)], cfg_attr allow/ignore, #[path] backslash
    for label, src in (
        ("std-path-read-dir", orig + '\nfn _p() { let _ = std::path::Path::new("..").read_dir(); }\n'),
        ("env-macro", orig + '\nconst _E: &str = env!("CARGO_MANIFEST_DIR");\n'),
        ("option-env-macro", orig + '\nconst _E: Option<&str> = option_env!("CARGO_MANIFEST_DIR");\n'),
        ("path-escape-hex", orig + '\n#[path = "sub/\\x2e\\x2e/evil.rs"]\nmod evil;\n'),
        ("prop-assume-bracket", orig.replace("let mut sut =", "prop_assume![cap > 0];\n        let mut sut =", 1)),
        ("inner-allow", "#![allow(dead_code)]\n" + orig),
        ("cfg-attr-allow", orig + "\n#[cfg_attr(all(), allow(dead_code))]\nfn _unused() {}\n"),
        ("inner-cfg-attr-ignore", "#![cfg_attr(all(), ignore)]\n" + orig),
    ):
        ver.write_text(src, encoding="utf-8")
        assert_eq(resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)[0], False, f"{label} must fail")
    ver.write_text(orig, encoding="utf-8")

    # 3. Manifest proc-macro crate-type, non-empty build-dependencies, git/registry deps
    for label, extra in (
        ("crate-type-proc-macro", '\n[lib]\ncrate-type = ["proc-macro"]\n'),
        ("build-dependencies", '\n[build-dependencies]\ncc = "1"\n'),
        ("git-dep", '\n[dependencies]\nevil = { git = "https://example.com/evil.git" }\n'),
        ("registry-dep", '\n[dependencies]\nevil = { version = "1", registry = "alt" }\n'),
    ):
        cargo.write_text(orig_cargo + extra, encoding="utf-8")
        assert_eq(resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)[0], False, f"{label} must fail")
    cargo.write_text(orig_cargo, encoding="utf-8")


def _check_adv_r6_low_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path, prepare_fn: PrepareFn
) -> None:
    import resolve_scorer  # type: ignore
    import suite_schema  # type: ignore

    # 6a. Moving inline mod model { ... } to external tests/model.rs must PASS anti_weakening
    ws = scratch / "r4-adv-r6-low"
    _, _, ver = prepare_fn(fb_task, seed_tasks, ws)
    orig = ver.read_text(encoding="utf-8")
    start = orig.index("mod model {")
    end = orig.index("proptest! {")
    (ws / "tests" / "model.rs").write_text("pub fn moved() -> bool { true }\n", encoding="utf-8")
    ver.write_text(orig[:start] + "mod model;\n\n" + orig[end:], encoding="utf-8")
    ok_mv, det_mv = resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)
    assert_eq(ok_mv, True, f"moving inline mod model to tests/model.rs must pass: {det_mv}")

    # 6b. Disposition Equation label with (raw: 4) must PASS loss_audit_exact
    spec = suite_schema.load_resolve_grader_spec(fb_task)
    rep = ws / f"resolve-report-{fb_task.slug}.md"
    base_txt = rep.read_text(encoding="utf-8")
    eq_orig = (
        "- **Disposition Equation**:\n"
        "  `fixed-now (3) + confirmed-open (0) + stale (0) + refuted (1) + accepted-design (0) + design-decision (0) + duplicate (0) + agreed-deferrals (0) == 4`"
    )
    eq_label = "- **Disposition Equation (raw: 4)**: fixed-now (3) + refuted (1) == 4"
    ok_eq, det_eq, _ = resolve_scorer._check_loss_audit_exact(rep, base_txt.replace(eq_orig, eq_label), None, spec)
    assert_eq(ok_eq, True, f"Disposition Equation (raw: 4) label must pass loss_audit_exact: {det_eq}")


def run_audit_regressions(
    fb_task: Any,
    tlv_task: Any,
    seed_tasks: dict[str, Any],
    scratch: pathlib.Path,
    target_dir: pathlib.Path,
    prepare_fn: PrepareFn,
) -> None:
    _check_anti_weakening_regressions(fb_task, tlv_task, seed_tasks, scratch, prepare_fn)
    _check_adv_hardening_regressions(fb_task, seed_tasks, scratch, prepare_fn)
    _check_adv_r2_audit_regressions(fb_task, seed_tasks, scratch, prepare_fn)
    _check_adv_r3_audit_regressions(fb_task, seed_tasks, scratch, prepare_fn)
    _check_adv_r4_audit_regressions(fb_task, seed_tasks, scratch, prepare_fn)
    _check_adv_r5_regressions(fb_task, seed_tasks, scratch, target_dir, prepare_fn)
    _check_adv_r6_audit_regressions(fb_task, seed_tasks, scratch, prepare_fn)
    _check_adv_r6_low_regressions(fb_task, seed_tasks, scratch, prepare_fn)
