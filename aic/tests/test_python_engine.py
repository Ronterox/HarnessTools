"""Python read by the readers engine (the built-in extensions python and flask; aic's own ast reader was deleted
after their parity, tests/test_golden.py keeps what it produced): units, the per-file memo, flask's per-file
detection; without the engine: one unit per file, and a compile refuses, leaving the index as it was. All but
NoEngineTest need the readers venv (`aic init`)."""
import io
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))

import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from aic import cli, compiler, concepts, docs, graph, paths, readers  # noqa: E402
import test_graph  # noqa: E402
from needs_engine import VENV, needs_engine  # noqa: E402


def isolate(case, venv=None):
    """The case's caches in a temporary directory (the venv stays the user's, or `venv`)."""
    tmp = tempfile.mkdtemp()
    case.addCleanup(shutil.rmtree, tmp, True)
    for p in (mock.patch.dict(os.environ, {"XDG_CACHE_HOME": tmp, "XDG_CONFIG_HOME": os.path.join(tmp, "cfg")}),
              mock.patch.object(readers, "venv_python", lambda: venv or VENV),
              mock.patch.object(paths, "attached", lambda r: None)):
        p.start()
        case.addCleanup(p.stop)
    readers._said.clear()


def read(root):
    u = concepts.scan(root)
    return u, graph.build(root, u, cache=False)


@needs_engine
class UnitsTest(unittest.TestCase):
    """Python's units and facts from the engine."""

    def setUp(self):
        isolate(self)
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def put(self, files):
        for rel, text in files.items():
            p = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)

    def same(self):
        u, g = read(self.root)
        self.assertFalse(readers.notice, readers.notice)
        return u, g

    def test_graph_fixture(self):
        self.put({"web.py": test_graph.WEB, "store.py": test_graph.STORE, "helpers.py": test_graph.HELPERS,
                  "tests/test_web.py": test_graph.TESTS, "templates/base.html": "{{ url_for('auth.login') }}\n",
                  "templates/login.html": "x\n", "templates/home.html": "y\n", "templates/error.html": "z\n"})
        u, g = self.same()
        self.assertEqual(u["web.py:login"]["foreign"]["lang"], "python")  # (it is the engine's)
        self.assertEqual(g["units"]["web.py:login"]["entry"]["label"], "GET,POST /auth/login")

    def test_an_edit_rereads_from_the_memo(self):
        self.put({"web.py": test_graph.WEB, "store.py": test_graph.STORE, "helpers.py": test_graph.HELPERS,
                  "tests/test_web.py": test_graph.TESTS})
        self.same()
        memo = [n for n in os.listdir(readers.cache_dir()) if n.endswith(".memo")]
        self.assertEqual(len(memo), 1)  # (the python and flask halves keep each file's facts there)
        self.put({"store.py": test_graph.STORE + "\n\ndef extra():\n    query('x')\n"})
        _, g = self.same()
        self.assertEqual(g["units"]["store.py:extra"]["calls"], ["store.py:query"])

    def test_unit_shapes(self):
        self.put({"m.py": '"""doc"""\nimport os\n(x): int = 1\na = b = os.getcwd()\n\n\n@deco\n# between\n'
                          'def f():\n    pass\n    # trailing comment\n\n\nclass C(B):\n    y = 1\n\n'
                          '    @property\n    async def m(self):\n        return 1\n\n    def m(self, z):\n'
                          '        pass\n\n\nprint(1); print(2)\nif __name__ == "__main__":\n    f()\nelse:\n'
                          '    pass\n\n\ndef f():\n    return 2\n',
                  "imports_only.py": "import os\nfrom . import m\n",
                  "broken.py": "def (:\n", "py2.py": 'print "hello"\n',
                  "bin/tool": "#!/usr/bin/env python3\nimport m\n\nm.f()\n"})
        u, _ = self.same()
        self.assertEqual(u["m.py:f"]["pieces"][0][:2], (7, 10))
        self.assertEqual(len(u["m.py:f"]["pieces"]), 2)
        self.assertEqual(u["m.py:<module>"]["pieces"][0][:2], u["m.py:<module>"]["pieces"][1][:2])
        for rel in ("imports_only.py", "broken.py", "py2.py"):
            self.assertEqual(u[rel]["kind"], "file")
        self.assertIn("bin/tool:<module>", u)


NO_VENV = "/nonexistent/python"
REFUSAL = "aic: Code is read by the readers engine, which isn't set up: run `aic init` (downloads tree-sitter, once)\n"


class NoEngineTest(test_graph.Base):
    """Without the readers venv Python stays one unit per file; anything that would write an index refuses with
    one line (else every Python unit id would change: the next compile would re-ask, and re-map, all of them),
    leaving it byte for byte; reading commands show the notice and go on."""

    def setUp(self):
        super().setUp()
        isolate(self, venv=NO_VENV)
        self.idx = concepts.index_path(self.root, "app")
        paths.write_json(self.idx, {"doc": "app", "concepts": [{"key": "app/log_in", "line": 2,
                                                                "code": ["web.py:login"], "status": "ok"}],
                                    "symbols": [{"id": "web.py:login", "hash": "h", "graph": "g"}],
                                    "graph_version": "3-engine"})  # (as a compile with the engine left it)
        with open(self.idx, "rb") as f:
            self.before = f.read()

    def same_index(self):
        with open(self.idx, "rb") as f:
            self.assertEqual(f.read(), self.before)

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(paths, "find_root", lambda *a: self.root), mock.patch("sys.stdout", out), \
                mock.patch("sys.stderr", err), \
                mock.patch.object(compiler, "run_claude", side_effect=AssertionError("a model call")):
            rc = cli.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_python_stays_one_unit_per_file(self):
        u = concepts.scan(self.root)
        self.assertEqual(u["web.py"]["kind"], "file")
        self.assertNotIn("web.py:login", u)
        self.assertIn("4 Python files stay one unit each: the readers engine is not set up (`aic init`",
                      readers.notice)
        self.assertEqual(readers.refusal, readers.NOT_SET_UP)

    def test_compile_refuses_and_leaves_the_index(self):
        rc, out, err = self.cli("compile", "--doc", "app")
        self.assertEqual((rc, out, err), (1, "", REFUSAL))
        self.same_index()
        rc, _, err = self.cli("compile", "--doc", "app", "--print")  # (what it would ask: nothing yet)
        self.assertEqual((rc, err), (1, REFUSAL))
        self.same_index()

    def test_the_after_turn_compile_refuses_and_says_so_in_the_diagnostics(self):
        rc, out, _ = self.cli("compile", "--after-turn", "s1")
        self.assertEqual(rc, 1)
        self.assertIn("app: " + REFUSAL[len("aic: "):].strip(), out)
        self.same_index()
        diag = paths.read_json(docs.diag_path(concepts.cdir(self.root), "app"))
        self.assertEqual(diag["error"], readers.NOT_SET_UP)  # (what Neovim shows for the doc)

    def test_reading_commands_show_the_notice_and_go_on(self):
        rc, out, err = self.cli("graph", "web.py")
        self.assertEqual(rc, 0)
        self.assertIn("web.py", out)
        self.assertIn("the readers engine is not set up", err)
        self.same_index()

    def test_js_and_c_refuse_too(self):
        """JS/TS, C, Go and shell are the engine's too: without it they would be one unit each, so the same."""
        for rel in ("web.py", "store.py", "helpers.py", "tests/test_web.py"):
            os.unlink(os.path.join(self.root, rel))
        for rel, text in (("app.js", "function a() {\n  b();\n}\n\nfunction b() {\n}\n"),
                          ("main.c", "static int helper(void) {\n    return 1;\n}\n\nint main(void) {\n"
                                     "    return helper();\n}\n")):
            with self.subTest(rel):
                for old in ("app.js", "main.c"):
                    if os.path.exists(os.path.join(self.root, old)):
                        os.unlink(os.path.join(self.root, old))
                self.put(rel, text)
                readers._said.clear()  # (the notice is said once per command: here, per subtest)
                u = concepts.scan(self.root)
                self.assertEqual(u[rel]["kind"], "file")
                self.assertEqual(readers.refusal, readers.NOT_SET_UP)
                self.assertIn("1 files in other languages stay one unit each: the readers engine is not set up",
                              readers.notice)
                rc, out, err = self.cli("compile", "--doc", "app")
                self.assertEqual((rc, out, err), (1, "", REFUSAL))
                rc, _, err = self.cli("compile", "--doc", "app", "--print")
                self.assertEqual((rc, err), (1, REFUSAL))
                rc, out, _ = self.cli("compile", "--after-turn", "s1")
                self.assertEqual(rc, 1)
                self.assertIn("app: " + REFUSAL[len("aic: "):].strip(), out)
                self.same_index()
                rc, out, err = self.cli("graph", rel)
                self.assertEqual(rc, 0)
                self.assertIn(rel, out)
                self.assertIn("the readers engine is not set up", err)
                self.same_index()

    def test_a_project_without_python_compiles(self):
        for rel in ("web.py", "store.py", "helpers.py", "tests/test_web.py"):
            os.unlink(os.path.join(self.root, rel))
        concepts.scan(self.root)
        self.assertIsNone(readers.refusal)

    def test_a_failing_engine_refuses_too(self):
        with mock.patch.object(readers, "venv_python", lambda: sys.executable), \
                mock.patch.object(readers, "run", side_effect=RuntimeError("exit 1: boom")):
            with self.assertRaises(compiler.CompilerError) as e:
                concepts.compile(self.root, "app")
        self.assertIn("which failed (exit 1: boom)", str(e.exception))
        self.same_index()

    @needs_engine
    def test_an_index_made_with_the_engine_is_left_as_it_was(self):
        with mock.patch.object(readers, "venv_python", lambda: VENV):
            self.compile(test_graph.FIRST)
        with open(self.idx, "rb") as f:
            self.before = f.read()
        self.assertIn(b'"web.py:login"', self.before)
        with self.assertRaises(compiler.CompilerError), \
                mock.patch.object(compiler, "run_claude", side_effect=AssertionError("a model call")):
            concepts.compile(self.root, "app")
        self.same_index()


@needs_engine
class FlaskTest(unittest.TestCase):
    """Flask's meaning on the files that import it (or the project's module that does), across files."""

    def setUp(self):
        isolate(self)
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        files = {
            "app/__init__.py": "from flask import Flask\n\nfrom app import auth\nfrom app.notes import bp as notes\n\n\n"
                               "def create_app():\n    app = Flask(__name__)\n    app.register_blueprint(auth.bp)\n"
                               "    app.register_blueprint(notes, url_prefix='/notes')\n    return app\n",
            "app/auth.py": "from flask import Blueprint, redirect, url_for\n\nbp = Blueprint('auth', __name__, "
                           "url_prefix='/auth')\n\n\n@bp.route('/login', methods=['GET', 'POST'])\ndef login():\n"
                           "    return redirect(url_for('notes.show', nid=1))\n\n\n@bp.get('/out')\ndef out():\n"
                           "    return redirect(url_for('.login'))\n",
            "app/notes/__init__.py": "from flask import Blueprint\n\nbp = Blueprint('notes', __name__)\n",
            "app/notes/views.py": "from app.notes import bp\n\n\n@bp.route('/<int:nid>')\ndef show(nid):\n"
                                  "    return 'x', 404\n",
            "api/main.py": "from fastapi import FastAPI\n\napp = FastAPI()\n\n\n@app.get('/items')\ndef items():\n"
                           "    return [], 404\n",
            "templates/nav.html": "<a href=\"{{ url_for('auth.login') }}\">in</a>\n"}
        for rel, text in files.items():
            p = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)
        self.g = graph.build(self.root, concepts.scan(self.root), cache=False)["units"]

    def test_detected_per_file_and_through_the_projects_own_module(self):
        texts, rels = readers._project_texts(self.root)
        act = readers.activate(self.root, texts, rels=rels)
        self.assertEqual(act["flask"]["files"], ["app/__init__.py", "app/auth.py", "app/notes/__init__.py",
                                                 "app/notes/views.py"])
        self.assertIn("app/notes/views.py through the project's own module", act["flask"]["why"])
        self.assertNotIn("entry", self.g["api/main.py:items"])  # (FastAPI's: no Flask facts)
        self.assertNotIn("codes", self.g["api/main.py:items"])

    def test_detected_through_a_chain_of_the_projects_modules(self):
        files = {  # pkg/core imports flask; pkg/__init__ re-exports its bp (1 hop); pkg/api re-exports that (2);
            # pkg/v2 re-exports pkg.api's (3); hop2 and hop3 route on it. cyc/a and cyc/b import each other.
            "pkg/core.py": "from flask import Blueprint\n\nbp = Blueprint('core', __name__, url_prefix='/c')\n",
            "pkg/__init__.py": "from pkg.core import bp\n",
            "pkg/api.py": "from pkg import bp\n",
            "pkg/v2.py": "from .api import bp\n",
            "pkg/hop2.py": "from pkg.api import bp\n\n\n@bp.route('/two')\ndef two():\n    return 'x', 404\n",
            "pkg/hop3.py": "from pkg.v2 import bp\n\n\n@bp.route('/three')\ndef three():\n    return 'x'\n",
            "cyc/a.py": "from cyc.b import x\n\ny = 1\n", "cyc/b.py": "from cyc.a import y\n\nx = 1\n"}
        for rel, text in files.items():
            p = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)
        texts, rels = readers._project_texts(self.root)
        act = readers.activate(self.root, texts, rels=rels)["flask"]
        for rel in ("pkg/core.py", "pkg/__init__.py", "pkg/api.py", "pkg/v2.py", "pkg/hop2.py", "pkg/hop3.py"):
            self.assertIn(rel, act["files"])
        self.assertNotIn("cyc/a.py", act["files"])  # (a cycle of modules that never reach flask: not Flask's)
        g = graph.build(self.root, concepts.scan(self.root), cache=False)["units"]
        self.assertEqual(g["pkg/hop2.py:two"]["entry"]["label"], "GET /c/two")
        self.assertEqual(g["pkg/hop2.py:two"]["codes"], [404])
        self.assertEqual(g["pkg/hop3.py:three"]["entry"]["label"], "GET /c/three")

    def test_blueprint_prefix_from_another_file(self):
        self.assertEqual(self.g["app/notes/views.py:show"]["entry"]["label"], "GET /notes/<int:nid>")
        self.assertEqual(self.g["app/notes/views.py:show"]["codes"], [404])
        self.assertEqual(self.g["app/auth.py:login"]["entry"]["routes"], [[["GET", "POST"], "/auth/login"]])
        self.assertEqual(self.g["app/__init__.py:create_app"]["entry"]["label"], "app factory")

    def test_url_for_resolves_to_the_handler(self):
        self.assertIn("app/notes/views.py:show", self.g["app/auth.py:login"]["refs"])
        self.assertIn("app/auth.py:login", self.g["app/auth.py:out"]["refs"])  # (`.login`: the same blueprint)
        self.assertIn("app/auth.py:login", self.g["templates/nav.html"]["refs"])  # (a template's, by endpoint)
        self.assertEqual(self.g["app/auth.py:login"]["codes"], [302])

    def test_why_names_the_extension(self):
        r = concepts.graph_view(self.root, what="app/notes/views.py", why=True)
        by = {(w["fact"], w["by"]) for w in r["why"]["app/notes/views.py:show"]}
        self.assertIn(("entry [GET /notes/<int:nid>]", "flask"), by)


if __name__ == "__main__":
    unittest.main()
