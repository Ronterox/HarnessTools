"""A rendered message goes to the session it was written for, or nowhere (worker.target), whatever is attached
when it is sent."""
import io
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
from test_review import Project  # noqa: E402
from test_start import BIN, Tmux  # noqa: E402

from aic import hook, paths, review, worker  # noqa: E402


class TargetTest(Project):
    """S1 made the edits and is attached when the prompt is rendered; then the human types in S2."""

    def setUp(self):
        super().setUp()
        os.unlink(self.path(".aic/current"))  # (auto-attach, the default)
        self.ask("raise the limit")
        self.edit("auth.py", "LIMIT = 5", "LIMIT = 6")
        self.tick()
        self.worker("S1", 100)
        self.worker("S2", 50)
        self.alive = ["S1", "S2"]
        self.patch(worker, "live", lambda root: [paths.worker(root, s) for s in self.alive])
        self.sent = []

        def deliver(root, sid, header, body=None, now=False):
            self.sent.append(sid)
            self.grant = hook.load_grant(root, sid)
            return "%9"
        self.patch(worker, "deliver", deliver)

    def worker(self, sid, prompted):
        t = self.tpath if sid == "S1" else os.path.join(self.root, ".claude", "T2.jsonl")
        if sid == "S2":
            paths.write_text(t, '{"type": "ai-title", "aiTitle": "The other work"}\n')
        paths.write_json(self.path(".aic/workers/%s.json" % sid), {
            "session_id": sid, "state": "idle", "prompted": prompted, "transcript_path": t})

    def flip(self):
        self.assertEqual(paths.attached(self.root), "S1")
        self.worker("S2", 200)
        self.assertEqual(paths.attached(self.root), "S2")

    def submit(self, r, *argv):
        sys.stderr.truncate(0)
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(r))):
            code, out = self.aic("submit", "--rendered", "-", "--json", *argv)
        return code, json.loads(out) if out else None, sys.stderr.getvalue().replace("\0", "")

    def refused(self, r, line):
        before = self.records()
        code, out, err = self.submit(r)
        self.assertEqual((code, out, err, self.sent), (1, None, "aic: %s\n" % line, []))
        self.assertEqual(self.records(), before)

    def records(self):
        return {(s, f): paths.read_text(os.path.join(paths.session_dir(self.root, s), f)) for s in ("S1", "S2")
                for f in ("reviews.json", "scopes.json", "control.jsonl", "state.json", "sent.app.md")}

    def back(self):
        code, out = self.aic("review", "back", "--concept", "app/log_in", "--reason", "why", "--json")
        self.assertEqual(code, 0)
        return json.loads(out)

    def render(self, *argv):
        code, out = self.aic("render", "--json", "--doc", "app", *argv)
        self.assertEqual(code, 0, sys.stderr.getvalue())
        return json.loads(out)

    def test_goes_to_its_session_and_is_recorded_there(self):
        build, plan = (self.render("--prompt", p, "--from", "2", "--to", "2") for p in ("build", "plan"))
        back = self.back()
        for r in (build, plan, back):
            self.assertEqual(r["receipt"]["sid"], "S1")
        self.assertEqual(back["receipt"]["back"]["sid"], "S1")
        self.flip()
        code, out, err = self.submit(build)
        self.assertEqual((code, out["session_id"], out["title"], err), (0, "S1", "S1", ""))
        self.assertIn("submitted to %9", out["message"])
        self.assertEqual(self.submit(plan)[0], 0)
        self.assertEqual((self.grant["session_id"], self.grant["doc"]), ("S1", "app"))
        self.assertEqual(self.submit(back)[0], 0)
        self.assertEqual(self.sent, ["S1"] * 3)
        self.assertIn('"sent-back"', self.records()["S1", "reviews.json"])
        self.assertEqual(len(json.loads(self.records()["S1", "scopes.json"])), 3)  # (the put back's too)
        self.assertEqual({v for (s, _), v in self.records().items() if s == "S2"}, {""})

    def test_its_session_is_over(self):
        r, back = self.render("--prompt", "build", "--from", "2", "--to", "2"), self.back()
        self.alive = ["S2"]
        for x in (r, back):
            self.refused(x, "written for session S1, which is not running: nothing was sent")
        r["receipt"]["sid"], self.alive = "S2", ["S1"]
        self.refused(r, "written for session The other work, which is not running: nothing was sent")
        r["receipt"]["sid"] = "../../x"
        self.refused(r, "bad receipt: sid")

    def test_the_human_picks_another_session(self):
        r = self.render("--prompt", "build", "--from", "2", "--to", "2")
        self.assertGreater(r["receipt"]["seq"], 0)
        r["receipt"].update(sid="S2", edits_sent=True)
        code, out, err = self.submit(r)  # (S2 has no trace: `seq` was S1's)
        self.assertEqual((code, out["session_id"], out["title"], err), (0, "S2", "The other work", ""))
        self.assertEqual(self.sent, ["S2"])
        self.assertEqual((self.records()["S1", "scopes.json"], self.records()["S2", "state.json"]), ("", ""))
        self.assertNotEqual(self.records()["S2", "scopes.json"], "")

    def test_a_put_back_never_changes_session(self):
        r = self.back()
        r["receipt"]["sid"] = "S2"
        line = "session S1 made the change this asks to put back, not session The other work: nothing was sent"
        self.refused(r, line)
        self.alive = ["S2"]
        self.refused(r, line)
        unknown = "this asks to put a change back but not which session made it: nothing was sent; render it again"
        r["receipt"]["sid"] = "S1"
        for where in (r["receipt"], r["receipt"]["back"]):  # (an older editor's)
            sid = where.pop("sid")
            self.refused(r, unknown)
            where["sid"] = sid
        r["receipt"]["back"] = None
        self.refused(r, unknown)

    def test_written_before_there_was_a_session(self):
        for s in ("S1", "S2"):
            os.unlink(self.path(".aic/workers/%s.json" % s))
        with mock.patch.object(paths, "transcript_sessions", lambda root: []):
            r = self.render("--prompt", "message", "--input", "hello")
        self.assertIsNone(r["receipt"]["sid"])
        self.worker("S1", 100)
        self.alive = ["S1"]
        self.refused(r, "written before there was a session: nothing was sent; choose the session it is for "
                        "(`aic start` starts one)")
        r["receipt"]["sid"] = "S1"
        self.assertEqual(self.submit(r)[1]["session_id"], "S1")

    def test_an_older_editors_receipt_goes_to_the_attached_one(self):
        r = self.render("--prompt", "message", "--input", "hello")
        del r["receipt"]["sid"], r["receipt"]["seq_of"]
        r["receipt"]["seq"] = 0
        self.flip()
        self.assertEqual(self.submit(r)[1]["session_id"], "S2")

    def test_a_diff_against_what_another_session_got(self):
        self.put(".aic/docs/notes.md", "# Notes\n\none\n")
        r = json.loads(self.aic("render", "--json", "--prompt", "spec", "--doc", "notes")[1])
        paths.write_text(os.path.join(paths.session_dir(self.root, "S2"), "sent.notes.md"), "# Old\n")
        r["receipt"]["sid"] = "S2"
        self.refused(r, "this goes by what another session was last sent of notes: attach the session it is for and "
                        "render it again")

    def test_send_rendered_itself_checks(self):
        r = self.back()
        with self.assertRaisesRegex(worker.WorkerError, "written for another session"):
            worker.send_rendered(self.root, "S2", r["header"], r["body"], r["receipt"])


class LiveTest(unittest.TestCase):
    def test_one_process_is_in_one_session(self):
        ws = [{"session_id": s, "pid": p, "tty": "/dev/pts/9", "updated": u, "prompted": u, "state": st} for s, p, u, st in (
            ("old", 7, 1, "idle"), ("new", 7, 2, "idle"), ("ended", 7, 3, "ended"), ("other", 8, 0, "busy"))]
        with mock.patch.object(paths, "workers", lambda r: sorted(ws, key=lambda w: -w["updated"])), \
                mock.patch.object(paths, "tty", lambda pid: "/dev/pts/9"):
            self.assertEqual([w["session_id"] for w in worker.live("/x")], ["new", "other"])


class RealPaneTest(Tmux):
    def test_two_live_sessions(self):
        """Two fake claudes in real panes: the words are typed into the one the message was written for."""
        one = self.start()["session_id"]
        argv = [sys.executable, BIN]

        def aic(*a, **k):
            return subprocess.run(argv + list(a), cwd=self.root, env=self.env, capture_output=True, text=True, **k)
        r = aic("render", "--json", "--prompt", "message", "--input", "hello").stdout
        self.tmux("new-session", "-d", "-s", "human", "-c", self.root.replace("#", "##"),
                  os.path.join(self.bin, "claude"))
        end = time.time() + 15
        while paths.attached(self.root) != "mine" and time.time() < end:
            time.sleep(0.05)
        self.assertEqual(paths.attached(self.root), "mine")
        p = aic("submit", "--rendered", "-", "--json", input=r)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(json.loads(p.stdout)["session_id"], one)
        typed = os.path.join(self.bin, "typed-" + one)
        while not os.path.exists(typed) and time.time() < end:
            time.sleep(0.05)
        self.assertTrue(paths.read_text(typed).startswith(json.loads(r)["header"][:20]))
        self.assertFalse(os.path.exists(os.path.join(self.bin, "typed")))
        self.tmux("kill-session", "-t", "aic-my__S_proj-" + one[:4])
        while one in [w["session_id"] for w in worker.live(self.root)] and time.time() < end:
            time.sleep(0.05)
        p = aic("submit", "--rendered", "-", input=r)  # (that claude has ended)
        self.assertEqual((p.returncode, p.stdout), (1, ""))
        self.assertEqual(p.stderr, "aic: written for session %s, which is not running: nothing was sent\n" % one[:8])


if __name__ == "__main__":
    unittest.main()
