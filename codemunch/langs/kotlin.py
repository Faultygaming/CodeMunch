"""Kotlin. The `package` header is the qualified-name prefix.

The grammar has no field names, so names and bodies are found by child
type. `interface` and `enum class` are told apart by their keyword. An
unnamed companion object is `Companion`, as in Kotlin itself. Extension
functions are named without the receiver. Properties count only with
`const`. Annotations sit inside `modifiers`, so they are part of the
definition.

The grammar files a comment that follows the package line or the imports
under that header; `extract` moves a KDoc found there to the definition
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


def _class_body_error(node):
    """`class A { fun f() {} }` on one line parses as an ERROR inside
    the class body that still holds whole members; walk it. A
    top-level ERROR holds only fragments, so it is skipped."""
    parent = node.parent
    return node if parent is not None and parent.type == "class_body" else None


_MISPARSED = {"class": "class", "object": "object", "interface": "interface"}
# Words that may come before the class keyword in a misparsed header.
_MODIFIERS = frozenset({
    "public", "private", "protected", "internal", "abstract", "open",
    "sealed", "final", "data", "enum", "inner", "annotation", "value",
    "inline", "expect", "actual", "companion", "fun",
})


def _flatten(node):
    """Leaves of a left-nested infix chain in order, or None past a
    class header's length. Prose read as Kotlin nests thousands deep."""
    tails = []
    while node.type == "infix_expression":
        kids = node.named_children
        if len(kids) != 3 or len(tails) > 8:
            return None
        tails.append(kids[1:])
        node = kids[0]
    parts = [node]
    for pair in reversed(tails):
        parts.extend(pair)
    return parts


def _misparsed_parts(node):
    """Stacked annotations on a class followed by another annotated
    declaration make the grammar read the class as an expression:
    `[modifiers] class Name { ... }` becomes nested infix expressions,
    inside a prefix expression per annotation or after the annotations
    as siblings. With a modifier or type parameters the tail is a call
    `Name<T> { ... }` whose trailing lambda is the body.

    Returns (infix, kind, name node, body lambda), or None for any other
    expression."""
    while node is not None and node.type == "prefix_expression":
        node = node.named_children[-1] if node.named_children else None
    if node is None or node.type != "infix_expression":
        return None
    parts = _flatten(node)
    if parts is None or len(parts) < 2 or any(p.type != "simple_identifier" for p in parts[:-1]):
        return None
    last = parts[-1]
    if last.type == "lambda_literal":
        if len(parts) < 3:
            return None
        name, words, body = parts[-2], parts[:-2], last
    elif last.type == "call_expression":
        kids = last.named_children
        suffix = kids[-1] if len(kids) == 2 else None
        if (kids[0].type != "simple_identifier" or suffix is None
                or suffix.type != "call_suffix"):
            return None
        tail = suffix.named_children[-1] if suffix.named_children else None
        if tail is None or tail.type != "annotated_lambda":
            return None
        body = _child(tail, "lambda_literal")
        if body is None:
            return None
        name, words = kids[0], parts[:-1]
    else:
        return None
    words = [text_of(w) for w in words]
    if words[-1] not in _MISPARSED or not _MODIFIERS.issuperset(words[:-1]):
        return None
    kind = _MISPARSED[words[-1]]
    if kind == "class" and "enum" in words:
        kind = "enum"
    return node, kind, name, body


def _misparsed_name(node, source):
    parts = _misparsed_parts(node)
    return text_of(parts[2]) if parts is not None else None


def _misparsed_kind(node, parent_kind):
    parts = _misparsed_parts(node)
    return parts[1] if parts is not None else None


def _misparsed_body(node):
    parts = _misparsed_parts(node)
    return parts[3] if parts is not None else None


def _lambda_members(node):
    """Members of a misparsed class body (see `_misparsed_parts`)."""
    holder = node.parent
    anchor = holder
    while anchor is not None and anchor.type in (
            "lambda_literal", "annotated_lambda", "call_suffix",
            "call_expression", "infix_expression"):
        parts = _misparsed_parts(anchor) if anchor.type == "infix_expression" else None
        if parts is not None:
            return node if parts[3] == holder else None
        anchor = anchor.parent
    return None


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
        "secondary_constructor": Rule(kind="constructor",
                                      name=lambda n, s: "constructor",
                                      body=lambda n: _child(n, "{")),
        "type_alias": Rule(kind="type", name=_type_name, body=None),
        "property_declaration": Rule(kind="constant", name=_const_name,
                                     body=None),
        "prefix_expression": Rule(kind=_misparsed_kind, name=_misparsed_name,
                                  body=_misparsed_body, container=True),
        "infix_expression": Rule(kind=_misparsed_kind, name=_misparsed_name,
                                 body=_misparsed_body, container=True),
    },
    transparent={"import_list": None, "ERROR": _class_body_error,
                 "statements": _lambda_members},
    leading=frozenset({"annotation"}),
    comments=frozenset({"multiline_comment", "line_comment"}),
    doc_prefixes=("/**",),
    imports={"import_header": _import},
    prefix=_package,
)


def _swallowed_doc(root, symbols) -> None:
    first = next((s for s in symbols if s["parent"] is None), None)
    if first is None:
        return
    after = next((c for c in root.named_children
                  if c.start_byte == first["start_byte"]), None)
    holder = after.prev_named_sibling if after is not None else None
    if holder is None or holder.type not in ("package_header", "import_list"):
        return
    comment = holder
    while comment.named_children and comment.type != "multiline_comment":
        comment = comment.named_children[-1]
    if comment.type != "multiline_comment" or not text_of(comment).startswith("/**"):
        return
    if after.start_point.row > comment.end_point.row + 1:
        return
    first["docstring"] = engine._clean_doc([comment], SPEC.doc_prefixes)
    first["start_byte"] = comment.start_byte
    first["start_line"] = comment.start_point.row + 1


def extract(source: bytes, rel_path: str) -> dict:
    tree = engine.parse("kotlin", source)
    out = engine.extract("kotlin", SPEC, source, rel_path, tree)
    _swallowed_doc(tree.root_node, out["symbols"])
    return out


LANGUAGE = Language(name="kotlin", extensions=(".kt", ".kts"),
                    grammar="kotlin", extract=extract)
