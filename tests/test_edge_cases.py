"""Lookup, notes, refresh and truncation edge cases."""
import os

import codemunch.indexer as indexer_mod
import codemunch.query as query_mod
from codemunch.indexer import Indexer
from codemunch.langs import detect
from codemunch.query import Query


def _repo(tmp_path, files):
    (tmp_path / ".git").mkdir(exist_ok=True)
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return tmp_path


def test_type_member_still_resolves_when_a_file_has_the_type_name(tmp_path):
    repo = _repo(tmp_path, {
        "Box": "#!/bin/sh\necho box\n",
        "box.py": "class Box:\n    def make(self):\n        return 1\n",
    })
    got = Query(repo).get_symbol_source("Box::make")
    assert got["id"] == "box.py::Box.make"


def test_upper_case_c_extension_is_cpp():
    assert detect("legacy/widget.C").name == "cpp"
    assert detect("legacy/widget.c").name == "c"


def test_notes_for_out_of_line_method(tmp_path):
    repo = _repo(tmp_path, {
        "gauge.cpp": "int Gauge::read() {\n    return 1;\n}\n",
        "NOTES.md": "# Notes\n\n## Gauge\n\nCall `read` once per frame.\n",
    })
    got = Query(repo).get_symbol_source("Gauge::read", file="gauge.cpp")
    assert got["kind"] == "method"
    assert [n["text"] for n in got["notes"]] == ["Call `read` once per frame."]


def test_notes_for_cpp_methods_in_a_namespace(tmp_path):
    repo = _repo(tmp_path, {
        "widget.hpp": "namespace ui {\nclass Widget {\n    void draw() const;\n"
                      "};\n}\n",
        "widget.cpp": "namespace ui {\nvoid Widget::draw() const {}\n}\n",
        "NOTES.md": "# Notes\n\n## Widget\n\n`draw` renders.\n",
    })
    q = Query(repo)
    for file in ("widget.cpp", "widget.hpp"):
        got = q.get_symbol_source("ui.Widget.draw", file=file)
        assert [n["text"] for n in got["notes"]] == ["`draw` renders."], file


def test_notes_for_rust_trait_impl_method(tmp_path):
    repo = _repo(tmp_path, {
        "p.rs": "struct Point;\nimpl Display for Point {\n"
                "    fn fmt(&self) {}\n}\n",
        "NOTES.md": "# Point\n\n`fmt` prints x and y.\n",
    })
    got = Query(repo).get_symbol_source("Display for Point.fmt")
    assert [n["text"] for n in got["notes"]] == ["`fmt` prints x and y."]


def test_nested_note_sections_listed_once(tmp_path):
    repo = _repo(tmp_path, {
        "db.py": "class Db:\n    pass\n",
        "NOTES.md": "# Db\n\nOuter.\n\n## Db\n\nInner.\n\n# Other\n\n## Db\n\nThird.\n",
    })
    q = Query(repo)
    got = q.get_symbol_source("Db", file="db.py")
    assert got["notes"] == ["NOTES.md::Db", "NOTES.md::Other.Db"]
    bundle = q.get_context_bundle("Db", file="db.py")
    assert bundle["notes"].count("Inner.") == 1


def test_reference_in_id_follows_an_edit(tmp_path):
    repo = _repo(tmp_path, {
        "m.py": "def first():\n    target()\n\ndef second():\n    pass\n",
    })
    q = Query(repo)
    assert q.find_references("target")[0]["in"] == "m.py::first"
    (repo / "m.py").write_text(
        "def first():\n    pass\n\n\ndef second():\n    target()\n")
    os.utime(repo / "m.py", ns=(1, 1))
    refs = q.find_references("target")
    assert [(r["line"], r["in"]) for r in refs] == [(6, "m.py::second")]


def test_truncated_run_keeps_unreached_rows(tmp_path, monkeypatch):
    repo = _repo(tmp_path, {f"f{i}.py": f"def f{i}():\n    pass\n"
                            for i in range(5)})
    Indexer(repo).reindex()
    monkeypatch.setattr(indexer_mod, "MAX_FILES_PER_REPO", 2)
    stats = Indexer(repo).reindex(force=True)
    assert stats["truncated"] is True and stats["deleted"] == 0
    assert Query(repo).index_status()["file_count"] == 5


def test_repo_outline_is_capped(tmp_path, monkeypatch):
    files = {f"d{i % 3}/f{i}.txt": "x\n" for i in range(30)}
    files["z/last.txt"] = "x\n"
    repo = _repo(tmp_path, files)
    monkeypatch.setattr(query_mod, "OUTLINE_MAX_FILES", 10)
    out = Query(repo).get_repo_outline()
    tree = out["tree"]

    def count(node):
        return len(node["files"]) + sum(count(d) for d in node["subdirs"].values())

    def more(node):
        return node.get("more", 0) + sum(more(d) for d in node["subdirs"].values())

    assert out["truncated"] is True
    assert count(tree) == 10
    assert count(tree) + more(tree) == out["file_count"]
    assert "z" not in tree["subdirs"]


def test_search_reads_double_colon_and_any_language_case(tmp_path):
    import pytest
    repo = _repo(tmp_path, {
        "p.rs": "struct Point;\nimpl Point {\n    fn new() -> Point { Point }\n}\n",
    })
    q = Query(repo)
    assert [s["id"] for s in q.search_symbols("Point::new")] == ["p.rs::Point.new"]
    assert q.search_symbols("new", language="RUST")
    with pytest.raises(ValueError, match="unknown language"):
        q.search_symbols("new", language="rusty")


def test_ambiguity_drops_rows_of_changed_files(tmp_path):
    repo = _repo(tmp_path, {
        "a.py": "def one():\n    pass\n",
        "b.py": "def one():\n    pass\n",
    })
    q = Query(repo)
    assert q.get_symbol_source("one")["ambiguous"] is True
    (repo / "b.py").write_text("def two():\n    pass\n")
    got = q.get_symbol_source("one")
    assert got["id"] == "a.py::one"
    assert got["refreshed"] is True


def test_heading_names_unescape_html_entities():
    from codemunch.langs.markdown import strip_markup
    assert strip_markup("Box&lt;T&gt; and `Vec&amp;`") == "Box<T> and Vec&"
