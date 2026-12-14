"""Kotlin. The `package` header is the qualified-name prefix.

The grammar has no field names, so names and bodies are found by child
type. `interface` and `enum class` are told apart by their keyword. An
unnamed companion object is `Companion`, as in Kotlin itself. Extension
functions are named without the receiver. Properties count only with
`const`. Annotations sit inside `modifiers`, so they are part of the
definition.

The grammar puts a comment that follows the imports inside the last
`import_header`; `extract` moves a KDoc found there to the definition
below it.
"""
from __future__ import annotations

from codemunch import engine
from codemunch.engine import Language, Rule, Spec, text_of


def _child(node, *types):
    return next((c for c in node.children if c.type in types), None)


def _type_name(node, source):
    return text_of(_child(node, "type_identifier")) or None


def _companion_name(node, source):
    return text_of(_child(node, "type_identifier")) or "Companion"


def _function_name(node, source):
    return text_of(_child(node, "simple_identifier")) or None


def _class_kind(node, parent_kind):
    words = {c.type for c in node.children if not c.is_named}
    if "interface" in words:
        return "interface"
    if "enum" in words:
        return "enum"
    return "class"


def _class_body(node):
    return _child(node, "class_body", "enum_class_body")


def _function_body(node):
    return _child(node, "function_body")


def _const_name(node, source):
    mods = _child(node, "modifiers")
    if mods is None or "const" not in {text_of(c) for c in mods.named_children}:
        return None
    var = _child(node, "variable_declaration")
    return text_of(_child(var, "simple_identifier")) if var is not None else None


def _import(node, source) -> list:
    name = _child(node, "identifier")
    if name is None:
        return []
    full = text_of(name)
    line = node.start_point.row + 1
    if _child(node, "wildcard_import") is not None:
        return [{"module": full, "symbol": "*", "alias": None, "line": line}]
    alias = _child(node, "import_alias")
    alias_name = _child(alias, "type_identifier", "simple_identifier") if alias else None
    module, _, symbol = full.rpartition(".")
    if not module:
        return [{"module": full, "symbol": None,
                 "alias": text_of(alias_name) or None, "line": line}]
    return [{"module": module, "symbol": symbol,
             "alias": text_of(alias_name) or None, "line": line}]


def _package(root, source, rel_path):
    header = _child(root, "package_header")
    return text_of(_child(header, "identifier")) or None if header else None


SPEC = Spec(
    symbols={
        "class_declaration": Rule(kind=_class_kind, name=_type_name,
                                  body=_class_body, container=True),
        "object_declaration": Rule(kind="object", name=_type_name,
                                   body=_class_body, container=True),
        "companion_object": Rule(kind="object", name=_companion_name,
                                 body=_class_body, container=True),
        "function_declaration": Rule(kind="function", name=_function_name,
                                     body=_function_body),
        "secondary_constructor": Rule(kind="method",
                                      name=lambda n, s: "constructor",
                                      body=lambda n: _child(n, "{")),
        "type_alias": Rule(kind="type", name=_type_name, body=None),
        "property_declaration": Rule(kind="constant", name=_const_name,
                                     body=None),
    },
    transparent={"import_list": None},
    comments=frozenset({"multiline_comment", "line_comment"}),
    doc_prefixes=("/**",),
    imports={"import_header": _import},
    prefix=_package,
)


def _doc_after_imports(root, source, symbols) -> None:
    imports = _child(root, "import_list")
    if imports is None or not imports.named_children:
        return
    last = imports.named_children[-1]
    comment = last.named_children[-1] if last.named_children else None
    if comment is None or comment.type != "multiline_comment":
        return
    if not text_of(comment).startswith("/**"):
        return
    after = imports.next_named_sibling
    first = next((s for s in symbols if s["parent"] is None), None)
    if after is None or first is None or first["start_byte"] != after.start_byte:
        return
    if after.start_point.row > comment.end_point.row + 1:
        return
    first["docstring"] = engine._clean_doc([comment], SPEC.doc_prefixes)
    first["start_byte"] = comment.start_byte
    first["start_line"] = comment.start_point.row + 1


def extract(source: bytes, rel_path: str) -> dict:
    out = engine.extract("kotlin", SPEC, source, rel_path)
    root = engine.parser_for("kotlin").parse(source).root_node
    _doc_after_imports(root, source, out["symbols"])
    return out


LANGUAGE = Language(name="kotlin", extensions=(".kt", ".kts"),
                    grammar="kotlin", extract=extract)
