"""Parse time limit, nesting limit and per-file parse status."""
import pytest

import codemunch.indexer as indexer_mod
from codemunch import engine
from codemunch.indexer import Indexer
from codemunch.langs import detect, extract_file
from codemunch.query import Query

KOTLIN = b"class Box {\n    fun open() {}\n}\n"
# Prose the Kotlin grammar cannot read; its error recovery is slow.
PROSE = b"".join(b"The quick brown fox (%d) jumps; over {the} lazy dog.\n" % i
                 for i in range(1500))


def _repo(tmp_path, files):
    (tmp_path / ".git").mkdir()
    for rel, data in files.items():
        (tmp_path / rel).write_bytes(data)
    return tmp_path


def test_parse_over_the_limit_raises(monkeypatch):
    monkeypatch.setattr(engine, "PARSE_BASE_S", 0.0)
    monkeypatch.setattr(engine, "PARSE_PER_KIB_S", 0.0)
    with pytest.raises(engine.ParseTimeout):
        engine.parse("kotlin", PROSE)


def test_parser_is_reset_after_a_timeout(monkeypatch):
    monkeypatch.setattr(engine, "PARSE_BASE_S", 0.0)
    monkeypatch.setattr(engine, "PARSE_PER_KIB_S", 0.0)
    with pytest.raises(engine.ParseTimeout):
        engine.parse("kotlin", PROSE)
    monkeypatch.undo()
    out = extract_file(detect("Box.kt"), KOTLIN, "Box.kt")
    assert [s["path"] for s in out["symbols"]] == ["Box", "Box.open"]


def test_timed_out_file_is_listed_and_still_searchable(tmp_path, monkeypatch):
    repo = _repo(tmp_path, {"Notes.kt": PROSE + b"needle\n", "Box.kt": KOTLIN})
    real_parse = engine.parse

    def slow_for_notes(grammar, source):
        if b"needle" in source:
            raise engine.ParseTimeout("synthetic")
        return real_parse(grammar, source)

    monkeypatch.setattr(engine, "parse", slow_for_notes)
    Indexer(repo).reindex()
    q = Query(repo)
    status = q.index_status()
    problems = status["parse_problems"]
    assert problems["count"] == 1
    assert problems["by_status"] == {"parse_timeout": 1}
    assert problems["files"][0]["file"] == "Notes.kt"
    assert [r["file"] for r in q.find_references("needle")] == ["Notes.kt"]
    assert q.search_symbols("open")[0]["id"] == "Box.kt::Box.open"

    monkeypatch.undo()
    stats = Indexer(repo).reindex()
    assert stats["indexed"] == 1
    assert "parse_problems" not in Query(repo).index_status()


def test_failed_extraction_is_listed(tmp_path, monkeypatch):
    repo = _repo(tmp_path, {"a.py": b"def alpha():\n    pass\n"})

    def boom(lang, data, rel):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(indexer_mod, "extract_file", boom)
    Indexer(repo).reindex()
    problems = Query(repo).index_status()["parse_problems"]
    assert problems["by_status"] == {"parse_failed": 1}
    assert problems["files"][0]["detail"] == "RuntimeError: synthetic failure"


def test_deep_nesting_is_cut_not_dropped(tmp_path):
    depth = engine.MAX_DEPTH + 300
    src = b"namespace n { " * depth + b"}" * depth + b"\nint top() { return 0; }\n"
    repo = _repo(tmp_path, {"deep.cpp": src})
    Indexer(repo).reindex()
    q = Query(repo)
    problems = q.index_status()["parse_problems"]
    assert problems["by_status"] == {"too_deep": 1}
    assert q.search_symbols("top")[0]["id"] == "deep.cpp::top"
    assert q.index_status()["symbol_count"] > engine.MAX_DEPTH // 2


def test_clean_repo_has_no_parse_problems(tmp_path):
    repo = _repo(tmp_path, {"Box.kt": KOTLIN})
    Indexer(repo).reindex()
    assert "parse_problems" not in Query(repo).index_status()


@pytest.mark.parametrize("grammar", ["python", "rust", "kotlin"])
def test_callable_parse_matches_bytes_parse(grammar):
    # Multi-byte characters straddle the reader's chunk boundaries.
    line = "// naïve ünïcödé ✓ — text that crosses chunks\n"
    src = (line * 200).encode() + b"fn_x = 1\n"
    tree = engine.parse(grammar, src)
    assert tree.root_node.text == src
    assert str(tree.root_node) == str(engine.parser_for(grammar).parse(src).root_node)
    last = tree.root_node.children[-1]
    assert last.text == src[last.start_byte:last.end_byte]


def test_long_elif_chain_is_not_too_deep():
    branches = "".join(f"#elif LEVEL == {i}\nint f{i}(void);\n" for i in range(1, 300))
    src = f"#if LEVEL == 0\nint f0(void);\n{branches}#else\nint last(void);\n#endif\n"
    out = extract_file(detect("levels.h"), src.encode(), "levels.h")
    assert not out.get("too_deep")
    assert len(out["symbols"]) == 301


def test_deep_python_classes_are_marked_too_deep():
    depth = engine.MAX_DEPTH + 50
    src = "".join("    " * i + f"class C{i}:\n" for i in range(depth))
    src += "    " * depth + "pass\n"
    out = extract_file(detect("deep.py"), src.encode(), "deep.py")
    assert out.get("too_deep") is True
    assert len(out["symbols"]) == engine.MAX_DEPTH + 1
