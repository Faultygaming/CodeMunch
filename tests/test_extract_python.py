from pathlib import Path
from codemunch.python_extract import extract_python

FIXTURE = Path(__file__).parent / "fixtures" / "sample_repo"


def test_extracts_module_function():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    names = {s["name"]: s for s in result["symbols"]}
    assert "compute" in names
    fn = names["compute"]
    assert fn["kind"] == "function"
    assert fn["qualified"] == "pkg.core.compute"
    assert fn["signature"].startswith("def compute(")


def test_extracts_class():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    names = {s["name"]: s for s in result["symbols"]}
    assert "Calculator" in names
    cls = names["Calculator"]
    assert cls["kind"] == "class"
    assert cls["qualified"] == "pkg.core.Calculator"
    assert cls["signature"].startswith("class Calculator")


def test_extracts_methods_with_parent():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    by_qualified = {s["qualified"]: s for s in result["symbols"]}
    assert "pkg.core.Calculator.add" in by_qualified
    method = by_qualified["pkg.core.Calculator.add"]
    assert method["kind"] == "method"
    # parent should be Calculator (resolved by indexer; here just check it's not None)
    assert method["parent_qualified"] == "pkg.core.Calculator"


def test_extracts_classmethod():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    by_q = {s["qualified"]: s for s in result["symbols"]}
    assert "pkg.core.Calculator.from_string" in by_q
    assert by_q["pkg.core.Calculator.from_string"]["kind"] == "method"


def test_extracts_async_function():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    by_q = {s["qualified"]: s for s in result["symbols"]}
    assert "pkg.core.fetch_async" in by_q


def test_extracts_nested_class():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    by_q = {s["qualified"]: s for s in result["symbols"]}
    assert "pkg.core.Calculator.Inner" in by_q
    assert by_q["pkg.core.Calculator.Inner"]["kind"] == "class"


def test_decorator_extends_start_line():
    src = (
        b"@staticmethod\n"
        b"def standalone_decorated(value):\n"
        b"    return value\n"
    )
    result = extract_python(src, module_qualname="m")
    sym = result["symbols"][0]
    # start_line should be 1 (the decorator line) when include_decorators=True
    assert sym["start_line"] == 1


def test_extracts_module_level_constants():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    by_q = {s["qualified"]: s for s in result["symbols"]}
    assert "pkg.core.DEFAULT_LIMIT" in by_q
    assert by_q["pkg.core.DEFAULT_LIMIT"]["kind"] == "constant"
    assert "pkg.core.PI" in by_q


def test_local_assignments_not_extracted():
    src = b"def f():\n    LOCAL = 1\n    return LOCAL\n"
    result = extract_python(src, module_qualname="m")
    consts = [s for s in result["symbols"] if s["kind"] == "constant"]
    assert consts == []


def test_extracts_plain_import():
    src = b"import json\nimport os.path as path_mod\n"
    result = extract_python(src, module_qualname="m")
    imports = result["imports"]
    by_module = {(i["module"], i["alias"]): i for i in imports}
    assert ("json", None) in by_module
    assert ("os.path", "path_mod") in by_module


def test_extracts_from_import():
    src = b"from foo import bar\nfrom foo import bar as baz\n"
    result = extract_python(src, module_qualname="m")
    imports = [(i["module"], i["symbol"], i["alias"]) for i in result["imports"]]
    assert ("foo", "bar", None) in imports
    assert ("foo", "bar", "baz") in imports


def test_extracts_relative_import():
    src = b"from . import sibling\nfrom ..pkg import x\n"
    result = extract_python(src, module_qualname="m")
    modules = [i["module"] for i in result["imports"]]
    assert "." in modules
    assert "..pkg" in modules


def test_extracts_docstring_function():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    by_q = {s["qualified"]: s for s in result["symbols"]}
    assert by_q["pkg.core.compute"]["docstring"] == "Return the sum of x and y."


def test_extracts_docstring_class():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    by_q = {s["qualified"]: s for s in result["symbols"]}
    assert by_q["pkg.core.Calculator"]["docstring"] == "A simple calculator."


def test_docstring_truncated_to_500():
    long_doc = "x" * 1000
    src = f'def f():\n    """{long_doc}"""\n    pass\n'.encode()
    from codemunch.langs import detect, extract_file
    result = extract_file(detect("m.py"), src, "m.py")
    assert len(result["symbols"][0]["docstring"]) == 500


def test_definitions_under_if_try_with_are_kept():
    from codemunch.langs import detect, extract_file
    src = (b'import sys\nif sys.platform == "win32":\n    def home(): pass\n'
           b"else:\n    def home(): pass\ntry:\n    from fast import speed\n"
           b"except ImportError:\n    def speed(): pass\nclass K:\n"
           b"    if True:\n        def m(self): pass\n"
           b'with open("x") as f:\n    X = 1\n'
           b"def f():\n    if 1:\n        def inner(): pass\n")
    out = extract_file(detect("m.py"), src, "m.py")
    assert [(s["kind"], s["path"], s["ordinal"]) for s in out["symbols"]] == [
        ("function", "home", 1), ("function", "home", 2),
        ("function", "speed", 1), ("class", "K", 1), ("method", "K.m", 1),
        ("constant", "X", 1), ("function", "f", 1)]
    assert ("fast", "speed") in [(i["module"], i.get("symbol"))
                                 for i in out["imports"]]


def test_main_guard_assignments_are_not_constants():
    from codemunch.langs import detect, extract_file
    src = (b"LIMIT = 3\ndef main(): pass\n"
           b'if __name__ == "__main__":\n    parser = make()\n'
           b"    result = main()\n    def helper(): pass\n"
           b"else:\n    MODE = 1\n"
           b"if '__main__' == __name__:\n    args = 1\n")
    out = extract_file(detect("cli.py"), src, "cli.py")
    assert [(s["kind"], s["path"]) for s in out["symbols"]] == [
        ("constant", "LIMIT"), ("function", "main"), ("function", "helper"),
        ("constant", "MODE")]
