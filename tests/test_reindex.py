"""The hook-facing command refreshes existing indexes and nothing else."""
import os

import pytest

from codemunch.indexer import Indexer
from codemunch.query import Query
from codemunch.reindex import EXIT_FAILED, EXIT_NO_INDEX, find_indexed_repo, main


def _repo(tmp_path, name="repo"):
    repo = tmp_path / name
    (repo / ".git").mkdir(parents=True)
    (repo / "a.py").write_text("def alpha():\n    return 1\n")
    return repo


def test_no_index_is_left_alone(tmp_path):
    repo = _repo(tmp_path)
    assert main([str(repo), "--quiet"]) == EXIT_NO_INDEX
    assert not (repo / ".codemunch").exists()


def test_new_file_becomes_searchable(tmp_path):
    repo = _repo(tmp_path)
    Indexer(repo).reindex()
    (repo / "pkg").mkdir()
    (repo / "pkg" / "b.py").write_text("def beta():\n    return 2\n")
    assert main([str(repo / "pkg" / "b.py"), "--quiet"]) == 0
    names = [r["name"] for r in Query(repo).search_symbols("beta")]
    assert "beta" in names


def test_deleted_file_leaves_the_index(tmp_path):
    repo = _repo(tmp_path)
    (repo / "c.py").write_text("def gamma():\n    return 3\n")
    Indexer(repo).reindex()
    (repo / "c.py").unlink()
    assert main([str(repo), "--quiet"]) == 0
    assert Query(repo).search_symbols("gamma") == []


def test_nearest_indexed_repo_wins(tmp_path):
    outer = _repo(tmp_path, "outer")
    Indexer(outer).reindex()
    inner = outer / "wt"
    (inner).mkdir()
    (inner / ".git").write_text("gitdir: elsewhere\n")
    assert find_indexed_repo(inner / "x.py") == outer.resolve()
    Indexer(inner).reindex()
    assert find_indexed_repo(inner / "x.py") == inner.resolve()


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="no symlinks")
def test_symlinked_index_dir_is_refused(tmp_path):
    repo = _repo(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    Indexer(_repo(tmp_path, "other")).reindex()
    os.rename(tmp_path / "other" / ".codemunch", elsewhere)
    try:
        (repo / ".codemunch").symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks not permitted")
    assert main([str(repo), "--quiet"]) == EXIT_FAILED
    assert not (elsewhere / "reindex.lock").exists()
