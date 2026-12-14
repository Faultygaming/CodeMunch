"""GLSL shaders. Rules are the C ones from `_cfamily`.

Top-level `uniform`, `in`, `out`, `buffer` and `shared` variables
are kind declaration; an interface block (`uniform Name { ... }`) is
a struct named by its block name.
"""
from __future__ import annotations

from codemunch.engine import Language, Spec
from codemunch.langs import _cfamily as cf

SPEC = Spec(
    symbols=cf.SYMBOLS,
    transparent=cf.TRANSPARENT,
    chained=cf.CHAINED,
    wrappers=cf.WRAPPERS,
    comments=cf.COMMENTS,
    doc_prefixes=cf.DOC_PREFIXES,
    imports=cf.IMPORTS,
)

LANGUAGE = Language(
    name="glsl",
    extensions=(".glsl", ".vert", ".frag", ".comp", ".geom", ".tesc",
                ".tese"),
    grammar="glsl",
    spec=SPEC,
)
