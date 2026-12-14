"""YAML: top-level keys of every document become `key` symbols.

In a CI workflow (`.github/workflows/` or `.gitea/workflows/`), each
entry under `jobs` is also a `job` child of the `jobs` key. The kind
depends on the file's path, so this is a custom extractor.
"""
from __future__ import annotations
import re

from codemunch.engine import Language, parser_for, signature

_WORKFLOW = re.compile(r"(?:^|/)\.(?:github|gitea)/workflows/[^/]+$")


def _mapping(node):
    """The block_mapping under a document or block_node, or None."""
    while node is not None and node.type in ("document", "block_node"):
        node = next((c for c in node.named_children
                     if c.type in ("block_node", "block_mapping")), None)
    return node if node is not None and node.type == "block_mapping" else None


def _key_text(pair) -> str | None:
    key = pair.child_by_field_name("key")
    if key is None:
        return None
    scalar = key.named_children[0] if key.named_children else key
    text = scalar.text.decode("utf-8", errors="replace").strip()
    if scalar.type in ("double_quote_scalar", "single_quote_scalar"):
        text = text[1:-1]
    elif scalar.type != "plain_scalar":
        return None
    return text or None


def _end_line(node) -> int:
    p = node.end_point
    row = p.row - 1 if p.column == 0 and p.row > node.start_point.row else p.row
    return row + 1


def _symbol(source, pair, name, path, kind, parent) -> dict:
    return {
        "name": name, "path": path, "kind": kind, "parent": parent,
        "start_byte": pair.start_byte, "end_byte": pair.end_byte,
        "def_byte": pair.start_byte,
        "start_line": pair.start_point.row + 1, "end_line": _end_line(pair),
        "signature": signature(source, pair.start_byte, None, pair.end_byte),
    }


def extract(source: bytes, rel_path: str) -> dict:
    workflow = bool(_WORKFLOW.search(rel_path))
    root = parser_for("yaml").parse(source).root_node
    symbols: list[dict] = []
    for doc in root.named_children:
        top = _mapping(doc)
        if top is None:
            continue
        for pair in top.named_children:
            if pair.type != "block_mapping_pair":
                continue
            name = _key_text(pair)
            if name is None:
                continue
            idx = len(symbols)
            symbols.append(_symbol(source, pair, name, name, "key", None))
            if not (workflow and name == "jobs"):
                continue
            jobs = _mapping(pair.child_by_field_name("value"))
            for job in (jobs.named_children if jobs is not None else ()):
                job_name = _key_text(job) if job.type == "block_mapping_pair" else None
                if job_name:
                    symbols.append(_symbol(source, job, job_name,
                                           f"jobs.{job_name}", "job", idx))
    return {"symbols": symbols, "imports": []}


LANGUAGE = Language(name="yaml", extensions=(".yml", ".yaml"),
                    grammar="yaml", extract=extract)
