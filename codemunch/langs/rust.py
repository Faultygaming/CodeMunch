"""Rust.

`impl Foo` is named `Foo`, so it shares the path of `struct Foo` and
gets ordinal 2. `impl Display for Foo` is named `Display for Foo`;
generics and module paths are dropped from both names.
"""
from __future__ import annotations

from codemunch.engine import Language, Rule, Spec, text_of


def _type_name(node) -> str:
    while node is not None and node.type in (
            "generic_type", "reference_type", "pointer_type"):
        node = node.child_by_field_name("type")
    if node is not None and node.type == "scoped_type_identifier":
        node = node.child_by_field_name("name")
    return " ".join(text_of(node).split())


def _impl_name(node, source):
    typ = _type_name(node.child_by_field_name("type"))
    trait = node.child_by_field_name("trait")
    if trait is not None:
        return f"{_type_name(trait)} for {typ}"
    return typ


def _braced_body(node):
    """Body of a struct with named fields; a tuple struct has none."""
    body = node.child_by_field_name("body")
    if body is not None and body.type == "field_declaration_list":
        return body
    return None


def _flat(node) -> str:
    return "".join(text_of(node).split())


def _use_tree(node, base: str, line: int, out: list) -> None:
    def join(a, b):
        return f"{a}::{b}" if a else b

    t = node.type
    if t == "scoped_identifier":
        path = node.child_by_field_name("path")
        out.append({"module": join(base, _flat(path)) if path else base,
                    "symbol": text_of(node.child_by_field_name("name")),
                    "alias": None, "line": line})
    elif t in ("identifier", "self", "crate", "super"):
        if base:
            out.append({"module": base, "symbol": text_of(node),
                        "alias": None, "line": line})
        else:
            out.append({"module": text_of(node), "symbol": None,
                        "alias": None, "line": line})
    elif t == "use_as_clause":
        start = len(out)
        _use_tree(node.child_by_field_name("path"), base, line, out)
        for imp in out[start:]:
            imp["alias"] = text_of(node.child_by_field_name("alias"))
    elif t == "use_wildcard":
        inner = node.named_children[0] if node.named_children else None
        out.append({"module": join(base, _flat(inner)) if inner else base,
                    "symbol": "*", "alias": None, "line": line})
    elif t == "scoped_use_list":
        path = node.child_by_field_name("path")
        sub = join(base, _flat(path)) if path is not None else base
        for c in node.child_by_field_name("list").named_children:
            _use_tree(c, sub, line, out)
    elif t == "use_list":
        for c in node.named_children:
            _use_tree(c, base, line, out)


def _use(node, source) -> list:
    out: list = []
    arg = node.child_by_field_name("argument")
    if arg is not None:
        _use_tree(arg, "", node.start_point.row + 1, out)
    return out


SPEC = Spec(
    symbols={
        "function_item": Rule(kind="function"),
        "function_signature_item": Rule(kind="function", body=None),
        "struct_item": Rule(kind="struct", body=_braced_body),
        "union_item": Rule(kind="struct"),
        "enum_item": Rule(kind="enum"),
        "trait_item": Rule(kind="trait", container=True),
        "impl_item": Rule(kind="impl", name=_impl_name, container=True),
        "mod_item": Rule(kind="module", container=True),
        "const_item": Rule(kind="constant", body=None),
        "static_item": Rule(kind="constant", body=None),
        "type_item": Rule(kind="type", body=None),
        "associated_type": Rule(kind="type", body=None),
        "macro_definition": Rule(kind="macro", body=None),
    },
    transparent={"foreign_mod_item": "body"},
    leading=frozenset({"attribute_item"}),
    comments=frozenset({"line_comment", "block_comment"}),
    doc_prefixes=("///", "//!", "/**", "/*!"),
    imports={"use_declaration": _use},
)

LANGUAGE = Language(name="rust", extensions=(".rs",), grammar="rust",
                    spec=SPEC)
