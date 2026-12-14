# Security model

## Threat model

This project assumes:

- Source code on disk may contain secrets the indexer should not return.
- The MCP client (Claude Code) is trusted; the LLM behind it is treated as untrusted user input that may attempt prompt injection or path-escape via tool arguments.
- Transitive dependencies may at some point try to phone home; the project includes runtime tests that catch this.

## What we guarantee

1. **No outbound network access from our code.** No `import httpx`, `requests`, `urllib`, `socket`, or `subprocess` in the package. Enforced by `tests/test_no_network.py` (source-level grep).
2. **No socket opened during normal operation.** Even though the `mcp` SDK pulls `httpx` transitively, our runtime never constructs a socket. Enforced by `tests/test_socket_tripwire.py` which runs the full server lifecycle (index + 6 retrieval tool calls) under a `socket.socket.__init__` monkey-patch that raises on any socket construction. A second test loads every tree-sitter grammar the language registry uses under the same patch.
3. **Path traversal defense.** Every path argument is resolved with `Path.resolve()` (symlinks followed), then verified against an explicit `--allow-root` allowlist via `os.path.commonpath`. Mismatch is hard reject - no fallback.
4. **Secret-file exclusion.** `.env`, `.env.*`, `*.pem`, `*.key`, `id_rsa`, `id_dsa`, `secrets.yaml`, `secrets.json`, `.aws/credentials`, `.ssh/**`, etc. are never read or indexed. Hard-coded in `codemunch/paths.py`; users may add patterns via `extra_skip` but cannot remove built-ins (negations like `!.env` do not un-skip).
5. **Defense-in-depth redaction.** Any source string that leaves a tool response runs through `codemunch/redact.py` - AWS access keys (`AKIA...`), JWTs (`eyJ...eyJ...`), PEM private-key blocks, AWS secret-access-key heuristics, and generic `password|secret|token|api_key = "..."` assignments are masked.
6. **No writes outside `<repo>/.codemunch/`.** The server only writes to a project-local index directory. Never to `~/.claude/`, `~/.code-index/`, or any other user dotfile.
7. **No subprocess of any kind.** No `git` shellouts, no `os.system`, no `os.popen`. The package never spawns processes.
8. **Git metadata is read, never run or written.** The indexer reads these files to apply git's ignore rules:
   - `.gitignore` at every level of the repo and `.codemunchignore` at its root;
   - `.git/info/exclude`;
   - in a worktree, the `.git` pointer file, the git directory it names and that directory's `commondir` file, then `info/exclude` in the common directory.

   The pointer and `commondir` can name directories outside the allowed root. There the indexer reads only `commondir` and `info/exclude`, as ignore rules; their contents never reach a tool response.

## What we do NOT guarantee

- We do not sandbox tree-sitter. A malicious tree-sitter grammar could in principle do anything Python can do. We pin `tree-sitter-language-pack` in `pyproject.toml` and trust the upstream package.
- We do not encrypt the SQLite index. It contains symbol names, signatures, and source slices for indexed code - treat it as you'd treat a copy of the source.
- The redaction regexes are heuristics. They catch common patterns; they will not catch every conceivable secret. Defense is layered (file-skip first, then redaction).
- `find_references` is approximate. It can miss references via dynamic dispatch / reflection.

## What was deliberately not carried over from upstream

This project is a clean-room reimplementation of the symbol-retrieval idea
from [`jgravelle/jcodemunch-mcp`](https://github.com/jgravelle/jcodemunch-mcp).
No upstream code is reused. The following features the upstream offers were
deliberately omitted to shrink the trust surface:

- Telemetry / "community counter" with anonymous install IDs
- `_savings.json`, `telemetry.db` writes to `~/.code-index/`
- Auto-patching of MCP-client config files (`init` command)
- `~/.claude/jcodemunch-worktrees.jsonl` writes
- Service installer
- LLM summarizer integrations (anthropic / openai / gemini / groq)
- Subprocess `git` calls for provenance tracking
- Voice / image extras (`sounddevice`, `Pillow`)
- Semantic / embedding-based search (`sentence-transformers`, `onnxruntime`)
- HTTP transport mode

The reduced surface area is the entire point of the rewrite.

## Reporting issues

Open a private issue or contact the maintainer directly.
