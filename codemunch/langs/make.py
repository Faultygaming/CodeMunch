"""Make: rule targets, and top-level variables as constants.

A rule with several targets is named by the first. Special targets
such as `.PHONY` and targets built from variables are skipped.
`include` and `-include` lines are imports.
"""
from __future__ import annotations

from codemunch import engine
from codemunch.engine import Language, Rule, Spec, text_of


def _target(node, source):
    targets = next((c for c in node.named_children if c.type == "targets"),
                   None)
    if targets is None or not targets.named_children:
        return None
    first = targets.named_children[0]
    name = text_of(first)
    if first.type != "word" or not name or name.startswith("."):
        return None
    return name


def _include(node, source) -> list:
    files = node.child_by_field_name("filenames")
    if files is None:
        return []
    return [{"module": text_of(w), "symbol": None, "alias": None,
             "line": node.start_point.row + 1}
            for w in files.named_children if w.type == "word"]


SPEC = Spec(
    symbols={
        "rule": Rule(kind="function", name=_target, body=None),
        "variable_assignment": Rule(kind="constant", body=None),
        "define_directive": Rule(kind="constant", body=None),
    },
    transparent={"conditional": None, "else_directive": None},
    wrappers=frozenset({"export_directive", "override_directive"}),
    comments=frozenset({"comment"}),
    doc_prefixes=("#",),
    imports={"include_directive": _include},
)

def _extract(source: bytes, rel_path: str) -> dict:
    """Run the walker, then drop the blank lines make nodes end with."""
    out = engine.extract("make", SPEC, source, rel_path)
    for sym in out["symbols"]:
        end = sym["def_byte"] + len(
            source[sym["def_byte"]:sym["end_byte"]].rstrip())
        sym["end_byte"] = end
        sym["end_line"] = source.count(b"\n", 0, end) + 1
    return out


LANGUAGE = Language(
    name="make",
    extensions=(".mk", ".mak"),
    filenames=("Makefile", "makefile", "GNUmakefile"),
    grammar="make",
    extract=_extract,
)
