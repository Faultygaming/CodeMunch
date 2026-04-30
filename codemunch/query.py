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

    def get_file_outline(self, file: str) -> dict | None:
        conn = self._conn()
        try:
            f = conn.execute(
                "SELECT id, language FROM files WHERE path = ?", (file,)
            ).fetchone()
            if f is None:
                return None
            file_id, language = f
            symbols = [
                {"name": r[0], "qualified": r[1], "kind": r[2],
                 "start_line": r[3], "end_line": r[4], "signature": r[5]}
                for r in conn.execute(
                    "SELECT name, qualified, kind, start_line, end_line, signature "
                    "FROM symbols WHERE file_id = ? ORDER BY start_line",
                    (file_id,),
                )
            ]
            imports = [
                {"module": r[0], "symbol": r[1], "alias": r[2], "line": r[3]}
                for r in conn.execute(
                    "SELECT module, symbol, alias, line FROM imports "
                    "WHERE file_id = ? ORDER BY line",
                    (file_id,),
                )
            ]
            return {"file": file, "language": language,
                    "symbols": symbols, "imports": imports}
        finally:
            conn.close()

    def get_repo_outline(self, max_depth: int = 4) -> dict:
        conn = self._conn()
        try:
            files = [r[0] for r in conn.execute(
                "SELECT path FROM files ORDER BY path"
            )]
            file_count = len(files)
            (sym_count,) = conn.execute(
                "SELECT count(*) FROM symbols"
            ).fetchone()
            tree = self._build_tree(files, max_depth)
            return {
                "root": str(self.root),
                "tree": tree,
                "file_count": file_count,
                "symbol_count": sym_count,
            }
        finally:
            conn.close()

    def get_context_bundle(self, qualified_name: str,
                           include_callers: bool = True,
                           include_imports: bool = True,
                           max_callers: int = 5) -> dict | None:
        target = self.get_symbol_source(qualified_name)
        if target is None or target.get("stale"):
            return {"target": target, "callers": [], "imports_needed": []}

        callers = []
        if include_callers:
            short_name = qualified_name.rsplit(".", 1)[-1]
            for ref in self.find_references(short_name, limit=max_callers * 4):
                if ref["file"] == target["file"]:
                    continue
                callers.append(ref)
                if len(callers) >= max_callers:
                    break

        imports_needed = []
        if include_imports:
            outline = self.get_file_outline(target["file"])
            if outline:
                source = target["source"]
                for imp in outline["imports"]:
                    needle = imp.get("alias") or imp.get("symbol") or \
                             imp["module"].split(".")[-1]
                    if needle and needle in source:
                        imports_needed.append(imp)

        return {"target": target, "callers": callers,
                "imports_needed": imports_needed}

    def find_references(self, name: str, limit: int = 200) -> list[dict]:
        limit = min(max(int(limit), 1), HARD_LIMIT)
        conn = self._conn()
        try:
            candidate_files: set[str] = set()
            for row in conn.execute(
                "SELECT DISTINCT f.path "
                "FROM imports i JOIN files f ON i.file_id = f.id "
                "WHERE i.symbol = ? OR i.alias = ? OR i.module LIKE ?",
                (name, name, f"%.{name}"),
            ):
                candidate_files.add(row[0])
            for row in conn.execute("SELECT path FROM files"):
                candidate_files.add(row[0])
        finally:
            conn.close()

        out: list[dict] = []
        for rel in sorted(candidate_files):
            abs_path = self.root / rel
            try:
                text = abs_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                if name in line:
                    out.append({"file": rel, "line": lineno,
                                "snippet": line.strip()[:200]})
                    if len(out) >= limit:
                        return out
        return out

    @staticmethod
    def _build_tree(files: list[str], max_depth: int) -> dict:
        root: dict = {"files": [], "subdirs": {}}
        for path in files:
            parts = path.split("/")
            if len(parts) > max_depth:
                parts = parts[: max_depth - 1] + ["/".join(parts[max_depth - 1:])]
            cursor = root
            for p in parts[:-1]:
                cursor = cursor["subdirs"].setdefault(
                    p, {"files": [], "subdirs": {}}
                )
            cursor["files"].append(parts[-1])
        return root
