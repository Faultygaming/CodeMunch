"""Query behaviour across languages: identity, refresh, filters, output."""
import json
import shutil
import sqlite3
from pathlib import Path

import pytest

import codemunch.langs as langs
from codemunch import server
from codemunch.engine import Language
from codemunch.indexer import Indexer, NotARepoError, MAX_FILE_BYTES
from codemunch.paths import PathGuard
from codemunch.query import Query

LANGS = Path(__file__).parent / "fixtures" / "langs"


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    shutil.copytree(LANGS, root)
    (root / ".git").mkdir()
    Indexer(root).reindex()
    return root


def _ids(result):
    return [m["id"] for m in result["matches"]]


def test_rust_cfg_twins_and_impls(repo):
    q = Query(repo)
    assert _ids(q.get_symbol_source("platform_name")) == [
        "rust/geometry.rs::platform_name", "rust/geometry.rs::platform_name#2"]
    twin = q.get_symbol_source("rust/geometry.rs::platform_name#2")
    assert twin["source"].startswith("#[cfg(not(unix))]")
    # struct Point and impl Point share a path.
    assert _ids(q.get_symbol_source("Point")) == [
        "rust/geometry.rs::Point", "rust/geometry.rs::Point#2"]
    assert q.get_symbol_source("Point::new")["id"] == "rust/geometry.rs::Point.new"
    assert q.get_symbol_source("rust/geometry.rs::Point::new")["kind"] == "method"
    # Trait impl methods: `Point.fmt` reaches the one under `Display for Point`.
    assert q.get_symbol_source("Point.fmt")["id"] == (
        "rust/geometry.rs::Display for Point.fmt")
    assert len(_ids(q.get_symbol_source("fmt"))) == 2


def test_java_overloads(repo):
    q = Query(repo)
    res = q.get_symbol_source("org.example.store.Inventory.size")
    assert _ids(res) == ["java/Inventory.java::Inventory.size",
                         "java/Inventory.java::Inventory.size#2"]
    two = q.get_symbol_source("java/Inventory.java::Inventory.size#2")
    assert "String shelf" in two["source"]
    assert q.get_symbol_source("Inventory.Shelf.Slot.depth")["kind"] == "method"


def test_shell_and_shebang_files(repo):
    q = Query(repo)
    assert _ids(q.get_symbol_source("copy_one")) == [
        "shell/deploy.sh::copy_one", "shell/deploy.sh::copy_one#2"]
    assert q.get_symbol_source("sync_all")["file"] == "shell/sync-assets"
    assert q.get_file_outline("python/make-report")["language"] == "python"


def _notes_extract(source, rel_path):
    """Test-only plug-in: `#` headings become sections."""
    lines = source.decode().splitlines(keepends=True)
    heads = []
    offset = 0
    for n, line in enumerate(lines, start=1):
        if line.startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            heads.append((level, line.strip("# \n"), offset, n))
        offset += len(line.encode())
    symbols, stack = [], []
    for i, (level, title, start, n) in enumerate(heads):
        end_i = next((j for j in range(i + 1, len(heads))
                      if heads[j][0] <= level), len(heads))
        end = heads[end_i][2] if end_i < len(heads) else len(source)
        end_line = heads[end_i][3] - 1 if end_i < len(heads) else len(lines)
        while stack and symbols[stack[-1]]["level"] >= level:
            stack.pop()
        parent = stack[-1] if stack else None
        path = (symbols[parent]["path"] + "." if parent is not None else "") + title
        symbols.append({"name": title, "path": path, "kind": "section",
                        "level": level, "parent": parent,
                        "start_byte": start, "end_byte": end,
                        "start_line": n, "end_line": end_line,
                        "signature": lines[n - 1].strip()})
        stack.append(len(symbols) - 1)
    return {"symbols": symbols, "imports": []}


NOTES = """\
# Guide
## Setup
first
## Usage
## Setup
second
"""


def test_custom_extractor_duplicate_headings(tmp_path, monkeypatch):
    extra = Language(name="notes", extensions=(".notes",),
                     extract=_notes_extract)
    reg = langs._Registry(langs.all_languages() + [extra])
    monkeypatch.setattr(langs, "registry", lambda: reg)
    (tmp_path / ".git").mkdir()
    (tmp_path / "guide.notes").write_bytes(NOTES.encode())
    q = Query(tmp_path)
    outline = q.get_file_outline("guide.notes")
    assert [s["id"] for s in outline["symbols"]] == [
        "guide.notes::Guide", "guide.notes::Guide.Setup",
        "guide.notes::Guide.Usage", "guide.notes::Guide.Setup#2"]
    assert _ids(q.get_symbol_source("Setup")) == [
        "guide.notes::Guide.Setup", "guide.notes::Guide.Setup#2"]
    second = q.get_symbol_source("guide.notes::Guide.Setup#2")
    assert second["source"] == "## Setup\nsecond\n"


def test_ambiguity_capped_at_20(tmp_path):
    (tmp_path / ".git").mkdir()
    for i in range(25):
        (tmp_path / f"m{i:02}.sh").write_text("run() { :; }\n")
    res = Query(tmp_path).get_symbol_source("run")
    assert res["count"] == 25 and len(res["matches"]) == 20
    assert res["matches"][0] == {"id": "m00.sh::run", "kind": "function",
                                 "file": "m00.sh", "lines": [1, 1],
                                 "signature": "run()"}


def test_refresh_after_rename_and_delete(repo):
    q = Query(repo)
    script = repo / "shell" / "sync-assets"
    script.write_text(script.read_text().replace("sync_all", "sync_every"))
    assert q.get_symbol_source("sync_all") == {"error": "not_found",
                                               "refreshed": True}
    assert q.get_symbol_source("sync_every")["file"] == "shell/sync-assets"
    script.unlink()
    assert q.get_context_bundle("sync_every") == {
        "id": "shell/sync-assets::sync_every", "file": "shell/sync-assets",
        "gone": True}
    assert q.get_symbol_source("sync_every") is None


def test_refresh_when_file_grows_too_big(repo):
    q = Query(repo)
    script = repo / "shell" / "sync-assets"
    script.write_text(script.read_text() + "#" * MAX_FILE_BYTES)
    res = q.get_symbol_source("sync_all")
    assert res["too_big"] is True
    assert q.get_file_outline("shell/sync-assets") == {
        "file": "shell/sync-assets", "too_big": True}


def test_outline_refreshes_changed_file(repo):
    q = Query(repo)
    (repo / "shell" / "sync-assets").write_text("#!/bin/sh\nadded() { :; }\n")
    out = q.get_file_outline("shell/sync-assets")
    assert out["refreshed"] is True
    assert [s["id"] for s in out["symbols"]] == ["shell/sync-assets::added"]
    (repo / "shell" / "sync-assets").unlink()
    assert q.get_file_outline("shell/sync-assets") == {
        "file": "shell/sync-assets", "gone": True}


def test_query_builds_missing_index(tmp_path):
    (tmp_path / "a.sh").write_text("hello() { :; }\n")
    with pytest.raises(NotARepoError):
        Query(tmp_path).search_symbols("hello")
    assert not (tmp_path / ".codemunch").exists()
    assert Query(tmp_path, allow_non_repo=True).search_symbols("hello")
    (tmp_path / ".git").mkdir()
    shutil.rmtree(tmp_path / ".codemunch")
    assert Query(tmp_path).get_symbol_source("hello")["id"] == "a.sh::hello"


def test_query_rebuilds_old_schema(repo):
    db = repo / ".codemunch" / "index.db"
    conn = sqlite3.connect(str(db))
    conn.execute("UPDATE meta SET value='1' WHERE key='schema_version'")
    conn.commit()
    conn.close()
    assert Query(repo).search_symbols("Inventory")


def test_search_filters(repo):
    q = Query(repo)
    rust = q.search_symbols("", language="rust", limit=500)
    assert rust and {r["file"] for r in rust} == {"rust/geometry.rs"}
    shell = q.search_symbols("", path_prefix="shell/", limit=500)
    assert {r["file"] for r in shell} == {"shell/deploy.sh", "shell/sync-assets"}
    assert all("id" in r for r in shell)
    # `_` is literal, not a LIKE wildcard.
    assert q.search_symbols("clea_up") == []
    assert q.search_symbols("cleanup")[0]["name"] == "cleanup"
    assert q.search_symbols("copy_one")[0]["name"] == "copy_one"
    # Exact name before longer matches.
    assert q.search_symbols("size")[0]["name"] == "size"


def test_find_references_whole_words_and_filters(repo):
    q = Query(repo)
    refs = q.find_references("Point", language="rust")
    assert refs and all(r["file"] == "rust/geometry.rs" for r in refs)
    assert any(r["file"].endswith(".golden") for r in q.find_references("Point"))
    lines = {r["line"] for r in refs}
    text = (repo / "rust" / "geometry.rs").read_text(encoding="utf-8").splitlines()
    assert not any("Points" in text[n - 1] for n in lines)
    norm = next(r for r in q.find_references("sqrt"))
    assert norm["in"] == "rust/geometry.rs::Point.norm"
    assert q.find_references("TARGET_DIR", language="rust") == []
    hits = q.find_references("TARGET_DIR", path_prefix="shell")
    assert {r["file"] for r in hits} == {"shell/deploy.sh",
                                         "shell/deploy.sh.golden"}
    assert q.find_references("TARGET_DIR", path_prefix="shell/sync") == []
    assert q.find_references("TARGET") == []


def test_render_is_compact_and_drops_nulls():
    text = server.render({"a": None, "b": [{"c": None, "d": 1}], "e": "x"})
    assert text == '{"b":[{"d":1}],"e":"x"}'
    assert json.loads(server.render(None)) == {"error": "not_found"}


def test_server_dispatch_symbol_and_legacy_arg(repo, monkeypatch):
    monkeypatch.setattr(server, "_GUARD", PathGuard([repo]))
    got = server._dispatch("get_symbol_source", {
        "repo_path": str(repo), "symbol": "Point::new"})
    assert got["id"] == "rust/geometry.rs::Point.new"
    legacy = server._dispatch("get_symbol_source", {
        "repo_path": str(repo), "qualified_name": "report.render"})
    assert legacy["id"] == "python/report.py::render"
    narrowed = server._dispatch("get_context_bundle", {
        "repo_path": str(repo), "symbol": "size",
        "file": "java/Inventory.java"})
    assert narrowed["ambiguous"] is True
    status = server._dispatch("index_status", {"path": str(repo)})
    assert status["languages"]["rust"] == 1
