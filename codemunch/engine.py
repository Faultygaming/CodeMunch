"""Table-driven symbol extraction over a tree-sitter tree.

A `Spec` says which node types are symbols and how to read them. The
walker emits symbols in document order with parents first, recurses
into container bodies (classes, impls, modules) and never into
function bodies.
"""
from __future__ import annotations
import time
from bisect import bisect_left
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
# Nesting levels the walker descends before it stops; deeper members
# are dropped and the file is marked "too_deep".
MAX_DEPTH = 200
# Parse time limit per file: PARSE_BASE_S plus PARSE_PER_KIB_S per KiB.
# Kotlin and Lua error recovery grows much faster than linear on text
# the grammar can't read; a file over the limit is indexed as text.
PARSE_BASE_S = 0.5
PARSE_PER_KIB_S = 0.002
# A tree parsed through a callable calls it again for every node.text,
# and each call copies a chunk; small chunks keep that cheap.
_CHUNK = 512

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
      A callable takes the node and returns the holder, or None to skip.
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
    chained: transparent node types that continue their parent rather
      than nest in it: tree-sitter puts each `#elif` inside the one
      before. They are walked in a loop at the parent's depth.
    """
    symbols: Mapping[str, Rule]
    transparent: Mapping[str, Union[str, None]] = field(default_factory=dict)
    wrappers: frozenset = frozenset()
    leading: frozenset = frozenset()
    comments: frozenset = frozenset()
    doc_prefixes: tuple = ()
    imports: Mapping[str, ImportFn] = field(default_factory=dict)
    prefix: Union[Callable[[object, bytes, str], Union[str, None]], None] = None
    chained: frozenset = frozenset()


class ParseTimeout(Exception):
    """The parser ran past the file's time limit."""


@lru_cache(maxsize=None)
def parser_for(grammar: str):
    return get_parser(grammar)


def parse(grammar: str, source: bytes):
    """Parse source with a time limit; raises ParseTimeout past it.

    py-tree-sitter only calls the progress callback when it reads
    through a callable, not from a bytes object.
    """
    parser = parser_for(grammar)
    limit = PARSE_BASE_S + PARSE_PER_KIB_S * len(source) / 1024
    deadline = time.monotonic() + limit
    expired = False

    def progress(*_state):
        nonlocal expired
        expired = time.monotonic() > deadline
        return expired

    try:
        tree = parser.parse(lambda offset, _point: source[offset:offset + _CHUNK],
                            progress_callback=progress)
    except ValueError:
        if not expired:
            raise
        tree = None
    if tree is None or expired:
        # A halted parser resumes the old parse on its next call.
        parser.reset()
        raise ParseTimeout(f"{grammar} parse over {limit:.2f}s")
    return tree


def text_of(node) -> str:
    return node.text.decode("utf-8", errors="replace") if node is not None else ""


def signature(source: bytes, start: int, body_start: int | None,
              end: int) -> str | None:
    """Source from start to the body, or the first line, whitespace collapsed."""
    if body_start is not None and body_start > start:
        raw = source[start:body_start]
    else:
        # Annotation lines (`@Serializable`) join the line they annotate.
        lines = source[start:end].split(b"\n")
        n = 0
        while n + 1 < len(lines) and lines[n].lstrip().startswith(b"@"):
            n += 1
        raw = b" ".join(lines[:n + 1])
    sig = " ".join(raw.decode("utf-8", errors="replace").split())
    return sig or None


class LineIndex:
    """1-based line numbers for byte offsets, by bisect over newlines."""

    def __init__(self, source: bytes):
        self._nl = []
        i = source.find(b"\n")
        while i != -1:
            self._nl.append(i)
            i = source.find(b"\n", i + 1)

    def line_of(self, offset: int) -> int:
        """Line holding byte offset: newlines before it, plus one."""
        return bisect_left(self._nl, offset) + 1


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
    return doc or None


class _Walker:
    def __init__(self, spec: Spec, source: bytes):
        self.spec = spec
        self.src = source
        self.symbols: list[dict] = []
        self.imports: list[dict] = []
        self.too_deep = False

    def children(self, holder, parent: int | None, path: tuple,
                 depth: int = 0, place=None) -> None:
        """Visit the named children of holder.

        place is (siblings, index) of the outermost wrapper the
        children sit in, or None. Leading attributes and doc comments
        are found by walking back through that list: tree-sitter's
        parent and prev_sibling cost O(siblings) on unbalanced trees.
        """
        if depth > MAX_DEPTH:
            self.too_deep = True
            return
        chained = self.spec.chained
        while holder is not None:
            kids = holder.children
            nxt = None
            for i, c in enumerate(kids):
                if not c.is_named:
                    continue
                if c.type in chained and nxt is None:
                    nxt = c
                    continue
                self.visit(c, parent, path, depth, place or (kids, i))
            holder, place = nxt, None

    def visit(self, node, parent: int | None, path: tuple, depth: int = 0,
              place=None) -> None:
        spec = self.spec
        t = node.type
        handler = spec.imports.get(t)
        if handler is not None:
            self.imports.extend(handler(node, self.src))
            return
        if t in spec.wrappers:
            self.children(node, parent, path, depth + 1, place)
            return
        if t in spec.transparent:
            field_name = spec.transparent[t]
            if callable(field_name):
                holder = field_name(node)
            else:
                holder = node.child_by_field_name(field_name) if field_name else node
            if holder is not None:
                self.children(holder, parent, path, depth + 1)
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
        full_path = path + segments
        # Java, C++ and PowerShell constructors share the class name, so
        # a bare class name would suffix-match them too. Their own kind
        # lets lookup rank them below the class.
        if kind in ("function", "method", "declaration") and (
                (len(segments) > 1 and segments[-1] == segments[-2])
                or (parent_kind in METHOD_PARENTS
                    and self.symbols[parent]["name"] == segments[-1])):
            kind = "constructor"

        if place is None:
            place = ([node], 0)
        outer = place[0][place[1]]
        first, doc = self._leading(*place)
        if callable(rule.body):
            body = rule.body(node)
        else:
            body = node.child_by_field_name(rule.body) if rule.body else None
        idx = len(self.symbols)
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
            self.children(body, idx, full_path, depth + 1)

    def _is_doc(self, node) -> bool:
        text = text_of(node)
        if node.start_byte == 0 and text.startswith("#!"):
            return False
        prefixes = self.spec.doc_prefixes
        return not prefixes or text.startswith(tuple(prefixes))

    def _leading(self, kids, i):
        """Walk back from kids[i] over attributes and adjacent doc comments."""
        spec = self.spec
        first = cur = kids[i]
        docs = []
        while True:
            j = i - 1
            while j >= 0 and not kids[j].is_named:
                j -= 1
            if j < 0:
                break
            prev = kids[j]
            if prev.type in spec.leading:
                first = cur = prev
                i = j
                continue
            # A comment that follows code on its own line is not a doc.
            trailing = j > 0 and _end_row(kids[j - 1]) == prev.start_point.row
            if (prev.type in spec.comments and self._is_doc(prev)
                    and _end_row(prev) >= cur.start_point.row - 1
                    and not trailing):
                docs.append(prev)
                first = cur = prev
                i = j
                continue
            break
        docs.reverse()
        return first, _clean_doc(docs, spec.doc_prefixes) if docs else None


def extract(grammar: str, spec: Spec, source: bytes, rel_path: str,
            tree=None) -> dict:
    """Symbols, imports and prefix for one file.

    Pass tree when the caller already parsed the source for its own
    passes, so the file is parsed once. "too_deep" is set when nesting
    past MAX_DEPTH was cut off.
    """
    if tree is None:
        tree = parse(grammar, source)
    root = tree.root_node
    walker = _Walker(spec, source)
    walker.children(root, None, ())
    prefix = spec.prefix(root, source, rel_path) if spec.prefix else None
    out = {"symbols": walker.symbols, "imports": walker.imports,
           "prefix": prefix}
    if walker.too_deep:
        out["too_deep"] = True
    return out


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
