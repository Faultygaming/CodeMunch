"""Indexer: walk a repo, parse files, and write rows to SQLite."""
from __future__ import annotations
import hashlib
import time
from pathlib import Path
from typing import Iterable

from codemunch.db import open_index
from codemunch.paths import FileFilter
from codemunch.python_extract import extract_python

MAX_FILE_BYTES = 500 * 1024
MAX_FILES_PER_REPO = 50_000
BATCH_SIZE = 100


class Indexer:
    """Index a repository on demand. Re-runnable; incremental."""

    def __init__(self, repo_root: Path):
        self.root = Path(repo_root).resolve()
        self.db_path = self.root / ".codemunch" / "index.db"
        self.filter = FileFilter(self.root)

    def reindex(self, force: bool = False) -> dict:
        """Walk repo and (re)index. Returns stats dict."""
        conn = open_index(self.db_path)
        try:
            indexed, skipped, deleted = 0, 0, 0
            t0 = time.monotonic()
            existing_paths = self._existing_paths(conn)
            seen: set[str] = set()
            count = 0

            for file_path in self._walk():
                count += 1
                if count > MAX_FILES_PER_REPO:
                    break
                rel = file_path.relative_to(self.root).as_posix()
                seen.add(rel)
                try:
                    size = file_path.stat().st_size
                    mtime_ns = file_path.stat().st_mtime_ns
                except OSError:
                    skipped += 1
                    continue
                if size > MAX_FILE_BYTES:
                    skipped += 1
                    continue
                data = file_path.read_bytes()
                sha = hashlib.sha256(data).hexdigest()

                # Incremental skip
                if not force:
                    row = conn.execute(
                        "SELECT size, mtime_ns, sha256 FROM files WHERE path=?",
                        (rel,),
                    ).fetchone()
                    if row and row[0] == size and row[1] == mtime_ns and row[2] == sha:
                        skipped += 1
                        continue

                self._index_one(conn, rel, data, size, mtime_ns, sha)
                indexed += 1
                if indexed % BATCH_SIZE == 0:
                    conn.commit()

            # Prune files no longer present
            for old in existing_paths - seen:
                conn.execute("DELETE FROM files WHERE path=?", (old,))
                deleted += 1

            conn.commit()
            return {
                "indexed": indexed,
                "skipped": skipped,
                "deleted": deleted,
                "ms": int((time.monotonic() - t0) * 1000),
            }
        finally:
            conn.close()

    def _existing_paths(self, conn) -> set[str]:
        return {row[0] for row in conn.execute("SELECT path FROM files")}

    def _walk(self) -> Iterable[Path]:
        """Yield .py files under root, honoring filter."""
        for p in self.root.rglob("*.py"):
            if not p.is_file():
                continue
            if self.filter.is_skipped(p):
                continue
            yield p

    def _index_one(self, conn, rel_path, data, size, mtime_ns, sha):
        """Replace rows for one file."""
        # Delete prior rows (cascades to symbols/imports via FK)
        conn.execute("DELETE FROM files WHERE path=?", (rel_path,))
        cur = conn.execute(
            "INSERT INTO files (path, size, mtime_ns, sha256, language, indexed_at) "
            "VALUES (?, ?, ?, ?, 'python', ?)",
            (rel_path, size, mtime_ns, sha, int(time.time())),
        )
        file_id = cur.lastrowid
        module_qualname = self._module_qualname(rel_path)
        try:
            extracted = extract_python(data, module_qualname)
        except Exception:
            extracted = {"symbols": [], "imports": []}

        # Insert symbols, building parent_qualified → parent_id map
        # Tree-sitter yields classes before their methods (depth-first), so
        # parent is always inserted before children.
        qualified_to_id: dict[str, int] = {}
        for sym in extracted["symbols"]:
            cur = conn.execute(
                "INSERT INTO symbols (file_id, name, qualified, kind, parent_id, "
                "start_line, end_line, start_byte, end_byte, signature, docstring) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    file_id, sym["name"], sym["qualified"], sym["kind"],
                    qualified_to_id.get(sym.get("parent_qualified")),
                    sym["start_line"], sym["end_line"],
                    sym["start_byte"], sym["end_byte"],
                    sym.get("signature"), sym.get("docstring"),
                ),
            )
            qualified_to_id[sym["qualified"]] = cur.lastrowid

        for imp in extracted["imports"]:
            conn.execute(
                "INSERT INTO imports (file_id, module, symbol, alias, line) "
                "VALUES (?, ?, ?, ?, ?)",
                (file_id, imp["module"], imp.get("symbol"),
                 imp.get("alias"), imp["line"]),
            )

    @staticmethod
    def _module_qualname(rel_path: str) -> str:
        if rel_path.endswith("/__init__.py"):
            rel = rel_path[: -len("/__init__.py")]
        elif rel_path.endswith(".py"):
            rel = rel_path[: -len(".py")]
        else:
            rel = rel_path
        return rel.replace("/", ".")
