"""Lua.

`function M.f()` and `function M:f()` get the path `M.f`; the colon
form is a method. `local function f` and `f = function () end` are
functions. UPPER_CASE assignments, `local` or global, are constants
unless the value is a table.
`require "x"` and `require("x")` anywhere in the file are imports.
`--` comment lines directly above a definition are its docstring.
"""
from __future__ import annotations
import re

from codemunch import engine
from codemunch.engine import Language, Rule, Spec, text_of

_UPPER = re.compile(r"_*[A-Z][A-Z0-9_]*")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NAME_TYPES = ("identifier", "dot_index_expression", "method_index_expression")


def _segments(name):
    if name is None or name.type not in _NAME_TYPES:
        return None
    parts = text_of(name).replace(":", ".").split(".")
    return parts if all(_IDENT.fullmatch(p) for p in parts) else None


def _function_name(node, source):
    return _segments(node.child_by_field_name("name"))


def _function_kind(node, parent_kind):
    name = node.child_by_field_name("name")
    if name is not None and name.type == "method_index_expression":
        return "method"
    return "function"


def _sole(node, field_name):
    """The only item in an assignment's variable list ("name") or value list ("value")."""
    list_type = "variable_list" if field_name == "name" else "expression_list"
    holder = next((c for c in node.named_children if c.type == list_type), None)
    items = holder.children_by_field_name(field_name) if holder is not None else []
    return items[0] if len(items) == 1 else None


def _assign_name(node, source):
    return _segments(_sole(node, "name"))


def _assign_kind(node, parent_kind):
    value = _sole(node, "value")
    if value is None:
        return None
    if value.type == "function_definition":
        return "function"
    if value.type == "table_constructor":
        return None  # module tables such as `local M = {}`
    name = _sole(node, "name")
    if name is not None and name.type == "identifier" \
            and _UPPER.fullmatch(text_of(name)):
        return "constant"
    return None


def _assign_body(node):
    value = _sole(node, "value")
    if value is not None and value.type == "function_definition":
        return value.child_by_field_name("body")
    return None


def _requires(root) -> list:
    out = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "function_call" \
                and text_of(node.child_by_field_name("name")) == "require":
            args = node.child_by_field_name("arguments")
            arg = args.named_children[0] if args is not None and args.named_children else None
            if arg is not None and arg.type == "string":
                content = next((c for c in arg.named_children
                                if c.type == "string_content"), None)
                out.append({"module": text_of(content), "symbol": None,
                            "alias": None, "line": node.start_point.row + 1})
        stack.extend(reversed(node.named_children))
    return out


SPEC = Spec(
    symbols={
        "function_declaration": Rule(kind=_function_kind, name=_function_name),
        "assignment_statement": Rule(kind=_assign_kind, name=_assign_name,
                                     body=_assign_body),
    },
    wrappers=frozenset({"variable_declaration"}),
    comments=frozenset({"comment"}),
    doc_prefixes=("---", "--"),
)


def extract(source: bytes, rel_path: str) -> dict:
    out = engine.extract("lua", SPEC, source, rel_path)
    root = engine.parser_for("lua").parse(source).root_node
    out["imports"] = _requires(root)
    for sym in out["symbols"]:
        doc = sym["docstring"]
        if doc and doc.startswith("[") and doc.rstrip().endswith("]]"):
            # `--[[ ... ]]` and `--[==[ ... ]==]` block comments.
            doc = re.sub(r"^\[=*\[", "", doc)
            doc = re.sub(r"\]=*\]\s*$", "", doc).strip()
            sym["docstring"] = doc or None
    return out


LANGUAGE = Language(name="lua", extensions=(".lua",),
                    shebangs=("lua", "luajit"), grammar="lua",
                    extract=extract)
