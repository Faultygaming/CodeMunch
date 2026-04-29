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
