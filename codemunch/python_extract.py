"""Tree-sitter-based Python symbol extraction."""
from __future__ import annotations
from typing import TypedDict
from tree_sitter_language_pack import get_language, get_parser

_LANGUAGE = get_language("python")
_PARSER = get_parser("python")


class Symbol(TypedDict, total=False):
    name: str
    qualified: str
    kind: str
    parent_id: int | None
    parent_qualified: str | None
    start_line: int
    end_line: int
    start_byte: int
    end_byte: int
    signature: str | None
    docstring: str | None


class Import(TypedDict, total=False):
    module: str
    symbol: str | None
    alias: str | None
    line: int


def _slice(src: bytes, start: int, end: int) -> str:
    return src[start:end].decode("utf-8", errors="replace")


def _signature_function(src: bytes, node) -> str:
    """Return def line(s) up to the colon, no body."""
    body_start = None
    for child in node.children:
        if child.type == "block":
            body_start = child.start_byte
            break
    end = body_start if body_start is not None else node.end_byte
    sig = _slice(src, node.start_byte, end).rstrip()
    return sig[:500]


def _signature_class(src: bytes, node) -> str:
    body_start = None
    for child in node.children:
        if child.type == "block":
            body_start = child.start_byte
            break
    end = body_start if body_start is not None else node.end_byte
    return _slice(src, node.start_byte, end).rstrip()[:500]


def _name_of(node) -> str:
    name_node = node.child_by_field_name("name")
    return name_node.text.decode("utf-8") if name_node else "<anon>"


def _decorated_inner(node):
    """If node is decorated_definition, return the inner def/class; else node."""
    if node.type == "decorated_definition":
        for child in node.children:
            if child.type in ("function_definition", "class_definition"):
                return child
    return node


def _scope_is_class(scope: str, parent_qualified: str | None) -> bool:
    return parent_qualified is not None and scope == parent_qualified


def _build_symbol(src, target_node, outer_node, scope, kind) -> Symbol:
    name = _name_of(target_node)
    qualified = f"{scope}.{name}" if scope else name
    if kind == "class":
        sig = _signature_class(src, target_node)
    else:
        sig = _signature_function(src, target_node)
    return {
        "name": name,
        "qualified": qualified,
        "kind": kind,
        "parent_id": None,
        "start_line": outer_node.start_point[0] + 1,
        "end_line": outer_node.end_point[0] + 1,
        "start_byte": outer_node.start_byte,
        "end_byte": outer_node.end_byte,
        "signature": sig,
        "docstring": None,
    }


def _walk(src, node, scope, parent_qualified, symbols, imports):
    """Recurse into a 'block' or root. Emit symbols at this scope.

    `scope` is the dotted-path prefix used to build qualified names of
    symbols emitted at this level. `parent_qualified` is set when we are
    inside a class body (so emitted functions become methods).
    """
    for child in node.children:
        # Module-level constants only (we only recurse into class bodies, never function bodies)
        if parent_qualified is None and child.type == "assignment":
            const = _try_extract_constant(src, child, scope)
            if const is not None:
                symbols.append(const)
            continue

        target = _decorated_inner(child)
        # Use the outer (decorated) node so decorators are included in line range.
        outer = child if child.type == "decorated_definition" else target

        if target.type == "function_definition":
            kind = "method" if _scope_is_class(scope, parent_qualified) else "function"
            sym = _build_symbol(src, target, outer, scope, kind)
            sym["parent_qualified"] = parent_qualified
            symbols.append(sym)
            # We do NOT recurse into function bodies in v1 (no nested-function symbols).

        elif target.type == "class_definition":
            sym = _build_symbol(src, target, outer, scope, "class")
            sym["parent_qualified"] = parent_qualified
            symbols.append(sym)
            # Recurse into class body for methods + nested classes.
            body = target.child_by_field_name("body")
            if body:
                inner_scope = sym["qualified"]
                _walk(src, body, inner_scope,
                      parent_qualified=sym["qualified"],
                      symbols=symbols, imports=imports)


def _try_extract_constant(src, assign_node, scope) -> Symbol | None:
    """Detect module-level NAME = literal/call. Return constant Symbol or None."""
    # Tree-sitter emits assignment nodes directly as children of the root node.
    left = assign_node.child_by_field_name("left")
    right = assign_node.child_by_field_name("right")
    if left is None or right is None:
        return None
    if left.type != "identifier":
        return None  # tuple/attribute targets not constants
    name = left.text.decode("utf-8")
    return {
        "name": name,
        "qualified": f"{scope}.{name}" if scope else name,
        "kind": "constant",
        "parent_id": None,
        "parent_qualified": None,
        "start_line": assign_node.start_point[0] + 1,
        "end_line": assign_node.end_point[0] + 1,
        "start_byte": assign_node.start_byte,
        "end_byte": assign_node.end_byte,
        "signature": None,
        "docstring": None,
    }


def extract_python(source: bytes, module_qualname: str) -> dict:
    """Parse source bytes and emit symbols + imports lists.

    module_qualname is the dotted path (e.g. 'pkg.core') used to build
    qualified names. The caller computes it from the file path.
    """
    tree = _PARSER.parse(source)
    symbols: list[Symbol] = []
    imports: list[Import] = []
    _walk(source, tree.root_node, module_qualname, parent_qualified=None,
          symbols=symbols, imports=imports)
    return {"symbols": symbols, "imports": imports}
