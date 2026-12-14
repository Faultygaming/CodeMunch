"""Shell (bash grammar for sh, bash and zsh).

Symbols: functions, and UPPER_CASE assignments outside functions as
constants (with `export`, `readonly` or `declare` in the range).
`source FILE` and `. FILE` are imports. `#` comment lines directly
above a definition are its docstring.
"""
from __future__ import annotations
import re

from codemunch.engine import Language, Rule, Spec, text_of

_UPPER = re.compile(r"_*[A-Z][A-Z0-9_]*")


def _upper_name(node, source):
    name = text_of(node.child_by_field_name("name"))
    return name if _UPPER.fullmatch(name) else None


def _source(node, source) -> list:
    cmd = text_of(node.child_by_field_name("name"))
    if cmd not in ("source", "."):
        return []
    arg = node.child_by_field_name("argument")
    if arg is None:
        return []
    target = text_of(arg)
    if arg.type in ("string", "raw_string") and len(target) >= 2:
        target = target[1:-1]
    return [{"module": target, "symbol": None, "alias": None,
             "line": node.start_point.row + 1}]


SPEC = Spec(
    symbols={
        "function_definition": Rule(kind="function"),
        "variable_assignment": Rule(kind="constant", name=_upper_name,
                                    body=None),
    },
    transparent={"if_statement": None, "elif_clause": None,
                 "else_clause": None},
    wrappers=frozenset({"declaration_command"}),
    comments=frozenset({"comment"}),
    doc_prefixes=("#",),
    imports={"command": _source},
)

LANGUAGE = Language(
    name="shell",
    extensions=(".sh", ".bash", ".zsh"),
    shebangs=("sh", "bash", "zsh", "dash", "ksh"),
    grammar="bash",
    spec=SPEC,
)
