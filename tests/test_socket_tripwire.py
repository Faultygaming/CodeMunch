"""Runtime guarantee: full server lifecycle never opens a socket."""
import shutil
import socket as _socket
import sys
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "sample_repo"


def _trap_sockets(monkeypatch):
    real_init = _socket.socket.__init__

    def trap(self, *a, **kw):
        raise AssertionError(f"socket opened: family={a} kw={kw}")

    monkeypatch.setattr(_socket.socket, "__init__", trap)
    return real_init


def test_index_and_query_lifecycle_opens_no_socket(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)

    # Ensure fresh import so the trap runs during normal codepath imports too.
    for mod in list(sys.modules):
        if mod.startswith("codemunch."):
            del sys.modules[mod]

    _trap_sockets(monkeypatch)

    # Re-import under the trap
    from codemunch.indexer import Indexer
    from codemunch.query import Query

    indexer = Indexer(repo)
    indexer.reindex(force=True)

    q = Query(repo)
    assert q.search_symbols("compute") is not None
    assert q.get_symbol_source("pkg.core.compute") is not None
    assert q.get_file_outline("pkg/core.py") is not None
    assert q.get_repo_outline() is not None
    assert q.find_references("Calculator") is not None
    assert q.get_context_bundle("pkg.core.compute") is not None


def test_every_grammar_loads_without_socket(monkeypatch):
    """Load each grammar the registry names and parse its fixtures."""
    for mod in list(sys.modules):
        if mod.startswith("codemunch."):
            del sys.modules[mod]
    _trap_sockets(monkeypatch)

    from codemunch.engine import parser_for
    from codemunch.langs import all_languages, detect, extract_file

    langs = all_languages()
    assert langs
    for lang in langs:
        if lang.grammar:
            parser_for(lang.grammar).parse(b"")
    for path in sorted((FIXTURE.parent / "langs").glob("*/*")):
        if path.suffix == ".golden":
            continue
        data = path.read_bytes()
        lang = detect(path.name, data[:256])
        assert extract_file(lang, data, path.name)["symbols"]
