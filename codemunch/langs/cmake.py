"""CMake: `function()` and `macro()` definitions.

`include(X)` is an import. `#` comment lines directly above a
definition are its docstring.
"""
from __future__ import annotations

from codemunch.engine import Language, Rule, Spec, text_of


def _command_name(node, source):
    head = node.named_children[0] if node.named_children else None
    if head is None:
        return None
    args = next((c for c in head.named_children if c.type == "argument_list"),
                None)
    if args is None or not args.named_children:
        return None
    name = text_of(args.named_children[0])
    return name if name and "." not in name and "$" not in name else None


def _body(node):
    return next((c for c in node.named_children if c.type == "body"), None)


def _include(node, source) -> list:
    if node.named_child_count < 2:
        return []
    cmd, args = node.named_children[0], node.named_children[1]
    if text_of(cmd).lower() != "include" or not args.named_children:
        return []
    target = text_of(args.named_children[0]).strip('"')
    return [{"module": target, "symbol": None, "alias": None,
             "line": node.start_point.row + 1}]


SPEC = Spec(
    symbols={
        "function_def": Rule(kind="function", name=_command_name, body=_body),
        "macro_def": Rule(kind="macro", name=_command_name, body=_body),
    },
    transparent={"if_condition": None, "body": None},
    comments=frozenset({"line_comment"}),
    doc_prefixes=("#",),
    imports={"normal_command": _include},
)

LANGUAGE = Language(
    name="cmake",
    extensions=(".cmake",),
    filenames=("CMakeLists.txt",),
    grammar="cmake",
    spec=SPEC,
)
