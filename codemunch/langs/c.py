"""C. Rules shared with C++ and GLSL live in `_cfamily`.

`.h` headers are parsed as C++ (see `cpp`), since the C++ grammar
reads C headers as well.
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

LANGUAGE = Language(name="c", extensions=(".c",), grammar="c", spec=SPEC)
