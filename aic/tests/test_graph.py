import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from aic import cli, compiler, concepts, graph, paths, readers  # noqa: E402
from needs_engine import needs_engine  # noqa: E402

WEB = '''import os

from flask import Blueprint, abort, current_app, g, redirect, render_template, request, session, url_for

import store as db_store
from helpers import Counter
from store import LIMIT, query

bp = Blueprint("auth", __name__, url_prefix="/auth")
CODES = (404, 429)


@bp.route("/login", methods=("GET", "POST"))
def login():
    if query("SELECT n FROM attempts WHERE u = ?") >= LIMIT:
        abort(429)
    try:
        user = db_store.find_user(request.form["u"])
    except KeyError:
        log_failure()
        raise
    if user is None:
        log_failure()
        return render_template("login.html"), 401
    session["uid"] = user
    return redirect(url_for("auth.home"))


@bp.get("/home")
def home():
    c = Counter()
    c.bump()
    return render_template("home.html", key=os.environ.get("API_KEY"), db=current_app.config["DB"])


@bp.route("/n/<int:nid>")
def note(nid):
    abort(404)


def log_failure():
    db_store.execute("INSERT INTO attempts (u) VALUES (?)")


def handle(e):
    return render_template("error.html"), 500


def register(app):
    for code in CODES:
        app.register_error_handler(code, handle)
    app.teardown_appcontext(close)


def close(exc=None):
    g.pop("conn", None)


if __name__ == "__main__":
    register(None)
'''
STORE = '''LIMIT = 5
SCHEMA = "CREATE TABLE attempts (u TEXT)"


def query(sql):
    return 0


def execute(sql):
    return None


def find_user(name):
    return None
'''
HELPERS = '''class Counter:
    def __init__(self):
        self.n = 0

    def bump(self):
        self.add(1)

    def add(self, k):
        self.n += k
'''
TESTS = '''import pytest

import web


@pytest.fixture
def client():
    return None


def test_login(client):
    client.post("/auth/login", data={})


def test_note(client):
    nid = 3
    client.get(f"/auth/n/{nid}?x=1")


def test_unit():
    web.log_failure()
'''
DOC = """app
    log_in // lock after 5 failures
        record
    home
    data
        { u }
"""
FIRST = {"summary": "ok", "concepts": [
    {"line": 1, "code": [], "status": "ok"},
    {"line": 2, "code": ["web.py:login", "store.py:LIMIT"], "tests": ["tests/test_web.py:test_login"], "status": "ok"},
    {"line": 3, "code": ["web.py:log_failure"], "status": "ok"},
    {"line": 4, "code": ["web.py:home", "helpers.py:Counter"], "status": "ok"},
    {"line": 5, "code": [], "status": "ok"},
    {"line": 6, "code": ["store.py:SCHEMA"], "status": "ok"}], "symbols": []}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        for rel, text in (("web.py", WEB), ("store.py", STORE), ("helpers.py", HELPERS),
                          ("tests/test_web.py", TESTS), ("templates/base.html", '<a href="{{ url_for(\'auth.login\') }}">'),
                          ("templates/login.html", '{% extends "base.html" %}\n'),
                          ("templates/home.html", "{% include 'base.html' %}\n"),
                          ("templates/error.html", "oops\n"), (".aic/docs/app.aic", DOC)):
            self.put(rel, text)
        p = mock.patch.object(paths, "attached", lambda r: None)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        self.calls, self.answers = [], []

    def put(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def graph(self):
        return graph.build(self.root, concepts.scan(self.root))

    def fake(self):
        def run(root, sdir, key, model, prompt, schema=None, **kw):
            self.calls.append(prompt)
            return {"structured_output": self.answers.pop(0), "total_cost_usd": 0.01}
        return mock.patch.object(compiler, "run_claude", run)

    def compile(self, answer=None):
        if answer is FIRST:  # every unit answered, so the next compile has nothing left to ask
            answer = dict(FIRST, symbols=[{"id": i, "what": "does " + i, "concepts": []}
                                          for i in concepts.scan(self.root)])
        if answer is not None:
            self.answers.append(answer)
        with self.fake():
            return concepts.compile(self.root, "app")


@needs_engine
class GraphTest(Base):
    def test_entries(self):
        g = self.graph()
        e = {i: g["units"][i]["entry"]["label"] for i in g["entries"]}
        self.assertEqual(e["web.py:login"], "GET,POST /auth/login")  # the blueprint's url_prefix, every method
        self.assertEqual(e["web.py:home"], "GET /auth/home")
        self.assertEqual(e["web.py:note"], "GET /auth/n/<int:nid>")
        # registered in a loop over a module constant: its codes
        self.assertEqual(g["units"]["web.py:handle"]["entry"], {"kind": "error-handler", "codes": [404, 429],
                                                                 "label": "error handler 404,429"})
        self.assertEqual(e["web.py:close"], "hook teardown_appcontext")
        self.assertEqual(e["web.py:__main__"], "python web.py")
        self.assertEqual(e["tests/test_web.py:test_login"], "test test_login")
        self.assertNotIn("tests/test_web.py:client", e)  # a fixture is not a test
        self.assertEqual(g["entries"][:4], ["web.py:home", "web.py:login", "web.py:note", "web.py:handle"])

    def test_calls_imports_self_and_classes(self):
        u = self.graph()["units"]
        login = u["web.py:login"]
        # `from store import query`, `import store as db_store`; an on-error-only call is not a main call
        self.assertEqual(login["calls"], ["store.py:find_user", "store.py:query"])
        self.assertEqual(login["error_calls"], ["web.py:log_failure"])
        self.assertEqual(u["web.py:home"]["calls"], ["helpers.py:Counter", "helpers.py:Counter.__init__",
                                                     "helpers.py:Counter.bump"])  # x = Cls(); x.m()
        self.assertEqual(u["helpers.py:Counter.bump"]["calls"], ["helpers.py:Counter.add"])  # self.m()
        self.assertEqual(u["web.py:log_failure"]["called_by"], ["tests/test_web.py:test_unit", "web.py:login"])
        self.assertEqual(u["web.py:register"]["refs"], ["web.py:close", "web.py:handle"])  # passed, not called

    def test_error_paths_and_codes(self):
        u = self.graph()["units"]
        login = u["web.py:login"]
        self.assertEqual(login["codes"], [302, 401, 429])
        self.assertEqual(login["aborts"], [429])
        self.assertEqual(login["handled_by"], ["web.py:handle"])
        self.assertEqual(u["web.py:note"]["handled_by"], ["web.py:handle"])
        self.assertEqual(u["web.py:handle"]["codes"], [500])

    def test_data(self):
        u = self.graph()["units"]
        self.assertEqual(u["web.py:login"]["uses"], ["store.py:LIMIT"])
        self.assertEqual(u["web.py:login"]["data"], ["session:uid", "table:attempts"])
        self.assertEqual(u["web.py:log_failure"]["data"], ["table:attempts"])
        self.assertEqual(u["store.py:SCHEMA"]["data"], ["table:attempts"])
        self.assertEqual(u["web.py:home"]["data"], ["config:DB", "env:API_KEY"])
        self.assertEqual(u["web.py:close"]["data"], ["g:conn"])
        self.assertEqual(u["web.py:register"]["uses"], ["web.py:CODES"])
        self.assertNotIn("uses", u["web.py:note"])  # (bp is the framework's object: no shared data)

    def test_templates_and_refs(self):
        u = self.graph()["units"]
        self.assertEqual(u["web.py:login"]["refs"], ["templates/login.html", "web.py:home"])  # url_for("auth.home")
        self.assertEqual(u["templates/login.html"]["uses"], ["templates/base.html"])  # {% extends %}: a use
        self.assertEqual(u["templates/home.html"]["refs"], ["templates/base.html"])  # {% include %}
        self.assertEqual(u["templates/base.html"]["refs"], ["web.py:login"])

    def test_tests_and_reach(self):
        u = self.graph()["units"]
        self.assertEqual(u["tests/test_web.py:test_login"]["calls"], ["tests/test_web.py:client", "web.py:login"])
        self.assertEqual(u["tests/test_web.py:test_note"]["calls"], ["tests/test_web.py:client", "web.py:note"])
        g = self.graph()
        self.assertEqual(graph.exercises(g, "tests/test_web.py:test_login"), {"web.py:login": 1})
        self.assertEqual(u["store.py:find_user"]["reached_from"], {"web.py:login": 1})  # (tests: tests_reaching)
        self.assertEqual(graph.tests_reaching(g, ["store.py:find_user"]), {"tests/test_web.py:test_login": 2})
        self.assertEqual(graph.tests_reaching(g, ["web.py:log_failure", "web.py:note"]),
                         {"tests/test_web.py:test_login": 2, "tests/test_web.py:test_note": 1,
                          "tests/test_web.py:test_unit": 1})
        self.assertEqual(u["templates/base.html"]["reached_from"]["web.py:login"], 2)
        # a link or a registration is not a run: nothing enters another entry through a reference
        self.assertEqual(sorted(u["web.py:home"]["reached_from"]), ["web.py:home"])
        self.assertEqual(sorted(u["web.py:handle"]["reached_from"]), ["web.py:handle"])

    def test_facts_line(self):
        g = self.graph()
        line = graph.facts_line(g, "web.py:login")
        self.assertTrue(line.startswith("[GET,POST /auth/login]; calls store.py:find_user, store.py:query; "
                                        "on error calls log_failure; codes 302, 401, 429 (abort); "), line)
        self.assertEqual(graph.facts_line(g, "store.py:find_user"),
                         "called by web.py:login; reached from GET,POST /auth/login")
        self.assertEqual(graph.facts_line(g, "store.py:find_user", shown={"web.py:login"}),
                         "reached from GET,POST /auth/login")

    def test_cached_by_file_hash(self):  # (the engine's answer is cached, keyed by every file's hash; templates'
        # facts in graph.json, by each file's)
        g = self.graph()
        with mock.patch.object(readers, "run", side_effect=AssertionError("re-read")), \
                mock.patch.object(graph, "facts", side_effect=AssertionError("re-parsed")):
            self.assertEqual(self.graph(), g)  # nothing changed: every file's facts from the caches
        self.put("store.py", STORE.replace("LIMIT = 5", "LIMIT = 3"))
        seen, facts = [], []
        run, real = readers.run, graph.facts
        with mock.patch.object(readers, "run", lambda req: seen.append(sorted(req["files"])) or run(req)), \
                mock.patch.object(graph, "facts", lambda rel, text: facts.append(rel) or real(rel, text)):
            self.graph()
        self.assertEqual(len(seen), 1)
        self.assertIn("store.py", seen[0])
        self.assertEqual(facts, ["store.py"])  # (a Python file: no facts of graph.py's own)

    def test_a_broken_file_is_a_leaf(self):
        self.put("broken.py", "def (:\n")
        g = self.graph()
        self.assertEqual(g["units"]["broken.py"], {})


@needs_engine
class ConceptGraphTest(Base):
    def test_prompts_carry_graph_facts(self):
        self.compile(FIRST)
        p = self.calls[0]
        self.assertIn("web.py:login  web.py:13-26  [GET,POST /auth/login] (new or changed", p)  # CODE INDEX
        self.assertIn("### web.py:login (web.py:13-26)\ngraph: [GET,POST /auth/login]; calls store.py:find_user", p)
        self.assertNotIn("tests/test_web.py", p)  # tests are neither sent nor mapped: the graph finds them
        self.assertNotIn('"tests"', json.dumps(concepts.CONCEPTS_SCHEMA))
        r = concepts.find(self.root, "app", "where is login", dry=True)
        self.assertIn("web.py:login [GET,POST /auth/login]: ", r["prompt"])

    def test_touch(self):
        self.compile(FIRST)
        r = concepts.touch(self.root, "app", "log_in")
        self.assertEqual([(e["label"], e["hops"]) for e in r["entries"]], [("GET,POST /auth/login", 0)])
        self.assertEqual(r["error_calls"], [{"from": "web.py:login", "to": "web.py:log_failure"}])
        self.assertIn({"code": 429, "unit": "web.py:login", "abort": True, "handled_by": ["web.py:handle"]},
                      r["codes"])
        self.assertEqual([t["id"] for t in r["templates"]], ["templates/login.html", "templates/base.html"])
        tab = next(d for d in r["data"] if d["symbol"] == "table:attempts")
        self.assertEqual(tab["shared"], [{"line": 6, "key": "app/data/{ u }", "units": ["store.py:SCHEMA"]}])
        # its tests: every test that reaches its code, nearest first (no model mapping)
        self.assertEqual([(t["id"], t["hops"]) for t in r["tests"]],
                         [("tests/test_web.py:test_login", 1), ("tests/test_web.py:test_unit", 1)])
        text = concepts.touch_text(r)
        self.assertIn("reached from:\n  GET,POST /auth/login  web.py:login (its code)", text)
        self.assertIn("  429  abort in web.py:login, handled by web.py:handle", text)
        self.assertIn("on error paths:\n  web.py:login -> web.py:log_failure", text)
        self.assertIn("tests:\n  tests/test_web.py:11-12  test_login\n  tests/test_web.py:20-21  test_unit", text)
        idx = concepts.load_index(self.root, "app")  # the index's tests: the graph's too
        self.assertEqual(next(c for c in idx["concepts"] if c["line"] == 3)["tests"],
                         ["tests/test_web.py:test_unit", "tests/test_web.py:test_login"])
        rec = concepts.touch(self.root, "app", "record")
        self.assertEqual(rec["callers"], [{"id": "web.py:login", "calls": ["web.py:log_failure"],
                                           "concepts": [{"line": 2, "key": "app/log_in"}], "guessed": []}])
        self.assertIn("called from outside it:\n  web.py:login -> web.py:log_failure  (L2 app/log_in)",
                      concepts.touch_text(rec))

    def test_graph_change_reasks_concepts_not_units(self):
        self.compile(FIRST)
        self.assertEqual(self.compile()["index"]["calls"], 0)
        # a new url prefix: the routes' code is the same, their entry is not
        self.put("web.py", WEB.replace('url_prefix="/auth"', 'url_prefix="/v2"'))
        d = self.compile({"summary": "", "concepts": [], "symbols": []})
        self.assertEqual(d["index"]["asked"]["code"], ["web.py:bp"])
        self.assertEqual(d["index"]["asked"]["concepts"], ["app/log_in", "app/home"])
        self.assertIn("graph: [GET,POST /v2/login]", self.calls[-1])

    def test_an_index_from_before_the_graph_asks_nothing(self):
        self.compile(FIRST)
        p = concepts.index_path(self.root, "app")
        idx = paths.read_json(p)
        for s in idx["symbols"]:
            s.pop("graph", None)
        paths.write_json(p, idx)
        self.assertEqual(self.compile()["index"]["calls"], 0)

    def test_cli(self):
        self.compile(FIRST)

        def run(*argv):
            out = io.StringIO()
            with mock.patch.object(paths, "find_root", lambda *a: self.root), mock.patch("sys.stdout", out):
                rc = cli.main(list(argv))
            return rc, out.getvalue()

        rc, out = run("graph")
        self.assertIn("route          GET,POST /auth/login", out)
        self.assertIn("test           3 test functions", out)
        rc, out = run("graph", "--unit", "web.py:login")
        self.assertTrue(out.startswith("web.py:login  [GET,POST /auth/login]\n  calls:"), out)
        rc, out = run("graph", "--concept", "log_in", "--json")
        self.assertEqual(sorted(json.loads(out)["units"]), ["store.py:LIMIT", "web.py:log_failure", "web.py:login"])
        rc, out = run("graph", "--unit", "nothing")
        self.assertEqual(rc, 1)



@needs_engine
class ReviewFixesTest(unittest.TestCase):
    """The review of the graph: one small project per case."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def build(self, files):
        for rel, text in files.items():
            p = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)
        return graph.build(self.root, concepts.scan(self.root))["units"]

    def test_a_function_import_beats_a_module_def(self):
        u = self.build({"app.py": "def helper():\n    pass\n\n\ndef g():\n    from b import helper\n    helper()\n",
                        "b.py": "def helper():\n    pass\n"})
        self.assertEqual(u["app.py:g"]["calls"], ["b.py:helper"])

    def test_the_last_binding_wins(self):
        u = self.build({"a.py": "def f():\n    pass\n", "b.py": "def f():\n    pass\n",
                        "stars.py": "from a import *\nfrom b import *\n\n\ndef use():\n    f()\n",
                        "late_star.py": "from a import f\nfrom b import *\n\n\ndef use():\n    f()\n",
                        "late_name.py": "from b import *\nfrom a import f\n\n\ndef use():\n    f()\n",
                        "late_def.py": "from a import f\n\n\ndef f():\n    pass\n\n\ndef use():\n    f()\n"})
        self.assertEqual(u["stars.py:use"]["calls"], ["b.py:f"])
        self.assertEqual(u["late_star.py:use"]["calls"], ["b.py:f"])
        self.assertEqual(u["late_name.py:use"]["calls"], ["a.py:f"])
        self.assertEqual(u["late_def.py:use"]["calls"], ["late_def.py:f"])

    def test_imports_in_module_level_blocks(self):
        u = self.build({"b.py": "def helper():\n    pass\n",
                        "app.py": "try:\n    from b import helper\nexcept ImportError:\n    pass\n\n\n"
                                  "def g():\n    helper()\n"})
        self.assertEqual(u["app.py:g"]["calls"], ["b.py:helper"])

    def test_a_module_name_read_through_attributes(self):
        u = self.build({"app.py": "REGISTRY = object()\n\n\ndef f():\n    return REGISTRY.store.get('x')\n"})
        self.assertEqual(u["app.py:f"]["uses"], ["app.py:REGISTRY"])

    def test_guesses_are_marked_and_never_generic(self):
        u = self.build({"m.py": "class Repo:\n    def save(self):\n        pass\n\n    def frobnicate(self):\n"
                                "        pass\n",
                        "app.py": "import m\n\n\ndef f(x):\n    x.save()\n    x.frobnicate()\n"})
        self.assertEqual(u["app.py:f"]["calls"], ["m.py:Repo.frobnicate"])
        self.assertEqual(u["app.py:f"]["guessed"], ["m.py:Repo.frobnicate"])

    def test_a_use_reached_again_by_a_call_is_walked(self):
        u = self.build({"app.py": "from flask import Flask\n\napp = Flask(__name__)\n\n\ndef build():\n    pass\n\n\n"
                                  "X = build()\n\n\n@app.route('/r')\ndef r():\n    h()\n    return X\n\n\n"
                                  "def h():\n    X()\n"})
        self.assertEqual(u["app.py:build"]["reached_from"], {"app.py:r": 2})  # (was: never, X a leaf)

    def test_a_malformed_cache_is_ignored(self):
        files = {"a.py": "def f():\n    pass\n"}
        self.build(files)
        h = __import__("hashlib").sha1(files["a.py"].encode()).hexdigest()
        for bad in ([1], {"version": graph.signature(), "files": [1]},
                    {"version": graph.signature(), "files": {"a.py": {"hash": h, "facts": [1]}}}):
            paths.write_json(graph.cache_path(self.root), bad)
            self.assertIn("a.py:f", self.build({}))

    def test_scripts_subcommands_and_routes_in_a_factory(self):
        u = self.build({
            "bin/tool": "#!/usr/bin/env python3\nimport cli\n\ncli.main()\n",
            "cli.py": "import argparse\n\n\ndef main():\n    p = argparse.ArgumentParser()\n"
                      "    sub = p.add_subparsers(dest='cmd')\n    sub.add_parser('init')\n    sub.add_parser('run')\n",
            "app.py": "from flask import Flask\n\n\ndef create_app():\n    app = Flask(__name__)\n\n"
                      "    @app.route('/ping', methods=['POST'])\n    def ping():\n        return 'ok'\n\n    return app\n",
            "tests/test_app.py": "def test_ping(client):\n    client.post('/ping')\n"})
        self.assertEqual(u["bin/tool:<module>"]["entry"]["label"], "run bin/tool")
        self.assertEqual(u["bin/tool:<module>"]["calls"], ["cli.py:main"])
        self.assertEqual(u["cli.py:main"]["entry"]["label"], "commands init, run")
        self.assertEqual(u["app.py:create_app"]["entry"]["label"], "app factory; POST /ping")
        self.assertEqual(u["tests/test_app.py:test_ping"]["calls"], ["app.py:create_app"])


@needs_engine
class GraphVersionTest(Base):
    def test_another_graph_reader_asks_nothing(self):
        self.compile(FIRST)
        p = concepts.index_path(self.root, "app")
        idx = paths.read_json(p)
        self.assertEqual(idx["graph_version"], graph.signature(self.root))
        idx["graph_version"] = "1-old"
        for x in idx["symbols"]:
            x["graph"] = "stale"  # what an older reader hashed
        paths.write_json(p, idx)
        self.assertEqual(self.compile()["index"]["calls"], 0)  # a new baseline, nothing asked
        idx = paths.read_json(p)
        self.assertEqual(idx["graph_version"], graph.signature(self.root))
        self.assertNotIn("stale", [x["graph"] for x in idx["symbols"]])

    def test_usage_gets_what_the_call_covers(self):
        seen = []

        def run(root, sdir, key, model, prompt, schema=None, **kw):
            seen.append(kw.get("usage_extra"))
            return {"structured_output": dict(FIRST, symbols=[]), "total_cost_usd": 0.01}
        with mock.patch.object(compiler, "run_claude", run):
            concepts.compile(self.root, "app")
        self.assertEqual(seen[0]["concepts"], 6)
        self.assertEqual(seen[0]["files"]["web.py"], 10)
        self.assertEqual(seen[0]["units"], sum(seen[0]["files"].values()))
        self.assertNotIn("tests/test_web.py", seen[0]["files"])


if __name__ == "__main__":
    unittest.main()
