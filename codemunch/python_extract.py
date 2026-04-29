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


def extract_python(source: bytes, module_qualname: str) -> dict:
    """Parse source bytes and emit symbols + imports lists.

    module_qualname is the dotted path (e.g. 'pkg.core') used to build
    qualified names. The caller computes it from the file path.
    """
    tree = _PARSER.parse(source)
    root = tree.root_node
    symbols: list[Symbol] = []
    imports: list[Import] = []

    for child in root.children:
        if child.type == "function_definition":
            symbols.append(_extract_function(source, child, module_qualname))
        elif child.type == "class_definition":
            symbols.append(_extract_class(source, child, module_qualname))
    return {"symbols": symbols, "imports": imports}


def _name_of(node) -> str:
    name_node = node.child_by_field_name("name")
    return name_node.text.decode("utf-8") if name_node else "<anon>"


def _extract_function(src: bytes, node, scope: str, kind: str = "function") -> Symbol:
    name = _name_of(node)
    qualified = f"{scope}.{name}" if scope else name
    return {
        "name": name,
        "qualified": qualified,
        "kind": kind,
        "parent_id": None,
        "start_line": node.start_point[0] + 1,
        "end_line": node.end_point[0] + 1,
        "start_byte": node.start_byte,
        "end_byte": node.end_byte,
        "signature": _signature_function(src, node),
        "docstring": None,
    }


def _extract_class(src: bytes, node, scope: str) -> Symbol:
    name = _name_of(node)
    qualified = f"{scope}.{name}" if scope else name
    return {
        "name": name,
        "qualified": qualified,
        "kind": "class",
        "parent_id": None,
        "start_line": node.start_point[0] + 1,
        "end_line": node.end_point[0] + 1,
        "start_byte": node.start_byte,
        "end_byte": node.end_byte,
        "signature": _signature_class(src, node),
        "docstring": None,
    }
