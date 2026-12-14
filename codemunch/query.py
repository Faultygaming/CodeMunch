"""Query layer: SQL → tool response shapes."""
from __future__ import annotations
import hashlib
import sqlite3
from pathlib import Path

from codemunch.db import SCHEMA_VERSION, connect, stored_version
from codemunch.ident import make_id, split_id

HARD_LIMIT = 500
MAX_AMBIGUOUS = 20

_SYM_COLS = (
    "s.id, s.name, s.path, s.ordinal, s.qualified, s.kind, f.path, "
    "s.start_line, s.end_line, s.start_byte, s.end_byte, s.def_byte, "
    "s.signature, s.docstring, f.sha256"
)


def _sym_row(r) -> dict:
    keys = ("rowid", "name", "path", "ordinal", "qualified", "kind", "file",
            "start_line", "end_line", "start_byte", "end_byte", "def_byte",
            "signature", "docstring", "sha256")
    d = dict(zip(keys, r))
    d["id"] = make_id(d["file"], d["path"], d["ordinal"])
    return d


def _brief(d: dict) -> dict:
    return {"id": d["id"], "kind": d["kind"], "file": d["file"],
            "start_line": d["start_line"], "end_line": d["end_line"],
            "signature": d["signature"]}


class Query:
    def __init__(self, repo_root: Path):
        self.root = Path(repo_root).resolve()
        self.db_path = self.root / ".codemunch" / "index.db"

    def _conn(self) -> sqlite3.Connection:
        return connect(self.db_path)

    def index_status(self) -> dict:
        """Counts from the index as it is; never builds or rebuilds it."""
        empty = {"file_count": 0, "symbol_count": 0, "indexed_at": 0,
                 "db_path": str(self.db_path)}
        if not self.db_path.exists():
            return empty
        conn = self._conn()
        try:
            version = stored_version(conn)
            if version != str(SCHEMA_VERSION):
                return {**empty, "schema_outdated": True}
            (fc,) = conn.execute("SELECT count(*) FROM files").fetchone()
            (sc,) = conn.execute("SELECT count(*) FROM symbols").fetchone()
            (at,) = conn.execute("SELECT max(indexed_at) FROM files").fetchone()
            languages = dict(conn.execute(
                "SELECT language, count(*) FROM files GROUP BY language "
                "ORDER BY count(*) DESC, language"))
            (big_count,) = conn.execute(
                "SELECT count(*) FROM skipped_files").fetchone()
            big = [{"file": r[0], "size": r[1]} for r in conn.execute(
                "SELECT path, size FROM skipped_files ORDER BY path LIMIT 20")]
            return {"file_count": fc, "symbol_count": sc,
                    "indexed_at": at or 0, "db_path": str(self.db_path),
                    "languages": languages,
                    "too_big": {"count": big_count, "files": big}}
        finally:
            conn.close()

    def search_symbols(self, query: str, kind: str | None = None,
                       limit: int = 50) -> list[dict]:
        limit = min(max(int(limit), 1), HARD_LIMIT)
        conn = self._conn()
        try:
            sql = (
                "SELECT s.name, s.qualified, s.kind, f.path, "
                "       s.start_line, s.end_line, s.signature, "
                "       SUBSTR(COALESCE(s.docstring, ''), 1, 200), "
                "       s.path, s.ordinal "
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
                    "id": make_id(r[3], r[8], r[9]),
                    "name": r[0], "qualified": r[1], "kind": r[2],
                    "file": r[3], "start_line": r[4], "end_line": r[5],
                    "signature": r[6], "docstring_preview": r[7],
                }
                for r in conn.execute(sql, params)
            ]
        finally:
            conn.close()

    def _resolve(self, conn, text: str, file: str | None) -> list[dict]:
        """Find symbols for an id, qualified name, path or name.

        Order: exact id, exact qualified name, then a dot- or
        space-bounded suffix of the path or qualified name. The first
        step with any match wins; the caller handles several matches.
        """
        text = text.strip()
        if file is not None:
            file = file.replace("\\", "/").removeprefix("./")
        parts = split_id(text)
        if parts is not None:
            id_file, guesses = parts
            known = conn.execute(
                "SELECT 1 FROM files WHERE path = ?", (id_file,)
            ).fetchone()
            if known and (file is None or file == id_file):
                for path, ordinal in guesses:
                    rows = conn.execute(
                        f"SELECT {_SYM_COLS} FROM symbols s "
                        "JOIN files f ON s.file_id = f.id "
                        "WHERE f.path = ? AND s.path = ? AND s.ordinal = ?",
                        (id_file, path, ordinal),
                    ).fetchall()
                    if rows:
                        return [_sym_row(r) for r in rows]
                # The file part names an indexed file: look up the rest in it.
                file, text = id_file, guesses[-1][0]
        name = text.replace("::", ".")
        where_file = " AND f.path = :file" if file is not None else ""
        params = {"t": name, "n": len(name), "file": file}
        order = " ORDER BY f.path, s.start_line"
        rows = conn.execute(
            f"SELECT {_SYM_COLS} FROM symbols s JOIN files f ON s.file_id = f.id "
            f"WHERE s.qualified = :t{where_file}{order}", params,
        ).fetchall()
        if not rows:
            rows = conn.execute(
                f"SELECT {_SYM_COLS} FROM symbols s JOIN files f ON s.file_id = f.id "
                "WHERE (s.path = :t OR s.name = :t "
                "  OR (length(s.path) > :n AND substr(s.path, -:n) = :t "
                "      AND substr(s.path, -:n - 1, 1) IN ('.', ' ')) "
                "  OR (length(s.qualified) > :n AND substr(s.qualified, -:n) = :t "
                "      AND substr(s.qualified, -:n - 1, 1) IN ('.', ' ')))"
                f"{where_file}{order}", params,
            ).fetchall()
        return [_sym_row(r) for r in rows]

    def _lookup(self, conn, text: str, file: str | None):
        """One symbol dict, an ambiguity result, or None."""
        rows = self._resolve(conn, text, file)
        if not rows:
            return None
        if len(rows) > 1:
            return {"ambiguous": True, "count": len(rows),
                    "matches": [_brief(d) for d in rows[:MAX_AMBIGUOUS]]}
        return rows[0]

    def get_symbol_source(self, symbol: str,
                          include_decorators: bool = True,
                          file: str | None = None) -> dict | None:
        conn = self._conn()
        try:
            found = self._lookup(conn, symbol, file)
        finally:
            conn.close()
        if found is None or found.get("ambiguous"):
            return found
        d = found
        abs_path = self.root / d["file"]
        base = {"id": d["id"], "name": d["name"], "kind": d["kind"],
                "file": d["file"], "start_line": d["start_line"],
                "end_line": d["end_line"]}
        try:
            data = abs_path.read_bytes()
        except OSError:
            return {**base, "stale": True}
        if hashlib.sha256(data).hexdigest() != d["sha256"]:
            return {**base, "stale": True}
        start = d["start_byte"] if include_decorators else d["def_byte"]
        start_line = d["start_line"] + data.count(b"\n", d["start_byte"], start)
        source = data[start:d["end_byte"]].decode("utf-8", errors="replace")
        return {
            **base,
            "start_line": start_line,
            "source": source,
            "signature": d["signature"],
            "docstring": d["docstring"],
            "stale": False,
        }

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
                {"id": make_id(file, r[6], r[7]),
                 "name": r[0], "qualified": r[1], "kind": r[2],
                 "start_line": r[3], "end_line": r[4], "signature": r[5]}
                for r in conn.execute(
                    "SELECT name, qualified, kind, start_line, end_line, "
                    "signature, path, ordinal "
                    "FROM symbols WHERE file_id = ? ORDER BY start_line, id",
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

    def get_context_bundle(self, symbol: str,
                           include_callers: bool = True,
                           include_imports: bool = True,
                           max_callers: int = 5,
                           file: str | None = None) -> dict | None:
        target = self.get_symbol_source(symbol, file=file)
        if target is not None and target.get("ambiguous"):
            return target
        if target is None or target.get("stale"):
            return {"target": target, "callers": [], "imports_needed": []}

        callers = []
        if include_callers:
            for ref in self.find_references(target["name"],
                                            limit=max_callers * 4):
                if (ref["file"] == target["file"]
                        and target["start_line"] <= ref["line"] <= target["end_line"]):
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
