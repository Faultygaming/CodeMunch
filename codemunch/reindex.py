"""Refresh an existing index from the command line, for editor and git hooks.

Only a repository that already has `.codemunch/index.db` is touched, so a
hook firing in a random directory never starts a new index there. The
nearest such repository at or above the given path wins, which picks the
worktree rather than the checkout that contains it.
"""

import argparse
import json
import os
import sys
from pathlib import Path

from codemunch.db import UnsafeIndexError
from codemunch.indexer import Indexer

EXIT_NO_INDEX = 3
EXIT_FAILED = 5

try:
    import fcntl

    def _lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX)
except ImportError:  # Windows
    import msvcrt

    def _lock(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_LOCK, 1)


def find_indexed_repo(start: Path) -> Path | None:
    p = start.resolve()
    if not p.is_dir():
        p = p.parent
    for d in (p, *p.parents):
        if (d / ".codemunch" / "index.db").is_file() and (d / ".git").exists():
            return d
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="codemunch-reindex",
        description="Incrementally refresh the CodeMunch index that covers PATH.")
    parser.add_argument("path", nargs="?", default=".",
                        help="A file or directory inside an indexed repository.")
    parser.add_argument("--quiet", action="store_true",
                        help="Print nothing; report through the exit status.")
    args = parser.parse_args(argv)

    repo = find_indexed_repo(Path(args.path))
    if repo is None:
        return EXIT_NO_INDEX

    index_dir = repo / ".codemunch"
    if index_dir.is_symlink():
        return EXIT_FAILED
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(index_dir / "reindex.lock", flags, 0o600)
    except OSError:
        return EXIT_FAILED
    try:
        try:
            # Wait for a run in progress: it may have walked past this change.
            _lock(fd)
            stats = Indexer(repo).reindex()
        except (UnsafeIndexError, OSError) as e:
            if not args.quiet:
                print(json.dumps({"error": type(e).__name__, "detail": str(e)}),
                      file=sys.stderr)
            return EXIT_FAILED
    finally:
        os.close(fd)
    if not args.quiet:
        print(json.dumps({"repo": str(repo), **stats}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
