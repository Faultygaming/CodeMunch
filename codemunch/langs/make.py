"""Make: rule targets, and top-level variables as constants.

Each target of a rule is a symbol with the rule's range. Special
targets such as `.PHONY` are skipped. `include` and `-include` lines
are imports.

The grammar reads an unindented `ifeq ... endif` block after a recipe
as part of that recipe. Its variables, rules and includes are moved
to the top level here, and the rule ends at its last recipe line.
"""
from __future__ import annotations

from codemunch import engine
from codemunch.engine import Language, Rule, Spec, text_of


def _targets(node) -> list[str]:
    targets = next((c for c in node.named_children if c.type == "targets"),
                   None)
    if targets is None:
        return []
    names = [" ".join(text_of(c).split()) for c in targets.named_children]
    return [n for n in names if n and not n.startswith(".")]


def _target(node, source):
    names = _targets(node)
    return names[0] if names else None


def _recipe(node):
    return next((c for c in node.named_children if c.type == "recipe"), None)


def _swallowed(node):
    """Recipe holding a conditional block, so the walker reaches it."""
    recipe = _recipe(node)
    if recipe is not None and any(c.type == "conditional"
                                  for c in recipe.named_children):
        return recipe
    return None


def _include(node, source) -> list:
    files = node.child_by_field_name("filenames")
    if files is None:
        return []
    return [{"module": text_of(w), "symbol": None, "alias": None,
             "line": node.start_point.row + 1}
            for w in files.named_children if w.type == "word"]


SPEC = Spec(
    symbols={
        "rule": Rule(kind="function", name=_target, body=_swallowed,
                     container=True),
        "variable_assignment": Rule(kind="constant", body=None),
        "define_directive": Rule(kind="constant", body=None),
    },
    transparent={"conditional": None, "else_directive": None},
    wrappers=frozenset({"export_directive", "override_directive"}),
    comments=frozenset({"comment"}),
    doc_prefixes=("#",),
    imports={"include_directive": _include},
)

def _rule_info(root) -> dict:
    """Rule start byte -> (extra target names, end of its own lines)."""
    info = {}
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "rule":
            end = node.end_byte
            recipe = _swallowed(node)
            if recipe is not None:
                cond = next(c for c in recipe.named_children
                            if c.type == "conditional")
                end = cond.start_byte
            info[node.start_byte] = (_targets(node)[1:], end)
        stack.extend(c for c in node.named_children
                     if c.type in ("rule", "conditional", "else_directive",
                                   "recipe"))
    return info


def _extract(source: bytes, rel_path: str) -> dict:
    tree = engine.parse("make", source)
    out = engine.extract("make", SPEC, source, rel_path, tree)
    info = _rule_info(tree.root_node)
    lines = engine.LineIndex(source)
    symbols: list[dict] = []
    for sym in out["symbols"]:
        parent = sym["parent"]
        if parent is not None:
            # Hoisted from a swallowed block; rules have no members.
            sym["path"] = sym["name"]
            sym["parent"] = None
        extra, end = info.get(sym["def_byte"], ((), sym["end_byte"]))
        # Make nodes end after trailing blank lines; drop them.
        end = sym["def_byte"] + len(source[sym["def_byte"]:end].rstrip())
        sym["end_byte"] = end
        sym["end_line"] = lines.line_of(end)
        symbols.append(sym)
        for name in extra:
            symbols.append(dict(sym, name=name, path=name))
    out["symbols"] = symbols
    return out


LANGUAGE = Language(
    name="make",
    extensions=(".mk", ".mak"),
    filenames=("Makefile", "makefile", "GNUmakefile"),
    grammar="make",
    extract=_extract,
)
