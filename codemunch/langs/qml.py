"""QML (qmljs grammar).

An object with an `id:` is an `object` symbol named by that id. Objects
without an id add no symbol; their members join the nearest named
ancestor. Objects assigned to a property (`contentItem: Rectangle {}`)
or listed in an array count too. Inline components are classes.
Properties and signals are declarations, JavaScript functions are
methods. `import` lines are imports.
"""
from __future__ import annotations

from codemunch import engine
from codemunch.engine import Language, Rule, Spec, text_of

# Unnamed objects get this marker and are dropped after the walk.
_ANON = "\x00"


def _initializer(node):
    return node.child_by_field_name("initializer")


def _object_id(node, source):
    init = _initializer(node)
    if init is not None:
        for c in init.named_children:
            if c.type == "ui_binding" and text_of(c.child_by_field_name("name")) == "id":
                value = text_of(c.child_by_field_name("value")).strip().rstrip(";")
                if value:
                    return value
    return _ANON


def _import(node, source) -> list:
    src = node.child_by_field_name("source")
    module = text_of(src)
    if src is not None and src.type == "string":
        module = module[1:-1]
    alias = node.child_by_field_name("alias")
    return [{"module": module, "symbol": None, "alias": text_of(alias) or None,
             "line": node.start_point.row + 1}]


_OBJECT = Rule(kind="object", name=_object_id, body=_initializer, container=True)

SPEC = Spec(
    symbols={
        "ui_object_definition": _OBJECT,
        "ui_object_definition_binding": _OBJECT,
        "ui_inline_component": Rule(kind="class", body=lambda n: n,
                                    container=True),
        "function_declaration": Rule(kind="function"),
        "ui_property": Rule(kind="declaration", body=None),
        "ui_signal": Rule(kind="declaration", body=None),
        "enum_declaration": Rule(kind="enum"),
    },
    transparent={"ui_binding": None, "ui_object_array": None},
    comments=frozenset({"comment"}),
    doc_prefixes=("//", "/*"),
    imports={"ui_import": _import},
)


def _drop_anonymous(symbols: list) -> list:
    """Remove unnamed objects and hang their members on the next named ancestor."""
    out: list[dict] = []
    owner: dict[int, int | None] = {}
    for i, sym in enumerate(symbols):
        parent = sym["parent"]
        new_parent = owner[parent] if parent is not None else None
        if sym["name"] == _ANON:
            owner[i] = new_parent
            continue
        sym["parent"] = new_parent
        prefix = out[new_parent]["path"] + "." if new_parent is not None else ""
        sym["path"] = prefix + sym["name"]
        owner[i] = len(out)
        out.append(sym)
    return out


def extract(source: bytes, rel_path: str) -> dict:
    out = engine.extract("qmljs", SPEC, source, rel_path)
    out["symbols"] = _drop_anonymous(out["symbols"])
    return out


LANGUAGE = Language(name="qml", extensions=(".qml",), grammar="qmljs",
                    extract=extract)
