"""Time a full and a forced reindex of a generated repo.

Usage: python -m bench.reindex_bench DIR [FILES] [CLASSES] [METHODS]

Builds DIR/repo with FILES Python files, each holding CLASSES classes of
METHODS methods, so most symbols have a parent row. A forced reindex
deletes every file row first, which cascades to all symbols.
"""
from __future__ import annotations
import shutil
import sys
import time
from pathlib import Path

from codemunch.indexer import Indexer


def build(repo: Path, files: int, classes: int, methods: int) -> None:
    if repo.exists():
        shutil.rmtree(repo)
    (repo / ".git").mkdir(parents=True)
    for f in range(files):
        lines = []
        for c in range(classes):
            lines.append(f"class Widget{c}:")
            for m in range(methods):
                lines.append(f"    def step{m}(self, x):")
                lines.append(f"        return x + {m}")
            lines.append("")
        pkg = repo / f"pkg{f % 20}"
        pkg.mkdir(exist_ok=True)
        (pkg / f"mod{f}.py").write_text("\n".join(lines))


def main() -> None:
    base = Path(sys.argv[1])
    files, classes, methods = (int(a) for a in (sys.argv[2:] + ["300", "10", "10"])[:3])
    repo = base / "repo"
    build(repo, files, classes, methods)
    t = time.perf_counter()
    first = Indexer(repo).reindex()
    t_first = time.perf_counter() - t
    t = time.perf_counter()
    forced = Indexer(repo).reindex(force=True)
    t_forced = time.perf_counter() - t
    import sqlite3
    conn = sqlite3.connect(repo / ".codemunch" / "index.db")
    (syms,) = conn.execute("SELECT count(*) FROM symbols").fetchone()
    conn.close()
    print(f"files={first['indexed']} symbols={syms} "
          f"first={t_first:.2f}s forced={t_forced:.2f}s "
          f"(forced indexed {forced['indexed']})")


if __name__ == "__main__":
    main()
