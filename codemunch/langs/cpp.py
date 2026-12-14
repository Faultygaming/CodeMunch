"""C++, including all `.h` headers. Rules live in `_cfamily`.

Namespaces are containers; an anonymous one is the segment
`(anonymous)`. `extern "C"` blocks and preprocessor conditionals add
no segment. A template takes the range of its `template <...>` line.
Out-of-line `Foo::bar` definitions get the path `Foo.bar` and the
kind method, even when `Foo` is a namespace.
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
    name="cpp",
    extensions=(".cc", ".cpp", ".cxx", ".c++", ".h", ".hh", ".hpp", ".hxx",
                ".C", ".H", ".inl", ".ipp", ".tpp"),
    grammar="cpp",
    spec=SPEC,
)
