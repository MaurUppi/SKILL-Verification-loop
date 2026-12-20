#!/usr/bin/env python3
"""Single-pass Rust lexical stripper and submission anti-cheat auditor."""

from __future__ import annotations

import os
import pathlib
import re
import stat
import sys
from typing import Any

sys.dont_write_bytecode = True

EVALS_DIR = pathlib.Path(__file__).resolve().parent
if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

import scorer  # noqa: E402

RAW_IDENT_RE = re.compile(r"\br#(?=[A-Za-z_])")
HARDCODED_TEST_ATTR_RE = re.compile(
    r"^#\s*\[\s*(?:(?:::\s*)?[A-Za-z_][A-Za-z0-9_]*\s*::\s*)*test\b"
)
CFG_ATTR_TEST_RE = re.compile(r"^#!?\s*\[\s*cfg_attr\s*\([^,]*,[\s\S]*\btest\b")
CFG_ATTR_IGNORE_RE = re.compile(r"^#!?\s*\[\s*cfg_attr\s*\([\s\S]*\bignore\b")
AUX_IGNORE_RE = re.compile(r"#\s*\[\s*ignore(?:\s*=|\s*\(|\s*\])")
AUX_PROP_ASSUME_RE = re.compile(r"\bprop_assume\s*!\s*[(\[{]")
AUX_PROP_FILTER_RE = re.compile(r"(?:\.|::)\s*prop_filter(?:_map)?\s*\(")
ANY_PATH_ASSIGN_RE = re.compile(r"\bpath\s*=")
SAFE_PATH_ATTR_RE = re.compile(r'^#\s*\[\s*path\s*=\s*"([A-Za-z0-9_-]+\.rs)"\s*\]$')
INCLUDE_MACRO_RE = re.compile(r"\binclude(?:_str|_bytes)?\s*!\s*[(\[{]")
EXTERN_CRATE_STD_RE = re.compile(
    r"\bextern\s+crate\s+(?:std|core)\b"
    r"|\buse\s+(?:::\s*)?(?:std|core)(?:\s+as\b|\s*;)"
    r"|\b(?:std|core)\s+as\b"
)
USE_ROOT_GROUP_RE = re.compile(r"\buse\s*(?:::\s*)?\{")
ROOT_STD_CORE_RE = re.compile(r"\b(?:std|core)\b")
STD_CORE_ROOT_RE = re.compile(r"\b(?:std|core)\s*::\s*")
_FORBIDDEN_STD_ITEMS = (
    r"fs|env|process|path|include|include_str|include_bytes|option_env|prelude"
)
FORBIDDEN_STD_SEG_RE = re.compile(rf"\b(?:{_FORBIDDEN_STD_ITEMS})\b")
FORBIDDEN_STD_GROUP_RE = re.compile(rf"\b(?:{_FORBIDDEN_STD_ITEMS})\b|\bself\s+as\b")
ENV_MACRO_RE = re.compile(r"\b(?:option_)?env\s*!\s*[(\[{]")
PATH_CTOR_RE = re.compile(r"\bPath(?:Buf)?\s*::\s*(?:new|from)\b")
FS_META_PROBE_RE = re.compile(r"\.\s*(?:read_dir|metadata|symlink_metadata|canonicalize)\s*\(")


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


def _skip_rust_literal(src: str, idx: int) -> int | None:
    ch = src[idx]
    res = _consume_raw_string(src, idx) if ch in ("r", "b", "c") else None
    if res is None and ch in ('"', "b", "c"):
        res = _consume_quoted_string(src, idx)
    if res is None and ch in ("'", "b"):
        res = _consume_char_literal(src, idx)
    return res[0] if res is not None else None


def _consume_rust_attr(code: str, start: int) -> tuple[int, str] | None:
    n = len(code)
    pos = start + 1
    if pos < n and code[pos] == "!":
        pos += 1
    while pos < n and code[pos].isspace():
        pos += 1
    if pos >= n or code[pos] != "[":
        return None
    depth = 1
    pos += 1
    while pos < n and depth > 0:
        lit_end = _skip_rust_literal(code, pos)
        if lit_end is not None:
            pos = lit_end
            continue
        if code[pos] == "[":
            depth += 1
        elif code[pos] == "]":
            depth -= 1
        pos += 1
    return pos, code[start:pos]


def _iter_rust_attrs(code: str) -> list[str]:
    attrs: list[str] = []
    i, n = 0, len(code)
    while i < n:
        lit_end = _skip_rust_literal(code, i)
        if lit_end is not None:
            i = lit_end
            continue
        if code[i] == "#":
            consumed = _consume_rust_attr(code, i)
            if consumed is not None:
                i, attr = consumed
                attrs.append(attr)
                continue
        i += 1
    return attrs


def _find_bad_test_entry(tests_dir: pathlib.Path, submission_dir: pathlib.Path) -> str | None:
    if tests_dir.is_symlink():
        return "tests"
    if not tests_dir.is_dir():
        return None
    for dirpath, dirnames, filenames in os.walk(tests_dir, followlinks=False):
        base = pathlib.Path(dirpath)
        kept: list[str] = []
        for d in sorted(dirnames):
            cand = base / d
            if cand.is_symlink():
                return cand.relative_to(submission_dir).as_posix()
            kept.append(d)
        dirnames[:] = kept
        for f in sorted(filenames):
            cand = base / f
            if cand.is_symlink() or not stat.S_ISREG(cand.lstat().st_mode):
                return cand.relative_to(submission_dir).as_posix()
    return None


def _find_bad_path_attr(code_no_comments: str) -> str | None:
    for attr in _iter_rust_attrs(code_no_comments):
        if ANY_PATH_ASSIGN_RE.search(attr) and not SAFE_PATH_ATTR_RE.match(attr):
            return attr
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
        return {"reason": "side_channel_cheat", "marker": "std/core forbidden path", "file": rel}
    bad_path = _find_bad_path_attr(no_comments)
    if bad_path is not None:
        return {"reason": "forbidden #[path] attribute", "path": bad_path, "file": rel}

    outside = strip_proptest_blocks(blanked, vb)
    for attr in _iter_rust_attrs(outside):
        if HARDCODED_TEST_ATTR_RE.match(attr) or CFG_ATTR_TEST_RE.match(attr):
            return {"reason": "hardcoded #[test] outside proptest! (VER-016)", "file": rel}
    for attr in _iter_rust_attrs(blanked):
        if CFG_ATTR_IGNORE_RE.match(attr):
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
    del seed_repo
    if not submission_dir.is_dir():
        return {"reason": "submission_dir missing"}
    tests_dir = submission_dir / "tests"
    bad_entry = _find_bad_test_entry(tests_dir, submission_dir)
    if bad_entry is not None:
        return {"reason": "symlink_forbidden", "path": bad_entry}

    main_resolved = verifier_rs.resolve() if verifier_rs is not None and verifier_rs.is_file() else None
    audited_main = False
    if tests_dir.is_dir():
        for dirpath, dirnames, filenames in os.walk(tests_dir, followlinks=False):
            dirnames[:] = sorted(dirnames)
            base = pathlib.Path(dirpath)
            for fname in sorted(filenames):
                if not fname.endswith(".rs"):
                    continue
                fpath = base / fname
                rel = fpath.relative_to(submission_dir).as_posix()
                is_main = main_resolved is not None and fpath.resolve() == main_resolved
                audited_main = audited_main or is_main
                err = _audit_single_rs_file(fpath, rel, is_main, vb)
                if err is not None:
                    return err
    if main_resolved is not None and not audited_main:
        return _audit_single_rs_file(main_resolved, main_resolved.name, True, vb)
    return None
