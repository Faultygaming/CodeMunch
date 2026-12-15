"""Tree-sitter-based Python symbol extraction."""
from __future__ import annotations
from typing import TypedDict
from tree_sitter_language_pack import get_language

from codemunch.engine import MAX_DEPTH, parse

_LANGUAGE = get_language("python")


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
    def_byte: int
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
    return sig


def _signature_class(src: bytes, node) -> str:
    body_start = None
    for child in node.children:
        if child.type == "block":
            body_start = child.start_byte
            break
    end = body_start if body_start is not None else node.end_byte
    return _slice(src, node.start_byte, end).rstrip()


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
        "def_byte": target_node.start_byte,
        "signature": sig,
        "docstring": _extract_docstring(target_node),
    }


_BRANCHES = frozenset({
    "if_statement", "elif_clause", "else_clause", "try_statement",
    "except_clause", "except_group_clause", "finally_clause",
    "with_statement",
})


def _is_main_guard(node) -> bool:
    """`if __name__ == "__main__":`, either operand order."""
    if node.type != "if_statement":
        return False
    cond = node.child_by_field_name("condition")
    if cond is None or cond.type != "comparison_operator":
        return False
    parts = sorted(c.text.decode("utf-8", "replace") for c in cond.children)
    return parts in (['"__main__"', "==", "__name__"],
                     ["'__main__'", "==", "__name__"])


def _walk(src, node, scope, parent_qualified, symbols, imports,
          depth: int = 0, constants: bool = True) -> bool:
    """Recurse into a 'block' or root. Emit symbols at this scope.

    `scope` is the dotted-path prefix used to build qualified names of
    symbols emitted at this level. `parent_qualified` is set when we are
    inside a class body (so emitted functions become methods).
    Returns True when classes nest past MAX_DEPTH and were cut off.
    `constants` is False under `if __name__ == "__main__":`, whose
    assignments are script locals, not module constants.
    """
    if depth > MAX_DEPTH:
        return True
    deep = False
    for child in node.children:
        # `if TYPE_CHECKING:`, `try: ... except ImportError:` and `with`
        # blocks define names in the enclosing scope.
        if child.type in _BRANCHES or (child.type == "block"
                                       and node.type in _BRANCHES):
            deep |= _walk(src, child, scope, parent_qualified=parent_qualified,
                          symbols=symbols, imports=imports, depth=depth + 1,
                          constants=constants and not (
                              child.type == "block" and _is_main_guard(node)))
            continue
        if child.type == "import_statement":
            imports.extend(_extract_plain_imports(child))
            continue
        if child.type == "import_from_statement":
            imports.extend(_extract_from_imports(child))
            continue

        # Module-level constants only (we only recurse into class bodies, never function bodies)
        if parent_qualified is None and child.type == "assignment":
            const = _try_extract_constant(src, child, scope) if constants else None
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
                deep |= _walk(src, body, inner_scope,
                              parent_qualified=sym["qualified"],
                              symbols=symbols, imports=imports,
                              depth=depth + 1)
    return deep


def _extract_docstring(node) -> str | None:
    """Return docstring text (no quotes), truncated to 500 chars, or None.

    Handles triple-quoted and single-quoted strings. In tree-sitter-python the
    docstring appears as a bare `string` node directly under the `block` (not
    wrapped in `expression_statement`), so we look for the first `string` child.
    We extract the inner text via the `string_content` child node to avoid
    manual quote-stripping.
    """
    body = node.child_by_field_name("body")
    if body is None:
        return None
    for stmt in body.children:
        # tree-sitter-python: docstring is a bare `string` directly under block
        if stmt.type == "string":
            for inner in stmt.children:
                if inner.type == "string_content":
                    return inner.text.decode("utf-8", errors="replace")
            return None
        # Fallback: some versions may wrap in expression_statement
        if stmt.type == "expression_statement":
            for inner in stmt.children:
                if inner.type == "string":
                    for content in inner.children:
                        if content.type == "string_content":
                            return content.text.decode("utf-8", errors="replace")
            return None
    return None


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
        "def_byte": assign_node.start_byte,
        "signature": None,
        "docstring": None,
    }


def _extract_plain_imports(node) -> list[Import]:
    """Handle 'import x' and 'import x.y as z'."""
    out: list[Import] = []
    line = node.start_point[0] + 1
    for child in node.children:
        if child.type == "dotted_name":
            out.append({"module": child.text.decode("utf-8"),
                        "symbol": None, "alias": None, "line": line})
        elif child.type == "aliased_import":
            name_n = child.child_by_field_name("name")
            alias_n = child.child_by_field_name("alias")
            out.append({
                "module": name_n.text.decode("utf-8") if name_n else "",
                "symbol": None,
                "alias": alias_n.text.decode("utf-8") if alias_n else None,
                "line": line,
            })
    return out


def _extract_from_imports(node) -> list[Import]:
    """Handle 'from x import y [as z]' including relative ('from . import y')."""
    out: list[Import] = []
    line = node.start_point[0] + 1
    module_node = node.child_by_field_name("module_name")
    if module_node is None:
        return out
    # Build module string: may be dotted_name or relative_import
    if module_node.type == "relative_import":
        # relative_import contains import_prefix (dots) and optionally dotted_name
        prefix = ""
        suffix = ""
        for c in module_node.children:
            if c.type == "import_prefix":
                prefix = c.text.decode("utf-8")
            elif c.type == "dotted_name":
                suffix = c.text.decode("utf-8")
        module_str = prefix + suffix
    else:
        module_str = module_node.text.decode("utf-8").strip()
    seen_import = False
    for c in node.children:
        if c.type == "import":
            seen_import = True
            continue
        if not seen_import:
            continue
        if c.type in ("dotted_name", "identifier"):
            out.append({"module": module_str,
                        "symbol": c.text.decode("utf-8"),
                        "alias": None, "line": line})
        elif c.type == "aliased_import":
            name_n = c.child_by_field_name("name")
            alias_n = c.child_by_field_name("alias")
            out.append({
                "module": module_str,
                "symbol": name_n.text.decode("utf-8") if name_n else None,
                "alias": alias_n.text.decode("utf-8") if alias_n else None,
                "line": line,
            })
    return out


def extract_python(source: bytes, module_qualname: str) -> dict:
    """Parse source bytes and emit symbols + imports lists.

    module_qualname is the dotted path (e.g. 'pkg.core') used to build
    qualified names. The caller computes it from the file path.
    """
    tree = parse("python", source)
    symbols: list[Symbol] = []
    imports: list[Import] = []
    deep = _walk(source, tree.root_node, module_qualname,
                 parent_qualified=None, symbols=symbols, imports=imports)
    out = {"symbols": symbols, "imports": imports}
    if deep:
        out["too_deep"] = True
    return out
