"""Tests for Query.search_symbols."""
import shutil
from pathlib import Path
import pytest
from codemunch.indexer import Indexer
from codemunch.query import Query

FIXTURE = Path(__file__).parent / "fixtures" / "sample_repo"


@pytest.fixture
def indexed_repo(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    Indexer(repo).reindex(force=True)
    return repo


def test_search_symbols_by_name(indexed_repo):
    q = Query(indexed_repo)
    results = q.search_symbols("compute")
    names = [r["name"] for r in results]
    assert "compute" in names


def test_search_symbols_case_insensitive(indexed_repo):
    q = Query(indexed_repo)
    results = q.search_symbols("CALCULATOR")
    assert any(r["name"] == "Calculator" for r in results)


def test_search_symbols_by_kind(indexed_repo):
    q = Query(indexed_repo)
    results = q.search_symbols("", kind="constant", limit=20)
    kinds = {r["kind"] for r in results}
    assert kinds == {"constant"}


def test_search_symbols_limit_enforced(indexed_repo):
    q = Query(indexed_repo)
    results = q.search_symbols("", limit=2)
    assert len(results) <= 2


def test_search_symbols_hard_cap_500(indexed_repo):
    q = Query(indexed_repo)
    results = q.search_symbols("", limit=10000)
    assert len(results) <= 500


def test_get_symbol_source_returns_exact_bytes(indexed_repo):
    q = Query(indexed_repo)
    src = q.get_symbol_source("pkg.core.compute")
    assert "stale" not in src or src["stale"] is False
    assert "def compute" in src["source"]
    assert "return x + y" in src["source"]
    assert src["file"].endswith("core.py")
    assert src["start_line"] >= 1


def test_get_symbol_source_unknown_returns_none(indexed_repo):
    q = Query(indexed_repo)
    src = q.get_symbol_source("does.not.exist")
    assert src is None


def test_get_symbol_source_refreshes_edited_file(indexed_repo):
    q = Query(indexed_repo)
    core = indexed_repo / "pkg" / "core.py"
    core.write_text("# moved down\n\n" + core.read_text())
    src = q.get_symbol_source("pkg.core.compute")
    assert src["refreshed"] is True
    assert src["source"].startswith("def compute")
    again = q.get_symbol_source("pkg.core.compute")
    assert "refreshed" not in again
    assert again["start_line"] == src["start_line"]


def test_file_outline(indexed_repo):
    q = Query(indexed_repo)
    out = q.get_file_outline("pkg/core.py")
    assert out["file"] == "pkg/core.py"
    assert out["language"] == "python"
    names = {s["name"] for s in out["symbols"]}
    assert "compute" in names
    assert "Calculator" in names
    modules = {i["module"] for i in out["imports"]}
    assert "pkg.utils" in modules


def test_repo_outline(indexed_repo):
    q = Query(indexed_repo)
    out = q.get_repo_outline(max_depth=4)
    assert "tree" in out
    assert out["file_count"] >= 3
    assert out["symbol_count"] >= 5
    tree = out["tree"]
    assert any("pkg" in str(k) for k in tree.get("subdirs", {}).keys()) or \
           "pkg" in str(tree)


def test_find_references_via_imports(indexed_repo):
    q = Query(indexed_repo)
    refs = q.find_references("Calculator", limit=20)
    files = {r["file"] for r in refs}
    assert any("deep.py" in f for f in files)


def test_find_references_substring_match(indexed_repo):
    q = Query(indexed_repo)
    refs = q.find_references("compute", limit=20)
    assert len(refs) >= 1


def test_context_bundle(indexed_repo):
    q = Query(indexed_repo)
    bundle = q.get_context_bundle("pkg.core.compute",
                                  include_callers=True,
                                  include_imports=True,
                                  max_callers=5)
    assert bundle["target"]["source"] is not None
    assert "callers" in bundle
    assert "imports_needed" in bundle


def test_full_lifecycle_index_then_query(tmp_path):
    """Index → modify file → reindex → query reflects new state."""
    import shutil, time
    from codemunch.indexer import Indexer
    from codemunch.query import Query
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    Indexer(repo).reindex(force=True)
    q = Query(repo)
    assert q.get_symbol_source("pkg.core.compute") is not None

    # Add a new symbol
    new_file = repo / "pkg" / "added.py"
    new_file.write_text("def newly_added():\n    return 1\n")
    time.sleep(0.01)
    Indexer(repo).reindex(force=False)
    src = q.get_symbol_source("pkg.added.newly_added")
    assert src is not None
    assert "newly_added" in src["source"]


def test_find_references_respects_limit(indexed_repo):
    q = Query(indexed_repo)
    refs = q.find_references("compute", limit=1)
    assert len(refs) == 1
