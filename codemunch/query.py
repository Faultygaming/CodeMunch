"""Query layer: SQL → tool response shapes."""
from __future__ import annotations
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
