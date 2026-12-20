# codemunch

[![tests](https://github.com/Faultygaming/CodeMunch/actions/workflows/test.yml/badge.svg)](https://github.com/Faultygaming/CodeMunch/actions/workflows/test.yml)

Token-efficient MCP server for source code retrieval. Returns code at
**symbol granularity** (function, class, method, constant) instead of full files.
Indexes 21 languages (see [Languages](#languages)); every other text file is
searchable.

Tested on Linux with Python 3.15. CI runs Linux, macOS and Windows on
Python 3.10, 3.12 and 3.14.

A clean-room reimplementation of the symbol-retrieval mechanism from
[`jgravelle/jcodemunch-mcp`](https://github.com/jgravelle/jcodemunch-mcp) — no
upstream code is reused; this project was written from scratch with a reduced
surface area, hard zero-egress guarantees, and no auto-config-patching of user
files. See [`SECURITY.md`](SECURITY.md) for the full list of features
deliberately omitted.

**Zero outbound network access** by design and by test (see
`tests/test_socket_tripwire.py`). Four hard dependencies.

## Status

- 907 tests; symlink and FIFO tests skip where the OS lacks them
- Benchmark suite under `bench/` runs against a target repo and reports
  bytes-saved vs full-file baseline (see [Benchmark](#benchmark))
- An AST import check and a runtime socket tripwire both confirm zero egress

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

Manual setup only. This server does not auto-patch your config files.

```bash
claude mcp add --scope user codemunch -- \
  /absolute/path/to/CodeMunch/.venv/bin/python -m codemunch.server \
  --allow-root /absolute/path/to/your/repo \
  --allow-root /absolute/path/to/another/repo
```

Claude Code doesn't read MCP servers from `~/.claude/settings.json`. Other
MCP clients take the same command in their `mcpServers` config:

```json
{
  "mcpServers": {
    "codemunch": {
      "command": "/absolute/path/to/CodeMunch/.venv/bin/python",
      "args": [
        "-m", "codemunch.server",
        "--allow-root", "/absolute/path/to/your/repo"
      ]
    }
  }
}
```

On Windows, point the command at `.venv\Scripts\python.exe` and use
forward-slashed absolute paths in `--allow-root`.

Repeat `--allow-root` for every repo you want indexed. Paths outside this
allowlist are hard-rejected — no fallback.

## First run

In your MCP client, ask the model to call `index_folder` with one of your
allowed paths. A query on a repo without an index builds it first.

`index_folder` refuses a directory without `.git` (a directory, or the file
a git worktree has) unless you pass `allow_non_repo: true`, so a stray call
can't index a home folder.

## Keeping the index current

Lookups re-index a file that changed, but new files appear only after
`index_folder`. For hooks, `codemunch-reindex PATH` (or
`python -m codemunch.reindex PATH`) refreshes the index of the nearest
repository at or above `PATH` incrementally. It only touches a
repository that already has `.codemunch/index.db`, and it exits with 3
when there is none. A Claude Code `PostToolUse` hook on
`Write|Edit|MultiEdit|NotebookEdit|Bash` can run it in the background:

```bash
#!/usr/bin/env bash
target=$(jq -r '.tool_input.file_path // .tool_input.notebook_path // .cwd // empty')
[ -n "$target" ] || exit 0
setsid /absolute/path/to/CodeMunch/.venv/bin/python -m codemunch.reindex --quiet "$target" \
  </dev/null >/dev/null 2>&1 &
```

## What gets indexed

The walker skips `.git`, `.hg`, `.svn`, `.codemunch`, `node_modules`,
`__pycache__`, `.venv`, `venv`, `.gradle` and `.cxx` everywhere. Everything
else follows git's rules: `.gitignore` files at every level and the repo's
`info/exclude`. An optional `.codemunchignore` at the repo root uses the same
syntax and overrides them. The built-in secret list (`.env`, keys,
credentials) matches in any letter case and can't be un-ignored.

Binary files (a NUL byte in the first 8 KiB) are skipped. Files over 500 KiB
are not read; `index_status` lists them. A parse that runs past 0.5 s plus
2 ms per KiB stops, and the file is indexed as text without symbols until
the next run tries again.
`index_status` lists those files and any whose extraction failed under
`parse_problems`.

### Languages

| Language | Files | Symbols |
|---|---|---|
| Python | `.py`; `python` or `pypy` shebang | functions, methods, classes, module constants, imports |
| Rust | `.rs` | functions, methods, structs, unions, enums, traits, impls, modules, consts, statics, type aliases, `macro_rules!`, `use` imports |
| Java | `.java` | classes, interfaces, enums, records and annotation types at any depth, methods, constructors, `static final` constants, imports |
| Shell | `.sh`, `.bash`, `.zsh`; `sh`, `bash`, `zsh`, `dash` or `ksh` shebang | functions, UPPER_CASE assignments outside functions, `source` and `.` imports |
| C | `.c` | functions, prototypes (`declaration`), structs, unions, enums, typedefs, `#define` constants and macros, `#include` imports |
| C++ | `.cc`, `.cpp`, `.cxx`, `.c++`, `.C`, `.h`, `.H`, `.hh`, `.hpp`, `.hxx`, `.inl`, `.ipp`, `.tpp`; `.h` is read as C++ | as C, plus classes, namespaces, templates; out-of-line `Foo::bar` is method `Foo.bar`; member declarations in a class body are `declaration` |
| GLSL | `.glsl`, `.vert`, `.frag`, `.comp`, `.geom`, `.tesc`, `.tese` | as C; top-level `uniform`, `in`, `out`, `buffer` and `shared` variables as `declaration`; interface blocks as structs |
| CMake | `.cmake`, `CMakeLists.txt` | `function()` and `macro()`, `include()` imports |
| Make | `.mk`, `.mak`, `Makefile`, `makefile`, `GNUmakefile` | rule targets, top-level variables as constants, `include` imports |
| TypeScript, TSX | `.ts`, `.mts`, `.cts`, `.tsx` | functions (`const f = () =>` too), classes, methods, interfaces, type aliases, enums, namespaces, exported or UPPER_CASE constants, `import` and `require` imports |
| JavaScript | `.js`, `.mjs`, `.cjs`, `.jsx`; `node` shebang | as TypeScript |
| Kotlin | `.kt`, `.kts` | classes, interfaces, enum classes, objects and companions, functions, `const` properties, imports; `package` is the qualified-name prefix |
| Lua | `.lua`; `lua` or `luajit` shebang | functions, `function M.f()` and `M:f()` as `M.f`, UPPER_CASE constants, `require` imports |
| GDScript | `.gd` | `class_name`, inner classes, functions, signals, constants, enums, `preload` and `load` imports |
| QML | `.qml` | objects with an `id:`, inline components, properties and signals as `declaration`, functions, `import` lines |
| PowerShell | `.ps1`, `.psm1`; `pwsh` shebang | functions and filters, classes with methods, enums, `Import-Module`, `using` and dot-source imports |
| Markdown | `.md`, `.markdown` | ATX and setext headings as `section`, running to the next heading of the same or a higher level; path is the heading chain; headings in fenced code are skipped |
| Patches | `.patch`, `.diff` | one `patch` per mail, named by `Subject:` without `[PATCH n/m]`; one `patch_file` per `diff --git` section, path is the file path |
| YAML | `.yml`, `.yaml` | top-level keys as `key`; in `.github/workflows/` and `.gitea/workflows/`, each `jobs.<id>` as `job` |
| TOML | `.toml` | `[table]` and `[[array]]` headers as `key` |
| Other text | any other non-binary file | none; `find_references` searches them |

A shebang counts only for files whose extension no language claims, such as
extensionless scripts. `#!/usr/bin/env -S python3 -I` is read as Python.

To add a language, drop a module into `codemunch/langs/`; its docstring
describes the contract.

## Symbol ids

Every symbol result has an `id`:

```
<file>::<path>[#<n>]
```

`path` is the chain of names inside the file, joined with `.`:
`Inventory.Shelf.stack`, `grid.Cell.index`. `#<n>` marks the n-th symbol
with the same path in that file: Rust `#[cfg]` twins, Java overloads,
`struct Point` followed by `impl Point` (`Point` and `Point#2`). A Rust
`impl Display for Point` is named `Display for Point`, so its method is
`Display for Point.fmt`.

`get_symbol_source` and `get_context_bundle` take an id, a qualified name
(Python `pkg.mod.func`, Java `com.example.Type.method`), a path or a bare
name; `::` reads as `.`, and a name stored with `::` (a Markdown heading)
matches as written. When more than one symbol matches, the result is
`{"ambiguous": true, "count": N, "matches": [...]}` with up to 20 ids to
retry. Pass `file` to narrow the search. Outside an exact id, a code
symbol wins over a Markdown section or patch with the same name, a
symbol whose path is the text wins over longer paths, and a class wins
over its constructors (kind `constructor`).

### Notes

Maintainer notes in Markdown attach to code by heading. For a class,
struct, enum, interface, trait, impl, object or record, `get_symbol_source`
adds `notes`: the ids of sections whose heading text (markup stripped)
equals the symbol's name. For a method, constructor or member
declaration, `notes` holds the lines of its class's sections that
mention it in backticks, as
`{"id", "line", "text"}`. `get_context_bundle` adds the note text, cut at
4 KiB (`notes_truncated: true` when cut).

If a file changed since indexing, `get_symbol_source` and
`get_context_bundle` re-index it and say `"refreshed": true`; a deleted
file gives `"gone": true`. For a name rather than an id, the lookup first
runs once more without the deleted file. `search_symbols` reads the index
as it is. Results are compact JSON without null fields.

`get_context_bundle` lists callers as ranked text matches, not from a
call graph, so it can miss a caller or list a line that isn't one. The
candidates are the whole-word hits of the name. It leaves out the
target, same-named definitions in the target's scope, and comment-only
lines. A same-named definition elsewhere stays when it calls the name,
like `void flush() { store.flush(); }`. In shell and Make files it also
leaves out paths, flags, variables and assignments. PowerShell names
match in any case. The rank, best first:

1. Code before docs and config (Markdown, YAML, TOML, patches, text).
2. The target's family (Java and Kotlin, C and C++, TypeScript and
   JavaScript) before other code.
3. For a member, files that name its type, so other classes' `flush()`
   calls sink. For Rust `impl Flush for Store`, either name counts.
4. Shell names inside quotes and PowerShell strings or `<# #>` help
   below other hits.
5. The target's language before the rest of its family.
6. Files that import the name or the target's file or module
   (`from pkg import util`, `use crate::util`, `#include "util.h"`,
   `source lib.sh`), and the target's own file.
7. Lines with a call form: `name(`, `name<T>(`, `::name`, `name::<`,
   `name!`, `@name`, `<Name`, a Kotlin trailing lambda, a shell or
   PowerShell command.
8. Path and line.

A caller that never names the type (`var s = ...; s.flush()`) ranks with
other same-named calls. A function passed as a value still appears,
lower. A `constructor`, `_init` or `__init__` is found by its class
name. `max_callers: 0` returns none. Once the list is full, the scan
stops after 20,000 files or 64 MB and the bundle says
`"callers_truncated": true`.
`find_references` stays a plain whole-word search.

## Tools

| Tool | Purpose |
|---|---|
| `index_folder` | (Re)index a repo (incremental by default) |
| `index_status` | Inspect file/symbol counts and last-index time |
| `search_symbols` | Find symbols by case-insensitive substring; filter by kind, language, path prefix |
| `get_symbol_source` | Source of one symbol (secrets masked); re-indexes a changed file |
| `get_file_outline` | Symbols + imports for one file (no bodies) |
| `get_repo_outline` | Nested tree + aggregate counts |
| `find_references` | Whole-word matches in every indexed text file; filter by language, path prefix |
| `get_context_bundle` | Target source + likely callers + needed imports |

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
- `test_no_network.py` — AST check: no `http`, `socket`, `subprocess` or other network and process imports or calls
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
