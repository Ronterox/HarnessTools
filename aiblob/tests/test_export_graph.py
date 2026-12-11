"""export_graph.py: per-function facts for aic, from analyze() (C, JS, shell; Python left out)."""
import io
import json
import os

import export_graph

C_MAIN = '''#include "util.h"

static int count;

int main(int argc, char **argv) {
    count = helper(argc);
    if (count < 0) {
        report("bad");
        return 1;
    }
    return 0;
}
'''
C_UTIL = '''int helper(int n) {
    return n + 1;
}

void report(const char *s) {
}
'''
C_UTIL_H = 'int helper(int n);\nvoid report(const char *s);\n'
C_TEST = '''#include "../util.h"

static void test_helper(void) {
    helper(1);
}

int main(void) {
    test_helper();
    return 0;
}
'''
JS = '''const out = [];

function render(x) {
  out.push(fmt(x));
}

function fmt(x) {
  return String(x);
}

render(1);
'''
PAGE = '<script src="app.js"></script>\n'
PY = 'def f():\n    pass\n'
SH = '#!/bin/sh\nset -e\nbuild() {\n  echo hi > out.log\n}\nbuild\n'


def files():
    return {"main.c": C_MAIN, "util.c": C_UTIL, "util.h": C_UTIL_H, "tests/test_util.c": C_TEST, "app.js": JS,
            "index.html": PAGE, "tool.py": PY, "build.sh": SH}


def by_id(doc):
    return {f["id"]: f for f in doc["functions"]}


def test_functions_spans_and_calls():
    doc = export_graph.export(files(), {})
    f = by_id(doc)
    assert doc["version"].startswith("%d-" % export_graph.VERSION)
    assert doc["languages"] == {"c": 4, "js": 1, "py": 1, "sh": 1}  # (files of a language; html is none)
    main = f["main.c:main"]
    assert main["pieces"] == [[5, 12]]
    # C: aiblob counts no error path for `return 1` (its error exits are exit/abort-like), so both are main calls
    assert main["calls"] == ["util.c:helper", "util.c:report"]
    assert main["error_calls"] == []
    assert main["entry"] == {"kind": "entry", "label": "main"}
    assert "global:main.c:count" in main["data"]
    # file-level code: every line no function holds, blank ends cut
    assert f["main.c:<module>"]["pieces"] == [[1, 3]]
    assert "tool.py:f" not in f  # Python is aic's (ast)
    assert f["app.js:render"]["calls"] == ["app.js:fmt"]
    assert f["app.js:<module>"]["pieces"] == [[1, 1], [11, 11]]
    assert f["app.js:<module>"]["entry"]["kind"] == "entry"  # a page's <script src> runs it
    assert f["build.sh:build"]["data"] == ["file:out.log"]
    assert f["build.sh:<module>"]["calls"] == ["build.sh:build"]


def test_tests_are_entries():
    f = by_id(export_graph.export(files(), {}))
    assert f["tests/test_util.c:main"]["entry"] == {"kind": "test", "label": "test tests/test_util.c"}
    assert f["tests/test_util.c:test_helper"]["entry"] == {"kind": "test", "label": "test test_helper"}
    assert f["tests/test_util.c:test_helper"]["calls"] == ["util.c:helper"]


def test_python_on_request():
    f = by_id(export_graph.export(files(), {}, all_langs=True))
    assert f["tool.py:f"]["lang"] == "py"


def test_stable_and_cached(tmp_path, capsys):
    for rel, text in files().items():
        p = tmp_path / "proj" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    cache = str(tmp_path / "parse.cache")
    outs = []
    for _ in range(2):
        rc = export_graph.main([str(tmp_path / "proj"), "--cache", cache])
        assert rc == 0
        doc = json.loads(capsys.readouterr().out)
        doc["stats"].pop("seconds")
        outs.append(doc)
    assert outs[0] == outs[1]
    assert os.path.exists(cache)
    assert export_graph.load_cache(cache)  # the parsed modules, reused by the second run


def test_files_from_stdin(tmp_path, capsys, monkeypatch):
    for rel, text in files().items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    monkeypatch.setattr("sys.stdin", io.StringIO("util.c\nutil.h\n"))
    export_graph.main([str(tmp_path), "--files-from", "-"])
    doc = json.loads(capsys.readouterr().out)
    assert sorted(doc["files"]) == ["util.c", "util.h"]
    assert sorted(by_id(doc)) == ["util.c:helper", "util.c:report", "util.h:<module>"]


def test_a_broken_cache_is_ignored(tmp_path):
    p = tmp_path / "c"
    p.write_bytes(b"not a pickle")
    assert export_graph.load_cache(str(p)) == {}


class Planted:
    """Unpickling this creates the file `path`: proof that a pickle was loaded."""

    def __init__(self, path):
        self.path = path

    def __reduce__(self):
        return (open, (self.path, "w"))


def plant(path, marker):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((export_graph.version() + "\n").encode() + __import__("pickle").dumps(Planted(str(marker))))


def test_a_pickle_inside_the_project_is_never_read(tmp_path, capsys):
    proj = tmp_path / "proj"
    for rel, text in files().items():
        p = proj / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    planted, marker = proj / ".aic" / "concepts" / "aiblob.parse", tmp_path / "pwned"
    plant(planted, marker)
    export_graph.main([str(proj), "--cache", str(planted)])
    capsys.readouterr()
    assert not marker.exists()
    assert export_graph.load_cache(str(planted), str(proj)) == {} and not marker.exists()


def test_an_unsafe_or_stale_cache_is_never_read(tmp_path):
    marker = tmp_path / "pwned"
    p = tmp_path / "cache" / "x.parse"
    plant(p, marker)
    p.chmod(0o666)  # writable by others
    assert export_graph.load_cache(str(p)) == {} and not marker.exists()
    p.chmod(0o600)
    p.write_bytes(b"0-old\n" + p.read_bytes().split(b"\n", 1)[1])  # another version: not unpickled
    assert export_graph.load_cache(str(p)) == {} and not marker.exists()


def test_the_cache_is_private(tmp_path, capsys):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "util.c").write_text(C_UTIL)
    cache = tmp_path / "c" / "d" / "x.parse"
    export_graph.main([str(proj), "--cache", str(cache)])
    capsys.readouterr()
    assert oct(cache.stat().st_mode & 0o777) == "0o600"
    assert oct(cache.parent.stat().st_mode & 0o777) == "0o700"
    assert export_graph.load_cache(str(cache), str(proj))


def test_files_as_json_on_stdin(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"util.c": C_UTIL, "odd\nname.c": "int f(void) {\n}\n"})))
    export_graph.main([str(tmp_path), "--files-json", "-"])  # (nothing read from disk)
    doc = json.loads(capsys.readouterr().out)
    assert sorted(by_id(doc)) == ["odd\nname.c:f", "util.c:helper", "util.c:report"]


def test_shared_module_names_are_left_out():
    go = 'package main\n\nfunc main() {\n\trun()\n}\n\nfunc run() {\n}\n'
    doc = export_graph.export({"main.c": C_MAIN, "util.c": C_UTIL, "main.go": go, "go.mod": "module x\n"}, {})
    f = by_id(doc)
    assert doc["ambiguous"] == {"main": ["main.c", "main.go"]}
    assert f["main.c:main"]["calls"] == [] and "main.go" in f["main.c:main"]["ambiguous"]
    assert f["main.go:main"]["calls"] == [] and "main.c" in f["main.go:main"]["ambiguous"]


def test_two_functions_on_one_line_are_one_unit():
    src = "int a(void) { return 1; } int b(void) { return a(); }\nint c(void) {\n    return b();\n}\n"
    f = by_id(export_graph.export({"x.c": src}, {}))
    assert sorted(f) == ["x.c:a", "x.c:c"]
    assert f["x.c:a"]["pieces"] == [[1, 1]] and f["x.c:a"]["also"] == ["x.c:b"]
    assert f["x.c:c"]["pieces"] == [[2, 4]]
    assert f["x.c:c"]["calls"] == ["x.c:a"]  # (b is a's unit now)
    lines = [i for r in f.values() for a, b in r["pieces"] for i in range(a, b + 1)]
    assert len(lines) == len(set(lines))  # no line in two units


def test_a_symlinked_cache_is_never_followed(tmp_path):
    marker = tmp_path / "pwned"
    real = tmp_path / "elsewhere" / "x.parse"
    plant(real, marker)
    link = tmp_path / "cache" / "x.parse"
    link.parent.mkdir()
    link.symlink_to(real)
    assert export_graph.load_cache(str(link)) == {} and not marker.exists()
