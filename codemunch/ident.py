"""Symbol identity: path, ordinal, qualified name and public id.

A symbol's id is `<file>::<path>`, plus `#<ordinal>` when an earlier
symbol in the same file has the same path (Rust cfg twins, Java
overloads, repeated headings).
"""
from __future__ import annotations
import re

_ORDINAL = re.compile(r"(.*)#(\d+)")


def finalize(symbols: list[dict], prefix: str | None) -> list[dict]:
    """Set `ordinal` and `qualified` on extractor output, in place.

    Symbols must be in document order with parents before children.
    """
    seen: dict[str, int] = {}
    for sym in symbols:
        n = seen.get(sym["path"], 0) + 1
        seen[sym["path"]] = n
        sym["ordinal"] = n
        sym["qualified"] = f"{prefix}.{sym['path']}" if prefix else sym["path"]
    return symbols


def make_id(file: str, path: str, ordinal: int) -> str:
    return f"{file}::{path}" + (f"#{ordinal}" if ordinal > 1 else "")


def split_id(text: str) -> tuple[str, list[tuple[str, int]]] | None:
    """Split `file::path[#n]` into the file and (path, ordinal) guesses.

    A path can itself contain `#` (a heading such as "Issue #2"), so the
    literal reading comes second. `::` inside the path reads as `.`.
    """
    if "::" not in text:
        return None
    file, raw = text.split("::", 1)
    guesses = []
    # Headings and patch subjects can hold a literal `::`; try them last.
    for rest in dict.fromkeys((raw.replace("::", "."), raw)):
        m = _ORDINAL.fullmatch(rest)
        if m:
            guesses.append((m.group(1), int(m.group(2))))
        guesses.append((rest, 1))
    return file, guesses
