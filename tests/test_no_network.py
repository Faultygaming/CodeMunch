"""Source-level guarantee: codemunch package contains no network/subprocess code.

An AST check, not a grep. Imports are read from the syntax tree, so
`from socket import x`, `import os, subprocess` and `import http.client`
count as well. `os` is tracked under any alias, and asyncio's process
and socket helpers are caught by attribute name, since the server
imports asyncio for its event loop.
"""
import ast
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent / "codemunch"
FORBIDDEN_MODULES = {
    "socket", "_socket", "ssl", "_ssl", "subprocess", "_posixsubprocess",
    "_winapi", "http", "urllib", "urllib3", "httpx", "requests", "aiohttp",
    "ftplib", "smtplib", "poplib", "imaplib", "telnetlib", "xmlrpc",
    "socketserver", "asyncio.subprocess", "asyncio.streams", "pty",
    "multiprocessing", "_multiprocessing", "concurrent.futures.process",
    "concurrent.futures.ProcessPoolExecutor", "webbrowser", "ctypes",
    "_ctypes", "cffi",
}
# os functions that start a process: system, popen, startfile, and the
# exec*, spawn*, fork* and posix_spawn* families.
OS_CALLS = {"system", "popen", "startfile"}
OS_PREFIXES = ("exec", "spawn", "fork", "posix_spawn")
# asyncio and loop methods that start a process or open a socket.
ASYNC_ATTRS = {
    "create_subprocess_exec", "create_subprocess_shell", "subprocess_exec",
    "subprocess_shell", "open_connection", "open_unix_connection",
    "start_server", "start_unix_server", "create_connection",
    "create_unix_connection", "create_server", "create_unix_server",
    "create_datagram_endpoint", "sock_connect", "ProcessPoolExecutor",
}


def _forbidden(name: str) -> bool:
    parts = name.split(".")
    return any(".".join(parts[:i]) in FORBIDDEN_MODULES
               for i in range(1, len(parts) + 1))


def _os_call(name: str) -> bool:
    return name in OS_CALLS or name.startswith(OS_PREFIXES)


def _package_relative(arg: ast.AST) -> bool:
    """f"{__name__}.{x}": a submodule of the importing package."""
    return (isinstance(arg, ast.JoinedStr) and arg.values
            and isinstance(arg.values[0], ast.FormattedValue)
            and isinstance(arg.values[0].value, ast.Name)
            and arg.values[0].value.id == "__name__")


def _offences(tree: ast.AST):
    os_names = {"os"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "os" and alias.asname:
                    os_names.add(alias.asname)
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
                        node.module == "os" and _os_call(alias.name)) or (
                        alias.name in ASYNC_ATTRS):
                    yield f"from {node.module} import {alias.name}"
        elif isinstance(node, ast.Attribute):
            if (isinstance(node.value, ast.Name) and node.value.id in os_names
                    and _os_call(node.attr)):
                yield f"os.{node.attr}"
            elif node.attr in ASYNC_ATTRS:
                yield f".{node.attr}"
            elif node.attr == "__import__":
                yield ".__import__"
        elif isinstance(node, ast.Call):
            func, args = node.func, node.args
            if isinstance(func, ast.Name) and func.id == "__import__":
                yield "__import__()"
            elif (isinstance(func, ast.Name) and func.id == "getattr"
                  and len(args) >= 2 and isinstance(args[0], ast.Name)
                  and args[0].id in os_names):
                const = isinstance(args[1], ast.Constant) and isinstance(
                    args[1].value, str)
                if not const or _os_call(args[1].value):
                    yield "getattr(os, ...)"
            elif (isinstance(func, ast.Attribute)
                  and func.attr == "import_module" and args):
                arg = args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    if _forbidden(arg.value):
                        yield f"import_module({arg.value!r})"
                elif not _package_relative(arg):
                    yield "import_module(<expr>)"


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
           "importlib.import_module('socket')\n"
           "importlib.import_module(f'{__name__}.{name}')\n"
           "getattr(os, 'O_NOFOLLOW', 0)\n")
    found = list(_offences(ast.parse(src)))
    assert sorted(found) == sorted(["from subprocess import", "from subprocess import run",
                     "import socket", "import http.client",
                     "from urllib.request import",
                     "from urllib.request import urlopen", "os.system",
                     "from os import system", "from os import popen",
                     "import_module('socket')"])


def test_checker_sees_process_and_socket_apis():
    cases = [
        "import asyncio\nasyncio.create_subprocess_exec('x')\n",
        "import asyncio\nasyncio.open_connection('h', 1)\n",
        "async def f(loop):\n    await loop.create_connection(p, 'h', 1)\n",
        "from concurrent.futures import ProcessPoolExecutor\n",
        "import concurrent.futures\nconcurrent.futures.ProcessPoolExecutor()\n",
        "import os\nos.spawnvp(os.P_WAIT, 'x', ['x'])\n",
        "import os\nos.execle('/bin/x', 'x', {})\n",
        "import os\nos.forkpty()\n",
        "from os import posix_spawnp\n",
        "import os as o\no.system('x')\n",
        "import os\ngetattr(os, 'system')('x')\n",
        "import os\ngetattr(os, name)('x')\n",
        "import ctypes\n",
        "import _socket\n",
        "import _posixsubprocess\n",
        "import multiprocessing.pool\n",
        "import importlib\nimportlib.import_module('sub' + 'process')\n",
        "import builtins\nbuiltins.__import__('socket')\n",
    ]
    missed = [src for src in cases if not list(_offences(ast.parse(src)))]
    assert not missed
