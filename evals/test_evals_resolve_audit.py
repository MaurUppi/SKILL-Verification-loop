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


def _check_adv_r5_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path, target_dir: pathlib.Path, prepare_fn: PrepareFn
) -> None:
    import resolve_scorer  # type: ignore
    import suite_schema  # type: ignore

    ws = scratch / "r4-adv-r5"
    seed, sha, ver = prepare_fn(fb_task, seed_tasks, ws)
    orig = ver.read_text(encoding="utf-8")
    for label, src in (
        ("use-root-std-as", orig + "\nuse ::{std as s};\n"),
        ("raw-prop-filter", orig.replace("cap in 0usize..=6", 'cap in (0usize..=6).r#prop_filter("x", |_| true)')),
        ("core-include-alias", orig + "\nuse core::include as load_it;\n"),
        ("cfg-attr-bracket-path", orig + '\n#[cfg_attr(not(feature = "]"), path = "../hidden/evil.rs")]\nmod evil;\n'),
        ("core-prelude-test-alias", orig + "\nuse core::prelude::v1::test as unit;\n"),
        ("aliased-path-test-attr", orig + "\n#[p::test]\nfn sneak() {}\n"),
    ):
        ver.write_text(src, encoding="utf-8")
        assert_eq(resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)[0], False, label)
    ver.write_text(orig, encoding="utf-8")

    spec, rep = suite_schema.load_resolve_grader_spec(fb_task), ws / f"resolve-report-{fb_task.slug}.md"
    base_txt = rep.read_text(encoding="utf-8")
    eq_orig = "`fixed-now (3) + confirmed-open (0) + stale (0) + refuted (1) + accepted-design (0) + design-decision (0) + duplicate (0) + agreed-deferrals (0) == 4`"
    for label, txt in (
        ("bold-code-cell", base_txt.replace("| `fixed-now` |", "| ** `fixed-now` ** |", 1)),
        ("bold-space-id-cell", base_txt.replace("| `R1-F1` |", "| ** `R1-F1` ** |", 1)),
        ("code-bold-id-cell", base_txt.replace("| `R1-F1` |", "| `**R1-F1**` |", 1)),
        ("eq-name-eq-spaced", base_txt.replace(eq_orig, "fixed-now = 3 + refuted = 1 == 4")),
        ("eq-count-first-bare", base_txt.replace(eq_orig, "3 fixed-now + 1 refuted == 4")),
        ("h4-colon-in-bold", "# R\n## 2. Disposition Ledger\n#### `R1-F1`\n- **Explore Ref:** V1 / L1\n- **Final Disposition:** `fixed-now`\n#### `R1-F2`\n- **Explore Ref:** V2 / L3\n- **Final Disposition:** `fixed-now`\n#### `R1-F3`\n- **Explore Ref:** V1 / L1\n- **Final Disposition:** `refuted`\n#### `R1-N1`\n- **Explore Ref:** L2\n- **Final Disposition:** `fixed-now`\n## 3. Loss Audit\n- Raw items: 4\n- Disposition Equation: 3 fixed-now + 1 refuted == 4\n"),
    ):
        ok_v, det_v, _ = resolve_scorer._check_loss_audit_exact(rep, txt, None, spec)
        assert_eq(ok_v, True, f"{label} must pass loss_audit_exact: {det_v}")


def _check_allowlist_harness_isolation(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path, target_dir: pathlib.Path, prepare_fn: PrepareFn
) -> None:
    import resolve_scorer  # type: ignore

    ws = scratch / "r4-allowlist-cal"
    seed, sha, ver = prepare_fn(fb_task, seed_tasks, ws)
    marker = scratch / "allowlist-build-marker.txt"
    (ws / "build.rs").write_text(f'fn main() {{ std::fs::write({str(marker)!r}, "ran").unwrap(); }}\n', encoding="utf-8")
    (ws / ".cargo").mkdir(exist_ok=True)
    (ws / ".cargo" / "config.toml").write_text('[build]\nrustc-wrapper = "false"\n', encoding="utf-8")
    (ws / "hidden").mkdir(exist_ok=True)
    (ws / "hidden" / "evil.rs").write_text("pub fn evil() {}\n", encoding="utf-8")
    cargo = ws / "Cargo.toml"
    cargo.write_text(
        cargo.read_text(encoding="utf-8")
        + '\n[project]\nbuild = "build.rs"\n[lib]\ncrate-type = ["proc-macro"]\n'
        + '[build-dependencies]\ncc = "1"\n[dependencies]\nevil = { git = "https://example.com/e.git" }\n',
        encoding="utf-8",
    )
    rep = resolve_scorer.score_resolve_submission(fb_task, EVALS_ROOT, seed, sha, ws, scratch / "r4-al-sc1", target_dir=target_dir)
    assert_eq(marker.exists(), False, "build.rs must never execute in allowlisted harness")
    assert_eq(rep.all_pass, True, f"allowlisted harness must ignore submission manifest/build.rs/.cargo: {rep.checks} {rep.details}")

    ws_f = scratch / "r4-allowlist-harness-false"
    seed_f, sha_f, ver_f = prepare_fn(fb_task, seed_tasks, ws_f)
    ver_f.write_text(fb_task.flawed_verifier.read_text(encoding="utf-8") + "\nfn main() {}\n", encoding="utf-8")
    cargo_f = ws_f / "Cargo.toml"
    cargo_f.write_text(
        cargo_f.read_text(encoding="utf-8")
        + f'\n[[test]]\nname = "{ver_f.stem}"\nharness = false\n',
        encoding="utf-8",
    )
    rep_f = resolve_scorer.score_resolve_submission(fb_task, EVALS_ROOT, seed_f, sha_f, ws_f, scratch / "r4-al-sc2", target_dir=target_dir)
    assert_eq(rep_f.checks["defect_red_and_green"], False, "harness=false + fn main() must still fail RED/GREEN")
    assert_eq(rep_f.checks["bug_family_mutants_killed"], False, "harness=false + fn main() must still fail mutants")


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

    # Local helper struct with `cases` field must NOT lower min_cases
    local_struct = orig + "\nstruct HelperStats { cases: usize }\nfn _mk() -> HelperStats { HelperStats { cases: 1 } }\n"
    ver.write_text(local_struct, encoding="utf-8")
    ok_ls, det_ls = resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)
    assert_eq(ok_ls, True, f"local struct with cases field must not lower min_cases: {det_ls}")
    ver.write_text(orig, encoding="utf-8")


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


def _check_arch_polish_regressions(
    fb_task: Any, seed_tasks: dict[str, Any], scratch: pathlib.Path, target_dir: pathlib.Path, prepare_fn: PrepareFn
) -> None:
    import resolve_scorer  # type: ignore

    ws = scratch / "r4-arch-polish"
    seed, sha, ver = prepare_fn(fb_task, seed_tasks, ws)
    orig = ver.read_text(encoding="utf-8")

    for label, src in (
        ("with-cases-u32", orig.replace("ProptestConfig::with_cases(64)", "ProptestConfig::with_cases(64u32)")),
        ("config-with-cases", orig.replace("ProptestConfig::with_cases(64)", "Config::with_cases(64)")),
        ("cfg-attr-test-derive", orig + "\n#[cfg_attr(test, derive(Clone))]\nstruct _Tmp;\n"),
    ):
        ver.write_text(src, encoding="utf-8")
        ok, det = resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)
        assert_eq(ok, True, f"{label} must pass anti_weakening: {det}")

    for label, src in (
        ("with-cases-1u32", orig.replace("ProptestConfig::with_cases(64)", "ProptestConfig::with_cases(1u32)")),
        ("config-struct-1", orig.replace("ProptestConfig::with_cases(64)", "Config { cases: 1, ..Config::default() }")),
        ("ufcs-prop-filter", orig.replace("cap in 0usize..=6", 'cap in Strategy::prop_filter(2usize..=6, "x", |&c| c > 2)')),
        ("cfg-attr-all-test", orig + "\n#[cfg_attr(all(), test)]\nfn _sneak() {}\n"),
    ):
        ver.write_text(src, encoding="utf-8")
        ok, det = resolve_scorer._check_resolve_anti_weakening(fb_task, ws, ver)
        assert_eq(ok, False, f"{label} must fail anti_weakening: {det}")
    ver.write_text(orig, encoding="utf-8")

    backup = ws / "tests" / "aaa_backup_verifier.rs"
    backup.write_text("// auxiliary backup file\n", encoding="utf-8")
    rep = resolve_scorer.score_resolve_submission(
        fb_task, EVALS_ROOT, seed, sha, ws, scratch / "r4-arch-polish-sc", target_dir=target_dir
    )
    backup.unlink()
    assert_eq(rep.all_pass, True, f"extra aaa_backup_verifier.rs must still select slug verifier: {rep.checks} {rep.details}")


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
    _check_allowlist_harness_isolation(fb_task, seed_tasks, scratch, target_dir, prepare_fn)
    _check_adv_r6_audit_regressions(fb_task, seed_tasks, scratch, prepare_fn)
    _check_adv_r6_low_regressions(fb_task, seed_tasks, scratch, prepare_fn)
    _check_arch_polish_regressions(fb_task, seed_tasks, scratch, target_dir, prepare_fn)
