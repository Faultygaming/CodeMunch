"""Source-level guarantee: codemunch package contains no network/subprocess code.

Imports are read from the syntax tree, so `from socket import x`,
`import os, subprocess` and `import http.client` count as well.
"""
import ast
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent / "codemunch"
FORBIDDEN_MODULES = {
    "socket", "ssl", "subprocess", "http", "urllib", "urllib3", "httpx",
    "requests", "aiohttp", "ftplib", "smtplib", "poplib", "imaplib",
    "telnetlib", "xmlrpc", "socketserver", "asyncio.subprocess", "pty",
    "multiprocessing", "webbrowser",
}
FORBIDDEN_CALLS = {
    "system", "popen", "fork", "forkpty", "execv", "execve", "execl",
    "execlp", "execvp", "execvpe", "spawnv", "spawnl", "spawnve", "posix_spawn",
    "posix_spawnp", "startfile",
}


def _forbidden(name: str) -> bool:
    parts = name.split(".")
    return any(".".join(parts[:i]) in FORBIDDEN_MODULES
               for i in range(1, len(parts) + 1))


def _offences(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _forbidden(alias.name):
                    yield f"import {alias.name}"
        elif isinstance(node, ast.ImportFrom) and node.module:
            if _forbidden(node.module):
                yield f"from {node.module} import"
            for alias in node.names:
                if _forbidden(f"{node.module}.{alias.name}") or (
                        node.module == "os" and alias.name in FORBIDDEN_CALLS):
                    yield f"from {node.module} import {alias.name}"
        elif (isinstance(node, ast.Attribute)
              and isinstance(node.value, ast.Name) and node.value.id == "os"
              and node.attr in FORBIDDEN_CALLS):
            yield f"os.{node.attr}"
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id == "__import__"):
            yield "__import__()"
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr == "import_module" and node.args
              and isinstance(node.args[0], ast.Constant)
              and isinstance(node.args[0].value, str)
              and _forbidden(node.args[0].value)):
            yield f"import_module({node.args[0].value!r})"


def test_no_forbidden_imports():
    offenders = []
    for py in PKG.rglob("*.py"):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        offenders += [f"{py.relative_to(PKG)}: {o}" for o in _offences(tree)]
    assert not offenders, "Forbidden imports/calls in package:\n" + "\n".join(offenders)


def test_checker_sees_every_import_form():
    src = ("from subprocess import run\nimport os, socket\nimport http.client\n"
           "from urllib.request import urlopen\nos.system('x')\n"
           "from os import path\nimport json\nfrom os import system, popen\n"
           "importlib.import_module('socket')\nimportlib.import_module(name)\n")
    found = list(_offences(ast.parse(src)))
    assert sorted(found) == sorted(["from subprocess import", "from subprocess import run",
                     "import socket", "import http.client",
                     "from urllib.request import",
                     "from urllib.request import urlopen", "os.system",
                     "from os import system", "from os import popen",
                     "import_module('socket')"])
