"""codemunch MCP stdio server.

Tool registration + handler dispatch. No network, no subprocess.
"""
from __future__ import annotations
import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

from codemunch.indexer import Indexer, NotARepoError, require_repo
from codemunch.paths import PathGuard, PathTraversalError
from codemunch.query import Query
from codemunch.redact import redact

_GUARD: PathGuard | None = None


def _safe_repo(path: str) -> Path:
    if _GUARD is None:
        raise RuntimeError("server not initialized with allow-roots")
    return _GUARD.resolve_safe(path)


def build_tools() -> list[Tool]:
    return [
        Tool(name="index_folder",
             description=(
                 "(Re)index a local repo. Path must be inside an allowed root "
                 "and contain .git (file or directory) unless allow_non_repo "
                 "is true. Honors .gitignore files at every level, "
                 ".git/info/exclude, .codemunchignore and a built-in secret "
                 "skip list. Skips binary files; lists files over 500 KiB."),
             inputSchema={
                 "type": "object",
                 "properties": {"path": {"type": "string"},
                                "force": {"type": "boolean", "default": False},
                                "allow_non_repo": {"type": "boolean",
                                                   "default": False}},
                 "required": ["path"],
             }),
        Tool(name="index_status",
             description=(
                 "Index status for repo: file_count, symbol_count, files per "
                 "language, indexed_at, db_path, and files skipped as too "
                 "big (first 20)."),
             inputSchema={
                 "type": "object",
                 "properties": {"path": {"type": "string"}},
                 "required": ["path"],
             }),
        Tool(name="search_symbols",
             description="Find Python symbols by case-insensitive substring match against name + qualified name. Optionally filter by kind: function|class|method|constant.",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "repo_path": {"type": "string"},
                     "query": {"type": "string"},
                     "kind": {"type": "string"},
                     "limit": {"type": "integer", "default": 50},
                 },
                 "required": ["repo_path", "query"],
             }),
        Tool(name="get_symbol_source",
             description="Return exact source bytes for a qualified symbol (e.g. 'pkg.core.compute'). Re-validates file sha256; returns {stale: true} if file changed since indexing.",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "repo_path": {"type": "string"},
                     "qualified_name": {"type": "string"},
                     "include_decorators": {"type": "boolean", "default": True},
                 },
                 "required": ["repo_path", "qualified_name"],
             }),
        Tool(name="get_file_outline",
             description="Return symbols (no bodies) and imports for one file.",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "repo_path": {"type": "string"},
                     "file": {"type": "string"},
                 },
                 "required": ["repo_path", "file"],
             }),
        Tool(name="get_repo_outline",
             description="Return nested tree of dirs/files plus aggregate counts.",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "repo_path": {"type": "string"},
                     "max_depth": {"type": "integer", "default": 4},
                 },
                 "required": ["repo_path"],
             }),
        Tool(name="find_references",
             description="Approximate reference search via imports table + content scan. NOT a full call graph; use with verification.",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "repo_path": {"type": "string"},
                     "name": {"type": "string"},
                     "limit": {"type": "integer", "default": 200},
                 },
                 "required": ["repo_path", "name"],
             }),
        Tool(name="get_context_bundle",
             description="Target symbol source + up to N callers + imports the target uses.",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "repo_path": {"type": "string"},
                     "qualified_name": {"type": "string"},
                     "include_callers": {"type": "boolean", "default": True},
                     "include_imports": {"type": "boolean", "default": True},
                     "max_callers": {"type": "integer", "default": 5},
                 },
                 "required": ["repo_path", "qualified_name"],
             }),
    ]


def _redact_dict(obj: Any) -> Any:
    """Recursively run redact() on every string in a JSON-able structure."""
    if isinstance(obj, str):
        return redact(obj)
    if isinstance(obj, list):
        return [_redact_dict(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _redact_dict(v) for k, v in obj.items()}
    return obj


def _make_server() -> Server:
    server = Server("codemunch")

    @server.list_tools()
    async def _list() -> list[Tool]:
        return build_tools()

    @server.call_tool()
    async def _call(name: str, arguments: dict) -> list[TextContent]:
        try:
            result = _dispatch(name, arguments)
        except PathTraversalError as e:
            result = {"error": "path_traversal", "detail": str(e)}
        except NotARepoError as e:
            result = {"error": "not_a_repo", "detail": str(e)}
        except Exception as e:  # last-resort safety net
            result = {"error": "tool_error", "detail": str(e)}
        result = _redact_dict(result)
        return [TextContent(type="text", text=json.dumps(result, indent=2))]

    return server


def _dispatch(name: str, args: dict) -> Any:
    if name == "index_folder":
        repo = _safe_repo(args["path"])
        require_repo(repo, bool(args.get("allow_non_repo", False)))
        return Indexer(repo).reindex(force=bool(args.get("force", False)))
    if name == "index_status":
        return Query(_safe_repo(args["path"])).index_status()

    repo = _safe_repo(args["repo_path"])
    q = Query(repo)
    if name == "search_symbols":
        return q.search_symbols(args["query"], args.get("kind"),
                                int(args.get("limit", 50)))
    if name == "get_symbol_source":
        return q.get_symbol_source(args["qualified_name"],
                                   bool(args.get("include_decorators", True)))
    if name == "get_file_outline":
        return q.get_file_outline(args["file"])
    if name == "get_repo_outline":
        return q.get_repo_outline(int(args.get("max_depth", 4)))
    if name == "find_references":
        return q.find_references(args["name"], int(args.get("limit", 200)))
    if name == "get_context_bundle":
        return q.get_context_bundle(
            args["qualified_name"],
            bool(args.get("include_callers", True)),
            bool(args.get("include_imports", True)),
            int(args.get("max_callers", 5)),
        )
    return {"error": "unknown_tool", "detail": name}


def main() -> None:
    parser = argparse.ArgumentParser(prog="codemunch")
    parser.add_argument("--allow-root", action="append", required=True,
                        help="Absolute path to a directory the server may index.")
    args = parser.parse_args()
    global _GUARD
    _GUARD = PathGuard([Path(p) for p in args.allow_root])

    server = _make_server()

    async def _run():
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream,
                             server.create_initialization_options())

    asyncio.run(_run())


if __name__ == "__main__":
    main()
