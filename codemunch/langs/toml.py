"""TOML: `[table]` and `[[array.table]]` headers become `key` symbols.

`[a.b]` gets the path `a.b` and no parent: the `[a]` table ends where
`[a.b]` starts, so it can't contain it.
"""
from __future__ import annotations

from codemunch.engine import Language, Rule, Spec


def _segments(node, source: bytes):
    key = next((c for c in node.named_children
                if c.type in ("bare_key", "quoted_key", "dotted_key")), None)
    if key is None:
        return None
    parts = [key] if key.type != "dotted_key" else [
        c for c in key.named_children if c.type in ("bare_key", "quoted_key")]
    out = []
    for p in parts:
        text = p.text.decode("utf-8", errors="replace")
        out.append(text[1:-1] if p.type == "quoted_key" else text)
    return out if all(out) else None


SPEC = Spec(symbols={
    "table": Rule(kind="key", name=_segments, body=None),
    "table_array_element": Rule(kind="key", name=_segments, body=None),
})
LANGUAGE = Language(name="toml", extensions=(".toml",), grammar="toml",
                    spec=SPEC)
