# codemunch

Token-efficient MCP server for Python source code retrieval. Returns code at
**symbol granularity** (function, class, method, constant) instead of full files.

Clean-room rewrite of the symbol-retrieval mechanism from the upstream
`jcodemunch-mcp` project. **Zero outbound network access** by design and by
test (see `tests/test_socket_tripwire.py`). Three hard dependencies. Audit-friendly
package, ~600 lines of Python.

## Status

- 65 passing tests, 1 skipped (Windows symlinks unavailable)
- Benchmark vs `C:\VSCode\codextrader` (319 indexed Python files): **97.8% median bytes-saved** vs full-file baseline
- Source grep + runtime socket tripwire both confirm zero egress

## Install

```bash
git clone <this-repo> C:\VSCode\codemunch
cd C:\VSCode\codemunch
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

## Configure (Claude Code)

Manual edit only. We do not auto-patch your config files.

Add to your `~/.claude/settings.json`:

```json
{
  "mcpServers": {
    "codemunch": {
      "command": "C:\\VSCode\\codemunch\\.venv\\Scripts\\python.exe",
      "args": [
        "-m", "codemunch.server",
        "--allow-root", "C:/VSCode/codextrader",
        "--allow-root", "C:/VSCode/DTG"
      ]
    }
  }
}
```

Repeat `--allow-root` for every repo you want indexed. Paths outside this
allowlist are hard-rejected.

## First run

In Claude Code, ask the model to call `index_folder` with one of your allowed
paths. Subsequent retrieval calls will use the index.

## Tools

| Tool | Purpose |
|---|---|
| `index_folder` | (Re)index a repo (incremental by default) |
| `index_status` | Inspect file/symbol counts and last-index time |
| `search_symbols` | Find symbols by case-insensitive substring; filter by kind |
| `get_symbol_source` | Exact source bytes for a qualified symbol; sha256 stale check |
| `get_file_outline` | Symbols + imports for one file (no bodies) |
| `get_repo_outline` | Nested tree + aggregate counts |
| `find_references` | Approximate refs (imports table + content scan) |
| `get_context_bundle` | Target source + callers + needed imports |

## Benchmark

```bash
python bench/run_bench.py
```

Writes `bench/results.md`. Median savings vs full-file baseline are reported
honestly - no rigging. Latest run: 97.8% median.

## Tests

```bash
python -m pytest tests/ -q
```

The suite includes:
- `test_no_network.py` - source-level grep guard (no http/socket/subprocess imports)
- `test_socket_tripwire.py` - runtime monkey-patch guarantee (zero sockets opened during full lifecycle)

## See also

- [`docs/superpowers/specs/2026-04-29-codemunch-rewrite-design.md`](docs/superpowers/specs/2026-04-29-codemunch-rewrite-design.md) - design spec
- [`docs/superpowers/plans/2026-04-29-codemunch-rewrite.md`](docs/superpowers/plans/2026-04-29-codemunch-rewrite.md) - implementation plan
- [`SECURITY.md`](SECURITY.md) - security model
