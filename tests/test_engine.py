"""The table-driven walker and the language registry."""
import pytest

from codemunch import engine
from codemunch.engine import Language, Rule, Spec
from codemunch.langs import (_Registry, detect, extract_file,
                             shebang_interpreter)

MINI = Spec(
    symbols={
        "function_item": Rule(kind="function"),
        "function_signature_item": Rule(kind="function", body=None),
        "impl_item": Rule(kind="impl", name="type", container=True),
        "const_item": Rule(kind="constant", body=None),
    },
    transparent={"foreign_mod_item": "body"},
    leading=frozenset({"attribute_item"}),
    comments=frozenset({"line_comment", "block_comment"}),
    doc_prefixes=("///",),
)

SRC = b"""\
// plain comment
fn top() {}

/// Doc one.
/// Doc two.
#[inline]
fn documented(a: i32,
              b: i32) -> i32 { a }

const K: u8 = 1; /// trailing, not a doc
fn after() {}

impl Thing {
    fn m(&self) {}
}

extern "C" { fn ext(); }
"""


def _mini():
    return engine.extract("rust", MINI, SRC, "x.rs")


def test_walker_paths_kinds_and_parents():
    syms = _mini()["symbols"]
    got = [(s["path"], s["kind"], s["parent"]) for s in syms]
    assert got == [("top", "function", None), ("documented", "function", None),
                   ("K", "constant", None), ("after", "function", None),
                   ("Thing", "impl", None), ("Thing.m", "method", 4),
                   ("ext", "function", None)]


def test_walker_leading_docs_and_attributes():
    by = {s["path"]: s for s in _mini()["symbols"]}
    doc = by["documented"]
    assert doc["docstring"] == "Doc one.\nDoc two."
    assert SRC[doc["start_byte"]:].startswith(b"/// Doc one.")
    assert SRC[doc["def_byte"]:].startswith(b"fn documented")
    assert doc["start_line"] == 4 and doc["end_line"] == 8
    assert doc["signature"] == "fn documented(a: i32, b: i32) -> i32"
    assert by["top"]["docstring"] is None
    assert by["after"]["docstring"] is None
    assert by["K"]["signature"] == "const K: u8 = 1;"


def test_shebang_interpreter():
    cases = {
        b"#!/bin/bash\n": "bash",
        b"#!/usr/bin/env python3\n": "python",
        b"#!/usr/bin/env -S python3 -I\n": "python",
        b"#! /usr/bin/python3.12\r\n": "python",
        b"#!/usr/bin/env -u HOME sh\n": "sh",
        b"#!/usr/bin/env FOO=1 zsh\n": "zsh",
        b"#!/usr/bin/env\n": None,
        b"echo hi\n": None,
    }
    for head, want in cases.items():
        assert shebang_interpreter(head) == want, head


def test_detect():
    assert detect("pkg/a.py").name == "python"
    assert detect("tools/run", b"#!/usr/bin/env -S python3 -I\n").name == "python"
    assert detect("notes.txt") is None
    assert detect("tools/run", b"no shebang\n") is None


def test_registry_rejects_double_claims():
    a = Language(name="a", extensions=(".x",), extract=lambda s, p: {})
    b = Language(name="b", extensions=(".x",), extract=lambda s, p: {})
    with pytest.raises(ValueError, match="claimed by a and b"):
        _Registry([a, b])
    with pytest.raises(ValueError, match="exactly one"):
        _Registry([Language(name="c")])


def test_extract_file_python_signatures():
    src = b"def f(a,\n      b):\n    pass\n\nLIMIT = 3  # cap\n"
    out = extract_file(detect("m.py"), src, "m.py")
    by = {s["path"]: s for s in out["symbols"]}
    assert by["f"]["signature"] == "def f(a, b):"
    assert by["LIMIT"]["signature"] == "LIMIT = 3"
    assert by["f"]["qualified"] == "m.f" and by["f"]["ordinal"] == 1
