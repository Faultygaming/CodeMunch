"""Indexer: walk a repo, parse files, and write rows to SQLite."""
from __future__ import annotations
import hashlib
import os
import stat
import time
from pathlib import Path
from typing import Iterator

from codemunch.db import index_path, open_index
from codemunch.engine import ParseTimeout
from codemunch.langs import detect, extract_file
from codemunch.paths import FileFilter

MAX_FILE_BYTES = 500 * 1024
MAX_FILES_PER_REPO = 50_000
BATCH_SIZE = 100
SNIFF_BYTES = 8192


class NotARepoError(Exception):
    """Raised when asked to index a directory without `.git`."""


def is_repo(root: Path) -> bool:
    """True when root has `.git`, as a directory or a worktree pointer file."""
    return (Path(root) / ".git").exists()


def require_repo(root: Path, allow_non_repo: bool = False) -> None:
    if not allow_non_repo and not is_repo(root):
        raise NotARepoError(
            f"{root} has no .git; pass allow_non_repo to index it anyway")


def _is_binary(data: bytes) -> bool:
    return b"\0" in data[:SNIFF_BYTES]


_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def _read_regular(full: str, expect: os.stat_result) -> bytes | None:
    """Read at most MAX_FILE_BYTES + 1 bytes of a regular file.

    Refuses a symlink in the last component, and a file that changed
    identity since `expect` was taken with lstat.
    """
    try:
        fd = os.open(full, os.O_RDONLY | _O_NOFOLLOW | getattr(os, "O_BINARY", 0))
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_ino != expect.st_ino
                or st.st_dev != expect.st_dev):
            return None
        with os.fdopen(fd, "rb") as fh:
            fd = -1
            return fh.read(MAX_FILE_BYTES + 1)
    except OSError:
        return None
    finally:
        if fd >= 0:
            os.close(fd)


class Indexer:
    """Index a repository on demand. Re-runnable; incremental."""

    def __init__(self, repo_root: Path):
        self.root = Path(repo_root).resolve()
        self.db_path = self.root / ".codemunch" / "index.db"
        self.filter = FileFilter(self.root)

    def reindex(self, force: bool = False) -> dict:
        """Walk repo and (re)index. Returns stats dict.

        A file whose size and mtime match the index is not read. A file
        over MAX_FILE_BYTES is listed in skipped_files and not read.
        """
        conn = open_index(index_path(self.root))
        stats = {"indexed": 0, "skipped": 0, "deleted": 0, "binary": 0,
                 "too_big": 0}
        try:
            t0 = time.monotonic()
            # A parse timeout is wall clock (suspend, load), so such a
            # file is parsed again on the next run even if unchanged.
            known = {r[0]: (r[1], r[2], r[3]) for r in conn.execute(
                "SELECT path, size, mtime_ns, sha256 FROM files "
                "WHERE status != 'parse_timeout'")}
            retry = {r[0] for r in conn.execute(
                "SELECT path FROM files WHERE status = 'parse_timeout'")}
            known_big = {r[0]: (r[1], r[2]) for r in conn.execute(
                "SELECT path, size, mtime_ns FROM skipped_files")}
            seen: set[str] = set()
            seen_big: set[str] = set()

            for count, (full, rel) in enumerate(self._walk()):
                if count >= MAX_FILES_PER_REPO:
                    stats["truncated"] = True
                    break
                try:
                    st = os.lstat(full)
                except OSError:
                    stats["skipped"] += 1
                    continue
                if not stat.S_ISREG(st.st_mode):
                    continue
                size, mtime_ns = st.st_size, st.st_mtime_ns
                if size > MAX_FILE_BYTES:
                    seen_big.add(rel)
                    stats["too_big"] += 1
                    if force or known_big.get(rel) != (size, mtime_ns):
                        conn.execute(
                            "INSERT OR REPLACE INTO skipped_files "
                            "(path, size, mtime_ns, reason) "
                            "VALUES (?, ?, ?, 'too_big')",
                            (rel, size, mtime_ns))
                    continue
                prev = known.get(rel)
                if (not force and prev is not None
                        and prev[0] == size and prev[1] == mtime_ns):
                    seen.add(rel)
                    stats["skipped"] += 1
                    continue
                data = _read_regular(full, st)
                if data is None:
                    stats["skipped"] += 1
                    continue
                if _is_binary(data):
                    stats["binary"] += 1
                    continue
                seen.add(rel)
                sha = hashlib.sha256(data).hexdigest()
                if not force and prev is not None and prev[2] == sha:
                    conn.execute(
                        "UPDATE files SET size=?, mtime_ns=? WHERE path=?",
                        (size, mtime_ns, rel))
                    stats["skipped"] += 1
                    continue

                self._index_one(conn, rel, data, size, mtime_ns, sha)
                stats["indexed"] += 1
                if stats["indexed"] % BATCH_SIZE == 0:
                    conn.commit()

            # Past the file cap, files not reached are unseen, not deleted.
            if not stats.get("truncated"):
                for old in (known.keys() | retry) - seen:
                    conn.execute("DELETE FROM files WHERE path=?", (old,))
                    stats["deleted"] += 1
                for old in known_big.keys() - seen_big:
                    conn.execute("DELETE FROM skipped_files WHERE path=?", (old,))

            conn.commit()
            stats["ms"] = int((time.monotonic() - t0) * 1000)
            return stats
        finally:
            conn.close()

    def reindex_file(self, rel: str) -> str:
        """Re-read one file already in the index.

        Returns "indexed", "gone" (deleted, binary, skipped by the
        filters, or not a regular file inside the root) or "too_big".
        """
        conn = open_index(index_path(self.root))
        try:
            conn.execute("DELETE FROM files WHERE path=?", (rel,))
            st = self.lstat_checked(rel)
            if st is None:
                conn.commit()
                return "gone"
            if st.st_size > MAX_FILE_BYTES:
                conn.execute(
                    "INSERT OR REPLACE INTO skipped_files "
                    "(path, size, mtime_ns, reason) VALUES (?, ?, ?, 'too_big')",
                    (rel, st.st_size, st.st_mtime_ns))
                conn.commit()
                return "too_big"
            data = _read_regular(str(self.root / rel), st)
            if data is None or len(data) > MAX_FILE_BYTES or _is_binary(data):
                conn.commit()
                return "gone"
            self._index_one(conn, rel, data, st.st_size, st.st_mtime_ns,
                            hashlib.sha256(data).hexdigest())
            conn.commit()
            return "indexed"
        finally:
            conn.close()

    def path_ok(self, rel: str) -> bool:
        """True when rel, read back from index.db, could have come from
        the walker: a plain relative path the filters keep.

        Paths in index.db are untrusted: the file sits in the repo and
        anyone can edit it.
        """
        if not isinstance(rel, str) or not rel or "\0" in rel or "\\" in rel:
            return False
        parts = rel.split("/")
        if rel.startswith("/") or any(p in ("", ".", "..") for p in parts):
            return False
        if os.path.isabs(rel) or os.path.splitdrive(rel)[0]:
            return False
        for i in range(1, len(parts)):
            if self.filter.skip_dir("/".join(parts[:i])):
                return False
        return not self.filter.skip_file(rel)

    def lstat_checked(self, rel: str) -> os.stat_result | None:
        """lstat of a regular file at rel, or None when rel is unsafe:
        it fails path_ok or a component is a symlink."""
        if not self.path_ok(rel):
            return None
        parts = rel.split("/")
        cur = self.root
        try:
            for part in parts[:-1]:
                cur = cur / part
                if not stat.S_ISDIR(os.lstat(cur).st_mode):
                    return None
            st = os.lstat(cur / parts[-1])
        except OSError:
            return None
        return st if stat.S_ISREG(st.st_mode) else None

    def read_checked(self, rel: str) -> bytes | None:
        """Contents of rel after lstat_checked, or None. Files over
        MAX_FILE_BYTES give None too."""
        st = self.lstat_checked(rel)
        if st is None or st.st_size > MAX_FILE_BYTES:
            return None
        data = _read_regular(str(self.root / rel), st)
        if data is None or len(data) > MAX_FILE_BYTES:
            return None
        return data

    def _walk(self) -> Iterator[tuple[str, str]]:
        """Yield (absolute path, forward-slash relative path) for kept files.

        Pruned and ignored directories are never entered. Symlinks are
        skipped, so nothing outside the root is read.
        """
        root = str(self.root)
        for dirpath, dirnames, filenames in os.walk(root):
            rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
            if rel_dir == ".":
                rel_dir = ""
            keep = []
            for d in sorted(dirnames):
                rel = f"{rel_dir}/{d}" if rel_dir else d
                if os.path.islink(os.path.join(dirpath, d)):
                    continue
                if not self.filter.skip_dir(rel):
                    keep.append(d)
            dirnames[:] = keep
            for name in sorted(filenames):
                rel = f"{rel_dir}/{name}" if rel_dir else name
                full = os.path.join(dirpath, name)
                if os.path.islink(full) or self.filter.skip_file(rel):
                    continue
                yield full, rel

    def _index_one(self, conn, rel_path, data, size, mtime_ns, sha):
        """Replace rows for one file."""
        lang = detect(rel_path, data[:SNIFF_BYTES])
        extracted = {"symbols": [], "imports": []}
        status, detail = "ok", None
        if lang is not None:
            try:
                extracted = extract_file(lang, data, rel_path)
            except ParseTimeout as e:
                status, detail = "parse_timeout", str(e)
            except Exception as e:
                # One bad file must not stop the run; index_status lists it.
                status, detail = "parse_failed", f"{type(e).__name__}: {e}"[:200]
            else:
                if extracted.get("too_deep"):
                    status = "too_deep"
        # Delete prior rows (cascades to symbols/imports via FK)
        conn.execute("DELETE FROM files WHERE path=?", (rel_path,))
        cur = conn.execute(
            "INSERT INTO files (path, size, mtime_ns, sha256, language, "
            "indexed_at, status, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (rel_path, size, mtime_ns, sha,
             lang.name if lang else "text", int(time.time()), status, detail),
        )
        file_id = cur.lastrowid

        # Parents come before children, so parent rows already exist.
        row_ids: list[int] = []
        for sym in extracted["symbols"]:
            parent = sym["parent"]
            cur = conn.execute(
                "INSERT INTO symbols (file_id, name, path, qualified, ordinal, "
                "kind, parent_id, start_line, end_line, start_byte, end_byte, "
                "def_byte, signature, docstring) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    file_id, sym["name"], sym["path"], sym["qualified"],
                    sym["ordinal"], sym["kind"],
                    row_ids[parent] if parent is not None else None,
                    sym["start_line"], sym["end_line"],
                    sym["start_byte"], sym["end_byte"], sym["def_byte"],
                    sym["signature"], sym["docstring"],
                ),
            )
            row_ids.append(cur.lastrowid)

        for imp in extracted["imports"]:
            conn.execute(
                "INSERT INTO imports (file_id, module, symbol, alias, line) "
                "VALUES (?, ?, ?, ?, ?)",
                (file_id, imp["module"], imp.get("symbol"),
                 imp.get("alias"), imp["line"]),
            )
