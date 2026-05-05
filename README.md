# codemunch

[![tests](https://github.com/Faultygaming/CodeMunch/actions/workflows/test.yml/badge.svg)](https://github.com/Faultygaming/CodeMunch/actions/workflows/test.yml)

Token-efficient MCP server for Python source code retrieval. Returns code at
**symbol granularity** (function, class, method, constant) instead of full files.

Tested on Linux, macOS, and Windows (Python 3.10, 3.12, and 3.14).

A clean-room reimplementation of the symbol-retrieval mechanism from
[`jgravelle/jcodemunch-mcp`](https://github.com/jgravelle/jcodemunch-mcp) — no
upstream code is reused; this project was written from scratch with a reduced
surface area, hard zero-egress guarantees, and no auto-config-patching of user
files. See [`SECURITY.md`](SECURITY.md) for the full list of features
deliberately omitted.

**Zero outbound network access** by design and by test (see
`tests/test_socket_tripwire.py`). Three hard dependencies. Audit-friendly
package, ~1,000 lines of Python.

## Status

- 65 passing tests, 1 skipped (Windows symlinks unavailable)
- Benchmark suite under `bench/` runs against a target repo and reports
  bytes-saved vs full-file baseline (see [Benchmark](#benchmark))
- Source grep + runtime socket tripwire both confirm zero egress

## Install

```bash
git clone https://github.com/Faultygaming/CodeMunch.git
cd CodeMunch
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate

pip install -e ".[dev]"
```

Requires Python 3.10+.

## Configure (Claude Code)

Manual edit only. This server does not auto-patch your config files.

Add to your `~/.claude/settings.json` (or the equivalent MCP-client config):

```json
{
  "mcpServers": {
    "codemunch": {
      "command": "/absolute/path/to/CodeMunch/.venv/bin/python",
      "args": [
        "-m", "codemunch.server",
        "--allow-root", "/absolute/path/to/your/repo",
        "--allow-root", "/absolute/path/to/another/repo"
      ]
    }
  }
}
```

On Windows, point `command` at `.venv\Scripts\python.exe` and use
forward-slashed absolute paths in `--allow-root`.

Repeat `--allow-root` for every repo you want indexed. Paths outside this
allowlist are hard-rejected — no fallback.

## First run

In your MCP client, ask the model to call `index_folder` with one of your
allowed paths. Subsequent retrieval calls will use the index.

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

Writes `bench/results.md`. By default the included `bench/queries.json`
benchmarks codemunch's own source as a small, self-contained sanity check.
Edit `repo_path` and `queries` in `queries.json` to benchmark against your own
codebase — savings scale up substantially with codebase size, since whole-file
reads dominate the baseline at the long tail. Numbers are reported honestly:
negative savings on tiny files (where JSON wrapping exceeds the file size)
are not hidden.

## Tests

```bash
python -m pytest tests/ -q
```

The suite includes:
- `test_no_network.py` — source-level grep guard (no `http`/`socket`/`subprocess` imports)
- `test_socket_tripwire.py` — runtime monkey-patch guarantee (zero sockets opened during full lifecycle)

## Attribution

This project is a clean-room reimplementation of the symbol-retrieval idea
introduced in [`jgravelle/jcodemunch-mcp`](https://github.com/jgravelle/jcodemunch-mcp)
by J. Gravelle. None of that project's source code is reused here; the
mechanism (tree-sitter symbol indexing + sub-file retrieval) was rebuilt from
scratch with a much smaller surface area and stricter egress guarantees. See
[`SECURITY.md`](SECURITY.md) for the explicit list of upstream features that
were deliberately *not* carried over.

## License

MIT. See [`LICENSE`](LICENSE).

## See also

- [`SECURITY.md`](SECURITY.md) — security model, threat analysis, and the list
  of upstream features deliberately removed
