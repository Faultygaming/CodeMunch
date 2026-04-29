from pathlib import Path
import pytest
from codemunch.paths import PathGuard, PathTraversalError

def test_allowlist_accepts_path_inside_root(tmp_path):
    guard = PathGuard([tmp_path])
    inside = tmp_path / "sub" / "file.py"
    inside.parent.mkdir()
    inside.touch()
    assert guard.resolve_safe(str(inside)) == inside.resolve()

def test_allowlist_rejects_path_outside_root(tmp_path):
    guard = PathGuard([tmp_path])
    outside = tmp_path.parent / "elsewhere"
    with pytest.raises(PathTraversalError):
        guard.resolve_safe(str(outside))

def test_allowlist_rejects_traversal(tmp_path):
    guard = PathGuard([tmp_path])
    with pytest.raises(PathTraversalError):
        guard.resolve_safe(str(tmp_path / ".." / ".." / "etc"))

def test_allowlist_rejects_absolute_outside(tmp_path):
    guard = PathGuard([tmp_path])
    with pytest.raises(PathTraversalError):
        guard.resolve_safe("C:/Windows/System32")

def test_allowlist_accepts_root_itself(tmp_path):
    guard = PathGuard([tmp_path])
    assert guard.resolve_safe(str(tmp_path)) == tmp_path.resolve()

def test_normalize_to_forward_slashes(tmp_path):
    guard = PathGuard([tmp_path])
    inside = tmp_path / "a" / "b.py"
    inside.parent.mkdir()
    inside.touch()
    rel = guard.relpath(inside, tmp_path)
    assert "/" in rel or len(rel.split("/")) == 2
    assert "\\" not in rel
