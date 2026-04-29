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


from codemunch.paths import FileFilter

def test_skip_dotfiles_secret_patterns(tmp_path):
    f = FileFilter(tmp_path)
    (tmp_path / ".env").touch()
    (tmp_path / "id_rsa").touch()
    (tmp_path / "secrets.yaml").touch()
    (tmp_path / "ok.py").touch()
    assert f.is_skipped(tmp_path / ".env")
    assert f.is_skipped(tmp_path / "id_rsa")
    assert f.is_skipped(tmp_path / "secrets.yaml")
    assert not f.is_skipped(tmp_path / "ok.py")

def test_skip_directories(tmp_path):
    f = FileFilter(tmp_path)
    git = tmp_path / ".git" / "HEAD"
    git.parent.mkdir()
    git.touch()
    nm = tmp_path / "node_modules" / "x" / "y.js"
    nm.parent.mkdir(parents=True)
    nm.touch()
    assert f.is_skipped(git)
    assert f.is_skipped(nm)

def test_gitignore_honored(tmp_path):
    (tmp_path / ".gitignore").write_text("*.log\nbuild/\n")
    (tmp_path / "x.log").touch()
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "out.py").touch()
    (tmp_path / "ok.py").touch()
    f = FileFilter(tmp_path)
    assert f.is_skipped(tmp_path / "x.log")
    assert f.is_skipped(tmp_path / "build" / "out.py")
    assert not f.is_skipped(tmp_path / "ok.py")

def test_user_added_patterns(tmp_path):
    f = FileFilter(tmp_path, extra_skip=["*.bak"])
    (tmp_path / "old.bak").touch()
    (tmp_path / "ok.py").touch()
    assert f.is_skipped(tmp_path / "old.bak")
    assert not f.is_skipped(tmp_path / "ok.py")

def test_builtin_skip_list_cannot_be_relaxed(tmp_path):
    f = FileFilter(tmp_path, extra_skip=["!.env"])
    (tmp_path / ".env").touch()
    assert f.is_skipped(tmp_path / ".env")
