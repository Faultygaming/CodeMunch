"""Path safety: allowlist enforcement and normalization."""
from __future__ import annotations
import os
from pathlib import Path
from typing import Iterable


class PathTraversalError(Exception):
    """Raised when a path resolves outside the allowed roots."""


class PathGuard:
    """Resolve user-supplied paths against an allowlist of roots.

    Resolution always follows symlinks (Path.resolve()), so a symlink inside
    an allowed root pointing outside will be rejected.
    """

    def __init__(self, allowed_roots: Iterable[Path]):
        self._roots = [Path(r).resolve() for r in allowed_roots]
        if not self._roots:
            raise ValueError("at least one allowed root required")

    def resolve_safe(self, user_path: str) -> Path:
        """Resolve user_path and verify it is under some allowed root.

        Raises PathTraversalError on any escape.
        """
        candidate = Path(user_path).resolve(strict=False)
        for root in self._roots:
            try:
                common = Path(os.path.commonpath([str(candidate), str(root)]))
            except ValueError:
                continue  # different drives on Windows
            if common == root:
                return candidate
        raise PathTraversalError(
            f"path {user_path!r} resolves outside allowed roots"
        )

    def relpath(self, child: Path, root: Path) -> str:
        """Return forward-slash relative path of child under root."""
        rel = child.resolve().relative_to(Path(root).resolve())
        return rel.as_posix()


import pathspec

# Hard-coded skip patterns. Users may extend, never override.
_BUILTIN_SKIP = [
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.crt", "*.cer",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "*_rsa", "*_dsa",
    ".aws/credentials", ".ssh/**", "secrets.yaml", "secrets.json",
    ".git/", ".hg/", ".svn/", "node_modules/", "__pycache__/", ".venv/", "venv/",
    "*.pyc", "*.pyo", "*.so", "*.dll", "*.exe", "*.dylib",
]


class FileFilter:
    """Decide whether a file should be skipped during indexing.

    Combines (in order):
      1. Built-in skip list (cannot be relaxed)
      2. .gitignore at root (if present)
      3. User-added extra patterns
    """

    def __init__(self, root: Path, extra_skip: list[str] | None = None):
        self._root = Path(root).resolve()
        self._builtin = pathspec.PathSpec.from_lines(
            "gitwildmatch", _BUILTIN_SKIP
        )
        gi = self._root / ".gitignore"
        gi_lines = gi.read_text().splitlines() if gi.exists() else []
        self._gitignore = pathspec.PathSpec.from_lines("gitwildmatch", gi_lines)
        self._extra = pathspec.PathSpec.from_lines(
            "gitwildmatch", extra_skip or []
        )

    def is_skipped(self, path: Path) -> bool:
        try:
            rel = Path(path).resolve().relative_to(self._root)
        except ValueError:
            return True  # outside root → not our problem, skip
        rel_posix = rel.as_posix()
        # Built-in always wins; negations in extra cannot un-skip.
        if self._builtin.match_file(rel_posix):
            return True
        if self._gitignore.match_file(rel_posix):
            return True
        if self._extra.match_file(rel_posix):
            return True
        return False
