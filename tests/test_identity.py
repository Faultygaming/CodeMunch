"""Symbol ids, ordinals and lookup order."""
import sqlite3

import pytest

from codemunch.ident import finalize, make_id, split_id
from codemunch.indexer import Indexer
from codemunch.query import Query

SHAPES = '''\
class Box:
    @property
    def size(self):
        return 1

    @size.setter
    def size(self, value):
        self._size = value


def area():
    return 0
'''

OTHER = '''\
def area():
    return 1
'''

USER = '''\
from a.shapes import area

total = area()
'''


@pytest.fixture
def q(tmp_path):
    repo = tmp_path / "repo"
    for rel, text in {"a/shapes.py": SHAPES, "b/other.py": OTHER,
                      "c/user.py": USER}.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    Indexer(repo).reindex(force=True)
    return Query(repo)


def test_make_and_split_id():
    assert make_id("a.rs", "Foo.new", 1) == "a.rs::Foo.new"
    assert make_id("a.rs", "Foo.new", 2) == "a.rs::Foo.new#2"
    assert split_id("a.rs::Foo::new#2") == ("a.rs", [
        ("Foo.new", 2), ("Foo.new#2", 1), ("Foo::new", 2), ("Foo::new#2", 1)])
    assert split_id("a.rs::Foo.new") == ("a.rs", [("Foo.new", 1)])
    assert split_id("Foo.new") is None


def test_finalize_counts_ordinals_per_path():
    syms = [{"path": "f"}, {"path": "g"}, {"path": "f"}]
    finalize(syms, "pkg")
    assert [s["ordinal"] for s in syms] == [1, 1, 2]
    assert [s["qualified"] for s in syms] == ["pkg.f", "pkg.g", "pkg.f"]
    finalize(syms, None)
    assert syms[2]["qualified"] == "f"


def test_twins_get_ordinals(q):
    outline = q.get_file_outline("a/shapes.py")
    ids = [s["id"] for s in outline["symbols"]]
    assert ids == ["a/shapes.py::Box", "a/shapes.py::Box.size",
                   "a/shapes.py::Box.size#2", "a/shapes.py::area"]


def test_twins_share_parent(q):
    conn = sqlite3.connect(str(q.db_path))
    rows = conn.execute(
        "SELECT p.path FROM symbols s JOIN symbols p ON s.parent_id = p.id "
        "WHERE s.path = 'Box.size'").fetchall()
    conn.close()
    assert rows == [("Box",), ("Box",)]


def test_exact_id(q):
    src = q.get_symbol_source("a/shapes.py::Box.size#2")
    assert src["id"] == "a/shapes.py::Box.size#2"
    assert "self._size = value" in src["source"]
    first = q.get_symbol_source("a/shapes.py::Box::size")
    assert "return 1" in first["source"]


def test_exact_qualified(q):
    src = q.get_symbol_source("a.shapes.area")
    assert src["id"] == "a/shapes.py::area"
    assert src["name"] == "area"


def test_ambiguous_name(q):
    res = q.get_symbol_source("area")
    assert res["ambiguous"] is True
    assert [m["id"] for m in res["matches"]] == ["a/shapes.py::area",
                                                 "b/other.py::area"]
    for m in res["matches"]:
        assert set(m) == {"id", "kind", "file", "lines",
                          "signature"}


def test_ambiguous_twins(q):
    res = q.get_symbol_source("Box::size")
    assert [m["id"] for m in res["matches"]] == ["a/shapes.py::Box.size",
                                                 "a/shapes.py::Box.size#2"]


def test_file_narrows(q):
    src = q.get_symbol_source("area", file="b/other.py")
    assert src["id"] == "b/other.py::area"
    assert q.get_symbol_source("b/other.py::area")["id"] == "b/other.py::area"


def test_suffix_match(q):
    assert q.get_symbol_source("shapes.Box")["id"] == "a/shapes.py::Box"


def test_unknown(q):
    assert q.get_symbol_source("nope") is None
    assert q.get_symbol_source("a/shapes.py::nope") is None


def test_include_decorators_false(q):
    src = q.get_symbol_source("a/shapes.py::Box.size#2",
                              include_decorators=False)
    assert src["source"].startswith("def size(self, value)")
    assert src["start_line"] == 7


def test_context_bundle_ambiguous_and_by_name(q):
    assert q.get_context_bundle("area")["ambiguous"] is True
    bundle = q.get_context_bundle("a/shapes.py::area")
    assert any(c["file"] == "c/user.py" for c in bundle["callers"])


CTOR_FILES = {
    "src/Store.java": (
        "package shop;\n\npublic class Store {\n    public Store() {}\n"
        "    public Store(int n) {}\n    static class Entry {\n"
        "        Entry() {}\n    }\n}\n"),
    "src/widget.hpp": (
        "namespace ui {\nclass Widget {\npublic:\n    Widget();\n"
        "    void draw() const;\n};\n}\n"),
    "src/widget.cpp": (
        '#include "widget.hpp"\nnamespace ui {\nWidget::Widget() {}\n'
        "void Widget::draw() const {}\n}\n"),
    "src/Cage.kt": (
        "package zoo\n\nclass Cage(val n: Int) {\n"
        "    constructor() : this(1) {}\n}\n"),
}


@pytest.fixture
def ctor_q(tmp_path):
    repo = tmp_path / "repo"
    for rel, text in CTOR_FILES.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    Indexer(repo).reindex(force=True)
    return Query(repo)


@pytest.mark.parametrize("name,want", [
    ("Store", "src/Store.java::Store"),
    ("Entry", "src/Store.java::Store.Entry"),
    ("Widget", "src/widget.hpp::ui.Widget"),
    ("Cage", "src/Cage.kt::Cage"),
])
def test_class_name_beats_its_constructors(ctor_q, name, want):
    res = ctor_q.get_symbol_source(name)
    assert res.get("id") == want, res


def test_constructors_have_their_own_kind(ctor_q):
    res = ctor_q.get_symbol_source("Store.Store")
    assert res["ambiguous"] is True
    assert {m["kind"] for m in res["matches"]} == {"constructor"}
    assert ctor_q.get_symbol_source("Entry.Entry")["kind"] == "constructor"
    kinds = {s["id"]: s["kind"] for s in ctor_q.search_symbols("Widget")}
    assert kinds["src/widget.cpp::ui.Widget.Widget"] == "constructor"
    assert kinds["src/widget.hpp::ui.Widget.Widget"] == "constructor"
    assert ctor_q.get_symbol_source("Cage.constructor")["kind"] == "constructor"


@pytest.mark.parametrize("name,src,path,kind", [
    ("m.rs", "mod parse {\n    pub fn parse() {}\n}\n", "parse.parse", "function"),
    ("g.cpp", "namespace geo {\nvoid geo() {}\n}\n", "geo.geo", "function"),
    ("w.cpp", "class W {\n    W();\n};\nW::W() {}\n", "W.W", "constructor"),
])
def test_constructor_kind_needs_a_class(tmp_path, name, src, path, kind):
    from codemunch.langs import detect, extract_file
    out = extract_file(detect(name), src.encode(), name)
    assert {s["kind"] for s in out["symbols"] if s["path"] == path} == {kind}


CALLER_FILES = {
    "src/Player.java": (
        "class Player {\n    /** Starts play. */\n    void play() {\n"
        "        play();\n    }\n}\n"),
    "src/Other.java": "class Other {\n    void play() {}\n}\n",
    "src/Game.java": "class Game {\n    void run(Player p) {\n        p.play();\n    }\n}\n",
    "app/Main.kt": "fun main() {\n    Player().play()\n}\n",
    "web/menu.ts": "export function start(p: any) {\n    p.play();\n}\n",
    "ci.yml": "jobs:\n  play:\n    run: make play\n",
    "README.md": "# Game\n\nCall `play()` to play.\n",
    "Parser.ts": "export class Parser {\n    constructor(s: string) {}\n}\n",
    "use.ts": "const p = new Parser(\"x\");\n",
    "deploy.sh": "deploy() {\n    echo go\n}\ndeploy prod\n",
}


@pytest.fixture
def callers_repo(tmp_path):
    for rel, text in CALLER_FILES.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    (tmp_path / ".git").mkdir()
    Indexer(tmp_path).reindex()
    return Query(tmp_path)


def test_context_bundle_callers_rank_code_first(callers_repo):
    q = callers_repo
    bundle = q.get_context_bundle("src/Player.java::Player.play", max_callers=10)
    # Files naming Player, then other code, then docs, call form first.
    # Definitions of other `play` methods are left out.
    assert [(c["file"], c["line"]) for c in bundle["callers"]] == [
        ("src/Game.java", 3), ("app/Main.kt", 2), ("web/menu.ts", 2),
        ("README.md", 3), ("ci.yml", 2), ("ci.yml", 3)]
    first = q.get_context_bundle("src/Player.java::Player.play", max_callers=1)
    assert [c["file"] for c in first["callers"]] == ["src/Game.java"]
    # find_references stays a raw whole-word search.
    refs = {(r["file"], r["line"]) for r in q.find_references("play")}
    assert {("ci.yml", 2), ("ci.yml", 3), ("README.md", 3),
            ("src/Other.java", 2), ("src/Player.java", 2)} <= refs


def test_context_bundle_callers_of_constructor_and_shell_function(callers_repo):
    q = callers_repo
    ctor = q.get_context_bundle("Parser.ts::Parser.constructor")
    assert [(c["file"], c["line"]) for c in ctor["callers"]] == [("use.ts", 1)]
    sh = q.get_context_bundle("deploy.sh::deploy")
    assert [(c["file"], c["line"]) for c in sh["callers"]] == [("deploy.sh", 4)]


def _repo(tmp_path, files):
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    (tmp_path / ".git").mkdir()
    Indexer(tmp_path).reindex()
    return Query(tmp_path)


def test_namespace_function_named_like_its_namespace_is_listed(tmp_path):
    q = _repo(tmp_path, {
        "log.hpp": "namespace ui {\nnamespace log {\nvoid log(const char* m);\n}\n}\n",
        "log.cpp": '#include "log.hpp"\nvoid ui::log::log(const char* m) {\n}\n'})
    found = q.get_symbol_source("log")
    assert found["ambiguous"] is True
    assert "log.cpp::ui.log.log" in [m["id"] for m in found["matches"]]


def test_gone_name_is_looked_up_again(tmp_path):
    q = _repo(tmp_path, {"a.py": "def helper():\n    pass\n",
                         "b.py": "class K:\n    def helper(self):\n        pass\n"})
    assert q.get_symbol_source("helper")["id"] == "a.py::helper"
    (tmp_path / "a.py").unlink()
    found = q.get_symbol_source("helper")
    assert found["id"] == "b.py::K.helper"
    assert found["refreshed"] is True
    # The next hit's file changed too: it is refreshed, not stale.
    q = _repo(tmp_path / "r3", {"a.py": "def helper():\n    pass\n",
                                "b.py": "class K:\n    def helper(self):\n        pass\n"})
    (tmp_path / "r3" / "a.py").unlink()
    (tmp_path / "r3" / "b.py").write_text(
        "X = 1\n\nclass K:\n    def helper(self):\n        pass\n")
    found = q.get_symbol_source("helper")
    assert (found["id"], found["start_line"]) == ("b.py::K.helper", 4)
    assert "stale" not in found
    # An id stays gone.
    q = _repo(tmp_path / "r2", {"a.py": "def helper():\n    pass\n"})
    (tmp_path / "r2" / "a.py").unlink()
    assert q.get_symbol_source("a.py::helper")["gone"] is True


def test_names_stored_with_double_colons(tmp_path):
    q = _repo(tmp_path, {"NOTES.md": "# Widget::draw\n\nRedraws.\n"})
    assert [r["id"] for r in q.search_symbols("Widget::draw")] == [
        "NOTES.md::Widget::draw"]
    assert q.get_symbol_source("Widget::draw")["id"] == "NOTES.md::Widget::draw"
