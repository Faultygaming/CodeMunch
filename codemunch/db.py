"""SQLite connection helper for codemunch index."""
from __future__ import annotations
import os
import sqlite3
import stat
from importlib import resources
from pathlib import Path

SCHEMA_VERSION = 5
INDEX_DIR = ".codemunch"
_DB_SUFFIXES = ("", "-wal", "-shm", "-journal")


class UnsafeIndexError(Exception):
    """Raised when the index location is a link or holds a foreign file."""


def foreign_index(db_path: Path) -> UnsafeIndexError:
    return UnsafeIndexError(
        f"{db_path} is a SQLite file codemunch did not write; "
        "remove it to index")


def index_path(root: Path) -> Path:
    """`<root>/.codemunch/index.db`, after checking the way there.

    A cloned repo can ship `.codemunch` as a symlink, or `index.db` as a
    link to a file elsewhere. Writing or deleting through either would
    touch files outside the repo, so both are refused.
    """
    root = Path(root).resolve()
    folder = root / INDEX_DIR
    try:
        st = os.lstat(folder)
    except FileNotFoundError:
        return folder / "index.db"
    if not stat.S_ISDIR(st.st_mode) or folder.resolve() != folder:
        raise UnsafeIndexError(
            f"{folder} is a link or not a directory; remove it to index")
    _check_files(folder / "index.db")
    return folder / "index.db"


def _check_files(db_path: Path) -> None:
    for suffix in _DB_SUFFIXES:
        p = Path(str(db_path) + suffix)
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise UnsafeIndexError(
                f"{p} is a link or not a regular file; remove it to index")


def connect(db_path: Path) -> sqlite3.Connection:
    """Open an existing index with foreign keys on. Every connection goes
    through here, so cascades work for readers that also write."""
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    # Sorts and index builds stay in memory, not in SQLite temp files
    # outside <repo>/.codemunch/.
    conn.execute("PRAGMA temp_store=MEMORY")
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
    _check_files(db_path)
    for suffix in _DB_SUFFIXES:
        Path(str(db_path) + suffix).unlink(missing_ok=True)


def _read_version(db_path: Path) -> str | None:
    """stored_version of the file at db_path; "corrupt" if not SQLite."""
    conn = None
    try:
        conn = connect(db_path)
        return stored_version(conn)
    except sqlite3.DatabaseError:
        return "corrupt"
    finally:
        if conn is not None:
            conn.close()


def open_index(db_path: Path) -> sqlite3.Connection:
    """Open or create a codemunch index DB at db_path.

    Creates the parent directory if missing; refuses one that is a
    symlink. An index from another schema version, or a file that is
    not SQLite, is deleted and recreated empty, so the next index run
    rebuilds it. A SQLite file without codemunch's meta table is left
    alone and refused.
    """
    db_path = Path(db_path)
    parent = db_path.parent
    try:
        st = os.lstat(parent)
    except FileNotFoundError:
        parent.mkdir(parents=True)
    else:
        if not stat.S_ISDIR(st.st_mode):
            raise UnsafeIndexError(
                f"{parent} is a link or not a directory; remove it to index")
    _check_files(db_path)
    version = _read_version(db_path)
    if version == "unknown":
        raise foreign_index(db_path)
    if version is not None and version != str(SCHEMA_VERSION):
        remove_index(db_path)
    conn = connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    schema_sql = (
        resources.files("codemunch").joinpath("schema.sql").read_text()
    )
    # Tables and the version row commit together. Apart, a crash between
    # them leaves tables with no version, which reads as a foreign file.
    conn.executescript(
        "BEGIN;\n" + schema_sql
        + "\nINSERT OR REPLACE INTO meta (key, value) "
        f"VALUES ('schema_version', '{SCHEMA_VERSION}');\nCOMMIT;")
    return conn
