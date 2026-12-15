"""Path safety: allowlist enforcement and normalization."""
from __future__ import annotations
import fnmatch
import os
import stat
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


import pathspec

# Directories never walked, at any depth. A file with one of these
# names (a worktree's `.git` pointer) is skipped too.
ALWAYS_PRUNE = frozenset({
    ".git", ".hg", ".svn", ".codemunch", "node_modules", "__pycache__",
    ".venv", "venv", ".gradle", ".cxx",
})

# Secrets and compiled binaries. Ignore-file negations can't un-skip these.
# Matched against the lower-cased path on every OS: `.ENV` and `ID_RSA`
# are the same files on macOS and Windows, and Windows repos often carry
# `.PEM` and `.KEY`.
_BUILTIN_SKIP = [
    ".env*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "*.crt", "*.cer",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "id_ecdsa_sk",
    "id_ed25519_sk", "*_rsa", "*_dsa",
    "**/.aws/credentials", "**/.ssh/**", "secrets.yaml", "secrets.json",
    # Credential stores of common tools.
    ".netrc", "_netrc", "netrc.*", "*.netrc", ".npmrc", ".yarnrc.yml",
    ".pypirc", ".pgpass", "pgpass.conf",
    # Shell and REPL histories hold typed passwords (`mysql -p...`).
    ".*_history", ".*history", ".histfile", "fish_history",
    "consolehost_history.txt", ".lesshst", ".viminfo", "_viminfo",
    ".my.cnf", ".s3cfg", ".boto", ".git-credentials", ".htpasswd",
    "htpasswd", "auth.json",
    ".dockercfg", "**/.docker/config.json", "**/.kube/**", "kubeconfig",
    "*.kubeconfig", "**/.gnupg/**", "**/.cargo/credentials",
    "**/.cargo/credentials.toml", ".vault-token", ".terraformrc",
    "terraform.rc", "*.tfstate", "*.tfstate.*", "*.tfvars",
    # Credential and key files by name.
    "*credentials*.json", "*credentials*.yaml",
    "*credentials*.yml", "client_secret*.json", "service-account*.json",
    "secrets.toml", "secrets.yml", "secrets.ini", "secrets.env",
    "secrets.properties", "*.secret", "*.secrets",
    "*.keystore", "*.jks", "*.bks",
    "keystore.properties", "*.p8", "*.pk8", "*.pkcs12", "*.jceks", "*.ppk",
    "*.gpg", "*.pgp", "*.asc", "*.age", "*.kdbx", "*.kdb", "*.psafe3",
    "*.keychain", "*.keychain-db", "*.ovpn",
    "wg*.conf", "**/wireguard/*.conf",
    "*.pyc", "*.pyo", "*.so", "*.dll", "*.exe", "*.dylib",
]

# History backups and XDG history paths, matched on the file name and
# its folder only: as gitignore patterns, `*_history` would also skip
# everything under a source folder like `order_history/`.
_HISTORY_NAMES = (".*history*", "*_history", "*_history~", "*_history.bak",
                  "fish_history*")
_HISTORY_PATHS = ("zsh/history", "bash/history")


def _is_history(low: str) -> bool:
    name = low.rsplit("/", 1)[-1]
    if any(fnmatch.fnmatchcase(name, p) for p in _HISTORY_NAMES):
        return True
    return any(low == p or low.endswith("/" + p) for p in _HISTORY_PATHS)

_SMALL_READ = 4096
IGNORE_FILE_MAX = 1024 * 1024


def _read_text(path: Path, limit: int | None = None) -> str | None:
    try:
        with open(path, "rb") as fh:
            data = fh.read() if limit is None else fh.read(limit)
    except OSError:
        return None
    return data.decode("utf-8", errors="replace").lstrip("\ufeff")


def _spec(lines) -> pathspec.PathSpec | None:
    spec = pathspec.GitIgnoreSpec.from_lines(lines)
    return spec if spec.patterns else None


def _spec_file(path: Path) -> pathspec.PathSpec | None:
    """Patterns from an ignore file. A symlinked ignore file is not
    read (git stopped following them in 2.32), and reads stop at
    IGNORE_FILE_MAX."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
    except OSError:
        return None
    text = _read_text(path, IGNORE_FILE_MAX)
    return _spec(text.splitlines()) if text else None


def _check(spec: pathspec.PathSpec, path: str) -> bool | None:
    """True: ignored, False: re-included by `!`, None: no pattern matched."""
    if hasattr(spec, "check_file"):
        return spec.check_file(path).include
    result = None
    for pattern in spec.patterns:
        if pattern.include is not None and pattern.match_file(path) is not None:
            result = pattern.include
    return result


def git_info_exclude(root: Path) -> Path | None:
    """Path of info/exclude for the repo at root, or None.

    In a linked worktree `.git` is a file holding `gitdir: <path>`; that
    directory's `commondir` file points at the shared git dir.
    """
    dotgit = root / ".git"
    if dotgit.is_dir():
        gitdir = dotgit
    elif dotgit.is_file():
        text = _read_text(dotgit, _SMALL_READ) or ""
        first = text.splitlines()[0] if text else ""
        if not first.startswith("gitdir:"):
            return None
        target = Path(first[len("gitdir:"):].strip())
        gitdir = target if target.is_absolute() else root / target
    else:
        return None
    common = gitdir
    commondir = gitdir / "commondir"
    if commondir.is_file():
        rel = (_read_text(commondir, _SMALL_READ) or "").strip()
        if rel:
            common = Path(rel) if Path(rel).is_absolute() else gitdir / rel
    return common / "info" / "exclude"


class FileFilter:
    """Decide which files and directories the indexer skips.

    Order, first answer wins:
      1. ALWAYS_PRUNE directory names and the built-in secret list
      2. `extra_skip`, then the repo-root `.codemunchignore`
      3. `.gitignore` files, deepest directory first, each relative to
         its own directory
      4. `info/exclude` of the repo's git dir
    """

    def __init__(self, root: Path, extra_skip: list[str] | None = None):
        self._root = Path(root).resolve()
        self._builtin = pathspec.GitIgnoreSpec.from_lines(
            [p.lower() for p in _BUILTIN_SKIP])
        top = [_spec(extra_skip or []),
               _spec_file(self._root / ".codemunchignore")]
        self._top = [s for s in top if s is not None]
        exclude = git_info_exclude(self._root)
        self._bottom = _spec_file(exclude) if exclude is not None else None
        self._gitignores: dict[str, pathspec.PathSpec | None] = {}
        self._dirs: dict[str, bool] = {}

    def _gitignore(self, rel_dir: str) -> pathspec.PathSpec | None:
        if rel_dir not in self._gitignores:
            self._gitignores[rel_dir] = _spec_file(
                self._root / rel_dir / ".gitignore")
        return self._gitignores[rel_dir]

    def _ignored(self, rel: str, is_dir: bool) -> bool:
        probe = rel + "/" if is_dir else rel
        for spec in self._top:
            verdict = _check(spec, probe)
            if verdict is not None:
                return verdict
        parts = rel.split("/")
        for depth in range(len(parts) - 1, -1, -1):
            base = "/".join(parts[:depth])
            spec = self._gitignore(base)
            if spec is None:
                continue
            verdict = _check(spec, probe[len(base) + 1:] if base else probe)
            if verdict is not None:
                return verdict
        if self._bottom is not None:
            return bool(_check(self._bottom, probe))
        return False

    def skip_dir(self, rel_dir: str) -> bool:
        """rel_dir: forward-slash path from the root, no trailing slash."""
        cached = self._dirs.get(rel_dir)
        if cached is None:
            cached = self._dirs[rel_dir] = (
                rel_dir.rsplit("/", 1)[-1].lower() in ALWAYS_PRUNE
                or bool(self._builtin.match_file(rel_dir.lower() + "/"))
                or self._ignored(rel_dir, is_dir=True))
        return cached

    def skip_file(self, rel: str) -> bool:
        low = rel.lower()
        if low.rsplit("/", 1)[-1] in ALWAYS_PRUNE:
            return True
        if self._builtin.match_file(low) or _is_history(low):
            return True
        return self._ignored(rel, is_dir=False)

    def is_skipped(self, path: Path) -> bool:
        """Check an absolute path, including every directory above it."""
        try:
            rel = Path(path).resolve().relative_to(self._root)
        except ValueError:
            return True  # outside root → not our problem, skip
        rel_posix = rel.as_posix()
        if rel_posix == ".":
            return False
        parts = rel_posix.split("/")
        for i in range(1, len(parts)):
            if self.skip_dir("/".join(parts[:i])):
                return True
        if Path(path).is_dir():
            return self.skip_dir(rel_posix)
        return self.skip_file(rel_posix)
