"""SQLite connection helper for codemunch index."""
from __future__ import annotations
import sqlite3
from importlib import resources
from pathlib import Path

SCHEMA_VERSION = 1


def open_index(db_path: Path) -> sqlite3.Connection:
    """Open or create a codemunch index DB at db_path.

    Creates parent dirs as needed. Applies the schema and sets
    schema_version. Enables WAL and foreign keys.
    """
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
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
