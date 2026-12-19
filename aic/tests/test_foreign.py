import io
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from aic import compiler, concepts, foreign, graph, paths  # noqa: E402
from needs_engine import needs_engine  # noqa: E402

MAIN_C = '''#include "util.h"

static int count;

int main(int argc, char **argv) {
    count = helper(argc);
    return 0;
}
'''
UTIL_C = '''int helper(int n) {
    return n + 1;
}
'''
TEST_C = '''static void test_helper(void) {
    helper(1);
}

int main(void) {
    test_helper();
    return 0;
}
'''
RUN_SH = '#!/bin/sh\npython3 tool.py\n'
TOOL_PY = 'import sys\n\nif __name__ == "__main__":\n    sys.exit(0)\n'


def rec(fid, pieces, **kw):
    f, _, sym = fid.partition(":")
    out = {"id": fid, "file": f, "symbol": sym, "qual": fid, "lang": "c", "pieces": pieces, "calls": [],
           "error_calls": [], "deferred": [], "data": [], "refs": [], "errors": 0}
    out.update(kw)
    return out


EXPORT = {"version": "1-fake", "languages": {"c": 3, "sh": 1}, "files": {}, "stats": {}, "functions": [
    rec("main.c:<module>", [[1, 3]], data=["global:main.c:count"]),
    rec("main.c:main", [[5, 8]], calls=["util.c:helper"], data=["global:main.c:count"],
        entry={"kind": "entry", "label": "main"}),
    rec("util.c:helper", [[1, 3]]),
    rec("tests/test_util.c:test_helper", [[1, 3]], calls=["util.c:helper"],
        entry={"kind": "test", "label": "test test_helper"}),
    rec("tests/test_util.c:main", [[5, 8]], calls=["tests/test_util.c:test_helper"],
        entry={"kind": "test", "label": "test tests/test_util.c"}),
    rec("run.sh:<module>", [[2, 2]], lang="sh", calls=["tool.py:<module>"], refs=["tool.py"],
        entry={"kind": "entry", "label": "run"}),
]}


class ForeignTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        for rel, text in (("main.c", MAIN_C), ("util.c", UTIL_C), ("util.h", "int helper(int n);\n"),
                          ("tests/test_util.c", TEST_C), ("run.sh", RUN_SH), ("tool.py", TOOL_PY),
                          ("notes.txt", "hello\n")):
            self.put(rel, text)
        os.makedirs(os.path.join(self.root, ".aic"))
        cache = tempfile.TemporaryDirectory()  # (the user's cache: never inside the project)
        self.addCleanup(cache.cleanup)
        self.xdg = cache.name
        p = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": self.xdg})
        p.start()
        self.addCleanup(p.stop)
        self.runs = []
        p = mock.patch.object(foreign, "locate", lambda: ("/aiblob", "/aiblob/.venv/bin/python"))
        p.start()
        self.addCleanup(p.stop)
        for name, value in (("expected_version", lambda d: "2-aaaaaaaaaaaa"), ("_grammars", lambda py: [])):
            p = mock.patch.object(foreign, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(paths, "attached", lambda r: None)
        p.start()
        self.addCleanup(p.stop)

    def put(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def fake_run(self, doc=EXPORT):
        def run(d, py, root, files, cache, want=None):
            self.runs.append(sorted(files))
            self.caches.append(cache)
            return doc
        self.caches = []
        return mock.patch.object(foreign, "run", run)

    @needs_engine
    def test_units_from_the_spans(self):
        with self.fake_run():
            u = concepts.scan(self.root)
        # the code, and the Python file a script runs (context: never split by aiblob)
        self.assertEqual(self.runs, [["main.c", "run.sh", "tests/test_util.c", "tool.py", "util.c", "util.h"]])
        # aiblob's parse cache (a pickle) is never inside the project
        self.assertFalse(self.caches[0].startswith(self.root))
        self.assertEqual((u["main.c:main"]["start"], u["main.c:main"]["end"], u["main.c:main"]["kind"]),
                         (5, 8, "def"))
        self.assertIn("count = helper(argc);", u["main.c:main"]["src"])
        self.assertEqual(u["main.c:<module>"]["kind"], "module")
        self.assertTrue(u["tests/test_util.c:main"]["test"])
        self.assertIn("util.h", u)  # no functions there: one unit, as before
        self.assertIn("notes.txt", u)
        self.assertIn("tool.py:__main__", u)  # Python: ast, never aiblob

    @needs_engine
    def test_graph_from_the_export(self):
        with self.fake_run():
            g = graph.build(self.root, concepts.scan(self.root))
        x = g["units"]
        self.assertEqual(x["main.c:main"]["entry"], {"kind": "main", "label": "main main.c"})
        self.assertEqual(x["main.c:main"]["calls"], ["util.c:helper"])
        self.assertEqual(x["util.c:helper"]["called_by"],
                         ["main.c:main", "tests/test_util.c:test_helper"])
        self.assertEqual(x["util.c:helper"]["reached_from"], {"main.c:main": 1})
        self.assertEqual(graph.tests_reaching(g, ["util.c:helper"]),
                         {"tests/test_util.c:main": 2, "tests/test_util.c:test_helper": 1})
        self.assertEqual(x["main.c:main"]["data"], ["global:main.c:count"])
        # a script running a Python file: its __main__ block (aic's unit for that code)
        self.assertEqual(x["run.sh:<module>"]["calls"], ["tool.py:__main__"])
        self.assertEqual(x["run.sh:<module>"]["entry"], {"kind": "main", "label": "run run.sh"})

    def test_the_export_is_cached_by_content(self):
        with self.fake_run():
            concepts.scan(self.root)
            concepts.scan(self.root)
            self.assertEqual(len(self.runs), 1)
            self.put("notes.txt", "changed\n")  # not sent: no new export
            concepts.scan(self.root)
            self.assertEqual(len(self.runs), 1)
            self.put("util.c", UTIL_C + "\n")
            concepts.scan(self.root)
            self.assertEqual(len(self.runs), 2)
            self.put("tool.py", TOOL_PY + "\n")  # (sent: a script may run it)
            concepts.scan(self.root)
            self.assertEqual(len(self.runs), 3)

    def test_a_failure_is_remembered_until_the_files_change(self):
        tries = []

        def hangs(*a, **k):
            tries.append(1)
            raise RuntimeError("no answer in 120 s")
        with mock.patch.object(foreign, "run", hangs):
            concepts.scan(self.root)
            concepts.scan(self.root)
            self.assertEqual(len(tries), 1)
            self.assertIn("export failed (no answer in 120 s)", foreign.notice)
            self.put("util.c", UTIL_C + "\n")
            concepts.scan(self.root)
            self.assertEqual(len(tries), 2)
            later = time.time() + foreign.FAILURE_TTL + 1
            with mock.patch("time.time", lambda: later):  # a remembered failure expires
                concepts.scan(self.root)
            self.assertEqual(len(tries), 3)

    def test_nothing_is_read_from_the_project(self):
        forged = dict(EXPORT, functions=[rec("util.c:planted", [[1, 3]], calls=["main.c:main"])])
        p = os.path.join(self.root, ".aic", "concepts", "foreign.json")
        os.makedirs(os.path.dirname(p))
        for key in ("any", None):  # (whatever key a clone ships)
            paths.write_json(p, {"key": key, "doc": forged, "error": "planted"})
            with self.fake_run():
                u = concepts.scan(self.root)
            self.assertNotIn("util.c:planted", u)
            self.assertIn("util.c:helper", u)
        self.assertTrue(foreign.export_cache(self.root).startswith(os.path.join(self.xdg, "aic", "aiblob")))

    def test_the_private_cache(self):
        with self.fake_run():
            concepts.scan(self.root)
        path = foreign.export_cache(self.root)
        self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")
        self.assertEqual(oct(os.stat(os.path.dirname(path)).st_mode & 0o777), "0o700")
        self.assertIsNotNone(foreign.read_private(path))
        os.chmod(path, 0o622)  # writable by others: never read
        self.assertIsNone(foreign.read_private(path))
        os.chmod(path, 0o600)
        link = path + ".link.json"
        os.symlink(path, link)  # a symlink: never followed
        self.assertIsNone(foreign.read_private(link))
        stale = os.path.join(os.path.dirname(path), "0" * 64 + ".parse")
        with open(stale, "w") as f:
            f.write("x")
        os.utime(stale, (1, 1))  # unused for over 30 days: removed at the next save
        self.put("util.c", UTIL_C + "\n")
        with self.fake_run():
            concepts.scan(self.root)
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.exists(path))

    @needs_engine
    def test_absent_or_failing_aiblob_says_why(self):
        with mock.patch.object(foreign, "locate", lambda: (None, "aiblob not found (set AIC_AIBLOB)")):
            u = concepts.scan(self.root)
        self.assertIn("main.c", u)
        self.assertNotIn("main.c:main", u)
        self.assertEqual(foreign.notice, "aic: 5 files in other languages stay one unit each: "
                                         "aiblob not found (set AIC_AIBLOB)")

        def broken(*a):
            raise RuntimeError("exit 1: ImportError: tree_sitter")
        with mock.patch.object(foreign, "run", broken):
            u = concepts.scan(self.root)
        self.assertIn("main.c", u)
        self.assertIn("aiblob's export failed (exit 1: ImportError: tree_sitter)", foreign.notice)
        err = io.StringIO()
        self.put("util.c", UTIL_C + "\n\n")  # (another key: the failure above is not reused)
        with mock.patch.object(foreign, "run", broken), mock.patch("sys.stderr", err), \
                mock.patch.object(foreign, "_said", set()):
            concepts.graph_view(self.root)
            concepts.graph_view(self.root)
        self.assertEqual(err.getvalue().count("stay one unit each"), 1)  # once per command

    def test_no_other_language_no_run_no_notice(self):
        for rel in ("main.c", "util.c", "util.h", "tests/test_util.c", "run.sh"):
            os.unlink(os.path.join(self.root, rel))
        with self.fake_run():
            concepts.scan(self.root)
        self.assertEqual((self.runs, foreign.notice), ([], None))

    @needs_engine
    def test_touch_and_compile_on_c(self):
        self.put(".aic/docs/app.aic", "app\n    start\n    add_one\n")
        ans = {"summary": "", "concepts": [{"line": 1, "code": [], "status": "ok"},
                                           {"line": 2, "code": ["main.c:main"], "status": "ok"},
                                           {"line": 3, "code": ["util.c:helper"], "status": "ok"}],
               "symbols": []}
        prompts = []
        with self.fake_run(), mock.patch.object(
                compiler, "run_claude", lambda *a, **k: prompts.append(a[4]) or {"structured_output": ans}):
            concepts.compile(self.root, "app")
            r = concepts.touch(self.root, "app", "add_one")
        # (its caller main.c:main is in the same prompt: its `calls` says so)
        self.assertIn("### util.c:helper (util.c:1-3)\ngraph: reached from main main.c\n", prompts[0])
        self.assertNotIn("tests/test_util.c", prompts[0])
        self.assertEqual([c["id"] for c in r["callers"]], ["main.c:main"])
        self.assertEqual([c["concepts"] for c in r["callers"]], [[{"line": 2, "key": "app/start"}]])
        self.assertEqual([(t["id"], t["hops"]) for t in r["tests"]],
                         [("tests/test_util.c:test_helper", 1), ("tests/test_util.c:main", 2)])
        self.assertEqual([e["label"] for e in r["entries"]], ["main main.c"])


class RunTest(unittest.TestCase):
    def test_env_has_no_secrets_and_the_version_is_checked(self):
        seen = {}

        def fake(cmd, input=None, env=None, **kw):
            seen.update(env=env, cmd=cmd, input=input)
            return mock.Mock(returncode=0, stdout='{"version": "2-0123456789ab", "functions": []}', stderr="")
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-x", "LC_ALL": "C", "GITHUB_TOKEN": "t"}), \
                mock.patch("subprocess.run", fake):
            foreign.run("/a", "/a/py", "/r", {"x\ny.c": "int f;"}, "/c/x.parse", "2-0123456789ab")
            with self.assertRaises(RuntimeError) as cm:
                foreign.run("/a", "/a/py", "/r", {}, "/c/x.parse", "2-ffffffffffff")
        self.assertIn("export version 2-0123456789ab", str(cm.exception))
        self.assertNotIn("ANTHROPIC_API_KEY", seen["env"])
        self.assertNotIn("GITHUB_TOKEN", seen["env"])
        self.assertEqual(seen["env"]["LC_ALL"], "C")
        self.assertIn("--files-json", seen["cmd"])  # the texts aic hashed, as JSON (any file name)

    def test_the_parse_cache_is_outside_the_project(self):
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": "/xdg"}):
            p = foreign.parse_cache("/some/project")
        self.assertTrue(p.startswith("/xdg/aic/aiblob/") and p.endswith(".parse"))
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": "rel/cache", "HOME": "/home/u"}):
            self.assertEqual(foreign.cache_dir(), "/home/u/.cache/aic/aiblob")  # (relative: ignored, XDG spec)

    def test_ids_with_colons(self):
        files = {"a:b.js", "r.js"}
        self.assertEqual(graph.split_id("a:b.js:f", files), ("a:b.js", "f"))
        self.assertEqual(graph.split_id("r.js:<GET /u/:id>", files), ("r.js", "<GET /u/:id>"))


AIBLOB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "aiblob")


@unittest.skipUnless(os.access(os.path.join(AIBLOB, ".venv", "bin", "python"), os.X_OK),
                     "needs aiblob with its .venv beside aic (the real exporter)")
@needs_engine
class RealExportTest(unittest.TestCase):
    """The real aiblob/export_graph.py: shell -> Python, C and JS calls; a planted pickle never loaded."""

    def test_real_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "proj")
            marker = os.path.join(tmp, "pwned")
            for rel, text in (("run.sh", RUN_SH), ("tool.py", TOOL_PY), ("main.c", MAIN_C), ("util.c", UTIL_C),
                              ("util.h", "int helper(int n);\n"),
                              ("app.js", "function a() {\n  b();\n}\n\nfunction b() {\n}\n\na();\n")):
                p = os.path.join(root, rel)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w") as f:
                    f.write(text)
            planted = os.path.join(root, ".aic", "concepts", "aiblob.parse")
            os.makedirs(os.path.dirname(planted))
            with open(planted, "wb") as f:  # what a cloned repo could ship: unpickling it would create `marker`
                f.write((foreign.expected_version(AIBLOB) + "\n").encode())
                f.write(b"c__builtin__\nopen\n(V" + marker.encode() + b"\nVw\ntR.")
            with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": os.path.join(tmp, "xdg")}), \
                    mock.patch.dict(os.environ, {"AIC_AIBLOB": AIBLOB}):
                g = graph.build(root, concepts.scan(root))
                self.assertIsNone(foreign.notice)
            x = g["units"]
            self.assertEqual(x["run.sh:<module>"]["calls"], ["tool.py:__main__"])
            self.assertEqual(x["main.c:main"]["calls"], ["util.c:helper"])
            self.assertEqual(x["app.js:a"]["calls"], ["app.js:b"])
            self.assertFalse(os.path.exists(marker))
            self.assertTrue(os.listdir(os.path.join(tmp, "xdg", "aic", "aiblob")))


class LocateTest(unittest.TestCase):
    def test_env_names_the_directory(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"AIC_AIBLOB": d}):
                self.assertIsNone(foreign.locate()[0])
                open(os.path.join(d, "export_graph.py"), "w").close()
                self.assertIn("no python at", foreign.locate()[1])
                with mock.patch.dict(os.environ, {"AIC_AIBLOB_PYTHON": sys.executable}):
                    self.assertEqual(foreign.locate(), (d, sys.executable))

    def test_which_files(self):
        self.assertTrue(foreign.wanted("src/a.c", ""))
        self.assertTrue(foreign.wanted("web/x.mjs", ""))
        self.assertTrue(foreign.wanted("bin/deploy", "#!/bin/bash\n"))
        self.assertTrue(foreign.wanted("bin/d", "#!/usr/bin/env -S dash -e\n"))
        self.assertFalse(foreign.wanted("bin/aic", "#!/usr/bin/env python3\n"))
        self.assertFalse(foreign.wanted("bin/x", "#!/usr/bin/fish\n"))  # (fish: no 'sh' substring match)
        self.assertFalse(foreign.wanted("bin/y", "#!/opt/shiny/run\n"))
        self.assertTrue(graph.python_script("bin/aic", "#!/usr/bin/env python3.11\n"))
        self.assertFalse(graph.python_script("bin/x", "#!/bin/sh\n# python later\n"))
        self.assertFalse(foreign.wanted("README.md", ""))
        self.assertFalse(foreign.wanted("game/player.gd", ""))  # (the readers engine's: readers.py)

    @unittest.skipUnless(os.path.isfile(os.path.join(AIBLOB, "export_graph.py")), "needs aiblob beside aic")
    def test_the_version_is_computed_as_aiblob_does(self):
        import subprocess
        py = os.path.join(AIBLOB, ".venv", "bin", "python")
        if not os.access(py, os.X_OK):
            self.skipTest("needs aiblob's .venv")
        got = subprocess.run([py, "-c", "import export_graph; print(export_graph.version())"], cwd=AIBLOB,
                             capture_output=True, text=True, timeout=60).stdout.strip()
        self.assertEqual(foreign.expected_version(AIBLOB), got)


if __name__ == "__main__":
    unittest.main()
