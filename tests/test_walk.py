"""The indexer's file walk: ignore files, git dirs, binary and big files."""
import os
import sqlite3

import pytest

import codemunch.indexer as indexer_mod
from codemunch import server
from codemunch.indexer import Indexer, MAX_FILE_BYTES
from codemunch.paths import FileFilter, PathGuard
from codemunch.query import Query


def _write(root, files):
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content)


def _indexed(repo):
    conn = sqlite3.connect(str(repo / ".codemunch" / "index.db"))
    try:
        return {r[0]: r[1] for r in conn.execute("SELECT path, language FROM files")}
    finally:
        conn.close()


def test_nested_gitignore(tmp_path):
    _write(tmp_path, {
        ".gitignore": "*.tmp\ngen/\n",
        "local.txt": "x",
        "a.tmp": "x",
        "gen/out.py": "x = 1\n",
        "sub/.gitignore": "local.txt\n!keep.tmp\n/only_here.txt\n",
        "sub/local.txt": "x",
        "sub/keep.tmp": "x",
        "sub/only_here.txt": "x",
        "sub/deeper/only_here.txt": "x",
        "sub/deeper/local.txt": "x",
        "sub/gen/out.py": "x = 2\n",
    })
    Indexer(tmp_path).reindex()
    assert set(_indexed(tmp_path)) == {
        ".gitignore", "local.txt", "sub/.gitignore", "sub/keep.tmp",
        "sub/deeper/only_here.txt",
    }
    f = FileFilter(tmp_path)
    assert f.is_skipped(tmp_path / "sub" / "deeper" / "local.txt")
    assert f.is_skipped(tmp_path / "gen" / "out.py")
    assert not f.is_skipped(tmp_path / "sub" / "keep.tmp")


def test_ignored_dir_is_not_entered(tmp_path, monkeypatch):
    _write(tmp_path, {".gitignore": "cache/\n", "cache/a/b.py": "x = 1\n",
                      "ok.py": "x = 1\n"})
    entered = []
    real_walk = os.walk

    def spy(top, *a, **kw):
        for dirpath, dirnames, filenames in real_walk(top, *a, **kw):
            entered.append(os.path.relpath(dirpath, top))
            yield dirpath, dirnames, filenames

    monkeypatch.setattr(indexer_mod.os, "walk", spy)
    Indexer(tmp_path).reindex()
    assert not any(d.startswith("cache") for d in entered)


def test_always_pruned_dirs(tmp_path):
    files = {f"{d}/x.py": "x = 1\n" for d in (
        "node_modules", "a/__pycache__", ".venv", "venv", ".gradle",
        ".cxx", ".hg", ".svn", "deep/node_modules")}
    files[".codemunchignore"] = "!node_modules/\n"
    files["kept.py"] = "x = 1\n"
    _write(tmp_path, files)
    Indexer(tmp_path).reindex()
    assert set(_indexed(tmp_path)) == {".codemunchignore", "kept.py"}


def test_git_info_exclude(tmp_path):
    _write(tmp_path, {".git/info/exclude": "private.py\n",
                      ".git/HEAD": "ref: refs/heads/main\n",
                      "private.py": "x = 1\n", "public.py": "x = 1\n"})
    Indexer(tmp_path).reindex()
    assert set(_indexed(tmp_path)) == {"public.py"}


@pytest.mark.parametrize("absolute", [False, True])
def test_worktree_git_file(tmp_path, absolute):
    main = tmp_path / "main"
    wt_gitdir = main / ".git" / "worktrees" / "wt"
    _write(main, {".git/info/exclude": "private.py\n"})
    _write(wt_gitdir, {"commondir": "../..\n", "HEAD": "x\n"})
    wt = tmp_path / "wt"
    target = str(wt_gitdir) if absolute else "../main/.git/worktrees/wt"
    _write(wt, {".git": f"gitdir: {target}\n", "private.py": "x = 1\n",
                "public.py": "x = 1\n"})
    Indexer(wt).reindex()
    assert set(_indexed(wt)) == {"public.py"}


def test_codemunchignore_on_top_but_secrets_win(tmp_path):
    _write(tmp_path, {
        ".gitignore": "generated/\n",
        ".codemunchignore": "!generated/\ndocs/\n!.env\n",
        "generated/api.py": "x = 1\n",
        "docs/guide.txt": "x",
        ".env": "TOKEN=1\n",
    })
    Indexer(tmp_path).reindex()
    assert set(_indexed(tmp_path)) == {".gitignore", ".codemunchignore",
                                       "generated/api.py"}


def test_secret_dirs_at_any_depth(tmp_path):
    _write(tmp_path, {"home/.ssh/config": "Host x\n",
                      "home/.aws/credentials": "[default]\n",
                      "home/notes.txt": "x"})
    Indexer(tmp_path).reindex()
    assert set(_indexed(tmp_path)) == {"home/notes.txt"}


def test_binary_files_skipped(tmp_path):
    late_nul = b"a" * 9000 + b"\0"
    _write(tmp_path, {"blob.dat": b"abc\0def", "late.txt": late_nul,
                      "ok.py": "x = 1\n"})
    stats = Indexer(tmp_path).reindex()
    assert stats["binary"] == 1
    assert set(_indexed(tmp_path)) == {"late.txt", "ok.py"}


def test_text_files_stored_with_language(tmp_path):
    _write(tmp_path, {"notes.txt": "plain\n", "conf/app.ini": "a = 1\n",
                      "run.sh": "f() { :; }\n", "tool": "#!/bin/sh\ng() { :; }\n",
                      "Main.java": "class Main {}\n", "lib.rs": "fn f() {}\n"})
    Indexer(tmp_path).reindex()
    assert _indexed(tmp_path) == {
        "notes.txt": "text", "conf/app.ini": "text", "run.sh": "shell",
        "tool": "shell", "Main.java": "java", "lib.rs": "rust",
    }
    status = Query(tmp_path).index_status()
    assert status["languages"] == {"text": 2, "java": 1, "rust": 1, "shell": 2}


def test_too_big_listed_then_indexed_when_small(tmp_path):
    big = tmp_path / "big.txt"
    big.write_bytes(b"x" * (MAX_FILE_BYTES + 1))
    _write(tmp_path, {"ok.py": "x = 1\n"})
    stats = Indexer(tmp_path).reindex()
    assert stats["too_big"] == 1
    assert "big.txt" not in _indexed(tmp_path)
    status = Query(tmp_path).index_status()
    assert status["too_big"] == {
        "count": 1, "files": [{"file": "big.txt", "size": MAX_FILE_BYTES + 1}]}

    big.write_text("small now\n")
    Indexer(tmp_path).reindex()
    assert "big.txt" in _indexed(tmp_path)
    assert Query(tmp_path).index_status()["too_big"]["count"] == 0


def test_unchanged_files_are_not_read(tmp_path, monkeypatch):
    _write(tmp_path, {"a.py": "x = 1\n", "b.txt": "y\n"})
    Indexer(tmp_path).reindex()
    opened = []

    real_read = indexer_mod._read_regular

    def spy_read(path, *a, **kw):
        opened.append(str(path))
        return real_read(path, *a, **kw)

    monkeypatch.setattr(indexer_mod, "_read_regular", spy_read)
    stats = Indexer(tmp_path).reindex()
    assert opened == []
    assert stats["skipped"] == 2 and stats["indexed"] == 0
    (tmp_path / "b.txt").write_text("changed\n")
    Indexer(tmp_path).reindex()
    assert [os.path.basename(p) for p in opened] == ["b.txt"]


def test_touched_file_not_reparsed(tmp_path):
    _write(tmp_path, {"a.py": "x = 1\n"})
    Indexer(tmp_path).reindex()
    p = tmp_path / "a.py"
    st = p.stat()
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
    stats = Indexer(tmp_path).reindex()
    assert stats["indexed"] == 0 and stats["skipped"] == 1
    stats = Indexer(tmp_path).reindex()
    assert stats["skipped"] == 1


def test_symlinks_not_followed(tmp_path):
    outside = tmp_path / "outside"
    _write(outside, {"secret.py": "x = 1\n"})
    repo = tmp_path / "repo"
    _write(repo, {"ok.py": "x = 1\n"})
    try:
        (repo / "link.py").symlink_to(outside / "secret.py")
        (repo / "linkdir").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not supported on this platform")
    Indexer(repo).reindex()
    assert set(_indexed(repo)) == {"ok.py"}


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs")
def test_fifo_not_read(tmp_path):
    _write(tmp_path, {"ok.py": "x = 1\n"})
    os.mkfifo(tmp_path / "pipe")
    Indexer(tmp_path).reindex()
    assert set(_indexed(tmp_path)) == {"ok.py"}


def test_schema_change_rebuilds(tmp_path):
    _write(tmp_path, {"a.py": "def f():\n    pass\n"})
    Indexer(tmp_path).reindex()
    conn = sqlite3.connect(str(tmp_path / ".codemunch" / "index.db"))
    conn.execute("UPDATE meta SET value='1' WHERE key='schema_version'")
    conn.commit()
    conn.close()
    assert Query(tmp_path).index_status().get("schema_outdated") is True
    stats = Indexer(tmp_path).reindex()
    assert stats["indexed"] == 1


@pytest.fixture
def guard(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "_GUARD", PathGuard([tmp_path]))
    return tmp_path


def test_index_folder_refuses_non_repo(guard):
    _write(guard, {"a.py": "x = 1\n"})
    with pytest.raises(indexer_mod.NotARepoError):
        server._dispatch("index_folder", {"path": str(guard)})
    assert not (guard / ".codemunch").exists()
    stats = server._dispatch("index_folder", {"path": str(guard),
                                              "allow_non_repo": True})
    assert stats["indexed"] == 1


def test_index_folder_accepts_worktree_pointer(guard):
    _write(guard, {".git": "gitdir: /nowhere\n", "a.py": "x = 1\n"})
    stats = server._dispatch("index_folder", {"path": str(guard)})
    assert stats["indexed"] == 1


def test_symlinked_ignore_files_are_not_read(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".git" / "info").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "ign").write_text("kept.txt\n")
    (repo / "kept.txt").write_text("x\n")
    try:
        for name in (".gitignore", ".codemunchignore"):
            (repo / name).symlink_to(outside / "ign")
        (repo / ".git" / "info" / "exclude").symlink_to(outside / "ign")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not supported")
    assert not FileFilter(repo).skip_file("kept.txt")


def test_ignore_file_read_is_capped(tmp_path, monkeypatch):
    # The tripwire test re-imports codemunch, so patch the module
    # FileFilter actually came from.
    monkeypatch.setitem(FileFilter.__init__.__globals__, "IGNORE_FILE_MAX", 16)
    (tmp_path / ".gitignore").write_text("a.txt\n" + "#" * 64 + "\nb.txt\n")
    f = FileFilter(tmp_path)
    assert f.skip_file("a.txt")
    assert not f.skip_file("b.txt")
