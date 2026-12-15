# Security model

## Threat model

This project assumes:

- Source code on disk may contain secrets the indexer should not return.
- The MCP client (Claude Code) is trusted; the LLM behind it is treated as untrusted user input that may attempt prompt injection or path-escape via tool arguments.
- Transitive dependencies may at some point try to phone home; the project includes runtime tests that catch this.

## What we guarantee

1. **No outbound network access from our code.** No `import httpx`, `requests`, `urllib`, `socket`, or `subprocess` in the package. Enforced by `tests/test_no_network.py`, an AST check of imports and process and socket calls.
2. **No socket opened during normal operation.** Even though the `mcp` SDK pulls `httpx` transitively, our runtime never constructs a socket. `tests/test_socket_tripwire.py` indexes a repo and runs six retrieval queries through `Indexer` and `Query` while `socket.socket.__init__` is patched to raise. It does not import `codemunch.server` or `mcp` under the patch. A second test loads every tree-sitter grammar the language registry uses under the same patch. Both run before the rest of the suite, so these are first loads, except YAML: importing the language pack loads its YAML grammar before any test runs.
3. **Path traversal defense.** Every repo path argument is resolved with `Path.resolve()` (symlinks followed), then verified against an explicit `--allow-root` allowlist via `os.path.commonpath`. Mismatch is hard reject - no fallback. File paths stored in `index.db` are untrusted, since the index sits in the repo: before any read, a path must be relative with no `..`, pass the skip rules below, and have no symlink in any component, and the file is opened with `O_NOFOLLOW` where the OS has it (Windows does not; the per-component check still applies). A path that fails reads as `gone` and is left out of `get_repo_outline`.
4. **Secret-file exclusion.** `.env*` and `*.env` (including `.envrc`), `*.pem`, `*.key`, `id_rsa`, `id_dsa`, `*.asc`, `*.gpg`, `secrets.yaml`, `secrets.json`, `.aws/credentials`, `.ssh/**`, etc. are never read or indexed, nor are the credential stores of common tools (`.netrc`, `.npmrc`, `.pypirc`, `.git-credentials`, `htpasswd`, Composer `auth.json`, `.docker/config.json`, `.kube/`, terraform state, keystores, password databases, WireGuard and OpenVPN configs, `pgpass.conf`, and shell and REPL histories: `.*history*` (`.bash_history`, `.zhistory`, `.zsh_history~`), `*_history` and its `~` and `.bak` backups, `zsh/history` and `bash/history`, `.histfile`, `fish_history`, PowerShell's `ConsoleHost_history.txt`, `.lesshst`, `.viminfo`). The list matches in any letter case on every OS, since `.ENV` is `.env` on macOS and Windows. Every other text file is indexed and can reach a tool response, so this list is the first line of defense. Hard-coded in `codemunch/paths.py`; users may add patterns in `.codemunchignore` but cannot remove built-ins (negations like `!.env` do not un-skip).
5. **Redaction is a best-effort second layer.** Files on the skip list above are never read. Every other string in a tool response runs through `codemunch/redact.py`, which masks common credential shapes and misses others. Don't put secrets in source you index. It masks:
   - private-key and PGP blocks, AWS keys, JWTs, and GitHub, GitLab, npm, Slack, Stripe, Hugging Face and Google tokens;
   - passwords in URLs (`user:pass@`, `?password=`), connection strings (`Password=`, `AccountKey=`), `Authorization` headers, `curl -u`, `--password`;
   - in config files (YAML, TOML, JSON, INI, properties, `.env`, Make, shell, other plain text, config-tagged Markdown fences and patch hunks that change config files), the value assigned to a key such as `DB_PASS`, `PGPASSWORD`, `db.password` or `apiKey`;
   - in source files, a quoted literal assigned to such a key, so type annotations and signatures stay as written.

   Slices, snippets, signatures and docstrings are redacted before they are cut to length. Known misses include a key with no credential word, an unquoted value in source, key-block lines shown without their BEGIN line, a secret passed as a call argument (`setPassword("x")`, `-p x`) HTTP headers such as `X-Api-Key`, and a value shaped like a version number (`1.2.3`). `tests/test_leak_corpus.py` marks each case of a 102-file corpus as masked or a known miss.
6. **No writes outside `<repo>/.codemunch/`.** The server only writes to a project-local index directory. Never to `~/.claude/`, `~/.code-index/`, or any other user dotfile. A cloned repo can ship `.codemunch` as a symlink, so indexing refuses a `.codemunch` that is a link or not a directory, and an `index.db` (or its `-wal`, `-shm`, `-journal` files) that is a symlink, a hard link or not a regular file. SQLite keeps temporary data in memory (`temp_store=MEMORY`), so it writes no temp files elsewhere. A SQLite file without codemunch's `meta` table is refused by every tool, `index_status` included, and is not deleted.
7. **No subprocess of any kind.** No `git` shellouts, no `os.system`, no `os.popen`. The package never spawns processes.
8. **Git metadata is read, never run or written.** The indexer reads these files to apply git's ignore rules:
   - `.gitignore` at every level of the repo and `.codemunchignore` at its root;
   - `.git/info/exclude`;
   - in a worktree, the `.git` pointer file, the git directory it names and that directory's `commondir` file, then `info/exclude` in the common directory.

   A `.gitignore`, `.codemunchignore` or `info/exclude` that is a symlink is not read, and reads stop at 1 MiB. The pointer and `commondir` can name directories outside the allowed root. There the indexer reads only `commondir` and `info/exclude`, as ignore rules; their contents never reach a tool response. The same holds when `.git` itself is a symlink to a directory; git does not check out such an entry, so a clone cannot ship one.

## What we do NOT guarantee

- We do not sandbox tree-sitter. A malicious tree-sitter grammar could in principle do anything Python can do. `pyproject.toml` sets floors for `tree-sitter-language-pack` (the tested version) and `tree-sitter` (the pack's own floor), both below 1.0, and we trust the upstream packages.
- We do not encrypt the SQLite index. It contains symbol names, signatures, and source slices for indexed code - treat it as you'd treat a copy of the source.
- Redaction does not catch every secret (see #5), and in any file it also masks some values that are not secrets.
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
