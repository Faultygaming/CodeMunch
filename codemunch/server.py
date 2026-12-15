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

from codemunch.db import UnsafeIndexError
from codemunch.indexer import Indexer, NotARepoError, require_repo
from codemunch.paths import PathGuard, PathTraversalError
from codemunch.langs import all_languages
from codemunch.query import Query
from codemunch.redact import redact

_GUARD: PathGuard | None = None


def _safe_repo(path: str) -> Path:
    if _GUARD is None:
        raise RuntimeError("server not initialized with allow-roots")
    return _GUARD.resolve_safe(path)


_KINDS = (
    "Kinds: function, method, constructor, class, struct, enum, interface, trait, impl, "
    "module, namespace, object, record, constant, type, macro, declaration, "
    "section, patch, patch_file, job, key."
)
_LANGUAGES = ", ".join(
    sorted(lang.name for lang in all_languages()) + ["text"])
_IDS = (
    "symbol: an id `<file>::<path>` (with `#<n>` for the n-th symbol of "
    "that path in the file), a qualified name (`pkg.mod.Class.method`, "
    "`com.example.Type.method`), a path (`Type.method`; `::` reads as "
    "`.`) or a bare name. Several matches return {ambiguous: true, "
    "matches: [...]} with ids to retry; file narrows the search."
)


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
                 "language, indexed_at, db_path, files skipped as too big "
                 "(first 20), and parse_problems: files indexed without "
                 "symbols because the parse timed out or failed, or with "
                 "nesting cut off (too_deep)."),
             inputSchema={
                 "type": "object",
                 "properties": {"path": {"type": "string"}},
                 "required": ["path"],
             }),
        Tool(name="search_symbols",
             description=(
                 "Find symbols by case-insensitive substring of name or "
                 "qualified name; exact names first. " + _KINDS + " "
                 "language: one of " + _LANGUAGES + ". "
                 "path_prefix: only files whose path starts with it. "
                 "Each result has an id for get_symbol_source."),
             inputSchema={
                 "type": "object",
                 "properties": {
                     "repo_path": {"type": "string"},
                     "query": {"type": "string"},
                     "kind": {"type": "string"},
                     "language": {"type": "string"},
                     "path_prefix": {"type": "string"},
                     "limit": {"type": "integer", "default": 50},
                 },
                 "required": ["repo_path", "query"],
             }),
        Tool(name="get_symbol_source",
             description=(
                 "Source of one symbol, secrets masked. " + _IDS + " If the file "
                 "changed since indexing, it is re-indexed first and the "
                 "result has refreshed: true; a deleted file gives "
                 "gone: true. include_decorators: false starts at the "
                 "definition, after decorators, attributes and doc comments. "
                 "A class-like symbol lists in notes the ids of Markdown "
                 "sections titled with its name; a method lists the lines "
                 "of those sections that mention it in backticks."),
             inputSchema={
                 "type": "object",
                 "properties": {
                     "repo_path": {"type": "string"},
                     "symbol": {"type": "string"},
                     "file": {"type": "string"},
                     "include_decorators": {"type": "boolean", "default": True},
                 },
                 "required": ["repo_path", "symbol"],
             }),
        Tool(name="get_file_outline",
             description="Symbols (no bodies, each with its id) and imports for one file.",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "repo_path": {"type": "string"},
                     "file": {"type": "string"},
                 },
                 "required": ["repo_path", "file"],
             }),
        Tool(name="get_repo_outline",
             description=(
                 "Return nested tree of dirs/files plus aggregate counts. "
                 "Lists at most 2,000 file names; past that a directory "
                 "gives `more: n` and the result has truncated: true."),
             inputSchema={
                 "type": "object",
                 "properties": {
                     "repo_path": {"type": "string"},
                     "max_depth": {"type": "integer", "default": 4},
                 },
                 "required": ["repo_path"],
             }),
        Tool(name="find_references",
             description=(
                 "Whole-word matches of a name in every indexed text file, "
                 "files that import it first. `in` is the id of the symbol "
                 "around the line. Not a call graph: verify hits. Optional "
                 "language and path_prefix narrow the files."),
             inputSchema={
                 "type": "object",
                 "properties": {
                     "repo_path": {"type": "string"},
                     "name": {"type": "string"},
                     "language": {"type": "string"},
                     "path_prefix": {"type": "string"},
                     "limit": {"type": "integer", "default": 200},
                 },
                 "required": ["repo_path", "name"],
             }),
        Tool(name="get_context_bundle",
             description=(
                 "Target symbol source + up to N likely callers + "
                 "imports the target uses, plus the text of its notes "
                 "(at most 4 KiB). Callers are ranked text matches, not a "
                 "call graph, and may miss or include lines. Best first: "
                 "code in the target's language family; for a member, "
                 "files naming its type; files importing the name or "
                 "the target's module; call forms (`name(`, `::name`, "
                 "`@name`, `<Name`) before other mentions; docs and "
                 "config last. callers_truncated means the scan budget "
                 "ran out. symbol and "
                 "file work as in get_symbol_source."),
             inputSchema={
                 "type": "object",
                 "properties": {
                     "repo_path": {"type": "string"},
                     "symbol": {"type": "string"},
                     "file": {"type": "string"},
                     "include_callers": {"type": "boolean", "default": True},
                     "include_imports": {"type": "boolean", "default": True},
                     "max_callers": {"type": "integer", "default": 5,
                                     "minimum": 0},
                 },
                 "required": ["repo_path", "symbol"],
             }),
    ]


def _compact(obj: Any) -> Any:
    """Drop None values from dicts, recursively."""
    if isinstance(obj, list):
        return [_compact(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _compact(v) for k, v in obj.items() if v is not None}
    return obj


def _redact_dict(obj: Any) -> Any:
    """Recursively run redact() on every string in a JSON-able structure,
    keys included: get_repo_outline keys directories by name."""
    if isinstance(obj, str):
        return redact(obj)
    if isinstance(obj, list):
        return [_redact_dict(x) for x in obj]
    if isinstance(obj, dict):
        return {redact(k) if isinstance(k, str) else k: _redact_dict(v)
                for k, v in obj.items()}
    return obj


def render(result: Any) -> str:
    """Tool result as compact JSON: redacted, no null fields."""
    if result is None:
        result = {"error": "not_found"}
    result = _compact(_redact_dict(result))
    return json.dumps(result, separators=(",", ":"), ensure_ascii=False)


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
        except UnsafeIndexError as e:
            result = {"error": "unsafe_index", "detail": str(e)}
        except Exception as e:  # last-resort safety net
            result = {"error": "tool_error", "detail": str(e)}
        return [TextContent(type="text", text=render(result))]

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
    symbol = args.get("symbol") or args.get("qualified_name") or ""
    if name == "search_symbols":
        return q.search_symbols(args["query"], args.get("kind"),
                                int(args.get("limit", 50)),
                                args.get("language"), args.get("path_prefix"))
    if name == "get_symbol_source":
        return q.get_symbol_source(symbol,
                                   bool(args.get("include_decorators", True)),
                                   args.get("file"))
    if name == "get_file_outline":
        return q.get_file_outline(args["file"])
    if name == "get_repo_outline":
        return q.get_repo_outline(int(args.get("max_depth", 4)))
    if name == "find_references":
        return q.find_references(args["name"], int(args.get("limit", 200)),
                                 args.get("language"), args.get("path_prefix"))
    if name == "get_context_bundle":
        return q.get_context_bundle(
            symbol,
            bool(args.get("include_callers", True)),
            bool(args.get("include_imports", True)),
            int(args.get("max_callers", 5)),
            args.get("file"),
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
