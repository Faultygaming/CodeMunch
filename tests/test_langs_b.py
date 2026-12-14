"""C, C++, GLSL, CMake and Make details the golden lists don't cover."""
from pathlib import Path

import pytest

from codemunch.langs import detect, extract_file

LANGS = Path(__file__).parent / "fixtures" / "langs"


def _by_path(name):
    path = LANGS / name
    data = path.read_bytes()
    out = extract_file(detect(path.name, data[:256]), data, path.name)
    syms = {s["path"] + (f"#{s['ordinal']}" if s["ordinal"] > 1 else ""): s
            for s in out["symbols"]}
    return data, syms, [(i["module"], i["symbol"]) for i in out["imports"]]


def _extract(lang_file: str, code: str):
    data = code.encode()
    out = extract_file(detect(lang_file, data[:256]), data, lang_file)
    return {s["path"] + (f"#{s['ordinal']}" if s["ordinal"] > 1 else ""): s
            for s in out["symbols"]}


@pytest.mark.parametrize("name,lang", [
    ("a.c", "c"), ("a.h", "cpp"), ("a.H", "cpp"), ("a.hpp", "cpp"),
    ("a.hh", "cpp"), ("a.cc", "cpp"), ("a.cxx", "cpp"), ("a.inl", "cpp"),
    ("a.vert", "glsl"), ("a.frag", "glsl"), ("a.comp", "glsl"),
    ("a.geom", "glsl"), ("a.tesc", "glsl"), ("a.tese", "glsl"),
    ("a.glsl", "glsl"), ("CMakeLists.txt", "cmake"), ("x.cmake", "cmake"),
    ("Makefile", "make"), ("GNUmakefile", "make"), ("rules.mk", "make"),
])
def test_detection(name, lang):
    assert detect(name).name == lang


def test_c_details():
    data, syms, imports = _by_path("c/ringbuf.c")
    # Function returning a function pointer: the name is three levels down.
    assert syms["ring_pick"]["kind"] == "function"
    # A function pointer variable is not a function.
    assert "ring_hook" not in syms
    assert "ring_debug" not in syms
    assert syms["ring_len"]["kind"] == "declaration"
    assert syms["ring_len#2"]["kind"] == "function"
    assert syms["ring_names"]["kind"] == "declaration"
    assert syms["ring_push"]["docstring"] == "Push one byte; returns 0 when full."
    assert syms["ring_t"]["docstring"] == (
        "One buffer; head and tail wrap at RING_CAP.")
    assert syms["ring_log"]["start_line"] == 45
    assert syms["ring_log#2"]["start_line"] == 47
    assert imports == [("stddef.h", None), ("ringbuf.h", None)]


def test_cpp_header_details():
    data, syms, imports = _by_path("cpp/shapes.hpp")
    # Declared between the split `#ifdef __cplusplus` / `extern "C" {` lines.
    assert syms["shapes_count"]["kind"] == "declaration"
    shape = syms["geo.Shape"]
    assert shape["kind"] == "class"
    assert shape["docstring"] == "Base type for every drawable shape."
    assert syms["geo.Shape.area"]["kind"] == "declaration"
    assert syms["geo.Shape.~Shape"]["kind"] == "declaration"
    assert syms["geo.Shape.operator bool"]["kind"] == "declaration"
    assert syms["geo.Shape.kMaxSides"]["kind"] == "constant"
    assert syms["geo.Shape.Bounds"]["kind"] == "struct"
    assert syms["geo.Shape.dump"]["kind"] == "declaration"
    assert "geo.Shape.id_" not in syms
    assert syms["geo.Box.set"]["kind"] == "method"
    # A template starts at its `template <...>` line.
    clamp = syms["geo.clamp"]
    assert data[clamp["start_byte"]:].startswith(b"template <typename T>")
    assert clamp["signature"] == "T clamp(T v, T lo, T hi)"
    assert syms["geo.detail.math.square"]["kind"] == "function"
    assert imports == [("string", None), ("vector", None)]


def test_cpp_source_details():
    data, syms, _ = _by_path("cpp/shapes.cpp")
    assert syms["(anonymous).bump"]["kind"] == "function"
    assert syms["geo.Shape.Shape"]["kind"] == "method"
    label = syms["geo.Shape.label"]
    assert label["kind"] == "method"
    assert label["name"] == "label"
    assert label["docstring"] == "Label text, or a fixed name."
    assert syms["geo.Box.get"]["kind"] == "method"
    assert syms["geo.total_area"]["kind"] == "function"
    assert syms["geo.detail.math.reset"]["kind"] == "method"
    # `extern "C"` in front of a single definition is part of its range.
    sc = syms["shapes_count"]
    assert data[sc["start_byte"]:].startswith(b'extern "C" int')
    assert data[sc["def_byte"]:].startswith(b"int shapes_count")
    assert [syms[k]["start_line"] for k in
            ("platform_tag", "platform_tag#2", "platform_tag#3")] == [37, 39, 41]


def test_cpp_qualified_lookup_ids():
    syms = _extract("w.cpp", "struct W { void f(); };\nvoid W::f() {}\n")
    assert syms["W.f"]["kind"] == "declaration"
    assert syms["W.f#2"]["kind"] == "method"
    assert syms["W.f#2"]["parent"] is None


def test_glsl_details():
    _, syms, _ = _by_path("glsl/lit.frag")
    assert syms["uAlbedo"]["kind"] == "declaration"
    assert syms["vNormal"]["kind"] == "declaration"
    assert syms["Lighting"]["kind"] == "struct"
    assert syms["GAMMA"]["kind"] == "constant"
    assert syms["lambert"]["kind"] == "declaration"
    assert syms["lambert#2"]["kind"] == "function"
    assert syms["lambert"]["docstring"] == "Lambert term, clamped to zero."


def test_cmake_details():
    _, syms, imports = _by_path("cmake/CMakeLists.txt")
    tool = syms["demo_add_tool"]
    assert tool["docstring"] == "Adds an executable with the shared warning flags."
    assert tool["signature"] == "function(demo_add_tool name)"
    assert syms["demo_option"]["kind"] == "macro"
    assert syms["demo_bundle"]["kind"] == "function"
    assert imports == [
        ("CTest", None),
        ("${CMAKE_CURRENT_LIST_DIR}/cmake/Warnings.cmake", None),
    ]


def test_make_details():
    data, syms, imports = _by_path("make/Makefile")
    assert ".PHONY" not in syms
    assert syms["check"]["signature"] == "check lint: demo"
    assert syms["all"]["docstring"] == "Default target."
    assert syms["PREFIX"]["start_line"] == syms["PREFIX"]["end_line"] == 4
    usage = syms["USAGE"]
    assert data[usage["start_byte"]:usage["end_byte"]].endswith(b"endef")
    assert syms["EXE#2"]["kind"] == "constant"
    assert imports == [("config.mk", None)]
