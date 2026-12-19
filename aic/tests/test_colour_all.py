"""Colour for every command: the same kind of token looks the same everywhere, and plain output is untouched."""
import io
import json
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
from aic import cli, compiler, history, paths, readers, style, worker  # noqa: E402

NO_ENV = {"NO_COLOR": "", "FORCE_COLOR": "", "CLICOLOR_FORCE": "", "AIC_PROGRESS": "", "CLAUDECODE": "",
          "AIC_ROLE": ""}  # (these tests may run inside Claude Code)
PATH = "\x1b[38;5;173m"  # a file path
ERR = "\x1b[1;38;5;9m"  # `aic:` of an error


class TokenKindsTest(unittest.TestCase):
    def setUp(self):
        self.on = style.Style(True)

    def tags(self, s):
        return style.ANSI.sub(lambda m: "<%s>" % m.group()[2:-1], s)

    def test_file_paths_are_one_colour_in_every_shape(self):
        on = self.on
        for text in ("/tmp/x/start", "~/.config/aic", "./start", ".aic/docs/flask.aic", "templates/login.html", "notes.py"):
            self.assertEqual(self.tags(on.auto("in %s now" % text)), "in <38;5;173>%s<0> now" % text, text)
        self.assertEqual(self.tags(on.auto("notes.py:79-86")), "<38;5;173>notes.py<0><36>:79-86<0>")
        self.assertEqual(self.tags(on.auto("notes.py:share")), "<38;5;173>notes.py<0><2>:<0><1>share<0>")
        # not paths: words with a slash, concept keys, URL paths of a route
        for text in ("and/or", "app/notes/share", "1/2"):
            self.assertEqual(on.auto(text), text, text)
        self.assertIn("<34>/notes/<0>", self.tags(on.auto("GET /notes/<int:id>")))

    def test_quoted_names_ids_code_and_concept_lines(self):
        on = self.on
        self.assertEqual(self.tags(on.auto("no doc 'nodoc' here")), "no doc <2>'<0><1>nodoc<0><2>'<0> here")
        self.assertEqual(on.auto("it's not isn't ok"), "it's not isn't ok")  # (apostrophes are not quotes)
        self.assertEqual(self.tags(on.auto("run `aic docs`")), "run <36>`aic docs`<0>")
        sid = "e4d46b78-ef1e-42e7-a452-6c7498aa4853"
        self.assertEqual(self.tags(on.auto(sid)), "<2>%s<0>" % sid)
        self.assertEqual(self.tags(on.auto("pick one:\n  L40 app/share\n  L41 app/share/note")),
                         "pick one:\n  <36>L40<0> <2>app/<0><1>share<0>\n  <36>L41<0> <2>app/share/<0><1>note<0>")

    def test_asides_keep_their_paths_and_prose_only_its_code(self):
        on = self.on
        self.assertEqual(self.tags(on.auto("a (hooks: .claude/x.json) b")), "a <2>(hooks: <0><38;5;173>.claude/x.json<0><2>)<0> b")
        self.assertEqual(self.tags(on.auto("(1 hop)")), "<2>(1 hop)<0>")
        self.assertEqual(self.tags(on.prose("doc (`x.py`) (see)")), "doc (<36>`x.py`<0>) (see)")
        self.assertEqual(self.tags(on.auto("or (`aic docs`)")), "or <2>(<0><36>`aic docs`<0><2>)<0>")
        self.assertEqual(self.tags(on.prose("12 (see) auth.py:26 and `x` @a.py")),
                         "12 (see) <38;5;173>auth.py<0><36>:26<0> and <36>`x`<0> <36>@a.py<0>")

    def test_md_gutters_sections_and_aic_prompts(self):
        on = self.on
        text = "== THE DOC ==\n```\n  78| x = 1\n 100| y\n```\n12 items L5 and (a)"
        t = self.tags(on.md(text))
        self.assertIn("<1;36>== THE DOC ==<0>", t)
        self.assertIn("<36>  78|<0> x = 1", t)
        self.assertIn("<36> 100|<0> y", t)
        self.assertTrue(t.endswith("12 items L5 and (a)"), t)  # (model prose: its numbers and asides are its own)
        self.assertTrue(self.tags(on.md(text, True)).endswith("<1>12<0> items <36>L5<0> and <2>(a)<0>"))
        for aic in (False, True):
            self.assertEqual(style.strip(on.md(text, aic)), text)
            self.assertEqual(style.PLAIN.md(text, aic), text)

    def test_values_read_as_python_shows_them(self):
        d = {"a": "/tmp/x.py", "n": 1, "l": [1, "z"], "t": (1,), "e": {}, "b": None, "q": True, "s": "it's"}
        self.assertEqual(style.strip(self.on.value(d)), str(d))
        self.assertEqual(style.PLAIN.value(d), str(d))
        self.assertIn("<36>'a'<0>: <2>'<0><38;5;173>/tmp/x.py<0><2>'<0>", self.tags(self.on.value(d)))

    def test_help_and_errors(self):
        ap = style.Parser(prog="t")
        ap.add_argument("--color", choices=["auto", "always", "never"], default="auto")
        ap.add_argument("--doc", help="the doc")
        ap.add_argument("name")
        plain, out = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, NO_ENV):
            ap.print_help(plain)
            with mock.patch("sys.argv", ["t", "--color", "always", "x"]):
                ap.parse_args()
            ap.print_help(out)
        self.assertNotIn("\x1b", plain.getvalue())
        self.assertEqual(style.strip(out.getvalue()), plain.getvalue())
        self.assertIn("\x1b[1;36musage:\x1b[0m", out.getvalue())
        self.assertIn("\x1b[1;36mpositional arguments:\x1b[0m", out.getvalue())
        self.assertIn("\x1b[36m--doc\x1b[0m", out.getvalue())
        err = io.StringIO()
        with mock.patch.dict(os.environ, NO_ENV), mock.patch("sys.stderr", err), \
                mock.patch("sys.argv", ["t", "--color=always"]), self.assertRaises(SystemExit):
            ap.parse_args()
        self.assertIn("\x1b[1;38;5;9merror:\x1b[0m", err.getvalue())
        self.assertEqual(style.strip(err.getvalue()).split("\n")[-2], "t: error: the following arguments are required: name")


class EveryCommandTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        worker.init(self.root, "/x/bin/aic")
        paths.write_text(os.path.join(self.root, ".aic", "docs", "spec.md"), "<!-- aic: compile -->\n# S\n")

    def run_cli(self, *argv, env=None, patches=()):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, dict(NO_ENV, **(env or {}))), mock.patch("os.getcwd", lambda: self.root), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            for p in patches:
                p.start()
            try:
                code = cli.main(list(argv))
            finally:
                mock.patch.stopall()
        return code, out.getvalue(), err.getvalue()

    def both(self, *argv, **kw):
        """(plain, forced) outputs of one command: stdout and stderr together; the words never differ."""
        _, o0, e0 = self.run_cli(*argv, **kw)
        _, o1, e1 = self.run_cli(*argv, env={"FORCE_COLOR": "1"}, **kw)
        self.assertNotIn("\x1b", o0 + e0, argv)
        self.assertEqual((style.strip(o1), style.strip(e1)), (o0, e0), argv)
        return (o0, e0), (o1, e1)

    def test_status_and_values(self):
        _, (out, _) = self.both("status")
        self.assertIn("\x1b[36mroot\x1b[0m: " + PATH + self.root, out)
        self.assertIn("\x1b[2mFalse\x1b[0m", out)

    def test_listings_and_messages(self):
        for argv in (["docs"], ["prompts"], ["prompts", "--compiler"], ["grant"], ["history"], ["skill"], ["usage"]):
            _, (out, _) = self.both(*argv)
            self.assertIn("\x1b[", out, argv)
        _, (out, _) = self.both("skill")
        self.assertIn(PATH + ".claude/skills/aic-prompts/SKILL.md", out)
        with mock.patch.object(worker, "sessions", lambda r: [
                {"session_id": "e4d46b78-ef1e-42e7-a452-6c7498aa4853", "attached": True, "state": "idle", "title": "t"}]):
            _, (out, _) = self.both("sessions")
        self.assertIn("\x1b[1;32m*\x1b[0m", out)
        self.assertIn("\x1b[38;5;10midle\x1b[0m", out)

    def test_init_in_a_fresh_project(self):
        self.root = tempfile.mkdtemp()
        _, o, e = self.run_cli("init", env={"FORCE_COLOR": "1"}, patches=(  # (never a real venv: it downloads)
            mock.patch.object(readers, "ensure_venv", lambda out: True),))
        self.assertIn("\x1b[1;32m Initialized\x1b[0m aic in " + PATH + self.root, o)
        self.assertIn("\x1b[1;38;5;10mnote\x1b[0m: restart", o)
        self.assertIn(PATH + ".claude/settings.local.json", o)

    def test_grants_and_history_lines(self):
        grants = [{"session_id": "e4d46b78-ef1e-42e7-a452-6c7498aa4853", "doc": "flask", "active": False,
                   "expires": time.time() + 60, "backup": ".aic/backups/flask.aic.bak"}]
        items = [{"kind": "prompt", "session": "e4d46b78x", "text": "do @notes.py:share"}]
        for argv, name, val, want in (
                (("grant",), "grants", grants, "\x1b[33mwaiting for its prompt\x1b[0m"),
                (("history",), "prompts", items, "\x1b[36m@notes.py:share\x1b[0m")):
            target = (worker, name) if name == "grants" else (history, name)
            with mock.patch.object(*target, lambda r, v=val: v), mock.patch.object(history, "questions", lambda r: []):
                _, (out, _) = self.both(*argv)
            self.assertIn(want, out)
        _, out, _ = self.run_cli("grant", env={"FORCE_COLOR": "1"},
                                 patches=[mock.patch.object(worker, "grants", lambda r: grants)])
        self.assertIn(PATH + ".aic/backups/flask.aic.bak", out)

    def test_errors_name_their_paths_and_quoted_names(self):
        code, out, err = self.run_cli("render", "--prompt", "nosuch", env={"FORCE_COLOR": "1"})
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith(ERR + "aic\x1b[0m: no prompt template \x1b[2m'\x1b[0m\x1b[1mnosuch\x1b[0m"), err)
        self.assertIn(PATH + os.path.join(self.root, ".aic", "prompts") + "\x1b[0m", err)
        _, _, plain = self.run_cli("render", "--prompt", "nosuch")
        self.assertEqual(style.strip(err), plain)
        self.assertNotIn("\x1b", plain)

    def test_help_and_usage_errors_are_coloured_on_a_terminal_only(self):
        for argv in (["-h"], ["touch", "-h"]):
            with self.assertRaises(SystemExit):
                self.run_cli(*argv)
        out = io.StringIO()
        with mock.patch.dict(os.environ, dict(NO_ENV, FORCE_COLOR="1")), mock.patch("sys.stdout", out), \
                self.assertRaises(SystemExit):
            cli.main(["touch", "-h"])
        self.assertIn("\x1b[1;36musage:\x1b[0m aic touch [\x1b[36m-h\x1b[0m]", out.getvalue())
        plain, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, NO_ENV), mock.patch("sys.stdout", plain), self.assertRaises(SystemExit):
            cli.main(["touch", "-h"])
        self.assertNotIn("\x1b", plain.getvalue())
        self.assertEqual(style.strip(out.getvalue()), plain.getvalue())
        with mock.patch.dict(os.environ, dict(NO_ENV, FORCE_COLOR="1")), mock.patch("sys.stderr", err), \
                self.assertRaises(SystemExit):
            cli.main(["compile", "a", "--doc", "b"])
        self.assertIn("\x1b[1;38;5;9merror:\x1b[0m compile: FILE or --doc, not both", err.getvalue())

    def test_color_flag_on_every_command(self):
        _, o, _ = self.run_cli("docs", "--color", "always")
        self.assertIn("\x1b[", o)
        _, o, _ = self.run_cli("docs", "--color", "never", env={"FORCE_COLOR": "1"})
        self.assertNotIn("\x1b", o)
        _, o, _ = self.run_cli("prompts", "--color=always")
        self.assertIn("\x1b[1mbuild\x1b[0m", o)
        _, o, _ = self.run_cli("prompts", env={"FORCE_COLOR": "1", "NO_COLOR": "1"})
        self.assertNotIn("\x1b", o)
        _, o, _ = self.run_cli("prompts")  # (not a terminal)
        self.assertNotIn("\x1b", o)
        _, o, _ = self.run_cli("compile", "--doc", "spec", "--print", "--color", "always", env={"CLAUDECODE": "1"})
        self.assertNotIn("\x1b", o)  # (an agent's shell: never)

    def test_json_stays_json_and_what_is_sent_stays_plain(self):
        for argv in (["docs"], ["status"], ["prompts"], ["grant"], ["history"], ["usage"]):
            _, o, e = self.run_cli(*argv, "--json", "--color", "always", env={"FORCE_COLOR": "1"})
            self.assertNotIn("\x1b", o + e, argv)
            json.loads(o)
        _, o, e = self.run_cli("render", "--prompt", "message", "--input", "see `x` and 12 and notes.py:3 and @a.py",
                               "--json", "--color", "always", env={"FORCE_COLOR": "1"})
        r = json.loads(o)
        self.assertNotIn("\x1b", r["header"] + r["body"] + e)
        _, o, _ = self.run_cli("render", "--prompt", "message", "--input", "see `x` and 12 and notes.py:3 and @a.py",
                               env={"FORCE_COLOR": "1"})
        self.assertIn("\x1b[36m`x`\x1b[0m", o)  # (the preview for a person is coloured, the JSON above is not)
        self.assertEqual(style.strip(o), "%s\n----\n%s\n" % (r["header"], r["body"]))

    def test_dry_run_prompts_are_previews_only(self):
        with mock.patch.object(paths, "attached", lambda r: "S1"):
            code, out, _ = self.run_cli("ask", "--print", "how is it shared", env={"FORCE_COLOR": "1"})
            _, plain, _ = self.run_cli("ask", "--print", "how is it shared")
            sent = compiler.ask_prompt(self.root, "S1", "how is it shared", None, False, "spec", None)["prompt"]
        self.assertIn("\x1b[1;36m== ", out)  # (its section names)
        self.assertEqual(style.strip(out), plain)
        self.assertNotIn("\x1b", sent)
        self.assertIn(sent, plain)


if __name__ == "__main__":
    unittest.main()
