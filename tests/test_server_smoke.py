"""Smoke-test the server module imports cleanly and registers tools.

We don't run the stdio loop in tests — that's exercised by Task 24 (tripwire).
"""


def test_server_import_does_not_open_socket():
    import socket as _socket_mod
    sentinel = []
    real_socket = _socket_mod.socket.__init__

    def trap(self, *a, **kw):
        sentinel.append(("socket-opened", a, kw))
        return real_socket(self, *a, **kw)

    _socket_mod.socket.__init__ = trap
    try:
        import sys
        if "codemunch.server" in sys.modules:
            del sys.modules["codemunch.server"]
        import codemunch.server  # noqa: F401
    finally:
        _socket_mod.socket.__init__ = real_socket
    assert sentinel == [], (
        "Importing codemunch.server opened a socket: " + repr(sentinel)
    )


def test_build_tool_list():
    from codemunch.server import build_tools
    tools = build_tools()
    names = {t.name for t in tools}
    assert names == {
        "index_folder", "index_status",
        "search_symbols", "get_symbol_source",
        "get_file_outline", "get_repo_outline",
        "find_references", "get_context_bundle",
    }
