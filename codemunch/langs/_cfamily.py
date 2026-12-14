"""Shared rules for C, C++ and GLSL. Not a language module.

Names sit at the bottom of nested declarators (`char **f(void)`,
`int (*g(int))(void)`), so `declarator_name` walks down to the name
node and reports whether the innermost declarator around it is a
function. A pointer there means a function pointer variable.

`Foo::bar` names become the path segments `Foo`, `bar` and the kind
method. Function prototypes, including member functions declared in a
class body, are kind declaration. Fields are symbols only when
const or constexpr (kind constant). A `#define` with a value is a
constant, a function-like macro is a macro, and a bare `#define` (an
include guard) is skipped.
"""
from __future__ import annotations

from codemunch.engine import Rule, text_of

ANONYMOUS = "(anonymous)"

# Nodes that carry a declared name.
_NAME_NODES = frozenset({
    "identifier", "field_identifier", "type_identifier",
    "qualified_identifier", "destructor_name", "operator_name",
    "operator_cast", "template_function", "template_method",
    "template_type", "namespace_identifier",
})
_SPECIFIERS = {
    "class_specifier": "class",
    "struct_specifier": "struct",
    "union_specifier": "struct",
    "enum_specifier": "enum",
}
_STORAGE_QUALIFIERS = frozenset({
    "uniform", "in", "out", "inout", "buffer", "shared", "attribute",
    "varying",
})


def _flat(node) -> str:
    return " ".join(text_of(node).split())


def name_segments(node) -> list[str]:
    """Path segments for a name node; [] when there is no usable name."""
    if node is None:
        return []
    t = node.type
    if t == "qualified_identifier":
        scope = node.child_by_field_name("scope")
        out = name_segments(scope) if scope is not None else []
        return out + name_segments(node.child_by_field_name("name"))
    if t in ("template_function", "template_method", "template_type"):
        return name_segments(node.child_by_field_name("name"))
    if t == "operator_cast":
        return ["operator " + _flat(node.child_by_field_name("type"))]
    if t in _NAME_NODES:
        text = "".join(text_of(node).split()) if t in (
            "destructor_name", "operator_name") else text_of(node)
        return [text] if text and "." not in text else []
    return []


def _inner(node):
    inner = node.child_by_field_name("declarator")
    if inner is not None:
        return inner
    named = node.named_children
    return named[-1] if named else None


def declarator_name(node):
    """(name node, is_function) for a declarator chain."""
    last = None
    while node is not None:
        t = node.type
        if t in _NAME_NODES:
            return node, last == "function_declarator" or t == "operator_cast"
        if t in ("function_declarator", "pointer_declarator",
                 "reference_declarator", "array_declarator",
                 "abstract_function_declarator"):
            last = t
        node = _inner(node)
    return None, False


def _specifier(node):
    """Class/struct/union/enum specifier with a body under a declaration."""
    spec = node.child_by_field_name("type")
    if spec is not None and spec.type in _SPECIFIERS and \
            spec.child_by_field_name("body") is not None:
        return spec
    return None


def _block_name(node):
    """GLSL interface block: `uniform Name { ... } inst;`."""
    prev = None
    for c in node.named_children:
        if c.type == "field_declaration_list":
            return prev if prev is not None and prev.type == "identifier" else None
        prev = c
    return None


def _is_const(node) -> bool:
    return any(c.type == "type_qualifier" and _flat(c) in ("const", "constexpr")
               for c in node.named_children)


def _glsl_storage(node) -> bool:
    return any(not c.is_named and c.type in _STORAGE_QUALIFIERS
               for c in node.children)


def _single_declarator(node):
    decls = node.children_by_field_name("declarator")
    return decls[0] if len(decls) == 1 else None


def _decl_info(node):
    """(kind, segments, body) for a declaration or field_declaration."""
    spec = _specifier(node)
    if spec is not None:
        segs = name_segments(spec.child_by_field_name("name"))
        return _SPECIFIERS[spec.type], segs, spec.child_by_field_name("body")
    block = _block_name(node)
    if block is not None:
        body = next(c for c in node.named_children
                    if c.type == "field_declaration_list")
        return "struct", name_segments(block), body
    decl = _single_declarator(node)
    if decl is None:
        return None, [], None
    name, is_fn = declarator_name(decl)
    segs = name_segments(name)
    if is_fn:
        return "declaration", segs, None
    if decl.type == "function_declarator":
        return None, [], None
    if _is_const(node):
        return "constant", segs, None
    if _glsl_storage(node):
        return "declaration", segs, None
    return None, [], None


def _decl_kind(node, parent_kind):
    return _decl_info(node)[0]


def _decl_name(node, source):
    return _decl_info(node)[1] or None


def _decl_body(node):
    kind, _, body = _decl_info(node)
    return body if kind in ("class", "struct") else None


def _func_kind(node, parent_kind):
    name, _ = declarator_name(node.child_by_field_name("declarator"))
    return "method" if len(name_segments(name)) > 1 else "function"


def _func_name(node, source):
    name, _ = declarator_name(node.child_by_field_name("declarator"))
    return name_segments(name) or None


def _spec_name(node, source):
    if node.child_by_field_name("body") is None:
        return None
    return name_segments(node.child_by_field_name("name")) or None


def _namespace_name(node, source):
    name = node.child_by_field_name("name")
    if name is None:
        return ANONYMOUS
    if name.type == "nested_namespace_specifier":
        return [text_of(c) for c in name.named_children] or None
    return name_segments(name) or None


def _typedef_name(node, source):
    decls = node.children_by_field_name("declarator")
    if not decls:
        return None
    name, _ = declarator_name(decls[0])
    return name_segments(name) or None


def _define_kind(node, parent_kind):
    return "constant" if node.child_by_field_name("value") is not None else None


def _defaulted_name(node, source):
    """`Foo::Foo() = default;` at namespace scope parses as an expression."""
    expr = node.named_children[0] if node.named_children else None
    if expr is None or expr.type != "assignment_expression":
        return None
    right = expr.child_by_field_name("right")
    left = expr.child_by_field_name("left")
    if right is None or text_of(right) not in ("default", "delete") or \
            left is None or left.type != "call_expression":
        return None
    segs = name_segments(left.child_by_field_name("function"))
    return segs if len(segs) > 1 else None


def _include(node, source) -> list:
    path = node.child_by_field_name("path")
    if path is None:
        return []
    target = text_of(path)
    if target[:1] in ('"', "<") and len(target) >= 2:
        target = target[1:-1]
    return [{"module": target, "symbol": None, "alias": None,
             "line": node.start_point.row + 1}]


SYMBOLS = {
    "function_definition": Rule(kind=_func_kind, name=_func_name),
    "declaration": Rule(kind=_decl_kind, name=_decl_name, body=_decl_body,
                        container=True),
    "field_declaration": Rule(kind=_decl_kind, name=_decl_name,
                              body=_decl_body, container=True),
    "class_specifier": Rule(kind="class", name=_spec_name, container=True),
    "struct_specifier": Rule(kind="struct", name=_spec_name, container=True),
    "union_specifier": Rule(kind="struct", name=_spec_name, container=True),
    "enum_specifier": Rule(kind="enum", name=_spec_name),
    "namespace_definition": Rule(kind="namespace", name=_namespace_name,
                                 container=True),
    "type_definition": Rule(kind="type", name=_typedef_name, body=None),
    "alias_declaration": Rule(kind="type", body=None),
    "expression_statement": Rule(kind="method", name=_defaulted_name,
                                 body=None),
    "preproc_def": Rule(kind=_define_kind, body=None),
    "preproc_function_def": Rule(kind="macro", body=None),
}
TRANSPARENT = {
    "preproc_if": None, "preproc_ifdef": None, "preproc_else": None,
    "preproc_elif": None, "preproc_elifdef": None,
    "declaration_list": None,
    # The split `#ifdef __cplusplus` / `extern "C" {` idiom parses as an
    # ERROR node that still holds whole definitions.
    "ERROR": None,
}
CHAINED = frozenset({"preproc_elif", "preproc_elifdef", "preproc_else"})
WRAPPERS = frozenset({"template_declaration", "linkage_specification"})
COMMENTS = frozenset({"comment"})
# Every comment directly above a definition counts; C code rarely
# marks doc comments. The prefixes are stripped from the text.
DOC_PREFIXES = ("///", "//!", "//", "/*")
IMPORTS = {"preproc_include": _include}
