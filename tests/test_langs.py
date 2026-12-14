"""Per-language golden symbol lists and extractor invariants.

Every registered language needs a folder tests/fixtures/langs/<name>/
with at least one source file and a `<file>.golden` next to it: one
line per symbol, `<kind> <path>[#<ordinal>]`, in document order.
"""
from pathlib import Path

import pytest

from codemunch.langs import all_languages, detect, extract_file

LANGS = Path(__file__).parent / "fixtures" / "langs"
FIXTURES = sorted(p for p in LANGS.glob("*/*")
                  if p.is_file() and p.suffix != ".golden")


def _extract(path: Path):
    data = path.read_bytes()
    lang = detect(path.name, data[:256])
    assert lang is not None, f"{path.name}: no language detected"
    return data, lang, extract_file(lang, data, path.name)


def _golden_lines(symbols) -> list[str]:
    return [f"{s['kind']} {s['path']}"
            + (f"#{s['ordinal']}" if s["ordinal"] > 1 else "")
            for s in symbols]


def test_every_language_has_a_fixture():
    have = {p.parent.name for p in FIXTURES}
    missing = sorted(lang.name for lang in all_languages()
                     if lang.name not in have)
    assert not missing, f"no fixture under {LANGS} for: {missing}"


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.name)
def test_golden(path):
    _, lang, out = _extract(path)
    assert lang.name == path.parent.name
    got = _golden_lines(out["symbols"])
    golden = Path(str(path) + ".golden")
    want = golden.read_text().splitlines() if golden.exists() else None
    assert got == want, "actual list:\n" + "\n".join(got)


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.name)
def test_invariants(path):
    data, _, out = _extract(path)
    syms = out["symbols"]
    for i, s in enumerate(syms):
        where = f"{path.name}: {s['path']}"
        assert s["start_byte"] <= s["def_byte"] < s["end_byte"] <= len(data), where
        assert s["start_line"] == data.count(b"\n", 0, s["start_byte"]) + 1, where
        assert s["start_line"] <= s["end_line"], where
        first_token = s["signature"].split()[0]
        assert data[s["def_byte"]:].decode().startswith(first_token), where
        if s["parent"] is not None:
            parent = syms[s["parent"]]
            assert s["parent"] < i, where
            assert s["path"].startswith(parent["path"] + "."), where
            assert parent["start_byte"] <= s["start_byte"], where
            assert s["end_byte"] <= parent["end_byte"], where
        assert s["path"].split(".")[-1] == s["name"] or "." in s["name"], where


def _by_path(name):
    _, _, out = _extract(LANGS / name)
    return {s["path"] + (f"#{s['ordinal']}" if s["ordinal"] > 1 else ""): s
            for s in out["symbols"]}, out["imports"]


def _imports(imports):
    return [(i["module"], i.get("symbol"), i.get("alias")) for i in imports]


def test_rust_details():
    syms, imports = _by_path("rust/geometry.rs")
    assert syms["Point"]["docstring"] == "A point on the plane."
    assert syms["Point"]["signature"] == "pub struct Point"
    assert syms["Meters"]["signature"] == "pub struct Meters(pub f64);"
    assert syms["platform_name"]["start_line"] == 32  # the #[cfg] line
    assert syms["Point.norm"]["docstring"] is None
    assert syms["From for Meters"]["signature"] == (
        "impl<T: Into<f64>> From<T> for Meters where T: Copy,")
    assert syms["Point.new"]["qualified"] == "Point.new"
    assert _imports(imports) == [
        ("std::collections", "HashMap", None),
        ("std::fmt", "self", None),
        ("std::fmt", "Display", "Show"),
        ("crate::units", "*", None),
        ("serde", None, None),
    ]


def test_java_details():
    syms, imports = _by_path("java/Inventory.java")
    inv = syms["Inventory"]
    assert inv["qualified"] == "org.example.store.Inventory"
    assert inv["docstring"] == "Tracks items on shelves."
    assert inv["signature"].startswith('@SuppressWarnings("unused") public class')
    assert syms["Inventory.size#2"]["signature"] == "public int size(String shelf)"
    assert syms["Inventory.compareTo"]["signature"].startswith("@Override")
    assert _imports(imports) == [
        ("java.util", "List", None),
        ("java.util", "Map", None),
        ("java.util.Objects", "requireNonNull", None),
        ("java.util.function", "*", None),
    ]


def test_shell_details():
    syms, imports = _by_path("shell/deploy.sh")
    assert syms["copy_one"]["docstring"] == "Copies one file.\nTakes the file name."
    assert syms["cleanup"]["docstring"] is None
    data = (LANGS / "shell/deploy.sh").read_bytes()
    bundle = syms["BUNDLE_NAME"]
    assert data[bundle["start_byte"]:bundle["end_byte"]] == b'export BUNDLE_NAME="bundle"'
    assert "lowercase_value" not in syms
    assert _imports(imports) == [("./common.sh", None, None),
                                 ("$HOME/.config/fixture.sh", None, None)]


def test_python_details():
    syms, imports = _by_path("python/report.py")
    assert syms["Report.title#2"]["parent"] == list(syms).index("Report")
    assert syms["PAGE_SIZE"]["signature"] == "PAGE_SIZE = 20"
    assert syms["render"]["qualified"] == "report.render"
