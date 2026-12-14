"""TypeScript and TSX. `javascript.py` reuses this spec.

`export` and `declare` take the range of the definition they wrap.
`const f = () => ...` and `const f = function () {}` are functions;
other `const` declarations count as constants when exported or
UPPER_CASE at the top level. A declaration with several declarators is
skipped. Namespaces with dotted names (`namespace A.B`) get one path
segment per part. `import` statements and `require("x")` calls in
top-level declarations are imports.
"""
from __future__ import annotations
import re

from codemunch import engine
from codemunch.engine import Language, Rule, Spec, text_of

_UPPER = re.compile(r"_*[A-Z][A-Z0-9_]*")
_FUNCTION_VALUES = frozenset({
    "arrow_function", "function_expression", "function",
    "generator_function",
})
_CLASS_VALUES = frozenset({"class"})


def _single_declarator(node):
    decls = [c for c in node.named_children if c.type == "variable_declarator"]
    if len(decls) != 1:
        return None
    name = decls[0].child_by_field_name("name")
    if name is None or name.type != "identifier":
        return None
    return decls[0]


def _value(node):
    decl = _single_declarator(node)
    return decl.child_by_field_name("value") if decl is not None else None


def _var_name(node, source):
    decl = _single_declarator(node)
    return text_of(decl.child_by_field_name("name")) if decl is not None else None


def _var_kind(node, parent_kind):
    value = _value(node)
    if value is None:
        return None
    if value.type in _FUNCTION_VALUES:
        return "function"
    if value.type in _CLASS_VALUES:
        return "class"
    if parent_kind not in (None, "namespace"):
        return None
    if not text_of(node).startswith("const"):
        return None
    exported = node.parent is not None and node.parent.type == "export_statement"
    if exported or _UPPER.fullmatch(_var_name(node, b"") or ""):
        return "constant"
    return None


def _var_body(node):
    value = _value(node)
    if value is not None and value.type in _FUNCTION_VALUES:
        return value.child_by_field_name("body")
    return None


def _field_name(node, source):
    """Class fields count only when they hold a function."""
    value = node.child_by_field_name("value")
    if value is None or value.type not in _FUNCTION_VALUES:
        return None
    name = node.child_by_field_name("name") or node.child_by_field_name("property")
    return text_of(name) or None


def _field_body(node):
    value = node.child_by_field_name("value")
    return value.child_by_field_name("body") if value is not None else None


def _member_name(node, source):
    name = node.child_by_field_name("name")
    if name is None:
        return None
    text = text_of(name)
    if name.type == "string":
        return text[1:-1] or None
    if name.type == "computed_property_name":
        return None
    return text


def _method_kind(node, parent_kind):
    name = node.child_by_field_name("name")
    if name is not None and name.type != "string" and text_of(name) == "constructor":
        return "constructor"
    return "method"


def _namespace_name(node, source):
    name = node.child_by_field_name("name")
    if name is None:
        return None
    text = text_of(name)
    if name.type == "string":
        return text[1:-1] or None
    return text.split(".")


def _unquote(node) -> str:
    text = text_of(node)
    return text[1:-1] if len(text) >= 2 and text[0] in "\"'`" else text


def _import(node, source) -> list:
    src = node.child_by_field_name("source")
    if src is None:
        return []
    module = _unquote(src)
    line = node.start_point.row + 1
    clause = next((c for c in node.named_children if c.type == "import_clause"),
                  None)
    if clause is None:
        return [{"module": module, "symbol": None, "alias": None, "line": line}]
    out = []
    for c in clause.named_children:
        if c.type == "identifier":
            out.append({"module": module, "symbol": "default",
                        "alias": text_of(c), "line": line})
        elif c.type == "namespace_import":
            alias = next((k for k in c.named_children if k.type == "identifier"),
                         None)
            out.append({"module": module, "symbol": "*",
                        "alias": text_of(alias) or None, "line": line})
        elif c.type == "named_imports":
            for spec in c.named_children:
                if spec.type != "import_specifier":
                    continue
                name = spec.child_by_field_name("name")
                alias = spec.child_by_field_name("alias")
                out.append({"module": module, "symbol": text_of(name),
                            "alias": text_of(alias) or None, "line": line})
    return out


def _requires(root) -> list:
    """`require("x")` in top-level `const`/`let`/`var` declarations."""
    out = []
    for stmt in root.named_children:
        decl = stmt
        if decl.type == "export_statement":
            decl = decl.child_by_field_name("declaration")
        if decl is None or decl.type not in ("lexical_declaration",
                                             "variable_declaration"):
            continue
        for d in decl.named_children:
            value = d.child_by_field_name("value") if d.type == "variable_declarator" else None
            if value is None or value.type != "call_expression":
                continue
            fn = value.child_by_field_name("function")
            args = value.child_by_field_name("arguments")
            if text_of(fn) != "require" or args is None:
                continue
            arg = args.named_children[0] if args.named_children else None
            if arg is None or arg.type != "string":
                continue
            name = d.child_by_field_name("name")
            alias = text_of(name) if name is not None and name.type == "identifier" else None
            out.append({"module": _unquote(arg), "symbol": None, "alias": alias,
                        "line": d.start_point.row + 1})
    return out


_FUNC = Rule(kind="function")
_SIG = Rule(kind="function", body=None)
_VAR = Rule(kind=_var_kind, name=_var_name, body=_var_body)
_FIELD = Rule(kind="method", name=_field_name, body=_field_body)

SPEC = Spec(
    symbols={
        "function_declaration": _FUNC,
        "generator_function_declaration": _FUNC,
        "function_signature": _SIG,
        "class_declaration": Rule(kind="class", container=True),
        "abstract_class_declaration": Rule(kind="class", container=True),
        "method_definition": Rule(kind=_method_kind, name=_member_name),
        "method_signature": Rule(kind="method", name=_member_name, body=None),
        "abstract_method_signature": Rule(kind="method", name=_member_name,
                                          body=None),
        "public_field_definition": _FIELD,
        "field_definition": _FIELD,
        "interface_declaration": Rule(kind="interface", container=True),
        "type_alias_declaration": Rule(kind="type", body=None),
        "enum_declaration": Rule(kind="enum"),
        "internal_module": Rule(kind="namespace", name=_namespace_name,
                                container=True),
        "module": Rule(kind="namespace", name=_namespace_name, container=True),
        "lexical_declaration": _VAR,
        "variable_declaration": _VAR,
    },
    # `declare global { ... }` is a bare block.
    transparent={"statement_block": None},
    wrappers=frozenset({"export_statement", "ambient_declaration",
                        "expression_statement"}),
    leading=frozenset({"decorator"}),
    comments=frozenset({"comment"}),
    doc_prefixes=("/**",),
    imports={"import_statement": _import},
)


def extractor(grammar: str):
    def extract(source: bytes, rel_path: str) -> dict:
        tree = engine.parse(grammar, source)
        out = engine.extract(grammar, SPEC, source, rel_path, tree)
        out["imports"].extend(_requires(tree.root_node))
        out["imports"].sort(key=lambda i: i["line"])
        return out
    return extract


LANGUAGES = [
    Language(name="typescript", extensions=(".ts", ".mts", ".cts"),
             grammar="typescript", extract=extractor("typescript")),
    Language(name="tsx", extensions=(".tsx",), grammar="tsx",
             extract=extractor("tsx")),
]
