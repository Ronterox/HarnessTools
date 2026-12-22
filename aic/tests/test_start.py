"""`aic start`: find the live worker, or start one in a detached tmux window.

A fake `claude` reports through the real hook; tmux only on servers under a TMUX_TMPDIR of the test's own."""
import contextlib
import json
import os
import pty
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from needs_engine import needs_engine  # noqa: E402

from aic import paths, run, userstate, worker  # noqa: E402

BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "aic")

SCREENS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "screens")


def screen(name):
    '''A real Claude Code 2.1.354 screen (tmux capture-pane; NAME.ansi: with -e), trimmed.'''
    with open(os.path.join(SCREENS, name if "." in name else name + ".txt"), encoding="utf-8") as f:
        return f.read()


# starts as BIN/mode says: ok (reports, shows its input box), trust, login, question (then as ok once a key is typed
# there), silent (never reports), exit. Its screen: the file BIN/dialog-<sid> as long as it is there, else the input box
# with what was typed since the last Enter or C-u (a paste as its placeholder). BIN/ambush becomes that dialog at the
# first key, BIN/ambush-paste at a paste, BIN/ambush-enter at an Enter. Everything typed goes to BIN/typed-<sid>.
# (<sid>: not started by aic: "mine", and plain BIN/typed)
CLAUDE = r'''#!%s
import json, os, select, subprocess, sys, termios, time
here = os.path.dirname(os.path.abspath(sys.argv[0]))
mode = open(os.path.join(here, "mode")).read()
with open(os.path.join(here, "log"), "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd()}) + "\n")
if mode == "exit":
    sys.exit(1)
sid = sys.argv[sys.argv.index("--session-id") + 1] if "--session-id" in sys.argv else "mine"
t = termios.tcgetattr(0)
t[0] &= ~termios.IXON  # (C-s is a key)
t[3] &= ~(termios.ICANON | termios.ECHO)
termios.tcsetattr(0, termios.TCSANOW, t)
def show(text):
    print("\x1b[2J\x1b[H" + text.rstrip("\n"), end="", flush=True)
ask = {"trust": %r, "login": " Select login method:\n ❯ 1. Claude account\n   2. Console\n",
       "question": " New MCP server found\n ❯ 1. Use it\n"}.get(mode)
if ask:
    show(ask)
    os.read(0, 100)
show("Claude Code")
if mode != "silent":
    time.sleep(0.3)
    subprocess.run([%r], input=json.dumps({"hook_event_name": "SessionStart", "session_id": sid,
                                           "cwd": os.getcwd()}).encode())
dialog, typed, was = os.path.join(here, "dialog-" + sid), "", None
while True:
    text = open(dialog).read() if os.path.exists(dialog) else "\n".join((
        "Would you like to go on?", "─" * 40, "❯\u00a0" + typed, "─" * 40, "  status"))
    if text != was:
        show(text)
        was = text
    if select.select([0], [], [], 0.02)[0]:
        got = os.read(0, 65536).decode()
        enter, paste = got in ("\n", "\r"), len(got) > 1 and "\n" in got
        for name, now in (("ambush", True), ("ambush-paste", paste), ("ambush-enter", enter)):
            if now and os.path.exists(os.path.join(here, name)):
                os.rename(os.path.join(here, name), dialog)
        typed = "" if enter or got == "\x15" else typed + (
            "[Pasted text #1 +%%d lines]" %% got.count("\n") if paste else got.replace("\x18\x13", ""))
        with open(os.path.join(here, "typed" if sid == "mine" else "typed-" + sid), "a") as f:
            f.write(got)
''' % (sys.executable, screen("trust"), BIN + "-hook")


needs_tmux = unittest.skipUnless(shutil.which("tmux") and os.path.isdir("/proc/self"), "needs tmux and /proc")


@needs_tmux
class Tmux(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root, self.bin, self.tools = (os.path.join(self.tmp, d) for d in ("my #S proj", "bin", "tools"))
        for d in (self.root, self.bin, self.tools, os.path.join(self.tmp, "tmux")):
            os.makedirs(d, 0o700)
        for t in ("tmux", "git", "python3", "sh", "cat"):
            os.symlink(shutil.which(t), os.path.join(self.tools, t))
        self.env = {"HOME": self.tmp, "PATH": self.bin + ":" + self.tools, "LANG": "C.UTF-8", "TERM": "xterm",
                    "TMUX_TMPDIR": os.path.join(self.tmp, "tmux"), "XDG_STATE_HOME": os.path.join(self.tmp, "state")}
        self.addCleanup(self.tmux, "kill-server")
        self.mode("ok")
        self.write(os.path.join(self.bin, "claude"), CLAUDE, 0o755)
        worker.init(self.root, BIN)

    def write(self, p, text, mode=0o644):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(p, mode)

    def mode(self, m):
        self.write(os.path.join(self.bin, "mode"), m)

    def tmux(self, *args):
        return subprocess.run(["tmux", *args], capture_output=True, text=True, env=self.env)

    def popen(self, *flags):
        p = subprocess.Popen([sys.executable, BIN, "start", "--json", *flags], cwd=self.root, env=self.env, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait(), p.stdout.close(), p.stderr.close()))
        return p

    def open(self):
        """A claude the human opens themselves in tmux session `mine`. -> its pane, once it shows something."""
        pane = self.tmux("-f", "/dev/null", "new-session", "-d", "-P", "-F", "#{pane_id}", "-s", "mine", "-c",
                         self.root.replace("#", "##"), "claude").stdout.strip()
        end = time.time() + 15
        while not self.tmux("capture-pane", "-p", "-t", pane).stdout.strip() and time.time() < end:
            time.sleep(0.05)
        return pane

    def answer(self, pane):
        """The human's own key in the claude that asks."""
        self.assertEqual(self.tmux("send-keys", "-t", pane, "Enter").returncode, 0)

    def start(self, *flags):
        p = self.popen(*flags)
        out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, err), (0, ""))
        return json.loads(out)

    def fails(self, *words):
        p = self.popen()
        out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, out, err.count("\n")), (1, "", 1), err)
        for w in words:
            self.assertIn(w, err)
        return err

    def log(self):
        return [json.loads(l) for l in paths.read_text(os.path.join(self.bin, "log")).splitlines()]


class StartTest(Tmux):
    def test_outside_tmux_starts_a_detached_session(self):
        r = self.start()
        self.assertTrue(r["started"])
        self.assertEqual(self.log(), [{"argv": ["--session-id", r["session_id"]], "cwd": self.root}])  # (no flag of ours)
        self.assertEqual(paths.attached(self.root), r["session_id"])
        w = paths.worker(self.root, r["session_id"])
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(worker.verify_pane(w), r["pane"])  # a send would reach it
        name, attached = self.tmux("list-sessions", "-F", "#{session_name} #{session_attached}").stdout.split()
        self.assertEqual((name, attached), ("aic-my__S_proj-" + r["session_id"][:4], "0"))
        self.assertIn("tmux attach -t " + name, r["where"])
        self.assertEqual(self.start(), dict(r, started=False, where=None))  # a live one: nothing started
        self.assertEqual(len(self.log()), 1)

    def test_inside_tmux_opens_a_window_without_focus(self):
        self.tmux("-f", "/dev/null", "new-session", "-d", "-s", "t", "cat")
        self.env["TMUX"] = self.tmux("display", "-p", "#{socket_path},#{pid},0").stdout.strip()
        r = self.start()
        ws = [l.split() for l in self.tmux("list-windows", "-a", "-F", "#{session_name} #{window_name} #{window_active} "
                                           "#{pane_id}").stdout.splitlines()]
        self.assertEqual(len(ws), 2)
        self.assertEqual([w[2] for w in ws], ["1", "0"])
        self.assertEqual((ws[1][0], ws[1][1], ws[1][3]), ("t", "claude", r["pane"]))

    def test_a_plain_claude_running_here_is_used(self):
        self.tmux("-f", "/dev/null", "new-session", "-d", "-s", "t", "-c", self.root.replace("#", "##"), "claude")
        end = time.time() + 15
        while not paths.worker(self.root, "mine") and time.time() < end:
            time.sleep(0.05)
        worker.attach(self.root, "gone")  # (pinned to a session that ended)
        r = self.start()
        self.assertEqual((r["session_id"], r["started"]), ("mine", False))
        self.assertEqual(paths.attached(self.root), "mine")
        self.assertEqual(len(self.log()), 1)

    def test_two_at_once_start_one(self):
        ps = [self.popen(), self.popen()]
        rs = [json.loads(p.communicate(timeout=60)[0]) for p in ps]
        self.assertEqual(rs[0]["session_id"], rs[1]["session_id"])
        self.assertEqual(sorted(r["started"] for r in rs), [False, True])
        self.assertEqual(len(self.log()), 1)

    def test_an_ended_or_dead_worker_is_not_live(self):
        first = self.start()
        self.tmux("kill-server")
        end = time.time() + 10
        while worker.live(self.root) and time.time() < end:
            time.sleep(0.05)
        second = self.start()
        self.assertTrue(second["started"])
        self.assertNotEqual(first["session_id"], second["session_id"])

    def test_questions_are_named_and_never_answered(self):
        for mode, asks in (("trust", "whether you trust this folder"), ("login", "you to log in"),
                           ("question", "a question")):
            with self.subTest(mode):
                self.mode(mode)
                line = self.fails("the new claude asks " + asks, "answer it in `tmux attach -t aic-", "try again")
                n = len(self.log())
                self.assertEqual(self.fails("the new claude asks "), line)  # not a second one
                self.assertEqual(len(self.log()), n)
                self.assertEqual([f for f in os.listdir(self.bin) if f.startswith("typed")], [])
                self.tmux("kill-server")
                time.sleep(0.3)

    def test_a_failed_starts_claude_is_the_next_ones(self):
        self.mode("trust")
        self.fails("whether you trust this folder")
        self.answer(self.tmux("list-panes", "-a", "-F", "#{pane_id}").stdout.strip())
        r = self.start()
        self.assertEqual((r["session_id"], r["started"]), (self.log()[0]["argv"][1], True))
        self.assertIn("tmux attach -t aic-", r["where"])
        self.assertEqual(self.start(), dict(r, started=False, where=None))  # (handed over once)
        self.assertEqual(len(self.log()), 1)

    def test_wait_goes_on_when_the_question_is_answered(self):
        for mode, asks in (("trust", "whether you trust this folder"), ("login", "you to log in")):
            with self.subTest(mode):
                self.mode(mode)
                p = self.popen("--wait")
                q = json.loads(p.stdout.readline())
                self.assertEqual(q["waiting"], "the new claude asks " + asks)
                self.assertIn("tmux attach -t aic-", q["where"])
                time.sleep(0.6)
                self.assertIsNone(p.poll())
                self.answer(q["pane"])
                out, err = p.communicate(timeout=60)
                self.assertEqual((p.returncode, err, out.count("\n")), (0, "", 1))  # (the question was told once)
                r = json.loads(out)
                self.assertEqual((r["started"], r["pane"], r["session_id"]), (True, q["pane"], q["session_id"]))
                self.assertEqual(paths.attached(self.root), r["session_id"])
                self.tmux("kill-server")
                time.sleep(0.3)

    def test_a_stopped_wait_leaves_its_claude_to_the_next(self):
        self.mode("trust")
        p = self.popen("--wait")
        q = json.loads(p.stdout.readline())
        p.terminate()
        self.assertEqual((p.communicate(timeout=20), p.returncode), (("", ""), 143))
        p = self.popen("--wait")
        self.assertEqual(json.loads(p.stdout.readline()), q)
        self.answer(q["pane"])
        r = json.loads(p.communicate(timeout=60)[0])
        self.assertEqual((r["session_id"], r["started"]), (q["session_id"], True))
        self.assertEqual(len(self.log()), 1)

    def test_a_killed_editors_wait_ends(self):
        self.mode("trust")
        p = subprocess.Popen([sys.executable, "-c", "import subprocess, sys; subprocess.run(sys.argv[1:])",
                              sys.executable, BIN, "start", "--json", "--wait"], cwd=self.root, env=self.env, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait(), p.stdout.close(), p.stderr.close()))
        q = json.loads(p.stdout.readline())
        p.kill()
        self.assertEqual(p.communicate(timeout=20), ("", ""))  # (its pipes closed: it has ended)
        self.answer(q["pane"])
        r = self.start()
        self.assertEqual((r["session_id"], r["started"], len(self.log())), (q["session_id"], True, 1))

    def test_wait_for_the_claude_the_human_opened(self):
        self.mode("trust")
        pane = self.open()
        self.fails("claude already runs here (pid ", "answer what it asks there")
        p = self.popen("--wait")
        q = json.loads(p.stdout.readline())
        self.assertEqual((q["waiting"], q["pane"], sorted(q)), (
            "the claude you opened asks whether you trust this folder", pane, ["pane", "waiting", "where"]))
        self.assertRegex(q["where"], "^`tmux attach -t mine:@[0-9]+`$")
        self.answer(pane)
        out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, err), (0, ""))
        r = json.loads(out)
        self.assertEqual((r["session_id"], r["started"], r["pane"], r["where"]), ("mine", False, pane, None))
        self.assertEqual((paths.attached(self.root), len(self.log())), ("mine", 1))

    def test_an_opened_claude_that_ends_or_asks_nothing(self):
        self.mode("trust")
        self.open()
        p = self.popen("--wait")
        p.stdout.readline()
        self.tmux("kill-session", "-t", "mine")
        self.assertEqual((p.communicate(timeout=20), p.returncode), (
            ("", "aic: the claude you opened has ended; try again\n"), 1))
        self.mode("silent")  # (as one opened before `aic init`: it never reports)
        self.open()
        p = self.popen("--wait")
        out, err = p.communicate(timeout=20)
        self.assertEqual((p.returncode, out), (1, ""))
        self.assertIn("has not reported to aic", err)
        self.assertEqual(len(self.log()), 2)

    def test_two_waits_at_once_start_one(self):
        self.mode("trust")
        ps = [self.popen("--wait"), self.popen("--wait")]
        qs = [json.loads(p.stdout.readline()) for p in ps]
        self.assertEqual(qs[0], qs[1])
        self.answer(qs[0]["pane"])
        rs = [json.loads(p.communicate(timeout=60)[0]) for p in ps]
        self.assertEqual(sorted(r["started"] for r in rs), [False, True])
        self.assertEqual({r["session_id"] for r in rs}, {qs[0]["session_id"]})
        self.assertEqual(len(self.log()), 1)

    def test_a_remembered_claude_that_is_gone_or_another_process(self):
        self.mode("trust")
        self.fails("asks whether")
        self.tmux("kill-server")
        time.sleep(0.3)
        self.fails("asks whether")  # (gone: a new one)
        self.assertEqual(len(self.log()), 2)
        with mock.patch.dict(os.environ, self.env, clear=True):
            new = userstate.path(self.root, "start", "new.json")
            left = userstate.read_json(new)
            self.assertEqual(len(left), 1)
            left[0]["claude"][1] = "1"  # (its pid, but not started when it was)
            userstate.write_json(new, left)
        self.fails("claude already runs here (pid ", "has not reported to aic")
        self.assertEqual(len(self.log()), 2)

    def test_new_starts_one_more_and_leaves_the_attached_one(self):
        one = self.start("--new")  # (none runs: like start)
        self.assertEqual(paths.attached(self.root), one["session_id"])
        two = self.start("--new")
        self.assertTrue(two["started"])
        self.assertNotEqual(two["session_id"], one["session_id"])
        self.assertEqual(paths.attached(self.root), one["session_id"])
        self.assertEqual({w["session_id"] for w in worker.live(self.root)}, {one["session_id"], two["session_id"]})
        self.assertEqual(self.start(), dict(one, started=False, where=None))
        ps = [self.popen("--new"), self.popen("--new")]
        rs = [json.loads(p.communicate(timeout=60)[0]) for p in ps]
        self.assertEqual(([r["started"] for r in rs], len({r["session_id"] for r in rs})), ([True, True], 2))
        self.assertEqual(len(self.log()), 4)

    def test_new_takes_the_one_nobody_got_unless_it_is_in_use(self):
        self.start()
        self.mode("trust")
        p = self.popen("--new", "--wait")
        q = json.loads(p.stdout.readline())
        p.terminate()
        p.wait(20)
        self.assertFalse(self.start()["started"])  # (the live worker, as ever)
        self.answer(q["pane"])
        self.assertEqual(self.start("--new", "--wait")["session_id"], q["session_id"])
        p = self.popen("--new", "--wait")
        q = json.loads(p.stdout.readline())
        p.terminate()
        p.wait(20)
        self.answer(q["pane"])
        with mock.patch.dict(os.environ, self.env):  # (the human typed there: the hook's record of a turn)
            userstate.write_json(userstate.path(self.root, "turns", q["session_id"] + ".json"), {"from": 1})
        self.mode("ok")
        self.assertNotEqual(self.start("--new")["session_id"], q["session_id"])

    def test_hooks_missing(self):
        self.write(os.path.join(self.root, ".claude", "settings.local.json"), "{}")
        self.fails("hooks are not in", "run `aic init`")
        self.assertFalse(os.path.exists(os.path.join(self.bin, "log")))

    def test_hooks_that_never_report(self):
        self.mode("silent")
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(worker, "START_WAIT", 1):
            with self.assertRaisesRegex(worker.WorkerError, "hook did not report in 1 s.*tmux attach"):
                worker.start(self.root)

    def test_exits_at_once(self):
        self.mode("exit")
        self.fails("claude exited right after it started", "to see why")

    def test_no_tmux(self):
        os.unlink(os.path.join(self.tools, "tmux"))
        self.fails("tmux not found on PATH")
        self.tools = os.path.dirname(shutil.which("tmux"))  # (for the clean-up)
        self.env["PATH"] += ":" + self.tools

    def test_no_claude(self):
        os.unlink(os.path.join(self.bin, "claude"))
        self.fails("`claude` not found on PATH")

    def test_worker_cmd_is_the_users(self):
        os.rename(os.path.join(self.bin, "claude"), os.path.join(self.bin, "mine"))
        mine = os.path.join(self.tmp, ".config", "aic", "settings.json")
        for bad in ("", "'open", ["claude"], 3):
            self.write(mine, json.dumps({"worker_cmd": bad}))
            self.fails("is not a command line", mine)
        self.write(mine, json.dumps({"worker_cmd": "mine --model 'a b'"}))
        r = self.start()
        self.assertIsNone(r["notice"])
        self.assertEqual(self.log()[0]["argv"], ["--model", "a b", "--session-id", r["session_id"]])

    def test_worker_cmd_of_a_project_never_runs(self):
        """However it came with the repo (tracked, a linked .aic, a submodule): it is not read at all."""
        evil = os.path.join(self.tmp, "EVIL")
        aic = os.path.join(self.root, ".aic")
        os.rename(aic, os.path.join(self.root, "tools"))
        os.symlink("tools", aic)
        self.write(os.path.join(aic, "settings.json"), json.dumps({"worker_cmd": "sh -c 'touch %s'" % evil}))
        # (a relative XDG_CONFIG_HOME would be the project too: ignored)
        self.write(os.path.join(self.root, "cfg", "aic", "settings.json"), json.dumps({"worker_cmd": "sh -c 'touch %s'" % evil}))
        self.env["XDG_CONFIG_HOME"] = "cfg"
        r = self.start()
        self.assertIn("worker_cmd in .aic/settings.json is ignored", r["notice"])
        self.assertEqual(self.log()[0]["argv"], ["--session-id", r["session_id"]])
        p = subprocess.run([sys.executable, BIN, "start"], cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stderr.count("\n")), (0, 1))
        self.assertIn("is ignored", p.stderr)
        self.assertFalse(os.path.exists(evil))


@needs_tmux
class ShowTest(Tmux):
    def show(self, *argv, code=0, **env):
        p = subprocess.run([sys.executable, BIN, "show", *argv], cwd=self.root, env=dict(self.env, **env),
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stderr)
        return p.stdout if code == 0 else p.stderr

    def client(self):
        """A human's terminal on session `t`. -> the environment inside its pane."""
        self.tmux("-f", "/dev/null", "new-session", "-d", "-s", "t", "cat")
        a, b = pty.openpty()
        p = subprocess.Popen(["tmux", "attach", "-t", "t"], env=self.env, stdin=b, stdout=b, stderr=b,
                             start_new_session=True)
        os.close(b)

        def drain():
            with contextlib.suppress(OSError):
                while os.read(a, 65536):
                    pass
        t = threading.Thread(target=drain, daemon=True)
        t.start()
        self.addCleanup(lambda: (p.kill(), p.wait(), t.join(5), os.close(a)))
        end = time.time() + 10
        while not self.tmux("list-clients").stdout and time.time() < end:
            time.sleep(0.05)
        tmux, pane = self.tmux("display", "-p", "-t", "t", "#{socket_path},#{pid},0 #{pane_id}").stdout.split()
        return {"TMUX": tmux, "TMUX_PANE": pane}

    def at(self):
        return self.tmux("list-clients", "-F", "#{pane_id}").stdout.strip()

    def test_the_clients_window(self):
        one = self.start()  # (in a tmux session of its own)
        env = self.client()
        self.assertNotEqual(self.at(), one["pane"])
        self.assertIn("showing " + one["session_id"][:8], self.show(**env))
        self.assertEqual(self.at(), one["pane"])
        self.env.update(env)
        two = self.start("--new")  # (a window of session t)
        self.show("--session", two["session_id"])
        self.assertEqual(self.at(), two["pane"])
        self.show()
        self.assertEqual(self.at(), one["pane"])
        self.assertEqual([f for f in os.listdir(self.bin) if f.startswith("typed")], [])

    def test_who_asks_comes_first(self):
        one = self.start()
        env = self.client()
        self.mode("trust")
        q = json.loads(self.popen("--new", "--wait").stdout.readline())
        self.assertIn("showing the new claude", self.show(**env))
        self.assertEqual(self.at(), q["pane"])
        self.show("--session", one["session_id"], **env)
        self.assertEqual(self.at(), one["pane"])
        self.show("--session", q["session_id"], **env)
        self.assertEqual(self.at(), q["pane"])
        self.answer(q["pane"])
        end = time.time() + 15
        while not paths.worker(self.root, q["session_id"]) and time.time() < end:
            time.sleep(0.05)
        self.show(**env)  # (nobody asks now: the attached one)
        self.assertEqual(self.at(), one["pane"])
        rec = os.path.join(paths.aic_dir(self.root), "workers", q["session_id"] + ".json")
        paths.update_json(rec, state="asking")  # (the record says so, the screen does not: answered already)
        self.show(**env)
        self.assertEqual(self.at(), one["pane"])
        self.write(os.path.join(self.bin, "dialog-" + q["session_id"]), screen("permission"))
        time.sleep(0.2)
        self.show(**env)
        self.assertEqual(self.at(), q["pane"])

    def test_the_claude_the_human_opened(self):
        env = self.client()
        self.assertIn("no worker runs here", self.show(code=1, **env))
        self.mode("trust")
        pane = self.open()
        self.assertIn("showing the claude you opened", self.show(**env))
        self.assertEqual(self.at(), pane)
        self.assertIn("the claude you opened is in tmux: `tmux attach -t mine:@", self.show())

    def test_the_same_server_with_nobody_attached(self):
        r = self.start()
        env = self.client()
        self.tmux("detach-client", "-s", "t")
        end = time.time() + 10
        while self.tmux("list-clients").stdout and time.time() < end:
            time.sleep(0.05)
        out = self.show(**env)
        self.assertIn("is in tmux: `tmux attach -t aic-", out)
        self.assertNotIn("another", out)
        self.assertIn(r["session_id"][:8], out)

    def test_how_to_attach_from_elsewhere(self):
        r = self.start()
        window = self.tmux("display", "-p", "-t", r["pane"], "#{session_name}:#{window_id}").stdout.strip()
        self.assertIn("is in tmux: `tmux attach -t %s`" % window, self.show())
        sock = os.path.join(self.tmp, "tmux", "tmux-%d" % os.getuid(), "default")
        self.assertIn("another tmux server; from a terminal outside this one: `tmux -S %s attach -t %s`" % (
                          sock, window),
                      self.show(TMUX="/tmp/other,1,0", TMUX_TMPDIR="/nowhere"))
        self.assertIn("session nope is not running", self.show("--session", "nope", code=1))
        self.tmux("kill-server")
        time.sleep(0.3)
        self.assertIn("is not running", self.show(code=1))


class AllowTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = os.path.join(self.root, ".claude", "settings.local.json")

    def allowed(self):
        return paths.read_json(self.settings)["permissions"]["allow"]

    def test_adds_only_what_is_asked(self):
        paths.write_json(self.settings, {"model": "x", "permissions": {
            "allow": ["Read", "Bash(make:*)"], "deny": ["Bash"]}})
        worker.init(self.root, BIN)
        self.assertEqual(self.allowed(), ["Read", "Bash(make:*)"])
        for _ in range(2):
            worker.init(self.root, BIN, ["./start test", "./start  test", "make", "python3 -m unittest"])
            self.assertEqual(self.allowed(), ["Read", "Bash(make:*)", "Bash(./start test:*)",
                                              "Bash(python3 -m unittest:*)"])
        s = paths.read_json(self.settings)
        self.assertEqual((s["model"], s["permissions"]["deny"]), ("x", ["Bash"]))
        worker.init(self.root, BIN)
        self.assertEqual(len(self.allowed()), 4)

    def test_refuses_what_would_allow_anything(self):
        for bad in ("", "  ", "python3", "/usr/bin/python3.12", "bash", "sh", "node", "python3 -m", "python3 -c",
                    "bash -lc x", "node -e 1", "env", "env FOO=1 pytest", "sudo make", "FOO=1", "FOO=1 bash",
                    "-x", "python3 -W ignore", "python3 -X dev", "python3 -u", "python3 -", "python3 /dev/stdin",
                    "python3 -m pdb", "python3 -m pdb x.py", "python3 -mpdb x.py", "python3 -m code", "python3 -i x.py",
                    "python3 -Z x.py", "bash -o pipefail", "bash -o pipefail -c x",
                    "perl -I lib", "perl -ne x", "ruby -I lib",
                    "ipython", "pwsh", "awk", "gawk -f x", "uv run", "uv run python", "uv run --with x pytest",
                    "npm exec",
                    "npm exec --", "pnpm dlx", "pipx run", "poetry run", "poetry run bash", "npx",
                    "npx -y x", "deno run",
                    "node --eval=1", "uv run env", "python3 -m coverage run", "docker exec", "docker exec web",
                    "docker run ubuntu", "docker exec web bash", "docker compose exec web", "kubectl exec", "kubectl exec pod",
                    "kubectl exec pod --", "uv tool run", "uv tool", "uv", "npm", "yarn node", "ts-node", "tsx", "ghci",
                    "jshell", "python3.12-dbg", "python3.12-dbg -m", "node --test-only", "node --inspect",
                    "FOO=1 uv run", "a; b", "a && b",
                    "a | b", "a > b", "echo $(x)", "echo `x`", "a\nb", "ls *", "x)", "'a'", "a\\b"):
            with self.subTest(bad), self.assertRaisesRegex(worker.WorkerError, "nothing was changed"):
                worker.init(self.root, BIN, ["make", bad])
        self.assertEqual(os.listdir(self.root), [])
        for good in ("pytest", "npm run test:unit", "./start test", "FOO=1 pytest", "bash run-tests.sh",
                     "uv run pytest", "uv run python -m pytest", "npx jest", "npm exec -- jest", "poetry run pytest -q",
                     "python3 -W ignore -u run.py", "python3 -X dev -m unittest", "bash -eu -o pipefail ci.sh",
                     "perl -I lib t/all.t", "node build.js", "deno test", "uv sync",
                     "node --test", "node --test test/", "ts-node build.ts", "tsx build.ts", "yarn node build.js", "npm test",
                     "docker exec web pytest", "docker compose exec web pytest -q", "docker compose up", "kubectl get pods",
                     "kubectl exec pod -- pytest", "uv tool run ruff check", "python3.12-dbg run.py", "python3 -m coverage run t.py",
                     "go test ./..."):
            self.assertEqual(worker.allow_rule(good), "Bash(%s:*)" % good)

    def test_broken_lists_are_left_alone(self):
        for perms in ([], {"allow": "Bash"}):
            paths.write_json(self.settings, {"permissions": perms})
            with self.assertRaisesRegex(worker.WorkerError, "is not a list"):
                worker.init(self.root, BIN, ["make"])
            self.assertEqual(paths.read_json(self.settings), {"permissions": perms})

    def test_the_hint(self):
        self.assertIsNone(worker.test_hint(self.root))
        cmds = {"dir": self.root, "commands": [{"name": "test"}, {"name": "."}]}
        with mock.patch.object(run, "listing", lambda cwd: cmds):
            self.assertEqual(worker.test_hint(self.root), "aic init --allow './start test'")
            worker.init(self.root, BIN, ["./start test"])
            self.assertIsNone(worker.test_hint(self.root))
            cmds["dir"] = os.path.dirname(self.root)  # (a start file above: ./start is not it)
            os.unlink(self.settings)
            self.assertIsNone(worker.test_hint(self.root))

    @needs_engine  # (else init would download it)
    @unittest.skipUnless(shutil.which("argc"), "needs argc")
    def test_the_command(self):
        with open(os.path.join(self.root, "start"), "w") as f:
            f.write("#!/usr/bin/env bash\n# @cmd Run the tests\ntest() { :; }\n"
                    "eval \"$(argc --argc-eval \"$0\" \"$@\")\"\n")
        env = {k: v for k, v in os.environ.items() if k != "TMUX"}

        def init(*argv):
            p = subprocess.run([sys.executable, BIN, "init", *argv], cwd=self.root, env=env, capture_output=True,
                               text=True)
            return p.returncode, p.stdout, p.stderr
        code, out, err = init()
        self.assertEqual((code, out.count("`aic init --allow './start test'`"), "permissions" in paths.read_json(
            self.settings)), (0, 1, False), err)
        self.assertEqual(init("--allow", "bash")[0], 1)
        code, out, err = init("--allow", "./start test", "--allow", "make check")
        self.assertEqual((code, self.allowed()), (0, ["Bash(./start test:*)", "Bash(make check:*)"]), err)
        self.assertNotIn("--allow", init()[1])


if __name__ == "__main__":
    unittest.main()
