import sqlite3
import pytest
from codemunch.db import open_index, SCHEMA_VERSION


def test_open_index_creates_tables(tmp_path):
    db_path = tmp_path / ".codemunch" / "index.db"
    conn = open_index(db_path)
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    tables = [r[0] for r in cur.fetchall()]
    assert "files" in tables
    assert "symbols" in tables
    assert "imports" in tables
    assert "meta" in tables
    conn.close()


def test_open_index_writes_schema_version(tmp_path):
    db_path = tmp_path / ".codemunch" / "index.db"
    conn = open_index(db_path)
    cur = conn.execute("SELECT value FROM meta WHERE key='schema_version'")
    row = cur.fetchone()
    assert row[0] == str(SCHEMA_VERSION)
    conn.close()


def test_open_index_idempotent(tmp_path):
    db_path = tmp_path / ".codemunch" / "index.db"
    conn1 = open_index(db_path)
    conn1.close()
    conn2 = open_index(db_path)
    cur = conn2.execute("SELECT count(*) FROM files")
    assert cur.fetchone()[0] == 0
    conn2.close()


def test_foreign_keys_enforced(tmp_path):
    db_path = tmp_path / ".codemunch" / "index.db"
    conn = open_index(db_path)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO symbols (file_id, name, path, qualified, ordinal, "
            "kind, start_line, end_line, start_byte, end_byte, def_byte) "
            "VALUES (999, 'x', 'x', 'x', 1, 'function', 1, 1, 0, 0, 0)"
        )
        conn.commit()
    conn.close()


def test_old_schema_is_replaced(tmp_path):
    db_path = tmp_path / ".codemunch" / "index.db"
    db_path.parent.mkdir()
    old = sqlite3.connect(str(db_path))
    old.executescript(
        "CREATE TABLE files (id INTEGER PRIMARY KEY, path TEXT);"
        "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
        "INSERT INTO files (path) VALUES ('stale.py');"
        "INSERT INTO meta VALUES ('schema_version', '1');"
    )
    old.commit()
    old.close()
    conn = open_index(db_path)
    assert conn.execute("SELECT count(*) FROM files").fetchone()[0] == 0
    cols = {r[1] for r in conn.execute("PRAGMA table_info(symbols)")}
    assert {"path", "ordinal", "def_byte"} <= cols
    version = conn.execute(
        "SELECT value FROM meta WHERE key='schema_version'").fetchone()[0]
    assert version == str(SCHEMA_VERSION)
    conn.close()


def test_every_foreign_key_column_is_indexed(tmp_path):
    # An unindexed FK child column makes each cascaded delete a table scan.
    conn = open_index(tmp_path / "idx.db")
    for table in ("symbols", "imports"):
        fks = {r[3] for r in conn.execute(f"PRAGMA foreign_key_list({table})")}
        leading = set()
        for idx in conn.execute(f"PRAGMA index_list({table})").fetchall():
            cols = conn.execute(f"PRAGMA index_info({idx[1]})").fetchall()
            leading.add(min(cols)[2])
        assert fks <= leading, (table, fks - leading)
    conn.close()
