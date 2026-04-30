"""Source-level guarantee: codemunch package contains no network/subprocess code."""
from pathlib import Path
import re

PKG = Path(__file__).resolve().parent.parent / "codemunch"
FORBIDDEN = [
    re.compile(r"\bimport\s+httpx\b"),
    re.compile(r"\bimport\s+requests\b"),
    re.compile(r"\bimport\s+urllib\b"),
    re.compile(r"\bfrom\s+urllib"),
    re.compile(r"\bimport\s+socket\b"),
    re.compile(r"\bimport\s+subprocess\b"),
    re.compile(r"\bos\.system\("),
    re.compile(r"\bos\.popen\("),
]
ALLOWED_FILES: set[str] = set()


def test_no_forbidden_imports():
    offenders = []
    for py in PKG.rglob("*.py"):
        if py.name in ALLOWED_FILES:
            continue
        text = py.read_text(encoding="utf-8")
        for pat in FORBIDDEN:
            if pat.search(text):
                offenders.append(f"{py.relative_to(PKG)}: {pat.pattern}")
    assert not offenders, "Forbidden imports/calls in package:\n" + "\n".join(offenders)
