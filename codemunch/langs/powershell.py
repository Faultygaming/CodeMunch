"""PowerShell.

Functions and filters (scope prefixes such as `global:` dropped),
classes with their methods and constructors, and enums. Properties are
not symbols. `Import-Module X`, `using module X`, `using namespace X`
and dot-sourcing (`. ./lib.ps1`) are imports. `#` lines or a `<# #>`
block directly above a definition are its docstring.
"""
from __future__ import annotations

from codemunch import engine
from codemunch.engine import Language, Rule, Spec, text_of

_ARG_SKIP = frozenset({"command_argument_sep", "command_parameter"})


def _child(node, *types):
    return next((c for c in node.named_children if c.type in types), None)


def _function_name(node, source):
    name = text_of(_child(node, "function_name"))
    return name.rsplit(":", 1)[-1] or None


def _simple_name(node, source):
    return text_of(_child(node, "simple_name")) or None


def _script_block(node):
    return _child(node, "script_block")


def _unquote(text: str) -> str:
    if len(text) >= 2 and text[0] in "\"'" and text[-1] == text[0]:
        return text[1:-1]
    return text


def _command_import(node) -> dict | None:
    line = node.start_point.row + 1
    name = node.child_by_field_name("command_name")
    if _child(node, "command_invokation_operator") is not None:
        op = _child(node, "command_invokation_operator")
        if text_of(op) == "." and name is not None:
            return {"module": _unquote(text_of(name)), "symbol": None,
                    "alias": None, "line": line}
        return None
    cmd = text_of(name).lower()
    elements = node.child_by_field_name("command_elements")
    args = [text_of(c) for c in elements.named_children
            if c.type not in _ARG_SKIP] if elements is not None else []
    if cmd == "import-module" and args:
        return {"module": _unquote(args[0]), "symbol": None, "alias": None,
                "line": line}
    if cmd == "using" and len(args) >= 2 \
            and args[0].lower() in ("module", "namespace", "assembly"):
        return {"module": _unquote(args[1]), "symbol": None, "alias": None,
                "line": line}
    return None


def _imports(root) -> list:
    out = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "command":
            found = _command_import(node)
            if found:
                out.append(found)
        stack.extend(reversed(node.named_children))
    return out


SPEC = Spec(
    symbols={
        "function_statement": Rule(kind="function", name=_function_name,
                                   body=_script_block),
        "class_statement": Rule(kind="class", name=_simple_name,
                                body=lambda n: n, container=True),
        "class_method_definition": Rule(kind="method", name=_simple_name,
                                        body=_script_block),
        "enum_statement": Rule(kind="enum", name=_simple_name, body=None),
    },
    transparent={"statement_list": None},
    comments=frozenset({"comment"}),
    doc_prefixes=("<#", "#"),
)


def extract(source: bytes, rel_path: str) -> dict:
    tree = engine.parse("powershell", source)
    out = engine.extract("powershell", SPEC, source, rel_path, tree)
    out["imports"] = _imports(tree.root_node)
    for sym in out["symbols"]:
        doc = sym["docstring"]
        if doc and doc.endswith("#>"):
            sym["docstring"] = doc[:-2].strip() or None
    return out


LANGUAGE = Language(name="powershell", extensions=(".ps1", ".psm1"),
                    shebangs=("pwsh",), grammar="powershell", extract=extract)
