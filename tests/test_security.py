import shutil
from pathlib import Path
import pytest
import sqlite3
from codemunch.paths import PathGuard, PathTraversalError
from codemunch.indexer import Indexer

FIXTURE = Path(__file__).parent / "fixtures" / "sample_repo"


def test_relative_traversal_rejected(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    g = PathGuard([repo])
    with pytest.raises(PathTraversalError):
        g.resolve_safe(str(repo / ".." / ".." / "etc" / "passwd"))


def test_absolute_outside_rejected(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    g = PathGuard([repo])
    with pytest.raises(PathTraversalError):
        g.resolve_safe("C:/Windows/System32/cmd.exe")


def test_symlink_escape_rejected(tmp_path):
    """A symlink inside an allowed root pointing outside should be rejected."""
    repo = tmp_path / "repo"
    repo.mkdir()
    target = tmp_path / "outside"
    target.mkdir()
    link = repo / "link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not supported on this platform")
    g = PathGuard([repo])
    with pytest.raises(PathTraversalError):
        g.resolve_safe(str(link / "anything"))


def test_indexer_does_not_index_dotenv(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    Indexer(repo).reindex(force=True)
    conn = sqlite3.connect(str(repo / ".codemunch" / "index.db"))
    paths = {r[0] for r in conn.execute("SELECT path FROM files")}
    assert ".env" not in paths
    assert "secrets.yaml" not in paths
    conn.close()
