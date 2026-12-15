"""Caller ranking in get_context_bundle.

Each case adds more decoys than the default five slots: string and type
mentions in an earlier path of the same language, comments, docs, and
other classes' methods of the same name. The real callers must still
come first.
"""
import pytest

from codemunch.indexer import Indexer
from codemunch.query import Query


def _repo(tmp_path, files):
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    (tmp_path / ".git").mkdir()
    Indexer(tmp_path).reindex()
    return Query(tmp_path)


def _top(q, symbol, n=5):
    bundle = q.get_context_bundle(symbol, max_callers=n)
    return [(c["file"], c["line"]) for c in bundle["callers"]]


def _lines(template, count=6):
    return "".join(template.format(i=i) + "\n" for i in range(count))


def _docs(name):
    return "# Notes\n\n" + _lines("Step {i}: call `%s()` again." % name)


def test_python_decorators(tmp_path):
    q = _repo(tmp_path, {
        "pkg/util.py": "def retry(fn):\n    return fn\n",
        "pkg/app.py": ("from pkg.util import retry\n\n"
                       "@retry\ndef a():\n    pass\n"),
        # Imports the module, not the name.
        "pkg/jobs.py": "from pkg import util\n\n\n@util.retry\ndef b():\n    pass\n",
        "a/labels.py": _lines('LABEL_{i} = "retry"'),
        "a/notes.py": _lines("# retry() is slow {i}"),
        "README.md": _docs("retry"),
    })
    top = _top(q, "pkg/util.py::retry")
    assert ("pkg/app.py", 3) in top and ("pkg/jobs.py", 4) in top


def test_tsx_component(tmp_path):
    q = _repo(tmp_path, {
        "web/api.tsx": "export function UserCard(props: any) {\n  return null;\n}\n",
        # The decoys share the importing file, so only the call form
        # lifts the JSX line.
        "web/app.tsx": ('import { UserCard } from "./api";\n'
                        + _lines('const k{i} = "UserCard";')
                        + "export function App() {\n"
                        '  return <div><UserCard id="1" /></div>;\n}\n'),
        "README.md": _docs("UserCard"),
    })
    assert ("web/app.tsx", 9) in _top(q, "web/api.tsx::UserCard")


def test_function_values_and_nested_defs(tmp_path):
    q = _repo(tmp_path, {
        "pkg/util.py": "def worker():\n    pass\n",
        "pkg/app.py": ("import threading\nfrom pkg.util import worker\n\n"
                       "def main():\n"
                       "    t = threading.Thread(target=worker)\n"
                       "    jobs = list(map(worker, []))\n"),
        # A nested def of the same name is not indexed; its def line is
        # not a caller, and its local calls rank below the importer.
        "pkg/other.py": ("def run():\n    def worker():\n        return 1\n"
                         "    return worker()\n"),
        "a/notes.py": _lines("# worker() runs here {i}"),
        "a/labels.py": _lines('LABEL_{i} = "worker"'),
        "a/run.js": _lines("worker({i});"),
        "README.md": _docs("worker"),
    })
    top = _top(q, "pkg/util.py::worker")
    assert top[:3] == [("pkg/app.py", 2), ("pkg/app.py", 5), ("pkg/app.py", 6)]
    every = _top(q, "pkg/util.py::worker", 50)
    assert ("pkg/other.py", 2) not in every
    assert not any(f == "a/notes.py" for f, _ in every)


def test_method_references_and_same_named_methods(tmp_path):
    files = {
        "src/com/acme/store/Store.java": (
            "package com.acme.store;\n\npublic class Store {\n"
            "    public void flush() { }\n}\n"),
        "src/com/acme/store/Cache.java": (
            "package com.acme.store;\n\npublic class Cache {\n"
            "    private final Store store = new Store();\n"
            "    void a() { store.flush(); }\n"
            "    Runnable b() { return Store::flush; }\n}\n"),
        "app/Sync.kt": ("import com.acme.store.Store\n\n"
                        "fun syncAll(s: Store) {\n    s.flush()\n}\n"),
        "README.md": _docs("flush"),
    }
    # Eight classes with their own flush(), each calling it bare.
    for i in range(1, 9):
        files[f"src/com/acme/buf{i}/Buf{i}.java"] = (
            f"package com.acme.buf{i};\n\npublic class Buf{i} {{\n"
            "    public void flush() { }\n"
            "    void close() { flush(); }\n}\n")
    q = _repo(tmp_path, files)
    top = _top(q, "src/com/acme/store/Store.java::Store.flush")
    assert top[:3] == [("src/com/acme/store/Cache.java", 5),
                       ("src/com/acme/store/Cache.java", 6),
                       ("app/Sync.kt", 4)]


def test_cpp_method_reference_and_make_unique(tmp_path):
    q = _repo(tmp_path, {
        "src/widget.hpp": ("class Widget {\npublic:\n    Widget(int n);\n"
                           "    void draw() const;\n};\n"),
        "src/main.cpp": ('#include "widget.hpp"\n#include <memory>\n'
                         "int main() {\n"
                         "    auto p = std::make_unique<Widget>(4);\n"
                         "    auto f = &Widget::draw;\n"
                         "    return 0;\n}\n"),
        "a/names.cpp": _lines('const char *k{i} = "Widget draw";'),
        "a/shapes.cpp": _lines("struct S{i} {{ void draw(); }};"),
        "README.md": _docs("draw"),
    })
    assert ("src/main.cpp", 4) in _top(q, "src/widget.hpp::Widget.Widget")
    assert ("src/main.cpp", 5) in _top(q, "src/widget.hpp::Widget.draw")


def test_header_declaration_and_rust_impl_use_their_type(tmp_path):
    files = {
        "src/widget.hpp": "class Widget {\npublic:\n    void draw() const;\n};\n",
        "src/main.cpp": ('#include "widget.hpp"\n'
                         "void show(Widget &w) {\n    w.draw();\n}\n"),
        "src/store.rs": ("pub struct Store;\npub trait Flush { fn flush(&self); }\n"
                         "impl Flush for Store {\n    fn flush(&self) {}\n}\n"),
        "src/use_store.rs": ("use crate::store::{Flush, Store};\n"
                             "fn go(s: &Store) {\n    s.flush();\n}\n"),
    }
    for i in range(6):
        files[f"src/a{i}.cpp"] = f"struct A{i} {{ void draw(); }};\nvoid A{i}::draw() {{}}\nvoid f{i}(A{i} a) {{ a.draw(); }}\n"
        files[f"src/a{i}.rs"] = f"struct A{i};\nimpl A{i} {{\n    fn flush(&self) {{}}\n}}\nfn g{i}(a: A{i}) {{ a.flush(); }}\n"
    q = _repo(tmp_path, files)
    assert _top(q, "src/widget.hpp::Widget.draw")[0] == ("src/main.cpp", 3)
    assert _top(q, "src/store.rs::Flush for Store.flush")[0] == (
        "src/use_store.rs", 3)


def test_rust_turbofish(tmp_path):
    q = _repo(tmp_path, {
        "src/parser.rs": "pub fn decode<T: Default>(s: &str) -> T {\n    T::default()\n}\n",
        "src/main.rs": ("mod parser;\n\nfn main() {\n"
                        '    let c = parser::decode::<u32>("1");\n}\n'),
        "a/names.rs": _lines('pub const K{i}: &str = "decode";'),
        "README.md": _docs("decode"),
    })
    assert ("src/main.rs", 4) in _top(q, "src/parser.rs::decode")


def test_kotlin_trailing_lambda(tmp_path):
    q = _repo(tmp_path, {
        "app/Retry.kt": "fun retryOnce(block: () -> Unit) { block() }\n",
        "app/Use.kt": 'fun use() {\n    retryOnce { println("x") }\n}\n',
        "a/Names.kt": _lines('val n{i} = "retryOnce"'),
        "README.md": _docs("retryOnce"),
    })
    assert ("app/Use.kt", 2) in _top(q, "app/Retry.kt::retryOnce")


def test_shell_callers_skip_comments_strings_and_paths(tmp_path):
    q = _repo(tmp_path, {
        "lib.sh": ('deploy() {\n    echo "deploying $1"\n}\n'
                   "cleanup() {\n    rm -f x\n}\n"),
        "run.sh": ("# deploy everything\nsource ./lib.sh\ndeploy prod\n"
                   "if deploy staging; then echo ok; fi\n"
                   "DEPLOY_DIR=/srv/deploy\ncd deploy/ || exit 1\n"
                   'echo "deploy done"\nout="$(deploy dev)"\n'
                   "run --deploy x  # deploy later\n"
                   "trap 'cleanup' EXIT\nparallel deploy ::: a b\n"),
        "a/names.sh": _lines('echo "cleanup {i}"'),
    })
    # Comments, paths, flags and assignments are dropped; a quoted name
    # is kept below the plain calls.
    assert _top(q, "lib.sh::deploy", 20) == [
        ("run.sh", 3), ("run.sh", 4), ("run.sh", 8), ("run.sh", 11),
        ("run.sh", 7)]
    assert ("run.sh", 10) in _top(q, "lib.sh::cleanup")


def test_powershell_member_and_assignment_calls(tmp_path):
    q = _repo(tmp_path, {
        "lib.ps1": ("class Store {\n    [void] Flush() { }\n}\n"
                    "function Get-Thing {\n    return 1\n}\n"),
        "use.ps1": ". ./lib.ps1\n$s = [Store]::new()\n$s.Flush()\n$r=Get-Thing\n",
    })
    assert _top(q, "lib.ps1::Store.Flush") == [("use.ps1", 3)]
    assert _top(q, "lib.ps1::Get-Thing") == [("use.ps1", 4)]


@pytest.mark.parametrize("limit", [0, -5])
def test_max_callers_zero_returns_none(tmp_path, limit):
    q = _repo(tmp_path, {"a.py": "def f():\n    pass\n", "b.py": "f()\n"})
    assert q.get_context_bundle("a.py::f", max_callers=limit)["callers"] == []
    assert _top(q, "a.py::f") == [("b.py", 1)]


def test_scan_budget_cuts_after_the_list_is_full(tmp_path, monkeypatch):
    files = {"pkg/util.py": "def config():\n    return {}\n",
             # Last by path; importing the name puts it first in the scan.
             "zz/use.py": "from pkg.util import config\n\nc = config()\n"}
    for i in range(10):
        files[f"m/f{i}.py"] = _lines("def f{i}(config):\n    return config['k']")
    q = _repo(tmp_path, files)
    full = q.get_context_bundle("pkg/util.py::config", max_callers=3)
    assert "callers_truncated" not in full
    # Other tests re-import codemunch; patch the globals Query uses.
    module = Query._callers.__globals__
    monkeypatch.setitem(module, "CALLER_FILE_BUDGET", 4)
    cut = q.get_context_bundle("pkg/util.py::config", max_callers=3)
    assert cut["callers_truncated"] is True
    assert [(c["file"], c["line"]) for c in cut["callers"]][:2] == [
        ("zz/use.py", 3), ("zz/use.py", 1)]
    monkeypatch.setitem(module, "CALLER_FILE_BUDGET", 20_000)
    monkeypatch.setitem(module, "CALLER_BYTE_BUDGET", 1)
    assert q.get_context_bundle("pkg/util.py::config",
                                max_callers=3)["callers_truncated"] is True


def test_callers_skip_files_without_a_call_form(tmp_path):
    # Files with no call form can't beat a full list; a later file
    # with `::name` or `<Name` still can.
    files = {"src/widget.hpp": "struct Widget { void draw(); };\n",
             "src/zz.cpp": "auto f = &Widget :: draw;\n"}
    for i in range(8):
        files[f"src/a{i}.cpp"] = _lines("int draw_{i} = 0; // draw")
        files[f"src/b{i}.cpp"] = _lines("Widget w{i}; int draw = 1;")
    q = _repo(tmp_path, files)
    assert _top(q, "src/widget.hpp::Widget.draw")[0] == ("src/zz.cpp", 1)


def test_type_evidence_stays_within_the_language_family(tmp_path):
    files = {"app/store.py": "class Store:\n    def flush(self):\n        pass\n",
             # Duck-typed: never names Store.
             "app/zz/svc.py": ("class Svc:\n    def __init__(self, store):\n"
                               "        self.store = store\n\n"
                               "    def done(self):\n        self.store.flush()\n")}
    for i in range(6):
        files[f"web/s{i}.ts"] = (
            'import { Store } from "./store";\n'
            f"export function f{i}(store: Store) {{ store.flush(); }}\n")
    q = _repo(tmp_path, files)
    assert _top(q, "app/store.py::Store.flush")[0] == ("app/zz/svc.py", 6)


def test_quoted_shell_call_beats_other_languages(tmp_path):
    files = {"lib/clean.sh": '#!/bin/bash\ncleanup() {\n  rm -f "$TMPF"\n}\n',
             "zz/main.sh": "#!/bin/bash\n. lib/clean.sh\ntrap 'cleanup' EXIT\n"}
    for i in range(6):
        files[f"py/m{i}.py"] = f"class W{i}:\n    def stop(self):\n        self.cleanup()\n"
    q = _repo(tmp_path, files)
    assert _top(q, "lib/clean.sh::cleanup")[0] == ("zz/main.sh", 3)


@pytest.mark.parametrize("rel,lang,module,symbol,expected", [
    ("a.py", "python", "pkg", "util", True),
    ("a.py", "python", "pkg.util", None, True),
    ("a.py", "python", ".", "util", True),
    ("a.py", "python", ".util", "run", True),
    ("a.py", "python", "pkg.other", "run", False),
    ("src/a.rs", "rust", "crate", "util", True),
    ("src/a.rs", "rust", "crate::util", "run", True),
    ("web/a.ts", "typescript", "../pkg/util", "run", True),
    ("web/a.ts", "typescript", "./util", "run", False),
    ("pkg/a.js", "javascript", "./util.js", "*", True),
    ("a.c", "c", "util.h", None, True),
    ("a.cpp", "cpp", "../inc/util.hpp", None, True),
    ("a.sh", "shell", "$DIR/util.sh", None, True),
    ("a.ps1", "powershell", "$PSScriptRoot\\lib\\Util.ps1", None, True),
    ("a.ps1", "powershell", "./UTIL.psm1", None, True),
    ("a.lua", "lua", "lib.util", None, True),
])
def test_imports_file(rel, lang, module, symbol, expected):
    from codemunch.query import _imports_file
    assert _imports_file("pkg/util.py", rel, lang, module, symbol) is expected


# The real caller reaches the target through its module or file; six
# scripts define and call their own `run`.
@pytest.mark.parametrize("target,files,decoy,caller", [
    ("pkg/util.py::run",
     {"pkg/util.py": "def run(cmd):\n    return cmd\n",
      "pkg/zz/cli.py": "from pkg import util\n\ndef main():\n    util.run('ls')\n"},
     ("pkg/tools/t{i}.py",
      "def run():\n    print({i})\n\nif __name__ == '__main__':\n    run()\n"),
     ("pkg/zz/cli.py", 4)),
    ("src/util.rs::run",
     {"src/util.rs": "pub fn run(cmd: &str) {}\n",
      "src/zz/cli.rs": 'use crate::util;\nfn main() {\n    util::run("ls");\n}\n'},
     ("src/bin/t{i}.rs", "fn run() {{}}\nfn main() {{\n    run();\n}}\n"),
     ("src/zz/cli.rs", 3)),
    ("lib.sh::run",
     {"lib.sh": '#!/bin/bash\nrun() {\n  "$@"\n}\n',
      "zz/a.sh": "#!/bin/bash\nsource lib.sh\nrun deploy\n"},
     ("a/s{i}.sh", "#!/bin/bash\nrun() {{ :; }}\nrun\n"),
     ("zz/a.sh", 3)),
    ("web/util.ts::run",
     {"web/util.ts": "export function run(cmd: string) {}\n",
      "web/zz/cli.ts": 'import * as util from "../util";\nutil.run("ls");\n'},
     ("web/a/t{i}.ts", "function run() {{}}\nrun();\n"),
     ("web/zz/cli.ts", 2)),
    ("src/util.c::run",
     {"src/util.h": "void run(const char *cmd);\n",
      "src/util.c": '#include "util.h"\nvoid run(const char *cmd) {}\n',
      "src/zz/cli.c": '#include "util.h"\nint main(void) { run("ls"); }\n'},
     ("src/a/t{i}.c", "static void run(void) {{}}\nint main(void) {{ run(); }}\n"),
     ("src/zz/cli.c", 2)),
    ("lib/Util.ps1::Invoke-Run",
     {"lib/Util.ps1": "function Invoke-Run {\n  param($Cmd)\n}\n",
      "zz/a.ps1": ". $PSScriptRoot\\..\\lib\\Util.ps1\nInvoke-Run ls\n",
      "zz/b.ps1": "Import-Module ./lib/Util.psm1\nInvoke-Run ls\n"},
     ("a/s{i}.ps1", "function Invoke-Run {{ 1 }}\nInvoke-Run\n"),
     ("zz/a.ps1", 2)),
])
def test_module_importers_rank_near(tmp_path, target, files, decoy, caller):
    files = dict(files)
    for i in range(6):
        files[decoy[0].format(i=i)] = decoy[1].format(i=i)
    q = _repo(tmp_path, files)
    assert caller in _top(q, target)


def test_module_call_beats_nested_locals(tmp_path):
    files = {"pkg/util.py": "def worker():\n    return 1\n",
             "pkg/zz/run.py": ("import threading\nfrom pkg import util\n\n"
                               "def go():\n"
                               "    threading.Thread(target=util.worker).start()\n"
                               "    return util.worker()\n")}
    for i in range(6):
        files[f"pkg/a/m{i}.py"] = (f"def outer{i}():\n    def worker():\n"
                                   "        return 2\n    return worker()\n")
    q = _repo(tmp_path, files)
    assert _top(q, "pkg/util.py::worker")[:2] == [("pkg/zz/run.py", 6),
                                                   ("pkg/zz/run.py", 5)]


def test_one_line_delegates_are_callers(tmp_path):
    files = {
        "src/s/Store.java": ("package s;\npublic class Store {\n"
                             "    public void flush() { }\n"
                             # Same scope: an overload is not a caller.
                             "    public void flush(int n) { flush(); }\n}\n"),
        "src/w/Wrap.java": ("package w;\nimport s.Store;\nclass Wrap {\n"
                            "    Store store;\n"
                            "    public void flush() { store.flush(); }\n}\n"),
        "src/w/Wrap.kt": ("package w\nimport s.Store\n"
                          "class WrapK(val inner: Store) {\n"
                          "    override fun flush() = inner.flush()\n}\n"),
        "py/wrap.py": ("from s import Store\n\nclass WrapP:\n"
                       "    def flush(self): self.store.flush()\n"),
    }
    for i in range(6):
        files[f"src/b/Buf{i}.java"] = (
            f"package b;\nclass Buf{i} {{\n    public void flush() {{ }}\n}}\n")
    q = _repo(tmp_path, files)
    every = _top(q, "src/s/Store.java::Store.flush", 50)
    assert every[:2] == [("src/w/Wrap.java", 5), ("src/w/Wrap.kt", 4)]
    assert ("py/wrap.py", 4) in every
    # Bare definitions elsewhere and the overload stay out.
    assert not any(f.startswith("src/b/") for f, _ in every)
    assert ("src/s/Store.java", 4) not in every


def test_nested_defs_stay_out_of_the_full_list(tmp_path):
    files = {"pkg/util.py": "def worker():\n    return 1\n",
             "pkg/zz/run.py": "from pkg.util import worker\nworker()\n"}
    for i in range(6):
        files[f"pkg/a/m{i}.py"] = (f"def outer{i}():\n    def worker():\n"
                                   "        return 2\n    return worker()\n")
    every = _top(_repo(tmp_path, files), "pkg/util.py::worker", 50)
    assert not any(n == 2 for f, n in every if f.startswith("pkg/a/"))
    assert len(every) == 8


def test_calls_after_inline_comments_and_quoted_hashes(tmp_path):
    q = _repo(tmp_path, {
        "src/w.c": "void draw(void) {}\n",
        "src/u.c": ("void u(void) {\n    /* hot */ draw();\n"
                    "    draw(); /* ok */\n    /* draw() */ u();\n"
                    "    /* draw(); */\n}\n"),
        "lib.sh": "#!/bin/bash\ndeploy() {\n  :\n}\n",
        "zz/a.sh": ('#!/bin/bash\necho "step # 1"; deploy x\n'
                    "grep -v ' #' f | deploy y\n"
                    "sed 's/ #.*//' f && deploy z\n"
                    'echo "#"  # deploy later\n'),
    })
    assert _top(q, "src/w.c::draw", 20) == [("src/u.c", 2), ("src/u.c", 3)]
    assert _top(q, "lib.sh::deploy", 20) == [
        ("zz/a.sh", 2), ("zz/a.sh", 3), ("zz/a.sh", 4)]


def test_form_feed_keeps_line_numbers(tmp_path):
    q = _repo(tmp_path, {
        "src/Store.java": "\f\nclass Store {\n    void flush() { }\n}\n",
        "src/Use.java": "\f\nclass Use {\n    void a(Store s) { s.flush(); }\n}\n",
    })
    assert _top(q, "src/Store.java::Store.flush") == [("src/Use.java", 3)]


def test_powershell_calls_rank_above_strings_and_help(tmp_path):
    files = {"mod/Thing.ps1": "function Get-Thing {\n  param($Name)\n  $Name\n}\n",
             "mod/Store.ps1": "class Store {\n  [void] Flush() { }\n}\n",
             "zz/use.ps1": ("$a = get-thing -Name x\n$b = Get-Thing -Name y\n"
                            "$c = @(Get-Thing)\n$d = \"$(Get-Thing)\"\n"
                            "$s = [Store]::new()\n$s.flush()\n")}
    for i in range(6):
        files[f"a/h{i}.ps1"] = (
            "<#\n.EXAMPLE\n  Get-Thing -Name a\n#>\n"
            f'Write-Host "Get-Thing"\nfunction get-thing {{ {i} }}\n')
    q = _repo(tmp_path, files)
    assert sorted(_top(q, "mod/Thing.ps1::Get-Thing", 4)) == [
        ("zz/use.ps1", 1), ("zz/use.ps1", 2), ("zz/use.ps1", 3),
        ("zz/use.ps1", 4)]
    every = _top(q, "mod/Thing.ps1::Get-Thing", 50)
    # Help and string hits stay, below the calls; definitions don't.
    assert ("a/h0.ps1", 3) in every and ("a/h0.ps1", 5) in every
    assert ("a/h0.ps1", 6) not in every
    assert _top(q, "mod/Store.ps1::Store.Flush") == [("zz/use.ps1", 6)]


def test_out_of_line_definitions_are_not_callers(tmp_path):
    q = _repo(tmp_path, {
        "src/widget.hpp": ("class Widget {\npublic:\n    Widget(int n);\n"
                           "    void draw() const;\n};\n"),
        "src/widget.cpp": ('#include "widget.hpp"\nWidget::Widget(int n) {}\n'
                           "void Widget::draw() const {}\n"),
        "src/main.cpp": ('#include "widget.hpp"\n'
                         "int main() { Widget w(1); w.draw(); }\n"),
    })
    for target in ("src/widget.hpp::Widget.Widget", "src/widget.hpp::Widget.draw"):
        every = _top(q, target, 50)
        assert every[0] == ("src/main.cpp", 2)
        assert ("src/widget.cpp", 2) not in every
