"""Query layer: SQL → tool response shapes."""
from __future__ import annotations
import bisect
import hashlib
import posixpath
import re
import sqlite3
from pathlib import Path

from codemunch.db import (SCHEMA_VERSION, connect, foreign_index, index_path,
                          stored_version)
from codemunch.engine import METHOD_PARENTS
from codemunch.ident import make_id, split_id
from codemunch.indexer import Indexer, require_repo
from codemunch.langs import all_languages
from codemunch.redact import mode_for, redact

HARD_LIMIT = 500
MAX_AMBIGUOUS = 20
NOTES_MAX = 4096  # bytes of note text in a context bundle
MAX_NOTES = 20
OUTLINE_MAX_FILES = 2000  # file names listed by get_repo_outline
# Caller scan budget: once the caller list is full, stop after this many
# files or bytes read and report the cut.
CALLER_FILE_BUDGET = 20_000
CALLER_BYTE_BUDGET = 64 << 20
_DOC_KINDS = ("section", "patch")
_CODE_SPAN = re.compile(r"`([^`\n]+)`")

_SYM_COLS = (
    "s.id, s.name, s.path, s.ordinal, s.qualified, s.kind, f.path, "
    "s.start_line, s.end_line, s.start_byte, s.end_byte, s.def_byte, "
    "s.signature, s.docstring, f.sha256, f.language"
)


# Kinds a constructor gives way to.
_CLASS_KINDS = frozenset({"class", "struct", "record", "enum", "object",
                          "interface"})


def _prefer(rows: list, name: str) -> list:
    """Narrow suffix matches: a row whose path is the text wins, and a
    constructor gives way to its class (`Store` vs `Store.Store`). A
    namespace function `log::log` is not dropped for its namespace."""
    exact = [r for r in rows if r[2] == name]
    if exact:
        return exact
    if not any(r[5] in _CLASS_KINDS for r in rows):
        return rows
    other = [r for r in rows if r[5] != "constructor"]
    return other or rows


def _sym_row(r) -> dict:
    keys = ("rowid", "name", "path", "ordinal", "qualified", "kind", "file",
            "start_line", "end_line", "start_byte", "end_byte", "def_byte",
            "signature", "docstring", "sha256", "language")
    d = dict(zip(keys, r))
    d["id"] = make_id(d["file"], d["path"], d["ordinal"])
    return d


def _brief(d: dict) -> dict:
    return {"id": d["id"], "kind": d["kind"], "file": d["file"],
            "lines": [d["start_line"], d["end_line"]],
            "signature": d["signature"]}


def _norm_file(file: str | None) -> str | None:
    if not file:
        return None
    return file.replace("\\", "/").removeprefix("./")


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _file_filters(language: str | None, path_prefix: str | None):
    """SQL fragment and params restricting `f` (files) rows."""
    sql, params = "", []
    if language:
        language = language.lower()
        known = {lang.name for lang in all_languages()} | {"text"}
        if language not in known:
            raise ValueError(f"unknown language {language!r}; one of "
                             + ", ".join(sorted(known)))
        sql += " AND f.language = ?"
        params.append(language)
    prefix = _norm_file(path_prefix)
    if prefix:
        sql += " AND substr(f.path, 1, ?) = ?"
        params += [len(prefix), prefix]
    return sql, params


def _word(name: str, flags: int = 0) -> re.Pattern:
    """Whole-word name. The literal comes first and the left boundary is
    a lookbehind after it, so re can scan for the literal; with the
    lookbehind first, a miss over a large file costs 30 times more."""
    n = re.escape(name)
    return re.compile(n + r"(?<!\w" + n + r")(?!\w)", flags)


# Languages that call each other's symbols.
_FAMILIES = {"java": "jvm", "kotlin": "jvm", "c": "c", "cpp": "c",
             "typescript": "js", "tsx": "js", "javascript": "js"}
_DOC_LANGUAGES = frozenset({"markdown", "yaml", "toml", "patch", "text"})
# Functions called without parentheses: `deploy prod`. PowerShell
# also has `$obj.Method()` and `$x=Get-Thing`, so it keeps those hits.
_BARE_SHELL = frozenset({"shell", "make"})
# Constructors called by their class name.
_INIT_NAMES = frozenset({"constructor", "_init", "__init__"})

# Lines that are only a comment, by language.
_HASH_COMMENT = re.compile(r"\s*#")
_SLASH_COMMENT = re.compile(r"\s*(?://|/\*|\*(?:\s|/|$))")
_COMMENT = {
    **dict.fromkeys(("python", "shell", "yaml", "toml", "cmake", "make",
                     "gdscript", "powershell"), _HASH_COMMENT),
    **dict.fromkeys(("c", "cpp", "java", "kotlin", "javascript",
                     "typescript", "tsx", "rust", "glsl", "qml"),
                    _SLASH_COMMENT),
    "lua": re.compile(r"\s*--"),
}
# Shell quoting and trailing comments. A quoted name can still be a
# call (`trap 'cleanup' EXIT`, `bash -c "deploy"`), so it ranks low.
_SHELL_QUOTED = re.compile(r"'[^'\n]*'|\"[^\"$`\n]*\"")
_SHELL_COMMENT = re.compile(r"(?:^|\s)#.*")
# Every quoted string, `"$(x)"` too; only to find where a comment starts.
_SHELL_STRING = re.compile(r"'[^'\n]*'|\"(?:[^\"\\\n]|\\.)*\"")
# Closed C-style block comments on one line: `/* hot */ draw();`.
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/")


def _def_pattern(name: str, shell: bool, flags: int = 0) -> re.Pattern:
    """A definition by keyword, for defs the index doesn't hold (a
    function nested in another): `def`, `fn`, `fun`, `func`,
    `function`, `sub`, and in shell `name()`."""
    n = re.escape(name)
    pattern = (r"(?<![\w$])(?:def|fn|fun|func|function|sub)\s+\*?\s*"
               r"(?:<[^<>\n]*>\s*)?(?:[\w.:]+[.:])?" + n + r"(?![\w$])")
    if shell:
        pattern += r"|^\s*" + n + r"\s*\(\s*\)\s*\{?\s*$"
    return re.compile(pattern, flags | re.M)


def _form_pattern(name: str, kotlin: bool, flags: int = 0) -> re.Pattern:
    """Call forms: `name(`, `.name(`, `name<T>(` with one level of
    nested `<>`, `::name`, `name::<`, `name!`, `@name`, `<Name`, and
    Kotlin's trailing lambda `name {`."""
    n = re.escape(name)
    word = r"(?<![\w$])" + n
    forms = [
        word + r"\s*(?:<(?:[^<>()\n]|<[^<>()\n]*>){0,80}>\s*)?\(",
        r"::\s*" + n + r"(?![\w$])", word + r"::<", word + r"!",
        r"@(?:[\w.]+\.)?" + n + r"(?![\w$])", r"<" + n + r"(?![\w$])"]
    if kotlin:
        forms.append(word + r"\s*\{")
    return re.compile("|".join(forms), flags | re.M)


def _form_hint(name: str, flags: int = 0) -> list[re.Pattern]:
    """A superset of _form_pattern for a whole-file test. Each pattern
    starts with a literal, which re scans for fast; one search with the
    full alternation costs ten times more."""
    n = re.escape(name)
    return [re.compile(n + r"(?:\s*(?:<(?:[^<>()\n]|<[^<>()\n]*>){0,80}>\s*)?"
                       r"\(|::<|!|\s*\{)", flags),
            re.compile(r"::\s*" + n, flags), re.compile(r"@[\w.]*" + n, flags),
            re.compile(r"<" + n, flags)]


def _hint_hit(hint: list[re.Pattern], text: str) -> bool:
    """True if any hint matches. The first hint starts with the bare
    name, so a hit inside a longer word (`load_config(` for `config`) is
    skipped here rather than in the pattern, which keeps the literal
    scan fast."""
    for m in hint[0].finditer(text):
        i = m.start()
        if i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "_$"):
            return True
    return any(p.search(text) for p in hint[1:])


def _command_pattern(name: str, flags: int = 0,
                     powershell: bool = False) -> re.Pattern:
    """Shell call form: the name in command position, or the command
    a `trap`, `xargs`, `nohup`, `sudo` or `command` runs. PowerShell also
    takes `$x = Name`, `@(Name)`, `{ Name }` and `a, Name`. Multiline, so
    one search can test a whole file."""
    starts = r"[;&|(`={,]|@\(" if powershell else r"[;&|(`]"
    return re.compile(
        r"(?:^|" + starts + r"|\$\(|(?<![\w-])(?:then|do|if|elif|else|while|until|"
        r"time|exec|xargs|nohup|sudo|command|!)\s|(?<![\w-])trap\s+['\"]?)"
        r"\s*" + re.escape(name) + r"(?=\s|$|[;&|)`'\"])", flags | re.M)


class _CallPatterns:
    """Patterns for one target name; flags=re.I for PowerShell."""

    def __init__(self, name: str, owners: list[str], flags: int = 0):
        self.word = _word(name, flags)
        self.owners = [_word(w, flags) for w in owners]
        self.defs = {False: _def_pattern(name, False, flags),
                     True: _def_pattern(name, True, flags)}
        self.forms = {False: _form_pattern(name, False, flags),
                      True: _form_pattern(name, True, flags)}
        self.hint = _form_hint(name, flags)
        self.command = _command_pattern(name, flags)
        self.ps_command = _command_pattern(name, flags, powershell=True)
        self.ps_form = re.compile(self.ps_command.pattern + "|"
                                  + self.forms[False].pattern, flags | re.M)


# PowerShell comment-based help: `<# .EXAMPLE Get-Thing #>`.
_PS_HELP = re.compile(r"<#.*?#>", re.S)


def _block_lines(pattern: re.Pattern, text: str) -> list[tuple[int, int]]:
    """First and last line of each match of pattern in text."""
    out = []
    for m in pattern.finditer(text):
        first = text.count("\n", 0, m.start()) + 1
        out.append((first, first + m.group().count("\n")))
    return out


# Extensions an import names a file by: `#include "util.h"`,
# `source lib.sh`, `. ./Util.ps1`, `from "./util.js"`.
_SOURCE_EXT = re.compile(r"\.(?:pyi?|c|cc|cpp|cxx|h|hh|hpp|hxx|inl|[cm]?[jt]sx?|"
                         r"sh|bash|zsh|ps1|psm1|psd1|lua)$", re.I)
# Languages whose imports name modules, not paths: `pkg.util`.
_DOTTED_IMPORTS = frozenset({"python", "rust", "lua", "java", "kotlin"})
_JS = frozenset({"javascript", "typescript", "tsx"})


def _imports_file(target: str, rel: str, lang: str, module: str,
                  symbol: str | None) -> bool:
    """Whether an import row in rel names the target's file or module
    (`from pkg import util`, `use crate::util`, `source lib.sh`).

    Relative JS/TS paths are resolved; other rows match on the file
    stem only, so a same-named file elsewhere also counts.
    """
    path = posixpath.splitext(target)[0]
    stem = posixpath.basename(path)
    if stem in ("__init__", "mod", "index"):
        stem = posixpath.basename(posixpath.dirname(target))
    if lang in _JS and module.startswith("."):
        spec = posixpath.normpath(posixpath.join(posixpath.dirname(rel), module))
        spec = _SOURCE_EXT.sub("", spec)
        return spec == path or (
            posixpath.basename(path) == "index"
            and spec == posixpath.dirname(target))
    last = re.split(r"[/\\]", module)[-1]
    if lang not in _DOTTED_IMPORTS:
        last = _SOURCE_EXT.sub("", last)
    names = [re.split(r"::|\.", last)[-1]]
    if symbol and symbol not in ("*", "default"):
        names.append(symbol)
    if lang == "powershell":
        return stem.lower() in (n.lower() for n in names)
    return stem in names


def _hit_lines(pattern: re.Pattern, text: str) -> list[int]:
    """Numbers of the lines that match pattern, counting `\n` only."""
    out: list[int] = []
    line_end = -1
    counted, n = 0, 1
    for m in pattern.finditer(text):
        start = m.start()
        if start <= line_end:
            continue
        n += text.count("\n", counted, start)
        counted = start
        out.append(n)
        line_end = text.find("\n", start)
        if line_end < 0:
            break
    return out


def _bare_hit(name: str, line: str) -> bool | None:
    """How a shell-like line names `name`: None when only in a comment,
    a path, a flag, a variable or an assignment; True when only inside
    quotes; False otherwise."""
    pat = re.compile(r"(?<![\w/$=.-])" + re.escape(name) + r"(?![\w/=.-])")
    # A `#` inside quotes doesn't start a comment: `echo "a # b"; deploy`.
    masked = _SHELL_STRING.sub(lambda m: " " * len(m.group()), line)
    cut = _SHELL_COMMENT.search(masked)
    text = line[:cut.start()] if cut else line
    if pat.search(text) is None:
        return None
    return pat.search(_SHELL_QUOTED.sub(" ", text)) is None


class Query:
    """Read side of the index.

    Every tool but index_status builds the index first when it is
    missing or from another schema version; that build refuses a
    directory without .git unless allow_non_repo is set.
    """

    def __init__(self, repo_root: Path, allow_non_repo: bool = False):
        self.root = Path(repo_root).resolve()
        self.db_path = self.root / ".codemunch" / "index.db"
        self.allow_non_repo = allow_non_repo
        self._ready = False
        self._indexer: Indexer | None = None

    @property
    def indexer(self) -> Indexer:
        """One Indexer per query object; it also guards every file read."""
        if self._indexer is None:
            self._indexer = Indexer(self.root)
        return self._indexer

    def _conn(self) -> sqlite3.Connection:
        return connect(index_path(self.root))

    def _version(self) -> str | None:
        """Stored schema version; None without an index, "corrupt" if
        index.db is not SQLite."""
        if not index_path(self.root).exists():
            return None
        conn = None
        try:
            conn = self._conn()
            return stored_version(conn)
        except sqlite3.DatabaseError:
            return "corrupt"
        finally:
            if conn is not None:
                conn.close()

    def _ensure_index(self) -> None:
        if self._ready:
            return
        current = self._version() == str(SCHEMA_VERSION)
        if not current:
            require_repo(self.root, self.allow_non_repo)
            self.indexer.reindex()
        self._ready = True

    def index_status(self) -> dict:
        """Counts from the index as it is; never builds or rebuilds it."""
        empty = {"file_count": 0, "symbol_count": 0, "indexed_at": 0,
                 "db_path": str(self.db_path)}
        version = self._version()
        if version is None:
            return empty
        if version == "corrupt":
            return {**empty, "corrupt": True}
        if version == "unknown":
            raise foreign_index(self.db_path)
        if version != str(SCHEMA_VERSION):
            return {**empty, "schema_outdated": True}
        conn = self._conn()
        try:
            (fc,) = conn.execute("SELECT count(*) FROM files").fetchone()
            (sc,) = conn.execute("SELECT count(*) FROM symbols").fetchone()
            (at,) = conn.execute("SELECT max(indexed_at) FROM files").fetchone()
            languages = dict(conn.execute(
                "SELECT language, count(*) FROM files GROUP BY language "
                "ORDER BY count(*) DESC, language"))
            (big_count,) = conn.execute(
                "SELECT count(*) FROM skipped_files").fetchone()
            big = [{"file": r[0], "size": r[1]} for r in conn.execute(
                "SELECT path, size FROM skipped_files ORDER BY path LIMIT 20")]
            out = {"file_count": fc, "symbol_count": sc,
                   "indexed_at": at or 0, "db_path": str(self.db_path),
                   "languages": languages,
                   "too_big": {"count": big_count, "files": big}}
            (bad_count,) = conn.execute(
                "SELECT count(*) FROM files WHERE status != 'ok'").fetchone()
            if bad_count:
                out["parse_problems"] = {
                    "count": bad_count,
                    "by_status": dict(conn.execute(
                        "SELECT status, count(*) FROM files WHERE status != 'ok' "
                        "GROUP BY status ORDER BY status")),
                    "files": [{"file": r[0], "status": r[1], "detail": r[2]}
                              for r in conn.execute(
                                  "SELECT path, status, detail FROM files "
                                  "WHERE status != 'ok' ORDER BY path LIMIT 20")]}
            return out
        finally:
            conn.close()

    def search_symbols(self, query: str, kind: str | None = None,
                       limit: int = 50, language: str | None = None,
                       path_prefix: str | None = None) -> list[dict]:
        """Case-insensitive substring match on name and qualified name.

        Exact name matches come first.
        """
        self._ensure_index()
        limit = min(max(int(limit), 1), HARD_LIMIT)
        # `::` reads as `.`, and also matches names stored with `::`.
        raw = query.lower()
        needle = raw.replace("::", ".")
        pattern = f"%{_like_escape(needle)}%"
        raw_pattern = f"%{_like_escape(raw)}%"
        sql = (
            "SELECT s.name, s.qualified, s.kind, f.path, s.start_line, "
            "s.end_line, s.signature, SUBSTR(s.docstring, 1, 200), "
            "s.path, s.ordinal "
            "FROM symbols s JOIN files f ON s.file_id = f.id "
            "WHERE (LOWER(s.name) LIKE ? ESCAPE '\\' "
            "OR LOWER(s.qualified) LIKE ? ESCAPE '\\' "
            "OR LOWER(s.name) LIKE ? ESCAPE '\\' "
            "OR LOWER(s.qualified) LIKE ? ESCAPE '\\')"
        )
        params: list = [pattern, pattern, raw_pattern, raw_pattern]
        if kind:
            sql += " AND s.kind = ?"
            params.append(kind)
        extra, extra_params = _file_filters(language, path_prefix)
        sql += extra + (" ORDER BY LOWER(s.name) IN (?, ?) DESC, s.qualified, "
                        "f.path, s.start_line LIMIT ?")
        params += extra_params + [needle, raw, limit]
        conn = self._conn()
        try:
            return [
                {
                    "id": make_id(r[3], r[8], r[9]),
                    "name": r[0], "qualified": r[1], "kind": r[2],
                    "file": r[3], "start_line": r[4], "end_line": r[5],
                    "signature": r[6], "docstring_preview": r[7],
                }
                for r in conn.execute(sql, params)
            ]
        finally:
            conn.close()

    def _resolve(self, conn, text: str, file: str | None) -> list[dict]:
        """Find symbols for an id, qualified name, path or name.

        Order: exact id, exact qualified name, then a dot- or
        space-bounded suffix of the path or qualified name. The first
        step with any match wins; the caller handles several matches.
        Outside an exact id, code symbols beat Markdown sections and
        patches, since notes give sections the names of the classes they
        describe and patch subjects often end in one.
        """
        text = text.strip()
        file = _norm_file(file)
        parts = split_id(text)
        if parts is not None:
            id_file, guesses = parts
            known = conn.execute(
                "SELECT 1 FROM files WHERE path = ?", (id_file,)
            ).fetchone()
            if known and (file is None or file == id_file):
                for path, ordinal in guesses:
                    rows = conn.execute(
                        f"SELECT {_SYM_COLS} FROM symbols s "
                        "JOIN files f ON s.file_id = f.id "
                        "WHERE f.path = ? AND s.path = ? AND s.ordinal = ?",
                        (id_file, path, ordinal),
                    ).fetchall()
                    if rows:
                        return [_sym_row(r) for r in rows]
                # The file part names an indexed file: look up the rest
                # in it. `Type::member` can also name a file `Type`, so
                # fall back to reading the whole text as a name.
                rows = self._by_name(conn, guesses[-1][0], id_file)
                if rows:
                    return rows
        return self._by_name(conn, text, file)

    def _by_name(self, conn, text: str, file: str | None) -> list[dict]:
        """Exact qualified name, then path or name suffix, in file if given.
        `::` reads as `.`; a name stored with `::` (a Markdown heading)
        is tried as written when that finds nothing."""
        rows = self._by_name_as(conn, text.replace("::", "."), file)
        if not rows and "::" in text:
            rows = self._by_name_as(conn, text, file)
        return rows

    def _by_name_as(self, conn, name: str, file: str | None) -> list[dict]:
        where_file = " AND f.path = :file" if file is not None else ""
        params = {"t": name, "n": len(name), "file": file}
        order = " ORDER BY f.path, s.start_line"
        rows = conn.execute(
            f"SELECT {_SYM_COLS} FROM symbols s JOIN files f ON s.file_id = f.id "
            f"WHERE s.qualified = :t{where_file}{order}", params,
        ).fetchall()
        code = [r for r in rows if r[5] not in _DOC_KINDS]
        if code:
            rows = code
        else:
            # Only docs (or nothing) matched exactly: a code symbol with
            # the same name further down still wins.
            exact = rows
            rows = conn.execute(
                f"SELECT {_SYM_COLS} FROM symbols s JOIN files f ON s.file_id = f.id "
                "WHERE (s.path = :t OR s.name = :t "
                "  OR (length(s.path) > :n AND substr(s.path, -:n) = :t "
                "      AND substr(s.path, -:n - 1, 1) IN ('.', ' ')) "
                "  OR (length(s.qualified) > :n AND substr(s.qualified, -:n) = :t "
                "      AND substr(s.qualified, -:n - 1, 1) IN ('.', ' ')))"
                f"{where_file}{order}", params,
            ).fetchall()
            code = [r for r in rows if r[5] not in _DOC_KINDS]
            rows = code or exact or rows
            rows = _prefer(rows, name)
        return [_sym_row(r) for r in rows]

    def _lookup(self, text: str, file: str | None):
        """One symbol dict, an ambiguity result, or None."""
        conn = self._conn()
        try:
            rows = self._resolve(conn, text, file)
        finally:
            conn.close()
        if not rows:
            return None
        if len(rows) > 1:
            return {"ambiguous": True, "count": len(rows),
                    "matches": [_brief(d) for d in rows[:MAX_AMBIGUOUS]]}
        return rows[0]

    def get_symbol_source(self, symbol: str,
                          include_decorators: bool = True,
                          file: str | None = None) -> dict | None:
        """Source of one symbol, re-indexing its file once if it changed.

        Returns None when nothing matches, an ambiguity result when
        several symbols do, `gone` when the file was deleted, and
        `refreshed` when the file was re-indexed first.
        """
        self._ensure_index()
        refreshed = False
        gone = None
        # A third pass only after a name's file was gone: the next hit
        # may need its own refresh.
        for attempt in range(3):
            found = self._lookup(symbol, file)
            if found is None and gone is not None:
                return gone
            if found is None:
                return {"error": "not_found", "refreshed": True} if refreshed else None
            if found.get("ambiguous"):
                # Changed or deleted files can leave stale rows in the
                # list; re-index them and look again.
                if attempt == 0 and self._refresh_stale(
                        {m["file"] for m in found["matches"]}):
                    refreshed = True
                    continue
                return {**found, "refreshed": True} if refreshed else found
            base = {"id": found["id"], "name": found["name"],
                    "kind": found["kind"], "file": found["file"],
                    "start_line": found["start_line"],
                    "end_line": found["end_line"]}
            data = self.indexer.read_checked(found["file"])
            if data is not None and hashlib.sha256(data).hexdigest() == found["sha256"]:
                result = self._source(found, data, include_decorators)
                notes = self._notes(found)
                if notes:
                    result["notes"] = notes
                if refreshed:
                    result["refreshed"] = True
                return result
            if attempt == 2 or (attempt == 1 and gone is None):
                break
            outcome = self.indexer.reindex_file(found["file"])
            if outcome == "gone":
                gone = {"id": found["id"], "file": found["file"], "gone": True}
                if attempt == 0 and symbol.strip() != found["id"]:
                    # A name, not an id: another file may define it too.
                    refreshed = True
                    continue
                return gone
            if outcome == "too_big":
                return {"id": found["id"], "file": found["file"],
                        "too_big": True}
            refreshed = True
        return {**base, "stale": True}

    def _refresh_stale(self, files: set) -> bool:
        """Re-index those of files whose content changed; True if any."""
        conn = self._conn()
        try:
            stored = dict(conn.execute(
                "SELECT path, sha256 FROM files WHERE path IN (%s)"
                % ",".join("?" * len(files)), sorted(files)))
        finally:
            conn.close()
        changed = False
        for rel, sha in stored.items():
            data = self.indexer.read_checked(rel)
            if data is None or hashlib.sha256(data).hexdigest() != sha:
                self.indexer.reindex_file(rel)
                changed = True
        return changed

    def _notes(self, found: dict) -> list | None:
        """Markdown notes for a class-like symbol or a method.

        A class gets the ids of sections whose heading equals its name.
        A method gets the lines of its parent's sections that mention
        it in backticks, as {id, line, text}.
        """
        method = None
        name = found["name"]
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT p.name, p.kind FROM symbols s JOIN symbols p "
                "ON s.parent_id = p.id WHERE s.id = ?", (found["rowid"],)
            ).fetchone()
            in_class = row is not None and row[1] in METHOD_PARENTS
            segments = found["path"].split(".")
            if found["kind"] in ("method", "constructor") or (
                    found["kind"] == "declaration" and in_class):
                # Out-of-line `Foo::bar` (also inside a namespace) and Lua
                # `M:bar` have no class parent; the path still names the
                # owner.
                owner = row[0] if in_class else (
                    segments[-2] if len(segments) > 1 else None)
                if owner is None:
                    return None
                # Rust `impl Display for Point` documents `Point`.
                method, name = name, owner.rsplit(" for ", 1)[-1]
            elif found["kind"] not in METHOD_PARENTS:
                return None
            rows = conn.execute(
                "SELECT f.path, s.path, s.ordinal, s.start_line, s.end_line "
                "FROM symbols s JOIN files f ON s.file_id = f.id "
                "WHERE s.name = ? AND s.kind = 'section' "
                "ORDER BY f.path, s.start_line LIMIT ?",
                (name, MAX_NOTES)).fetchall()
            # `# Db` holds a nested `## Db`; list only the outer one.
            ids = [make_id(r[0], r[1], r[2]) for r in rows
                   if not any(o is not r and o[0] == r[0] and o[3] <= r[3]
                              and r[4] <= o[4] and (o[3], o[4]) != (r[3], r[4])
                              for o in rows)]
        finally:
            conn.close()
        if method is None:
            return ids
        word = _word(method)
        lines = []
        for sid in ids:
            sec = self.get_symbol_source(sid) or {}
            for n, line in enumerate(sec.get("source", "").splitlines(),
                                     start=sec.get("start_line", 0)):
                if any(word.search(span) for span in _CODE_SPAN.findall(line)):
                    lines.append({"id": sid, "line": n, "text": line.strip()})
        return lines

    def _note_text(self, notes: list) -> tuple[str, bool]:
        """Text of a symbol's notes, cut to NOTES_MAX bytes."""
        parts = []
        size = 0
        for note in notes:
            if isinstance(note, dict):
                text = note["text"]
            else:
                text = (self.get_symbol_source(note) or {}).get("source", "")
            parts.append(text)
            size += len(text.encode()) + 1
            if size > NOTES_MAX:
                break
        raw = "\n".join(parts).encode()
        cut = len(raw) > NOTES_MAX
        return raw[:NOTES_MAX].decode("utf-8", errors="ignore"), cut

    @staticmethod
    def _source(d: dict, data: bytes, include_decorators: bool) -> dict:
        start = d["start_byte"] if include_decorators else d["def_byte"]
        start_line = d["start_line"] + data.count(b"\n", d["start_byte"], start)
        source = data[start:d["end_byte"]].decode("utf-8", errors="replace")
        return {
            "id": d["id"], "name": d["name"], "kind": d["kind"],
            "file": d["file"], "start_line": start_line,
            "end_line": d["end_line"],
            "source": redact(source, mode_for(d["language"], d["file"])),
            "signature": d["signature"],
            "docstring": d["docstring"],
        }

    def _refresh_if_changed(self, file: str) -> str | None:
        """Re-index one file whose size or mtime changed.

        Returns "refreshed", "gone", "too_big" or None (unchanged).
        """
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT size, mtime_ns FROM files WHERE path = ?", (file,)
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        st = self.indexer.lstat_checked(file)
        if st is not None and (st.st_size, st.st_mtime_ns) == tuple(row):
            return None
        outcome = self.indexer.reindex_file(file)
        return "refreshed" if outcome == "indexed" else outcome

    def get_file_outline(self, file: str) -> dict | None:
        self._ensure_index()
        file = _norm_file(file)
        state = self._refresh_if_changed(file)
        if state in ("gone", "too_big"):
            return {"file": file, state: True}
        conn = self._conn()
        try:
            f = conn.execute(
                "SELECT id, language FROM files WHERE path = ?", (file,)
            ).fetchone()
            if f is None:
                big = conn.execute(
                    "SELECT 1 FROM skipped_files WHERE path = ?", (file,)
                ).fetchone()
                return {"file": file, "too_big": True} if big else None
            file_id, language = f
            symbols = [
                {"id": make_id(file, r[6], r[7]),
                 "name": r[0], "qualified": r[1], "kind": r[2],
                 "start_line": r[3], "end_line": r[4], "signature": r[5]}
                for r in conn.execute(
                    "SELECT name, qualified, kind, start_line, end_line, "
                    "signature, path, ordinal "
                    "FROM symbols WHERE file_id = ? ORDER BY start_line, id",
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
            out = {"file": file, "language": language,
                   "symbols": symbols, "imports": imports}
            if state == "refreshed":
                out["refreshed"] = True
            return out
        finally:
            conn.close()

    def get_repo_outline(self, max_depth: int = 4) -> dict:
        self._ensure_index()
        conn = self._conn()
        try:
            # Planted rows (`../x`, NUL, skipped names) are not listed.
            files = [r[0] for r in conn.execute(
                "SELECT path FROM files ORDER BY path"
            ) if self.indexer.path_ok(r[0])]
            file_count = len(files)
            (sym_count,) = conn.execute(
                "SELECT count(*) FROM symbols"
            ).fetchone()
            tree, listed = self._build_tree(files, max_depth, OUTLINE_MAX_FILES)
            out = {
                "root": str(self.root),
                "tree": tree,
                "file_count": file_count,
                "symbol_count": sym_count,
            }
            if listed < file_count:
                out["truncated"] = True
            return out
        finally:
            conn.close()

    def get_context_bundle(self, symbol: str,
                           include_callers: bool = True,
                           include_imports: bool = True,
                           max_callers: int = 5,
                           file: str | None = None) -> dict | None:
        target = self.get_symbol_source(symbol, file=file)
        if target is None or "source" not in target:
            return target

        callers, cut = (self._callers(target, max_callers) if include_callers
                        else ([], False))

        imports_needed = []
        if include_imports:
            outline = self.get_file_outline(target["file"])
            source = target["source"]
            for imp in (outline or {}).get("imports", []):
                symbol_name = imp.get("symbol")
                if symbol_name == "*":
                    symbol_name = None
                needle = imp.get("alias") or symbol_name or \
                    re.split(r"::|[./]", imp["module"])[-1]
                if needle and _word(needle).search(source):
                    imports_needed.append(imp)

        out = {"target": target, "callers": callers,
               "imports_needed": imports_needed}
        if cut:
            out["callers_truncated"] = True
        if target.get("notes"):
            out["notes"], cut = self._note_text(target["notes"])
            if cut:
                out["notes_truncated"] = True
        return out

    def find_references(self, name: str, limit: int = 200,
                        language: str | None = None,
                        path_prefix: str | None = None) -> list[dict]:
        """Whole-word matches of name in indexed files.

        Files that import the name come first. `in` is the id of the
        innermost symbol around the line, when there is one.
        """
        self._ensure_index()
        limit = min(max(int(limit), 1), HARD_LIMIT)
        if not name.strip():
            return []
        importing, languages = self._files_for(name, language, path_prefix)
        return self._scan(_word(name), importing + list(languages),
                          languages, limit)

    def _files_for(self, name: str, language: str | None = None,
                   path_prefix: str | None = None) -> tuple[list, dict]:
        """Files that import name, and every file's language, by path."""
        extra, extra_params = _file_filters(language, path_prefix)
        conn = self._conn()
        try:
            importing = [r[0] for r in conn.execute(
                "SELECT DISTINCT f.path "
                "FROM imports i JOIN files f ON i.file_id = f.id "
                "WHERE (i.symbol = ? OR i.alias = ? OR i.module = ? "
                "OR i.module LIKE ? ESCAPE '\\')" + extra + " ORDER BY f.path",
                [name, name, name, f"%.{_like_escape(name)}"] + extra_params,
            )]
            languages = dict(conn.execute(
                "SELECT f.path, f.language FROM files f WHERE 1=1" + extra
                + " ORDER BY f.path", extra_params).fetchall())
        finally:
            conn.close()
        return importing, languages

    def _scan(self, pattern: re.Pattern, order: list, languages: dict,
              limit: int, skip=None) -> list[dict]:
        """Lines matching pattern, file by file in order.

        skip(rel, line, data) drops a hit before it counts.
        """
        out: list[dict] = []
        done: set[str] = set()
        for rel in order:
            if rel in done:
                continue
            done.add(rel)
            data = self.indexer.read_checked(rel)
            if data is None:
                continue
            text = data.decode("utf-8", errors="replace")
            if not pattern.search(text):
                continue
            # Redact the whole file before cutting snippets: a cut can
            # split a secret from its key, and key blocks span lines.
            # Redaction keeps every newline, so line numbers still hold.
            # Matching the redacted text means a search can't confirm a
            # masked value.
            lines = redact(text, mode_for(languages.get(rel), rel)).splitlines()
            hits = [n + 1 for n, line in enumerate(lines)
                    if pattern.search(line)]
            if skip is not None:
                hits = [n for n in hits if not skip(rel, n, data)]
            if not hits:
                continue
            # Spans come from the index; refresh a changed file first so
            # `in` names the symbol around the line as it is now.
            state = self._refresh_if_changed(rel)
            if state == "gone":
                continue
            spans = [] if state == "too_big" else self._spans(rel)
            for lineno in hits:
                ref = {"file": rel, "line": lineno,
                       "snippet": lines[lineno - 1].strip()[:200]}
                inner = self._innermost(spans, lineno)
                if inner is not None:
                    ref["in"] = inner
                out.append(ref)
                if len(out) >= limit:
                    return out
        return out

    def _callers(self, target: dict, limit: int) -> tuple[list[dict], bool]:
        """Likely call sites of target, best first.

        Candidates are whole-word hits of the name, without the target
        itself, lines that define a symbol of that name, and comment-only
        lines. Shell and Make files also drop hits in trailing comments,
        paths, flags and assignments. Rank: docs and config last, then
        code outside the target's family (Java and Kotlin, C and C++,
        TS and JS). Within the family: for a member, files that name its
        type (or define it) first; quoted shell hits after other hits;
        the target's language before the rest of its family; files that
        import the name or hold the target; lines with a call form; then
        path and line. True with the list when the scan budget cut it
        short.
        """
        limit = min(int(limit), HARD_LIMIT)
        if limit <= 0:
            return [], False
        conn = self._conn()
        try:
            row = conn.execute("SELECT language FROM files WHERE path = ?",
                               (target["file"],)).fetchone()
        finally:
            conn.close()
        language = row[0] if row else None
        name = target["name"]
        path = target["id"].split("::", 1)[-1].rsplit("#", 1)[0].split(".")
        is_init = name in _INIT_NAMES and len(path) > 1
        if is_init:
            name = path[-2]  # `new Parser(`, `Parser(`
        # The type or namespace a member belongs to: `Widget` for a
        # method or a header declaration, `Flush` and `Store` for a
        # Rust `impl Flush for Store`. A constructor is found by that
        # name already, so every hit names it.
        owners: list[str] = []
        if (len(path) > 1 and not is_init and language not in _DOC_LANGUAGES
                and target["kind"] not in _DOC_KINDS):
            owners = [w for part in path[-2].split(" for ")
                      for w in re.findall(r"[A-Za-z_]\w*", part)[:1]]
        importing, languages = self._files_for(name)
        owner_importing = {rel for w in owners for rel in self._files_for(w)[0]}
        family = _FAMILIES.get(language, language)

        def tier(rel):
            lang = languages.get(rel)
            if lang == language:
                return 0
            if _FAMILIES.get(lang, lang) == family:
                return 1
            return 2

        # PowerShell names are case-insensitive; other files match exactly.
        nocase = language == "powershell"
        exact = _CallPatterns(name, owners)
        folded = _CallPatterns(name, owners, re.I) if nocase else exact
        defs = self._definitions(name, nocase)
        own_path = ".".join(path).lower() if nocase else ".".join(path)
        scope = own_path.rpartition(".")[0]
        # Importing the name or the target's module, or sharing the
        # target's file, beats a same-named local (a nested def, another
        # class's method, a script's own `run`).
        first = (set(importing) | {target["file"]}
                 | self._module_importers(target["file"], family))
        # Scan in the order of the best key a file could reach, so a
        # budget cut drops the least likely files.
        known = owner_importing | {target["file"]} if owners else None
        order = sorted(languages, key=lambda rel: (
            languages[rel] in _DOC_LANGUAGES, tier(rel) == 2,
            known is not None and rel not in known, tier(rel),
            rel not in first, rel))
        # Only the best `limit` lines are kept, sorted. Once the list is
        # full, a file that can't beat its last line is not redacted,
        # and past the budget the scan stops.
        found: list[tuple] = []
        files_read = bytes_read = 0
        truncated = False
        for rel in order:
            if len(found) >= limit and (files_read >= CALLER_FILE_BUDGET or
                                        bytes_read >= CALLER_BYTE_BUDGET):
                truncated = True
                break
            data = self.indexer.read_checked(rel)
            if data is None:
                continue
            files_read += 1
            bytes_read += len(data)
            text = data.decode("utf-8", errors="replace")
            lang = languages.get(rel)
            pats = folded if lang == "powershell" else exact
            word = pats.word
            if not word.search(text):
                continue
            evidence = not owners or rel == target["file"] or (
                rel in owner_importing
                or any(p.search(text) for p in pats.owners))
            is_doc = lang in _DOC_LANGUAGES
            near = rel in first
            bare = lang in _BARE_SHELL
            form = (pats.command if bare else pats.ps_form
                    if lang == "powershell" else pats.forms[lang == "kotlin"])

            def rank(quoted, no_form, n, rel=rel, is_doc=is_doc,
                     evidence=evidence, near=near):
                # Type evidence lifts a file within the target's language
                # family, not across families.
                t = tier(rel)
                return (is_doc, t == 2, not evidence, quoted, t, not near,
                        no_form, rel, n)

            if len(found) >= limit:
                if bare:
                    some_form = pats.command.search(text) is not None
                else:
                    some_form = _hint_hit(pats.hint, text) or (
                        lang == "powershell"
                        and bool(pats.ps_command.search(text)))
                if rank(False, not some_form, 0) > found[-1][0]:
                    continue
            hits = _hit_lines(word, text)
            # Matching the redacted text means a caller list can't
            # confirm a masked value; redaction keeps every newline.
            lines = redact(text, mode_for(lang, rel)).split("\n")
            # Definitions of the name in the target's own scope (twins,
            # overloads), and of the target's own path in its family (a
            # C++ out-of-line `Widget::Widget`), are dropped; one elsewhere is kept only when it
            # calls the name after its own, like a delegate
            # `void flush() { store.flush(); }`.
            same_scope, other_defs = set(), set()
            for start, at, start_line, spath in defs.get(rel, ()):
                n = start_line + data.count(b"\n", start, at)
                if nocase:
                    spath = spath.lower()
                if (rel == target["file"] and spath.rpartition(".")[0] == scope
                        or spath == own_path and tier(rel) < 2):
                    same_scope.add(n)
                else:
                    other_defs.add(n)
            comment = _COMMENT.get(lang)
            help_lines = (_block_lines(_PS_HELP, text)
                          if lang == "powershell" else ())
            for n in hits:
                line = lines[n - 1].rstrip("\r")
                if not word.search(line) or n in same_scope:
                    continue
                if (rel == target["file"]
                        and target["start_line"] <= n <= target["end_line"]):
                    continue
                if comment is _SLASH_COMMENT:
                    code = _BLOCK_COMMENT.sub(" ", line)
                    if comment.match(code) or not word.search(code):
                        continue
                elif comment is not None and comment.match(line):
                    continue
                head = (word.search(line) if n in other_defs else
                        None if is_doc else pats.defs[bare].search(line))
                if head is not None and not form.search(line, head.end()):
                    continue
                if bare:
                    quoted = _bare_hit(name, line)
                    if quoted is None:
                        continue
                elif lang == "powershell":
                    # Strings and help text rank below code.
                    quoted = (any(a <= n <= b for a, b in help_lines)
                              or not word.search(_SHELL_QUOTED.sub(" ", line)))
                else:
                    quoted = False
                key = rank(quoted, form.search(line) is None, n)
                if len(found) < limit or key < found[-1][0]:
                    bisect.insort(found, (key, line), key=lambda item: item[0])
                    del found[limit:]
        out: list[dict] = []
        states: dict[str, list | None] = {}
        for key, line in found:
            rel, n = key[-2], key[-1]
            if rel not in states:
                # Spans come from the index; refresh a changed file
                # first so `in` names the symbol around the line now.
                state = self._refresh_if_changed(rel)
                states[rel] = (None if state == "gone" else
                               [] if state == "too_big" else self._spans(rel))
            spans = states[rel]
            if spans is None:
                continue
            ref = {"file": rel, "line": n, "snippet": line.strip()[:200]}
            inner = self._innermost(spans, n)
            if inner is not None:
                ref["in"] = inner
            out.append(ref)
            if len(out) >= limit:
                break
        return out, truncated

    def _module_importers(self, target: str, family: str | None) -> set:
        """Files of the family that import the target's file or module."""
        stem = posixpath.basename(posixpath.splitext(target)[0])
        if stem in ("__init__", "mod", "index"):
            stem = posixpath.basename(posixpath.dirname(target))
        if not stem:
            return set()
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT f.path, f.language, i.module, i.symbol "
                "FROM imports i JOIN files f ON i.file_id = f.id "
                "WHERE i.module LIKE ? ESCAPE '\\' "
                "OR i.symbol = ? COLLATE NOCASE",
                (f"%{_like_escape(stem)}%", stem)).fetchall()
        finally:
            conn.close()
        return {rel for rel, lang, module, symbol in rows
                if rel != target and _FAMILIES.get(lang, lang) == family
                and _imports_file(target, rel, lang, module, symbol)}

    def _definitions(self, name: str, nocase: bool = False) -> dict[str, list]:
        """(start_byte, def_byte, start_line, path) of symbols named
        name, by file."""
        conn = self._conn()
        try:
            out: dict[str, list] = {}
            for rel, start, at, line, spath in conn.execute(
                    "SELECT f.path, s.start_byte, s.def_byte, s.start_line, "
                    "s.path "
                    "FROM symbols s JOIN files f ON s.file_id = f.id "
                    "WHERE s.name = ?" + (" COLLATE NOCASE" if nocase else ""),
                    (name,)):
                out.setdefault(rel, []).append((start, at, line, spath))
            return out
        finally:
            conn.close()

    def _spans(self, rel: str) -> list[tuple[int, int, str]]:
        conn = self._conn()
        try:
            return [(r[0], r[1], make_id(rel, r[2], r[3])) for r in conn.execute(
                "SELECT s.start_line, s.end_line, s.path, s.ordinal "
                "FROM symbols s JOIN files f ON s.file_id = f.id "
                "WHERE f.path = ?", (rel,))]
        finally:
            conn.close()

    @staticmethod
    def _innermost(spans, line: int) -> str | None:
        best = None
        for start, end, sid in spans:
            if start <= line <= end and (
                    best is None or end - start < best[1] - best[0]):
                best = (start, end, sid)
        return best[2] if best else None

    @staticmethod
    def _build_tree(files: list[str], max_depth: int,
                    max_files: int) -> tuple[dict, int]:
        """Directory tree of files, and how many names it lists.

        Past max_files, files are counted in `more` of the deepest
        directory already listed, so a large repo gives a bounded
        response.
        """
        root: dict = {"files": [], "subdirs": {}}
        listed = 0
        for path in files:
            parts = path.split("/")
            if len(parts) > max_depth:
                parts = parts[: max_depth - 1] + ["/".join(parts[max_depth - 1:])]
            room = listed < max_files
            cursor = root
            for p in parts[:-1]:
                if not room and p not in cursor["subdirs"]:
                    break
                cursor = cursor["subdirs"].setdefault(
                    p, {"files": [], "subdirs": {}}
                )
            if room:
                cursor["files"].append(parts[-1])
                listed += 1
            else:
                cursor["more"] = cursor.get("more", 0) + 1
        return root, listed
