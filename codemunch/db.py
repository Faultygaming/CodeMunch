"""SQLite connection helper for codemunch index."""
from __future__ import annotations
import sqlite3
from importlib import resources
from pathlib import Path

SCHEMA_VERSION = 2


def connect(db_path: Path) -> sqlite3.Connection:
    """Open an existing index with foreign keys on. Every connection goes
    through here, so cascades work for readers that also write."""
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def stored_version(conn: sqlite3.Connection) -> str | None:
    """Schema version recorded in the index, or None for an empty file."""
    try:
        row = conn.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone()
    except sqlite3.OperationalError:
        row = None
    if row is not None:
        return row[0]
    has_tables = conn.execute(
        "SELECT count(*) FROM sqlite_master WHERE type='table'"
    ).fetchone()[0]
    return "unknown" if has_tables else None


def remove_index(db_path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(db_path) + suffix)
        if p.exists():
            p.unlink()


def open_index(db_path: Path) -> sqlite3.Connection:
    """Open or create a codemunch index DB at db_path.

    Creates parent dirs as needed. An index written by another schema
    version is deleted and recreated empty, so the next index run
    rebuilds it.
    """
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    version = stored_version(conn)
    if version is not None and version != str(SCHEMA_VERSION):
        conn.close()
        remove_index(db_path)
        conn = connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    schema_sql = (
        resources.files("codemunch").joinpath("schema.sql").read_text()
    )
    conn.executescript(schema_sql)
    conn.execute(
        "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )
    conn.commit()
    return conn
