"""The index directory and file must be real and inside the repo."""
import os
import sqlite3

import pytest

from codemunch.db import SCHEMA_VERSION, UnsafeIndexError
from codemunch.indexer import Indexer
from codemunch.query import Query


def _repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "a.py").write_text("def alpha():\n    return 1\n")
    return repo


def _foreign_db(path):
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE precious (v TEXT)")
    conn.execute("INSERT INTO precious VALUES ('keep me')")
    conn.commit()
    conn.close()


def _precious(path):
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute("SELECT v FROM precious").fetchall()
    finally:
        conn.close()


def _symlink(link, target, is_dir=False):
    try:
        link.symlink_to(target, target_is_directory=is_dir)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not supported")


def test_symlinked_index_dir_is_refused(tmp_path):
    repo = _repo(tmp_path)
    victim = tmp_path / "victim"
    victim.mkdir()
    _foreign_db(victim / "index.db")
    _symlink(repo / ".codemunch", victim, is_dir=True)
    with pytest.raises(UnsafeIndexError):
        Indexer(repo).reindex()
    with pytest.raises(UnsafeIndexError):
        Query(repo).search_symbols("alpha")
    with pytest.raises(UnsafeIndexError):
        Query(repo).index_status()
    assert _precious(victim / "index.db") == [("keep me",)]
    assert sorted(os.listdir(victim)) == ["index.db"]


def test_dangling_index_dir_link_is_refused(tmp_path):
    repo = _repo(tmp_path)
    _symlink(repo / ".codemunch", tmp_path / "nowhere", is_dir=True)
    with pytest.raises(UnsafeIndexError):
        Indexer(repo).reindex()
    assert not (tmp_path / "nowhere").exists()


def test_symlinked_index_file_is_refused(tmp_path):
    repo = _repo(tmp_path)
    (repo / ".codemunch").mkdir()
    victim = tmp_path / "victim.db"
    _foreign_db(victim)
    _symlink(repo / ".codemunch" / "index.db", victim)
    with pytest.raises(UnsafeIndexError):
        Indexer(repo).reindex()
    assert _precious(victim) == [("keep me",)]


def test_symlinked_wal_is_refused(tmp_path):
    repo = _repo(tmp_path)
    Indexer(repo).reindex()
    outside = tmp_path / "outside-wal"
    outside.write_bytes(b"")
    wal = repo / ".codemunch" / "index.db-wal"
    wal.unlink(missing_ok=True)
    _symlink(wal, outside)
    with pytest.raises(UnsafeIndexError):
        Indexer(repo).reindex(force=True)
    assert outside.read_bytes() == b""


def test_hard_linked_index_file_is_refused(tmp_path):
    repo = _repo(tmp_path)
    (repo / ".codemunch").mkdir()
    victim = tmp_path / "victim.db"
    _foreign_db(victim)
    try:
        os.link(victim, repo / ".codemunch" / "index.db")
    except OSError:
        pytest.skip("hard links not supported")
    with pytest.raises(UnsafeIndexError):
        Indexer(repo).reindex()
    assert _precious(victim) == [("keep me",)]


def test_foreign_sqlite_file_is_refused_not_deleted(tmp_path):
    repo = _repo(tmp_path)
    (repo / ".codemunch").mkdir()
    db = repo / ".codemunch" / "index.db"
    _foreign_db(db)
    with pytest.raises(UnsafeIndexError):
        Indexer(repo).reindex()
    with pytest.raises(UnsafeIndexError):
        Query(repo).index_status()
    assert _precious(db) == [("keep me",)]


def test_schema_and_version_commit_together(tmp_path):
    from codemunch.db import open_index, stored_version
    db = tmp_path / ".codemunch" / "index.db"
    conn = open_index(db)
    try:
        assert stored_version(conn) == str(SCHEMA_VERSION)
        assert not conn.in_transaction
    finally:
        conn.close()


def test_corrupt_index_is_rebuilt(tmp_path):
    repo = _repo(tmp_path)
    (repo / ".codemunch").mkdir()
    (repo / ".codemunch" / "index.db").write_bytes(b"not a database" * 100)
    q = Query(repo)
    assert q.index_status()["corrupt"] is True
    assert [r["name"] for r in q.search_symbols("alpha")] == ["alpha"]
    assert Query(repo).index_status()["file_count"] == 1
