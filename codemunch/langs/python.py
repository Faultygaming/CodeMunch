"""Python, through the hand-written extractor in `codemunch.python_extract`."""
from __future__ import annotations

from codemunch.engine import Language, signature
from codemunch.python_extract import extract_python


def module_qualname(rel_path: str) -> str:
    """Dotted module path: `pkg/core.py` -> `pkg.core`."""
    if rel_path.endswith("/__init__.py"):
        rel = rel_path[: -len("/__init__.py")]
    elif rel_path.endswith(".py"):
        rel = rel_path[: -len(".py")]
    else:
        rel = rel_path
    return rel.replace("/", ".")


def extract(source: bytes, rel_path: str) -> dict:
    module = module_qualname(rel_path)
    raw = extract_python(source, module)
    symbols = []
    last_index: dict[str, int] = {}
    for sym in raw["symbols"]:
        q = sym["qualified"]
        path = q[len(module) + 1:] if module and q.startswith(module + ".") else q
        parent_q = sym.get("parent_qualified")
        sig = sym.get("signature")
        if sig:
            sig = " ".join(sig.split())
        else:
            sig = signature(source, sym["def_byte"], None, sym["end_byte"])
        symbols.append({
            "name": sym["name"],
            "path": path,
            "kind": sym["kind"],
            "parent": last_index.get(parent_q) if parent_q else None,
            "start_byte": sym["start_byte"],
            "end_byte": sym["end_byte"],
            "def_byte": sym["def_byte"],
            "start_line": sym["start_line"],
            "end_line": sym["end_line"],
            "signature": sig,
            "docstring": sym.get("docstring"),
        })
        last_index[q] = len(symbols) - 1
    return {"symbols": symbols, "imports": raw["imports"], "prefix": module,
            "too_deep": raw.get("too_deep", False)}


LANGUAGE = Language(
    name="python",
    extensions=(".py",),
    shebangs=("python", "pypy"),
    grammar="python",
    extract=extract,
)
