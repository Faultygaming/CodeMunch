from pathlib import Path
import shutil
import sqlite3
from codemunch.indexer import Indexer

FIXTURE = Path(__file__).parent / "fixtures" / "sample_repo"


def test_full_index_creates_db_and_rows(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)

    indexer = Indexer(repo)
    stats = indexer.reindex(force=True)
    assert stats["indexed"] >= 3  # core.py, utils.py, deep.py at minimum
    assert stats["skipped"] >= 0

    db = repo / ".codemunch" / "index.db"
    assert db.exists()


def test_indexer_skips_dotenv_and_secrets(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    Indexer(repo).reindex(force=True)

    conn = sqlite3.connect(str(repo / ".codemunch" / "index.db"))
    paths = {row[0] for row in conn.execute("SELECT path FROM files")}
    conn.close()
    # .env and secrets.yaml are not .py files so they wouldn't be walked anyway,
    # but the assertion remains valid: they must NOT be indexed.
    assert ".env" not in paths
    assert "secrets.yaml" not in paths
    # Built-in Python files should be present
    assert any(p.endswith("core.py") for p in paths)


def test_indexer_skips_oversize_file(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    Indexer(repo).reindex(force=True)

    conn = sqlite3.connect(str(repo / ".codemunch" / "index.db"))
    cur = conn.execute("SELECT path FROM files WHERE path='big_file.py'")
    assert cur.fetchone() is None
    conn.close()


def test_indexer_tolerates_syntax_errors(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    Indexer(repo).reindex(force=True)
    # Should not raise; broken.py should be in files but with no symbols
    conn = sqlite3.connect(str(repo / ".codemunch" / "index.db"))
    cur = conn.execute(
        "SELECT count(*) FROM symbols s JOIN files f ON s.file_id=f.id "
        "WHERE f.path LIKE '%broken.py'"
    )
    assert cur.fetchone()[0] == 0
    conn.close()


def test_incremental_skip_unchanged_files(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    indexer = Indexer(repo)
    stats1 = indexer.reindex(force=False)
    stats2 = indexer.reindex(force=False)
    assert stats2["indexed"] == 0
    assert stats2["skipped"] >= stats1["indexed"]


def test_force_reindexes_all(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    indexer = Indexer(repo)
    stats1 = indexer.reindex(force=False)
    stats2 = indexer.reindex(force=True)
    assert stats2["indexed"] == stats1["indexed"]


def test_deleted_file_pruned(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    indexer = Indexer(repo)
    indexer.reindex(force=True)
    (repo / "pkg" / "utils.py").unlink()
    stats = indexer.reindex(force=False)
    assert stats["deleted"] == 1
