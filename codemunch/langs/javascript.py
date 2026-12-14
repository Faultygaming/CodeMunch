"""JavaScript, JSX included. Same rules as `typescript.py`."""
from __future__ import annotations

from codemunch.engine import Language
from codemunch.langs.typescript import extractor

LANGUAGE = Language(
    name="javascript",
    extensions=(".js", ".mjs", ".cjs", ".jsx"),
    shebangs=("node",),
    grammar="javascript",
    extract=extractor("javascript"),
)
