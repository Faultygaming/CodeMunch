"""GDScript (Godot 4).

`class_name X` is a one-line class symbol; the script's members stay at
the top level. Inner `class` blocks are containers. Signals are
declarations, `const` is a constant and `enum` an enum. Plain `var`
fields are not symbols. Annotations on the line above a `func` (such as
`@rpc`) belong to it. `##` comment lines directly above a definition
are its docstring. `preload("res://...")` and `load(...)` are imports.
"""
from __future__ import annotations

from codemunch import engine
from codemunch.engine import Language, Rule, Spec, text_of


def _class_name(node, source):
    return text_of(node.child_by_field_name("name")) or None


def _loads(root) -> list:
    out = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "call" and node.named_children \
                and text_of(node.named_children[0]) in ("preload", "load"):
            args = node.child_by_field_name("arguments")
            arg = args.named_children[0] if args is not None and args.named_children else None
            if arg is not None and arg.type == "string":
                out.append({"module": text_of(arg)[1:-1], "symbol": None,
                            "alias": None, "line": node.start_point.row + 1})
        stack.extend(reversed(node.named_children))
    return out


SPEC = Spec(
    symbols={
        "function_definition": Rule(kind="function"),
        "constructor_definition": Rule(kind="constructor",
                                       name=lambda n, s: "_init"),
        "class_definition": Rule(kind="class", container=True),
        "class_name_statement": Rule(kind="class", name=_class_name,
                                     body=None),
        "signal_statement": Rule(kind="declaration", body=None),
        "const_statement": Rule(kind="constant", body=None),
        "enum_definition": Rule(kind="enum"),
    },
    leading=frozenset({"annotation"}),
    comments=frozenset({"comment"}),
    doc_prefixes=("##",),
)


def extract(source: bytes, rel_path: str) -> dict:
    tree = engine.parse("gdscript", source)
    out = engine.extract("gdscript", SPEC, source, rel_path, tree)
    out["imports"] = _loads(tree.root_node)
    return out


LANGUAGE = Language(name="gdscript", extensions=(".gd",), grammar="gdscript",
                    extract=extract)
