"""Markdown: ATX and setext headings become `section` symbols.

The grammar's own `section` nodes ignore setext levels, so only the
heading nodes are taken from the tree; levels, ranges and parents are
computed here. A section runs to the next heading of the same or a
higher level. Headings inside fenced code are not headings in the tree.
Names have inline markup stripped so notes can match them to symbols.
"""
from __future__ import annotations
import html
import re

from codemunch.engine import Language, LineIndex, parse, signature

_SETEXT_LEVEL = {"setext_h1_underline": 1, "setext_h2_underline": 2}
_CLOSING = re.compile(r"(?:^|\s+)#+\s*$")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_STRONG = re.compile(r"(\*\*|__)(.+?)\1")
_EM_STAR = re.compile(r"\*(\S(?:.*?\S)?)\*")
_EM_UNDER = re.compile(r"(?<!\w)_(\S(?:.*?\S)?)_(?!\w)")
_STRIKE = re.compile(r"~~(.+?)~~")


def strip_markup(text: str) -> str:
    """Heading text without links, emphasis, code ticks, HTML entities
    or a closing #."""
    text = _CLOSING.sub("", text.strip())
    text = _LINK.sub(r"\1", text)
    text = _STRONG.sub(r"\2", text)
    text = _EM_STAR.sub(r"\1", text)
    text = _EM_UNDER.sub(r"\1", text)
    text = _STRIKE.sub(r"\1", text)
    text = html.unescape(text.replace("`", "").replace("\\", ""))
    return " ".join(text.split())


def _headings(node, out: list) -> None:
    """(level, name, node) for headings at block level, in order."""
    for c in node.named_children:
        if c.type == "section":
            _headings(c, out)
        elif c.type == "atx_heading":
            marker = c.named_children[0].type if c.named_children else ""
            m = re.fullmatch(r"atx_h(\d)_marker", marker)
            inline = c.child_by_field_name("heading_content")
            if inline is None:
                inline = next((x for x in c.named_children
                               if x.type == "inline"), None)
            if m and inline is not None:
                out.append((int(m.group(1)), inline.text, c))
        elif c.type == "setext_heading":
            under = next((x for x in c.named_children
                          if x.type in _SETEXT_LEVEL), None)
            para = next((x for x in c.named_children
                         if x.type == "paragraph"), None)
            if under is not None and para is not None:
                out.append((_SETEXT_LEVEL[under.type], para.text, c))


def _trim_end(source: bytes, start: int, end: int) -> int:
    """Drop trailing blank lines but keep the last line's newline."""
    body = source[start:end].rstrip()
    stop = start + len(body)
    if source[stop:stop + 1] == b"\n":
        stop += 1
    return stop


def extract(source: bytes, rel_path: str) -> dict:
    found: list = []
    _headings(parse("markdown", source).root_node, found)
    heads = []
    for level, raw, node in found:
        name = strip_markup(raw.decode("utf-8", errors="replace"))
        if name:
            heads.append((level, name, node))
    # Each section ends where the next heading of the same or a higher
    # level starts; one backward pass with a stack finds all of them.
    ends = [len(source)] * len(heads)
    open_heads: list[int] = []
    for i in range(len(heads) - 1, -1, -1):
        while open_heads and heads[open_heads[-1]][0] > heads[i][0]:
            open_heads.pop()
        if open_heads:
            ends[i] = heads[open_heads[-1]][2].start_byte
        open_heads.append(i)
    lines = LineIndex(source)
    symbols: list[dict] = []
    stack: list[int] = []
    for i, (level, name, node) in enumerate(heads):
        start = node.start_byte
        end = _trim_end(source, start, ends[i])
        while stack and symbols[stack[-1]]["level"] >= level:
            stack.pop()
        parent = stack[-1] if stack else None
        prefix = symbols[parent]["path"] + "." if parent is not None else ""
        symbols.append({
            "name": name, "path": prefix + name, "kind": "section",
            "level": level, "parent": parent,
            "start_byte": start, "end_byte": end, "def_byte": start,
            "start_line": node.start_point.row + 1,
            "end_line": lines.line_of(end - 1),
            "signature": signature(source, start, None, end),
        })
        stack.append(len(symbols) - 1)
    for s in symbols:
        del s["level"]
    return {"symbols": symbols, "imports": []}


LANGUAGE = Language(name="markdown", extensions=(".md", ".markdown"),
                    grammar="markdown", extract=extract)
