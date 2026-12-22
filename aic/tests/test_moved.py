"""A session that Claude Code goes on with under a new id (moved to the background: `continued-in`) stays one session
to aic, under its first id: paths.canonical, the hook, sending. Made-up transcripts, in the shape of real ones."""
import json
import os
import pty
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
import test_target  # noqa: E402
import test_wait  # noqa: E402
from test_start import screen  # noqa: E402

from aic import docs, hook, paths, userstate, worker  # noqa: E402


def lines(*recs):
    return "".join(json.dumps(r) + "\n" for r in recs)


def derived(sid, *froms):
    """What a transcript says of where it comes from (a plain one: of no session)."""
    return {"type": "derived-from", "v": 1, "sessionId": sid, "sessions": [
        {"type": "claude_code_session", "id": x, "via": "fork"} for x in froms] or [
        {"type": "unknown", "id": None, "via": "subprocess", "started": sid}]}


def continued(old, new):
    return {"type": "continued-in", "timestamp": "2026-01-01T00:00:00.000Z", "sessionId": old, "continuedInSessionId": new}


class Moved(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(dir=sandbox.ROOT))
        self.dir = os.path.join(self.root, "transcripts")
        worker.init(self.root, "/x/bin/aic")
        p = mock.patch.dict(os.environ, {"HOME": self.root, "CLAUDE_PROJECT_DIR": self.root})
        p.start()
        self.addCleanup(p.stop)
        for k in ("TMUX", "TMUX_PANE"):
            os.environ.pop(k, None)

    def path(self, sid):
        return os.path.join(self.dir, sid + ".jsonl")

    def write(self, sid, *recs):
        paths.write_text(self.path(sid), lines(*recs))

    def add(self, sid, *recs):
        with open(self.path(sid), "a", encoding="utf-8") as f:
            f.write(lines(*recs))

    def hook(self, sid, event, pane=None, pid=None, **data):
        env = {"TMUX_PANE": pane, "TMUX": "/tmp/tmux-1/x,1,0"} if pane else {}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(hook, "worker_process", lambda: (pid or len(sid), "/dev/pts/%d" % (pid or len(sid)))):
            return hook.handle(dict({"hook_event_name": event, "session_id": sid, "cwd": self.root,
                                     "transcript_path": self.path(sid)}, **data))

    def files(self):
        return sorted(os.listdir(os.path.join(self.root, ".aic", "workers")))

    def forget(self):
        """As another process sees it."""
        for memo in (paths._LINKS, paths._ENDS, paths._FROM, paths._FIRST):
            memo.clear()

    def move(self, old, new, *before):
        self.add(old, continued(old, new))
        self.write(new, {"type": "ai-title", "aiTitle": "A task", "sessionId": new}, derived(new, *(before + (old,))))


class ChainTest(Moved):
    def start(self):
        self.write("S1", derived("S1"))
        self.hook("S1", "SessionStart", pane="%2", pid=11)

    def test_two_and_three(self):
        self.start()
        self.assertEqual((paths.canonical(self.root, "S1"), paths.current(self.root, "S1")), ("S1", "S1"))
        self.move("S1", "N1")
        for _ in range(2):
            for x in ("S1", "N1"):
                self.assertEqual((paths.canonical(self.root, x), paths.current(self.root, x)), ("S1", "N1"))
            self.forget()
        self.hook("N1", "SessionStart", pid=22)
        self.move("N1", "N2", "S1")
        for _ in range(2):
            for x in ("S1", "N1", "N2"):
                self.assertEqual((paths.canonical(self.root, x), paths.current(self.root, x)), ("S1", "N2"))
            self.forget()
        w = paths.worker(self.root, "N1")  # (N2 has not reported)
        self.assertEqual((w["session_id"], w["current"], w["transcript_path"], w["pane"], w["pane_pid"]),
                         ("S1", "N2", self.path("N2"), "%2", 11))
        self.hook("N2", "UserPromptSubmit", pid=33, prompt="x")
        self.assertEqual(self.files(), ["S1.json"])
        self.assertEqual([x["session_id"] for x in paths.workers(self.root)], ["S1"])
        w = paths.worker(self.root, "S1")
        self.assertEqual((w["current"], w["pid"], w["tty"], w["state"], w["pane"], w["pane_pid"], w["pane_tty"]),
                         ("N2", 33, "/dev/pts/33", "busy", "%2", 11, "/dev/pts/11"))
        self.forget()
        for x in ("S1", "N1", "N2"):
            os.unlink(self.path(x))  # (transcripts are cleaned up: what was found is kept)
            self.assertEqual((paths.canonical(self.root, x), paths.current(self.root, x)), ("S1", "N2"))

    def test_only_that_line_links(self):
        self.start()
        same = {"type": "user", "uuid": "u1", "message": {"role": "user", "content": "the same words"}}
        self.add("S1", same, {"type": "ai-title", "aiTitle": "A task"})
        self.write("F1", derived("F1", "S1"), same, {"type": "ai-title", "aiTitle": "A task"})  # (a fork)
        self.hook("F1", "SessionStart", pid=22)
        self.assertEqual(paths.canonical(self.root, "F1"), "F1")
        self.add("S1", continued("someone else's", "F1"), continued("S1", "S1"), continued("S1", "../x"),
                 {"type": "user", "message": {"content": '{"type":"continued-in","sessionId":"S1",'
                                                         '"continuedInSessionId":"F1"}'}})
        self.forget()
        self.assertEqual((paths.canonical(self.root, "F1"), paths.current(self.root, "S1")), ("F1", "S1"))

    def test_a_circle_ends(self):
        self.write("S1", derived("S1", "N1"), continued("S1", "N1"))
        self.write("N1", derived("N1", "S1"), continued("N1", "S1"))
        self.hook("S1", "SessionStart", pane="%2")
        self.assertIn(paths.canonical(self.root, "S1"), ("S1", "N1"))
        self.assertIn(paths.current(self.root, "S1"), ("S1", "N1"))

    def test_an_older_claude_code_does_not_say_where_it_comes_from(self):
        self.write("S1", {"type": "mode"})
        self.hook("S1", "SessionStart", pane="%2", pid=11)
        self.add("S1", continued("S1", "N1"))
        self.write("N1", {"type": "mode"})
        self.hook("N1", "PreToolUse", pid=22, tool_name="Read", tool_input={})
        self.assertEqual((self.files(), paths.worker(self.root, "N1")["session_id"]), (["S1.json"], "S1"))

    def test_records_an_older_hook_wrote(self):
        self.start()
        self.move("S1", "N1")
        rec = {"session_id": "N1", "transcript_path": self.path("N1"), "pid": 22, "tty": "/dev/pts/22", "pane": None,
               "tmux_socket": None, "state": "asking", "updated": time.time() + 1, "prompted": time.time() + 1}
        paths.write_json(os.path.join(self.root, ".aic", "workers", "N1.json"), rec)
        [w] = paths.workers(self.root)
        self.assertEqual((w["session_id"], w["current"], w["state"], w["pid"], w["pane"], w["pane_pid"], w["prompted"]),
                         ("S1", "N1", "asking", 22, "%2", 11, rec["prompted"]))
        self.assertEqual(paths.worker(self.root, "N1"), paths.worker(self.root, "S1"))


class HookTest(Moved):
    def setUp(self):
        super().setUp()
        self.doc = docs.path(self.root, "app").replace(".md", ".aic")
        paths.write_text(self.doc, "app\n")
        self.write("S1", derived("S1"))
        self.hook("S1", "SessionStart", pane="%2", pid=11)
        self.header = "[aic] Please plan it"

    def grant(self):
        now = time.time()
        g = {"session_id": "S1", "doc": "app", "path": os.path.realpath(self.doc), "created": now, "expires": now + 999,
             "header": self.header, "active": False, "written": False, "prompt": "plan", "source": "built-in",
             "backup": "/b"}
        userstate.write_json(hook.grant_path(self.root, "S1"), g)
        self.assertIsNotNone(hook.load_grant(self.root, "S1"))

    def edit(self, sid):
        return self.hook(sid, "PreToolUse", tool_name="Write", tool_input={"file_path": self.doc, "content": "x"})

    def test_a_grant_follows(self):
        self.grant()
        self.move("S1", "N1")
        self.hook("S1", "SessionEnd")  # (the process it left: it goes on)
        self.assertIsNotNone(self.edit("N1"))  # (not active yet)
        self.hook("N1", "UserPromptSubmit", prompt=self.header + "\n\nbody")
        self.assertTrue(hook.live_grant(self.root, "S1"))
        self.write("X1", derived("X1", "S1"))
        self.assertIsNotNone(self.edit("X1"))  # (a fork of it is another session)
        self.assertIsNone(self.edit("N1"))
        self.hook("N1", "Stop")
        self.assertIsNone(hook.load_grant(self.root, "S1"))
        self.assertIn("at", userstate.read_json(userstate.path(self.root, "turns", "S1.json")))
        self.assertFalse(os.path.exists(userstate.path(self.root, "turns", "N1.json")))

    def test_a_worker_cannot_say_it_is_another_ones(self):
        """Its own record and the names of files in the tree decide nothing about grants."""
        self.grant()
        self.hook("S1", "UserPromptSubmit", pane="%2", prompt=self.header)
        self.write("X1", derived("X1"))
        self.hook("X1", "SessionStart")
        fake = os.path.join(self.root, "fake", "S1.jsonl")
        paths.write_text(fake, lines(continued("S1", "X1")))
        for sid in ("S1", "X1"):
            paths.update_json(os.path.join(self.root, ".aic", "workers", sid + ".json"), transcript_path=fake, current="X1")
        self.forget()
        self.assertIsNotNone(self.edit("X1"))

    def test_a_hold_follows(self):
        self.move("S1", "N1")
        worker.hold(self.root, "S1")
        p = os.path.join(paths.session_dir(self.root, "S1"), "hold")
        self.hook("S1", "SessionEnd")
        self.assertTrue(os.path.exists(p))
        out = self.hook("N1", "PreToolUse", tool_name="Read", tool_input={})
        self.assertEqual((out["continue"], os.path.exists(p)), (False, False))
        self.assertEqual(paths.worker(self.root, "S1")["state"], "held")
        self.assertFalse(os.path.exists(paths.session_dir(self.root, "N1")))

    def test_it_reports_before_the_line_is_there(self):
        self.write("N1", derived("N1", "S1"))
        self.hook("N1", "SessionStart", pid=22)
        self.assertEqual(self.files(), ["N1.json", "S1.json"])
        self.add("S1", continued("S1", "N1"))
        self.hook("N1", "PreToolUse", pid=22, tool_name="Read", tool_input={})
        self.assertEqual(self.files(), ["S1.json"])
        w = paths.worker(self.root, "S1")
        self.assertEqual((w["pid"], w["state"], w["pane"], w["pane_pid"], w["current"]), (22, "busy", "%2", 11, "N1"))

    def test_its_ends(self):
        self.move("S1", "N1")
        self.hook("N1", "UserPromptSubmit", pid=22)
        self.hook("S1", "SessionEnd")  # (the window is closed, the session goes on)
        w = paths.worker(self.root, "S1")
        self.assertEqual((w["state"], w["pane"], w["current"], w["pid"]), ("busy", None, "N1", 22))
        self.assertFalse(paths.background(w))
        self.hook("N1", "SessionEnd")
        self.assertEqual(paths.worker(self.root, "S1")["state"], "ended")

    def test_the_old_one_taken_up_again(self):
        self.move("S1", "N1")
        self.hook("N1", "UserPromptSubmit", pid=22)
        self.hook("S1", "UserPromptSubmit", pane="%7", pid=33)  # (claude --resume S1)
        w = paths.worker(self.root, "N1")
        self.assertEqual((w["session_id"], w["current"], w["transcript_path"], w["pid"], w["pane"], w.get("pane_pid")),
                         ("S1", "S1", self.path("S1"), 33, "%7", 33))

    def test_a_deleted_directory_still_decides(self):
        with mock.patch.object(paths, "find_root", side_effect=OSError("gone")), mock.patch.dict(os.environ), \
                mock.patch.object(sys, "stderr"):
            del os.environ["CLAUDE_PROJECT_DIR"]
            self.assertIsNotNone(self.edit("S1"))


class SpareTest(Moved):
    def test_never_attached_or_offered(self):
        self.write("S1", derived("S1"))
        self.hook("S1", "SessionStart", pane="%2", pid=11)
        self.hook("spare", "SessionStart")  # (newest; it has no transcript)
        self.write("agent", derived("agent"))
        self.hook("agent", "UserPromptSubmit", prompt="started from the list of agents")
        self.assertEqual(paths.attached(self.root), "S1")
        with mock.patch.object(paths, "tty", lambda pid: "/dev/pts/%s" % pid):
            self.assertEqual({s["session_id"]: s["reachable"] for s in worker.sessions(self.root)},
                             {"S1": True, "spare": False, "agent": False})
            with self.assertRaisesRegex(worker.WorkerError, "worker pane unknown"):
                worker.deliver(self.root, "spare", "[aic] hello")
            self.move("S1", "N1")
            self.hook("N1", "SessionStart", pid=22)
            self.assertEqual({s["session_id"]: s["reachable"] for s in worker.sessions(self.root)},
                             {"S1": True, "spare": False, "agent": False})
            self.hook("S1", "SessionEnd")
            self.assertFalse(next(s for s in worker.sessions(self.root) if s["session_id"] == "S1")["reachable"])
            with mock.patch.object(worker, "_launch", side_effect=worker.WorkerError("launches")):
                with self.assertRaisesRegex(worker.WorkerError, "launches"):  # (none of them can be sent to)
                    worker.start(self.root)
        self.assertEqual(paths.attached(self.root), "S1")
        worker.attach(self.root, "N1")
        self.assertEqual((paths.pinned(self.root), paths.attached(self.root)), ("S1", "S1"))
        os.unlink(os.path.join(self.root, ".aic", "current"))
        os.unlink(os.path.join(self.root, ".aic", "workers", "S1.json"))
        self.assertIsNone(paths.attached(self.root))

    def test_transcripts_alone(self):
        self.dir = paths.claude_project_dir(self.root)
        self.write("S1", derived("S1"))
        self.move("S1", "N1")
        self.write("spare", derived("spare"))
        self.hook("spare", "SessionStart")
        self.assertEqual([(t["session_id"], t["transcript_path"]) for t in paths.transcript_sessions(self.root)
                          if t["session_id"] != "spare"], [("S1", self.path("N1"))])
        self.assertEqual((paths.attached(self.root), paths.transcript_path(self.root, "S1")), ("S1", self.path("N1")))


class BackTest(test_target.TargetTest):
    """TargetTest's S1 goes on as N1: what was rendered before, and with either id, is S1's."""

    def test_after_a_move(self):
        build, back = self.render("--prompt", "build", "--from", "2", "--to", "2"), self.back()
        with open(self.tpath, "a", encoding="utf-8") as f:
            f.write(lines(continued("S1", "N1")))
        paths.write_text(os.path.join(os.path.dirname(self.tpath), "N1.jsonl"), lines(derived("N1", "S1")))
        self.assertEqual(self.submit(build)[1]["session_id"], "S1")
        for r in (build, back):
            r["receipt"]["sid"] = "N1"
        self.assertEqual(self.submit(build)[1]["session_id"], "S1")
        self.assertEqual(self.submit(back)[1]["session_id"], "S1")  # (N1's window, S1's change)
        back["receipt"].update(sid="S1")
        back["receipt"]["back"]["sid"] = "N1"
        self.assertEqual(self.submit(back)[1]["session_id"], "S1")
        back["receipt"]["sid"] = "S2"
        self.refused_line(back, "session S1 made the change this asks to put back, not session The other work")
        self.assertEqual(self.sent, ["S1"] * 4)
        self.assertIn('"sent-back"', self.records()["S1", "reviews.json"])
        self.assertFalse(os.path.exists(paths.session_dir(self.root, "N1")))

    def refused_line(self, r, line):
        code, out, err = self.submit(r)
        self.assertEqual((code, out), (1, None))
        self.assertIn(line, err)


for name in [n for n in dir(test_target.TargetTest) if n.startswith("test_")]:
    setattr(BackTest, name, None)  # (only the rig)


class SendTest(test_wait.WaitTest):
    """A real pane: the claude in it shows the session, another process runs it."""

    def move(self):
        self.dir = os.path.join(self.tmp, "t")
        self.old, self.new = (os.path.join(self.dir, x + ".jsonl") for x in (self.sid, "N1"))
        self.record(transcript_path=self.old)
        paths.write_text(self.old, lines(derived(self.sid), continued(self.sid, "N1")))
        paths.write_text(self.new, lines({"type": "agent-name", "agentName": "A title"}, derived("N1", self.sid)))
        a, b = pty.openpty()
        p = subprocess.Popen(["sleep", "100"], stdin=b, start_new_session=True)
        self.addCleanup(lambda: (p.kill(), p.wait(), os.close(a), os.close(b)))
        self.aic_hook(p.pid, os.ttyname(b))

    def aic_hook(self, pid, tty):
        env = {k: v for k, v in self.env.items() if k != "TMUX"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(hook, "worker_process", lambda: (pid, tty)):
            hook.handle({"hook_event_name": "SessionStart", "session_id": "N1", "cwd": self.root, "transcript_path": self.new})

    def takes(self):
        """N1 records what is typed into the pane, as the real one does."""
        def run():
            self.wait_typed("hello")
            with open(self.new, "a", encoding="utf-8") as f:
                f.write(lines({"type": "user", "message": {"role": "user", "content": self.header}}))
        t = threading.Thread(target=run)
        t.start()
        self.addCleanup(t.join)

    def test_sending_after_a_move(self):
        self.move()
        w = paths.worker(self.root, self.sid)
        self.assertEqual((w["current"], w["pane"], w["transcript_path"]), ("N1", self.pane, self.new))
        self.assertNotEqual(w["pid"], w["pane_pid"])
        r = json.loads(self.r)
        r["receipt"]["sid"] = "N1"
        self.takes()
        code, out, err = self.end(self.submit(json.dumps(r)))
        out = json.loads(out)
        self.assertEqual((code, err, out["session_id"], "warning" in out), (0, "", self.sid, False))
        self.assertEqual((self.typed().count(self.header), self.control()), (1, ["submit"]))
        got = json.loads(self.aic("sessions", "--json").stdout)
        self.assertEqual([(s["session_id"], s["reachable"], s["attached"]) for s in got], [(self.sid, True, True)])
        r = json.loads(self.aic("start", "--json").stdout)
        self.assertEqual((r["session_id"], r["pane"]), (self.sid, self.pane))

    def test_its_window_shows_another_session(self):
        self.move()
        self.dialog(screen("back.ansi").replace("A title", "Another one"))
        p = self.submit()
        self.waiting(p, worker.OTHER % "Another one")
        self.dialog(screen("agents.ansi"))
        self.waiting(p, worker.AGENTS)
        self.dialog(None)
        self.takes()
        self.assertEqual(self.end(p)[0], 0)

    def test_its_name(self):
        for title, names, ok in (("A title", ("Atitle",), True), ("A ti…", ("Atitle",), True), ("Another", ("Atitle",), False),
                                 ("Another", (), True)):
            with mock.patch.object(worker, "_tmux", lambda *a, **k: screen("back.ansi").replace("A title", title)):
                if ok:
                    worker._check_screen("%1", wait=0, names=names)
                else:
                    with self.assertRaises(worker.Dialog):
                        worker._check_screen("%1", wait=0, names=names)


for name in [n for n in dir(test_wait.WaitTest) if n.startswith("test_")]:
    setattr(SendTest, name, None)
del name


def load_tests(loader, tests, pattern):
    """This file's tests, not those of the two it takes its rigs from."""
    return unittest.TestSuite(loader.loadTestsFromTestCase(c) for c in (
        ChainTest, HookTest, SpareTest, BackTest, SendTest))


if __name__ == "__main__":
    unittest.main()
