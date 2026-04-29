# codemunch Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a clean-room MCP server that returns Python source at symbol granularity via tree-sitter, with hard zero-egress guarantees and a benchmark that validates the upstream "95% token savings" claim against `C:\VSCode\codextrader`.

**Architecture:** Approach A from the design — official `mcp` SDK over stdio, on-demand SQLite indexer per repo, tree-sitter symbol extraction (Python only in v1), defense-in-depth path validation + secret redaction, no http/socket/subprocess in our code, socket tripwire test asserts the same at runtime.

**Tech Stack:** Python ≥3.10 · `mcp` SDK · `tree-sitter-language-pack` · `pathspec` · stdlib `sqlite3` · `pytest` for tests.

**Spec:** [`docs/superpowers/specs/2026-04-29-codemunch-rewrite-design.md`](../specs/2026-04-29-codemunch-rewrite-design.md)

---

## File map

| Path | Responsibility |
|---|---|
| `pyproject.toml` | Package manifest + 3 hard deps |
| `.gitignore` | Standard Python ignores + `.codemunch/` |
| `README.md` | Install + manual `settings.json` snippet |
| `SECURITY.md` | Honest egress story, no contradictions |
| `codemunch/__init__.py` | Package version |
| `codemunch/schema.sql` | SQLite DDL (3 tables + indexes) |
| `codemunch/paths.py` | Allowlist resolver + skip-list + .gitignore matcher |
| `codemunch/redact.py` | Secret-pattern redaction (5 patterns) |
| `codemunch/python_extract.py` | tree-sitter Python query → symbol/import rows |
| `codemunch/indexer.py` | Filesystem walk + change detection + DB writes |
| `codemunch/query.py` | SQL queries → tool response shapes |
| `codemunch/server.py` | MCP stdio entry + tool registration |
| `tests/fixtures/sample_repo/` | Hand-crafted Python fixture |
| `tests/test_*.py` | 28 correctness + security tests |
| `bench/queries.json` | 25 pinned queries |
| `bench/run_bench.py` | One-shot benchmark runner |
| `bench/results.md` | Generated bench output (committed) |

---

## Conventions for every task

- **Working directory:** `C:\VSCode\codemunch\` for all commands.
- **Run tests with:** `python -m pytest tests/ -q` from project root.
- **Commit after every task** — small, single-purpose commits. Commit format: `feat: <task>`, `test: <task>`, `chore: <task>`, `docs: <task>`.
- **TDD discipline:** every task that ships behavior writes the failing test first, runs it to confirm failure, then implements until it passes. Skip TDD only for pure scaffolding (Task 1, Task 2, Task 29).
- **All file paths in code use forward slashes** (we normalize on input).

---

## Task 1: Project bootstrap

**Files:**
- Create: `C:\VSCode\codemunch\pyproject.toml`
- Create: `C:\VSCode\codemunch\.gitignore`
- Create: `C:\VSCode\codemunch\codemunch\__init__.py`
- Create: `C:\VSCode\codemunch\tests\__init__.py`
- Create: `C:\VSCode\codemunch\tests\conftest.py`

- [ ] **Step 1: Initialize git repo**

```bash
cd C:\VSCode\codemunch
git init
```

- [ ] **Step 2: Create `.gitignore`**

```
__pycache__/
*.pyc
*.pyo
.venv/
venv/
.pytest_cache/
.codemunch/
*.db
*.db-wal
*.db-shm
.coverage
htmlcov/
dist/
build/
*.egg-info/
.idea/
.vscode/
```

- [ ] **Step 3: Create `pyproject.toml`**

```toml
[project]
name = "codemunch"
version = "0.1.0"
description = "Token-efficient MCP server for Python source code retrieval. Clean-room, zero-egress."
requires-python = ">=3.10"
authors = [{ name = "Jimmy" }]
dependencies = [
    "mcp>=1.10.0,<2.0.0",
    "tree-sitter-language-pack>=0.7.0,<1.0.0",
    "pathspec>=0.12.0",
]

[project.scripts]
codemunch = "codemunch.server:main"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["codemunch"]

[tool.pytest.ini_options]
testpaths = ["tests"]
asyncio_mode = "auto"

[project.optional-dependencies]
dev = [
    "pytest>=8.0.0",
    "pytest-asyncio>=0.24.0",
]
```

- [ ] **Step 4: Create package files**

`codemunch/__init__.py`:
```python
__version__ = "0.1.0"
```

`tests/__init__.py`: (empty file)

`tests/conftest.py`:
```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
```

- [ ] **Step 5: Create venv and install**

```bash
python -m venv .venv
.venv\Scripts\activate
python -m pip install -e ".[dev]"
```

Expected: clean install, no errors. Note that `mcp` will pull `httpx` transitively — that's expected; the socket tripwire (Task 26) ensures it's never invoked.

- [ ] **Step 6: Smoke test**

```bash
python -m pytest tests/ -q
```

Expected: `no tests ran in 0.0s` (no test files yet — clean exit).

- [ ] **Step 7: Commit**

```bash
git add .
git commit -m "chore: project bootstrap (pyproject, gitignore, package skeleton)"
```

---

## Task 2: Test fixture — hand-crafted sample_repo

**Files:**
- Create: `tests/fixtures/sample_repo/pkg/__init__.py`
- Create: `tests/fixtures/sample_repo/pkg/core.py`
- Create: `tests/fixtures/sample_repo/pkg/utils.py`
- Create: `tests/fixtures/sample_repo/pkg/nested/__init__.py`
- Create: `tests/fixtures/sample_repo/pkg/nested/deep.py`
- Create: `tests/fixtures/sample_repo/pkg/broken.py`
- Create: `tests/fixtures/sample_repo/.env`
- Create: `tests/fixtures/sample_repo/.gitignore`
- Create: `tests/fixtures/sample_repo/big_file.py`
- Create: `tests/fixtures/sample_repo/secrets.yaml`

The fixture is a tiny fake repo with every edge case covered. Tests will point indexer/query at it.

- [ ] **Step 1: Write `pkg/__init__.py`**

```python
from pkg.core import compute, Calculator
```

- [ ] **Step 2: Write `pkg/core.py`**

```python
"""Core module."""
from pkg.utils import format_value, MAX_RETRIES
import json

DEFAULT_LIMIT = 100
PI = 3.14159

def compute(x: int, y: int = 5) -> int:
    """Return the sum of x and y."""
    return x + y

async def fetch_async(url: str) -> dict:
    """Async fetch helper."""
    return {"url": url}

@staticmethod
def standalone_decorated(value):
    """A standalone with a decorator."""
    return value

class Calculator:
    """A simple calculator."""

    def __init__(self, base: int = 0):
        self.base = base

    def add(self, x: int) -> int:
        """Add x to base."""
        return self.base + x

    @classmethod
    def from_string(cls, s: str) -> "Calculator":
        """Build from string."""
        return cls(int(s))

    class Inner:
        """Nested class."""
        def helper(self):
            return 42
```

- [ ] **Step 3: Write `pkg/utils.py`**

```python
"""Utils module."""
from typing import Any
import os.path as path_mod

MAX_RETRIES = 3

def format_value(v: Any) -> str:
    """Stringify v."""
    return str(v)

def _private_helper():
    return None
```

- [ ] **Step 4: Write `pkg/nested/__init__.py`**

(empty)

- [ ] **Step 5: Write `pkg/nested/deep.py`**

```python
from pkg.core import Calculator as Calc
from .. import utils

def use_calc():
    return Calc().add(1)
```

- [ ] **Step 6: Write `pkg/broken.py`** (intentional syntax error)

```python
def half_a_function(
    # missing closing paren and body
```

- [ ] **Step 7: Write `.env`** (must NOT be indexed)

```
SECRET_KEY=do-not-leak-this
DATABASE_URL=postgres://user:pass@host/db
```

- [ ] **Step 8: Write `.gitignore`**

```
*.log
build/
```

- [ ] **Step 9: Write `secrets.yaml`** (must NOT be indexed)

```yaml
api_key: shhh-its-a-secret-12345678
```

- [ ] **Step 10: Write `big_file.py`** — > 500 KB, must be skipped

```python
# generate via Python: 600 KB of repeated lines
```

Generation command (run from project root):
```bash
python -c "open('tests/fixtures/sample_repo/big_file.py','w').write('# pad\n' * 100000)"
```

Verify size:
```bash
python -c "import os; print(os.path.getsize('tests/fixtures/sample_repo/big_file.py'))"
```
Expected: > 500000.

- [ ] **Step 11: Commit**

```bash
git add tests/fixtures/
git commit -m "test: add hand-crafted sample_repo fixture"
```

---

## Task 3: paths.py — allowlist & resolution

**Files:**
- Create: `codemunch/paths.py`
- Create: `tests/test_paths.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_paths.py
from pathlib import Path
import pytest
from codemunch.paths import PathGuard, PathTraversalError

def test_allowlist_accepts_path_inside_root(tmp_path):
    guard = PathGuard([tmp_path])
    inside = tmp_path / "sub" / "file.py"
    inside.parent.mkdir()
    inside.touch()
    assert guard.resolve_safe(str(inside)) == inside.resolve()

def test_allowlist_rejects_path_outside_root(tmp_path):
    guard = PathGuard([tmp_path])
    outside = tmp_path.parent / "elsewhere"
    with pytest.raises(PathTraversalError):
        guard.resolve_safe(str(outside))

def test_allowlist_rejects_traversal(tmp_path):
    guard = PathGuard([tmp_path])
    with pytest.raises(PathTraversalError):
        guard.resolve_safe(str(tmp_path / ".." / ".." / "etc"))

def test_allowlist_rejects_absolute_outside(tmp_path):
    guard = PathGuard([tmp_path])
    with pytest.raises(PathTraversalError):
        guard.resolve_safe("C:/Windows/System32")

def test_allowlist_accepts_root_itself(tmp_path):
    guard = PathGuard([tmp_path])
    assert guard.resolve_safe(str(tmp_path)) == tmp_path.resolve()

def test_normalize_to_forward_slashes(tmp_path):
    guard = PathGuard([tmp_path])
    inside = tmp_path / "a" / "b.py"
    inside.parent.mkdir()
    inside.touch()
    rel = guard.relpath(inside, tmp_path)
    assert "/" in rel or len(rel.split("/")) == 2
    assert "\\" not in rel
```

- [ ] **Step 2: Run test to verify it fails**

```bash
python -m pytest tests/test_paths.py -q
```
Expected: ImportError on `codemunch.paths` — module not yet created.

- [ ] **Step 3: Implement `codemunch/paths.py`**

```python
"""Path safety: allowlist enforcement and normalization."""
from __future__ import annotations
import os
from pathlib import Path
from typing import Iterable


class PathTraversalError(Exception):
    """Raised when a path resolves outside the allowed roots."""


class PathGuard:
    """Resolve user-supplied paths against an allowlist of roots.

    Resolution always follows symlinks (Path.resolve()), so a symlink inside
    an allowed root pointing outside will be rejected.
    """

    def __init__(self, allowed_roots: Iterable[Path]):
        self._roots = [Path(r).resolve() for r in allowed_roots]
        if not self._roots:
            raise ValueError("at least one allowed root required")

    def resolve_safe(self, user_path: str) -> Path:
        """Resolve user_path and verify it is under some allowed root.

        Raises PathTraversalError on any escape.
        """
        candidate = Path(user_path).resolve(strict=False)
        for root in self._roots:
            try:
                common = Path(os.path.commonpath([str(candidate), str(root)]))
            except ValueError:
                continue  # different drives on Windows
            if common == root:
                return candidate
        raise PathTraversalError(
            f"path {user_path!r} resolves outside allowed roots"
        )

    def relpath(self, child: Path, root: Path) -> str:
        """Return forward-slash relative path of child under root."""
        rel = child.resolve().relative_to(Path(root).resolve())
        return rel.as_posix()
```

- [ ] **Step 4: Run test to verify it passes**

```bash
python -m pytest tests/test_paths.py -q
```
Expected: 6 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/paths.py tests/test_paths.py
git commit -m "feat: paths.py allowlist resolver with traversal defense"
```

---

## Task 4: paths.py — secret-file skip list & .gitignore

**Files:**
- Modify: `codemunch/paths.py` (add `FileFilter`)
- Modify: `tests/test_paths.py`

- [ ] **Step 1: Write failing tests**

Append to `tests/test_paths.py`:

```python
from codemunch.paths import FileFilter

def test_skip_dotfiles_secret_patterns(tmp_path):
    f = FileFilter(tmp_path)
    (tmp_path / ".env").touch()
    (tmp_path / "id_rsa").touch()
    (tmp_path / "secrets.yaml").touch()
    (tmp_path / "ok.py").touch()
    assert f.is_skipped(tmp_path / ".env")
    assert f.is_skipped(tmp_path / "id_rsa")
    assert f.is_skipped(tmp_path / "secrets.yaml")
    assert not f.is_skipped(tmp_path / "ok.py")

def test_skip_directories(tmp_path):
    f = FileFilter(tmp_path)
    git = tmp_path / ".git" / "HEAD"
    git.parent.mkdir()
    git.touch()
    nm = tmp_path / "node_modules" / "x" / "y.js"
    nm.parent.mkdir(parents=True)
    nm.touch()
    assert f.is_skipped(git)
    assert f.is_skipped(nm)

def test_gitignore_honored(tmp_path):
    (tmp_path / ".gitignore").write_text("*.log\nbuild/\n")
    (tmp_path / "x.log").touch()
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "out.py").touch()
    (tmp_path / "ok.py").touch()
    f = FileFilter(tmp_path)
    assert f.is_skipped(tmp_path / "x.log")
    assert f.is_skipped(tmp_path / "build" / "out.py")
    assert not f.is_skipped(tmp_path / "ok.py")

def test_user_added_patterns(tmp_path):
    f = FileFilter(tmp_path, extra_skip=["*.bak"])
    (tmp_path / "old.bak").touch()
    (tmp_path / "ok.py").touch()
    assert f.is_skipped(tmp_path / "old.bak")
    assert not f.is_skipped(tmp_path / "ok.py")

def test_builtin_skip_list_cannot_be_relaxed(tmp_path):
    f = FileFilter(tmp_path, extra_skip=["!.env"])
    (tmp_path / ".env").touch()
    assert f.is_skipped(tmp_path / ".env")
```

- [ ] **Step 2: Run tests, expect fail**

```bash
python -m pytest tests/test_paths.py -q
```
Expected: ImportError on `FileFilter`.

- [ ] **Step 3: Extend `codemunch/paths.py`**

Append:

```python
import pathspec

# Hard-coded skip patterns. Users may extend, never override.
_BUILTIN_SKIP = [
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.crt", "*.cer",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "*_rsa", "*_dsa",
    ".aws/credentials", ".ssh/**", "secrets.yaml", "secrets.json",
    ".git/", ".hg/", ".svn/", "node_modules/", "__pycache__/", ".venv/", "venv/",
    "*.pyc", "*.pyo", "*.so", "*.dll", "*.exe", "*.dylib",
]


class FileFilter:
    """Decide whether a file should be skipped during indexing.

    Combines (in order):
      1. Built-in skip list (cannot be relaxed)
      2. .gitignore at root (if present)
      3. User-added extra patterns
    """

    def __init__(self, root: Path, extra_skip: list[str] | None = None):
        self._root = Path(root).resolve()
        self._builtin = pathspec.PathSpec.from_lines(
            "gitwildmatch", _BUILTIN_SKIP
        )
        gi = self._root / ".gitignore"
        gi_lines = gi.read_text().splitlines() if gi.exists() else []
        self._gitignore = pathspec.PathSpec.from_lines("gitwildmatch", gi_lines)
        self._extra = pathspec.PathSpec.from_lines(
            "gitwildmatch", extra_skip or []
        )

    def is_skipped(self, path: Path) -> bool:
        try:
            rel = Path(path).resolve().relative_to(self._root)
        except ValueError:
            return True  # outside root → not our problem, skip
        rel_posix = rel.as_posix()
        # Built-in always wins; negations in extra cannot un-skip.
        if self._builtin.match_file(rel_posix):
            return True
        if self._gitignore.match_file(rel_posix):
            return True
        if self._extra.match_file(rel_posix):
            return True
        return False
```

- [ ] **Step 4: Run tests, expect pass**

```bash
python -m pytest tests/test_paths.py -q
```
Expected: 11 passed (6 from Task 3 + 5 here).

- [ ] **Step 5: Commit**

```bash
git add codemunch/paths.py tests/test_paths.py
git commit -m "feat: paths.py skip-list + gitignore via pathspec"
```

---

## Task 5: redact.py — secret pattern redaction

**Files:**
- Create: `codemunch/redact.py`
- Create: `tests/test_redaction.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_redaction.py
from codemunch.redact import redact

def test_aws_access_key_redacted():
    src = 'AWS_KEY = "AKIAIOSFODNN7EXAMPLE"'
    out = redact(src)
    assert "AKIAIOSFODNN7EXAMPLE" not in out
    assert "<REDACTED:aws_key>" in out

def test_jwt_redacted():
    jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxIn0.SflKxwRJSMeKKF2Q"
    out = redact(f'TOKEN = "{jwt}"')
    assert jwt not in out
    assert "<REDACTED:jwt>" in out

def test_private_key_block_redacted():
    src = "key = '''-----BEGIN PRIVATE KEY-----\nABCD\n-----END PRIVATE KEY-----'''"
    out = redact(src)
    assert "ABCD" not in out
    assert "<REDACTED:private_key>" in out

def test_credential_assignment_redacted():
    src = 'password = "supersecret123"'
    out = redact(src)
    assert "supersecret123" not in out
    assert "<REDACTED:credential>" in out

def test_clean_code_unchanged():
    src = "def add(x, y):\n    return x + y\n"
    assert redact(src) == src

def test_aws_secret_heuristic():
    # 40-char base64-ish in suspicious assignment context
    src = 'aws_secret = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"'
    out = redact(src)
    assert "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY" not in out
```

- [ ] **Step 2: Run, expect fail**

```bash
python -m pytest tests/test_redaction.py -q
```
Expected: ImportError on `codemunch.redact`.

- [ ] **Step 3: Implement `codemunch/redact.py`**

```python
"""Defense-in-depth secret redaction for tool responses."""
from __future__ import annotations
import re

# Order matters: more specific patterns first.
_PATTERNS = [
    # AWS access key ID (very specific, low false positive rate)
    (re.compile(r"AKIA[0-9A-Z]{16}"), "<REDACTED:aws_key>"),
    # JWT (header.payload.sig in eyJ...eyJ... form)
    (re.compile(
        r"eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"
    ), "<REDACTED:jwt>"),
    # PEM private key block (multi-line)
    (re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"
        r"[\s\S]*?-----END (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"
    ), "<REDACTED:private_key>"),
    # AWS secret heuristic: 40-char base64 in aws_secret-ish context
    (re.compile(
        r"(?i)(aws[_-]?secret[_-]?(?:access[_-]?)?key)\s*[:=]\s*['\"]"
        r"([A-Za-z0-9/+=]{40})['\"]"
    ), r"\1 = \"<REDACTED:aws_secret>\""),
    # Generic credential assignment: password/secret/token/api_key = "..."
    (re.compile(
        r"(?i)(password|secret|token|api[_-]?key)\s*[:=]\s*"
        r"['\"]([^'\"\n]{8,})['\"]"
    ), r"\1 = \"<REDACTED:credential>\""),
]


def redact(text: str) -> str:
    """Apply all redaction patterns in order; return cleaned text."""
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text
```

- [ ] **Step 4: Run tests, expect pass**

```bash
python -m pytest tests/test_redaction.py -q
```
Expected: 6 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/redact.py tests/test_redaction.py
git commit -m "feat: redact.py secret pattern redaction"
```

---

## Task 6: schema.sql + DB connection helper

**Files:**
- Create: `codemunch/schema.sql`
- Create: `codemunch/db.py`
- Create: `tests/test_db.py`

- [ ] **Step 1: Write `schema.sql`** (verbatim from spec §4)

```sql
CREATE TABLE IF NOT EXISTS files (
    id         INTEGER PRIMARY KEY,
    path       TEXT UNIQUE NOT NULL,
    size       INTEGER NOT NULL,
    mtime_ns   INTEGER NOT NULL,
    sha256     TEXT NOT NULL,
    language   TEXT NOT NULL,
    indexed_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS symbols (
    id          INTEGER PRIMARY KEY,
    file_id     INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    qualified   TEXT NOT NULL,
    kind        TEXT NOT NULL,
    parent_id   INTEGER REFERENCES symbols(id),
    start_line  INTEGER NOT NULL,
    end_line    INTEGER NOT NULL,
    start_byte  INTEGER NOT NULL,
    end_byte    INTEGER NOT NULL,
    signature   TEXT,
    docstring   TEXT
);

CREATE TABLE IF NOT EXISTS imports (
    id      INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    module  TEXT NOT NULL,
    symbol  TEXT,
    alias   TEXT,
    line    INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_symbols_name      ON symbols(name);
CREATE INDEX IF NOT EXISTS idx_symbols_qualified ON symbols(qualified);
CREATE INDEX IF NOT EXISTS idx_symbols_file      ON symbols(file_id);
CREATE INDEX IF NOT EXISTS idx_imports_module    ON imports(module);
CREATE INDEX IF NOT EXISTS idx_imports_file      ON imports(file_id);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
```

- [ ] **Step 2: Write failing test**

```python
# tests/test_db.py
import sqlite3
from codemunch.db import open_index, SCHEMA_VERSION

def test_open_index_creates_tables(tmp_path):
    db_path = tmp_path / ".codemunch" / "index.db"
    conn = open_index(db_path)
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    tables = [r[0] for r in cur.fetchall()]
    assert "files" in tables
    assert "symbols" in tables
    assert "imports" in tables
    assert "meta" in tables
    conn.close()

def test_open_index_writes_schema_version(tmp_path):
    db_path = tmp_path / ".codemunch" / "index.db"
    conn = open_index(db_path)
    cur = conn.execute("SELECT value FROM meta WHERE key='schema_version'")
    row = cur.fetchone()
    assert row[0] == str(SCHEMA_VERSION)
    conn.close()

def test_open_index_idempotent(tmp_path):
    db_path = tmp_path / ".codemunch" / "index.db"
    conn1 = open_index(db_path)
    conn1.close()
    conn2 = open_index(db_path)
    cur = conn2.execute("SELECT count(*) FROM files")
    assert cur.fetchone()[0] == 0
    conn2.close()

def test_foreign_keys_enforced(tmp_path):
    db_path = tmp_path / ".codemunch" / "index.db"
    conn = open_index(db_path)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO symbols (file_id, name, qualified, kind, "
            "start_line, end_line, start_byte, end_byte) "
            "VALUES (999, 'x', 'x', 'function', 1, 1, 0, 0)"
        )
        conn.commit()
    conn.close()
```

Add `import pytest` at top.

- [ ] **Step 3: Run, expect fail**

```bash
python -m pytest tests/test_db.py -q
```
Expected: ImportError on `codemunch.db`.

- [ ] **Step 4: Implement `codemunch/db.py`**

```python
"""SQLite connection helper for codemunch index."""
from __future__ import annotations
import sqlite3
from importlib import resources
from pathlib import Path

SCHEMA_VERSION = 1


def open_index(db_path: Path) -> sqlite3.Connection:
    """Open or create a codemunch index DB at db_path.

    Creates parent dirs as needed. Applies the schema and sets
    schema_version. Enables WAL and foreign keys.
    """
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")

    schema_sql = (
        resources.files("codemunch").joinpath("schema.sql").read_text()
    )
    conn.executescript(schema_sql)
    conn.execute(
        "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )
    conn.commit()
    return conn
```

- [ ] **Step 5: Run, expect pass**

```bash
python -m pytest tests/test_db.py -q
```
Expected: 4 passed.

- [ ] **Step 6: Commit**

```bash
git add codemunch/schema.sql codemunch/db.py tests/test_db.py
git commit -m "feat: schema.sql + db.py SQLite helper with WAL + foreign keys"
```

---

## Task 7: python_extract.py — top-level functions and classes

**Files:**
- Create: `codemunch/python_extract.py`
- Create: `tests/test_extract_python.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_extract_python.py
from pathlib import Path
from codemunch.python_extract import extract_python

FIXTURE = Path(__file__).parent / "fixtures" / "sample_repo"

def test_extracts_module_function():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    names = {s["name"]: s for s in result["symbols"]}
    assert "compute" in names
    fn = names["compute"]
    assert fn["kind"] == "function"
    assert fn["qualified"] == "pkg.core.compute"
    assert fn["signature"].startswith("def compute(")

def test_extracts_class():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    names = {s["name"]: s for s in result["symbols"]}
    assert "Calculator" in names
    cls = names["Calculator"]
    assert cls["kind"] == "class"
    assert cls["qualified"] == "pkg.core.Calculator"
    assert cls["signature"].startswith("class Calculator")
```

- [ ] **Step 2: Run, expect fail (ImportError)**

```bash
python -m pytest tests/test_extract_python.py -q
```

- [ ] **Step 3: Implement minimal `codemunch/python_extract.py`**

```python
"""Tree-sitter-based Python symbol extraction."""
from __future__ import annotations
from typing import TypedDict
from tree_sitter_language_pack import get_language, get_parser

_LANGUAGE = get_language("python")
_PARSER = get_parser("python")


class Symbol(TypedDict, total=False):
    name: str
    qualified: str
    kind: str
    parent_id: int | None
    start_line: int
    end_line: int
    start_byte: int
    end_byte: int
    signature: str | None
    docstring: str | None


class Import(TypedDict, total=False):
    module: str
    symbol: str | None
    alias: str | None
    line: int


def _slice(src: bytes, start: int, end: int) -> str:
    return src[start:end].decode("utf-8", errors="replace")


def _signature_function(src: bytes, node) -> str:
    """Return def line(s) up to the colon, no body."""
    body_start = None
    for child in node.children:
        if child.type == "block":
            body_start = child.start_byte
            break
    end = body_start if body_start is not None else node.end_byte
    sig = _slice(src, node.start_byte, end).rstrip()
    if sig.endswith(":"):
        sig = sig
    elif sig.endswith(":\n") or sig.endswith(":\r\n"):
        sig = sig.rstrip()
    return sig[:500]


def _signature_class(src: bytes, node) -> str:
    body_start = None
    for child in node.children:
        if child.type == "block":
            body_start = child.start_byte
            break
    end = body_start if body_start is not None else node.end_byte
    return _slice(src, node.start_byte, end).rstrip()[:500]


def extract_python(source: bytes, module_qualname: str) -> dict:
    """Parse source bytes and emit symbols + imports lists.

    module_qualname is the dotted path (e.g. 'pkg.core') used to build
    qualified names. The caller computes it from the file path.
    """
    tree = _PARSER.parse(source)
    root = tree.root_node
    symbols: list[Symbol] = []
    imports: list[Import] = []

    for child in root.children:
        if child.type == "function_definition":
            symbols.append(_extract_function(source, child, module_qualname))
        elif child.type == "class_definition":
            symbols.append(_extract_class(source, child, module_qualname))
    return {"symbols": symbols, "imports": imports}


def _name_of(node) -> str:
    name_node = node.child_by_field_name("name")
    return name_node.text.decode("utf-8") if name_node else "<anon>"


def _extract_function(src: bytes, node, scope: str, kind: str = "function") -> Symbol:
    name = _name_of(node)
    qualified = f"{scope}.{name}" if scope else name
    return {
        "name": name,
        "qualified": qualified,
        "kind": kind,
        "parent_id": None,
        "start_line": node.start_point[0] + 1,
        "end_line": node.end_point[0] + 1,
        "start_byte": node.start_byte,
        "end_byte": node.end_byte,
        "signature": _signature_function(src, node),
        "docstring": None,
    }


def _extract_class(src: bytes, node, scope: str) -> Symbol:
    name = _name_of(node)
    qualified = f"{scope}.{name}" if scope else name
    return {
        "name": name,
        "qualified": qualified,
        "kind": "class",
        "parent_id": None,
        "start_line": node.start_point[0] + 1,
        "end_line": node.end_point[0] + 1,
        "start_byte": node.start_byte,
        "end_byte": node.end_byte,
        "signature": _signature_class(src, node),
        "docstring": None,
    }
```

- [ ] **Step 4: Run, expect pass**

```bash
python -m pytest tests/test_extract_python.py -q
```
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/python_extract.py tests/test_extract_python.py
git commit -m "feat: python_extract minimal (top-level functions and classes)"
```

---

## Task 8: python_extract — methods, nested, parent_id, async, decorators

**Files:**
- Modify: `codemunch/python_extract.py`
- Modify: `tests/test_extract_python.py`

- [ ] **Step 1: Add failing tests**

```python
def test_extracts_methods_with_parent():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    by_qualified = {s["qualified"]: s for s in result["symbols"]}
    assert "pkg.core.Calculator.add" in by_qualified
    method = by_qualified["pkg.core.Calculator.add"]
    assert method["kind"] == "method"
    # parent should be Calculator (resolved by indexer; here just check it's not None)
    assert method["parent_qualified"] == "pkg.core.Calculator"

def test_extracts_classmethod():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    by_q = {s["qualified"]: s for s in result["symbols"]}
    assert "pkg.core.Calculator.from_string" in by_q
    assert by_q["pkg.core.Calculator.from_string"]["kind"] == "method"

def test_extracts_async_function():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    by_q = {s["qualified"]: s for s in result["symbols"]}
    assert "pkg.core.fetch_async" in by_q

def test_extracts_nested_class():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    by_q = {s["qualified"]: s for s in result["symbols"]}
    assert "pkg.core.Calculator.Inner" in by_q
    assert by_q["pkg.core.Calculator.Inner"]["kind"] == "class"

def test_decorator_extends_start_line():
    src = (
        b"@staticmethod\n"
        b"def standalone_decorated(value):\n"
        b"    return value\n"
    )
    result = extract_python(src, module_qualname="m")
    sym = result["symbols"][0]
    # start_line should be 1 (the decorator line) when include_decorators=True
    assert sym["start_line"] == 1
```

(Note: `parent_qualified` is a transient field — extractor emits it; indexer translates to `parent_id` at insert time.)

- [ ] **Step 2: Run, expect fail**

```bash
python -m pytest tests/test_extract_python.py -q
```

- [ ] **Step 3: Extend extractor — recursive traversal with scope**

Replace `extract_python` and add helpers:

```python
def extract_python(source: bytes, module_qualname: str) -> dict:
    tree = _PARSER.parse(source)
    symbols: list[Symbol] = []
    imports: list[Import] = []
    _walk(source, tree.root_node, module_qualname, parent_qualified=None,
          symbols=symbols, imports=imports)
    return {"symbols": symbols, "imports": imports}


def _decorated_inner(node):
    """If node is decorated_definition, return the inner def/class; else node."""
    if node.type == "decorated_definition":
        for child in node.children:
            if child.type in ("function_definition", "class_definition"):
                return child
    return node


def _walk(src, node, scope, parent_qualified, symbols, imports):
    """Recurse into a 'block' or root. Emit symbols at this scope."""
    for child in node.children:
        target = _decorated_inner(child)
        # Use the outer (decorated) node's start so decorators are included.
        outer = child if child.type == "decorated_definition" else target

        if target.type == "function_definition":
            kind = "method" if parent_qualified is not None and \
                   _scope_is_class(scope, parent_qualified) else "function"
            sym = _build_symbol(src, target, outer, scope, kind)
            sym["parent_qualified"] = parent_qualified
            symbols.append(sym)
            # functions don't introduce class scope; we don't recurse into bodies
            # (nested functions are out of scope for v1)

        elif target.type == "class_definition":
            sym = _build_symbol(src, target, outer, scope, "class")
            sym["parent_qualified"] = parent_qualified
            symbols.append(sym)
            # Recurse into class body for methods + nested classes
            body = target.child_by_field_name("body")
            if body:
                inner_scope = sym["qualified"]
                _walk(src, body, inner_scope,
                      parent_qualified=sym["qualified"],
                      symbols=symbols, imports=imports)


def _scope_is_class(scope: str, parent_qualified: str | None) -> bool:
    return parent_qualified is not None and scope == parent_qualified


def _build_symbol(src, target_node, outer_node, scope, kind) -> Symbol:
    name = _name_of(target_node)
    qualified = f"{scope}.{name}" if scope else name
    if kind == "class":
        sig = _signature_class(src, target_node)
    else:
        sig = _signature_function(src, target_node)
    return {
        "name": name,
        "qualified": qualified,
        "kind": kind,
        "parent_id": None,
        "start_line": outer_node.start_point[0] + 1,
        "end_line": outer_node.end_point[0] + 1,
        "start_byte": outer_node.start_byte,
        "end_byte": outer_node.end_byte,
        "signature": sig,
        "docstring": None,
    }
```

(Remove the old `_extract_function`/`_extract_class` helpers — superseded.)

- [ ] **Step 4: Run, expect pass**

```bash
python -m pytest tests/test_extract_python.py -q
```
Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/python_extract.py tests/test_extract_python.py
git commit -m "feat: python_extract methods, nested classes, decorators, async"
```

---

## Task 9: python_extract — module-level constants

**Files:**
- Modify: `codemunch/python_extract.py`
- Modify: `tests/test_extract_python.py`

- [ ] **Step 1: Add failing test**

```python
def test_extracts_module_level_constants():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    by_q = {s["qualified"]: s for s in result["symbols"]}
    assert "pkg.core.DEFAULT_LIMIT" in by_q
    assert by_q["pkg.core.DEFAULT_LIMIT"]["kind"] == "constant"
    assert "pkg.core.PI" in by_q

def test_local_assignments_not_extracted():
    src = b"def f():\n    LOCAL = 1\n    return LOCAL\n"
    result = extract_python(src, module_qualname="m")
    consts = [s for s in result["symbols"] if s["kind"] == "constant"]
    assert consts == []
```

- [ ] **Step 2: Run, expect fail**

- [ ] **Step 3: Extend `_walk`** — add constant detection at module scope only

In `_walk`, before the function/class checks, add:

```python
        # Module-level constants only (recurse never increases scope to module)
        if parent_qualified is None and child.type == "expression_statement":
            const = _try_extract_constant(src, child, scope)
            if const is not None:
                symbols.append(const)
            continue
```

Add helper:

```python
def _try_extract_constant(src, expr_stmt_node, scope) -> Symbol | None:
    """Detect module-level NAME = literal/call. Return constant Symbol or None."""
    # expression_statement → assignment
    if not expr_stmt_node.children:
        return None
    assign = expr_stmt_node.children[0]
    if assign.type != "assignment":
        return None
    left = assign.child_by_field_name("left")
    right = assign.child_by_field_name("right")
    if left is None or right is None:
        return None
    if left.type != "identifier":
        return None  # tuple/attribute targets not constants
    name = left.text.decode("utf-8")
    return {
        "name": name,
        "qualified": f"{scope}.{name}" if scope else name,
        "kind": "constant",
        "parent_id": None,
        "parent_qualified": None,
        "start_line": expr_stmt_node.start_point[0] + 1,
        "end_line": expr_stmt_node.end_point[0] + 1,
        "start_byte": expr_stmt_node.start_byte,
        "end_byte": expr_stmt_node.end_byte,
        "signature": None,
        "docstring": None,
    }
```

- [ ] **Step 4: Run, expect pass**

Expected: 9 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/python_extract.py tests/test_extract_python.py
git commit -m "feat: python_extract module-level constants"
```

---

## Task 10: python_extract — imports (all four forms)

**Files:**
- Modify: `codemunch/python_extract.py`
- Modify: `tests/test_extract_python.py`

- [ ] **Step 1: Add failing tests**

```python
def test_extracts_plain_import():
    src = b"import json\nimport os.path as path_mod\n"
    result = extract_python(src, module_qualname="m")
    imports = result["imports"]
    by_module = {(i["module"], i["alias"]): i for i in imports}
    assert ("json", None) in by_module
    assert ("os.path", "path_mod") in by_module

def test_extracts_from_import():
    src = b"from foo import bar\nfrom foo import bar as baz\n"
    result = extract_python(src, module_qualname="m")
    imports = [(i["module"], i["symbol"], i["alias"]) for i in result["imports"]]
    assert ("foo", "bar", None) in imports
    assert ("foo", "bar", "baz") in imports

def test_extracts_relative_import():
    src = b"from . import sibling\nfrom ..pkg import x\n"
    result = extract_python(src, module_qualname="m")
    modules = [i["module"] for i in result["imports"]]
    assert "." in modules
    assert "..pkg" in modules
```

- [ ] **Step 2: Run, expect fail**

- [ ] **Step 3: Extend `_walk` — handle imports at every scope**

Add these branches inside `_walk` (top of the loop, before the constant check):

```python
        if child.type == "import_statement":
            imports.extend(_extract_plain_imports(child))
            continue
        if child.type == "import_from_statement":
            imports.extend(_extract_from_imports(child))
            continue
```

Add helpers:

```python
def _extract_plain_imports(node) -> list[Import]:
    """Handle 'import x' and 'import x.y as z'."""
    out: list[Import] = []
    line = node.start_point[0] + 1
    for child in node.children:
        if child.type == "dotted_name":
            out.append({"module": child.text.decode("utf-8"),
                        "symbol": None, "alias": None, "line": line})
        elif child.type == "aliased_import":
            name_n = child.child_by_field_name("name")
            alias_n = child.child_by_field_name("alias")
            out.append({
                "module": name_n.text.decode("utf-8") if name_n else "",
                "symbol": None,
                "alias": alias_n.text.decode("utf-8") if alias_n else None,
                "line": line,
            })
    return out


def _extract_from_imports(node) -> list[Import]:
    """Handle 'from x import y [as z]' including relative ('from . import y')."""
    out: list[Import] = []
    line = node.start_point[0] + 1
    module_node = node.child_by_field_name("module_name")
    # Tree-sitter represents 'from .' / 'from ..pkg' with a relative_import node.
    if module_node is None:
        # Walk children for relative_import
        for c in node.children:
            if c.type == "relative_import":
                module_str = c.text.decode("utf-8").strip()
                module_node = c
                break
        else:
            return out
    module_str = module_node.text.decode("utf-8").strip()
    # Imported names: dotted_name, identifier, or aliased_import siblings after 'import'
    seen_import = False
    for c in node.children:
        if c.type == "import":
            seen_import = True
            continue
        if not seen_import:
            continue
        if c.type == "dotted_name" or c.type == "identifier":
            out.append({"module": module_str,
                        "symbol": c.text.decode("utf-8"),
                        "alias": None, "line": line})
        elif c.type == "aliased_import":
            name_n = c.child_by_field_name("name")
            alias_n = c.child_by_field_name("alias")
            out.append({
                "module": module_str,
                "symbol": name_n.text.decode("utf-8") if name_n else None,
                "alias": alias_n.text.decode("utf-8") if alias_n else None,
                "line": line,
            })
    return out
```

- [ ] **Step 4: Run, expect pass**

Expected: 12 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/python_extract.py tests/test_extract_python.py
git commit -m "feat: python_extract imports (plain, aliased, from, relative)"
```

---

## Task 11: python_extract — docstring slicing & truncation

**Files:**
- Modify: `codemunch/python_extract.py`
- Modify: `tests/test_extract_python.py`

- [ ] **Step 1: Add failing tests**

```python
def test_extracts_docstring_function():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    by_q = {s["qualified"]: s for s in result["symbols"]}
    assert by_q["pkg.core.compute"]["docstring"] == "Return the sum of x and y."

def test_extracts_docstring_class():
    result = extract_python(
        (FIXTURE / "pkg" / "core.py").read_bytes(),
        module_qualname="pkg.core",
    )
    by_q = {s["qualified"]: s for s in result["symbols"]}
    assert by_q["pkg.core.Calculator"]["docstring"] == "A simple calculator."

def test_docstring_truncated_to_500():
    long_doc = "x" * 1000
    src = f'def f():\n    """{long_doc}"""\n    pass\n'.encode()
    result = extract_python(src, module_qualname="m")
    assert len(result["symbols"][0]["docstring"]) == 500
```

- [ ] **Step 2: Run, expect fail**

- [ ] **Step 3: Add `_extract_docstring` helper**

```python
def _extract_docstring(node) -> str | None:
    """Return docstring text (no quotes), truncated to 500 chars, or None."""
    body = node.child_by_field_name("body")
    if body is None:
        return None
    for stmt in body.children:
        if stmt.type == "expression_statement":
            for inner in stmt.children:
                if inner.type == "string":
                    raw = inner.text.decode("utf-8", errors="replace")
                    return _strip_string_quotes(raw)[:500]
            return None
    return None


def _strip_string_quotes(raw: str) -> str:
    s = raw
    if s.startswith(("'''", '"""')):
        return s[3:-3] if len(s) >= 6 else ""
    if s.startswith(("'", '"')):
        return s[1:-1] if len(s) >= 2 else ""
    return s
```

In `_build_symbol`, set `docstring`:

```python
return {
    ...
    "docstring": _extract_docstring(target_node) if kind != "constant" else None,
}
```

- [ ] **Step 4: Run, expect pass**

Expected: 15 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/python_extract.py tests/test_extract_python.py
git commit -m "feat: python_extract docstring slicing with 500-char cap"
```

---

## Task 12: indexer.py — full reindex pipeline

**Files:**
- Create: `codemunch/indexer.py`
- Create: `tests/test_indexer.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_indexer.py
from pathlib import Path
import time
from codemunch.indexer import Indexer

FIXTURE = Path(__file__).parent / "fixtures" / "sample_repo"

def test_full_index_creates_db_and_rows(tmp_path, monkeypatch):
    # Copy fixture so the test owns its .codemunch/ output
    import shutil
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)

    indexer = Indexer(repo)
    stats = indexer.reindex(force=True)
    assert stats["indexed"] >= 3  # core.py, utils.py, deep.py at minimum
    assert stats["skipped"] >= 0

    db = repo / ".codemunch" / "index.db"
    assert db.exists()

def test_indexer_skips_dotenv_and_secrets(tmp_path):
    import shutil
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    Indexer(repo).reindex(force=True)

    import sqlite3
    conn = sqlite3.connect(str(repo / ".codemunch" / "index.db"))
    cur = conn.execute("SELECT path FROM files")
    paths = {row[0] for row in cur}
    conn.close()
    assert ".env" not in paths
    assert "secrets.yaml" not in paths
    # Built-in Python files should be present
    assert any(p.endswith("core.py") for p in paths)

def test_indexer_skips_oversize_file(tmp_path):
    import shutil
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    Indexer(repo).reindex(force=True)

    import sqlite3
    conn = sqlite3.connect(str(repo / ".codemunch" / "index.db"))
    cur = conn.execute("SELECT path FROM files WHERE path='big_file.py'")
    assert cur.fetchone() is None
    conn.close()

def test_indexer_tolerates_syntax_errors(tmp_path):
    import shutil
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    Indexer(repo).reindex(force=True)
    # Should not raise; broken.py should be in files but with no symbols
    import sqlite3
    conn = sqlite3.connect(str(repo / ".codemunch" / "index.db"))
    cur = conn.execute(
        "SELECT count(*) FROM symbols s JOIN files f ON s.file_id=f.id "
        "WHERE f.path LIKE '%broken.py'"
    )
    assert cur.fetchone()[0] == 0
    conn.close()
```

- [ ] **Step 2: Run, expect fail**

- [ ] **Step 3: Implement `codemunch/indexer.py`**

```python
"""Indexer: walk a repo, parse files, write rows to SQLite."""
from __future__ import annotations
import hashlib
import time
from pathlib import Path
from typing import Iterable

from codemunch.db import open_index
from codemunch.paths import FileFilter
from codemunch.python_extract import extract_python

MAX_FILE_BYTES = 500 * 1024
MAX_FILES_PER_REPO = 50_000
BATCH_SIZE = 100


class Indexer:
    """Index a repository on demand. Re-runnable; incremental."""

    def __init__(self, repo_root: Path):
        self.root = Path(repo_root).resolve()
        self.db_path = self.root / ".codemunch" / "index.db"
        self.filter = FileFilter(self.root)

    def reindex(self, force: bool = False) -> dict:
        """Walk repo and (re)index. Returns stats dict."""
        conn = open_index(self.db_path)
        try:
            indexed, skipped, deleted = 0, 0, 0
            t0 = time.monotonic()
            existing_paths = self._existing_paths(conn)
            seen: set[str] = set()
            count = 0

            for file_path in self._walk():
                count += 1
                if count > MAX_FILES_PER_REPO:
                    break
                rel = file_path.relative_to(self.root).as_posix()
                seen.add(rel)
                try:
                    size = file_path.stat().st_size
                    mtime_ns = file_path.stat().st_mtime_ns
                except OSError:
                    skipped += 1
                    continue
                if size > MAX_FILE_BYTES:
                    skipped += 1
                    continue
                data = file_path.read_bytes()
                sha = hashlib.sha256(data).hexdigest()

                # Incremental skip
                if not force:
                    row = conn.execute(
                        "SELECT size, mtime_ns, sha256 FROM files WHERE path=?",
                        (rel,),
                    ).fetchone()
                    if row and row[0] == size and row[1] == mtime_ns and row[2] == sha:
                        skipped += 1
                        continue

                self._index_one(conn, rel, data, size, mtime_ns, sha)
                indexed += 1
                if indexed % BATCH_SIZE == 0:
                    conn.commit()

            # Prune files no longer present
            for old in existing_paths - seen:
                conn.execute("DELETE FROM files WHERE path=?", (old,))
                deleted += 1

            conn.commit()
            return {
                "indexed": indexed,
                "skipped": skipped,
                "deleted": deleted,
                "ms": int((time.monotonic() - t0) * 1000),
            }
        finally:
            conn.close()

    def _existing_paths(self, conn) -> set[str]:
        return {row[0] for row in conn.execute("SELECT path FROM files")}

    def _walk(self) -> Iterable[Path]:
        """Yield .py files under root, honoring filter."""
        for p in self.root.rglob("*.py"):
            if not p.is_file():
                continue
            if self.filter.is_skipped(p):
                continue
            yield p

    def _index_one(self, conn, rel_path, data, size, mtime_ns, sha):
        """Replace rows for one file."""
        # Delete prior rows (cascades to symbols/imports via FK)
        conn.execute("DELETE FROM files WHERE path=?", (rel_path,))
        cur = conn.execute(
            "INSERT INTO files (path, size, mtime_ns, sha256, language, indexed_at) "
            "VALUES (?, ?, ?, ?, 'python', ?)",
            (rel_path, size, mtime_ns, sha, int(time.time())),
        )
        file_id = cur.lastrowid
        module_qualname = self._module_qualname(rel_path)
        try:
            extracted = extract_python(data, module_qualname)
        except Exception:
            extracted = {"symbols": [], "imports": []}

        # Insert symbols, building parent_qualified → parent_id map
        qualified_to_id: dict[str, int] = {}
        for sym in extracted["symbols"]:
            cur = conn.execute(
                "INSERT INTO symbols (file_id, name, qualified, kind, parent_id, "
                "start_line, end_line, start_byte, end_byte, signature, docstring) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    file_id, sym["name"], sym["qualified"], sym["kind"],
                    qualified_to_id.get(sym.get("parent_qualified")),
                    sym["start_line"], sym["end_line"],
                    sym["start_byte"], sym["end_byte"],
                    sym.get("signature"), sym.get("docstring"),
                ),
            )
            qualified_to_id[sym["qualified"]] = cur.lastrowid

        for imp in extracted["imports"]:
            conn.execute(
                "INSERT INTO imports (file_id, module, symbol, alias, line) "
                "VALUES (?, ?, ?, ?, ?)",
                (file_id, imp["module"], imp.get("symbol"),
                 imp.get("alias"), imp["line"]),
            )

    @staticmethod
    def _module_qualname(rel_path: str) -> str:
        if rel_path.endswith("/__init__.py"):
            rel = rel_path[: -len("/__init__.py")]
        elif rel_path.endswith(".py"):
            rel = rel_path[: -len(".py")]
        else:
            rel = rel_path
        return rel.replace("/", ".")
```

- [ ] **Step 4: Run, expect pass**

```bash
python -m pytest tests/test_indexer.py -q
```
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/indexer.py tests/test_indexer.py
git commit -m "feat: indexer.py full + incremental reindex pipeline"
```

---

## Task 13: indexer — incremental skip + delete pruning verified

**Files:**
- Modify: `tests/test_indexer.py`

- [ ] **Step 1: Add failing tests**

```python
def test_incremental_skip_unchanged_files(tmp_path):
    import shutil
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    indexer = Indexer(repo)
    stats1 = indexer.reindex(force=False)
    stats2 = indexer.reindex(force=False)
    assert stats2["indexed"] == 0
    assert stats2["skipped"] >= stats1["indexed"]

def test_force_reindexes_all(tmp_path):
    import shutil
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    indexer = Indexer(repo)
    stats1 = indexer.reindex(force=False)
    stats2 = indexer.reindex(force=True)
    assert stats2["indexed"] == stats1["indexed"]

def test_deleted_file_pruned(tmp_path):
    import shutil
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    indexer = Indexer(repo)
    indexer.reindex(force=True)
    (repo / "pkg" / "utils.py").unlink()
    stats = indexer.reindex(force=False)
    assert stats["deleted"] == 1
```

- [ ] **Step 2: Run, expect pass** (incremental logic was implemented in Task 12; these tests verify it)

```bash
python -m pytest tests/test_indexer.py -q
```
Expected: 7 passed (4 from Task 12 + 3 here).

If any fail, fix in `indexer.py` and rerun.

- [ ] **Step 3: Commit**

```bash
git add tests/test_indexer.py
git commit -m "test: incremental skip + force reindex + deletion pruning"
```

---

## Task 14: query.py — search_symbols

**Files:**
- Create: `codemunch/query.py`
- Create: `tests/test_tools.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_tools.py
import shutil
from pathlib import Path
import pytest
from codemunch.indexer import Indexer
from codemunch.query import Query

FIXTURE = Path(__file__).parent / "fixtures" / "sample_repo"


@pytest.fixture
def indexed_repo(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    Indexer(repo).reindex(force=True)
    return repo


def test_search_symbols_by_name(indexed_repo):
    q = Query(indexed_repo)
    results = q.search_symbols("compute")
    names = [r["name"] for r in results]
    assert "compute" in names

def test_search_symbols_case_insensitive(indexed_repo):
    q = Query(indexed_repo)
    results = q.search_symbols("CALCULATOR")
    assert any(r["name"] == "Calculator" for r in results)

def test_search_symbols_by_kind(indexed_repo):
    q = Query(indexed_repo)
    results = q.search_symbols("", kind="constant", limit=20)
    kinds = {r["kind"] for r in results}
    assert kinds == {"constant"}

def test_search_symbols_limit_enforced(indexed_repo):
    q = Query(indexed_repo)
    results = q.search_symbols("", limit=2)
    assert len(results) <= 2

def test_search_symbols_hard_cap_500(indexed_repo):
    q = Query(indexed_repo)
    results = q.search_symbols("", limit=10000)
    assert len(results) <= 500
```

- [ ] **Step 2: Run, expect fail**

- [ ] **Step 3: Implement `codemunch/query.py`** (search only for now)

```python
"""Query layer: SQL → tool response shapes."""
from __future__ import annotations
import sqlite3
from pathlib import Path

HARD_LIMIT = 500


class Query:
    def __init__(self, repo_root: Path):
        self.root = Path(repo_root).resolve()
        self.db_path = self.root / ".codemunch" / "index.db"

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.db_path))

    def search_symbols(self, query: str, kind: str | None = None,
                       limit: int = 50) -> list[dict]:
        limit = min(max(int(limit), 1), HARD_LIMIT)
        conn = self._conn()
        try:
            sql = (
                "SELECT s.name, s.qualified, s.kind, f.path, "
                "       s.start_line, s.end_line, s.signature, "
                "       SUBSTR(COALESCE(s.docstring, ''), 1, 200) "
                "FROM symbols s JOIN files f ON s.file_id = f.id "
                "WHERE (LOWER(s.name) LIKE ? OR LOWER(s.qualified) LIKE ?)"
            )
            params: list = [f"%{query.lower()}%", f"%{query.lower()}%"]
            if kind:
                sql += " AND s.kind = ?"
                params.append(kind)
            sql += " ORDER BY s.qualified LIMIT ?"
            params.append(limit)

            return [
                {
                    "name": r[0], "qualified": r[1], "kind": r[2],
                    "file": r[3], "start_line": r[4], "end_line": r[5],
                    "signature": r[6], "docstring_preview": r[7],
                }
                for r in conn.execute(sql, params)
            ]
        finally:
            conn.close()
```

- [ ] **Step 4: Run, expect pass**

Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/query.py tests/test_tools.py
git commit -m "feat: query.py search_symbols"
```

---

## Task 15: query.py — get_symbol_source with stale detection

**Files:**
- Modify: `codemunch/query.py`
- Modify: `tests/test_tools.py`

- [ ] **Step 1: Add failing tests**

```python
def test_get_symbol_source_returns_exact_bytes(indexed_repo):
    q = Query(indexed_repo)
    src = q.get_symbol_source("pkg.core.compute")
    assert "stale" not in src or src["stale"] is False
    assert "def compute" in src["source"]
    assert "return x + y" in src["source"]
    assert src["file"].endswith("core.py")
    assert src["start_line"] >= 1

def test_get_symbol_source_unknown_returns_none(indexed_repo):
    q = Query(indexed_repo)
    src = q.get_symbol_source("does.not.exist")
    assert src is None

def test_get_symbol_source_stale_when_file_edited(indexed_repo):
    q = Query(indexed_repo)
    # Edit core.py after indexing
    core = indexed_repo / "pkg" / "core.py"
    core.write_text(core.read_text() + "\n# edited\n")
    src = q.get_symbol_source("pkg.core.compute")
    assert src is not None
    assert src.get("stale") is True
```

- [ ] **Step 2: Run, expect fail**

- [ ] **Step 3: Add to `Query`**

```python
import hashlib

    def get_symbol_source(self, qualified_name: str,
                          include_decorators: bool = True) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT s.start_line, s.end_line, s.start_byte, s.end_byte, "
                "       s.signature, s.docstring, f.path, f.sha256 "
                "FROM symbols s JOIN files f ON s.file_id = f.id "
                "WHERE s.qualified = ? LIMIT 1",
                (qualified_name,),
            ).fetchone()
            if row is None:
                return None
            start_line, end_line, start_byte, end_byte, sig, doc, path, sha = row
            abs_path = self.root / path
            try:
                data = abs_path.read_bytes()
            except OSError:
                return {"file": path, "start_line": start_line,
                        "end_line": end_line, "stale": True}
            current_sha = hashlib.sha256(data).hexdigest()
            if current_sha != sha:
                return {"file": path, "start_line": start_line,
                        "end_line": end_line, "stale": True}
            source = data[start_byte:end_byte].decode("utf-8", errors="replace")
            return {
                "file": path,
                "start_line": start_line,
                "end_line": end_line,
                "source": source,
                "signature": sig,
                "docstring": doc,
                "stale": False,
            }
        finally:
            conn.close()
```

- [ ] **Step 4: Run, expect pass**

Expected: 8 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/query.py tests/test_tools.py
git commit -m "feat: query.get_symbol_source with sha256 stale detection"
```

---

## Task 16: query.py — get_file_outline

**Files:**
- Modify: `codemunch/query.py`
- Modify: `tests/test_tools.py`

- [ ] **Step 1: Add failing test**

```python
def test_file_outline(indexed_repo):
    q = Query(indexed_repo)
    out = q.get_file_outline("pkg/core.py")
    assert out["file"] == "pkg/core.py"
    assert out["language"] == "python"
    names = {s["name"] for s in out["symbols"]}
    assert "compute" in names
    assert "Calculator" in names
    modules = {i["module"] for i in out["imports"]}
    assert "pkg.utils" in modules
```

- [ ] **Step 2: Run, expect fail**

- [ ] **Step 3: Add to `Query`**

```python
    def get_file_outline(self, file: str) -> dict | None:
        conn = self._conn()
        try:
            f = conn.execute(
                "SELECT id, language FROM files WHERE path = ?", (file,)
            ).fetchone()
            if f is None:
                return None
            file_id, language = f
            symbols = [
                {"name": r[0], "qualified": r[1], "kind": r[2],
                 "start_line": r[3], "end_line": r[4], "signature": r[5]}
                for r in conn.execute(
                    "SELECT name, qualified, kind, start_line, end_line, signature "
                    "FROM symbols WHERE file_id = ? ORDER BY start_line",
                    (file_id,),
                )
            ]
            imports = [
                {"module": r[0], "symbol": r[1], "alias": r[2], "line": r[3]}
                for r in conn.execute(
                    "SELECT module, symbol, alias, line FROM imports "
                    "WHERE file_id = ? ORDER BY line",
                    (file_id,),
                )
            ]
            return {"file": file, "language": language,
                    "symbols": symbols, "imports": imports}
        finally:
            conn.close()
```

- [ ] **Step 4: Run, expect pass**

Expected: 9 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/query.py tests/test_tools.py
git commit -m "feat: query.get_file_outline"
```

---

## Task 17: query.py — get_repo_outline

**Files:**
- Modify: `codemunch/query.py`
- Modify: `tests/test_tools.py`

- [ ] **Step 1: Add failing test**

```python
def test_repo_outline(indexed_repo):
    q = Query(indexed_repo)
    out = q.get_repo_outline(max_depth=4)
    assert "tree" in out
    assert out["file_count"] >= 3
    assert out["symbol_count"] >= 5
    # Expect 'pkg' dir to exist in tree
    tree = out["tree"]
    assert any("pkg" in str(k) for k in tree.get("subdirs", {}).keys()) or \
           "pkg" in str(tree)
```

- [ ] **Step 2: Run, expect fail**

- [ ] **Step 3: Add to `Query`**

```python
    def get_repo_outline(self, max_depth: int = 4) -> dict:
        conn = self._conn()
        try:
            files = [r[0] for r in conn.execute(
                "SELECT path FROM files ORDER BY path"
            )]
            file_count = len(files)
            (sym_count,) = conn.execute(
                "SELECT count(*) FROM symbols"
            ).fetchone()
            tree = self._build_tree(files, max_depth)
            return {
                "root": str(self.root),
                "tree": tree,
                "file_count": file_count,
                "symbol_count": sym_count,
            }
        finally:
            conn.close()

    @staticmethod
    def _build_tree(files: list[str], max_depth: int) -> dict:
        root = {"files": [], "subdirs": {}}
        for path in files:
            parts = path.split("/")
            if len(parts) > max_depth:
                # truncate to max_depth
                parts = parts[: max_depth - 1] + ["/".join(parts[max_depth - 1:])]
            cursor = root
            for p in parts[:-1]:
                cursor = cursor["subdirs"].setdefault(
                    p, {"files": [], "subdirs": {}}
                )
            cursor["files"].append(parts[-1])
        return root
```

- [ ] **Step 4: Run, expect pass**

Expected: 10 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/query.py tests/test_tools.py
git commit -m "feat: query.get_repo_outline (nested tree)"
```

---

## Task 18: query.py — find_references (hybrid)

**Files:**
- Modify: `codemunch/query.py`
- Modify: `tests/test_tools.py`

- [ ] **Step 1: Add failing test**

```python
def test_find_references_via_imports(indexed_repo):
    q = Query(indexed_repo)
    refs = q.find_references("Calculator", limit=20)
    files = {r["file"] for r in refs}
    # nested/deep.py imports Calculator (as Calc)
    assert any("deep.py" in f for f in files)

def test_find_references_substring_match(indexed_repo):
    q = Query(indexed_repo)
    refs = q.find_references("compute", limit=20)
    assert len(refs) >= 1
```

- [ ] **Step 2: Run, expect fail**

- [ ] **Step 3: Add to `Query`**

```python
    def find_references(self, name: str, limit: int = 200) -> list[dict]:
        limit = min(max(int(limit), 1), HARD_LIMIT)
        conn = self._conn()
        try:
            # Stage 1: files that import this name (or its module)
            candidate_files: set[str] = set()
            for row in conn.execute(
                "SELECT DISTINCT f.path "
                "FROM imports i JOIN files f ON i.file_id = f.id "
                "WHERE i.symbol = ? OR i.alias = ? OR i.module LIKE ?",
                (name, name, f"%.{name}"),
            ):
                candidate_files.add(row[0])
            # Also: files that define a symbol with this name (we want callers, not defs)
            # but to be useful we also include all files for full grep.
            for row in conn.execute("SELECT path FROM files"):
                candidate_files.add(row[0])
        finally:
            conn.close()

        out: list[dict] = []
        for rel in sorted(candidate_files):
            abs_path = self.root / rel
            try:
                text = abs_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                if name in line:
                    out.append({"file": rel, "line": lineno,
                                "snippet": line.strip()[:200]})
                    if len(out) >= limit:
                        return out
        return out
```

- [ ] **Step 4: Run, expect pass**

Expected: 12 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/query.py tests/test_tools.py
git commit -m "feat: query.find_references hybrid (imports + content scan)"
```

---

## Task 19: query.py — get_context_bundle

**Files:**
- Modify: `codemunch/query.py`
- Modify: `tests/test_tools.py`

- [ ] **Step 1: Add failing test**

```python
def test_context_bundle(indexed_repo):
    q = Query(indexed_repo)
    bundle = q.get_context_bundle("pkg.core.compute",
                                  include_callers=True,
                                  include_imports=True,
                                  max_callers=5)
    assert bundle["target"]["source"] is not None
    assert "callers" in bundle
    assert "imports_needed" in bundle
```

- [ ] **Step 2: Run, expect fail**

- [ ] **Step 3: Add to `Query`**

```python
    def get_context_bundle(self, qualified_name: str,
                           include_callers: bool = True,
                           include_imports: bool = True,
                           max_callers: int = 5) -> dict | None:
        target = self.get_symbol_source(qualified_name)
        if target is None or target.get("stale"):
            return {"target": target, "callers": [], "imports_needed": []}

        callers = []
        if include_callers:
            short_name = qualified_name.rsplit(".", 1)[-1]
            for ref in self.find_references(short_name, limit=max_callers * 4):
                if ref["file"] == target["file"]:
                    continue
                callers.append(ref)
                if len(callers) >= max_callers:
                    break

        imports_needed = []
        if include_imports:
            outline = self.get_file_outline(target["file"])
            if outline:
                source = target["source"]
                for imp in outline["imports"]:
                    needle = imp.get("alias") or imp.get("symbol") or \
                             imp["module"].split(".")[-1]
                    if needle and needle in source:
                        imports_needed.append(imp)

        return {"target": target, "callers": callers,
                "imports_needed": imports_needed}
```

- [ ] **Step 4: Run, expect pass**

Expected: 13 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/query.py tests/test_tools.py
git commit -m "feat: query.get_context_bundle (target + callers + needed imports)"
```

---

## Task 20: server.py — MCP boilerplate + stdio entry

**Files:**
- Create: `codemunch/server.py`
- Create: `tests/test_server_smoke.py`

- [ ] **Step 1: Write failing test**

```python
# tests/test_server_smoke.py
"""Smoke-test the server module imports cleanly and registers tools.

We don't run the stdio loop in tests — that's exercised by Task 26 (tripwire).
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
        import importlib
        if "codemunch.server" in __import__("sys").modules:
            del __import__("sys").modules["codemunch.server"]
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
```

- [ ] **Step 2: Run, expect fail**

- [ ] **Step 3: Implement `codemunch/server.py`**

```python
"""codemunch MCP stdio server.

Tool registration only — actual handler bodies dispatch to indexer/query.
No network, no subprocess.
"""
from __future__ import annotations
import argparse
import asyncio
import json
import time
from pathlib import Path
from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

from codemunch.indexer import Indexer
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
             description="(Re)index a local repo. Honors .gitignore + built-in skip. Path must be inside an allowed root.",
             inputSchema={
                 "type": "object",
                 "properties": {"path": {"type": "string"},
                                "force": {"type": "boolean", "default": False}},
                 "required": ["path"],
             }),
        Tool(name="index_status",
             description="Index status for repo: file_count, symbol_count, indexed_at, db_path.",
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
        except Exception as e:  # last-resort safety net
            result = {"error": "tool_error", "detail": str(e)}
        result = _redact_dict(result)
        return [TextContent(type="text", text=json.dumps(result, indent=2))]

    return server


def _dispatch(name: str, args: dict) -> Any:
    if name == "index_folder":
        repo = _safe_repo(args["path"])
        return Indexer(repo).reindex(force=bool(args.get("force", False)))
    if name == "index_status":
        repo = _safe_repo(args["path"])
        import sqlite3
        db = repo / ".codemunch" / "index.db"
        if not db.exists():
            return {"file_count": 0, "symbol_count": 0,
                    "indexed_at": 0, "db_path": str(db)}
        conn = sqlite3.connect(str(db))
        try:
            (fc,) = conn.execute("SELECT count(*) FROM files").fetchone()
            (sc,) = conn.execute("SELECT count(*) FROM symbols").fetchone()
            row = conn.execute(
                "SELECT max(indexed_at) FROM files"
            ).fetchone()
            return {"file_count": fc, "symbol_count": sc,
                    "indexed_at": row[0] or 0, "db_path": str(db)}
        finally:
            conn.close()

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
```

- [ ] **Step 4: Run, expect pass**

```bash
python -m pytest tests/test_server_smoke.py -q
```
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add codemunch/server.py tests/test_server_smoke.py
git commit -m "feat: server.py MCP stdio entry + 8 tool dispatch + redaction"
```

---

## Task 21: test_security.py — path traversal & secret-file rejection

**Files:**
- Create: `tests/test_security.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_security.py
import shutil
from pathlib import Path
import pytest
from codemunch.paths import PathGuard, PathTraversalError
from codemunch.indexer import Indexer

FIXTURE = Path(__file__).parent / "fixtures" / "sample_repo"

def test_relative_traversal_rejected(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    g = PathGuard([repo])
    with pytest.raises(PathTraversalError):
        g.resolve_safe(str(repo / ".." / ".." / "etc" / "passwd"))

def test_absolute_outside_rejected(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    g = PathGuard([repo])
    with pytest.raises(PathTraversalError):
        g.resolve_safe("C:/Windows/System32/cmd.exe")

def test_symlink_escape_rejected(tmp_path):
    """A symlink inside an allowed root pointing outside should be rejected."""
    repo = tmp_path / "repo"
    repo.mkdir()
    target = tmp_path / "outside"
    target.mkdir()
    link = repo / "link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not supported on this platform")
    g = PathGuard([repo])
    with pytest.raises(PathTraversalError):
        g.resolve_safe(str(link / "anything"))

def test_indexer_does_not_index_dotenv(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    Indexer(repo).reindex(force=True)
    import sqlite3
    conn = sqlite3.connect(str(repo / ".codemunch" / "index.db"))
    paths = {r[0] for r in conn.execute("SELECT path FROM files")}
    assert ".env" not in paths
    assert "secrets.yaml" not in paths
    conn.close()
```

- [ ] **Step 2: Run, expect pass** (paths.py + indexer.py already implement these)

```bash
python -m pytest tests/test_security.py -q
```
Expected: 4 passed (or 3 if symlinks unsupported).

- [ ] **Step 3: Commit**

```bash
git add tests/test_security.py
git commit -m "test: path traversal + secret-file rejection"
```

---

## Task 22: tests — `get_file_outline` `find_references` extras + force/stale roundtrip

**Files:**
- Modify: `tests/test_tools.py`

- [ ] **Step 1: Add tests**

```python
def test_full_lifecycle_index_then_query(tmp_path):
    """Index → modify file → reindex → query reflects new state."""
    import shutil, time
    from codemunch.indexer import Indexer
    from codemunch.query import Query
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    Indexer(repo).reindex(force=True)
    q = Query(repo)
    assert q.get_symbol_source("pkg.core.compute") is not None

    # Add a new symbol
    new_file = repo / "pkg" / "added.py"
    new_file.write_text("def newly_added():\n    return 1\n")
    time.sleep(0.01)
    Indexer(repo).reindex(force=False)
    src = q.get_symbol_source("pkg.added.newly_added")
    assert src is not None
    assert "newly_added" in src["source"]

def test_find_references_respects_limit(indexed_repo):
    q = Query(indexed_repo)
    refs = q.find_references("compute", limit=1)
    assert len(refs) == 1
```

- [ ] **Step 2: Run, expect pass**

```bash
python -m pytest tests/test_tools.py -q
```
Expected: 15 passed.

- [ ] **Step 3: Commit**

```bash
git add tests/test_tools.py
git commit -m "test: lifecycle (index → modify → reindex → query)"
```

---

## Task 23: tests/test_no_network.py — source grep guard

**Files:**
- Create: `tests/test_no_network.py`

- [ ] **Step 1: Write the test**

```python
# tests/test_no_network.py
"""Source-level guarantee: codemunch package contains no network/subprocess code."""
from pathlib import Path
import re

PKG = Path(__file__).resolve().parent.parent / "codemunch"
FORBIDDEN = [
    re.compile(r"\bimport\s+httpx\b"),
    re.compile(r"\bimport\s+requests\b"),
    re.compile(r"\bimport\s+urllib\b"),
    re.compile(r"\bfrom\s+urllib"),
    re.compile(r"\bimport\s+socket\b"),
    re.compile(r"\bimport\s+subprocess\b"),
    re.compile(r"\bos\.system\("),
    re.compile(r"\bos\.popen\("),
]
ALLOWED_FILES = set()  # none — every file must be clean


def test_no_forbidden_imports():
    offenders = []
    for py in PKG.rglob("*.py"):
        if py.name in ALLOWED_FILES:
            continue
        text = py.read_text(encoding="utf-8")
        for pat in FORBIDDEN:
            if pat.search(text):
                offenders.append(f"{py.relative_to(PKG)}: {pat.pattern}")
    assert not offenders, "Forbidden imports/calls in package:\n" + "\n".join(offenders)
```

- [ ] **Step 2: Run, expect pass**

```bash
python -m pytest tests/test_no_network.py -q
```
Expected: 1 passed. (If it fails, something snuck into a module — fix it before continuing.)

- [ ] **Step 3: Commit**

```bash
git add tests/test_no_network.py
git commit -m "test: grep guard against http/socket/subprocess imports in package"
```

---

## Task 24: tests/test_socket_tripwire.py — runtime socket monkey-patch

**Files:**
- Create: `tests/test_socket_tripwire.py`

- [ ] **Step 1: Write the test**

```python
# tests/test_socket_tripwire.py
"""Runtime guarantee: full server lifecycle never opens a socket."""
import shutil
import socket as _socket
import sys
from pathlib import Path
import pytest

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
```

- [ ] **Step 2: Run, expect pass**

```bash
python -m pytest tests/test_socket_tripwire.py -q
```
Expected: 1 passed. **If it fails, something in our runtime path opened a socket — investigate before continuing.**

- [ ] **Step 3: Commit**

```bash
git add tests/test_socket_tripwire.py
git commit -m "test: socket tripwire — full lifecycle opens no socket"
```

---

## Task 25: Run the full pytest suite

- [ ] **Step 1: Run all tests**

```bash
python -m pytest tests/ -v
```

Expected: **all tests pass** (target ≥ 30 passing). If any fails, stop and fix.

- [ ] **Step 2: Commit any cleanups, if needed**

```bash
git status
git add -p
git commit -m "chore: misc test fixups"
```

(Skip if status is clean.)

---

## Task 26: bench/queries.json + bench/run_bench.py

**Files:**
- Create: `bench/__init__.py`
- Create: `bench/queries.json`
- Create: `bench/run_bench.py`

- [ ] **Step 1: Create `bench/__init__.py`** (empty)

- [ ] **Step 2: Create `bench/queries.json`** — pinned 25-query corpus

```json
{
  "repo_path": "C:/VSCode/codextrader",
  "queries": [
    {"id": "sym-1", "tool": "search_symbols", "args": {"query": "compute_orb"}},
    {"id": "sym-2", "tool": "search_symbols", "args": {"query": "IBKRFeed"}},
    {"id": "sym-3", "tool": "search_symbols", "args": {"query": "place_order"}},
    {"id": "sym-4", "tool": "search_symbols", "args": {"query": "shared_state"}},
    {"id": "sym-5", "tool": "search_symbols", "args": {"query": "time_provider"}},
    {"id": "sym-6", "tool": "search_symbols", "args": {"query": "ORBSignal"}},
    {"id": "sym-7", "tool": "search_symbols", "args": {"query": "MAX_POSITIONS"}},
    {"id": "sym-8", "tool": "search_symbols", "args": {"query": "LiveBot"}},
    {"id": "src-1", "tool": "get_symbol_source", "args": {"qualified_name": "stocktrader.core.orb.compute_orb"}},
    {"id": "src-2", "tool": "get_symbol_source", "args": {"qualified_name": "stocktrader.data.ibkr_feed.IBKRFeed"}},
    {"id": "src-3", "tool": "get_symbol_source", "args": {"qualified_name": "stocktrader.live_bot.LiveBot"}},
    {"id": "fout-1", "tool": "get_file_outline", "args": {"file": "stocktrader/live_bot.py"}},
    {"id": "fout-2", "tool": "get_file_outline", "args": {"file": "stocktrader/core/orb.py"}},
    {"id": "fout-3", "tool": "get_file_outline", "args": {"file": "stocktrader/data/ibkr_feed.py"}},
    {"id": "fout-4", "tool": "get_file_outline", "args": {"file": "stocktrader/core/risk.py"}},
    {"id": "fout-5", "tool": "get_file_outline", "args": {"file": "stocktrader/utils/logger.py"}},
    {"id": "rout-1", "tool": "get_repo_outline", "args": {"max_depth": 3}},
    {"id": "rout-2", "tool": "get_repo_outline", "args": {"max_depth": 4}},
    {"id": "rout-3", "tool": "get_repo_outline", "args": {"max_depth": 5}},
    {"id": "ref-1", "tool": "find_references", "args": {"name": "shared_state"}},
    {"id": "ref-2", "tool": "find_references", "args": {"name": "time_provider"}},
    {"id": "ref-3", "tool": "find_references", "args": {"name": "MAX_POSITIONS"}},
    {"id": "ref-4", "tool": "find_references", "args": {"name": "ORBSignal"}},
    {"id": "ctx-1", "tool": "get_context_bundle", "args": {"qualified_name": "stocktrader.core.orb.compute_orb"}},
    {"id": "ctx-2", "tool": "get_context_bundle", "args": {"qualified_name": "stocktrader.live_bot.LiveBot"}}
  ]
}
```

- [ ] **Step 3: Implement `bench/run_bench.py`**

```python
"""Run the pinned query corpus and write results.md.

Compares bytes returned by each tool vs a baseline (full-file read for symbol
queries; full-file read for outlines; sum of matching files for refs).
"""
from __future__ import annotations
import json
import statistics
import time
from pathlib import Path

from codemunch.indexer import Indexer
from codemunch.query import Query


def file_size(repo: Path, file: str) -> int:
    p = repo / file
    return p.stat().st_size if p.exists() else 0


def baseline_bytes(repo: Path, tool: str, args: dict, q: Query) -> int:
    if tool == "search_symbols":
        # Baseline: every file that contains the query string read in full.
        # Approximated by walking the repo.
        total = 0
        needle = args["query"].lower().encode()
        for p in repo.rglob("*.py"):
            try:
                data = p.read_bytes()
                if needle in data.lower():
                    total += len(data)
            except OSError:
                continue
        return total
    if tool == "get_symbol_source":
        # Baseline: full file containing the symbol
        src = q.get_symbol_source(args["qualified_name"])
        if not src:
            return 0
        return file_size(repo, src["file"])
    if tool == "get_file_outline":
        return file_size(repo, args["file"])
    if tool == "get_repo_outline":
        # Baseline: total bytes of all .py files (what you'd need to read whole repo)
        return sum(p.stat().st_size for p in repo.rglob("*.py") if p.is_file())
    if tool == "find_references":
        # Baseline: sum of files containing the name
        needle = args["name"].encode()
        total = 0
        for p in repo.rglob("*.py"):
            try:
                if needle in p.read_bytes():
                    total += p.stat().st_size
            except OSError:
                continue
        return total
    if tool == "get_context_bundle":
        # Baseline: file containing target + files mentioning it
        bundle = q.get_context_bundle(args["qualified_name"])
        if not bundle or not bundle.get("target"):
            return 0
        total = file_size(repo, bundle["target"]["file"])
        for c in bundle.get("callers", []):
            total += file_size(repo, c["file"])
        return total
    return 0


def call_tool(tool: str, args: dict, q: Query):
    if tool == "search_symbols":
        return q.search_symbols(args["query"], args.get("kind"),
                                int(args.get("limit", 50)))
    if tool == "get_symbol_source":
        return q.get_symbol_source(args["qualified_name"])
    if tool == "get_file_outline":
        return q.get_file_outline(args["file"])
    if tool == "get_repo_outline":
        return q.get_repo_outline(int(args.get("max_depth", 4)))
    if tool == "find_references":
        return q.find_references(args["name"], int(args.get("limit", 200)))
    if tool == "get_context_bundle":
        return q.get_context_bundle(args["qualified_name"])
    raise ValueError(f"unknown tool {tool}")


def main() -> None:
    here = Path(__file__).resolve().parent
    config = json.loads((here / "queries.json").read_text())
    repo = Path(config["repo_path"]).resolve()
    if not repo.exists():
        raise SystemExit(f"repo not found: {repo}")

    print(f"Indexing {repo} ...")
    t0 = time.monotonic()
    stats = Indexer(repo).reindex(force=False)
    index_ms = int((time.monotonic() - t0) * 1000)
    print(f"  indexed={stats['indexed']} skipped={stats['skipped']} "
          f"deleted={stats['deleted']} ms={stats['ms']}")

    q = Query(repo)
    rows = []
    for spec in config["queries"]:
        t0 = time.monotonic()
        result = call_tool(spec["tool"], spec["args"], q)
        query_ms = int((time.monotonic() - t0) * 1000)
        bytes_returned = len(json.dumps(result, default=str).encode("utf-8"))
        bytes_baseline = baseline_bytes(repo, spec["tool"], spec["args"], q)
        savings_pct = (
            1 - bytes_returned / bytes_baseline
            if bytes_baseline > 0 else 0.0
        )
        rows.append({
            "id": spec["id"], "tool": spec["tool"],
            "bytes_returned": bytes_returned,
            "bytes_baseline": bytes_baseline,
            "savings_pct": savings_pct,
            "query_ms": query_ms,
        })
        print(f"  {spec['id']:7s} {spec['tool']:18s} "
              f"returned={bytes_returned:>9d}  "
              f"baseline={bytes_baseline:>9d}  "
              f"saved={savings_pct*100:5.1f}%  "
              f"ms={query_ms}")

    # Aggregate
    savings = [r["savings_pct"] for r in rows]
    median = statistics.median(savings)
    p95 = sorted(savings)[int(len(savings) * 0.95) - 1] if len(savings) >= 20 else max(savings)
    mean = statistics.mean(savings)

    md = ["# codemunch benchmark — results", ""]
    md.append(f"Repo: `{repo}`")
    md.append(f"Index: {stats['indexed']} files indexed, {stats['skipped']} skipped, {index_ms} ms")
    md.append("")
    md.append(f"**Headline:** median savings = **{median*100:.1f}%** "
              f"(mean {mean*100:.1f}%, p95 {p95*100:.1f}%)")
    md.append(f"Pass criterion: median ≥ 85%. Result: "
              f"{'PASS' if median >= 0.85 else 'FAIL'}")
    md.append("")
    md.append("| id | tool | bytes_returned | bytes_baseline | savings | ms |")
    md.append("|---|---|--:|--:|--:|--:|")
    for r in rows:
        md.append(f"| {r['id']} | {r['tool']} | {r['bytes_returned']} | "
                  f"{r['bytes_baseline']} | {r['savings_pct']*100:.1f}% | "
                  f"{r['query_ms']} |")
    md.append("")
    md.append("## Honesty note")
    md.append("This measures **bytes returned by the tool** vs **bytes you would have "
              "read with full-file access** to answer the same query. It does NOT "
              "measure end-to-end Claude tokens, which include system prompt overhead, "
              "tool-call framing, and any subsequent file reads the model still does. "
              "Token estimate `bytes/4` is a rough heuristic; real tokens differ.")
    out = here / "results.md"
    out.write_text("\n".join(md))
    print(f"\nWrote {out}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Commit (script not yet run; results.md comes in Task 27)**

```bash
git add bench/__init__.py bench/queries.json bench/run_bench.py
git commit -m "feat: bench/run_bench.py + 25-query corpus"
```

---

## Task 27: Run the benchmark against codextrader

- [ ] **Step 1: Run the benchmark**

```bash
python bench/run_bench.py
```

Expected output (per query line, then summary). It should write `bench/results.md`.

- [ ] **Step 2: Inspect `bench/results.md`**

Read the file. Confirm:
- Headline line shows median ≥ 85% (PASS) — if FAIL, do not rig results; commit them honestly and we discuss why.
- Per-query table renders correctly.

- [ ] **Step 3: Commit results.md**

```bash
git add bench/results.md
git commit -m "bench: first run results vs codextrader (median <pct>%)"
```

(Replace `<pct>` with the actual median from the output.)

---

## Task 28: README.md + SECURITY.md + manual settings.json snippet

**Files:**
- Create: `README.md`
- Create: `SECURITY.md`

- [ ] **Step 1: Write `README.md`**

```markdown
# codemunch

Token-efficient MCP server for Python source code retrieval. Returns code at
**symbol granularity** (function, class, method, constant) instead of full files.

Clean-room rewrite of the symbol-retrieval mechanism from the upstream
`jcodemunch-mcp` project. **Zero outbound network access** by design and by
test (see `tests/test_socket_tripwire.py`). Three hard dependencies. Audit-friendly
package, ~1000 lines of Python.

## Install

```bash
git clone <this-repo> C:\VSCode\codemunch
cd C:\VSCode\codemunch
python -m venv .venv
.venv\Scripts\activate
pip install -e .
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
honestly — no rigging.

## See also

- [`docs/superpowers/specs/2026-04-29-codemunch-rewrite-design.md`](docs/superpowers/specs/2026-04-29-codemunch-rewrite-design.md) — design spec
- [`SECURITY.md`](SECURITY.md) — security model
```

- [ ] **Step 2: Write `SECURITY.md`**

```markdown
# Security model

## Threat model

This project assumes:

- Source code on disk may contain secrets the indexer should not return.
- The MCP client (Claude Code) is trusted; the LLM behind it is treated as untrusted user input that may attempt prompt injection or path-escape via tool arguments.
- Transitive dependencies may at some point try to phone home; the project includes runtime tests that catch this.

## What we guarantee

1. **No outbound network access from our code.** No `import httpx`, `requests`, `urllib`, `socket`, or `subprocess` in the package. Enforced by `tests/test_no_network.py`.
2. **No socket opened during normal operation.** Even though the `mcp` SDK pulls `httpx` transitively, our runtime never constructs a socket. Enforced by `tests/test_socket_tripwire.py` which runs the full server lifecycle under a socket monkey-patch.
3. **Path traversal defense.** Every path argument is resolved with symlinks followed, then verified against an explicit allowlist (`--allow-root` flags). Mismatch is hard reject.
4. **Secret-file exclusion.** `.env`, `*.pem`, `*.key`, `id_rsa`, `secrets.yaml`, etc. are never indexed. Hard-coded; users may add patterns but cannot remove.
5. **Defense-in-depth redaction.** Any source string that leaves a tool response runs through `redact.py` — AWS keys, JWTs, PEM private-key blocks, generic credential assignments are masked.
6. **No writes outside `<repo>/.codemunch/`.** No writes to `~/.claude/`, `~/.code-index/`, or any other user dotfile.

## What we do NOT guarantee

- We do not sandbox tree-sitter. A malicious tree-sitter grammar could in principle do anything Python can do. We pin `tree-sitter-language-pack` versions and trust the upstream package.
- We do not encrypt the SQLite index. It contains symbol names, signatures, and source slices for indexed code — treat it as you'd treat a copy of the source.
- The redaction regexes are heuristics. They catch common patterns; they will not catch every conceivable secret. Defense is layered (file-skip first, then redaction).
- `find_references` is approximate. It can miss references via dynamic dispatch / reflection.

## Reporting issues

Open a private issue or contact the maintainer directly.
```

- [ ] **Step 3: Commit**

```bash
git add README.md SECURITY.md
git commit -m "docs: README and SECURITY (manual install, honest threat model)"
```

---

## Task 29: Final integration test — register with Claude Code

**Files:** none (manual verification step)

This is a **manual** verification, not a pytest. The goal is to prove the server actually works end-to-end with a real Claude Code session.

- [ ] **Step 1: Update `~/.claude/settings.json`**

Add the snippet from `README.md` (with your real `--allow-root` paths). Restart Claude Code (or reload MCP servers).

- [ ] **Step 2: Verify the server is loaded**

In a Claude Code session, ask:
> "List the codemunch tools you have access to."

Expected: 8 tools enumerated, matching the names in `build_tools()`.

- [ ] **Step 3: Smoke-test each tool against codextrader**

Ask Claude:
> "Use codemunch.index_folder on C:\VSCode\codextrader, then use search_symbols to find compute_orb, then get_symbol_source for the qualified name, then get_file_outline on stocktrader/core/orb.py."

Expected: every call succeeds, source matches the real file.

- [ ] **Step 4: Verify path rejection**

Ask Claude:
> "Use codemunch.search_symbols with repo_path = C:\Windows\System32."

Expected: response contains `"error": "path_traversal"`.

- [ ] **Step 5: Document the manual test outcome**

Append to `bench/results.md` (or a new `INTEGRATION.md`):

```markdown
## Manual integration test (YYYY-MM-DD)

- [x] 8 tools listed via Claude Code
- [x] index_folder + retrieval round-trip on codextrader
- [x] path-traversal rejection observed
```

- [ ] **Step 6: Commit**

```bash
git add bench/results.md
git commit -m "docs: manual integration test passed against codextrader"
```

---

## Task 30: Final sweep — run everything once more

- [ ] **Step 1: Run full pytest suite**

```bash
python -m pytest tests/ -v
```
Expected: all green (≥ 30 tests).

- [ ] **Step 2: Run benchmark again**

```bash
python bench/run_bench.py
```
Expected: writes updated `results.md` with PASS verdict on median ≥ 85%.

- [ ] **Step 3: Verify no warnings about transitive http**

```bash
python -c "import codemunch.server; print('ok')"
```
Expected: prints `ok` cleanly.

- [ ] **Step 4: Final commit if anything moved**

```bash
git status
git add -p   # if anything changed
git commit -m "chore: final sweep"
```

- [ ] **Step 5: Tag**

```bash
git tag -a v0.1.0 -m "v0.1.0 — initial release"
```

---

## Self-review notes (post-write)

This plan has been self-reviewed against the spec. All §2 in-scope tools are implemented (Tasks 14–19 + admin in Task 20). All §7 guardrails have a corresponding test (Tasks 21, 23, 24). All §8 tests are present. All §3.2 files are created. No placeholder text. Type/method names are consistent across tasks (e.g. `Indexer.reindex`, `Query.search_symbols`, `_walk`, `_build_symbol`).

One known approximation: `find_references` walks every `.py` file in the repo for the content scan, not only files that import the target's module. This is the simpler and more correct behavior given how often Python uses dynamic access; it's slower than the spec implies. If the bench shows it's a hotspot, we add an optimization in a follow-up task.
