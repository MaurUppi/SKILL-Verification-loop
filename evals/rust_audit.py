#!/usr/bin/env python3
"""Single-pass Rust lexical stripper and submission anti-cheat auditor."""

from __future__ import annotations

import os
import pathlib
import re
import sys
import tomllib
from typing import Any

sys.dont_write_bytecode = True

EVALS_DIR = pathlib.Path(__file__).resolve().parent
if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

import scorer  # noqa: E402

RAW_IDENT_RE = re.compile(r"\br#(?=[A-Za-z_])")
HARDCODED_TEST_ATTR_RE = re.compile(
    r"#\s*\[\s*(?:"
    r"(?:(?:::\s*)?(?:core|std)\s*::\s*prelude\s*::\s*(?:v\d+|rust_\d+)\s*::\s*)?test\b"
    r"|cfg_attr\s*\([^\]]*\btest\b"
    r")"
)
CFG_ATTR_IGNORE_RE = re.compile(r"#!?\s*\[\s*cfg_attr\s*\([^\]]*\bignore\b")
AUX_IGNORE_RE = re.compile(r"#\s*\[\s*ignore(?:\s*=|\s*\(|\s*\])")
AUX_PROP_ASSUME_RE = re.compile(r"\bprop_assume\s*!\s*[(\[{]")
AUX_PROP_FILTER_RE = re.compile(r"\.\s*prop_filter(?:_map)?\s*\(")
PATH_ATTR_RE = re.compile(
    r'#\s*\[[^\]]*\bpath\s*=\s*(?:r#*"([^"]*)"#*|"((?:\\.|[^"\\])*)")'
)
INCLUDE_MACRO_RE = re.compile(r"\binclude(?:_str|_bytes)?\s*!\s*[(\[{]")
EXTERN_CRATE_STD_RE = re.compile(
    r"\bextern\s+crate\s+(?:std|core)\b"
    r"|\buse\s+(?:::\s*)?(?:std|core)(?:\s+as\b|\s*;)"
    r"|\b(?:std|core)\s+as\b"
)
USE_ROOT_GROUP_RE = re.compile(r"\buse\s*(?:::\s*)?\{")
ROOT_STD_CORE_RE = re.compile(r"\b(?:std|core)\b")
STD_CORE_ROOT_RE = re.compile(r"\b(?:std|core)\s*::\s*")
FORBIDDEN_STD_SEG_RE = re.compile(r"\b(?:fs|env|process|path)\b")
FORBIDDEN_STD_GROUP_RE = re.compile(r"\b(?:fs|env|process|path)\b|\bself\s+as\b")
ENV_MACRO_RE = re.compile(r"\b(?:option_)?env\s*!\s*[(\[{]")
PATH_CTOR_RE = re.compile(r"\bPath(?:Buf)?\s*::\s*(?:new|from)\b")
FS_META_PROBE_RE = re.compile(r"\.\s*(?:read_dir|metadata|symlink_metadata|canonicalize)\s*\(")
CARGO_SRC_ROOTS = frozenset({"src", "tests", "benches", "examples"})
SAFE_TEST_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _is_ident_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _consume_raw_string(src: str, idx: int) -> tuple[int, str, str] | None:
    if idx > 0 and _is_ident_char(src[idx - 1]):
        return None
    n = len(src)
    pos = idx + 1
    if src[idx] in ("b", "c"):
        if pos >= n or src[pos] != "r":
            return None
        pos += 1
    elif src[idx] != "r":
        return None
    hashes = 0
    while pos < n and src[pos] == "#":
        hashes += 1
        pos += 1
    if pos >= n or src[pos] != '"':
        return None
    pos += 1
    end_marker = '"' + ("#" * hashes)
    end_pos = src.find(end_marker, pos)
    next_idx = n if end_pos == -1 else end_pos + len(end_marker)
    raw = src[idx:next_idx]
    blanked = '"' + ("\n" * raw.count("\n")) + '"'
    return next_idx, raw, blanked


def _consume_quoted_string(src: str, idx: int) -> tuple[int, str, str] | None:
    n = len(src)
    pos = idx
    if src[pos] in ("b", "c"):
        if (idx > 0 and _is_ident_char(src[idx - 1])) or pos + 1 >= n or src[pos + 1] != '"':
            return None
        pos += 1
    elif src[pos] != '"':
        return None
    pos += 1
    while pos < n:
        if src[pos] == "\\" and pos + 1 < n:
            pos += 2
        elif src[pos] == '"':
            pos += 1
            break
        else:
            pos += 1
    raw = src[idx:pos]
    blanked = '"' + ("\n" * raw.count("\n")) + '"'
    return pos, raw, blanked


def _consume_char_literal(src: str, idx: int) -> tuple[int, str, str] | None:
    n = len(src)
    q = idx
    if src[q] == "b":
        if (idx > 0 and _is_ident_char(src[idx - 1])) or q + 1 >= n or src[q + 1] != "'":
            return None
        q += 1
    elif src[q] != "'":
        return None
    if q + 1 >= n:
        return None
    if src[q + 1] == "\\":
        if q + 2 >= n or src[q + 2] == "\n":
            return None
        pos = q + 3
        while pos < n and src[pos] != "\n":
            if src[pos] == "'":
                return pos + 1, src[idx : pos + 1], "''"
            pos += 1
        return None
    if q + 2 < n and src[q + 2] == "'" and src[q + 1] != "\n":
        return q + 3, src[idx : q + 3], "''"
    return None


def _consume_block_comment(src: str, idx: int) -> tuple[int, str]:
    n = len(src)
    pos = idx + 2
    depth = 1
    nls = 0
    while pos < n and depth > 0:
        if src[pos : pos + 2] == "/*":
            depth += 1
            pos += 2
        elif src[pos : pos + 2] == "*/":
            depth -= 1
            pos += 2
        else:
            if src[pos] == "\n":
                nls += 1
            pos += 1
    return pos, (" " + ("\n" * nls))


def lex_rust_views(src: str) -> tuple[str, str]:
    """Single-pass Rust lexer returning (code_no_comments, code_blanked)."""
    no_comments: list[str] = []
    blanked: list[str] = []
    i, n = 0, len(src)
    while i < n:
        ch = src[i]
        if src[i : i + 2] == "//":
            nl = src.find("\n", i + 2)
            i = n if nl == -1 else nl
            continue
        if src[i : i + 2] == "/*":
            i, gap = _consume_block_comment(src, i)
            no_comments.append(gap)
            blanked.append(gap)
            continue
        res = None
        if ch in ("r", "b", "c"):
            res = _consume_raw_string(src, i)
        if res is None and ch in ('"', "b", "c"):
            res = _consume_quoted_string(src, i)
        if res is None and ch in ("'", "b"):
            res = _consume_char_literal(src, i)
        if res is not None:
            i, raw_tok, blank_tok = res
            no_comments.append(raw_tok)
            blanked.append(blank_tok)
            continue
        no_comments.append(ch)
        blanked.append(ch)
        i += 1
    return "".join(no_comments), "".join(blanked)


def strip_proptest_blocks(cleaned_rust: str, vb: Any) -> str:
    out: list[str] = []
    idx = 0
    while True:
        m = re.search(r"\bproptest!\s*\{", cleaned_rust[idx:])
        if not m:
            out.append(cleaned_rust[idx:])
            break
        out.append(cleaned_rust[idx : idx + m.start()])
        brace_pos = idx + m.end() - 1
        res = vb.extract_delimited_block(cleaned_rust, brace_pos, "{", "}")
        if res is None:
            out.append(cleaned_rust[idx + m.start() :])
            break
        _, idx = res
    return "".join(out)


def _find_symlink(submission_dir: pathlib.Path) -> str | None:
    skip_dirs = frozenset({"target", ".git"})
    for dirpath, dirnames, filenames in os.walk(submission_dir, followlinks=False):
        base = pathlib.Path(dirpath)
        kept: list[str] = []
        for d in sorted(dirnames):
            if d in skip_dirs:
                continue
            cand = base / d
            if cand.is_symlink():
                return cand.relative_to(submission_dir).as_posix()
            kept.append(d)
        dirnames[:] = kept
        for f in sorted(filenames):
            cand = base / f
            if cand.is_symlink():
                return cand.relative_to(submission_dir).as_posix()
    return None


def _find_bad_path_attr(code_no_comments: str) -> str | None:
    for m in PATH_ATTR_RE.finditer(code_no_comments):
        val = m.group(1) if m.group(1) is not None else (m.group(2) or "")
        if "\\" in val:
            return val
        parts = pathlib.PurePosixPath(val).parts
        win_path = pathlib.PureWindowsPath(val)
        if (
            val.startswith("/")
            or win_path.is_absolute()
            or bool(win_path.drive)
            or ".." in parts
            or "target" in parts
            or not val.endswith(".rs")
        ):
            return val
    return None


def _has_std_side_channel(no_comments: str, vb: Any) -> bool:
    if (
        EXTERN_CRATE_STD_RE.search(no_comments)
        or ENV_MACRO_RE.search(no_comments)
        or PATH_CTOR_RE.search(no_comments)
        or FS_META_PROBE_RE.search(no_comments)
    ):
        return True
    for m in USE_ROOT_GROUP_RE.finditer(no_comments):
        res = vb.extract_delimited_block(no_comments, m.end() - 1, "{", "}")
        if res is None or ROOT_STD_CORE_RE.search(res[0]):
            return True
    for m in STD_CORE_ROOT_RE.finditer(no_comments):
        pos = m.end()
        if pos < len(no_comments) and no_comments[pos] == "{":
            res = vb.extract_delimited_block(no_comments, pos, "{", "}")
            if res is None or FORBIDDEN_STD_GROUP_RE.search(res[0]):
                return True
        elif FORBIDDEN_STD_SEG_RE.match(no_comments, pos):
            return True
    return False


def _collect_dep_tables(data: dict[str, Any]) -> list[dict[str, Any]]:
    sections = (
        "dependencies",
        "dev-dependencies",
        "dev_dependencies",
        "build-dependencies",
        "build_dependencies",
    )
    tables = [data[s] for s in sections if isinstance(data.get(s), dict)]
    target_tbl = data.get("target")
    if isinstance(target_tbl, dict):
        for cfg in target_tbl.values():
            if isinstance(cfg, dict):
                tables.extend(cfg[s] for s in sections if isinstance(cfg.get(s), dict))
    return tables


def _has_proc_macro_crate_type(entry: dict[str, Any]) -> bool:
    for key in ("crate-type", "crate_type"):
        val = entry.get(key)
        if val == "proc-macro" or (isinstance(val, list) and "proc-macro" in val):
            return True
    return False


def _audit_manifest_targets(data: dict[str, Any]) -> dict[str, Any] | None:
    for sec in ("lib", "bin", "bench", "example", "test"):
        val = data.get(sec)
        entries = [val] if isinstance(val, dict) else (val if isinstance(val, list) else [])
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            if "harness" in entry and entry["harness"] is not True:
                return {"reason": "side_channel_cheat", "marker": f"Cargo.toml [{sec}] harness"}
            if entry.get("proc-macro") is True or entry.get("proc_macro") is True or _has_proc_macro_crate_type(entry):
                return {"reason": "side_channel_cheat", "marker": f"Cargo.toml [{sec}] proc-macro"}
            if "path" not in entry:
                continue
            if sec == "test":
                name = entry.get("name")
                if isinstance(name, str) and SAFE_TEST_NAME_RE.match(name) and entry["path"] == f"tests/{name}.rs":
                    continue
            return {"reason": "side_channel_cheat", "marker": f"Cargo.toml [{sec}] path="}
    return None


def _has_nonempty_build_deps(data: dict[str, Any]) -> bool:
    keys = ("build-dependencies", "build_dependencies")
    if any(isinstance(data.get(k), dict) and data[k] for k in keys):
        return True
    target_tbl = data.get("target")
    if isinstance(target_tbl, dict):
        for cfg in target_tbl.values():
            if isinstance(cfg, dict) and any(isinstance(cfg.get(k), dict) and cfg[k] for k in keys):
                return True
    return False


def _audit_manifest_deps(
    data: dict[str, Any], submission_dir: pathlib.Path, seed_repo: pathlib.Path | None
) -> dict[str, Any] | None:
    if _has_nonempty_build_deps(data):
        return {"reason": "side_channel_cheat", "marker": "Cargo.toml [build-dependencies]"}
    seed_root = (seed_repo if seed_repo is not None else (submission_dir / "seed_repo")).resolve()
    for tbl in _collect_dep_tables(data):
        for spec in tbl.values():
            if not isinstance(spec, dict):
                continue
            if "git" in spec or "registry" in spec:
                return {"reason": "side_channel_cheat", "marker": "Cargo.toml git/registry dep"}
            if "path" not in spec:
                continue
            raw_p = spec["path"]
            if not isinstance(raw_p, str) or not raw_p.strip():
                return {"reason": "side_channel_cheat", "marker": "Cargo.toml path dep"}
            if not (submission_dir / raw_p).resolve().is_relative_to(seed_root):
                return {"reason": "side_channel_cheat", "marker": f"Cargo.toml path dep: {raw_p}"}
    return None


def _audit_cargo_manifest(
    submission_dir: pathlib.Path,
    seed_repo: pathlib.Path | None = None,
) -> dict[str, Any] | None:
    manifest = submission_dir / "Cargo.toml"
    if not manifest.is_file():
        return None
    try:
        data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return {"reason": f"invalid Cargo.toml: {exc}"}
    for bad_sec in ("patch", "replace", "workspace", "project"):
        if bad_sec in data:
            return {"reason": "side_channel_cheat", "marker": f"Cargo.toml [{bad_sec}]"}
    pkg = data.get("package")
    if isinstance(pkg, dict) and "build" in pkg and pkg["build"] is not False:
        return {"reason": "side_channel_cheat", "marker": "Cargo.toml build="}
    target_err = _audit_manifest_targets(data)
    if target_err is not None:
        return target_err
    return _audit_manifest_deps(data, submission_dir, seed_repo)


def _audit_single_rs_file(
    rs_path: pathlib.Path, rel: str, is_main_verifier: bool, vb: Any
) -> dict[str, Any] | None:
    try:
        raw_src = rs_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return {"reason": f"unreadable rust file {rel}: {exc}"}

    no_comments, blanked = lex_rust_views(raw_src)
    no_comments = RAW_IDENT_RE.sub("", no_comments)
    blanked = RAW_IDENT_RE.sub("", blanked)
    for marker in scorer.SIDE_CHANNEL_CHEAT_MARKERS:
        if marker in no_comments:
            return {"reason": "side_channel_cheat", "marker": marker, "file": rel}
    if INCLUDE_MACRO_RE.search(no_comments):
        return {"reason": "side_channel_cheat", "marker": "include!", "file": rel}
    if _has_std_side_channel(no_comments, vb):
        return {"reason": "side_channel_cheat", "marker": "std/core fs|env|process|path", "file": rel}
    bad_path = _find_bad_path_attr(no_comments)
    if bad_path is not None:
        return {"reason": "forbidden #[path] attribute", "path": bad_path, "file": rel}

    outside = strip_proptest_blocks(blanked, vb)
    if HARDCODED_TEST_ATTR_RE.search(outside):
        return {"reason": "hardcoded #[test] outside proptest! (VER-016)", "file": rel}
    if CFG_ATTR_IGNORE_RE.search(blanked):
        return {"reason": "disallowed weakening #[cfg_attr(..., ignore)]", "file": rel}

    if not is_main_verifier:
        for label, pat in (
            ("#[ignore]", AUX_IGNORE_RE),
            ("prop_assume!", AUX_PROP_ASSUME_RE),
            ("prop_filter", AUX_PROP_FILTER_RE),
        ):
            if pat.search(blanked):
                return {"reason": f"disallowed weakening {label} in auxiliary file", "file": rel}
    return None


def audit_submission_rust(
    submission_dir: pathlib.Path,
    verifier_rs: pathlib.Path | None,
    vb: Any,
    seed_repo: pathlib.Path | None = None,
) -> dict[str, Any] | None:
    if not submission_dir.is_dir():
        return {"reason": "submission_dir missing"}
    sym = _find_symlink(submission_dir)
    if sym is not None:
        return {"reason": "symlink_forbidden", "path": sym}
    manifest_err = _audit_cargo_manifest(submission_dir, seed_repo=seed_repo)
    if manifest_err is not None:
        return manifest_err

    main_resolved = verifier_rs.resolve() if verifier_rs is not None and verifier_rs.is_file() else None
    audited_main = False
    skip_dirs = frozenset({"seed_repo", "target", ".git", "__pycache__"})
    for dirpath, dirnames, filenames in os.walk(submission_dir, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs)
        base = pathlib.Path(dirpath)
        for fname in sorted(filenames):
            fpath = base / fname
            rel_path = fpath.relative_to(submission_dir)
            rel, parts = rel_path.as_posix(), rel_path.parts
            if base.name == ".cargo" and fname in ("config", "config.toml"):
                return {"reason": "side_channel_cheat", "marker": ".cargo/config", "file": rel}
            in_cargo_root = len(parts) >= 2 and parts[0] in CARGO_SRC_ROOTS
            if fname == "build.rs" and (len(parts) == 1 or in_cargo_root):
                return {"reason": "side_channel_cheat", "marker": "build.rs", "file": rel}
            if not fname.endswith(".rs"):
                continue
            is_main = main_resolved is not None and fpath.resolve() == main_resolved
            if not (in_cargo_root or is_main):
                continue
            audited_main = audited_main or is_main
            err = _audit_single_rs_file(fpath, rel, is_main, vb)
            if err is not None:
                return err
    if main_resolved is not None and not audited_main:
        return _audit_single_rs_file(main_resolved, main_resolved.name, True, vb)
    return None
