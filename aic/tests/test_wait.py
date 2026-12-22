"""`aic submit --wait`: a dialog seen before the first key is typed is waited on; from the first key on, nothing is
tried twice. A fake `claude` in a real pane (test_start.Tmux) shows the dialogs."""
import fcntl
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from test_start import BIN, Tmux, screen  # noqa: E402

from aic import hook, paths, userstate, worker  # noqa: E402

BASH = screen("permission")
ASKED = "Bash command: touch /work/x.txt && ls instance"
EDIT = """────────────────────────────────────────
 Edit file
 src/app.py
╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌
 1. - what?
╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌
 Do you want to make this edit to app.py?
   1. Yes
 ❯ 2. No

 Esc to cancel
"""


class WaitTest(Tmux):
    def setUp(self):
        super().setUp()
        self.sid = self.start()["session_id"]
        self.pane = paths.worker(self.root, self.sid)["pane"]
        self.r = self.aic("render", "--json", "--prompt", "message", "--input", "hello").stdout
        self.header = json.loads(self.r)["header"]

    def aic(self, *argv, **k):
        return subprocess.run([sys.executable, BIN, *argv], cwd=self.root, env=self.env, capture_output=True, text=True,
                              **k)

    def dialog(self, text):
        p = os.path.join(self.bin, "dialog-" + self.sid)
        if text is None:
            os.unlink(p)
        else:
            self.write(p + ".new", text)
            os.rename(p + ".new", p)
        time.sleep(0.2)

    def typed(self):
        return paths.read_text(os.path.join(self.bin, "typed-" + self.sid))

    def submit(self, r=None, flags=("--json",)):
        p = subprocess.Popen([sys.executable, BIN, "submit", "--rendered", "-", "--wait", *flags], cwd=self.root,
                             env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait(), p.stdout.close(), p.stderr.close()))
        p.stdin.write(r or self.r)
        p.stdin.close()
        p.stdin = None
        return p

    def waiting(self, p, asks):
        self.assertEqual(json.loads(p.stdout.readline()), {"waiting": asks, "pane": self.pane, "session_id": self.sid})

    def end(self, p):
        out, err = p.communicate(timeout=30)
        return p.returncode, out, err

    def refused(self, p, line):
        self.assertEqual(self.end(p), (1, "", "aic: %s\n" % line))

    def test_no_dialog_no_wait(self):
        code, out, err = self.end(self.submit())
        self.assertEqual((code, err, json.loads(out)["session_id"]), (0, "", self.sid))
        self.assertEqual(self.typed().count(self.header), 1)

    def test_waits_through_two_questions_and_sends_once(self):
        self.dialog(BASH)
        p = self.submit()
        self.waiting(p, ASKED)
        with open(os.path.join(paths.session_dir(self.root, self.sid), "deliver.lock"), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)  # (free: others may send)
        time.sleep(1.2)
        self.dialog(EDIT)
        self.waiting(p, "Do you want to make this edit to app.py?")
        self.assertEqual((p.poll(), self.typed()), (None, ""))
        self.dialog(None)
        code, out, err = self.end(p)
        self.assertEqual((code, err, out.count("\n")), (0, "", 1))
        self.assertEqual(sorted(json.loads(out)), ["message", "session_id", "title"])
        self.assertEqual(self.typed().count(self.header), 1)
        self.assertIn("hello", self.typed())

    def test_without_wait_it_fails_at_once(self):
        self.dialog(BASH)
        p = self.aic("submit", "--rendered", "-", "--json", input=self.r)
        self.assertEqual((p.returncode, p.stdout), (1, ""))
        self.assertIn("the worker is showing a dialog in " + self.pane, p.stderr)
        self.assertEqual(self.typed(), "")

    def test_for_a_person(self):
        self.dialog(BASH)
        p = self.submit(flags=())
        self.assertEqual(p.stderr.readline(), "waiting: %s (answer it in tmux pane %s)\n" % (ASKED, self.pane))
        self.dialog(None)
        code, out, err = self.end(p)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("ubmitted to", out)

    def test_stopped_while_waiting_types_nothing(self):
        self.dialog(BASH)
        p = self.submit()
        self.waiting(p, ASKED)
        p.terminate()
        self.assertEqual(self.end(p), (143, "", ""))
        self.dialog(None)
        time.sleep(1)
        self.assertEqual(self.typed(), "")

    def test_stopped_while_typing_finishes(self):
        self.dialog(BASH)
        p = self.submit()
        self.waiting(p, ASKED)
        self.dialog(None)
        end = time.time() + 10
        while not self.typed() and time.time() < end:
            time.sleep(0.01)
        p.terminate()
        code, out, err = self.end(p)
        self.assertEqual((code, err, json.loads(out)["session_id"]), (0, "", self.sid))
        self.assertIn("hello", self.typed())
        self.assertEqual(self.typed()[-1:], "\n")  # (Enter)

    def test_killed_editor(self):
        """What started the wait is killed (SIGKILL: it stops nothing itself): the wait ends, nothing is typed."""
        self.dialog(BASH)
        p = subprocess.Popen([sys.executable, "-c", "import subprocess, sys; subprocess.run(sys.argv[1:])",
                              sys.executable, BIN, "submit", "--rendered", "-", "--json", "--wait"], cwd=self.root, env=self.env,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait(), p.stdout.close(), p.stderr.close()))
        p.stdin.write(self.r)
        p.stdin.close()
        p.stdin = None
        self.waiting(p, ASKED)
        time.sleep(1.2)
        self.assertIsNone(p.poll())
        p.kill()
        self.assertEqual(p.communicate(timeout=20), ("", ""))  # (its pipes closed: it has ended)
        self.dialog(None)
        time.sleep(1.5)
        self.assertEqual(self.typed(), "")

    def keys(self, *keys):
        """The human's own, in the worker's pane."""
        self.assertEqual(self.tmux("send-keys", "-t", self.pane, *keys).returncode, 0)
        time.sleep(0.2)

    def wait_typed(self, text):
        end = time.time() + 15
        while text not in self.typed() and time.time() < end:
            time.sleep(0.005)

    LEFT = "%s, while aic was typing in %s: the prompt was not sent. Clear what is left of it in the worker's input " \
        "box, then send it again"

    def test_a_dialog_after_the_first_key_is_the_end(self):
        """And what is left in the box never goes out with the next one."""
        for ambush, left in (("ambush", self.header), ("ambush-paste", self.header + "\n\nhello\n")):
            with self.subTest(ambush):
                before = self.typed()
                self.write(os.path.join(self.bin, ambush), BASH)
                p = self.submit()
                self.refused(p, self.LEFT % ("the worker showed a dialog", self.pane))
                self.assertEqual(self.typed(), before + left)  # (no Enter)
                two = self.submit()
                self.waiting(two, ASKED)
                self.dialog(None)
                self.waiting(two, worker.LEFT)
                p = self.aic("submit", "--rendered", "-", "--json", input=self.r)
                self.assertEqual((p.returncode, p.stderr), (1, "aic: %s (tmux pane %s); nothing was typed\n" % (
                    worker.LEFT, self.pane)))
                self.assertEqual(self.typed(), before + left)
                self.keys("C-u")
                self.assertEqual(self.end(two)[0], 0)
                self.assertEqual(self.typed(), before + left + "\x15" + self.header + "\n\nhello\n\n")

    def test_the_humans_draft_is_theirs(self):
        self.keys("-l", "do not lose this")
        p = self.submit()
        self.waiting(p, worker.DRAFT)
        time.sleep(1)
        self.assertEqual(self.typed(), "do not lose this")
        self.keys("Enter")
        self.assertEqual(self.end(p)[0], 0)
        self.assertEqual(self.typed(), "do not lose this\n" + self.header + "\n\nhello\n\n")

    def test_the_human_types_into_the_prompt(self):
        for after in (self.header, "hello"):
            with self.subTest(after):
                p = self.submit()
                n = self.typed().count(after)
                while self.typed().count(after) == n:
                    time.sleep(0.005)
                self.keys("-l", " and more")
                self.refused(p, self.LEFT % (worker.MIXED, self.pane))
                self.assertFalse(self.typed().endswith("\n"))
                self.keys("C-u")

    def test_a_subagents_view(self):
        self.dialog(screen("subagent.ansi"))
        asks = "the worker shows a subagent (@general-purpose)"
        p = self.aic("submit", "--rendered", "-", "--json", input=self.r)
        self.assertEqual((p.returncode, p.stderr), (1, "aic: %s (tmux pane %s); nothing was typed\n" % (asks, self.pane)))
        p = self.submit()
        self.waiting(p, asks)
        self.assertEqual(self.typed(), "")
        self.dialog(None)
        self.assertEqual(self.end(p)[0], 0)

    def test_the_list_of_agents(self):
        self.dialog(screen("agents.ansi"))
        p = self.aic("submit", "--rendered", "-", "--json", input=self.r)
        self.assertEqual((p.returncode, p.stderr), (1, "aic: the worker shows its list of agents (tmux pane %s); "
                                                       "nothing was typed\n" % self.pane))
        p = self.submit()
        self.waiting(p, "the worker shows its list of agents")
        self.assertEqual(self.typed(), "")
        self.dialog(None)
        self.assertEqual(self.end(p)[0], 0)

    def test_scrolled_back(self):
        """Keys sent to a pane in copy mode are that mode's; with no client attached tmux next-3.7 dies of them."""
        self.tmux("copy-mode", "-t", self.pane)
        p = self.submit()
        self.waiting(p, worker.SCROLLED)
        self.assertEqual(self.tmux("display", "-p", "-t", self.pane, "#{pane_in_mode}").stdout, "1\n")
        self.tmux("copy-mode", "-q", "-t", self.pane)
        self.assertEqual(self.end(p)[0], 0)
        self.assertEqual(self.typed().count(self.header), 1)

    def record(self, **k):
        paths.update_json(os.path.join(paths.aic_dir(self.root), "workers", self.sid + ".json"), **k)

    def control(self):
        p = os.path.join(paths.session_dir(self.root, self.sid), "control.jsonl")
        return [e["kind"] for e in paths.read_jsonl(p)]

    def test_a_dialog_after_enter(self):
        """Enter is the point of no return: it went out, and is recorded."""
        self.record(state="busy")
        self.write(os.path.join(self.bin, "ambush-enter"), BASH)
        code, out, err = self.end(self.submit(flags=("--json", "--now")))
        r = json.loads(out)
        self.assertEqual((code, err, r["warning"]), (
            0, "", "sent, but the running tool was not interrupted: the worker shows a dialog"))
        self.assertIn("queued", r["message"])
        self.assertEqual((self.control(), "\x18" in self.typed()), (["submit"], False))

    def test_a_late_transcript(self):
        doc = os.path.join(self.root, ".aic", "docs", "notes.md")
        self.write(doc, "# Notes\n\none\n")
        t = os.path.join(self.tmp, "t.jsonl")
        self.write(t, "")
        self.record(transcript_path=t)
        self.r = self.aic("render", "--json", "--prompt", "spec", "--doc", "notes").stdout
        for flags in (("--json",), ()):
            code, out, err = self.end(self.submit(flags=flags))
            warning = "sent, but not confirmed: look at the worker"
            self.assertEqual((code, json.loads(out)["warning"] if flags else err.strip()), (
                0, warning if flags else "warning: " + warning))
            self.assertEqual(paths.read_text(os.path.join(paths.session_dir(self.root, self.sid), "sent.notes.md")),
                             "# Notes\n\none\n")
            self.r = self.aic("render", "--json", "--prompt", "message", "--input", "hello").stdout
        self.assertEqual(self.control(), ["submit"] * 2)

    def test_after_the_answer_it_is_busy(self):
        """Its state stays `asking` until its next hook event: the tool that was allowed runs now."""
        for state, flags, says in (("held", ("--json",), "queued"), ("asking", ("--json", "--now"), "sent now")):
            self.record(state=state)
            self.dialog(BASH)
            p = self.submit(flags=flags)
            self.waiting(p, ASKED)
            self.dialog(None)
            code, out, err = self.end(p)
            self.assertEqual((code, err), (0, ""))
            self.assertIn(says, json.loads(out)["message"])
            self.assertEqual(self.typed().endswith("\x18\x13"), "--now" in flags)

    def test_its_session_ends_while_waiting(self):
        self.dialog(BASH)
        p = self.submit()
        self.waiting(p, ASKED)
        self.tmux("kill-server")
        self.refused(p, "written for session %s, which is not running: nothing was sent" % self.sid[:8])

    def test_the_receipt_is_checked_again(self):
        doc = os.path.join(self.root, ".aic", "docs", "notes.md")
        self.write(doc, "# Notes\n\none\n")
        r = self.aic("render", "--json", "--prompt", "spec", "--doc", "notes").stdout
        self.dialog(BASH)
        p = self.submit(r)
        self.waiting(p, ASKED)
        paths.write_text(os.path.join(paths.session_dir(self.root, self.sid), "sent.notes.md"), "# Sent meanwhile\n")
        self.dialog(None)
        code, out, err = self.end(p)
        self.assertEqual((code, out, self.typed()), (1, "", ""))
        self.assertIn("render it again", err)

    def test_a_bad_receipt_does_not_wait(self):
        self.dialog(BASH)
        r = json.loads(self.r)
        r["receipt"]["sid"] = "gone"
        self.refused(self.submit(json.dumps(r)), "written for session gone, which is not running: nothing was sent")
        r["receipt"].update(sid=self.sid, seq="x")
        self.assertEqual(self.end(self.submit(json.dumps(r)))[:2], (1, ""))

    def test_the_grant_of_the_turn_that_asks_goes_on(self):
        with mock.patch.dict(os.environ, self.env):
            gp = hook.grant_path(self.root, self.sid)
            userstate.write_json(gp, {})
        self.dialog(BASH)
        p = self.submit()
        self.waiting(p, ASKED)
        self.assertTrue(os.path.exists(gp))
        self.dialog(None)
        self.assertEqual(self.end(p)[0], 0)
        self.assertFalse(os.path.exists(gp))


class WantedTest(unittest.TestCase):
    def test_checked_right_before_the_first_key(self):
        done = []
        with mock.patch.dict(worker._term, parent=os.getppid() + 1), \
                mock.patch.object(worker, "_no_dialog", lambda w: done.append("looked") or "%1"), \
                mock.patch.object(worker, "_tmux", lambda *a, **k: done.append(a)):
            with self.assertRaises(SystemExit) as e:
                worker.deliver("/nowhere", "S1", "[aic] hello", "body")
        self.assertEqual((e.exception.code, done), (143, ["looked"]))


class QuestionTest(unittest.TestCase):
    def screen(self, text):
        with mock.patch.object(worker, "_tmux", lambda *a, **k: text):
            return worker._screen("%1")

    def q(self, text):
        return worker._question(*self.screen(text))

    def test_what_is_asked(self):
        for text, want in (
                (screen("permission"), ASKED),
                (screen("question"), "Tea or coffee?"),
                (screen("trust"), "Trust this folder?"),
                (screen("idle"), None), (screen("words"), None),
                ("────────\n Bash command\n\n   python3 -m unittest\n   Run the tests\n\n Do you want to proceed?\n"
                 " ❯ 1. Yes\n   2. No\n\n Esc to cancel · Tab to amend", "Bash command: python3 -m unittest"),  # (older layout)
                (EDIT, "Do you want to make this edit to app.py?"),
                ("❯ go\n● ok\n 1. first?\n 2. second\n ☐ Library\n Which library should we use?\n ❯ 1. x\n"
                 "    is it fast?\n   2. y\n Enter to select · Esc to cancel", "Which library should we use?"),
                ("Would you like to proceed?\n ❯ 1. Yes", "Would you like to proceed?"),
                ("│ Do you want to allow Claude to fetch this?\x1b │\n│ ❯ 1. Yes │",
                 "Do you want to allow Claude to fetch this?"),
                ("Select model\n ❯ 1. Default\n Esc to cancel", "a question"),
                ("Settings\n Esc to cancel", "a question"),
                ("some output\n❯\u00a0hello", None), ("", None)):
            with self.subTest(text):
                self.assertEqual(self.q(text), want)

    def check(self, text, header=None, body=None):
        with mock.patch.object(worker, "_tmux", lambda *a, **k: text):
            worker._check_screen("%1", header, body, wait=0)

    def why(self, text, *typed):
        with self.assertRaises(worker.Dialog) as e:
            self.check(text, *typed)
        return e.exception.asks

    def test_a_half_drawn_screen_is_not_a_dialog(self):
        words = screen("words")
        half = words[:words.index("───")]
        looks = [half, words]
        with mock.patch.object(worker, "_tmux", lambda *a, **k: "" if a[0] == "display-message" else looks.pop(0)):
            worker._check_screen("%1")
        self.assertEqual(looks, [])

    def test_real_boxes(self):
        for name in ("empty", "back", "placeholder"):
            self.check(screen(name + ".ansi"))
        self.assertEqual(self.why(screen("draft.ansi")), worker.DRAFT)
        self.assertEqual(self.why(screen("agents.ansi")), worker.AGENTS)
        self.check(screen("draft.ansi"), "half a thought")

    def test_a_subagents_box_is_not_the_workers(self):
        sub = screen("subagent.ansi")
        why = worker.SUBAGENT % "general-purpose"
        self.assertEqual((why, self.why(sub)), ("the worker shows a subagent (@general-purpose)", why))
        hint, on = "\x1b[2mMessage @general-purpose…\x1b[0m", "\x1b[38;5;153m❯\x1b[39m \x1b[1m\x1b[38;5;153m● general"
        self.assertTrue(hint in sub and on in sub)
        self.assertEqual(self.why(sub[:sub.index("◯ main")]), why)  # (each sign alone)
        for typed in ("", "hello", "[aic] hello"):  # (its hint goes at the first key)
            self.assertEqual(self.why(sub.replace(hint, typed)), why)
            self.assertEqual(self.why(sub.replace(hint, typed), "[aic] hello"), why)
        self.assertEqual(self.why(sub.replace(hint, "").replace(on, on.replace("❯", " "))), why)  # (the list not in focus)

    def test_the_list_of_subagents_under_the_workers_own_box(self):
        self.check(screen("bg.ansi"))
        self.check(screen("manage.ansi"))  # (what is typed goes to the box:)
        self.assertEqual(self.why(screen("managetyped.ansi")), worker.DRAFT)
        self.check(screen("managetyped.ansi"), "zz")

    def test_real_typed_text(self):
        header = "[aic] Please build this concept of my app where it fits, following the code around it and my notes " \
            "below. Keep the rest working. Add tests for each change and tell me about anything that you had to leave out."
        body = "".join("line %d\n" % i for i in range(1, 41))
        wrapped, pasted = screen("wrapped.ansi"), screen("pasted.ansi")
        self.assertIn("tests for\n  each", wrapped)
        self.assertIn("leave out.[Pasted text #1 +40 lines]", pasted)
        self.check(wrapped, header)
        self.check(pasted, header, body)
        self.assertEqual(self.why(wrapped, header, body), worker.MIXED)
        self.assertEqual(self.why(pasted, header), worker.MIXED)
        self.assertEqual(self.why(pasted, header[:-1], body), worker.MIXED)
        for text in (wrapped, pasted):
            self.assertEqual(self.why(text), worker.LEFT)
        self.check(screen("slash.ansi"), "/compact")

    def test_what_counts_as_text_in_it(self):
        box = "\x1b[38;5;244m────────\n\x1b[39m❯\u00a0%s\n\x1b[38;5;244m────────\n\x1b[39m  status"
        for hint in ("\x1b[2mTry \"fix lint\"\x1b[0m", "\x1b[7mT\x1b[27m\x1b[2mry \"fix lint\"\x1b[0m", "\x1b[7m \x1b[27m",
                     "\x1b[38;5;248mTry this\x1b[39m", "\x1b[38;2;153;153;153mTry this\x1b[39m", "\x1b[90mTry this\x1b[0m"):
            with self.subTest(hint):
                self.check(box % hint)
        for draft in ("x", "\x1b[7mx\x1b[27m", "\x1b[7mh\x1b[27malf", "\x1b[38;5;153m/compact\x1b[39m", "\x1b[1mx\x1b[0m",
                      "\n  ", "\n\n  two", "[Pasted text #1 +5 lines]", "\x1b[38;2;255;255;255mwhite\x1b[39m",
                      "\x1b[48;5;244mon grey\x1b[49m", "a\x1b[2m hint\x1b[0m"):
            with self.subTest(draft):
                self.assertEqual(self.why(box % draft), worker.DRAFT)
        self.check(box % "\x1b[38;5;153m/compact\x1b[39m\x1b[2m [instructions]\x1b[0m", "/compact")
        self.assertEqual(self.why(box % "" + "\n  esc to return"), worker.ELSEWHERE)
        for mine in ("[aic] Please build", "[aic] Please\n  build this[Pasted text #1 +5 lines]"):
            self.assertEqual(self.why(box % mine), worker.LEFT)
        self.assertNotRegex(worker.LEFT, "send or|or send")
        self.assertEqual(self.why(box % "about [aic] prompts"), worker.DRAFT)

    def test_words_are_not_signs(self):
        """A suggestion that names a file, a status line or a subagent's description that says anything."""
        box = "────────\n❯\u00a0%s\n────────\n  status"
        for hint in ("review @src/app.py", "fix @app.py", "Message @app.py about it", "Ask @x…", "Message @a b…"):
            with self.subTest(hint):
                self.check(box % ("\x1b[2m%s\x1b[0m" % hint))
        self.assertEqual(self.why(box % "\x1b[2mMessage @app.py…\x1b[0m"), worker.SUBAGENT % "app.py")
        for said in ("Do you want to go on? | main", "tip: Would you like to rest?", "press esc to return to it", "main | esc to cancel",
                     "esc to cancel is a key · 3 tokens", "branch · esc to return"):
            with self.subTest(said):
                self.check(box % "" + "\n  " + said + "\n  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt")
                self.check(screen("bg.ansi").replace("Sleep 40 then done", said))
                self.assertEqual(self.why(screen("subagent.ansi").replace("Sleep 40 then done", said)),
                                 worker.SUBAGENT % "general-purpose")
        for sign in ("esc to cancel", "enter to confirm · esc to cancel", "Esc to cancel · Tab to amend", "❯ No, exit\n    Yes",
                     "❯ 1. Yes", " tab to amend · ctrl+x r to report unwanted prompt · esc to cancel",
                     "↑/↓ to navigate · enter to select · esc to cancel"):
            with self.subTest(sign):
                self.assertIsNone(self.screen(box % "" + "\n  " + sign)[1])
                self.why(box % "" + "\n  " + sign)
        nbsp = screen("agents.ansi").replace("❯ describe", "❯\u00a0describe")  # (each sign alone)
        self.assertEqual(self.why(nbsp), worker.ELSEWHERE)
        self.assertEqual(self.why(screen("agents.ansi").replace("enter to return", "x")), worker.AGENTS)

    def test_exactly_what_aic_typed(self):
        box = "────────\n❯\u00a0%s\n────────\n  status"
        head, body = "[aic] Build the concept “log in” now, and only that", "one\n\ttwo\n"
        wrapped = "[aic] Build the\n  concept “log in” now, and\n   only that"
        fold = "[Pasted text #12 +5 lines]"
        for shown in (head, wrapped):
            self.check(box % shown, head)
            self.check(box % (shown + fold), head, body)
            self.check(box % (shown + "[Pasted text\n  #12 +5 lines]"), head, body)
            self.check(box % (shown + "\n\n  one\n      two\n"), head, body)  # (not folded)
            for bad in (shown + " x", "x " + shown, shown[:-1], shown + fold, ""):
                self.assertEqual(self.why(box % bad, head), worker.MIXED, bad)
            for bad in (shown, shown + fold + "x", shown + "x" + fold, shown + fold * 2, fold, shown + "one"):
                self.assertEqual(self.why(box % bad, head, body), worker.MIXED, bad)

    def test_only_an_input_box_is_typed_into(self):
        idle, words = screen("idle"), screen("words")
        box = "────────\n❯\u00a0%s\n────────\n"
        for text in (idle, words, "Do you want to go on?\n ❯ 1. Yes\n" + box % "" + " status",
                     "─── a title ──\n❯\u00a0\n────\n status"):
            with self.subTest(text):
                self.check(text)
        self.check(words.replace("❯\u00a0", "❯\u00a0[aic] hello"), "[aic] hello")
        for text in (screen("permission"), screen("question"), screen("trust"),
                     "", "some output\n❯\u00a0", box % "" + "Pick one\n ❯ 1. Yes",  # (options under a box)
                     idle + "─" * 60 + "\n Trust this folder?\n ❯ No, exit",  # (a dialog under what is left of one)
                     (box % "").replace("❯", "!"), (box % "").replace("❯", " ❯"), "────────\n────────"):
            with self.subTest(text), self.assertRaises(worker.Dialog):
                self.check(text)


if __name__ == "__main__":
    unittest.main()
