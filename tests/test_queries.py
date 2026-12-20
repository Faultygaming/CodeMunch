"""Query behaviour across languages: identity, refresh, filters, output."""
import json
import shutil
import sqlite3
from pathlib import Path

import pytest

from codemunch import server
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


NOTES = """\
# Guide
## Setup
first
## Usage
## Setup
second
"""


def test_markdown_duplicate_headings(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / "guide.md").write_bytes(NOTES.encode())
    q = Query(tmp_path)
    outline = q.get_file_outline("guide.md")
    assert [s["id"] for s in outline["symbols"]] == [
        "guide.md::Guide", "guide.md::Guide.Setup",
        "guide.md::Guide.Usage", "guide.md::Guide.Setup#2"]
    assert _ids(q.get_symbol_source("Setup")) == [
        "guide.md::Guide.Setup", "guide.md::Guide.Setup#2"]
    second = q.get_symbol_source("guide.md::Guide.Setup#2")
    assert second["source"] == "## Setup\nsecond\n"


def test_heading_with_double_colon_resolves_by_id(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / "api.md").write_text("# Use Lamp::on\n\nx\n", newline="\n")
    q = Query(tmp_path)
    sid = q.get_file_outline("api.md")["symbols"][0]["id"]
    assert sid == "api.md::Use Lamp::on"
    assert q.get_symbol_source(sid)["source"] == "# Use Lamp::on\n\nx\n"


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


BURNER = '''\
class Burner:
    """Holds the flame."""

    def ignite(self):
        return True

    def dim(self, level):
        return level
'''

BURNER_NOTES = """\
# Maintainer notes

## `Burner`

Keeps the flame steady.
- `ignite()` needs a lit match.
- `dim` lowers the output; see `Burner.dim`.
- ignite without ticks is not a note.
- `start` then ignite then `stop` is not one either.

### Tuning

Call `ignite` once per start.

## Other

`ignite` here belongs to another section.
"""


@pytest.fixture
def notes_repo(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / "lamp").mkdir()
    (tmp_path / "lamp" / "burner.py").write_text(BURNER)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "notes.md").write_text(BURNER_NOTES)
    (tmp_path / "README.md").write_text("# Burner\n\nTop-level note.\n")
    return tmp_path


def test_notes_for_class(notes_repo):
    q = Query(notes_repo)
    res = q.get_symbol_source("Burner")
    assert res["kind"] == "class"
    assert res["notes"] == ["README.md::Burner",
                            "docs/notes.md::Maintainer notes.Burner"]
    # Sections stay reachable by id and by names no code symbol has.
    assert q.get_symbol_source("README.md::Burner")["kind"] == "section"
    assert q.get_symbol_source("Tuning")["kind"] == "section"


def test_code_beats_sections_and_patches(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / "wick.rs").write_text("pub struct Wick;\n")
    (tmp_path / "notes.md").write_text("## Wick\n\nTrim it.\n")
    (tmp_path / "0001.patch").write_text(
        "From 1234567 Mon Sep 17 00:00:00 2001\n"
        "Subject: [PATCH] Shorten the Wick\n\nBody.\n")
    q = Query(tmp_path)
    res = q.get_symbol_source("Wick")
    assert res["id"] == "wick.rs::Wick"
    assert res["notes"] == ["notes.md::Wick"]
    assert q.get_symbol_source("Trim", file="notes.md") is None
    assert q.get_symbol_source("Wick", file="notes.md")["kind"] == "section"


def test_notes_for_method(notes_repo):
    q = Query(notes_repo)
    sec = "docs/notes.md::Maintainer notes.Burner"
    assert q.get_symbol_source("Burner.ignite")["notes"] == [
        {"id": sec, "line": 6, "text": "- `ignite()` needs a lit match."},
        {"id": sec, "line": 13, "text": "Call `ignite` once per start."}]
    assert [n["line"] for n in q.get_symbol_source("Burner.dim")["notes"]] == [7]


def test_notes_follow_edited_markdown(notes_repo):
    q = Query(notes_repo)
    q.get_symbol_source("Burner")
    md = notes_repo / "docs" / "notes.md"
    md.write_text("# Intro\n\n" + BURNER_NOTES)
    notes = q.get_symbol_source("Burner.ignite")["notes"]
    assert [n["line"] for n in notes] == [8, 15]


def test_context_bundle_note_text(notes_repo):
    q = Query(notes_repo)
    bundle = q.get_context_bundle("Burner", include_callers=False)
    assert "Top-level note." in bundle["notes"]
    assert "Keeps the flame steady." in bundle["notes"]
    assert "notes_truncated" not in bundle
    method = q.get_context_bundle("Burner.dim", include_callers=False)
    assert method["notes"] == "- `dim` lowers the output; see `Burner.dim`."
    big = "## Burner\n\n" + "a long line of notes text\n" * 400
    (notes_repo / "README.md").write_text(big)
    bundle = Query(notes_repo).get_context_bundle("Burner", include_callers=False)
    assert len(bundle["notes"].encode()) <= 4096
    assert bundle["notes_truncated"] is True
