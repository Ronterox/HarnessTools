"""`aic start`: find the live worker, or start one in a detached tmux window.

A fake `claude` reports through the real hook; tmux only on servers under a TMUX_TMPDIR of the test's own."""
import json
import os
import shutil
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
from aic import paths, worker  # noqa: E402

BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "aic")

# starts as BIN/mode says: ok (reports, shows its input box), trust, login, question, silent, exit
CLAUDE = r'''#!%s
import json, os, subprocess, sys, time
here = os.path.dirname(os.path.abspath(sys.argv[0]))
mode = open(os.path.join(here, "mode")).read()
with open(os.path.join(here, "log"), "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd()}) + "\n")
if mode == "exit":
    sys.exit(1)
sid = sys.argv[sys.argv.index("--session-id") + 1] if "--session-id" in sys.argv else "mine"
print({"trust": " Trust this folder?\n ❯ No, exit", "login": " Select login method:", "question":
       " New MCP server found\n ❯ 1. Use it"}.get(mode, "Claude Code"), flush=True)
if mode == "ok":
    time.sleep(0.3)
    subprocess.run([%r], input=json.dumps({"hook_event_name": "SessionStart", "session_id": sid,
                                           "cwd": os.getcwd()}).encode())
    print("❯\u00a0", end="", flush=True)
got = sys.stdin.readline()
open(os.path.join(here, "typed" if sid == "mine" else "typed-" + sid), "w").write(got)
time.sleep(2)  # (what is pasted after the first line stays on the screen)
''' % (sys.executable, BIN + "-hook")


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

    def popen(self):
        return subprocess.Popen([sys.executable, BIN, "start", "--json"], cwd=self.root, env=self.env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def start(self):
        p = self.popen()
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
                self.fails("the new claude asks " + asks, "answer it in `tmux attach -t aic-", "try again")
                n = len(self.log())
                self.fails("claude already runs here (pid ", "has not reported to aic")  # not a second one
                self.assertEqual(len(self.log()), n)
                self.assertEqual([f for f in os.listdir(self.bin) if f.startswith("typed")], [])
                self.tmux("kill-server")
                time.sleep(0.3)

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


if __name__ == "__main__":
    unittest.main()
