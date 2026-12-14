"""Table-driven symbol extraction over a tree-sitter tree.

A `Spec` says which node types are symbols and how to read them. The
walker emits symbols in document order with parents first, recurses
into container bodies (classes, impls, modules) and never into
function bodies.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Callable, Mapping, Sequence, Union

from tree_sitter_language_pack import get_parser

# A "function" directly inside one of these becomes a "method".
METHOD_PARENTS = frozenset({
    "class", "struct", "enum", "interface", "trait", "impl", "object",
    "record",
})
SIGNATURE_MAX = 300
DOC_MAX = 500

NameFn = Callable[[object, bytes], Union[str, Sequence[str], None]]
KindFn = Callable[[object, Union[str, None]], Union[str, None]]
ImportFn = Callable[[object, bytes], list]


@dataclass(frozen=True)
class Rule:
    """How one node type becomes a symbol.

    kind: a kind from the vocabulary, or fn(node, parent_kind) returning
      one (None skips the node).
    name: the field that holds the name, or fn(node, source) returning
      the name, several path segments (for `Foo::bar` style names), or
      None to skip the node.
    body: the field that holds the body, fn(node) returning the body
      node, or None. The signature ends where the body starts; without
      a body it is the first line.
    container: recurse into the body for member symbols.
    """
    kind: Union[str, KindFn]
    name: Union[str, NameFn] = "name"
    body: Union[str, Callable[[object], object], None] = "body"
    container: bool = False


@dataclass(frozen=True)
class Spec:
    """Per-language tables for the walker.

    symbols: node type -> Rule.
    transparent: node type -> body field to recurse into (None: all named
      children) without adding a path segment, e.g. `extern "C" {}`.
    wrappers: node types whose single definition takes the wrapper's
      range, e.g. `export X=1` or C++ `template_declaration`.
    leading: sibling node types directly above a definition that belong
      to it, e.g. Rust `attribute_item`. They extend the start.
    comments, doc_prefixes: comment node types, and the prefixes that
      make one a doc comment (empty: every comment). A run of doc
      comments directly above a definition, with no blank line, becomes
      its docstring and extends its start.
    imports: node type -> fn(node, source) returning import dicts.
    prefix: fn(root, source, rel_path) returning the qualified-name
      prefix (Java package), or None.
    """
    symbols: Mapping[str, Rule]
    transparent: Mapping[str, Union[str, None]] = field(default_factory=dict)
    wrappers: frozenset = frozenset()
    leading: frozenset = frozenset()
    comments: frozenset = frozenset()
    doc_prefixes: tuple = ()
    imports: Mapping[str, ImportFn] = field(default_factory=dict)
    prefix: Union[Callable[[object, bytes, str], Union[str, None]], None] = None


@lru_cache(maxsize=None)
def parser_for(grammar: str):
    return get_parser(grammar)


def text_of(node) -> str:
    return node.text.decode("utf-8", errors="replace") if node is not None else ""


def signature(source: bytes, start: int, body_start: int | None,
              end: int) -> str | None:
    """Source from start to the body, or the first line, whitespace collapsed."""
    if body_start is not None and body_start > start:
        raw = source[start:body_start]
    else:
        raw = source[start:end].split(b"\n", 1)[0]
    sig = " ".join(raw.decode("utf-8", errors="replace").split())
    return sig[:SIGNATURE_MAX] or None


def _end_row(node) -> int:
    """Last row with content; line comments can end at column 0 of the next row."""
    p = node.end_point
    if p.column == 0 and p.row > node.start_point.row:
        return p.row - 1
    return p.row


def _clean_doc(nodes, prefixes: tuple) -> str | None:
    lines: list[str] = []
    markers = sorted(prefixes, key=len, reverse=True)
    for n in nodes:
        text = text_of(n)
        if text.startswith("/*"):
            body = text[2:].removesuffix("*/")
            if body[:1] in ("*", "!"):
                body = body[1:]
            for line in body.splitlines():
                line = line.strip()
                if line.startswith("*"):
                    line = line[1:]
                lines.append(line.removeprefix(" ").rstrip())
            continue
        for m in markers:
            if text.startswith(m):
                text = text[len(m):]
                break
        lines.append(text.removeprefix(" ").rstrip())
    doc = "\n".join(lines).strip()
    return doc[:DOC_MAX] or None


class _Walker:
    def __init__(self, spec: Spec, source: bytes):
        self.spec = spec
        self.src = source
        self.symbols: list[dict] = []
        self.imports: list[dict] = []

    def visit(self, node, parent: int | None, path: tuple) -> None:
        spec = self.spec
        t = node.type
        handler = spec.imports.get(t)
        if handler is not None:
            self.imports.extend(handler(node, self.src))
            return
        if t in spec.wrappers:
            for c in node.named_children:
                self.visit(c, parent, path)
            return
        if t in spec.transparent:
            field_name = spec.transparent[t]
            holder = node.child_by_field_name(field_name) if field_name else node
            if holder is not None:
                for c in holder.named_children:
                    self.visit(c, parent, path)
            return
        rule = spec.symbols.get(t)
        if rule is None:
            return
        if callable(rule.name):
            name = rule.name(node, self.src)
        else:
            name = text_of(node.child_by_field_name(rule.name))
        if not name:
            return
        segments = (name,) if isinstance(name, str) else tuple(name)
        parent_kind = self.symbols[parent]["kind"] if parent is not None else None
        kind = rule.kind(node, parent_kind) if callable(rule.kind) else rule.kind
        if kind is None:
            return
        if kind == "function" and parent_kind in METHOD_PARENTS:
            kind = "method"

        outer = node
        while outer.parent is not None and outer.parent.type in spec.wrappers:
            outer = outer.parent
        first, doc = self._leading(outer)
        if callable(rule.body):
            body = rule.body(node)
        else:
            body = node.child_by_field_name(rule.body) if rule.body else None
        idx = len(self.symbols)
        full_path = path + segments
        self.symbols.append({
            "name": segments[-1],
            "path": ".".join(full_path),
            "kind": kind,
            "parent": parent,
            "start_byte": first.start_byte,
            "end_byte": outer.end_byte,
            "def_byte": node.start_byte,
            "start_line": first.start_point.row + 1,
            "end_line": _end_row(outer) + 1,
            "signature": signature(self.src, node.start_byte,
                                   body.start_byte if body is not None else None,
                                   node.end_byte),
            "docstring": doc,
        })
        if rule.container and body is not None:
            for c in body.named_children:
                self.visit(c, idx, full_path)

    def _is_doc(self, node) -> bool:
        text = text_of(node)
        if node.start_byte == 0 and text.startswith("#!"):
            return False
        prefixes = self.spec.doc_prefixes
        return not prefixes or text.startswith(tuple(prefixes))

    def _leading(self, node):
        """Walk up over attributes and adjacent doc comments."""
        spec = self.spec
        first = node
        docs = []
        cur = node
        while True:
            prev = cur.prev_named_sibling
            if prev is None:
                break
            if prev.type in spec.leading:
                first = cur = prev
                continue
            if (prev.type in spec.comments and self._is_doc(prev)
                    and _end_row(prev) >= cur.start_point.row - 1
                    and not self._trailing(prev)):
                docs.append(prev)
                first = cur = prev
                continue
            break
        docs.reverse()
        return first, _clean_doc(docs, spec.doc_prefixes) if docs else None

    @staticmethod
    def _trailing(comment) -> bool:
        """True for a comment that follows code on the same line."""
        before = comment.prev_sibling
        return before is not None and _end_row(before) == comment.start_point.row


def extract(grammar: str, spec: Spec, source: bytes, rel_path: str) -> dict:
    tree = parser_for(grammar).parse(source)
    root = tree.root_node
    walker = _Walker(spec, source)
    for child in root.named_children:
        walker.visit(child, None, ())
    prefix = spec.prefix(root, source, rel_path) if spec.prefix else None
    return {"symbols": walker.symbols, "imports": walker.imports,
            "prefix": prefix}


@dataclass(frozen=True)
class Language:
    """One language module's registration. See `codemunch.langs`."""
    name: str
    extensions: tuple = ()
    filenames: tuple = ()
    shebangs: tuple = ()
    grammar: Union[str, None] = None
    spec: Union[Spec, None] = None
    extract: Union[Callable[[bytes, str], dict], None] = None
