"""Details for TypeScript, TSX, JavaScript, Kotlin, Lua, GDScript, QML and PowerShell.

Golden symbol lists and the slice invariants live in test_langs.py.
"""
import shutil
from pathlib import Path

import pytest

from codemunch.indexer import Indexer
from codemunch.langs import detect, extract_file
from codemunch.query import Query

LANGS = Path(__file__).parent / "fixtures" / "langs"


def _load(name):
    path = LANGS / name
    data = path.read_bytes()
    out = extract_file(detect(path.name, data[:256]), data, path.name)
    syms = {s["path"] + (f"#{s['ordinal']}" if s["ordinal"] > 1 else ""): s
            for s in out["symbols"]}
    imports = [(i["module"], i.get("symbol"), i.get("alias"))
               for i in out["imports"]]
    return data, syms, imports


def _slice(data, sym):
    return data[sym["start_byte"]:sym["end_byte"]].decode()


@pytest.mark.parametrize("name, lang", [
    ("a.ts", "typescript"), ("a.mts", "typescript"), ("a.cts", "typescript"),
    ("a.tsx", "tsx"), ("a.js", "javascript"), ("a.mjs", "javascript"),
    ("a.cjs", "javascript"), ("a.jsx", "javascript"), ("a.kt", "kotlin"),
    ("a.kts", "kotlin"), ("a.lua", "lua"), ("a.gd", "gdscript"),
    ("a.qml", "qml"), ("a.ps1", "powershell"), ("a.psm1", "powershell"),
])
def test_extensions(name, lang):
    assert detect(name).name == lang


@pytest.mark.parametrize("head, lang", [
    (b"#!/usr/bin/env node\n", "javascript"),
    (b"#!/usr/bin/lua5.4\n", "lua"),
    (b"#!/usr/bin/env pwsh\n", "powershell"),
])
def test_shebangs(head, lang):
    assert detect("tool", head).name == lang


def test_typescript_details():
    data, syms, imports = _load("typescript/shapes.ts")
    assert syms["MAX_SIDE"]["docstring"] == "Largest side any shape may have."
    assert _slice(data, syms["MAX_SIDE"]).startswith("/** Largest")
    assert "export const MAX_SIDE" in _slice(data, syms["MAX_SIDE"])
    assert "counter" not in syms
    assert syms["perimeter"]["signature"] == (
        "const perimeter = (sides: number[]): number =>")
    assert syms["Base"]["start_line"] == 34  # the decorator line
    assert syms["Circle"]["signature"] == "class Circle extends Base"
    assert syms["Circle.grow"]["kind"] == "method"
    assert syms["Base.label"]["docstring"] == "Text shown in tooltips."
    assert _slice(data, syms["Circle.describe"]).startswith("@Logged()")
    assert syms["Internal.seed"]["kind"] == "constant"
    ns = syms["Geometry.Units"]
    assert ns["kind"] == "namespace" and ns["name"] == "Units"
    assert syms["Geometry.Units.toPx"]["parent"] == list(syms).index("Geometry.Units")
    assert syms["parse#3"]["signature"].startswith("function parse(text: string, strict?")
    assert "first" not in syms and "second" not in syms
    assert imports == [
        ("./vec", "Vec", None),
        ("./vec", "scale", "scaleVec"),
        ("./colors", "*", "colors"),
        ("canvas-lib", "default", "Canvas"),
        ("./polyfill", None, None),
        ("fs", None, "fs"),
    ]


def test_tsx_and_javascript_details():
    _, syms, imports = _load("tsx/Panel.tsx")
    assert syms["Panel"]["docstring"] == "Collapsible panel."
    assert syms["Badge"]["kind"] == "function"
    assert ("react", "useState", None) in imports
    _, syms, imports = _load("javascript/queue.mjs")
    assert syms["Queue.create"]["kind"] == "method"
    assert syms["Queue.#drain"]["name"] == "#drain"
    assert syms["later"]["signature"] == "const later = async (fn) =>"
    assert imports == [("node:events", "EventEmitter", None),
                       ("node:path", None, "path")]


def test_kotlin_details():
    data, syms, imports = _load("kotlin/Aviary.kt")
    cage = syms["Cage"]
    assert cage["qualified"] == "org.sample.aviary.Cage"
    # The grammar files this KDoc under the last import.
    assert cage["docstring"] == "A cage with a fixed number of perches."
    assert _slice(data, cage).startswith("/** A cage")
    assert syms["Cage.add#2"]["qualified"] == "org.sample.aviary.Cage.add"
    assert syms["Cage.constructor"]["signature"] == (
        "constructor(name: String) : this(4)")
    assert syms["Cage.Companion.DEFAULT_PERCHES"]["kind"] == "constant"
    assert syms["Enclosure.Factory"]["kind"] == "object"
    assert syms["Cleanable"]["kind"] == "interface"
    assert syms["Song"]["kind"] == "enum"
    assert syms["greet"]["signature"] == "fun Bird.greet(): String"
    assert "Cage.count" not in syms
    assert imports == [("kotlin.math", "max", None),
                       ("org.sample.util", "*", None),
                       ("org.sample.log", "Logger", "Log")]


def test_lua_details():
    data, syms, imports = _load("lua/inventory.lua")
    assert syms["Inventory.new"]["kind"] == "function"
    assert syms["Inventory.new"]["name"] == "new"
    assert syms["Inventory.new"]["docstring"] == (
        "Creates an empty inventory.\nSlots start at zero.")
    assert syms["Inventory.add"]["kind"] == "method"
    assert syms["Inventory.weight"]["docstring"] == "Total weight of all items."
    assert _slice(data, syms["clamp"]).startswith("local function clamp")
    assert _slice(data, syms["log"]).startswith("local log = function")
    assert _slice(data, syms["DEFAULT_WEIGHT"]).startswith("local DEFAULT_WEIGHT")
    assert "Inventory" not in syms and "json" not in syms
    assert imports == [("dkjson", None, None), ("inventory.util", None, None)]


def test_lua_module_table():
    _, syms, _ = _load("lua/mathx.lua")
    assert list(syms) == ["M.round", "M.lerp"]
    assert syms["M.round"]["docstring"] == "Rounds to the nearest integer."


def test_lua_skips_odd_assignment_targets():
    src = b'require("a.b").f = function() end\nlocal T = {}\n'
    out = extract_file(detect("x.lua"), src, "x.lua")
    assert out["symbols"] == []


def test_kotlin_doc_after_package_line():
    src = b"package a.b\n\n/** Doc. */\nclass C\n"
    out = extract_file(detect("C.kt"), src, "C.kt")
    sym = out["symbols"][0]
    assert sym["docstring"] == "Doc."
    assert sym["start_line"] == 3


def test_javascript_private_member_ids(tmp_path):
    root = tmp_path / "repo"
    shutil.copytree(LANGS / "javascript", root)
    (root / ".git").mkdir()
    Indexer(root).reindex()
    q = Query(root)
    by_id = q.get_symbol_source("queue.mjs::Queue.#drain")
    assert by_id["id"] == "queue.mjs::Queue.#drain"
    assert q.get_symbol_source("Queue.#drain")["id"] == by_id["id"]
    assert q.get_symbol_source("#drain")["id"] == by_id["id"]


def test_gdscript_details():
    data, syms, imports = _load("gdscript/hero.gd")
    assert syms["Hero"]["signature"] == "class_name Hero"
    assert syms["defeated"]["docstring"] == "Emitted when health reaches zero."
    assert _slice(data, syms["sync_health"]).startswith('@rpc("any_peer")')
    assert syms["_physics_process"]["docstring"] == "Moves the hero one physics step."
    assert syms["Shield.Shard.glint"]["kind"] == "method"
    assert "health" not in syms
    assert imports == [("res://combat/projectile.gd", None, None),
                       ("res://actors/hero.tscn", None, None)]


def test_qml_details():
    _, syms, imports = _load("qml/PlayerCard.qml")
    card = syms["card"]
    assert card["docstring"] == "Card that shows one player's score."
    # The Column has no id: its child joins `card`.
    assert syms["card.heading"]["parent"] == list(syms).index("card")
    assert syms["card.fade"]["kind"] == "object"
    assert syms["card.backdrop.tint"]["kind"] == "method"
    assert syms["card.addPoints"]["docstring"] == "Adds points and clamps at zero."
    assert syms["card.Badge"]["kind"] == "class"
    assert syms["card.Badge.caption"]["kind"] == "declaration"
    assert not any("Column" in p or "MouseArea" in p for p in syms)
    assert imports == [("QtQuick", None, None),
                       ("QtQuick.Controls", None, "Controls"),
                       ("widgets", None, "Widgets")]


def test_qml_root_without_id():
    src = b"Item {\n    function f() {}\n    Text { id: label }\n}\n"
    out = extract_file(detect("x.qml"), src, "x.qml")
    assert [(s["path"], s["parent"]) for s in out["symbols"]] == [
        ("f", None), ("label", None)]


def test_powershell_details():
    _, syms, imports = _load("powershell/Backup.psm1")
    assert syms["Invoke-Backup"]["docstring"] == (
        ".SYNOPSIS\nCopies a folder into a dated archive.")
    assert syms["Remove-OldBackup"]["docstring"] == (
        "Removes archives older than the limit.")
    assert syms["Remove-OldBackup"]["signature"].startswith("function global:")
    assert syms["Select-Large"]["signature"] == "filter Select-Large {"
    assert syms["Archive.Archive"]["kind"] == "constructor"
    assert syms["Archive.Open"]["signature"] == (
        "static [Archive] Open([string]$path) {")
    assert "Archive.Path" not in syms
    assert imports == [("System.Collections.Generic", None, None),
                       ("./Common.psm1", None, None),
                       ("Archive.Tools", None, None),
                       ("$PSScriptRoot/settings.ps1", None, None)]


def test_kotlin_one_line_class_keeps_its_method():
    out = extract_file(detect("A.kt"), b"class A { fun f() {} }\n", "A.kt")
    assert [s["path"] for s in out["symbols"]] == ["A", "A.f"]
    nested = b"class A { class B { fun f() {} } }\n"
    out = extract_file(detect("A.kt"), nested, "A.kt")
    assert [s["path"] for s in out["symbols"]] == []


@pytest.mark.parametrize("src,want", [
    (b"@A\n@B(1)\nclass C {\n    fun m() {}\n    const val X = 1\n}\n\n"
     b"@D\nclass E\n",
     [("class", "C", "@A @B(1) class C"), ("method", "C.m", "fun m()"),
      ("constant", "C.X", "const val X = 1"), ("class", "E", "@D class E")]),
    (b'@Entity\n@Table(name = "t")\nclass Row {\n    fun save() {}\n}\n\n'
     b"@Composable\nfun Screen() {}\n",
     [("class", "Row", '@Entity @Table(name = "t") class Row'),
      ("method", "Row.save", "fun save()"),
      ("function", "Screen", "@Composable fun Screen()")]),
    (b"@A\n@B\nobject O {\n    fun m() {}\n}\n\n@D\ninterface I\n",
     [("object", "O", "@A @B object O"), ("method", "O.m", "fun m()"),
      ("interface", "I", "@D interface I")]),
    (b"class Outer {\n    @A\n    @B\n    class C {\n        fun m() {}\n"
     b"    }\n\n    @D\n    class E\n}\n",
     [("class", "Outer", "class Outer"), ("class", "Outer.C", "@A @B class C"),
      ("method", "Outer.C.m", "fun m()"), ("class", "Outer.E", "@D class E")]),
    # A modifier, or type parameters, turn the header into a call whose
    # trailing lambda is the body.
    (b'@A\n@B("x")\nsealed class R<out T> {\n    class Ok : R<Nothing>()\n}\n\n'
     b"class N\n",
     [("class", "R", "sealed class R<out T>"), ("class", "R.Ok", "class Ok : R<Nothing>()"),
      ("class", "N", "class N")]),
    (b'@A\n@B("x")\nabstract class C {\n    abstract fun f()\n}\n\n@D\nclass E\n',
     [("class", "C", '@A @B("x") abstract class C'),
      ("method", "C.f", "abstract fun f()"), ("class", "E", "@D class E")]),
    (b'@A\n@B("x")\nprivate open class C {\n    fun f() {}\n}\n\n@D\nclass E\n',
     [("class", "C", '@A @B("x") private open class C'),
      ("method", "C.f", "fun f()"), ("class", "E", "@D class E")]),
    (b'@A\n@B("x")\nsealed interface I {\n    object Click : I\n}\n\n@D\nclass E\n',
     [("interface", "I", '@A @B("x") sealed interface I'),
      ("object", "I.Click", "object Click : I"), ("class", "E", "@D class E")]),
    (b'@A\n@B("x")\ninternal object O {\n    fun f() {}\n}\n\n@D\nclass E\n',
     [("object", "O", '@A @B("x") internal object O'),
      ("method", "O.f", "fun f()"), ("class", "E", "@D class E")]),
])
def test_kotlin_stacked_annotations_keep_the_class(src, want):
    # The grammar reads `@A @B class C {}` before another annotated
    # declaration as a prefix expression around `class C { ... }`.
    out = extract_file(detect("K.kt"), src, "K.kt")
    assert [(s["kind"], s["path"], s["signature"])
            for s in out["symbols"]] == want


def test_annotated_bodiless_class_signature_names_the_class():
    src = b"@Serializable\ndata class Dto(val a: Int)\n"
    out = extract_file(detect("D.kt"), src, "D.kt")
    assert out["symbols"][0]["signature"] == "@Serializable data class Dto(val a: Int)"
