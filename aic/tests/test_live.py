"""Colour rules (style.py), live model-call feedback (live.py) and usage records."""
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
from aic import cli, compiler, concepts, fixes, history, live, paths, style, usage, worker  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
NO_ENV = {"NO_COLOR": "", "FORCE_COLOR": "", "CLICOLOR_FORCE": "", "AIC_PROGRESS": "", "CLAUDECODE": "",
          "AIC_ROLE": ""}  # (these tests may run inside Claude Code)


class Tty(io.StringIO):
    def isatty(self):
        return True


def fixture(root):
    """The recorded stream of one real `claude -p --output-format stream-json --include-partial-messages`
    call (a Read, then a one-sentence answer), with its project path as `root`."""
    with open(os.path.join(HERE, "stream_fixture.jsonl"), encoding="utf-8") as f:
        return [json.loads(l.replace("/ROOT", root)) for l in f if l.strip()]


class ColourRulesTest(unittest.TestCase):
    def test_per_stream_and_environment(self):
        with mock.patch.dict(os.environ, NO_ENV):
            self.assertTrue(style.enabled(Tty()))
            self.assertFalse(style.enabled(io.StringIO()))  # not a terminal: plain
            self.assertFalse(style.enabled(object()))  # (no isatty at all)
            self.assertTrue(style.enabled(io.StringIO(), "always"))
            self.assertFalse(style.enabled(Tty(), "never"))
        with mock.patch.dict(os.environ, dict(NO_ENV, NO_COLOR="1")):
            self.assertFalse(style.enabled(Tty()))
        for k in ("FORCE_COLOR", "CLICOLOR_FORCE"):
            with mock.patch.dict(os.environ, dict(NO_ENV, **{k: "1"})):
                self.assertTrue(style.enabled(io.StringIO()), k)
            with mock.patch.dict(os.environ, dict(NO_ENV, **{k: "0"})):
                self.assertFalse(style.enabled(io.StringIO()), k)
        with mock.patch.dict(os.environ, dict(NO_ENV, NO_COLOR="1", FORCE_COLOR="1")):
            self.assertFalse(style.enabled(io.StringIO()))  # NO_COLOR wins over forcing

    def test_status_lines_are_cargo_aligned(self):
        st = style.PLAIN
        self.assertEqual(st.status("Compiling", "app"), "   Compiling app")
        self.assertEqual(st.say("hold armed: worker stops"), "        Hold armed: worker stops")
        on = style.Style(True)
        self.assertEqual(style.strip(on.status("Finished", "in 3.4s")), "    Finished in 3.4s")
        self.assertIn("\x1b[", on.status("Finished", "x"))
        self.assertEqual(on.pad("bold", "ab", 4), "\x1b[1mab\x1b[0m  ")

    def test_text_views_colour_only(self):
        """Coloured views are the plain ones plus escapes: the words never change."""
        on = style.Style(True)
        touch = {"concept": {"line": 3, "key": "app/log_in", "text": "log_in", "note": "", "status": "to-build"},
                 "code": [{"file": "auth.py", "start": 1, "end": 9, "symbol": "login"}], "shared": [
                     {"line": 5, "key": "app/lock", "text": "lock", "code": ["auth.py:login"]}], "tests": []}
        find = {"matches": [{"line": 3, "key": "app/log_in", "why": "it logs in", "code": [
            {"file": "auth.py", "start": 1, "end": 9, "symbol": "login"}]}]}
        prop = {"fixes": [{"id": 1, "title": "Name it", "conflicts": [2], "edits": [
            {"line": 4, "old": "a", "new": "b"}]}], "rejected": [{"title": "x", "reason": "y"}],
            "skipped": [{"item": 2, "reason": "z"}]}
        hist = [{"kind": "prompt", "session": "abcdef123", "text": "do it"}]
        for plain, coloured in ((concepts.touch_text(touch), concepts.touch_text(touch, on)),
                                (concepts.find_text(find), concepts.find_text(find, on)),
                                (fixes.describe(prop), fixes.describe(prop, on)),
                                (history.text(hist), history.text(hist, st=on))):
            self.assertNotIn("\x1b", plain)
            self.assertIn("\x1b[", coloured)
            self.assertEqual(style.strip(coloured), plain)
        self.assertIn("app/log_in (line 3) [to-build]\ncode:\n  auth.py:1-9  login\nshares code with:\n"
                      "  L5 app/lock  via auth.py:login\ntests:\n  (none)", concepts.touch_text(touch))


class TokenTest(unittest.TestCase):
    """The shared token helpers: one look per kind of thing, in every command."""

    def setUp(self):
        self.on = style.Style(True)

    def tags(self, s):
        return style.ANSI.sub(lambda m: "<%s>" % m.group()[2:-1], s)

    def test_helpers(self):
        on = self.on
        self.assertEqual(self.tags(on.route("GET,POST /notes/<int:note_id>/share")),
                         "<1;35>GET,POST<0> <34>/notes/<0><2;3;34><int:note_id><0><34>/share<0>")
        self.assertEqual([self.tags(on.code(c)) for c in (200, 302, 404, 500)],
                         ["<32>200<0>", "<36>302<0>", "<33>404<0>", "<31>500<0>"])
        self.assertEqual(self.tags(on.data("table:notes")), "<2>table:<0><35>notes<0>")
        self.assertEqual(self.tags(on.unit("auth.py:login")), "<38;5;173>auth.py<0><2>:<0><1>login<0>")
        self.assertEqual(self.tags(on.unit("templates/a.html")), "<38;5;173>templates/a.html<0>")
        self.assertEqual(self.tags(on.key("app/notes/share")), "<2>app/notes/<0><1>share<0>")
        self.assertEqual(self.tags(on.span("auth.py", 3, 9)), "<38;5;173>auth.py<0><36>:3-9<0>")
        self.assertEqual(self.tags(on.line(12)), "<36>L12<0>")
        self.assertEqual([self.tags(on.state(x)) for x in ("ok", "to-build", "mismatch", "unspecified", "guessed")],
                         ["<32>ok<0>", "<33>to-build<0>", "<31>mismatch<0>", "<33>unspecified<0>", "<2>guessed<0>"])
        self.assertEqual(self.tags(on.figures("in 3.6s · $0.02")), "<2>in <0>3.6<2>s · $<0>0.02")

    def test_auto(self):
        on = self.on
        t = self.tags(on.auto("reached from GET,POST /auth/login (1 hop); codes 302, 404; data table:attempts, "
                              "store.py:LIMIT at auth.py:10-12 L5 -> %9 @auth.py:3"))
        for want in ("<1;35>GET,POST<0> <34>/auth/login<0>", "<2>(1 hop)<0>", "codes <36>302<0>, <33>404<0>",
                     "<2>table:<0><35>attempts<0>", "<38;5;173>store.py<0><2>:<0><1>LIMIT<0>", "<38;5;173>auth.py<0><36>:10-12<0>",
                     "<36>L5<0>", "<36>-><0>", "<36>%9<0>", "<36>@auth.py:3<0>"):
            self.assertIn(want, t)
        self.assertEqual(on.auto("/tmp/claude-1000/s/17656"), on.path("/tmp/claude-1000/s/17656"))  # (digits in a path are the path)
        samples = ["submitted to %9: queued", "error handler 404,429 (+2 more)", "12.4k in / 380 out",
                   "no doc 'x' (try `aic docs`)", "GET /a/<id> -> b.py:f"]
        for x in samples:  # colour only: the words never change
            self.assertEqual(style.strip(on.auto(x)), x)
            self.assertEqual(style.PLAIN.auto(x), x)

    def test_md_and_values(self):
        on = self.on
        text = "# Title\nsee `f()` and @a.py\n```diff\n@@ -1 +1 @@\n-old\n+new\n```\nplain"
        md = self.tags(on.md(text))
        for want in ("<1;36># Title<0>", "<36>`f()`<0>", "<36>@a.py<0>", "<36>@@ -1 +1 @@<0>", "<31>-old<0>",
                     "<32>+new<0>", "<2>```diff<0>"):
            self.assertIn(want, md)
        self.assertEqual(style.strip(on.md(text)), text)
        self.assertEqual(style.PLAIN.md(text), text)
        self.assertEqual([self.tags(on.value(v)) for v in (True, False, None, 3)],
                         ["<32>True<0>", "<2>False<0>", "<2>None<0>", "<1>3<0>"])


class ConceptTextColourTest(unittest.TestCase):
    """touch, find and graph output: every token coloured, the words unchanged."""

    def tags(self, s):
        return style.ANSI.sub(lambda m: "<%s>" % m.group()[2:-1], s)

    def test_touch(self):
        r = {"concept": {"line": 24, "key": "app/session", "text": "session", "note": "", "status": "mismatch"},
             "code": [{"file": "auth.py", "start": 82, "end": 85, "symbol": "load_user"}], "shared": [],
             "tests": [],
             "entries": [{"label": "hook before_app_request", "id": "auth.py:load_user", "hops": 0},
                         {"label": "GET /notes/<int:note_id>", "id": "notes.py:view", "hops": 1},
                         {"label": "error handler 404,500", "id": "errors.py:render", "hops": 2}],
             "callers": [{"id": "notes.py:view", "calls": ["auth.py:login_required"], "guessed": [
                 "auth.py:login_required"], "concepts": [{"line": 32, "key": "app/notes/view_note"}]},
                 {"id": "notes.py:count", "calls": ["auth.py:login_required"], "concepts": []}],
             "codes": [{"code": 302, "abort": False, "unit": "auth.py:login_required", "handled_by": []},
                       {"code": 404, "abort": True, "unit": "notes.py:view", "handled_by": ["errors.py:render"]}],
             "error_calls": [{"from": "auth.py:login", "to": "auth.py:record"}],
             "data": [{"symbol": "table:users", "shared": [{"line": 9, "key": "app/sign_up"},
                                                           {"line": 10, "key": "app/sign_up/check"}]},
                      {"symbol": "g:user", "shared": []}],
             "templates": [{"id": "templates/login.html", "by": "auth.py:login"}]}
        plain, on = concepts.touch_text(r), concepts.touch_text(r, style.Style(True))
        self.assertEqual(style.strip(on), plain)
        t = self.tags(on)
        for want in ("<2>app/<0><1>session<0>", "<31>mismatch<0>", "<38;5;173>auth.py<0><36>:82-85<0>  <1>load_user<0>",
                     "<2>hook<0><36> before_app_request<0>", "<1;35>GET<0> <34>/notes/<0><2;3;34><int:note_id><0>",
                     "<2>error handler<0> <33>404<0>,<31>500<0>", "<2>(1 hop)<0>", "<36>-><0>", "<2> (guessed)<0>",
                     "<36>L32<0> <2>app/notes/<0><1>view_note<0>", "<2>(no concept)<0>", "<36>302<0>",
                     "<33>404<0>  <2>abort in <0><38;5;173>notes.py<0><2>:<0><1>view<0>", "<2>table:<0><35>users<0>",
                     "<2> (+1 under it)<0>", "<1;36>status codes:<0>", "<1;36>templates:<0>"):
            self.assertIn(want, t)
        f = {"matches": [{"line": 3, "key": "app/log_in", "why": "it logs in", "code": [
            {"file": "auth.py", "start": 1, "end": 9, "symbol": "login"},
            {"file": "t.html", "start": 1, "end": 2, "symbol": ""}]}, {"line": 4, "key": "x", "why": "w", "code": []}]}
        self.assertEqual(style.strip(concepts.find_text(f, style.Style(True))), concepts.find_text(f))
        self.assertIn("auth.py:1-9 login, t.html:1-2\n", concepts.find_text(f))

    def test_graph(self):
        from aic import graph
        g = {"units": {"a.py:f": {"entry": {"kind": "route", "label": "GET /a/<int:i>"}, "calls": ["b.py:g"],
                                  "codes": [404], "aborts": [404], "data": ["table:t"], "reached_from": {}},
                       "b.py:g": {}}, "entries": ["a.py:f"]}
        r = {"graph": g, "units": {"a.py:f": g["units"]["a.py:f"]}, "concept": {"key": "app/a", "line": 2}}
        plain, on = graph.view_text(r), graph.view_text(r, style.Style(True))
        self.assertEqual(style.strip(on), plain)
        self.assertTrue(plain.startswith("app/a (line 2): 1 units\na.py:f  [GET /a/<int:i>]\n"), plain)
        self.assertIn("<33>404<0><2> (abort)<0>", self.tags(on))
        whole = {"graph": g, "units": g["units"]}
        self.assertEqual(style.strip(graph.view_text(whole, style.Style(True))), graph.view_text(whole))


class CliColourTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        worker.init(self.root, "/x/bin/aic")
        paths.write_text(os.path.join(self.root, ".aic", "docs", "spec.md"), "<!-- aic: compile -->\n# S\n")

    def run_cli(self, *argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, dict(NO_ENV, **(env or {}))), mock.patch("os.getcwd", lambda: self.root), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_forced_colour_but_never_for_json_or_no_color(self):
        _, out, _ = self.run_cli("docs", env={"FORCE_COLOR": "1"})
        self.assertIn("\x1b[", out)
        self.assertEqual(style.strip(out).split(), ["spec", "compile"])
        _, out, _ = self.run_cli("docs", "--json", env={"FORCE_COLOR": "1"})
        self.assertNotIn("\x1b", out)
        self.assertEqual(json.loads(out)[0]["name"], "spec")
        _, out, _ = self.run_cli("docs", env={"FORCE_COLOR": "1", "NO_COLOR": "1"})
        self.assertNotIn("\x1b", out)
        _, out, _ = self.run_cli("docs")  # not a terminal (Neovim's subprocess): plain
        self.assertNotIn("\x1b", out)

    def test_errors_are_coloured_on_stderr_only_when_it_is_a_terminal(self):
        code, out, err = self.run_cli("touch", "x", env={"FORCE_COLOR": "1"})
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("\x1b["), err)
        code, _, err = self.run_cli("touch", "x")
        self.assertTrue(err.startswith("aic: "), err)

    def test_hook_output_is_never_coloured(self):
        paths.write_text(os.path.join(self.root, ".aic", "sessions", "S1", "hold"), "1")
        data = {"hook_event_name": "PreToolUse", "session_id": "S1", "cwd": self.root, "tool_name": "Edit",
                "transcript_path": "/t.jsonl"}
        worker.hold(self.root, "S1")
        out = Tty()
        with mock.patch.dict(os.environ, dict(NO_ENV, FORCE_COLOR="1", TMUX_PANE="%9")), \
                mock.patch("sys.stdin", io.StringIO(json.dumps(data))), mock.patch("sys.stdout", out):
            self.assertEqual(cli.main(["hook"]), 0)
        self.assertNotIn("\x1b", out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_quiet_flag(self):
        with mock.patch.object(compiler, "run_claude", lambda *a, **k: {"result": "ok"}), \
                mock.patch.object(paths, "attached", lambda r: "S1"):
            self.run_cli("ask", "-q", "why?")
            self.assertTrue(live.QUIET)
            self.assertFalse(live.showing(Tty()))
            self.run_cli("ask", "why?")
            self.assertFalse(live.QUIET)
            with mock.patch.dict(os.environ, NO_ENV):
                self.assertTrue(live.showing(Tty()))


class CallTest(unittest.TestCase):
    """A Call fed the recorded stream: status line, snippets, Finished line, progress file."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, ".aic"))

    def progress(self):
        d = os.path.join(self.root, ".aic", "progress")
        files = os.listdir(d)
        self.assertEqual(len(files), 1, files)
        return paths.read_json(os.path.join(d, files[0]))

    def test_recorded_stream(self):
        out = Tty()
        with mock.patch.dict(os.environ, NO_ENV):
            call = live.Call("ask", "spec", "opus", self.root, out=out, show=True)
        evs = fixture(self.root)
        seen = []
        for ev in evs[:-1]:
            call(ev)
            call.written = 0  # (no throttling in the test)
            call._write()
            seen.append((call.line(), self.progress()))
        lines = [style.strip(l) for l, _ in seen]
        self.assertTrue(any("Asking spec" in l and "sonnet-5-5" in l and "Read aic/history.py" in l for l in lines),
                        lines)
        self.assertTrue(any(l.startswith("      Asking") for l in lines))  # (cargo's 12 columns)
        self.assertTrue(any("is_" not in l and "implements the" in l for l in lines))  # the answer streaming in
        self.assertTrue(any(p["doing"].startswith("Read aic/history.py:1-10") for _, p in seen), seen[-1][1])
        self.assertEqual(seen[-1][1]["state"], "running")
        call.finish(evs[-1])
        call.close()
        text = style.strip(out.getvalue())
        self.assertIn("    Finished ask spec in ", text)
        self.assertIn("· 17.7k in / 195 out · cache 11.9k · $0.03 · 1 tool call\n", text)
        self.assertNotIn("implements the", text)  # the last text block is the answer: the command prints it
        p = self.progress()
        self.assertEqual((p["state"], p["tools"], p["task"], p["doc"]), ("done", 1, "ask", "spec"))
        self.assertTrue(p["summary"].startswith("Finished ask spec in "))

    def test_thinking_and_commentary_become_snippets(self):
        out = Tty()
        with mock.patch.dict(os.environ, NO_ENV):
            call = live.Call("find", "app", "sonnet", self.root, out=out, show=True)
        call({"type": "stream_event", "event": {"type": "content_block_start", "index": 0,
                                                "content_block": {"type": "thinking", "thinking": ""}}})
        call({"type": "stream_event", "event": {"type": "content_block_delta", "index": 0,
                                                "delta": {"type": "thinking_delta", "thinking": "the login path"}}})
        self.assertIn("thinking", call.line())
        self.assertIn("the login path", call.line())
        call({"type": "assistant", "message": {"id": "m1", "content": [
            {"type": "thinking", "thinking": "the login path\nis in auth"}]}})
        call({"type": "assistant", "message": {"id": "m1", "content": [{"type": "text", "text": "Checking callers"}]}})
        call({"type": "assistant", "message": {"id": "m1", "content": [
            {"type": "tool_use", "name": "Grep", "input": {"pattern": "record_failure"}}]}})
        call({"type": "user", "message": {"content": [{"type": "tool_result", "is_error": True,
                                                        "content": "no such file"}]}})
        call.close()
        text = style.strip(out.getvalue())
        self.assertIn("             thinking: the login path is in auth\n", text)
        self.assertIn("             Checking callers\n", text)
        self.assertIn("      Failed Grep record_failure: no such file\n", text)
        self.assertEqual(self.progress()["state"], "error")  # closed without a result: interrupted

    def test_not_shown_without_a_terminal(self):
        out = io.StringIO()
        call = live.Call("compile", "spec", "sonnet", self.root, out=out)
        for ev in fixture(self.root):
            call(ev)
        call.finish(fixture(self.root)[-1])
        call.close()
        self.assertEqual(out.getvalue(), "")  # nothing on a non-terminal...
        self.assertEqual(self.progress()["state"], "done")  # ...but editors still get the progress file

    def test_numbers(self):
        self.assertEqual([live.k(n) for n in (380, 9100, 12449, 412000, 1200000)], ["380", "9.1k", "12.4k", "412k",
                                                                                     "1.2M"])
        self.assertEqual(live.doing("Read", {"file_path": "/r/a.py", "offset": 10, "limit": 31}, "/r"), "Read a.py:10-40")
        self.assertEqual(live.doing("Grep", {"pattern": "record_failure"}), "Grep record_failure")

    def test_sweep_keeps_uncollected_results(self):
        d = os.path.join(self.root, ".aic", "progress")
        paths.write_json(os.path.join(d, "999999999-1.json"), {"state": "running"})  # a dead process
        paths.write_json(os.path.join(d, "999999999-2.json"), {"state": "done", "summary": "x"})
        live._sweep(d)
        self.assertEqual(os.listdir(d), ["999999999-2.json"])


class RunClaudeTest(unittest.TestCase):
    """run_claude with a fake `claude` replaying the recorded stream."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, ".aic"))
        self.bin = os.path.join(self.root, "bin")
        os.makedirs(self.bin)
        self.args = os.path.join(self.root, "args")
        events = os.path.join(self.root, "events.jsonl")
        with open(events, "w") as f:
            f.write("".join(json.dumps(e) + "\n" for e in fixture(self.root)))
        with open(os.path.join(self.bin, "claude"), "w") as f:
            f.write('#!/bin/sh\ncat >/dev/null\necho "$@" > \'%s\'\ncase "$*" in\n'
                    '  *stream-json*) cat \'%s\' ;;\n'
                    '  *) tail -n 1 \'%s\' ;;\nesac\n' % (self.args, events, events))
        os.chmod(os.path.join(self.bin, "claude"), 0o755)
        self.sdir = os.path.join(self.root, ".aic", "concepts")
        self.env = dict(NO_ENV, PATH=self.bin + os.pathsep + os.environ["PATH"], HOME=os.path.join(self.root, "h"))

    def run_claude(self, env):
        err = io.StringIO()
        with mock.patch.dict(os.environ, dict(self.env, **env)), mock.patch("sys.stderr", err), \
                mock.patch("sys.stdout", io.StringIO()) as out:
            r = compiler.run_claude(self.root, self.sdir, "find.app", "sonnet", "p", fresh=True)
        return r, out.getvalue(), err.getvalue()

    def test_editor_asks_for_progress(self):
        r, out, err = self.run_claude({"AIC_PROGRESS": "1"})
        self.assertIn("implements the", r["result"])
        self.assertEqual((out, err), ("", ""))  # not a terminal: nothing printed
        with open(self.args) as f:
            self.assertIn("--include-partial-messages", f.read())
        d = os.path.join(self.root, ".aic", "progress")
        p = paths.read_json(os.path.join(d, os.listdir(d)[0]))
        self.assertEqual((p["state"], p["task"], p["doc"]), ("done", "find", "app"))
        c = paths.read_json(os.path.join(self.sdir, "usage.json"))["find.app"]["calls"][-1]
        self.assertEqual((c["task"], c["doc"], c["tools"], c["turns"], c["api_seconds"], c["out"]),
                         ("find", "app", 1, 2, 2.8, 195))
        self.assertEqual((c["in"], c["cache_read"], c["cache_write"]), (4, 11945, 5736))
        self.assertIsInstance(c["seconds"], float)

    def test_nobody_watching_no_stream(self):
        r, out, err = self.run_claude({})
        self.assertIn("implements the", r["result"])
        with open(self.args) as f:
            self.assertNotIn("stream-json", f.read())
        self.assertFalse(os.path.exists(os.path.join(self.root, ".aic", "progress")))
        c = paths.read_json(os.path.join(self.sdir, "usage.json"))["find.app"]["calls"][-1]
        self.assertEqual((c["task"], c["seconds"], c["api_seconds"]), ("find", 3.1, 2.8))  # (claude's own times)
        self.assertNotIn("tools", c)  # only a streamed call counts its tool calls

    def test_terminal_shows_finished_line(self):
        tty = Tty()
        with mock.patch.dict(os.environ, self.env), mock.patch("sys.stderr", tty):
            compiler.run_claude(self.root, self.sdir, "find.app", "sonnet", "p", fresh=True)
        text = style.strip(tty.getvalue())
        self.assertRegex(text, r"(?:^|\n|\r)    Finished find app in \d+\.\ds · 17\.7k in / 195 out · cache 11\.9k · \$0\.03"
                               r" · 1 tool call\n$")
        live.QUIET = True
        try:
            tty = Tty()
            with mock.patch.dict(os.environ, self.env), mock.patch("sys.stderr", tty):
                compiler.run_claude(self.root, self.sdir, "find.app", "sonnet", "p", fresh=True)
        finally:
            live.QUIET = False
        self.assertEqual(tty.getvalue(), "")  # -q


class UsageTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, ".aic"))

    def test_calls_breakdown(self):
        out = {"session_id": "X", "total_cost_usd": 0.05, "num_turns": 3, "duration_ms": 9000,
               "duration_api_ms": 7000, "usage": {"input_tokens": 10, "cache_read_input_tokens": 9000,
                                                  "cache_creation_input_tokens": 1000, "output_tokens": 400}}
        sdir = paths.session_dir(self.root, "S1")
        cdir = os.path.join(self.root, ".aic", "concepts")
        fdir = os.path.join(self.root, ".aic", "files", "src", "m.py")
        usage.record_call(self.root, sdir, "compile", out, "compile spec", task="compile", doc="spec",
                          stats={"tools": 4, "seconds": 9.5})
        usage.record_call(self.root, cdir, "concepts.app", out, "concepts", extra={
            "concepts": 1, "units": 3, "files": {"auth.py": 2, "notes.py": 1}, "task": "not this"})
        usage.record_call(self.root, fdir, "compile", out, "compile src/m.py", task="compile", doc="src/m.py")
        calls = usage.calls(self.root, "S1")
        self.assertEqual([(c["source"], c["task"], c["doc"]) for c in calls],
                         [("session", "compile", "spec"), ("concepts", "concepts", "app"),
                          ("file", "compile", "src/m.py")])
        self.assertEqual((calls[0]["tools"], calls[0]["seconds"], calls[1]["seconds"], calls[1]["api_seconds"]),
                         (4, 9.5, 9.0, 7.0))
        self.assertEqual((calls[1]["units"], calls[1]["concepts"], calls[1]["files"]),
                         (3, 1, {"auth.py": 2, "notes.py": 1}))
        rep = usage.report(self.root, "S1")
        text = usage.text(rep)
        self.assertNotIn("\x1b", text)
        for want in ("recent calls", "by task", "by doc / file", "concept compiles by file", "total 3 calls"):
            self.assertIn(want, text)
        self.assertRegex(text, r"concepts\s+1 call \s+9\.0s\s+10k in /\s+400 out  \$0\.05")
        self.assertRegex(text, r"auth\.py\s+1 call \s+2 units  in calls of 9\.0s together")
        self.assertEqual(style.strip(usage.text(rep, style.Style(True))), text)
        self.assertEqual(usage.report(self.root, None)["sessions"], {})  # no worker: concept/file calls still listed
        self.assertEqual(len(usage.report(self.root, None)["calls"]), 2)

    def test_old_records_get_a_task(self):
        paths.write_json(os.path.join(self.root, ".aic", "concepts", "usage.json"), {
            "find.app": {"calls": [{"ts": 1, "note": "find", "in": 1, "out": 2, "cost": 0.01}]}})
        c = usage.calls(self.root)[0]
        self.assertEqual((c["task"], c["doc"]), ("find", "app"))


class ReviewFixesTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, ".aic"))

    def test_width_is_the_drawn_terminals(self):
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, w)
        out = io.TextIOWrapper(os.fdopen(w, "wb", closefd=False))
        call = live.Call("find", "app", "m", None, out=out, show=False)
        with mock.patch("os.get_terminal_size", lambda fd: os.terminal_size((37 if fd == w else 999, 9))):
            self.assertEqual(call._width(), 37)  # (its own fd: stdout may be redirected)
        self.assertEqual(live.Call("find", "app", "m", None, out=io.StringIO(), show=False)._width(), 100)

    def test_odd_numbers_never_raise(self):
        self.assertEqual(live.summary({"total_cost_usd": "n/a", "usage": {"input_tokens": "x", "output_tokens": None}},
                                      "?", "find", "n/a"), "find in 0.0s · 0 in / 0 out · $0.00")

    def test_display_failures_never_break_a_call(self):
        with mock.patch.object(live.Call, "finish", side_effect=RuntimeError("boom")), \
                mock.patch.object(live.Call, "close", side_effect=RuntimeError("boom")), \
                mock.patch.object(compiler, "_stream", lambda *a: (json.dumps({"result": "ok", "session_id": "S"}), "")), \
                mock.patch.dict(os.environ, dict(NO_ENV, AIC_PROGRESS="1", HOME=self.root)):
            out = compiler.run_claude(self.root, os.path.join(self.root, ".aic", "concepts"), "find.app", "m", "p",
                                      fresh=True, usage_extra={"units": 2})
        self.assertEqual(out["result"], "ok")
        c = paths.read_json(os.path.join(self.root, ".aic", "concepts", "usage.json"))["find.app"]["calls"][-1]
        self.assertEqual(c["units"], 2)  # usage_extra reaches the record

    def test_result_is_set_before_done(self):
        call = live.Call("find", "app", "m", self.root, out=io.StringIO(), show=False)
        self.assertEqual(call.result, "")
        seen = []
        real = paths.write_json
        with mock.patch.object(paths, "write_json", lambda p, d: seen.append(dict(d)) or real(p, d)):
            call.finish({"total_cost_usd": 0.01})
        call.close()
        self.assertTrue(all(d.get("summary", "x").startswith("Finished find app") for d in seen if d["state"] == "done"))

    def test_control_characters_never_reach_the_terminal(self):
        out = Tty()
        evil = "hi\x1b]52;c;ZXZpbA==\x07 \x1b[2J\x9b31m there"
        with mock.patch.dict(os.environ, NO_ENV):
            call = live.Call("ask", "spec\x1b[2J", "m\x1b]0;x\x07", self.root, out=out, show=True)
        call({"type": "assistant", "message": {"content": [{"type": "text", "text": evil}]}})
        call({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read",
                                                            "input": {"file_path": "/x/\x1b[2Ja.py"}}]}})
        call({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta",
                                                                                      "text": evil}}})
        text = out.getvalue() + call.line() + json.dumps(paths.read_json(call.file))
        call.close()
        for bad in ("\x1b]", "\x1b[2J", "\x07", "\x9b", "\\u001b", "\\u0007"):
            self.assertNotIn(bad, text)
        self.assertIn("hi ]52;c;ZXZpbA== [2J 31m there", style.strip(out.getvalue()))
        self.assertEqual(style.printable("a\x1b[2Jb\n\tc\x07"), "a[2Jb\n\tc")
        with mock.patch("sys.stdout", Tty()):
            self.assertEqual(cli._for_terminal({"why": ["x\x1b]0;t\x07"]}), {"why": ["x]0;t"]})
        with mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(cli._for_terminal("x\x1b"), "x\x1b")  # (a pipe gets it as it is)

    def test_color_never_reaches_the_live_line(self):
        out = Tty()
        with mock.patch.dict(os.environ, NO_ENV), mock.patch.object(live, "COLOR", "never"):
            call = live.Call("find", "app", "m", self.root, out=out, show=True)
            call.finish({"total_cost_usd": 0.01})
        call.close()
        self.assertNotIn("\x1b[1", out.getvalue())
        self.assertIn("    Finished find app", out.getvalue())

    def test_agents_get_no_colour(self):
        for env in ({"CLAUDECODE": "1"}, {"AIC_ROLE": "compiler"}):
            with mock.patch.dict(os.environ, dict(NO_ENV, FORCE_COLOR="1", **env)):
                self.assertFalse(style.enabled(Tty()), env)
                self.assertFalse(style.enabled(Tty(), "always"), env)
                self.assertFalse(live.showing(Tty()), env)

    def test_sweep_drops_old_finished_files(self):
        d = os.path.join(self.root, ".aic", "progress")
        new, old = os.path.join(d, "999999999-1.json"), os.path.join(d, "999999999-2.json")
        paths.write_json(new, {"state": "done"})
        paths.write_json(old, {"state": "done"})
        os.utime(old, (0, os.path.getmtime(old) - live.DONE_KEPT - 5))
        live._sweep(d)
        self.assertEqual(os.listdir(d), ["999999999-1.json"])  # (a fresh one waits for the editor)

    def test_sigterm_kills_the_streamed_claude(self):
        import signal
        import subprocess
        import time
        bin_dir = os.path.join(self.root, "bin")
        os.makedirs(bin_dir)
        pidf = os.path.join(self.root, "claude.pid")
        with open(os.path.join(bin_dir, "claude"), "w") as f:
            f.write("#!/bin/sh\necho $$ > '%s'\nsleep 30\n" % pidf)
        os.chmod(os.path.join(bin_dir, "claude"), 0o755)
        code = ("import sys; sys.path.insert(0, %r)\nfrom aic import compiler\n"
                "compiler.run_claude(%r, %r, 'find.app', 'm', 'p', fresh=True)\n") % (
            os.path.dirname(HERE), self.root, os.path.join(self.root, ".aic", "concepts"))
        env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"], AIC_PROGRESS="1",
                   HOME=self.root)
        p = subprocess.Popen([sys.executable, "-c", code], env=env, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if paths.read_text(pidf).strip():
                break
            time.sleep(0.05)
        pid = int(paths.read_text(pidf))
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(10), 128 + signal.SIGTERM)
        for _ in range(50):
            if not paths.pid_alive(pid):
                break
            time.sleep(0.05)
        alive = paths.pid_alive(pid)
        if alive:
            os.kill(pid, signal.SIGKILL)
        self.assertFalse(alive, "claude outlived aic")


if __name__ == "__main__":
    unittest.main()
