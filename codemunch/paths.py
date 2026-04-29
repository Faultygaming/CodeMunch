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
