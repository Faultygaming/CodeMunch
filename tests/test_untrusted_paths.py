"""Paths read back from index.db are checked before any file is read."""
import os
import sqlite3

import pytest

from codemunch.indexer import Indexer
from codemunch.query import Query


@pytest.fixture
def setup(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "a.py").write_text("def alpha():\n    return 1\n")
    (repo / "notes.txt").write_text("plain words\n")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("SECRETLINE value\n")
    Indexer(repo).reindex()
    return repo, outside


def _set_path(repo, old, new):
    conn = sqlite3.connect(str(repo / ".codemunch" / "index.db"))
    conn.execute("UPDATE files SET path=? WHERE path=?", (new, old))
    conn.commit()
    conn.close()


def _symlink(link, target):
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not supported")


@pytest.mark.parametrize("planted", [
    "../outside/secret.txt", "sub/../../outside/secret.txt", "./../outside/secret.txt",
])
def test_relative_escape_in_index_is_not_read(setup, planted):
    repo, outside = setup
    _set_path(repo, "notes.txt", planted)
    q = Query(repo)
    assert q.find_references("SECRETLINE") == []
    out = q.get_file_outline(planted)
    assert out is None or out.get("gone")


def test_absolute_path_in_index_is_not_read(setup):
    repo, outside = setup
    planted = str(outside / "secret.txt")
    _set_path(repo, "notes.txt", planted)
    q = Query(repo)
    assert q.find_references("SECRETLINE") == []
    out = q.get_file_outline(planted)
    assert out is None or out.get("gone")


def test_planted_row_for_symbol_source_is_gone(setup):
    repo, _ = setup
    _set_path(repo, "a.py", "../outside/secret.txt")
    out = Query(repo).get_symbol_source("alpha")
    assert "source" not in out
    assert out.get("gone")


def test_planted_row_for_skipped_secret_is_not_read(setup):
    repo, _ = setup
    (repo / ".env").write_text("SECRETLINE=in-repo\n")
    _set_path(repo, "notes.txt", ".env")
    assert Query(repo).find_references("SECRETLINE") == []


def test_symlink_swapped_in_after_indexing(setup):
    repo, outside = setup
    (repo / "notes.txt").unlink()
    _symlink(repo / "notes.txt", outside / "secret.txt")
    q = Query(repo)
    assert q.find_references("SECRETLINE") == []
    assert q.get_file_outline("notes.txt") == {"file": "notes.txt", "gone": True}


def test_symlinked_parent_swapped_in_after_indexing(setup):
    repo, outside = setup
    (repo / "sub").mkdir()
    (repo / "sub" / "secret.txt").write_text("harmless\n")
    Indexer(repo).reindex()
    (repo / "sub" / "secret.txt").unlink()
    (repo / "sub").rmdir()
    try:
        (repo / "sub").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not supported")
    assert Query(repo).find_references("SECRETLINE") == []


def test_refresh_honours_new_ignore_rule(setup):
    repo, _ = setup
    (repo / ".gitignore").write_text("notes.txt\n")
    os.utime(repo / "notes.txt", ns=(1, 1))
    q = Query(repo)
    assert q.get_file_outline("notes.txt") == {"file": "notes.txt", "gone": True}
    assert q.find_references("plain") == []


@pytest.mark.parametrize("planted", [
    "sub/../../outside/secret.txt", "notes.txt\x00x", "/etc/hosts", ".env",
])
def test_repo_outline_leaves_out_planted_rows(setup, planted):
    repo, _ = setup
    _set_path(repo, "notes.txt", planted)
    tree = Query(repo).get_repo_outline()["tree"]
    assert repr(planted) not in repr(tree)
    assert "outside" not in repr(tree) and "etc" not in repr(tree)
