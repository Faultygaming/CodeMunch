"""Java. The `package` declaration is the qualified-name prefix.

Annotations sit inside `modifiers`, so they are part of the definition.
Fields count as symbols only when `static final` (kind constant).
"""
from __future__ import annotations

from codemunch.engine import Language, Rule, Spec, text_of


def _first_declarator(node, source):
    decl = node.child_by_field_name("declarator")
    return text_of(decl.child_by_field_name("name")) if decl else None


def _static_final(node, source):
    mods = next((c for c in node.children if c.type == "modifiers"), None)
    words = {c.type for c in mods.children} if mods is not None else set()
    if {"static", "final"} <= words:
        return _first_declarator(node, source)
    return None


def _import(node, source) -> list:
    name = next((c for c in node.named_children
                 if c.type in ("scoped_identifier", "identifier")), None)
    if name is None:
        return []
    full = text_of(name)
    line = node.start_point.row + 1
    if any(c.type == "asterisk" for c in node.children):
        return [{"module": full, "symbol": "*", "alias": None, "line": line}]
    module, _, symbol = full.rpartition(".")
    if not module:
        return [{"module": full, "symbol": None, "alias": None, "line": line}]
    return [{"module": module, "symbol": symbol, "alias": None, "line": line}]


def _package(root, source, rel_path):
    for c in root.named_children:
        if c.type == "package_declaration":
            for k in c.named_children:
                if k.type in ("scoped_identifier", "identifier"):
                    return text_of(k)
    return None


SPEC = Spec(
    symbols={
        "class_declaration": Rule(kind="class", container=True),
        "interface_declaration": Rule(kind="interface", container=True),
        "annotation_type_declaration": Rule(kind="interface", container=True),
        "enum_declaration": Rule(kind="enum", container=True),
        "record_declaration": Rule(kind="record", container=True),
        "method_declaration": Rule(kind="method"),
        "constructor_declaration": Rule(kind="method"),
        "compact_constructor_declaration": Rule(kind="method"),
        "annotation_type_element_declaration": Rule(kind="method", body=None),
        "field_declaration": Rule(kind="constant", name=_static_final,
                                  body=None),
        "constant_declaration": Rule(kind="constant", name=_first_declarator,
                                     body=None),
    },
    transparent={"enum_body_declarations": None},
    comments=frozenset({"block_comment", "line_comment"}),
    doc_prefixes=("/**",),
    imports={"import_declaration": _import},
    prefix=_package,
)

LANGUAGE = Language(name="java", extensions=(".java",), grammar="java",
                    spec=SPEC)
