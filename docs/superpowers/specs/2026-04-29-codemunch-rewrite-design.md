# codemunch — clean-room MCP server design

**Date:** 2026-04-29
**Status:** Approved (brainstorming phase)
**Author:** Jimmy + Claude

## 1. Context & motivation

The upstream project `jgravelle/jcodemunch-mcp` (v1.80.1) provides a tree-sitter-backed MCP server that returns code at symbol granularity rather than whole files, claiming ~95% token savings. The mechanism is sound, but the project as shipped has several properties that disqualify it for this codebase:

- **Broad attack surface.** ~25 root-level Python files plus ten subpackages (cli, embeddings, encoding, enrichment, groq, parser, retrieval, storage, summarizer, tools), 60+ advertised tools, multiple optional LLM-provider integrations (Anthropic, OpenAI, Google, Groq), voice and image extras (`sounddevice`, `Pillow`), and a service installer.
- **Mandatory `httpx` dependency** even when no remote service is configured.
- **Documentation contradiction on egress.** `SECURITY.md` claims "no data is transmitted over the network." `ARCHITECTURE.md` describes a "community counter" that transmits anonymous install IDs over HTTP. Either the docs are stale or one of them is wrong.
- **Modifies the user's environment.** `init` auto-detects MCP clients and patches their config files. Writes to `~/.claude/jcodemunch-worktrees.jsonl`. Provenance tracking shells out to `git`.
- **License.** Free for non-commercial use; paid tier required otherwise.

This spec covers a clean-room rewrite that preserves the high-value mechanism (tree-sitter symbol indexing returned at sub-file granularity) and discards everything else. The result is a small, auditable Python package with hard zero-egress guarantees, suitable for use against `C:\VSCode\codextrader` and other local repos.

## 2. Scope

### In scope (six retrieval tools + two admin tools)

| Tool | Purpose |
|---|---|
| `index_folder` | (Re)index a local repo. Incremental by default. |
| `index_status` | Report index size, file count, last index time. |
| `search_symbols` | Find symbols by substring/kind. |
| `get_symbol_source` | Return exact source for a qualified symbol. |
| `get_file_outline` | Symbols + imports for one file, no bodies. |
| `get_repo_outline` | Tree of dirs/files/symbol counts. |
| `find_references` | Hybrid (imports + content scan) reference search. |
| `get_context_bundle` | Target symbol + callers + needed imports. |

### Out of scope (intentionally cut from upstream)

- LLM-provider integrations (anthropic, openai, gemini, groq)
- Voice and image extras
- Telemetry, "community counter," `_savings.json`, `telemetry.db`
- `init` command and any auto-patching of MCP-client config files
- Service installer, hook events, agent selector, Claude worktree manifest
- Subprocess `git` calls and provenance tracking
- Semantic / embedding-based search (no `sentence-transformers`, no `onnxruntime`)
- Plan / refactoring tools (`plan_turn`, `plan_refactoring`, `audit_agent_config`, etc.)
- HTTP transport mode (stdio only)
- Background file watcher (manual `index_folder` only)
- Multi-language support (Python only in v1)

## 3. Architecture (Approach A — Lean & Auditable)

- **Storage:** SQLite via stdlib `sqlite3`. Per-repo DB at `<repo>\.codemunch\index.db`.
- **Indexer:** on-demand. Triggered by `index_folder` tool. Incremental skip via `(size, mtime_ns, sha256)` tuple match against prior `files` row.
- **MCP transport:** official `mcp` Python SDK over stdio.
- **Symbol extraction:** tree-sitter via `tree-sitter-language-pack`, Python grammar only in v1.
- **`.gitignore` matching:** `pathspec`.
- **No background threads, no subprocess, no network.**

### 3.1 Hard dependencies

```toml
[project]
requires-python = ">=3.10"
dependencies = [
    "mcp>=1.10.0,<2.0.0",
    "tree-sitter-language-pack>=0.7.0,<1.0.0",
    "pathspec>=0.12.0",
]
```

Three hard deps. No `httpx` declared by us; the `mcp` SDK pulls `httpx` transitively but we never invoke it. The socket-tripwire test (Section 7) asserts no socket is opened during the full server lifecycle, catching any future regression where a transitive dep tries to phone home.

### 3.2 Project layout

```
C:\VSCode\codemunch\
  codemunch\                 # source package
    __init__.py
    server.py                # MCP entry, tool registration, stdio loop
    indexer.py               # filesystem walk, change detection, dispatch to extractor
    python_extract.py        # tree-sitter Python query → symbol/import rows
    query.py                 # SQL → tool response shapes
    redact.py                # secret regex redaction
    paths.py                 # allowlist enforcement, .gitignore + skip patterns
    schema.sql               # SQLite DDL
  tests\
    fixtures\sample_repo\    # hand-crafted Python fixture
    test_indexer.py
    test_extract_python.py
    test_tools.py
    test_security.py
    test_redaction.py
    test_no_network.py
    test_socket_tripwire.py
  bench\
    queries.json             # 25 pinned queries against codextrader
    run_bench.py             # one-shot benchmark
    results.md               # generated; committed
  docs\
    superpowers\specs\
      2026-04-29-codemunch-rewrite-design.md   # this file
  pyproject.toml
  README.md
  SECURITY.md                # accurate, no contradictions
```

## 4. Data model (SQLite schema)

Three tables, indexed for the read patterns of the eight tools.

```sql
CREATE TABLE files (
    id         INTEGER PRIMARY KEY,
    path       TEXT UNIQUE NOT NULL,   -- relative to repo root, forward slashes
    size       INTEGER NOT NULL,
    mtime_ns   INTEGER NOT NULL,       -- incremental reindex skip
    sha256     TEXT NOT NULL,          -- content hash for change detection
    language   TEXT NOT NULL,          -- 'python' (others later)
    indexed_at INTEGER NOT NULL        -- unix seconds
);

CREATE TABLE symbols (
    id          INTEGER PRIMARY KEY,
    file_id     INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,         -- "MyClass" or "my_func"
    qualified   TEXT NOT NULL,         -- "stocktrader.core.orb.compute_orb"
    kind        TEXT NOT NULL,         -- 'function'|'class'|'method'|'constant'
    parent_id   INTEGER REFERENCES symbols(id),  -- method → enclosing class
    start_line  INTEGER NOT NULL,      -- 1-based, inclusive
    end_line    INTEGER NOT NULL,      -- 1-based, inclusive
    start_byte  INTEGER NOT NULL,      -- exact slicing
    end_byte    INTEGER NOT NULL,
    signature   TEXT,                  -- "def foo(x: int) -> bool"
    docstring   TEXT                   -- truncated to 500 chars
);

CREATE TABLE imports (
    id      INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    module  TEXT NOT NULL,             -- "stocktrader.core.orb"
    symbol  TEXT,                      -- NULL for "import x"
    alias   TEXT,                      -- "from x import y as z" → "z"
    line    INTEGER NOT NULL
);

CREATE INDEX idx_symbols_name      ON symbols(name);
CREATE INDEX idx_symbols_qualified ON symbols(qualified);
CREATE INDEX idx_symbols_file      ON symbols(file_id);
CREATE INDEX idx_imports_module    ON imports(module);
CREATE INDEX idx_imports_file      ON imports(file_id);
```

**Rationale:**
- `files.sha256` lets us skip re-parsing unchanged files even across machines or fresh clones.
- `symbols.parent_id` (self-reference) keeps `Class.method` lookups cheap without a separate hierarchy table.
- `start_byte` / `end_byte` let `get_symbol_source` slice exact bytes without re-parsing.
- No `references` table; `find_references` is computed on demand (Section 5). Avoids storing N² edge data; can be added later if benchmarks show it as a hotspot.

## 5. Tool API

All inputs validated. All paths normalized to forward slashes. All responses JSON-serializable. All `repo_path` arguments resolve through the allowlist before any DB or filesystem access (Section 6.1).

### 5.1 Admin tools

```
index_folder(path: str, force: bool = False)
  → {indexed: int, skipped: int, deleted: int, ms: int}

index_status(path: str)
  → {file_count: int, symbol_count: int, indexed_at: int, db_path: str}
```

Incremental by default. `force=True` reparses everything. `deleted` counts files removed from the repo since last index (rows are pruned).

### 5.2 Retrieval tools

```
search_symbols(repo_path, query, kind=None, limit=50)
  → list[{name, qualified, kind, file, start_line, end_line, signature, docstring_preview}]
  # case-insensitive substring match against name + qualified

get_symbol_source(repo_path, qualified_name, include_decorators=True)
  → {file, start_line, end_line, source: str, signature, docstring}
  # re-validates file sha256 first; on mismatch returns {stale: True} without source

get_file_outline(repo_path, file)
  → {file, language, symbols: [...], imports: [...]}

get_repo_outline(repo_path, max_depth=4)
  → {root, tree: {dir: {files, subdirs}}, file_count, symbol_count}

find_references(repo_path, name, limit=200)
  → list[{file, line, snippet}]
  # hybrid: imports table + targeted text scan of importing files
  # documented as approximate (no full call graph)

get_context_bundle(repo_path, qualified_name, include_callers=True,
                   include_imports=True, max_callers=5)
  → {target: {...}, callers: [...], imports_needed: [...]}
```

### 5.3 Notable contracts

- **Explicit `repo_path` per call.** No implicit "current repo." Lets a single server serve multiple indexed roots without mode switching.
- **Stale detection.** `get_symbol_source` rechecks the file's sha256 before slicing; if changed, returns `{stale: True}` and the user can call `index_folder` to refresh. No silently-wrong source.
- **`find_references` is approximate by design.** Real Python call-graph analysis requires type inference (Jedi/Pyright). Out of scope. The tool's MCP description states this so the model does not over-trust results.
- **Server-side hard caps** override the `limit` parameter at 500 results, regardless of what the model asks for.

## 6. Symbol extraction (Python only)

`python_extract.py` runs a single tree-sitter query against the parsed AST.

### 6.1 What counts as a symbol

| AST node | `kind` | Notes |
|---|---|---|
| `function_definition` at module level | `function` | |
| `function_definition` inside a class | `method` | `parent_id` set to enclosing class |
| `class_definition` | `class` | |
| Module-level `assignment` where target is `IDENT` and value is a literal/call | `constant` | `MAX_POSITIONS = 10`. Skips reassignments. |
| `decorated_definition` | inherits inner kind | `start_line` = first decorator line if `include_decorators=True` |

Lambdas and comprehensions are not symbols. Nested functions and methods-on-nested-classes are extracted recursively with parent set.

### 6.2 Qualified names

Built from file path relative to indexed root, joined with dotted scope. `stocktrader/core/orb.py` → module `stocktrader.core.orb`. A class `Foo` containing method `bar` → `stocktrader.core.orb.Foo.bar`.

We do **not** track Python's actual import resolution. No `__init__.py` re-export tracking. Qualified name = "where it's defined," not "how it might be imported." Documented as such in tool descriptions.

### 6.3 Imports extracted

| Source | Stored as |
|---|---|
| `import x` | `(module="x", symbol=None)` |
| `import x.y as z` | `(module="x.y", symbol=None, alias="z")` |
| `from x import y` | `(module="x", symbol="y")` |
| `from x import y as z` | `(module="x", symbol="y", alias="z")` |
| `from . import y` / `from ..pkg import y` | leading dots preserved verbatim; resolution is the consumer's problem |

### 6.4 Signature and docstring slicing

- **Signature.** For `function`/`method`: from `def` token through the closing `:` of the signature (handles multi-line sigs). For `class`: from `class` to `:`. Body excluded. Capped at 500 chars.
- **Docstring.** If the first statement of the body is an expression statement containing a string literal, slice it. Truncate to 500 chars in the index. Full docstring still recoverable via `get_symbol_source`.

### 6.5 Edge cases

- **Syntax errors.** File recorded with empty symbol list and a warning. tree-sitter is error-recovering.
- **Symlinks.** Resolved via `Path.resolve()`; rejected if target is outside the indexed root.
- **Files > 500 KB.** Skipped with warning. Configurable later.
- **Non-UTF-8 bytes.** Read with `errors='replace'`.

## 7. Security guardrails

The reason for the rewrite. Six guardrails, each tested.

### 7.1 Indexed-root allowlist (path traversal)

Server starts with one or more `--allow-root <abspath>` flags. Every path argument from every tool, including `index_folder`, is resolved with `Path.resolve(strict=False)` and checked against each allowed root via `os.path.commonpath`. Mismatch is hard reject — no fallback, no error-recovery that proceeds. Symlinks are resolved before the check so a symlink inside an allowed root pointing to `C:\Windows` is rejected.

### 7.2 Secret-file exclusion

Hard-coded skip list, not user-relaxable:

```
.env, .env.*, *.pem, *.key, *.p12, *.pfx, *.crt, *.cer
id_rsa, id_dsa, id_ecdsa, id_ed25519, *_rsa, *_dsa
.aws/credentials, .ssh/**, secrets.yaml, secrets.json
.git/, .hg/, .svn/, node_modules/, __pycache__/, .venv/, venv/
*.pyc, *.pyo, *.so, *.dll, *.exe, *.dylib
```

`.gitignore` is honored on top via `pathspec`. Users can add patterns via `--ignore <glob>`; they cannot remove built-ins.

### 7.3 Content-level redaction (defense in depth)

Before any source string leaves a tool response, regex redaction in `redact.py` (~30 lines):

| Pattern | Replacement |
|---|---|
| `AKIA[0-9A-Z]{16}` (AWS access key) | `<REDACTED:aws_key>` |
| 40-char base64 in suspicious context (AWS secret heuristic) | `<REDACTED:aws_secret>` |
| `-----BEGIN PRIVATE KEY-----` block (GCP / generic) | `<REDACTED:private_key>` |
| `eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+` (JWT) | `<REDACTED:jwt>` |
| `(password\|secret\|token\|api_key)\s*[:=]\s*['"][^'"]{8,}['"]` | `<REDACTED:credential>` |

No telemetry on what was redacted.

### 7.4 Zero-egress enforcement

- **Source grep test** (`tests/test_no_network.py`) fails the suite if any of `httpx`, `requests`, `urllib`, `socket`, `subprocess`, `os.system`, `os.popen` appears in our package source.
- **Socket tripwire** (`tests/test_socket_tripwire.py`) monkey-patches `socket.socket.__init__` to raise, runs the full server lifecycle (start, index sample repo, call all six retrieval tools, shutdown). Any transitive dep that opens a socket fails the test loudly.
- No subprocess of any kind. No `git` shellouts.

### 7.5 No writes outside the index dir

The server only writes to `<repo_path>\.codemunch\` (SQLite DB + small `meta.json`). Never to `~/.claude/`, never to `~/.code-index/`, never to any user dotfile. Installation requires the user to manually paste a snippet into `settings.json`; we provide the snippet, we never patch it.

### 7.6 Resource caps

- File size: 500 KB hard cap (skipped above).
- Files per repo: 50,000 hard cap.
- DB write transactions: batched per 100 files for Windows SQLite robustness.
- Tool result limits: server-side max 500 regardless of `limit` argument.

### 7.7 Explicitly removed (vs upstream)

| Upstream feature | Removed because |
|---|---|
| Telemetry / community counter | Egress |
| `_savings.json`, `telemetry.db` | Local-but-unnecessary state |
| Auto-patching MCP-client configs (`init`) | Modifies user environment |
| `~/.claude/jcodemunch-worktrees.jsonl` | Touches Claude state dir |
| Service installer | Installs OS services |
| `agent_selector.py`, `hook_event.py` | Touches Claude Code agents/hooks |
| LLM summarizers (anthropic/openai/gemini/groq) | Egress; outside core mechanism |
| Subprocess `git` calls | Subprocess surface |

## 8. Testing & benchmark

### 8.1 `tests/` — pytest correctness suite (~28 tests)

Fixture: `tests/fixtures/sample_repo/` — hand-crafted Python files covering module-level and nested functions/classes/methods, decorators, async, type hints, all four import forms, a syntax-error file, a symlink (skipped on Windows when symlinks are unsupported), an `.env` file (must NOT be indexed), and a 600 KB file (must be skipped).

| File | Tests | Coverage |
|---|---|---|
| `test_indexer.py` | 7 | sha256 dedup, mtime skip, force reindex, syntax-error tolerance, file-size cap, secret-file exclusion, .gitignore handling |
| `test_extract_python.py` | 6 | function/class/method/constant extraction, qualified names, decorator line ranges, signature/docstring slicing |
| `test_tools.py` | 7 | each tool against fixture, including stale-detection on edited file |
| `test_security.py` | 3 | path-traversal rejection (relative escape, absolute outside allowlist, symlink escape), secret-file exclusion |
| `test_redaction.py` | 3 | each redaction pattern catches and replaces |
| `test_no_network.py` | 1 | grep test asserts no network/subprocess imports in package source |
| `test_socket_tripwire.py` | 1 | full lifecycle with socket monkey-patch |

Target wall-clock: under 5 seconds.

### 8.2 `bench/` — claim validation (one-shot)

`bench/run_bench.py` is invoked manually when fresh numbers are wanted. No CI, no auto-run.

**Pinned query corpus** at `bench/queries.json` — 25 queries against `C:\VSCode\codextrader`:

- 8 symbol-by-name lookups (`compute_orb`, `IBKRFeed`, `place_order`, …)
- 5 file outlines (`live_bot.py`, `core/orb.py`, `data/ibkr_feed.py`, …)
- 5 repo outlines (whole repo, stocktrader/, misc/, futurestrader/, claude/)
- 4 reference searches (`shared_state`, `time_provider`, `MAX_POSITIONS`, `ORBSignal`)
- 3 context bundles (`compute_orb`, `IBKRFeed.get_snapshot`, `live_bot.LiveBot.run`)

**Per-query metrics:**

| Metric | Computation |
|---|---|
| `bytes_returned_codemunch` | `len(json.dumps(response).encode('utf-8'))` |
| `bytes_baseline_full_file` | symbol/source: full file size; outline: full file; references: sum of matching files |
| `savings_pct` | `1 - codemunch / baseline` |
| `tokens_returned_estimate` | `bytes_returned / 4` (rough heuristic; noted in results) |
| `query_ms` | wall-clock per call |
| `index_ms` (one-time) | full reindex of codextrader |

**Output:** `bench/results.md` with per-query table, aggregate median + p95 + mean for `savings_pct` and `query_ms`, and a one-paragraph honesty note on what the test does and does not prove (it measures bytes returned by the tool, not end-to-end Claude tokens, which include system-prompt overhead).

**Pass criterion for the headline claim:** median `savings_pct ≥ 0.85` across the 25 queries. Upstream claims 95%; landing in 85–95% is the realistic expectation. If we land lower, the result is reported honestly, not rigged.

## 9. Risks & mitigations

| Risk | Mitigation |
|---|---|
| `mcp` SDK pulls `httpx` transitively; some future version invokes it | Socket tripwire test catches it. Approach B (hand-rolled JSON-RPC) is the fallback if this becomes painful. |
| tree-sitter Python grammar misses a syntax pattern in modern Python | Pinned grammar version; fixture covers async, type hints, decorators, nested classes; syntax-error files are tolerated, not crashing. |
| Windows file-handle lock during incremental reindex | Per-100-file transaction batching; SQLite WAL mode. |
| `find_references` returns false positives (string match in unrelated context) | Tool description states approximate; downstream model can verify with `get_symbol_source`. |
| Index DB grows large for codextrader | 50,000 file cap; SQLite handles this trivially. Periodic `VACUUM` on full reindex. |
| codextrader has secrets in unexpected files | Defense-in-depth redaction in `redact.py` runs on every response, catches what the file-skip list misses. |

## 10. Future work (not in v1)

- Multi-language support (TS/JS, Go, Rust) — additive.
- File watcher mode (Approach C).
- Hand-rolled JSON-RPC (Approach B) if the `mcp` SDK becomes a liability.
- More tools (`get_blast_radius`, `find_dead_code`, etc.) — only if the benchmark shows the core six leave a gap.

## 11. Decisions log

| Date | Decision | Rationale |
|---|---|---|
| 2026-04-29 | Six retrieval tools, not 60+ | YAGNI; covers the headline claim |
| 2026-04-29 | Hard zero-egress + socket tripwire | User's explicit security goal |
| 2026-04-29 | `C:\VSCode\codemunch\` + project-local index | No writes to `~/.*` dotfiles |
| 2026-04-29 | Python only in v1 | codextrader is 100% Python |
| 2026-04-29 | Pytest + benchmark, both present | Correctness regressions vs claim validation are different jobs |
| 2026-04-29 | Approach A (mcp SDK + SQLite + on-demand) | Best deps-vs-effort tradeoff |
