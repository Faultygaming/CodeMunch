"""Query layer: SQL → tool response shapes."""
from __future__ import annotations
import hashlib
import sqlite3
from pathlib import Path

HARD_LIMIT = 500


class Query:
    def __init__(self, repo_root: Path):
        self.root = Path(repo_root).resolve()
        self.db_path = self.root / ".codemunch" / "index.db"

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.db_path))

    def search_symbols(self, query: str, kind: str | None = None,
                       limit: int = 50) -> list[dict]:
        limit = min(max(int(limit), 1), HARD_LIMIT)
        conn = self._conn()
        try:
            sql = (
                "SELECT s.name, s.qualified, s.kind, f.path, "
                "       s.start_line, s.end_line, s.signature, "
                "       SUBSTR(COALESCE(s.docstring, ''), 1, 200) "
                "FROM symbols s JOIN files f ON s.file_id = f.id "
                "WHERE (LOWER(s.name) LIKE ? OR LOWER(s.qualified) LIKE ?)"
            )
            params: list = [f"%{query.lower()}%", f"%{query.lower()}%"]
            if kind:
                sql += " AND s.kind = ?"
                params.append(kind)
            sql += " ORDER BY s.qualified LIMIT ?"
            params.append(limit)

            return [
                {
                    "name": r[0], "qualified": r[1], "kind": r[2],
                    "file": r[3], "start_line": r[4], "end_line": r[5],
                    "signature": r[6], "docstring_preview": r[7],
                }
                for r in conn.execute(sql, params)
            ]
        finally:
            conn.close()

    def get_symbol_source(self, qualified_name: str,
                          include_decorators: bool = True) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT s.start_line, s.end_line, s.start_byte, s.end_byte, "
                "       s.signature, s.docstring, f.path, f.sha256 "
                "FROM symbols s JOIN files f ON s.file_id = f.id "
                "WHERE s.qualified = ? LIMIT 1",
                (qualified_name,),
            ).fetchone()
            if row is None:
                return None
            start_line, end_line, start_byte, end_byte, sig, doc, path, sha = row
            abs_path = self.root / path
            try:
                data = abs_path.read_bytes()
            except OSError:
                return {"file": path, "start_line": start_line,
                        "end_line": end_line, "stale": True}
            current_sha = hashlib.sha256(data).hexdigest()
            if current_sha != sha:
                return {"file": path, "start_line": start_line,
                        "end_line": end_line, "stale": True}
            source = data[start_byte:end_byte].decode("utf-8", errors="replace")
            return {
                "file": path,
                "start_line": start_line,
                "end_line": end_line,
                "source": source,
                "signature": sig,
                "docstring": doc,
                "stale": False,
            }
        finally:
            conn.close()
