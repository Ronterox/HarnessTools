import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from aic import cli, compiler, concepts, docs, fixes, paths, prompts  # noqa: E402

DOC = """server_app
    log_in // lock after 5 failures
        count_failures
            // per user
    lock_screen
    export_notes // to come
        { title, body }
"""
SERVER = '''LIMIT = 5


@route("/login")
def login(user, pw):
    if failures(user) >= LIMIT:
        return 429
    return 200


def failures(user):
    return 0


def health():
    return "ok"
'''
TEST = 'from server import login\n\n\ndef test_login():\n    assert login("a", "b") == 200\n'
FIRST = {
    "summary": "matches, export to build",
    "concepts": [
        {"line": 1, "code": [], "status": "ok"},
        {"line": 2, "code": ["server.py:login", "server.py:LIMIT"], "tests": ["tests/test_server.py:test_login"],
         "status": "ok"},
        {"line": 3, "code": ["server.py:failures"], "status": "ok"},
        {"line": 5, "code": ["server.py:login", "nope.py:x", "tests/test_server.py:test_login"], "status": "ok"},
        {"line": 6, "code": [], "status": "to-build", "message": "nothing exports notes"},
        {"line": 7, "code": [], "status": "to-build", "message": "no export shape"},
    ],
    "symbols": [
        {"id": "server.py:LIMIT", "what": "the failure limit", "concepts": [2]},
        {"id": "server.py:login", "what": "logs in", "concepts": [2, 5]},
        {"id": "server.py:failures", "what": "counts failures", "concepts": [3]},
        {"id": "server.py:health", "what": "says ok", "concepts": []},
        {"id": "tests/test_server.py:test_login", "what": "login works", "concepts": [2]},
    ],
}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.put(".aic/docs/app.aic", DOC)
        self.put("server.py", SERVER)
        self.put("tests/test_server.py", TEST)
        self.calls = []
        self.answers = []
        p = mock.patch.object(paths, "attached", lambda r: None)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def fake(self):
        def run(root, sdir, key, model, prompt, schema=None, **kw):
            self.calls.append({"prompt": prompt, "key": key, "fresh": kw.get("fresh"), "sdir": sdir})
            return {"structured_output": self.answers.pop(0), "total_cost_usd": 0.01}
        return mock.patch.object(compiler, "run_claude", run)

    def compile(self, answer=None):
        if answer is not None:
            self.answers.append(answer)
        with self.fake():
            return concepts.compile(self.root, "app")


class TreeTest(unittest.TestCase):
    def test_indentation_notes_and_keys(self):
        nodes = concepts.tree(DOC + "    log_in\n")
        self.assertEqual([(n["line"], n["depth"], n["name"]) for n in nodes],
                         [(1, 0, "server_app"), (2, 1, "log_in"), (3, 2, "count_failures"), (5, 1, "lock_screen"),
                          (6, 1, "export_notes"), (7, 2, "{ title, body }"), (8, 1, "log_in")])
        self.assertEqual(nodes[2]["note"], "per user")  # a `//` line is its parent's note, not a concept
        self.assertEqual(nodes[1]["key"], "server_app/log_in")
        self.assertEqual(nodes[-1]["key"], "server_app/log_in#2")
        self.assertEqual(nodes[0]["children"], ["server_app/log_in", "server_app/lock_screen",
                                                "server_app/export_notes", "server_app/log_in#2"])

    def test_find_node(self):
        nodes = concepts.tree(DOC)
        self.assertEqual(concepts.find_node(nodes, "4")["name"], "count_failures")  # a note line: its concept
        self.assertEqual(concepts.find_node(nodes, "log_in/count_failures")["line"], 3)
        self.assertEqual(concepts.find_node(nodes, "export_notes")["line"], 6)
        with self.assertRaises(docs.DocError) as cm:
            concepts.find_node(concepts.tree(DOC + "    other\n        count_failures\n"), "count_failures")
        self.assertIn("names 2 concepts", str(cm.exception))
        with self.assertRaises(docs.DocError):
            concepts.find_node(nodes, "nothing")

    def test_a_marker_line_is_just_text(self):
        self.assertEqual(concepts.tree("<!-- aic: compile -->\napp\n")[0]["line"], 1)


class ScanTest(Base):
    def test_units(self):
        self.put(".env", "KEY=secret\n")
        self.put("templates/page.html", "<p>hi</p>\n")
        with open(os.path.join(self.root, "blob.bin"), "wb") as f:
            f.write(b"\0\1\2")
        u = concepts.scan(self.root)
        self.assertEqual(sorted(u), ["server.py:LIMIT", "server.py:failures", "server.py:health", "server.py:login",
                                     "templates/page.html", "tests/test_server.py:test_login"])
        self.assertEqual((u["server.py:login"]["start"], u["server.py:login"]["end"]), (4, 8))  # with its decorator
        self.assertTrue(u["tests/test_server.py:test_login"]["test"])
        self.assertEqual(u["templates/page.html"]["kind"], "file")


class CompileTest(Base):
    def test_first_then_nothing_then_only_what_changed(self):
        d = self.compile(FIRST)
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(self.calls[0]["fresh"])
        self.assertIn("def failures", self.calls[0]["prompt"])
        self.assertEqual(len(d["index"]["asked"]["concepts"]), 6)
        kinds = sorted((it["kind"], it["severity"], it["file"], it["line"]) for it in d["items"])
        self.assertEqual(kinds, [("mismatch", "info", "doc", 6), ("mismatch", "info", "doc", 7),
                                 ("unspecified", "warning", "server.py", 15)])
        self.assertTrue(any(it["message"].startswith("to build: nothing exports") for it in d["items"]))
        # written where the editor reads diagnostics (no worker: .aic/concepts/)
        on_disk = paths.read_json(os.path.join(self.root, ".aic/concepts/diagnostics.app.json"))
        self.assertEqual(on_disk["items"], d["items"])
        idx = concepts.load_index(self.root, "app")
        c5 = next(c for c in idx["concepts"] if c["line"] == 5)
        self.assertEqual(c5["code"], ["server.py:login"])  # unknown ids and tests dropped from code

        d2 = self.compile()  # nothing changed: no model call, same report
        self.assertEqual((len(self.calls), d2["index"]["calls"]), (1, 0))
        self.assertEqual(d2["items"], d["items"])

        self.put("server.py", SERVER.replace("LIMIT = 5", "LIMIT = 3"))
        d3 = self.compile({"summary": "limit drifted", "concepts": [
            {"line": 2, "code": ["server.py:login", "server.py:LIMIT"], "status": "mismatch",
             "message": "note says 5, LIMIT is 3"}],
            "symbols": [{"id": "server.py:LIMIT", "what": "the failure limit", "concepts": [2]}]})
        p = self.calls[-1]["prompt"]
        # the concept whose code changed, and the to-build ones (new code may be what they wait for)
        self.assertIn("Concepts (doc lines): L2 L6 L7\n", p)
        self.assertIn("LIMIT = 3", p)
        self.assertNotIn("def failures", p)  # unchanged code is not sent again
        self.assertIn(("mismatch", "error", 2), [(it["kind"], it["severity"], it["line"]) for it in d3["items"]])
        idx = concepts.load_index(self.root, "app")
        c2 = next(c for c in idx["concepts"] if c["line"] == 2)
        self.assertEqual(c2["tests"], ["tests/test_server.py:test_login"])  # kept from the symbol side

    def test_unanswered_is_asked_again(self):
        self.compile(dict(FIRST, concepts=FIRST["concepts"][:-1],
                          symbols=[x for x in FIRST["symbols"] if x["id"] != "server.py:health"]))
        self.answers.append({"summary": "", "concepts": [], "symbols": []})
        with self.fake():
            d = concepts.compile(self.root, "app")
        self.assertEqual(d["index"]["asked"], {"concepts": ["server_app/export_notes",
                                                            "server_app/export_notes/{ title, body }"],
                                               "code": ["server.py:health"]})
        for _ in range(concepts.MAX_TRIES - 1):  # never answered: asked again, up to MAX_TRIES times in all
            self.answers.append({"summary": "", "concepts": [], "symbols": []})
            with self.fake():
                d = concepts.compile(self.root, "app")
        self.assertEqual(len(self.calls), 1 + concepts.MAX_TRIES)
        d = self.compile()
        self.assertEqual(d["index"]["calls"], 0)  # then no more: no change, no call

    def test_deleting_children_asks_the_parent(self):
        self.compile(FIRST)
        self.put(".aic/docs/app.aic", DOC.replace("        count_failures\n            // per user\n", ""))
        self.answers.append({"summary": "", "concepts": [
            {"line": 2, "code": ["server.py:login", "server.py:LIMIT", "server.py:failures"], "status": "ok"}],
            "symbols": []})
        with self.fake():
            d = concepts.compile(self.root, "app")
        self.assertEqual(d["index"]["asked"]["concepts"], ["server_app/log_in"])
        self.assertNotIn("server.py:failures", [it["message"].split()[3] for it in d["items"]
                                                if it["kind"] == "unspecified"])


class ReadTest(Base):
    def setUp(self):
        super().setUp()
        self.compile(FIRST)

    def test_touch(self):
        r = concepts.touch(self.root, "app", "log_in")
        self.assertEqual([s["id"] for s in r["code"]], ["server.py:login", "server.py:LIMIT", "server.py:failures"])
        self.assertEqual([(s["key"], s["code"]) for s in r["shared"]], [("server_app/lock_screen", ["server.py:login"])])
        self.assertEqual([s["id"] for s in r["tests"]], ["tests/test_server.py:test_login"])
        self.assertIn("shares code with:\n  L5 server_app/lock_screen  via server.py:login", concepts.touch_text(r))
        # ancestors are not "sharing": they contain it
        self.assertEqual(concepts.touch(self.root, "app", "count_failures")["shared"], [])

    def test_find(self):
        self.answers.append({"matches": [{"line": 3, "why": "counts them"}, {"line": 99, "why": "x"},
                                         {"line": 3, "why": "again"}]})
        with self.fake():
            r = concepts.find(self.root, "app", "where are failed logins counted")
        self.assertIn("count_failures  // per user  [code: server.py:failures]", self.calls[-1]["prompt"])
        self.assertIn("== QUESTION ==\nwhere are failed logins counted", self.calls[-1]["prompt"])
        self.assertEqual([(m["line"], m["why"], [s["id"] for s in m["code"]]) for m in r["matches"]],
                         [(3, "counts them", ["server.py:failures"])])
        self.assertIn("1. L3 server_app/log_in/count_failures — counts them\n     server.py:11-12 failures",
                      concepts.find_text(r))

    def test_expand(self):
        self.answers.append({"why": "w", "children": [{"text": "read_attempts // last 10 min", "more": False},
                                                      {"text": "{ user, at }", "more": True}]})
        with self.fake():
            r = concepts.expand(self.root, "app", "count_failures")
        self.assertIn("def failures", self.calls[-1]["prompt"])
        (f,) = r["fixes"]
        (e,) = f["edits"]
        self.assertEqual(e["line"], 4)  # after the branch, its trailing note line included
        self.assertTrue(e["new"].endswith("// per user\n            read_attempts // last 10 min\n"
                                          "            { user, at } >"))
        self.assertEqual(docs.read(self.root, "app"), DOC)  # a proposal: the doc is never written
        with self.assertRaises(docs.DocError) as cm:
            concepts.expand(self.root, "app", "export_notes")
        self.assertIn("to build", str(cm.exception))

    def test_build_prompt_without_a_worker(self):
        r = prompts.render(self.root, None, "build", "app", 6, 6)
        b = r["body"]
        self.assertIn("Concept: server_app > export_notes   (concept doc `app`, line 6)", b)
        self.assertIn("    export_notes // to come\n        { title, body }", b)
        self.assertIn("Last compile: to-build — nothing exports notes", b)
        self.assertIn("- sibling log_in // lock after 5 failures (line 2): server.py:4-8 (login), server.py:1-1 (LIMIT)", b)
        self.assertIn("What it will touch (it has no code yet, so its parent's):", b)
        self.assertIn("- tests: test_login", b)
        self.assertTrue(r["header"].startswith("[aic] Please build this concept"))
        self.assertIn("update its command in my start file; else leave start alone", r["header"])
        self.assertIn("If there is no `start` file yet and this adds something runnable, create one.", b)
        self.assertNotIn("leave `start` alone", b)  # (the header says when; the body doesn't repeat it)
        self.assertIn(prompts.START_RULES, b)
        self.put(".aic/docs/plain.md", "<!-- aic: compile -->\nexport_notes\n")
        with self.assertRaises(prompts.PromptError) as cm:
            prompts.render(self.root, None, "build", "plain", 2, 2)
        self.assertIn("{{concept}} is empty", str(cm.exception))


class ReviewTest(Base):
    """The review's cases: to-build -> ok, identity, inventory, queueing, names."""

    def test_to_build_becomes_ok_when_its_code_is_written(self):
        self.compile(FIRST)
        self.put("server.py", SERVER + "\n\ndef export():\n    return []\n")
        # the model maps the new unit but leaves the concept out: it is asked (to-build + new code), and its
        # code changed without an answer, so the next compile asks it again
        d = self.compile({"summary": "", "concepts": [{"line": 7, "code": [], "status": "to-build"}], "symbols": [
            {"id": "server.py:export", "what": "exports notes", "concepts": [6]}]})
        self.assertIn("server_app/export_notes", d["index"]["asked"]["concepts"])
        c6 = next(c for c in concepts.load_index(self.root, "app")["concepts"] if c["line"] == 6)
        self.assertEqual((c6["code"], c6["hash"]), (["server.py:export"], None))
        d = self.compile({"summary": "", "concepts": [{"line": 6, "code": ["server.py:export"], "status": "ok"}],
                          "symbols": []})
        self.assertEqual(d["index"]["asked"]["concepts"], ["server_app/export_notes"])
        self.assertNotIn(6, [it["line"] for it in d["items"]])
        self.assertEqual(self.compile()["index"]["calls"], 0)

    def test_identity_survives_inserts_and_punctuation(self):
        self.put(".aic/docs/app.aic", "app\n    add note\n    add tag\n")
        self.compile({"summary": "", "concepts": [
            {"line": 1, "code": [], "status": "ok"}, {"line": 2, "code": ["server.py:login"], "status": "ok"},
            {"line": 3, "code": ["server.py:failures"], "status": "ok"}], "symbols": [
            {"id": i, "what": "w", "concepts": []} for i in concepts.scan(self.root)]})
        self.put(".aic/docs/app.aic", "app:\n    add folder\n    add note\n    add tag\n")
        d = self.compile({"summary": "", "concepts": [], "symbols": []})
        # `app` -> `app:` is an edit (re-asked: its line changed); `add folder` is new; the others moved
        self.assertEqual(d["index"]["asked"]["concepts"], ["app", "app/add", "app/add#2", "app/add#3"])
        p = self.calls[-1]["prompt"]
        self.assertIn("server.py:login  server.py:4-8  w  -> L3", p)  # where `add note` is now, not L2
        self.assertIn("server.py:failures  server.py:11-12  w  -> L4", p)
        idx = concepts.load_index(self.root, "app")
        self.assertEqual([(c["text"], c["code"]) for c in idx["concepts"]],
                         [("app:", []), ("add folder", []), ("add note", ["server.py:login"]),
                          ("add tag", ["server.py:failures"])])
        self.assertEqual(concepts.tree("app:\n")[0]["key"], "app")

    def test_key_fallback_needs_the_same_siblings(self):
        old = concepts.tree("app\n    add note\n    add tag\n")
        for n in old:
            n["code"] = [n["text"]]
        # a sibling inserted above, the next one renamed: the new `add folder` must not take `add note`'s code
        now = concepts.tree("app\n    add folder\n    add notes\n    add tag\n")
        got = {k: e["text"] for k, e in concepts.match(now, old).items()}
        self.assertEqual(got, {"app": "app", "app/add#3": "add tag"})
        # the same siblings, one renamed: an edit of that one
        now = concepts.tree("app\n    add notes\n    add tag\n")
        got = {k: e["text"] for k, e in concepts.match(now, old).items()}
        self.assertEqual(got, {"app": "app", "app/add": "add note", "app/add#2": "add tag"})

    def test_parent_note_reasks_children(self):
        self.compile(FIRST)
        self.put(".aic/docs/app.aic", DOC.replace("log_in // lock after 5 failures", "log_in // lock after 3 failures"))
        d = self.compile({"summary": "", "concepts": [], "symbols": []})
        self.assertEqual(d["index"]["asked"]["concepts"], ["server_app/log_in", "server_app/log_in/count_failures"])
        p = self.calls[-1]["prompt"]  # no code changed, yet the asked concepts' code is there to check them against
        self.assertIn("Unchanged code the concepts above map to now (3 units", p)
        self.assertIn("LIMIT = 5", p)
        self.assertNotIn("def health", p)

    def test_inventory(self):
        self.put("mod.py", "\"doc\"\nimport os\nx = 1\napp.register(bp)\ntry:\n    import y\nexcept ImportError:\n"
                           "    y = None\na, b = 1, 2\n\n\ndef g(a: int): ...\ndef g(a):\n    return a\nx = 2\n")
        u = concepts.scan(self.root)
        x = u["mod.py:x"]  # both `x =`: one unit, in two pieces that keep their own lines
        self.assertEqual(([p[:2] for p in x["pieces"]], x["start"], x["end"]), ([(3, 3), (15, 15)], 3, 3))
        self.assertEqual(concepts.span(x)["pieces"], [[3, 3], [15, 15]])
        self.assertEqual([p[:2] for p in u["mod.py:g"]["pieces"]], [(12, 12), (13, 14)])
        m = u["mod.py:<module>"]
        self.assertEqual(([p[:2] for p in m["pieces"]], m["kind"]), ([(4, 4), (5, 8), (9, 9)], "module"))
        self.assertIn("app.register(bp)", m["src"])
        self.assertNotIn("import os", m["src"])

    def test_pieces_print_with_their_own_lines(self):
        self.put("m.py", "x = 1\n\ndef f():\n    pass\n\nx = 2\n")
        x = concepts.scan(self.root)["m.py:x"]
        self.assertEqual((x["start"], x["end"]), (1, 1))  # gd/touch select `x = 1`, not `f` too
        self.assertEqual(concepts._source(x), "### m.py:x (m.py:1-1, 6-6)\n```\n    1| x = 1\n    …\n    6| x = 2\n```")
        self.assertNotIn("pieces", concepts.span(concepts.scan(self.root)["m.py:f"]))

    def test_git_listing(self):
        if subprocess.run(["git", "init", "-q", self.root], capture_output=True).returncode != 0:
            self.skipTest("no git")
        self.put(".gitignore", "build.py\n")
        self.put("build.py", "def gen():\n    pass\n")
        self.put("vendor/.cache/x.py", "def y():\n    pass\n")
        u = concepts.scan(self.root)
        self.assertIn("server.py:login", u)  # untracked files count
        self.assertFalse([i for i in u if i.startswith(("build.py", "vendor/"))])

    def test_diagnostics_always_in_concepts_dir(self):
        with mock.patch.object(paths, "attached", lambda r: "S1"):
            self.compile(FIRST)
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".aic/concepts/diagnostics.app.json")))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".aic/sessions/S1/diagnostics.app.json")))

    def test_a_compile_during_a_compile_is_queued(self):
        runs, inner = [], []
        real = concepts._compile_once

        def once(root, doc):
            runs.append(concepts.compiling(root))
            if len(runs) == 1:  # another compile of this doc starts meanwhile: it queues and returns
                inner.append(concepts.compile(root, doc))
            return real(root, doc)
        self.answers.append(FIRST)
        with self.fake(), mock.patch.object(concepts, "_compile_once", once):
            d = concepts.compile(self.root, "app")
        self.assertEqual((inner, runs), ([None], [True, True]))  # queued, then run here once more
        self.assertEqual(d["index"]["calls"], 0)
        self.assertFalse(concepts.compiling(self.root))

    def test_queued_concept_doc_is_compiled_as_one(self):
        self.put(".aic/docs/spec.md", "<!-- aic: compile -->\nx\n")
        paths.write_text(os.path.join(self.root, ".aic/sessions/S1/compile.again"), json.dumps(["app"]))
        done = []
        sdir = os.path.join(self.root, ".aic/sessions/S1")

        def concept_compile(r, d):
            done.append(("concepts", d, compiler.compiling(sdir)))
            raise compiler.CompilerError("model down")
        with mock.patch.object(compiler, "_compile_once", lambda r, sid, d: done.append(("spec", d)) or {}), \
                mock.patch.object(concepts, "compile", concept_compile):
            compiler.compile_spec(self.root, "S1", "spec")
        # after the session's compile lock is released (normal compiles never queue behind it)
        self.assertEqual(done, [("spec", "spec"), ("concepts", "app", False)])
        # its error goes where its diagnostics live, not into the worker's session
        err = paths.read_json(os.path.join(self.root, ".aic/concepts/diagnostics.app.json"))
        self.assertEqual(err["error"], "model down")
        self.assertFalse(os.path.exists(os.path.join(sdir, "diagnostics.app.json")))

    def test_digit_names_and_explicit_lines(self):
        nodes = concepts.tree("errors\n    404 // not found page\n    500\n")
        self.assertEqual(concepts.find_node(nodes, "404")["name"], "404")
        self.assertEqual(concepts.find_node(nodes, "L3")["name"], "500")
        self.assertEqual(concepts.find_node(nodes, "2")["name"], "404")  # no concept named 2: a line
        self.assertEqual(concepts.find_node(nodes, 1)["name"], "errors")

    def test_brief_keeps_trailing_note_lines(self):
        self.compile(FIRST)
        b = concepts.brief(self.root, "app", 2)
        self.assertIn("    log_in // lock after 5 failures\n        count_failures\n            // per user\n", b)

    def test_new_doc_never_replaces_one_made_meanwhile(self):
        def run(root, sdir, key, model, prompt, schema=None, **kw):
            self.put(".aic/docs/mine.md", "mine\n")
            return {"structured_output": {"tree": "app\n"}}
        with mock.patch.object(compiler, "run_claude", run):
            with self.assertRaises(docs.DocError):
                concepts.new_doc(self.root, "mine")
        self.assertEqual(docs.read(self.root, "mine"), "mine\n")

    def test_render_diagnostics_of_a_concept_doc(self):
        self.compile(FIRST)
        self.put(".aic/prompts/diag.md", "---\nheader: \"Look at these\"\n---\n{{diagnostics}}\n")
        b = prompts.render(self.root, None, "diag", "app")["body"]
        self.assertIn("- [mismatch] doc:6 to build: nothing exports notes", b)



class NewDocTest(Base):
    def test_writes_once(self):
        self.answers.append({"tree": "my_app\n    do_it\n"})
        with self.fake():
            p = concepts.new_doc(self.root, "mine")
        self.assertEqual(os.path.relpath(p, self.root), ".aic/docs/mine.aic")
        self.assertEqual(paths.read_text(p), "my_app\n    do_it\n")
        self.assertNotIn("test_login", self.calls[-1]["prompt"])  # tests are left out of the outline
        with self.assertRaises(docs.DocError):
            concepts.new_doc(self.root, "mine")
        with self.assertRaises(docs.DocError) as cm:
            concepts.default_doc(self.root)
        self.assertIn("several concept docs", str(cm.exception))


class TargetTest(Base):
    """What touch, graph, tests and hover act on: a concept, or code (`file:line`, `file:symbol`, a file)."""

    def setUp(self):
        super().setUp()
        self.compile(FIRST)
        self.put("nested.py", "class Box:\n    @staticmethod\n    def make():\n        def inner():\n"
                              "            return 1\n        return inner()\n")

    def test_the_unit_at_a_line(self):
        u = concepts.scan(self.root)
        at = lambda f, n: concepts.unit_at(u, f, n)  # noqa: E731
        self.assertEqual(at("server.py", 12), "server.py:failures")
        self.assertEqual(at("server.py", 4), "server.py:login")  # its decorator
        self.assertEqual(at("nested.py", 5), "nested.py:Box.make")  # a nested function: its enclosing unit
        self.assertEqual(at("nested.py", 2), "nested.py:Box.make")  # a method, not its class
        self.assertEqual(at("nested.py", 1), "nested.py:Box")
        self.assertIsNone(at("server.py", 2))  # between definitions
        foreign = {"main.c:main": {"id": "main.c:main", "file": "main.c", "pieces": [(5, 8, "")]},
                   "main.c:<module>": {"id": "main.c:<module>", "file": "main.c", "pieces": [(1, 3, ""), (10, 12, "")]}}
        self.assertEqual((concepts.unit_at(foreign, "main.c", 6), concepts.unit_at(foreign, "main.c", 11)),
                         ("main.c:main", "main.c:<module>"))  # each piece its own lines

    def test_code_targets(self):
        u = concepts.scan(self.root)
        ct = lambda q: concepts.code_target(self.root, u, q)  # noqa: E731
        self.assertEqual(ct("server.py:12"), ["server.py:failures"])
        self.assertEqual(ct(os.path.join(self.root, "server.py") + ":12"), ["server.py:failures"])  # absolute
        self.assertEqual(ct("server.py"), ["server.py:LIMIT", "server.py:login", "server.py:failures",
                                           "server.py:health"])  # a file: its units in order
        self.assertEqual(ct("failures"), ["server.py:failures"])
        cwd = os.getcwd()
        os.chdir(os.path.join(self.root, "tests"))
        try:
            self.assertEqual(ct("../server.py:16"), ["server.py:health"])  # relative to the cwd
        finally:
            os.chdir(cwd)
        with tempfile.NamedTemporaryFile(suffix=".py") as f:  # a file outside the project
            with self.assertRaises(docs.DocError) as cm:
                ct(f.name + ":1")
            self.assertIn("names no unit", str(cm.exception))
        with self.assertRaises(docs.DocError) as cm:
            ct("server.py:2")
        self.assertIn("no unit of code at server.py:2", str(cm.exception))

    def test_touch_at_a_line(self):
        r = concepts.touch_any(self.root, None, "server.py:12")  # one concept covers it
        self.assertEqual((r["doc"], r["concept"]["key"]), ("app", "server_app/log_in/count_failures"))
        with self.assertRaises(concepts.Choose) as cm:  # several
            concepts.touch_any(self.root, None, "server.py:7")
        self.assertEqual([(c["line"], c["key"]) for c in cm.exception.choices],
                         [(2, "server_app/log_in"), (5, "server_app/lock_screen")])
        self.assertIn("server.py:7 (server.py:login): 2 concepts cover it; pick one:\n  L2 server_app/log_in",
                      str(cm.exception))
        with self.assertRaises(docs.DocError) as cm:  # none
            concepts.touch_any(self.root, None, "server.py:16")
        self.assertEqual(str(cm.exception), "no concept covers server.py:16 (server.py:health)")
        self.assertEqual(concepts.touch_any(self.root, "app", "lock_screen")["concept"]["line"], 5)  # names as before
        with self.assertRaises(concepts.Choose):
            concepts.touch_any(self.root, None, "server.py:login")

    def test_graph_concept_first_and_says_so(self):
        self.put(".aic/docs/app.aic", DOC + "    health\n")
        r = concepts.graph_view(self.root, what="health")
        self.assertEqual((r["concept"]["key"], r["note"]), (
            "server_app/health", "health names a concept and code (server.py:health): showing the concept"))
        self.assertEqual(list(concepts.graph_view(self.root, unit="health")["units"]), ["server.py:health"])
        self.assertEqual(list(concepts.graph_view(self.root, what="server.py:12")["units"]), ["server.py:failures"])
        self.assertEqual(list(concepts.graph_view(self.root, what="count_failures")["units"]), ["server.py:failures"])

    def test_tests(self):
        r = concepts.tests_of(self.root, None, "log_in")  # a concept: its code's tests, nearest first
        self.assertEqual([(t["id"], t["hops"]) for t in r["tests"]], [("tests/test_server.py:test_login", 1)])
        r = concepts.tests_of(self.root, None, "server.py:12")
        self.assertEqual([(t["id"], t["hops"]) for t in r["tests"]], [("tests/test_server.py:test_login", 2)])
        self.assertEqual(concepts.tests_text(r), "tests reaching server.py:failures\n"
                                                 "  tests/test_server.py:4-5  test_login  (2 hops)")
        r = concepts.tests_of(self.root, None, "health")
        self.assertEqual(concepts.tests_text(r), "no test reaches server.py:health")
        r = concepts.tests_of(self.root, None, "tests/test_server.py:5")  # a test: what it reaches
        self.assertEqual([(x["id"], x["hops"]) for x in r["reaches"]],
                         [("server.py:login", 1), ("server.py:LIMIT", 2), ("server.py:failures", 2)])
        self.assertTrue(concepts.tests_text(r).startswith("tests/test_server.py:test_login reaches:\n"
                                                          "  server.py:4-8  login  (1 hop)"))

    def test_hover(self):
        diag = paths.read_json(docs.diag_path(concepts.cdir(self.root), "app"))
        diag["items"].append({"kind": "mismatch", "severity": "error", "file": "doc", "line": 3, "message": "off"})
        paths.write_json(docs.diag_path(concepts.cdir(self.root), "app"), diag)
        h = concepts.hover(self.root, None, "count_failures")
        self.assertEqual((h["concept"]["comment"], h["concept"]["messages"]), ("per user", ["off"]))
        t, g = concepts.hover_parts(h)
        self.assertTrue(t.startswith("code:\n  server.py:11-12  failures"))  # (not the concept again)
        self.assertTrue(g.startswith("server.py:failures\n"))
        h = concepts.hover(self.root, None, "export_notes")  # no code yet
        self.assertEqual((h["concept"]["status"], h["concept"]["comment"], h["touch"]), ("to-build", "to come", None))
        self.assertEqual(concepts.hover_text(h), "L6 server_app/export_notes to-build\nto come\n"
                                                 "to build: nothing exports notes")


class CliTest(Base):
    def run_cli(self, *argv):
        out = io.StringIO()
        with self.fake(), mock.patch.object(paths, "find_root", lambda *a: self.root), \
                mock.patch("sys.stdout", out):
            rc = cli.main(list(argv))
        return rc, out.getvalue()

    def test_compile_touch_render(self):
        self.answers.append(FIRST)
        rc, out = self.run_cli("compile", "--doc", "app")
        self.assertEqual(rc, 0)
        self.assertIn("compiled app: asked about 6 concepts and 4 code units in 1 model call(s)", out)  # (no tests)
        self.assertIn("0 errors, 1 warnings, 2 info", out)
        rc, out = self.run_cli("compile", "--doc", "app", "--print")
        self.assertIn("nothing changed since the last index", out)
        rc, out = self.run_cli("touch", "log_in", "--json")
        self.assertEqual(json.loads(out)["concept"]["line"], 2)
        rc, out = self.run_cli("render", "--prompt", "build", "--doc", "app", "--from", "6", "--json")
        self.assertIn("export_notes", json.loads(out)["body"])

    def test_shown_text_has_no_control_characters(self):
        self.compile(FIRST)
        evil = "\x1b]52;c;SGVsbG8=\x07"
        diag = paths.read_json(docs.diag_path(concepts.cdir(self.root), "app"))
        diag["items"].append({"file": "doc", "line": 3, "message": "bad%s\nsecond line" % evil})
        paths.write_json(docs.diag_path(concepts.cdir(self.root), "app"), diag)
        self.put("ev%sil.py" % evil, "def f():\n    return 1\n")
        with mock.patch.dict(os.environ, {"CLAUDECODE": "", "AIC_ROLE": ""}):
            for argv in (["hover", "count_failures"], ["hover", "count_failures", "--json", "--color", "always"],
                         ["tests", "ev%sil.py:1" % evil], ["graph", "--unit", "ev%sil.py:1" % evil],
                         ["graph"], ["touch", "ev%sil.py:2" % evil]):
                err = io.StringIO()
                with mock.patch("sys.stderr", err):
                    rc, out = self.run_cli(*argv)
                shown = out + err.getvalue()
                self.assertNotIn("\x1b]", shown, argv)
                self.assertNotIn("\\u001b]", shown, argv)  # (nor escaped in the JSON)
                if argv != ["graph"]:  # (the summary lists entry points only)
                    self.assertIn("]52;c;SGVsbG8=", shown, argv)  # (the rest of the text stays)
        rc, out = self.run_cli("hover", "count_failures", "--json")
        self.assertIn("second line", json.loads(out)["concept"]["messages"][-1])

    def test_a_plain_name_keeps_the_concept_error(self):
        self.compile(FIRST)
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            rc, out = self.run_cli("touch", "nosuch")
        self.assertEqual((rc, err.getvalue()), (1, "aic: no concept 'nosuch' in the doc\n"))
        self.put(".aic/docs/app.aic", DOC + "    other\n        count_failures\n")
        u = concepts.scan(self.root)
        with self.assertRaises(docs.DocError) as cm:  # ambiguous: no "names no unit" after it
            concepts.target(self.root, None, "count_failures", u)
        self.assertTrue(str(cm.exception).endswith("(give a line like L12, or a longer path)"), str(cm.exception))
        with self.assertRaises(docs.DocError) as cm:  # a project file names code: its error
            concepts.target(self.root, None, "server.py:2", u)
        self.assertIn("no unit of code at server.py:2", str(cm.exception))

    def test_touch_choices_and_coloured_text(self):
        self.compile(FIRST)
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            rc, out = self.run_cli("touch", "server.py:7", "--json")
        self.assertEqual((rc, [c["line"] for c in json.loads(out)["choices"]]), (1, [2, 5]))
        self.assertIn("2 concepts cover it; pick one", err.getvalue())
        with mock.patch.dict(os.environ, {"CLAUDECODE": "", "AIC_ROLE": ""}):
            rc, out = self.run_cli("graph", "server.py:12", "--json", "--color", "always")
            r = json.loads(out)
            self.assertIn("\x1b[1mfailures\x1b[0m", r["text"])
            self.assertEqual(list(r["units"]), ["server.py:failures"])
            rc, out = self.run_cli("tests", "count_failures", "--color", "always")
            self.assertIn("\x1b[2m(2 hops)\x1b[0m", out)
            rc, out = self.run_cli("touch", "count_failures", "--json")
            self.assertNotIn("text", json.loads(out))  # (only when --color is given)


class DocKindTest(Base):
    """The extension is the kind: <name>.aic is a concept doc, <name>.md a plain one, and a name is one doc."""
    run_cli = CliTest.run_cli

    def test_listing_both_kinds(self):
        self.put(".aic/docs/spec.md", "<!-- aic: compile -->\nx\n")
        self.put(".aic/docs/old.md", "<!-- aic: compile concepts -->\nserver_app\n")  # the old marker: plain text now
        ds = {d["name"]: d for d in docs.listing(self.root)}
        self.assertEqual((ds["app"]["path"], ds["app"]["concepts"], ds["app"]["compile"]), (".aic/docs/app.aic", True, True))
        self.assertEqual((ds["spec"]["concepts"], ds["spec"]["compile"]), (False, True))
        self.assertEqual((ds["old"]["concepts"], ds["old"]["compile"]), (False, True))
        self.assertEqual(concepts.default_doc(self.root), "app")
        self.assertFalse(docs.is_concept(self.root, "old"))
        rc, out = self.run_cli("docs")
        self.assertIn("app                  concepts", out)
        self.assertIn("spec                 compile", out)

    def test_a_name_in_both_kinds_stops_every_command(self):
        self.put(".aic/docs/app.md", "# app\n")
        self.assertEqual(sorted(d["path"] for d in docs.listing(self.root)), [".aic/docs/app.aic", ".aic/docs/app.md"])
        with mock.patch.object(paths, "attached", lambda r: "S1"):
            for argv in (["compile", "--doc", "app"], ["touch", "log_in"], ["find", "x"], ["expand", "log_in"],
                         ["render", "--prompt", "build", "--doc", "app", "--from", "2"],
                         ["submit", "--doc", "app"], ["fix", "--doc", "app"], ["ask", "--doc", "app", "why"]):
                err = io.StringIO()
                with mock.patch("sys.stderr", err):
                    rc, out = self.run_cli(*argv)
                self.assertEqual((rc, out), (1, ""), argv)
                self.assertIn("doc 'app' is both .aic/docs/app.md and .aic/docs/app.aic: rename or delete one",
                              err.getvalue(), argv)
        self.assertEqual(self.calls, [])  # nothing reached the model

    def test_new_doc_takes_no_name_in_use(self):
        self.put(".aic/docs/mine.md", "# mine\n")
        with self.assertRaises(docs.DocError) as cm:
            concepts.new_doc(self.root, "mine")
        self.assertIn(".aic/docs/mine.md exists", str(cm.exception))

        def run(root, sdir, key, model, prompt, schema=None, **kw):
            self.put(".aic/docs/yours.aic", "yours\n")
            return {"structured_output": {"tree": "app\n"}}
        with mock.patch.object(compiler, "run_claude", run):
            with self.assertRaises(docs.DocError):
                concepts.new_doc(self.root, "yours")
        self.assertEqual(docs.read(self.root, "yours"), "yours\n")


class ReviewFixesTest(Base):
    """The second review: where concept diagnostics are read, the old marker, the queue, writing safely."""
    run_cli = CliTest.run_cli

    def test_fix_and_ask_read_concept_diagnostics(self):
        self.compile(FIRST)
        r = fixes.propose(self.root, "S1", "app", dry=True)  # (no "no diagnostics to fix")
        self.assertIn("#1 [mismatch/info] doc:6 to build: nothing exports notes", r["prompt"])
        q = compiler.ask_prompt(self.root, "S1", "what is left?", doc="app")
        self.assertIn("== LATEST COMPILE DIAGNOSTICS OF THAT DOC ==", q["prompt"])
        self.assertIn("nothing exports notes", q["prompt"])

    def test_old_concepts_marker_is_named_and_never_compiled(self):
        self.put(".aic/docs/old.md", "<!-- aic: compile concepts -->\nserver_app\n")
        rc, out = self.run_cli("docs")
        self.assertIn("concept docs are now old.aic: rename it", out)
        self.assertTrue([d for d in docs.listing(self.root) if d["name"] == "old"][0]["old_concepts"])
        err = io.StringIO()
        with mock.patch("sys.stderr", err), mock.patch.object(paths, "attached", lambda r: "S1"):
            rc, out = self.run_cli("compile", "--doc", "old")
        self.assertEqual(rc, 1)
        self.assertIn("concept docs are now old.aic: rename it", err.getvalue())
        with self.assertRaises(docs.DocError):  # (also when it was queued: never a paid spec compile)
            compiler.compile_prompt(self.root, "S1", "old")
        self.assertEqual(self.calls, [])

    def test_a_busy_lock_never_drops_concept_docs_taken_from_the_queue(self):
        self.put(".aic/docs/spec.md", "<!-- aic: compile -->\nx\n")
        sdir = os.path.join(self.root, ".aic/sessions/S1")
        paths.write_text(os.path.join(sdir, "compile.again"), json.dumps(["spec"]))
        real, n, done = compiler._try_lock, [0], []

        def try_lock(d, *a):
            n[0] += 1
            return real(d, *a) if n[0] == 1 else None  # then another process holds the lock

        def spec_once(r, sid, d):  # meanwhile another process queues a doc
            paths.write_text(os.path.join(sdir, "compile.again"), json.dumps(["spec"]))
            return {}
        with mock.patch.object(compiler, "_try_lock", try_lock), \
                mock.patch.object(compiler, "_compile_once", spec_once), \
                mock.patch.object(concepts, "compile", lambda r, d: done.append(d) or {"doc": d}):
            res = compiler.compile_spec(self.root, "S1", "app")
        self.assertEqual((done, res), (["app"], {"doc": "app"}))

    def test_new_doc_failing_to_write_leaves_nothing(self):
        self.answers.append({"tree": "my_app\n"})
        with self.fake(), mock.patch.object(os, "link", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                concepts.new_doc(self.root, "mine")
        self.assertEqual(sorted(os.listdir(os.path.join(self.root, ".aic/docs"))), ["app.aic"])
        self.answers.append({"tree": "my_app\n"})
        with self.fake():
            concepts.new_doc(self.root, "mine")  # (nothing in the way)
        self.assertEqual(docs.read(self.root, "mine"), "my_app\n")

    def test_pid_marker_cannot_be_another_docs_lock(self):
        seen = []
        d = os.path.join(self.root, ".aic/concepts")
        with mock.patch.object(concepts, "_compile_once", lambda r, doc: seen.append(sorted(os.listdir(d))) or {}):
            concepts.compile(self.root, "app")
        self.assertIn("compiling.app.pid", seen[0])
        self.assertIn("compiling.app.lock", seen[0])


class RunClaudeTest(unittest.TestCase):
    def test_fresh_sessions_are_not_kept(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = tmp.name
        os.makedirs(os.path.join(root, ".aic"))
        sdir = os.path.join(root, ".aic", "concepts")
        home = os.path.join(root, "home")
        seen = []

        def run(cmd, **kw):
            sid = cmd[cmd.index("--session-id") + 1]
            seen.append((cmd, list(paths.compiler_ids(root))))
            os.makedirs(paths.claude_project_dir(root), exist_ok=True)
            open(os.path.join(paths.claude_project_dir(root), sid + ".jsonl"), "w").close()
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"result": "x", "session_id": sid}), "")
        with mock.patch.object(compiler.subprocess, "run", run), mock.patch.dict(os.environ, {"HOME": home}):
            compiler.run_claude(root, sdir, "find.app", "sonnet", "p", fresh=True)
            compiler.run_claude(root, sdir, "find.app", "sonnet", "p", fresh=True)
            left = os.listdir(paths.claude_project_dir(root))
        self.assertEqual([("--session-id" in c, "--resume" in c) for c, _ in seen], [(True, False), (True, False)])
        self.assertEqual([len(ids) for _, ids in seen], [1, 1])  # listed while it runs (no worker picker shows it)
        self.assertEqual((paths.compiler_ids(root), left), (set(), []))  # then forgotten, transcript and all
        self.assertNotIn("find.app", paths.read_json(os.path.join(sdir, "state.json"), {}) or {})

        def broken(root, sid):
            raise PermissionError("read-only")
        with mock.patch.object(compiler.subprocess, "run", run), mock.patch.dict(os.environ, {"HOME": home}), \
                mock.patch.object(paths, "forget_compiler", broken):
            out = compiler.run_claude(root, sdir, "find.app", "sonnet", "p", fresh=True)
        self.assertEqual(out["result"], "x")  # a failed cleanup never loses a paid call's result


if __name__ == "__main__":
    unittest.main()
