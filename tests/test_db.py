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
            "INSERT INTO symbols (file_id, name, qualified, kind, "
            "start_line, end_line, start_byte, end_byte) "
            "VALUES (999, 'x', 'x', 'function', 1, 1, 0, 0)"
        )
        conn.commit()
    conn.close()
