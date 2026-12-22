"""`aic turn` and `aic review` (aic/review.py): a turn's edits by concept, its scope and the decisions, on a
project whose worker and subagents really change files and whose transcripts the real watcher reads."""
import ast
import datetime
import difflib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from aic import cli, compiler, concepts, docs, paths, prompts, readers, review, watch, worker  # noqa: E402
from needs_engine import HAVE_ENGINE  # noqa: E402

os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp(prefix="aic-test-state-")

DOC = """app
    log_in // lock after 5 failures
        count_failures
    notes
        share
    export // to come
"""
AUTH = '''import os

LIMIT = 5


def login(user, pw):
    if failures(user) >= LIMIT:
        return 429
    return 200


def failures(user):
    return 0


def health():
    return "ok"
'''
NOTES = '''from auth import login


def share(note):
    login("a", "b")
    return note


def rename(note, title):
    note["title"] = title
    return note
'''
UTIL = '''def slug(text):
    return text.lower()
'''
TEST = 'from auth import login\n\n\ndef test_login():\n    assert login("a", "b") == 200\n'
CODE = {"app": [], "app/log_in": ["auth.py:login", "auth.py:LIMIT"], "app/log_in/count_failures": ["auth.py:failures"],
        "app/notes": ["notes.py:share", "notes.py:rename"], "app/notes/share": ["notes.py:share"], "app/export": []}


def stand_in(root, texts, rels=None):
    """readers.export() for Python without the engine's venv: the same records, for what this file's code uses."""
    readers.notice = readers.refusal = None
    defs, out = {}, {}
    for rel, text in texts.items():
        if rel.endswith(".py"):
            for n in ast.parse(text).body:
                name = n.name if isinstance(n, ast.FunctionDef) else \
                    n.targets[0].id if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) else None
                if name:
                    defs.setdefault(name, "%s:%s" % (rel, name))
                    out.setdefault(rel, []).append((name, n))
    recs = {}
    for rel, xs in out.items():
        for name, n in xs:
            used = sorted({defs[x.id] for x in ast.walk(n) if isinstance(x, ast.Name) and x.id in defs}
                          - {"%s:%s" % (rel, name)}) if isinstance(n, ast.FunctionDef) else []
            r = {"id": "%s:%s" % (rel, name), "symbol": name, "file": rel, "pieces": [[n.lineno, n.end_lineno]],
                 "kind": "def" if isinstance(n, ast.FunctionDef) else "name",
                 "calls": [u for u in used if not u.endswith("LIMIT")], "uses": [u for u in used if u.endswith("LIMIT")]}
            if name.startswith("test_"):
                r["entry"] = {"kind": "test", "label": "test " + name}
            recs.setdefault(rel, []).append(r)
    return recs


def degraded(root, texts, rels=None):
    readers.notice, readers.refusal = "aic: 2 Python files stay one unit each: the readers engine is not set up", None
    return {}


class Project(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.realpath(self.tmp.name)
        if not HAVE_ENGINE:
            self.patch(readers, "export", stand_in)
        self.patch(sys, "stderr", io.StringIO())
        for rel, text in ((".aic/docs/app.aic", DOC), ("auth.py", AUTH), ("notes.py", NOTES), ("util.py", UTIL),
                          ("tests/test_auth.py", TEST)):
            self.put(rel, text)
        self.tpath = os.path.join(self.root, ".claude", "T.jsonl")
        paths.write_json(os.path.join(paths.aic_dir(self.root), "workers", "S1.json"),
                         {"session_id": "S1", "transcript_path": self.tpath, "state": "busy"})
        paths.write_text(os.path.join(paths.aic_dir(self.root), "current"), "S1")
        watch.write_pid(self.root)
        self.sdir = paths.session_dir(self.root, "S1")
        self.n, self.clock = 0, time.time()
        self.compile()
        self.w = watch.Watcher(self.root)
        self.rec({"type": "system"})
        self.tick()

    def patch(self, *a):
        p = mock.patch.object(*a)
        p.start()
        self.addCleanup(p.stop)

    def path(self, rel):
        return os.path.join(self.root, rel)

    def put(self, rel, text):
        os.makedirs(os.path.dirname(self.path(rel)), exist_ok=True)
        with open(self.path(rel), "w") as f:
            f.write(text)

    def compile(self, code=CODE):
        """The index as a compile that maps `code` leaves it."""
        nodes = concepts.tree(docs.read(self.root, "app"))
        answer = {"summary": "", "symbols": [], "concepts": [
            {"line": n["line"], "code": code.get(n["key"], []), "status": "ok"} for n in nodes]}
        with mock.patch.object(compiler, "run_claude", lambda *a, **k: {"structured_output": answer}):
            concepts.compile(self.root, "app")

    # -- what Claude Code writes
    def rec(self, r, agent=None):
        self.clock = max(self.clock + 0.001, time.time())
        at = datetime.datetime.fromtimestamp(self.clock, datetime.timezone.utc).isoformat()
        self.n += 1
        p = self.tpath if agent is None else os.path.join(self.tpath[:-6], "subagents", "agent-%s.jsonl" % agent)
        paths.append_jsonl(p, dict(r, uuid="u%d" % self.n, timestamp=at, **({"isSidechain": True} if agent else {})))

    def ask(self, text, agent=None):
        self.rec({"type": "user", "message": {"role": "user", "content": text}}, agent)

    def call(self, name, inp, agent=None):
        self.n += 1
        tid = "c%d" % self.n
        self.rec({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": tid, "name": name, "input": inp}]}}, agent)
        return tid

    def result(self, tid, res=None, agent=None):
        self.rec({"type": "user", "toolUseResult": res or {}, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tid, "content": "ok"}]}}, agent)
        return "t-" + tid

    def change(self, rel, old, new):
        """Change the file on disk -> its patch as Claude Code records it (with context)."""
        a = paths.read_text(self.path(rel))
        self.assertEqual(a.count(old), 1, old)
        b = a.replace(old, new)
        self.put(rel, b)
        patch, cur = [], None
        for l in list(difflib.unified_diff(a.splitlines(), b.splitlines(), lineterm=""))[2:]:
            if l.startswith("@@"):
                new_at = l.split("+")[1].split(" ")[0].split(",")
                cur = {"newStart": int(new_at[0]), "newLines": int((new_at + ["1"])[1]), "lines": []}
                patch.append(cur)
            else:
                cur["lines"].append(l)
        return {"filePath": self.path(rel), "structuredPatch": patch}

    def edit(self, rel, old, new, agent=None):
        tid = self.call("Edit", {"file_path": self.path(rel)}, agent)
        return self.result(tid, self.change(rel, old, new), agent)

    def bash(self, rel, old, new, agent=None):
        tid = self.call("Bash", {"command": "sed"}, agent)
        self.change(rel, old, new)
        return self.result(tid, {}, agent)

    def spawn(self, aid, what, agent=None):
        """An Agent call, and its subagent's transcript."""
        tid = self.call("Agent", {"description": what, "prompt": "do " + what}, agent)
        self.ask("do " + what, aid)
        paths.write_json(os.path.join(self.tpath[:-6], "subagents", "agent-%s.meta.json" % aid),
                         {"agentType": "executor", "description": what, "toolUseId": tid})
        return tid

    def tick(self):
        with mock.patch("sys.stdout", io.StringIO()):
            self.w.tick()
        self.assertIn("S1", self.w.sessions)

    def human(self, rel, old, new):
        h = self.change(rel, old, new)["structuredPatch"]
        self.clock = max(self.clock + 0.001, time.time())
        paths.append_jsonl(os.path.join(self.sdir, "human.jsonl"), {"ts": self.clock, "file": rel, "hunks": [
            {"start": x["newStart"], "count": x["newLines"], "lines": x["lines"]} for x in h]})

    # -- what aic says
    def turn(self, which="last", **kw):
        self.tick()
        return review.turn(self.root, which, **kw)

    def aic(self, *argv):
        out = io.StringIO()
        with mock.patch.object(paths, "find_root", lambda *a: self.root), mock.patch("sys.stdout", out):
            code = cli.main(list(argv))
        return code, out.getvalue()

    def by_key(self, d):
        return {x.get("key") or x["unit"]: x for x in d["concepts"] + d["uncovered"]}

    def send(self, r, deliver=None):
        """Send a rendered prompt; the worker's transcript then has it, as it was typed and pasted."""
        def typed(root, sid, header, body=None, now=False):
            self.ask(header + "\n\n" + body)
            return "%9"
        with mock.patch.object(worker, "deliver", deliver or typed):
            return worker.send_rendered(self.root, "S1", r["header"], r["body"], json.loads(json.dumps(r["receipt"])))

    def build(self, *lines, prompt="build"):
        return prompts.render(self.root, "S1", prompt, "app", *lines)


class TurnTest(Project):
    def test_worker_only_turn(self):
        self.ask("raise the limit\nand say so")
        e = self.edit("auth.py", "    if failures(user) >= LIMIT:\n", "    if failures(user) > LIMIT:\n        log()\n")
        d = self.turn()
        self.assertEqual((d["turn"], d["running"], d["prompt"], d["scope"]), (1, True, "raise the limit", None))
        self.assertEqual(d["concepts"], [{
            "id": "concept:app:app/log_in", "doc": "app", "key": "app/log_in", "line": 2,
            "added": 2, "removed": 1, "scope": None, "review": "pending",
            "by": ["worker"], "edits": [{"event": e, "agent": None, "file": "auth.py", "start": 7, "end": 8,
                                         "unit": "auth.py:login", "added": 2, "removed": 1, "scope": None}]}])
        self.assertEqual((d["uncovered"], d["notes"]), ([], []))
        code, out = self.aic("turn", "--json")
        self.assertEqual((code, json.loads(out)), (0, d))
        code, out = self.aic("turn", "1")
        self.assertIn("+2 -1  L2 app/log_in  by worker", out)
        self.assertEqual(self.aic("turn", "2")[0], 1)
        self.ask("next")  # an older turn stays readable, and is over
        self.edit("util.py", "text.lower()", "text.lower().strip()")
        d = self.turn(1)
        self.assertEqual((d["running"], [x["key"] for x in d["concepts"]], d["uncovered"]), (False, ["app/log_in"], []))
        self.assertEqual([x["unit"] for x in self.turn()["uncovered"]], ["util.py:slug"])

    def test_the_human_is_never_the_ai(self):
        self.ask("go")
        self.human("notes.py", "    return note\n\n\ndef rename", "    return dict(note)\n\n\ndef rename")
        d = self.turn()
        self.assertEqual((d["concepts"], d["uncovered"]), ([], []))
        self.human("auth.py", "import os\n", "import os\nimport re\nimport sys\n")  # and moves what the AI did
        self.edit("auth.py", "return 0", "return 1")
        self.human("auth.py", "LIMIT = 5\n", "# how many\nLIMIT = 5\n")
        e = self.turn()["concepts"][0]["edits"][0]
        self.assertEqual((e["start"], e["end"]), (16, 16))

    def test_only_subagents_edit(self):
        self.ask("fix it all")
        a = self.spawn("aa", "Fix rate limit")
        b = self.spawn("bb", "Rename notes")
        self.edit("auth.py", "return 429", "return 423", "aa")
        self.tick()
        self.bash("notes.py", '    note["title"] = title\n', '    note["title"] = title.strip()\n', "bb")
        self.tick()
        self.spawn("cc", "Count better", "aa")  # nested, its call still in flight
        self.bash("auth.py", "return 0", "return 1", "cc")
        self.tick()
        self.edit("util.py", "text.lower()", "text.upper()", "bb")
        self.rec({"type": "assistant", "message": {"content": [{"type": "text", "text": "ok"}],
                                                   "stop_reason": "end_turn"}}, "bb")
        self.result(b)
        d = self.turn()
        x = self.by_key(d)
        self.assertEqual({k: v["by"] for k, v in x.items()}, {
            "app/log_in": ["executor: Fix rate limit"], "app/log_in/count_failures": ["executor: Count better"],
            "app/notes": ["executor: Rename notes"], "util.py:slug": ["executor: Rename notes"]})
        self.assertEqual([(e["agent"], e["via"], e["start"]) for e in x["app/notes"]["edits"]], [("bb", "Bash", 10)])
        self.assertTrue(d["running"])
        self.assertTrue(any("only seen after a Bash call" in n for n in d["notes"]))
        self.assertEqual(paths.read_json(os.path.join(self.sdir, "touched.json")), {})  # (still the worker's only)
        self.assertEqual(paths.read_json(os.path.join(self.sdir, "agents.json"))["t-" + b]["calls"], 2)
        # the turn's subagent goes on after the worker's next turn began: still the turn it was started in
        self.result(a)
        self.ask("something else")
        self.edit("notes.py", "    return note\n\n\ndef rename", "    return dict(note)\n\n\ndef rename", "aa")
        self.assertEqual(self.turn()["concepts"], [])
        self.assertIn("app/notes/share", self.by_key(review.turn(self.root, 1)))
        self.assertTrue(review.turn(self.root, 1)["running"])

    def test_two_bash_at_once_and_an_edit_in_flight_credit_a_change_once(self):
        self.ask("go")
        self.spawn("aa", "one")
        self.spawn("bb", "two")
        x, y = self.call("Bash", {"command": "a"}, "aa"), self.call("Bash", {"command": "b"}, "bb")
        z = self.call("Edit", {"file_path": self.path("util.py")})
        self.change("auth.py", "return 0", "return 1")
        patch = self.change("util.py", "text.lower()", "text.upper()")
        self.result(y, {}, "bb")
        self.result(x, {}, "aa")
        self.tick()
        self.result(z, patch)
        self.call("Bash", {"command": "c"}, "aa")
        d = self.by_key(self.turn())
        self.assertEqual([e["agent"] for e in d["app/log_in/count_failures"]["edits"]], ["bb"])  # (returned first)
        self.assertEqual([(e["agent"], e.get("via")) for e in d["util.py:slug"]["edits"]], [(None, None)])

    def test_a_worker_bash_edit_is_in_touched(self):
        self.ask("go")
        self.bash("auth.py", "return 0", "return 1")
        self.assertEqual([e["via"] for e in self.turn()["concepts"][0]["edits"]], ["Bash"])
        self.assertEqual(list(paths.read_json(os.path.join(self.sdir, "touched.json"))), ["auth.py"])

    def test_later_edits_shift_and_overwrite_earlier_ones(self):
        self.ask("go")
        a = self.edit("auth.py", "return 0", "n = 1\n    return n")
        b = self.edit("auth.py", "import os\n", "import os\nimport re\nimport sys\n")
        c = self.edit("auth.py", "    n = 1\n", "    n = 2\n    n += 1\n")
        x = self.by_key(self.turn())
        e = x["app/log_in/count_failures"]
        self.assertEqual((e["added"], e["removed"]), (3, 1))  # what is left of the turn, not its steps
        self.assertEqual([(i["event"], i["start"], i["end"]) for i in e["edits"]], [(a, 17, 17), (c, 15, 16)])
        self.assertEqual([(i["event"], i["start"], i["end"]) for i in x["auth.py"]["edits"]], [(b, 2, 3)])
        self.ask("again")  # a later turn changes the lines: the first turn's counts stay
        self.edit("auth.py", "    n = 2\n    n += 1\n    return n\n", "    return 3\n")
        e = self.by_key(self.turn(1))["app/log_in/count_failures"]
        self.assertEqual((e["added"], e["removed"], e["edits"][0]["unit"]), (3, 1, "auth.py:failures"))

    def test_a_move_aic_did_not_see(self):
        self.ask("go")
        self.edit("auth.py", "return 0", "return 1234567")
        self.tick()
        self.put("auth.py", "# one\n# two\n" + paths.read_text(self.path("auth.py")))  # (some other program)
        d = self.turn()
        self.assertEqual((d["concepts"][0]["edits"][0]["start"], d["notes"]), (15, []))  # found by its text
        self.put("auth.py", paths.read_text(self.path("auth.py")).replace("return 1234567", "return 9"))
        self.assertIn("auth.py changed in ways aic did not see: where the edits in it are now is a guess",
                      self.turn()["notes"])

    def test_deleted_function(self):
        self.ask("go")
        self.edit("auth.py", "\n\ndef failures(user):\n    return 0\n", "")
        self.edit("notes.py", "def rename(note, title):", "def retitle(note, title):")
        for _ in range(2):  # before the recompile after the turn, and after it (the index no longer has the units)
            x = self.by_key(self.turn())
            e = x["app/log_in/count_failures"]
            self.assertEqual((e["added"], e["removed"]), (0, 4))
            self.assertEqual((e["edits"][0]["unit"], e["edits"][0]["deleted"]), ("auth.py:failures", True))
            self.assertNotIn("app/log_in", x)
            self.assertEqual([(e["unit"], e["removed"]) for e in x["app/notes"]["edits"]], [("notes.py:rename", 1)])
            self.compile({k: [i for i in v if i not in ("auth.py:failures", "notes.py:rename")]
                          for k, v in CODE.items()})
        os.unlink(self.path("util.py"))
        self.result(self.call("Bash", {"command": "rm util.py"}))
        e = self.by_key(self.turn())["util.py:slug"]
        self.assertEqual((e["removed"], e["new"], e["edits"][0]["deleted"]), (2, False, True))

    def test_new_code_and_most_specific_concept(self):
        self.ask("go")
        self.edit("util.py", "    return text.lower()\n", "    return text.lower()\n\n\n# joins\ndef helper(a):\n    return a\n")
        self.edit("notes.py", '    login("a", "b")\n', "")
        d = self.turn()
        self.assertEqual([x["key"] for x in d["concepts"]], ["app/notes/share"])  # (not its parent as well)
        self.assertEqual([(x["unit"], x["new"], x["test"], x["added"]) for x in d["uncovered"]],
                         [("util.py:helper", True, False, 5)])
        self.assertEqual((d["uncovered"][0]["edits"][0]["start"], d["uncovered"][0]["edits"][0]["end"]), (3, 7))

    def test_files_out_of_the_scan_and_unknown_bash_are_said(self):
        self.ask("go")
        self.put(".aic/notes.txt", "a\n")
        self.edit(".aic/notes.txt", "a", "b")
        self.call("SendMessage", {"to": "aa", "message": "go on"})
        d = self.turn()
        self.assertEqual((d["concepts"], d["uncovered"]), ([], []))
        self.assertIn("edited too, but not in aic's scan of the code: .aic/notes.txt", d["notes"])
        self.bash("auth.py", "return 0", "return 1")  # while no one watches
        time.sleep(0.01)
        self.w = watch.Watcher(self.root)
        self.tick()
        d = self.turn()
        self.assertEqual(d["concepts"], [])
        self.assertIn("Bash calls were made while aic was not watching: what they edited is not known", d["notes"])

    def test_no_engine_is_said(self):
        self.ask("go")
        self.edit("auth.py", "return 0", "return 1")
        with mock.patch.object(readers, "export", degraded):
            d = self.turn()
        self.assertEqual((d["concepts"], [(x["unit"], x["new"]) for x in d["uncovered"]]), ([], [("auth.py", False)]))
        self.assertIn("the readers engine is not set up", d["notes"][0])
        self.assertTrue(any(n.startswith("edits in auth.py can't be placed on a concept") for n in d["notes"]))

    def test_nothing_yet(self):
        self.assertIn("no trace of a worker yet", self.assert_error(lambda: self.turn()))
        os.unlink(concepts.index_path(self.root, "app"))
        self.ask("go")
        self.edit("auth.py", "return 0", "return 1")
        d = self.turn()
        self.assertEqual([(x["unit"], x["new"]) for x in d["uncovered"]], [("auth.py:failures", False)])
        self.assertTrue(any("no concept doc has an index yet" in n for n in d["notes"]))

    def assert_error(self, f):
        with self.assertRaises(docs.DocError) as cm:
            f()
        return str(cm.exception)


    def test_the_unit_of_every_line(self):
        self.put("nested.py", "import os\n\n\nclass A:\n    x = 1\n\n    @property\n    def b(self):\n        def c():\n"
                 "            return 1\n        return c\n\n\ndef d(): pass\n")
        self.put("templates/a.html", "{% block x %}\n<p>{{ a }}</p>\n{% block y %}b{% endblock %}\n{% endblock %}\n"
                 "<i>c</i>\n")
        now = review._Now(self.root)
        self.assertIn("nested.py", now.code)
        for rel in now.code:
            f = now.file(rel)
            for n in range(len(f.lines) + 2):
                self.assertEqual(f.at(n), concepts.unit_at(now.units, rel, n), (rel, n))


class ScopeTest(Project):
    def test_in_near_outside(self):
        r = self.build(2, 2)
        line = "The scope of this: auth.py (login, LIMIT, failures), their tests, and new code in those files. If the " \
               "change needs something outside it, make it and say why in one line."
        self.assertEqual(r["body"].count(line), 1)
        self.send(r)
        self.edit("auth.py", "return 429", "return 423")                                      # own
        self.edit("auth.py", "return 0\n", "return 0\n\n\ndef reset(user):\n    pass\n")      # new, in a file it has
        self.edit("notes.py", 'login("a", "b")', 'login("a", "c")')                           # a caller
        self.edit("notes.py", '    note["title"] = title\n', "")                              # known, only in its file
        self.edit("util.py", "text.lower()", "text.upper()")                                  # elsewhere
        self.edit("tests/test_auth.py", "== 200", "== 201")                                   # its test
        self.put("tests/test_new.py", "")
        tid = self.call("Write", {"file_path": self.path("tests/test_new.py")})
        self.put("tests/test_new.py", "from auth import login\n\n\ndef test_again():\n    login(1, 2)\n")
        self.result(tid, {"type": "create", "content": paths.read_text(self.path("tests/test_new.py"))})
        d = self.turn()
        self.assertEqual(d["scope"], {"keys": ["app/log_in"], "units": 3})
        self.assertEqual({k: x["scope"] for k, x in self.by_key(d).items()}, {
            "app/log_in": "in", "auth.py:reset": "in", "app/notes/share": "near", "app/notes": "outside",
            "util.py:slug": "outside", "tests/test_auth.py:test_login": "in", "tests/test_new.py:test_again": "in"})
        rows = self.aic("turn")[1].splitlines()[2:]
        self.assertEqual([l.split()[0] for l in rows], ["outside"] * 2 + ["near"] + ["in"] * 4)
        self.ask("now this")  # another turn, with no scoped send: nothing is judged
        self.edit("util.py", "text.upper()", "text.title()")
        d = self.turn()
        self.assertEqual((d["scope"], d["uncovered"][0]["scope"]), (None, None))

    def asked_for(self):
        """Concept archive has no code when it is sent; its code goes into util.py:slug, which is slugs', and its
        child's into notes.py:share, which is share's (it calls log_in's code)."""
        above = "        count_failures\n"
        doc = DOC.replace(above, above + "        archive\n            unarchive\n") + "    slugs\n"
        self.put(".aic/docs/app.aic", doc)
        code = {**CODE, "app/slugs": ["util.py:slug"]}
        self.compile(code)
        self.send(self.build(4, 4))
        self.edit("util.py", "text.lower()", "text.lower().strip()")
        self.edit("notes.py", 'login("a", "b")', 'login("a", "c")')
        code.update({"app/log_in/archive": ["util.py:slug"], "app/log_in/archive/unarchive": ["notes.py:share"]})
        self.compile(code)  # (the turn's end: the index has its code now)
        return doc, code

    def test_a_concept_that_was_asked_for_is_in_wherever_its_code_went(self):
        self.asked_for()
        d = self.turn()
        self.assertEqual(d["scope"]["keys"], ["app/log_in/archive"])
        x = self.by_key(d)
        was = {"app/notes/share": "near", "app/log_in/archive": "in", "app/log_in/archive/unarchive": "in",
               "app/slugs": "outside"}
        self.assertEqual({k: v["scope"] for k, v in x.items()}, was)
        self.assertEqual({k: [e["scope"] for e in v["edits"]] for k, v in x.items()}, {k: [v] for k, v in was.items()})
        self.assertEqual(x["app/slugs"]["edits"][0]["event"], x["app/log_in/archive"]["edits"][0]["event"])
        # accepting them leaves the same edits under the neighbours as they were
        out = json.loads(self.aic("review", "accept", "--in-scope", "--json")[1])
        self.assertEqual(out, {"accepted": ["app/log_in/archive", "app/log_in/archive/unarchive"], "skipped": []})
        self.assertEqual({k: (v["scope"], v["review"]) for k, v in self.by_key(self.turn()).items()}, {
            k: (v, "accepted" if v == "in" else "pending") for k, v in was.items()})
        self.assertEqual(json.loads(self.aic("review", "accept", "--in-scope", "--json")[1])["accepted"], [])

    def test_a_concept_that_was_asked_for_and_moved(self):
        def doc(*notes):
            self.put(".aic/docs/app.aic", DOC.replace("        share\n", "        share\n" + "".join(
                "        tidy // %s\n" % x for x in notes)))
        doc("a", "b")
        code = {**CODE, "app/notes/tidy": ["util.py:slug"]}
        self.compile(code)
        self.send(self.build(7, 7))
        self.edit("util.py", "text.lower()", "text.upper()")
        self.compile({**code, "app/notes/tidy#2": ["util.py:slug"]})
        self.assertEqual({k: x["scope"] for k, x in self.by_key(self.turn()).items()},
                         {"app/notes/tidy": "near", "app/notes/tidy#2": "in"})
        doc("b", "a")  # not compiled since
        self.assertEqual({k: x["scope"] for k, x in self.by_key(self.turn()).items()},
                         {"app/notes/tidy": "in", "app/notes/tidy#2": "near"})

    def test_a_key_of_another_doc_was_not_asked_for(self):
        doc, code = self.asked_for()
        self.put(".aic/docs/other.aic", doc)
        nodes = concepts.tree(docs.read(self.root, "other"))
        answer = {"summary": "", "symbols": [], "concepts": [
            {"line": n["line"], "code": code.get(n["key"], []), "status": "ok"} for n in nodes]}
        with mock.patch.object(compiler, "run_claude", lambda *a, **k: {"structured_output": answer}):
            concepts.compile(self.root, "other")
        self.assertEqual({x["doc"]: x["scope"] for x in self.turn()["concepts"] if x["key"].endswith("/unarchive")},
                         {"app": "in", "other": "near"})

    def test_two_sends_in_a_turn_are_one_scope(self):
        self.send(self.build(2, 2))
        r = self.build(5, 5)
        self.rec({"type": "attachment", "attachment": {"type": "queued_command", "prompt": r["header"] + "\n\n" + r["body"]}})
        self.send(r, lambda *a, **k: "%9")
        self.assertEqual(self.turn()["scope"], {"keys": ["app/log_in", "app/notes/share"], "units": 4})

    def test_a_concept_without_code(self):
        self.assertNotIn("scope", self.build(6, 6)["receipt"])  # (nor has any concept above it: nothing to go by)
        self.assertNotIn("The scope of this", self.build(6, 6)["body"])
        self.put(".aic/docs/app.aic", DOC.replace("        share\n", "        share\n        archive\n"))
        self.compile()
        s = self.build(6, 6)["receipt"]["scope"]
        self.assertEqual((s["keys"], s["own"]), (["app/notes/archive"], ["notes.py:share", "notes.py:rename"]))

    def test_only_a_delivered_send_counts(self):
        def fails(*a, **k):
            raise worker.WorkerError("no pane")
        with self.assertRaises(worker.WorkerError):
            self.send(self.build(2, 2), fails)
        self.assertFalse(os.path.exists(os.path.join(self.sdir, "scopes.json")))
        r = self.build(2, 2)
        r["receipt"]["scope"] = "x"
        with self.assertRaisesRegex(worker.WorkerError, "bad receipt: scope"):
            self.send(r)

    def test_old_and_broken_session_files(self):
        self.send(self.build(2, 2))
        self.edit("util.py", "text.lower()", "text.upper()")
        self.turn()
        for name in ("scopes.json", "reviews.json"):
            for bad in ("[1, {}]", "{\"1\": [2]}", "{", None):
                p = os.path.join(self.sdir, name)
                paths.write_text(p, bad) if bad else os.path.exists(p) and os.unlink(p)
                self.assertIsNone(review.turn(self.root)["scope"])
        for ev in ("trace.jsonl",):  # a trace from before `done`, a watch.json from before `gaps`, no agents.json
            p = os.path.join(self.sdir, ev)
            paths.write_text(p, "".join(json.dumps({k: v for k, v in e.items() if k != "done"}) + "\n"
                                        for e in paths.read_jsonl(p)))
        st = paths.read_json(os.path.join(self.sdir, "watch.json"))
        paths.write_json(os.path.join(self.sdir, "watch.json"), {k: v for k, v in st.items() if k not in ("gaps", "saved")})
        os.unlink(os.path.join(self.sdir, "agents.json"))
        self.assertEqual([x["unit"] for x in review.turn(self.root)["uncovered"]], ["util.py:slug"])
        self.w = watch.Watcher(self.root)
        self.assertEqual([x["unit"] for x in self.turn()["uncovered"]], ["util.py:slug"])
        self.assertEqual(self.w.sessions["S1"].seq, 3)  # (resumed, not rebuilt)


class DecisionTest(Project):
    def states(self):
        return {k: (x["scope"], x["review"]) for k, x in self.by_key(self.turn()).items()}

    def test_accept_undo_and_pending_again(self):
        self.send(self.build(2, 2))
        self.edit("auth.py", "return 429", "return 423")
        e = self.edit("util.py", "text.lower()", "text.upper()")
        self.assertEqual(self.states(), {"app/log_in": ("in", "pending"), "util.py:slug": ("outside", "pending")})
        code, out = self.aic("review", "accept", "--turn", "1", "--concept", "app/log_in", "--doc", "app")
        self.assertEqual((code, out.strip()), (0, "Accepted app/log_in of turn 1"))
        self.assertEqual(self.aic("review", "accept", "--turn", "1", "--unit", "util.py:slug")[0], 0)
        self.assertEqual(self.states(), {"app/log_in": ("in", "accepted"), "util.py:slug": ("in", "accepted")})
        self.edit("util.py", "text.upper()", "text.title()")  # changed after it was accepted
        self.assertEqual(self.states()["util.py:slug"], ("in", "pending"))
        self.assertEqual(self.aic("review", "accept", "--unit", "util.py:slug", "--seen", e)[0], 0)
        self.assertEqual(self.states()["util.py:slug"], ("in", "pending"))  # (only what was on screen)
        self.assertEqual(self.aic("review", "accept", "--unit", "util.py:slug", "--undo")[0], 0)
        self.aic("review", "accept", "--concept", "log_in", "--undo")
        self.assertEqual(self.states(), {"app/log_in": ("in", "pending"), "util.py:slug": ("outside", "pending")})
        self.assertEqual(self.aic("review", "accept", "--unit", "util.py:nope")[0], 1)

    def test_put_back(self):
        self.ask("go")
        self.spawn("aa", "Fix slugs")
        self.edit("util.py", "    return text.lower()\n", "    text = text.strip()\n    return text.upper()\n", "aa")
        self.edit("auth.py", "return 429", "return 423")
        self.tick()
        self.assertEqual(self.aic("review", "back", "--unit", "util.py:slug")[0], 1)  # no reason
        code, out = self.aic("review", "back", "--unit", "util.py:slug", "--reason", "slugs are lower case", "--json")
        r = json.loads(out)
        self.assertEqual((code, sorted(r)), (0, ["body", "header", "receipt"]))
        self.assertIn("Why I want it put back: slugs are lower case", r["body"])
        self.assertIn('util.py:2-3, by your subagent "executor: Fix slugs"\n```diff\n-    return text.lower()\n'
                      '+    text = text.strip()\n+    return text.upper()\n```', r["body"])
        self.assertNotIn("423", r["body"])
        self.assertIn("including my own edits", r["body"])
        self.assertEqual(self.states()["util.py:slug"], (None, "pending"))  # rendered, not sent

        def fails(*a, **k):
            raise worker.WorkerError("no pane")
        with self.assertRaises(worker.WorkerError):
            self.send(r, fails)
        self.assertEqual(self.states()["util.py:slug"], (None, "pending"))
        self.send(r, lambda *a, **k: "%9")
        self.assertEqual(self.states(), {"app/log_in": (None, "pending"), "util.py:slug": (None, "sent-back")})
        self.edit("util.py", "    text = text.strip()\n", "", "aa")
        self.assertEqual(self.states()["util.py:slug"], (None, "pending"))
        r = review.back(self.root, "S1", 1, "why", concept="app/log_in", doc="app")
        self.assertIn("The concept: app/log_in (concept doc `app`, line 2)", r["body"])
        self.assertIn("auth.py:8-8, by you\n", r["body"])
        code = subprocess.run([sys.executable, watch.AIC_BIN, "render", "--prompt", "putback", "--input", "x"],
                              cwd=self.root, capture_output=True, text=True)
        self.assertIn("`aic review back` renders it", code.stderr)

    def test_accept_in_scope(self):
        self.send(self.build(2, 2))
        a = self.edit("auth.py", "return 429", "return 423")
        b = self.edit("auth.py", "return 0", "return 1")
        self.edit("tests/test_auth.py", "== 200", "== 201")
        self.edit("notes.py", 'login("a", "b")', 'login("a", "c")')
        self.edit("util.py", "text.lower()", "text.upper()")
        ids = {x["id"]: x["edits"][-1]["event"] for x in self.by_key(self.turn()).values()}
        self.assertEqual(ids["concept:app:app/log_in"], a)
        self.edit("auth.py", "return 1", "return 2")  # after it was on screen
        self.tick()
        seen = {k: v for k, v in ids.items() if "tests/" not in k}
        code, out = self.aic("review", "accept", "--in-scope", "--json", "--seen", json.dumps(seen))
        self.assertEqual((code, json.loads(out)), (0, {"accepted": ["app/log_in"], "skipped": [
            "app/log_in/count_failures", "app/notes/share", "tests/test_auth.py:test_login", "util.py:slug"]}))
        self.assertEqual(self.states(), {
            "app/log_in": ("in", "accepted"), "app/log_in/count_failures": ("in", "pending"),
            "app/notes/share": ("near", "pending"), "util.py:slug": ("outside", "pending"),
            "tests/test_auth.py:test_login": ("in", "pending")})
        code, out = self.aic("review", "accept", "--in-scope")
        self.assertEqual(out.strip(), "Accepted app/log_in/count_failures, tests/test_auth.py:test_login")
        self.assertEqual(json.loads(self.aic("review", "accept", "--in-scope", "--json")[1]),
                         {"accepted": [], "skipped": []})
        self.assertNotIn(b, ids["concept:app:app/log_in"])
        for bad in (["accept", "--in-scope", "--unit", "x"], ["back", "--in-scope"],
                    ["accept", "--in-scope", "--seen", "e"]):
            with self.assertRaises(SystemExit):
                self.aic("review", *bad)


class PutBackScopeTest(Project):
    """Undoing what the human asked to put back is in scope, and it puts nothing else in."""

    def back(self, unit=None, concept=None, **kw):
        self.tick()
        r = review.back(self.root, "S1", "last", "I don't want it", concept, "app" if concept else None, unit, **kw)
        self.send(r)
        return r["receipt"]["back"]["units"]

    def scopes(self):
        return {k: x["scope"] for k, x in self.by_key(self.turn()).items()}

    def test_with_a_build_in_the_same_turn(self):  # (as seen live)
        self.put("templates/list.html", "<h1>Notes</h1>\n<ul>{{ rows }}</ul>\n")
        self.put(".aic/docs/app.aic", DOC + "    list_notes\n    export_notes\n")
        self.compile(dict(CODE, **{"app/list_notes": ["templates/list.html"],
                                   "app/export_notes": ["templates/list.html"]}))
        self.tick()
        self.ask("polish it")
        self.edit("templates/list.html", "<h1>Notes</h1>", "<h1>My notes</h1>")
        self.back(concept="app/list_notes")
        r = self.build(2, 2)  # queued, so it lands in the put back's turn
        self.rec({"type": "attachment", "attachment": {"type": "queued_command",
                                                       "prompt": r["header"] + "\n\n" + r["body"]}})
        self.send(r, lambda *a, **k: "%9")
        self.edit("templates/list.html", "<h1>My notes</h1>", "<h1>Notes</h1>")
        self.edit("auth.py", "return 429", "return 423")
        self.edit("util.py", "text.lower()", "text.upper()")
        self.assertEqual(self.scopes(), {"app/list_notes": "in", "app/export_notes": "in", "app/log_in": "in",
                                         "util.py:slug": "outside"})
        self.assertEqual(self.turn()["scope"], {"keys": ["app/log_in", "app/list_notes"], "units": 4})

    def test_a_new_function_a_deleted_one_and_a_rename(self):
        self.ask("go")
        self.edit("util.py", "    return text.lower()\n", "    return text.lower()\n\n\ndef helper(a):\n    return a\n")
        self.assertEqual(self.back(unit="util.py:helper"), ["util.py:helper"])
        self.edit("util.py", "\n\ndef helper(a):\n    return a\n", "")
        self.assertEqual(self.scopes(), {"util.py:helper": "in"})
        self.ask("go on")
        self.edit("auth.py", "def failures(user):\n    return 0\n", "")
        self.assertEqual(self.back(concept="app/log_in/count_failures"), ["auth.py:failures"])
        self.edit("auth.py", "    return 200\n", "    return 200\n\n\ndef failures(user):\n    return 0\n")
        self.assertEqual(self.scopes(), {"app/log_in/count_failures": "in"})
        self.ask("and on")
        self.edit("notes.py", "def rename(note, title):", "def retitle(note, title):")
        self.assertEqual(self.back(concept="app/notes"), ["notes.py:rename", "notes.py:retitle"])
        self.compile(dict(CODE, **{"app/notes": ["notes.py:share", "notes.py:retitle"]}))  # (after that turn)
        self.edit("notes.py", "def retitle(note, title):", "def rename(note, title):")
        self.assertEqual(set(self.scopes().values()), {"in"})

    def test_it_puts_nothing_else_in(self):
        self.ask("go")
        self.edit("auth.py", "return 429", "return 423")
        self.back(concept="app/log_in")
        self.edit("auth.py", "return 423", "return 429")
        self.edit("auth.py", "import os\n", "import re\n")                              # the same file, its imports
        self.edit("auth.py", "return 0\n", "return 0\n\n\ndef reset(user):\n    pass\n")  # new code in it
        self.edit("notes.py", 'login("a", "b")', 'login("a", "c")')                   # a caller
        self.edit("tests/test_auth.py", "== 200", "== 201")                           # its test
        self.assertEqual(self.scopes(), {
            "app/log_in": "in", "auth.py": "outside", "auth.py:reset": "outside", "app/notes/share": "outside",
            "tests/test_auth.py:test_login": "outside"})

    def test_only_a_delivered_well_formed_one(self):
        self.ask("go")
        self.edit("auth.py", "return 429", "return 423")
        self.tick()
        r = review.back(self.root, "S1", 1, "no", "app/log_in", "app")
        r["receipt"]["back"]["units"] = "auth.py"
        with self.assertRaisesRegex(worker.WorkerError, "bad receipt: back"):
            self.send(r)
        del r["receipt"]["back"]["units"]  # (an editor that rendered it before this: as it was then)
        self.send(r)
        self.assertIsNone(self.turn()["scope"])


if __name__ == "__main__":
    unittest.main()
