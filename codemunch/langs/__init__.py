"""Language registry. Each module in this package adds one language.

A module defines `LANGUAGE = Language(...)` (or a list in `LANGUAGES`);
nothing else needs editing. Fields of `codemunch.engine.Language`:

  name        language id stored per file, e.g. "rust"
  extensions  e.g. (".rs",); matched case-sensitively, then lowercased
  filenames   exact basenames, e.g. ("Makefile",)
  shebangs    interpreter names with version digits stripped, e.g.
              ("bash", "sh") matches `#!/usr/bin/env -S bash -e`
  grammar     tree-sitter-language-pack name; the socket tripwire test
              loads every grammar listed here
  spec        a `codemunch.engine.Spec` for the table-driven walker, or
  extract     fn(source: bytes, rel_path: str) -> dict, for languages
              the walker can't handle (no grammar, computed ranges)

`extract` returns {"symbols": [...], "imports": [...], "prefix": str|None}.
Each symbol: name, path (dot-joined names from the file's top level),
kind, start_byte, end_byte, def_byte (where the signature starts, after
decorators, attributes and doc comments), start_line, end_line (1-based,
inclusive), signature, docstring, and parent (index of the parent in the
same list, parents first). Each import: module, symbol, alias, line.
The registry adds ordinal and qualified (prefix + "." + path).

Kinds: function, method, class, struct, enum, interface, trait, impl,
module, namespace, object, record, constant, type, macro, declaration,
section, patch, patch_file, job, key.

`rust.py`, `java.py` and `shell.py` are the worked examples of a spec;
`python.py` wraps a custom extractor.
"""
from __future__ import annotations
import importlib
import os
import pkgutil
import re
from functools import lru_cache

from codemunch import engine
from codemunch.redact import mode_for, redact
from codemunch.engine import Language
from codemunch.ident import finalize

_VERSION_SUFFIX = re.compile(r"[\d.]+$")


class _Registry:
    def __init__(self, languages: list[Language]):
        self.by_name: dict[str, Language] = {}
        self.by_ext: dict[str, Language] = {}
        self.by_filename: dict[str, Language] = {}
        self.by_shebang: dict[str, Language] = {}
        for lang in languages:
            if (lang.spec is None) == (lang.extract is None):
                raise ValueError(f"{lang.name}: set exactly one of spec, extract")
            if lang.spec is not None and not lang.grammar:
                raise ValueError(f"{lang.name}: a spec needs a grammar")
            self._claim(self.by_name, lang.name, lang, "name")
            for ext in lang.extensions:
                self._claim(self.by_ext, ext, lang, "extension")
            for fn in lang.filenames:
                self._claim(self.by_filename, fn, lang, "filename")
            for interp in lang.shebangs:
                self._claim(self.by_shebang, interp, lang, "shebang")

    @staticmethod
    def _claim(table: dict, key: str, lang: Language, what: str) -> None:
        if key in table:
            raise ValueError(
                f"{what} {key!r} claimed by {table[key].name} and {lang.name}")
        table[key] = lang


@lru_cache(maxsize=None)
def registry() -> _Registry:
    found: list[Language] = []
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
        mod = importlib.import_module(f"{__name__}.{info.name}")
        if hasattr(mod, "LANGUAGE"):
            found.append(mod.LANGUAGE)
        found.extend(getattr(mod, "LANGUAGES", ()))
    return _Registry(found)


def all_languages() -> list[Language]:
    return list(registry().by_name.values())


def shebang_interpreter(head: bytes) -> str | None:
    """Interpreter named by a `#!` line, version digits stripped."""
    if not head.startswith(b"#!"):
        return None
    line = head[2:].split(b"\n", 1)[0].decode("utf-8", errors="replace")
    parts = line.split()
    if not parts:
        return None
    prog = parts[0].rsplit("/", 1)[-1]
    args = parts[1:]
    if prog == "env":
        while args and (args[0].startswith("-") or "=" in args[0]):
            opt = args.pop(0)
            if opt in ("-u", "-C", "--unset", "--chdir") and args:
                args.pop(0)
        if not args:
            return None
        prog = args[0].rsplit("/", 1)[-1]
    return _VERSION_SUFFIX.sub("", prog) or None


def detect(rel_path: str, head: bytes = b"") -> Language | None:
    """Language by file name, then extension, then shebang."""
    reg = registry()
    base = rel_path.rsplit("/", 1)[-1]
    lang = reg.by_filename.get(base)
    if lang is not None:
        return lang
    ext = os.path.splitext(base)[1]
    if ext:
        lang = reg.by_ext.get(ext) or reg.by_ext.get(ext.lower())
        if lang is not None:
            return lang
    interp = shebang_interpreter(head)
    return reg.by_shebang.get(interp) if interp else None


def extract_file(lang: Language, source: bytes, rel_path: str) -> dict:
    """Symbols (with ordinal and qualified) and imports for one file."""
    if lang.extract is not None:
        raw = lang.extract(source, rel_path)
    else:
        raw = engine.extract(lang.grammar, lang.spec, source, rel_path)
    symbols = raw.get("symbols", [])
    # Signatures and docstrings are stored, so they are redacted here,
    # before the cut: a cut can split a secret from its key.
    mode = mode_for(lang.name, rel_path)
    for sym in symbols:
        sym.setdefault("def_byte", sym["start_byte"])
        sym.setdefault("parent", None)
        for field, limit in (("signature", engine.SIGNATURE_MAX),
                             ("docstring", engine.DOC_MAX)):
            text = sym.get(field)
            sym[field] = redact(text, mode)[:limit] or None if text else None
    finalize(symbols, raw.get("prefix"))
    out = {"symbols": symbols, "imports": raw.get("imports", [])}
    if raw.get("too_deep"):
        out["too_deep"] = True
    return out
