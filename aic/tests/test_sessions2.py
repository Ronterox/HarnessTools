"""Several worker sessions in one checkout: who an edit is credited to (aic/watch.py), and what `aic turn --all` and
`--session` say of each (aic/review.py). The rig is test_review.Project's: S1 is attached, S2 is live too."""
import contextlib
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
import test_review  # noqa: E402
from aic import paths, prompts, review, watch, worker  # noqa: E402


class Two(test_review.Project):
    def setUp(self):
        super().setUp()
        self.two = os.path.join(self.root, ".claude", "T2.jsonl")
        paths.write_json(os.path.join(paths.aic_dir(self.root), "workers", "S2.json"),
                         {"session_id": "S2", "transcript_path": self.two, "state": "busy"})
        self.live = ["S1", "S2"]
        self.patch(watch, "LOOK", 0)
        self.patch(watch, "FRESH", 0)  # (what it is for: test_a_change_newer_than_the_transcripts)
        self.patch(worker, "live", lambda root: [paths.worker(root, s) for s in self.live])
        with self.s2():
            self.rec({"type": "ai-title", "aiTitle": "Second task"})
        self.tick()

    @contextlib.contextmanager
    def s2(self):
        """What Claude Code writes in here is session S2's."""
        one, self.tpath = self.tpath, self.two
        try:
            yield
        finally:
            self.tpath = one

    def trace(self, sid, agent=None):
        d = paths.session_dir(self.root, sid)
        return paths.read_jsonl(os.path.join(d, "agents/%s.jsonl" % agent if agent else "trace.jsonl"))

    def edited(self, sid, agent=None):
        """{file: how it was seen} of the edits in a trace."""
        return {e["file"]: e.get("via") or e.get("tool") or e["kind"] for e in self.trace(sid, agent) if e.get("hunks")}

    def units(self, sid):
        """{unit: who} of session `sid`'s last turn."""
        d = review.turn(self.root, sid=sid)
        return {e["unit"]: e["agent"] for x in d["concepts"] + d["uncovered"] for e in x["edits"]}


class CreditTest(Two):
    def both_ask(self):
        self.ask("one thing")
        with self.s2():
            self.ask("another thing")
        self.tick()

    def test_an_edit_a_bash_edit_and_a_subagents_are_their_sessions(self):
        self.both_ask()
        with self.s2():
            self.edit("auth.py", "return 429", "return 423")
            self.tick()
            self.bash("notes.py", '    note["title"] = title\n', '    note["title"] = title.strip()\n')
            self.tick()
            self.spawn("aa", "Fix slugs")
            self.edit("util.py", "text.lower()", "text.upper()", "aa")
            self.bash("tests/test_auth.py", "== 200", "== 201", "aa")
        self.tick()
        self.result(self.call("Bash", {"command": "ls"}))  # S1 looks around, and changes nothing
        self.tick()
        self.assertEqual(self.edited("S1"), {})
        self.assertEqual(self.edited("S2"), {"auth.py": "Edit", "notes.py": "Bash"})
        self.assertEqual(self.edited("S2", "aa"), {"util.py": "Edit", "tests/test_auth.py": "Bash"})
        r = prompts.render(self.root, "S1", "message", "app", input_text="hi")
        self.assertFalse(r["receipt"]["edits_sent"])
        self.assertEqual(self.units("S1"), {})
        self.assertEqual(self.units("S2"), {"auth.py:login": None, "notes.py:rename": None, "util.py:slug": "aa",
                                            "tests/test_auth.py:test_login": "aa"})

    def test_a_human_save_is_no_sessions(self):
        self.both_ask()
        x = self.call("Bash", {"command": "sleep"})
        with self.s2():
            y = self.call("Bash", {"command": "sleep"})
        self.human("notes.py", '    note["title"] = title\n', '    note["title"] = title.strip()\n')
        with self.s2():
            self.result(y)
        self.result(x)
        self.tick()
        self.assertEqual((self.edited("S1"), self.edited("S2")), ({"notes.py": "human"}, {}))

    def test_the_call_that_ran_when_the_file_changed(self):
        self.both_ask()
        long = self.call("Bash", {"command": "long"})
        self.change("auth.py", "return 429", "return 423")
        time.sleep(0.12)
        with self.s2():
            self.bash("util.py", "text.lower()", "text.upper()")
            self.result(self.call("Bash", {"command": "ls"}))
        self.tick()
        self.assertEqual((self.edited("S1"), self.edited("S2")), ({}, {"util.py": "Bash"}))  # (auth.py: S1's, to come)
        os.unlink(self.path("notes.py"))
        self.result(long)
        self.tick()
        self.assertEqual((self.edited("S1"), self.edited("S2")), (
            {"auth.py": "Bash", "notes.py": "Bash"}, {"util.py": "Bash"}))
        self.assertEqual([e.get("maybe") for e in self.trace("S1") if e.get("hunks")], [None, None])
        # util.py changed while both ran
        self.assertEqual([e.get("maybe") for e in self.trace("S2") if e.get("hunks")], [["S1"]])

    def test_two_bash_calls_at_once_are_said(self):
        self.both_ask()
        x = self.call("Bash", {"command": "a"})
        with self.s2():
            y = self.call("Bash", {"command": "b"})
            self.change("auth.py", "return 429", "return 423")
            self.result(y)
        self.result(x)
        self.tick()
        self.assertEqual((self.units("S1"), self.units("S2")), ({}, {"auth.py:login": None}))  # (it returned first)
        self.rec({"type": "ai-title", "aiTitle": "First task"})
        self.assertIn('auth.py changed while a Bash call of session "First task" ran too: either may have done it',
                      review.turn(self.root, sid="S2")["notes"])
        self.assertIn('auth.py changed while a Bash call of session "Second task" ran too: either may have done it, it '
                      "is listed in that session's turn", review.turn(self.root, sid="S1")["notes"])

    def test_a_test_run_beside_the_call_that_wrote_the_file(self):  # (as seen live)
        self.both_ask()
        with self.s2():
            self.spawn("aa", "Review")
            y = self.call("Bash", {"command": "./start test"}, "aa")
        x = self.call("Bash", {"command": "#" * 5000 + "\nsed -i s/429/423/ auth.py"})
        self.change("auth.py", "return 429", "return 423")
        with self.s2():
            self.result(y, {}, "aa")
        self.tick()
        self.assertEqual((self.edited("S1"), self.edited("S2", "aa")), ({}, {}))
        self.result(x)
        self.tick()
        self.assertEqual((self.edited("S1"), self.edited("S2", "aa")), ({"auth.py": "Bash"}, {}))
        self.assertEqual([e.get("maybe") for e in self.trace("S1") if e.get("hunks")], [["S2"]])
        self.assertEqual(self.w.doubt, {})

    def test_a_change_newer_than_the_transcripts(self):
        self.both_ask()
        with self.s2():
            patch = self.change("auth.py", "return 429", "return 423")  # its Edit is in no transcript yet
        with mock.patch.object(watch, "FRESH", 0.3):
            self.bash("util.py", "text.lower()", "text.upper()")
            self.tick()
            self.assertEqual((self.edited("S1"), self.edited("S2")), ({}, {}))
            with self.s2():
                self.result(self.call("Edit", {"file_path": self.path("auth.py")}), patch)
            time.sleep(0.35)
            self.tick()  # (no other Bash call is needed)
        self.assertEqual((self.edited("S1"), self.edited("S2")), ({"util.py": "Bash"}, {"auth.py": "Edit"}))
        self.assertEqual([(e["id"], e["turn"]) for e in self.trace("S1") if e.get("hunks")], [
            (e["id"] + ":util.py", 1) for e in self.trace("S1") if e.get("tool") == "Bash" and not e.get("hunks")])
        self.assertEqual(self.w.held, [])

    def beside(self, save, fresh=0.0):
        """S1's Bash rewrites auth.py; before it returns `save` changes the file elsewhere. -> S1's edits by Bash."""
        self.both_ask()
        with mock.patch.object(watch, "FRESH", fresh):
            x = self.call("Bash", {"command": "./start fmt && ./start test"})
            self.change("auth.py", "import os\n", "import os\nimport re\nimport sys\n")
            self.change("auth.py", "return 429", "return 423")
            self.tick()
            save()
            self.tick()
            self.result(x)
            self.tick()
            time.sleep(fresh)
            self.tick()
        self.assertEqual((self.w.waiting, self.w.held), ([], []))
        return [e for e in self.trace("S1") if e.get("via") == "Bash"]

    def check_edit_beside(self, fresh):
        def edit():
            with self.s2():
                self.edit("auth.py", "return 0", "return 1")
        found = self.beside(edit, fresh)
        self.assertEqual([[h["lines"] for h in e["hunks"]] for e in found],
                         [[["+import re", "+import sys"], ["-        return 429", "+        return 423"]]])
        self.assertNotIn("maybe", found[0])
        self.assertEqual(self.units("S1"), {"auth.py": None, "auth.py:login": None})
        self.assertEqual(self.units("S2"), {"auth.py:failures": None})
        d = review.turn(self.root, sid="S2")
        self.assertEqual([(e["start"], e["end"]) for e in d["concepts"][0]["edits"]], [(15, 15)])
        self.assertEqual(d["notes"], [])
        t = [[(r["start"], r["end"]) for r in paths.read_json(os.path.join(
            paths.session_dir(self.root, s), "touched.json"))["auth.py"]] for s in ("S1", "S2")]
        self.assertEqual(t, [[(2, 3), (10, 10)], [(15, 15)]])

    def test_an_edit_of_a_file_a_bash_call_has_changed(self):
        self.check_edit_beside(0)

    def test_an_edit_of_a_file_a_bash_call_has_changed_a_moment_ago(self):
        self.check_edit_beside(0.2)

    def test_a_change_told_late_is_in_its_place(self):
        e = {"kind": "tool", "file": "a", "hunks": [{"start": 1, "lines": ["+a"]}]}
        one = [dict(e, id="x", ts=1, done=5), dict(e, id="late", ts=1, done=6, made=2), dict(e, id="y", ts=1, done=4)]
        self.assertEqual([ev["id"] for ev, _ in review._ordered(one, {}, [[dict(e, id="other", ts=3, done=3)]])],
                         ["late", "other", "x", "y"])

    def test_a_human_save_of_a_file_a_bash_call_has_changed(self):
        found = self.beside(lambda: self.human("auth.py", "return 0", "return 1\n    # one"))
        self.assertEqual(len(found[0]["hunks"]), 2)
        self.assertEqual(self.units("S1"), {"auth.py": None, "auth.py:login": None})
        self.assertEqual(worker._human_edits_since(self.sdir, 0), ["auth.py:15-16"])

    def test_an_edit_of_the_very_lines_a_bash_call_has_changed(self):
        def edit():
            with self.s2():
                self.edit("auth.py", "return 423", "return 418")
        found = self.beside(edit)
        self.assertEqual([h["lines"] for h in found[0]["hunks"]][1], ["-        return 429", "+        return 423"])
        self.assertEqual(self.units("S2"), {"auth.py:login": None})

    def test_an_edit_that_can_not_be_told_from_it_is_said(self):
        def edit():
            with self.s2():
                tid = self.call("Edit", {"file_path": self.path("auth.py")})
                patch = self.change("auth.py", "return 0", "return 1")
                patch["structuredPatch"][0]["lines"][0] = " not in the file"
                self.result(tid, patch)
        self.assertEqual(self.beside(edit), [])
        self.assertIn('auth.py was edited by this session while a Bash call of session "S1" ran: what that call '
                      "changed in it is not known", review.turn(self.root, sid="S2")["notes"])
        self.assertIn('auth.py was edited by session "Second task" while a Bash call of this session ran: what that '
                      "call changed in it is not known", review.turn(self.root, sid="S1")["notes"])

    def test_a_save_that_can_not_be_told_from_it_is_said(self):
        def save():
            self.change("auth.py", "return 0", "return 1")
            paths.append_jsonl(os.path.join(self.sdir, "human.jsonl"), {"ts": time.time(), "file": "auth.py", "hunks": [
                {"start": 1, "count": 1, "lines": ["+nowhere"]}]})
        self.assertEqual(self.beside(save), [])
        self.assertIn("auth.py was edited by you while a Bash call of this session ran: what that call changed in it "
                      "is not known", review.turn(self.root, sid="S1")["notes"])

    def seen(self, sid):
        return [(e.get("via") or e.get("tool") or e["kind"], e.get("maybe"), [
            l for h in e["hunks"] for l in h["lines"] if l[0] == "+"]) for e in self.trace(sid) if e.get("hunks")]

    def after(self, edit, old, new, fresh):
        """`edit`, then a Bash call of S1's starts and changes auth.py; all of it is read in one tick."""
        self.both_ask()
        with mock.patch.object(watch, "FRESH", fresh):
            edit()
            time.sleep(0.06)
            x = self.call("Bash", {"command": "job"})
            self.change("auth.py", old, new)
            self.result(x)
            for _ in range(2):
                self.tick()
                time.sleep(fresh)
            self.tick()
        self.assertEqual((self.w.waiting, self.w.held, self.w.doubt), ([], [], {}))

    def test_a_bash_call_changes_the_line_beside_an_edit_right_after_it(self):
        def edit():
            with self.s2():
                self.edit("auth.py", "return 429", "return 423")
        self.after(edit, "    return 200", "    return 201", 0.2)
        self.assertEqual(self.seen("S2"), [("Edit", None, ["+        return 423"])])
        self.assertEqual(self.seen("S1"), [("Bash", None, ["+    return 201"])])

    def test_a_bash_call_changes_the_line_beside_a_save_right_after_it(self):
        self.after(lambda: self.human("auth.py", "return 429", "return 423"), "    return 200", "    return 201", 0)
        self.assertEqual(self.seen("S1"), [("human", None, ["+        return 423"]),
                                           ("Bash", None, ["+    return 201"])])

    def test_a_bash_call_after_an_edit_is_not_the_one_before_it(self):
        def edit():
            with self.s2():
                self.result(self.call("Bash", {"command": "ls"}))
                time.sleep(0.03)
                self.edit("auth.py", "return 429", "return 423")
        self.after(edit, 'return "ok"', 'return "fine"', 0.2)
        self.assertEqual(self.seen("S2"), [("Edit", None, ["+        return 423"])])
        self.assertEqual(self.seen("S1"), [("Bash", ["S2"], ['+    return "fine"'])])  # (`ls` was read with it)

    def test_changes_beside_an_edit_before_and_after_it(self):
        self.both_ask()
        x = self.call("Bash", {"command": "job"})
        self.change("auth.py", "    if failures(user) >= LIMIT:", "    if failures(user) > LIMIT:")
        with self.s2():
            self.edit("auth.py", "return 429", "return 423")
        time.sleep(0.02)
        self.change("auth.py", "    return 200", "    return 201")
        self.result(x)
        self.tick()
        self.tick()
        self.assertEqual(self.trace("S2")[-1]["mixed"], ["S1"])  # (neither way can the edit be taken out: said)

    def test_a_program_changes_what_an_edit_wrote(self):
        self.ask("one")
        self.edit("auth.py", "return 429", "return 423")
        self.change("auth.py", "return 423", "return (423)")  # (a formatter, on a hook)
        self.change("auth.py", "    if failures(user) >= LIMIT:", "    if (failures(user) >= LIMIT):")
        with mock.patch.object(watch, "redo_hunks", lambda *a: None):
            self.tick()
        self.assertEqual(self.trace("S1")[-1]["mixed"], [])
        self.assertIn("auth.py changed in another way as it was edited (a hook, another program?): what that changed "
                      "is not known", review.turn(self.root)["notes"])

    def test_hunks_out_and_in_again(self):
        a = ["a", "b", "c", "d", "e", "f"]
        for b in (["x"] + a, a[1:], ["a", "B", "c", "d", "d2", "e", "f"], ["a", "b", "f", "g"], []):
            hunks = watch.diff_hunks(a, b)
            self.assertEqual((watch.undo_hunks(b, hunks), watch.redo_hunks(a, hunks)), (a, b))
        self.assertIsNone(watch.redo_hunks(["z"], [{"start": 1, "count": 1, "lines": ["-a", "+b"]}]))
        self.assertIsNone(watch.redo_hunks([], [{"start": 1, "count": 9, "lines": ["+b"]}]))  # (a cut one)

    def test_a_failed_edit_takes_nothing(self):
        def fail():
            with self.s2():
                tid = self.call("Edit", {"file_path": self.path("auth.py")})
                self.rec({"type": "user", "toolUseResult": "Error: String to replace not found", "message": {
                    "role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": "no",
                                                 "is_error": True}]}})
        self.assertEqual(len(self.beside(fail)[0]["hunks"]), 2)

    def test_edits_alone_leave_nothing_to_credit(self):
        self.put("t.py", "def t():\n\tif 1:\n\t\treturn 1\n")
        self.both_ask()
        self.result(self.call("Bash", {"command": "ls"}))
        self.tick()
        self.edit("auth.py", "return 0", "return 1")
        self.edit("auth.py", "import os\n", "import os\nimport re\n")
        with self.s2():
            self.edit("auth.py", "return 1", "return 2")
            tid = self.call("Edit", {"file_path": self.path("t.py")})  # (patches have two spaces for a leading tab)
            patch = self.change("t.py", "return 1", "return 2")
            for h in patch["structuredPatch"]:
                h["lines"] = [l[0] + l[1:].replace("\t", "  ") for l in h["lines"]]
            self.result(tid, patch)
        self.human("auth.py", "return 200", "return 201")
        new = "def n():\n" + "    pass\n" * 500  # (longer than its hunk)
        self.put("n.py", new)
        self.result(self.call("Write", {"file_path": self.path("n.py")}), {"type": "create", "content": new})
        self.tick()
        self.assertEqual(self.w.waiting, [])
        self.result(self.call("Bash", {"command": "ls"}))
        self.tick()
        self.assertEqual([e["file"] for s in ("S1", "S2") for e in self.trace(s) if e.get("via")], ["t.py"])

    def test_an_edit_read_after_a_later_one_of_the_same_file(self):
        self.both_ask()
        with self.s2():
            a = self.call("Edit", {"file_path": self.path("auth.py")})
            first = self.change("auth.py", "return 429", "return 423")
        self.edit("auth.py", "return 0", "return 1")
        self.tick()  # S2's edit is in the file, its result not read yet
        with self.s2():
            self.result(a, first)
        self.tick()
        self.result(self.call("Bash", {"command": "ls"}))
        self.tick()
        self.assertEqual(self.w.waiting, [])
        self.assertEqual((self.edited("S1"), self.edited("S2")), ({"auth.py": "Edit"}, {"auth.py": "Edit"}))

    def two_calls(self, fresh, between):
        """S1's Bash changes auth.py and returns, then S2's does. -> {session: [(maybe, lines added)]}"""
        self.both_ask()
        with mock.patch.object(watch, "FRESH", fresh):
            self.bash("auth.py", "return 429", "return 423")
            between()
            time.sleep(0.12)
            with self.s2():
                self.bash("auth.py", "return 0", "return 1")
            self.tick()
            time.sleep(fresh)
            self.tick()
        return {s: [(e.get("maybe"), [h["lines"][1] for h in e["hunks"]]) for e in self.trace(s) if e.get("hunks")]
                for s in ("S1", "S2")}

    def test_two_calls_changed_a_file_and_are_read_together(self):
        self.assertEqual(self.two_calls(0, lambda: None), {
            "S1": [], "S2": [(["S1"], ["+        return 423", "+    return 1"])]})

    def test_two_calls_changed_a_file_and_are_read_together_a_moment_ago(self):
        self.assertEqual(self.two_calls(0.3, lambda: None), {
            "S1": [], "S2": [(["S1"], ["+        return 423", "+    return 1"])]})

    def test_a_file_changed_again_before_the_first_change_was_credited(self):
        self.assertEqual(self.two_calls(0.3, self.tick), {
            "S1": [(None, ["+        return 423"])], "S2": [(None, ["+    return 1"])]})

    def test_hand_edits_stay_where_they_are(self):
        self.both_ask()
        self.human("auth.py", "return 0", "return 1")
        self.tick()
        with self.s2():
            self.edit("auth.py", "import os\n", "import os\nimport re\nimport sys\n")
        self.tick()
        self.assertEqual(worker._human_edits_since(self.sdir, 0), ["auth.py:15-15"])
        r = prompts.render(self.root, "S1", "message", "app", input_text="hi")
        self.assertIn("My hand edits since my last message: auth.py:15-15", r["body"])
        self.assertEqual(worker._human_edits_since(paths.session_dir(self.root, "S2"), 0), [])

    def test_another_sessions_edits_move_a_turns(self):
        self.both_ask()
        self.edit("auth.py", "return 0", "return 1")
        with self.s2():
            self.edit("auth.py", "import os\n", "import os\nimport re\nimport sys\n")
            self.edit("auth.py", "    return 1", "    return 1 + 1")
        self.tick()
        d = review.turn(self.root)
        self.assertEqual([(e["start"], e["end"], e["unit"]) for x in d["concepts"] for e in x["edits"]],
                         [(15, 15, "auth.py:failures")])
        self.assertEqual((d["uncovered"], d["notes"]), ([], []))

    def test_sessions_come_and_go(self):
        self.both_ask()
        with self.s2():
            self.edit("auth.py", "return 429", "return 423")
        self.live = ["S1"]
        self.tick()  # it ended: what it wrote last is still read
        self.assertEqual((list(self.w.sessions), self.edited("S2")), (["S1"], {"auth.py": "Edit"}))
        with self.s2():
            self.edit("notes.py", '    note["title"] = title\n', "")
        self.live = ["S1", "S2"]
        self.tick()
        self.result(self.call("Bash", {"command": "ls"}))
        self.tick()
        self.assertEqual((self.edited("S1"), self.edited("S2")), ({}, {"auth.py": "Edit", "notes.py": "Edit"}))
        self.assertEqual([e["seq"] for e in self.trace("S2")], [1, 2, 3])
        three = os.path.join(self.root, ".claude", "T3.jsonl")
        paths.write_json(os.path.join(paths.aic_dir(self.root), "workers", "S3.json"),
                         {"session_id": "S3", "transcript_path": three, "state": "busy"})
        self.live.append("S3")
        self.two = three
        with self.s2():  # a third one, with an edit made before the watcher saw it
            self.ask("a third thing")
            self.edit("util.py", "text.lower()", "text.upper()")
        self.tick()
        self.result(self.call("Bash", {"command": "ls"}))
        self.tick()
        self.assertEqual((self.edited("S1"), self.edited("S3")), ({}, {"util.py": "Edit"}))

    def test_one_broken_session_stops_no_other(self):
        real = watch.Session.__init__

        def broken(s, root, sid):
            if sid == "S2":
                raise OSError("no")
            real(s, root, sid)
        self.w = watch.Watcher(self.root)
        with mock.patch.object(watch.Session, "__init__", broken):
            self.both_ask()
            self.edit("auth.py", "return 429", "return 423")
            self.tick()
        self.assertEqual((list(self.w.sessions), self.edited("S1")), (["S1"], {"auth.py": "Edit"}))


class AllTest(Two):
    def test_every_live_session_attached_first(self):
        with self.s2():
            self.ask("another thing")
            e = self.edit("util.py", "text.lower()", "text.upper()")
        self.tick()
        self.live = ["S2", "S1"]
        code, out = self.aic("turn", "--json", "--all")
        ts = json.loads(out)["turns"]
        self.assertEqual((code, [t["session_id"] for t in ts]), (0, ["S2"]))  # (S1 was asked nothing yet)
        self.ask("one thing")
        self.tick()
        ts = json.loads(self.aic("turn", "--json", "--all")[1])["turns"]
        self.assertEqual([(t["session_id"], t["title"], t["attached"], t["prompt"]) for t in ts],
                         [("S1", "S1", True, "one thing"), ("S2", "Second task", False, "another thing")])
        self.assertEqual((ts[0]["concepts"], ts[0]["uncovered"]), ([], []))
        self.assertEqual([(x["id"], x["edits"][0]["event"]) for x in ts[1]["uncovered"]], [("unit:util.py:slug", e)])
        for t in ts:
            one = json.loads(self.aic("turn", "--json", "--session", t["session_id"])[1])
            self.assertEqual({k: v for k, v in t.items() if k not in (
                "session_id", "title", "attached", "last", "ended")}, one)
        code, out = self.aic("turn", "--all")
        self.assertIn("Second task\nturn 1 (running)  another thing", out)
        self.assertEqual(self.aic("turn", "--session", "nope")[0], 1)
        for bad in (["turn", "1", "--all"], ["turn", "--all", "--session", "S1"]):
            with self.assertRaises(SystemExit):
                self.aic(*bad)

    def test_the_code_is_read_once(self):
        self.ask("one thing")
        self.edit("util.py", "text.lower()", "text.upper()")
        with self.s2():
            self.ask("another thing")
            self.edit("auth.py", "return 429", "return 423")
        self.tick()
        with mock.patch.object(review.concepts, "scan", side_effect=review.concepts.scan) as scan:
            self.assertEqual(len(review.turns(self.root)["turns"]), 2)
        self.assertEqual(scan.call_count, 1)

    def test_decisions_are_the_sessions_own(self):
        self.ask("one thing")
        self.tick()
        with self.s2():
            self.ask("another thing")
            self.edit("util.py", "text.lower()", "text.upper()")
        self.tick()
        self.assertEqual(self.aic("review", "accept", "--unit", "util.py:slug")[0], 1)  # (not in S1's turn)
        self.assertEqual(self.aic("review", "accept", "--session", "S2", "--unit", "util.py:slug")[0], 0)
        self.assertEqual([x["review"] for x in review.turn(self.root, sid="S2")["uncovered"]], ["accepted"])
        self.assertFalse(os.path.exists(os.path.join(self.sdir, "reviews.json")))
        code, out = self.aic("review", "back", "--session", "S2", "--unit", "util.py:slug", "--reason", "no", "--json")
        r = json.loads(out)["receipt"]
        self.assertEqual((code, r["sid"], r["back"]["sid"], r["back"]["units"]), (0, "S2", "S2", ["util.py:slug"]))


class PendingTest(Two):
    """Nothing undecided disappears because a session went on to its next turn."""

    def all(self):
        """{(session, turn, last): {concept or unit: scope}} in the order given."""
        self.tick()
        out = json.loads(self.aic("turn", "--json", "--all")[1])["turns"]
        self.ids = {(t["session_id"], t["turn"]): {
            x["id"]: x["edits"][-1]["event"] for x in t["concepts"] + t["uncovered"]} for t in out}
        return {(t["session_id"], t["turn"], t["last"]): {
            x.get("key") or x["unit"]: x["scope"] for x in t["concepts"] + t["uncovered"]} for t in out}

    def notified(self):
        """A task notification: the harness starts a turn of its own."""
        self.rec({"type": "user", "origin": {"kind": "task-notification"}, "message": {
            "role": "user", "content": "<summary>Agent \"look\" finished</summary>"}})

    def test_a_notification_starts_a_turn_that_edits_nothing(self):
        self.ask("hello")
        with self.s2():
            self.ask("fix slugs")
            self.edit("util.py", "text.lower()", "text.upper()")
            self.notified()
        self.assertEqual(self.all(), {("S1", 1, True): {}, ("S2", 2, True): {},
                                      ("S2", 1, False): {"util.py:slug": None}})
        with self.s2():
            self.notified()  # (nor after another one)
        self.assertEqual(list(self.all()), [("S1", 1, True), ("S2", 3, True), ("S2", 1, False)])
        self.assertIn("Second task (earlier, not decided yet)\nturn 1  fix slugs", self.aic("turn", "--all")[1])

    def test_a_queued_build_starts_the_next_turn(self):
        self.send(self.build(2, 2))
        self.edit("auth.py", "return 429", "return 423")                # in
        self.edit("notes.py", 'login("a", "b")', 'login("a", "c")')     # near
        self.edit("util.py", "text.lower()", "text.upper()")            # outside
        self.tick()
        self.assertEqual(self.aic("review", "accept", "--concept", "app/log_in")[0], 0)
        self.send(self.build(5, 5))
        self.edit("notes.py", "    return note\n\n\ndef rename", "    return dict(note)\n\n\ndef rename")
        self.assertEqual(self.all(), {("S1", 2, True): {"app/notes/share": "in"},
                                      ("S1", 1, False): {"app/notes/share": "near", "util.py:slug": "outside"}})

    def test_decisions_on_an_earlier_turn(self):
        self.ask("hello")
        with self.s2():
            self.ask("go")
            self.edit("util.py", "text.lower()", "text.upper()")
            self.edit("auth.py", "return 429", "return 423")
            self.edit("notes.py", '    note["title"] = title\n', "")
            self.notified()
        self.assertEqual(set(self.all()["S2", 1, False]), {"util.py:slug", "app/log_in", "app/notes"})
        at = ["--session", "S2", "--turn", "1"]
        seen = self.ids["S2", 1]
        self.assertEqual(self.aic("review", "accept", *at, "--unit", "util.py:slug",
                                  "--seen", seen["unit:util.py:slug"])[0], 0)
        self.assertEqual(set(self.all()["S2", 1, False]), {"app/log_in", "app/notes"})
        self.assertEqual(self.aic("review", "accept", "--session", "S2", "--concept", "app/log_in")[0], 1)  # (turn 2)
        code, out = self.aic("review", "back", *at, "--concept", "app/log_in", "--reason", "no", "--json",
                             "--seen", seen["concept:app:app/log_in"])
        r = json.loads(out)["receipt"]
        self.assertEqual((code, r["back"]["turn"], r["back"]["sid"]), (0, 1, "S2"))
        review.record_send(self.root, "S2", "[aic] x", r, paths.now())
        self.assertEqual(set(self.all()["S2", 1, False]), {"app/notes"})
        self.aic("review", "accept", *at, "--concept", "app/notes")
        self.assertEqual(list(self.all()), [("S1", 1, True), ("S2", 2, True)])
        self.aic("review", "accept", *at, "--concept", "app/notes", "--undo")
        self.assertEqual(self.all()["S2", 1, False], {"app/notes": None})

    def test_accept_all_in_scope_of_an_earlier_turn(self):
        self.send(self.build(2, 2))
        self.edit("auth.py", "return 429", "return 423")
        self.edit("auth.py", "return 0", "return 1234")
        self.edit("util.py", "text.lower()", "text.upper()")
        self.ask("next")
        self.edit("auth.py", "return 1234", "return 5678")
        self.assertEqual(self.all()["S1", 1, False], {"app/log_in": "in", "util.py:slug": "outside"})
        code, out = self.aic("review", "accept", "--in-scope", "--turn", "1", "--json", "--seen",
                             json.dumps(self.ids["S1", 1]))
        self.assertEqual(json.loads(out), {"accepted": ["app/log_in"], "skipped": ["util.py:slug"]})
        self.assertEqual(self.all()["S1", 1, False], {"util.py:slug": "outside"})

    def test_rewritten_or_undone_by_a_later_turn(self):
        self.ask("one")
        self.edit("auth.py", "return 429", "return 423")                 # rewritten below
        self.edit("auth.py", "return 0", "return 1")                     # undone below
        self.edit("notes.py", '    note["title"] = title\n', "")         # a deletion, undone below
        self.edit("notes.py", '    login("a", "b")\n', "")               # a deletion that stays
        self.edit("util.py", "    return text.lower()\n", "    text = text.strip()\n    return text.upper()\n")
        self.ask("two")
        self.edit("auth.py", "return 423", "return 418")
        self.edit("auth.py", "return 1", "return 0")
        self.edit("notes.py", "def rename(note, title):\n", 'def rename(note, title):\n    note["title"] = title\n')
        self.edit("util.py", "text.upper()", "text.title()")             # half of that one
        d = self.all()
        self.assertEqual(d["S1", 1, False], {"app/notes/share": None, "util.py:slug": None})
        self.assertEqual(set(d["S1", 2, True]), {"app/log_in", "app/log_in/count_failures", "app/notes",
                                                 "util.py:slug"})
        d = review.turn(self.root, 1)  # (the turn itself is what it was)
        self.assertEqual(len(d["concepts"] + d["uncovered"]), 5)
        r = review.back(self.root, "S1", 1, "no", unit="util.py:slug")["body"]
        self.assertIn("util.py:2-2, by you\n```diff\n-    return text.lower()\n+    text = text.strip()\n```", r)

    def test_rewritten_by_another_session_or_program(self):
        self.ask("one")
        self.edit("auth.py", "return 429", "return 423")
        self.edit("auth.py", "return 0", "return 1234")
        self.edit("util.py", "text.lower()", "text.upper()")
        self.edit("notes.py", '    note["title"] = title\n', '    note["title"] = title.strip()\n')
        self.ask("two")
        with self.s2():
            self.ask("three")
            self.edit("auth.py", "return 423", "return 418")
            self.edit("auth.py", "import os\n", "import os\nimport re\n")  # (moves the other one)
        self.tick()
        self.put("util.py", "def slug(text):\n    return text\n")  # aic saw nobody do this
        self.human("notes.py", "title.strip()", "str(title)")
        self.assertEqual(self.all()["S1", 1, False], {"app/log_in/count_failures": None})
        self.assertEqual(self.all()["S2", 1, True], {"app/log_in": None, "auth.py": None})

    def test_what_the_turn_itself_went_over_is_one_change(self):
        self.ask("one")
        self.edit("auth.py", "return 0", "return 1111")
        self.edit("auth.py", "return 1111", "return 2222")
        self.ask("two")
        self.assertEqual(set(self.all()["S1", 1, False]), {"app/log_in/count_failures"})
        r = review.back(self.root, "S1", 1, "no", concept="count_failures", doc="app")["body"]
        self.assertIn("-    return 0\n", r)
        self.assertIn("+    return 2222\n", r)

    def test_a_deleted_file_function_and_a_rename(self):
        self.ask("one")
        os.unlink(self.path("util.py"))
        self.result(self.call("Bash", {"command": "rm util.py"}))
        self.edit("auth.py", "\n\ndef failures(user):\n    return 0\n", "")
        self.edit("notes.py", "def rename(note, title):", "def retitle(note, title):")
        self.ask("two")
        self.assertEqual(set(self.all()["S1", 1, False]), {
            "util.py:slug", "app/log_in/count_failures", "app/notes", "notes.py:retitle"})
        with self.s2():
            self.ask("put them back")
            self.edit("notes.py", "def retitle(note, title):", "def rename(note, title):")
            self.edit("auth.py", "    return 200\n", "    return 200\n\n\ndef failures(user):\n    return 0\n")
            self.bash("auth.py", "return 429", "return 423")
        self.assertEqual(set(self.all()["S1", 1, False]), {"util.py:slug"})

    def adds(self, names):
        for name in names:
            self.ask("add " + name)
            self.put(name + ".py", "def %s():\n    pass\n" % name)
            self.result(self.call("Write", {"file_path": self.path(name + ".py")}), {
                "type": "create", "content": "def %s():\n    pass\n" % name})

    def test_the_ten_newest_and_how_many_more(self):
        self.adds(["m%d" % n for n in range(13)])
        self.ask("done")
        self.assertEqual([n for _, n, _ in self.all()], [14] + list(range(13, 3, -1)))
        note = "3 more earlier turns have undecided changes: only the 10 newest are listed"
        self.assertIn(note, review.turns(self.root)["turns"][0]["notes"])
        for n in (13, 12, 11):  # (a decided turn takes no place)
            self.aic("review", "accept", "--turn", str(n), "--unit", "m%d.py:m%d" % (n - 1, n - 1))
        self.assertEqual([n for _, n, _ in self.all()], [14] + list(range(10, 0, -1)))
        self.assertFalse(any("more earlier" in x for t in review.turns(self.root)["turns"] for x in t["notes"]))

    def end(self, sid, ago=0.0):
        p = os.path.join(paths.aic_dir(self.root), "workers", sid + ".json")
        paths.write_json(p, dict(paths.read_json(p), state="ended", pane=None, updated=time.time() - ago))
        self.live = [x for x in self.live if x != sid]

    def test_a_session_that_ended(self):
        self.ask("hello")
        with self.s2():
            self.ask("one")
            self.edit("util.py", "text.lower()", "text.upper()")
            self.ask("two")
            self.edit("auth.py", "return 429", "return 423")
            self.edit("auth.py", "return 0", "return 1")
        self.tick()
        self.end("S2")
        self.edit("auth.py", "return 1", "return 2")  # (rewritten since: nothing to decide in it)
        self.assertEqual(self.all(), {("S1", 1, True): {"app/log_in/count_failures": None},
                                      ("S2", 2, True): {"app/log_in": None}, ("S2", 1, False): {"util.py:slug": None}})
        ts = review.turns(self.root)["turns"]
        self.assertEqual([(t["ended"], t["running"], t["attached"]) for t in ts],
                         [(False, True, True), (True, False, False), (True, False, False)])
        self.assertIn("Second task (ended, not decided yet)\n", self.aic("turn", "--all")[1])
        self.aic("review", "accept", "--session", "S2", "--turn", "2", "--concept", "app/log_in", "--seen",
                 self.ids["S2", 2]["concept:app:app/log_in"])
        self.assertEqual(list(self.all()), [("S1", 1, True), ("S2", 1, False)])
        self.end("S2", ago=8 * 86400)
        self.assertEqual(list(self.all()), [("S1", 1, True)])

    def test_clear_keeps_what_is_not_decided(self):  # (the same process goes on as another session)
        self.ask("one")
        self.edit("auth.py", "return 429", "return 423")
        self.tick()
        os.unlink(os.path.join(paths.aic_dir(self.root), "current"))
        self.end("S1")
        ts = [t for t in review.turns(self.root)["turns"] if t["session_id"] == "S1"]
        self.assertEqual([(t["turn"], t["last"], t["ended"], [x["key"] for x in t["concepts"]]) for t in ts],
                         [(1, True, True, ["app/log_in"])])

    def test_the_three_newest_that_ended(self):
        self.ask("hello")
        self.tick()
        for n in range(3, 8):
            sid = "S%d" % n
            d = paths.session_dir(self.root, sid)
            paths.write_json(os.path.join(paths.aic_dir(self.root), "workers", sid + ".json"), {
                "session_id": sid, "state": "ended", "updated": time.time() - n})
            self.put("e%d.py" % n, "def e():\n    pass\n")
            e = {"ts": time.time(), "done": time.time(), "turn": 1}
            paths.append_jsonl(os.path.join(d, "trace.jsonl"), dict(e, id="p" + sid, kind="prompt", text="x"))
            if n != 4:  # (it changed nothing)
                paths.append_jsonl(os.path.join(d, "trace.jsonl"), dict(
                    e, id="t" + sid, kind="tool", tool="Write", file="e%d.py" % n, **{
                    "hunks": [{"start": 1, "count": 2, "lines": ["+def e():", "+    pass"]}]}))
        self.assertEqual([k[0] for k in self.all()], ["S1", "S3", "S5", "S6"])

    def send_queued(self, r):
        """Sent while the worker is busy: read in the turn that runs."""
        def typed(*a, **k):
            self.rec({"type": "attachment", "attachment": {"type": "queued_command",
                                                           "prompt": r["header"] + "\n\n" + r["body"]}})
            return "%9"
        self.send(r, typed)

    def test_a_put_back_that_was_not_done(self):
        self.ask("one")
        self.edit("util.py", "text.lower()", "text.upper()")
        self.edit("auth.py", "return 429", "return 423")
        self.tick()

        def state(name):
            self.tick()
            x = [x for t in review.turns(self.root)["turns"] for x in t["concepts"] + t["uncovered"]
                 if name in (x.get("key"), x.get("unit"))]
            return [(v["review"], v.get("declined")) for v in x]
        self.send(review.back(self.root, "S1", 1, "no", unit="util.py:slug"))
        r = review.back(self.root, "S1", 1, "no", concept="app/log_in", doc="app")
        self.send_queued(r)
        self.assertEqual((state("util.py:slug"), state("app/log_in")), ([], []))  # its turn goes on: sent back
        self.edit("util.py", "text.upper()", "text.lower()")
        self.ask("next")  # it is over, and only one of them was put back
        self.assertEqual(state("app/log_in"), [("pending", True)])
        self.assertIn("put back declined", self.aic("turn", "--all")[1])
        self.assertEqual([x["unit"] for t in review.turns(self.root)["turns"] if t["turn"] == 1
                          for x in t["uncovered"]], [])
        self.send(review.back(self.root, "S1", 1, "really", concept="app/log_in", doc="app"))  # again
        self.assertEqual(state("app/log_in"), [])
        self.ask("and on")
        self.assertEqual(state("app/log_in"), [("pending", True)])
        self.aic("review", "accept", "--turn", "1", "--concept", "app/log_in")
        self.assertEqual(state("app/log_in"), [])

    def test_a_put_back_in_the_same_turn(self):
        self.ask("one")
        self.edit("auth.py", "return 429", "return 423")
        self.edit("util.py", "text.lower()", "text.upper()")
        self.tick()
        for unit in ({"concept": "app/log_in", "doc": "app"}, {"unit": "util.py:slug"}):
            self.send_queued(review.back(self.root, "S1", 1, "no", **unit))
        x = self.by_key(self.turn())
        self.assertEqual([(v["review"], v.get("declined")) for v in x.values()], [("sent-back", None)] * 2)
        self.edit("util.py", "text.upper()", "text.lower()")
        p = os.path.join(paths.aic_dir(self.root), "workers", "S1.json")
        paths.write_json(p, dict(paths.read_json(p), state="idle"))  # the turn is over
        x = self.by_key(self.turn())
        self.assertEqual((x["app/log_in"]["review"], x["app/log_in"].get("declined")), ("pending", True))
        self.assertNotIn("declined", x["util.py:slug"])
        # accepting all in scope leaves it out, on screen or not: it was asked to be undone
        self.assertEqual([v["scope"] for v in x.values()], ["in", "in"])
        seen = json.dumps({v["id"]: v["edits"][-1]["event"] for v in x.values()})
        bulk = ["review", "accept", "--in-scope", "--json"]
        self.assertEqual(json.loads(self.aic(*bulk, "--seen", seen)[1]),
                         {"accepted": ["util.py:slug"], "skipped": ["app/log_in"]})
        self.assertEqual(json.loads(self.aic(*bulk)[1]), {"accepted": [], "skipped": ["app/log_in"]})
        self.assertEqual(self.by_key(self.turn())["app/log_in"]["review"], "pending")
        self.assertEqual(self.aic("review", "accept", "--concept", "app/log_in")[0], 0)  # (by itself: a decision)
        self.assertEqual(self.by_key(self.turn())["app/log_in"]["review"], "accepted")


class MovedTest(Two):
    """Claude Code goes on with S1 in the background: a new id, a new transcript that starts as a copy of the old one,
    whose last line then says `continued-in`. To aic it stays S1."""

    def copy(self, to, sub="link"):
        """The new transcript, and the subagents' (links to the old ones, or copies)."""
        old, new = self.tpath, os.path.join(self.root, ".claude", to + ".jsonl")
        for r in paths.read_jsonl(old):
            if r.get("type") != "continued-in":
                paths.append_jsonl(new, dict(r, sessionId=to))
        d = os.path.join(old[:-6], "subagents")
        for name in os.listdir(d) if os.path.isdir(d) else ():
            p = os.path.join(new[:-6], "subagents", name)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if sub == "link":
                os.symlink(os.path.realpath(os.path.join(d, name)), p)
            else:
                paths.write_text(p, paths.read_text(os.path.join(d, name)))
        paths.write_json(os.path.join(paths.aic_dir(self.root), "workers", to + ".json"), {
            "session_id": to, "transcript_path": new, "state": "busy", "pane": None, "updated": time.time()})
        return new

    def move(self, to="S9", sub="link", was="S1"):
        new = self.copy(to, sub)
        self.rec({"type": "continued-in", "sessionId": was, "continuedInSessionId": to})
        self.tpath = new

    def once(self, sid="S1"):
        """The trace of a session, each event of which is there once and numbered."""
        tr = self.trace(sid)
        self.assertEqual(len({e["id"] for e in tr}), len(tr), [e["id"] for e in tr])
        self.assertEqual([e["seq"] for e in tr], list(range(1, len(tr) + 1)))
        return tr

    def listed(self):
        return [(t["session_id"], t["turn"], t["attached"], sorted(x.get("key") or x["unit"] for x in
                                                                  t["concepts"] + t["uncovered"]))
                for t in json.loads(self.aic("turn", "--json", "--all")[1])["turns"] if t["session_id"] != "S2"]

    def first_turn(self):
        self.send(self.build(2, 2))
        self.edit("auth.py", "return 429", "return 423")
        self.edit("util.py", "text.lower()", "text.upper()")
        self.tick()
        self.assertEqual(self.aic("review", "accept", "--concept", "app/log_in")[0], 0)

    def test_turns_scopes_and_decisions_go_on(self):
        self.first_turn()
        self.move()
        self.tick()
        self.assertEqual(self.listed(), [("S1", 1, True, ["app/log_in", "util.py:slug"])])
        self.send(self.build(5, 5))
        self.edit("notes.py", 'login("a", "b")', 'login("a", "c")')
        self.bash("auth.py", "return 0", "return 1")
        self.tick()
        self.assertEqual(self.listed(), [("S1", 2, True, ["app/log_in/count_failures", "app/notes/share"]),
                                         ("S1", 1, True, ["util.py:slug"])])
        d = self.by_key(review.turn(self.root))
        self.assertEqual((d["app/notes/share"]["scope"], review.turn(self.root)["scope"]["keys"]),
                         ("in", ["app/notes/share"]))
        self.assertEqual([e["kind"] for e in self.once() if e["kind"] == "prompt"], ["prompt"] * 2)
        self.assertEqual(list(self.w.sessions), ["S1", "S2"])
        self.assertFalse(os.path.exists(paths.session_dir(self.root, "S9")))
        # by its new id it is the same one
        self.assertEqual(review.turn(self.root, sid="S9"), review.turn(self.root))
        review.accept(self.root, "S9", 1, unit="util.py:slug")
        self.assertEqual([x[1] for x in self.listed()], [2])
        self.assertEqual(self.edited("S2"), {})

    def test_in_the_middle_of_a_bash_call(self):
        self.ask("one")
        x = self.call("Bash", {"command": "sed"})
        self.change("auth.py", "return 429", "return 423")
        self.tick()
        self.move()
        self.tick()
        self.change("util.py", "text.lower()", "text.upper()")
        self.result(x)  # (in the new transcript only)
        self.edit("notes.py", 'login("a", "b")', 'login("a", "c")')
        self.tick()
        self.assertEqual({e["file"]: (e["turn"], e.get("via")) for e in self.once() if e.get("hunks")}, {
            "auth.py": (1, "Bash"), "util.py": (1, "Bash"), "notes.py": (1, None)})
        self.assertEqual(self.listed(), [("S1", 1, True, ["app/log_in", "app/notes/share", "util.py:slug"])])

    def test_a_late_line_in_the_old_one(self):
        self.ask("one")
        old, x = self.tpath, self.call("Bash", {"command": "sed"})
        self.move()
        new, self.tpath = self.tpath, old
        self.result(x)  # the old process still wrote it, and the new one has it too
        paths.append_jsonl(new, paths.read_jsonl(old)[-1])
        self.tpath = new
        self.tick()
        self.assertEqual([e["kind"] for e in self.once()], ["prompt", "tool"])

    def start_after(self, state):
        self.first_turn()
        self.w = None
        if not state:
            for name in ("trace.jsonl", "watch.json", "agents.json"):
                p = os.path.join(self.sdir, name)
                os.path.exists(p) and os.unlink(p)
        self.move()
        self.ask("two")
        self.edit("notes.py", 'login("a", "b")', 'login("a", "c")')
        self.w = watch.Watcher(self.root)
        self.tick()
        self.tick()
        self.once()
        self.assertEqual(self.listed(), [("S1", 2, True, ["app/notes/share"]), ("S1", 1, True, ["util.py:slug"])])

    def test_the_watcher_starts_after_the_move(self):
        self.start_after(True)

    def test_the_watcher_starts_after_the_move_and_knows_nothing(self):
        self.start_after(False)

    def test_twice(self):
        self.first_turn()
        self.move()
        self.ask("two")
        self.edit("notes.py", 'login("a", "b")', 'login("a", "c")')
        self.move("S10", was="S9")
        self.ask("three")
        self.edit("auth.py", "return 0", "return 1")
        self.tick()
        want = [("S1", 3, True, ["app/log_in/count_failures"]), ("S1", 2, True, ["app/notes/share"]),
                ("S1", 1, True, ["util.py:slug"])]
        self.assertEqual(self.listed(), want)
        seq = len(self.once())
        self.w = watch.Watcher(self.root)  # (a restart reads nothing again)
        self.tick()
        self.assertEqual((len(self.once()), self.listed()), (seq, want))

    def subagent(self, sub):
        self.ask("one")
        a = self.spawn("aa", "Fix slugs")
        self.edit("util.py", "text.lower()", "text.upper()", "aa")
        y = self.call("Bash", {"command": "sed"}, "aa")
        self.tick()
        self.move(sub=sub)
        self.tick()
        self.change("auth.py", "return 429", "return 423")
        self.result(y, {}, "aa")  # (it runs on)
        self.spawn("bb", "Count")
        self.edit("auth.py", "return 0", "return 1", "bb")
        self.result(a)
        self.tick()
        self.tick()
        tr = self.trace("S1", "aa")
        self.assertEqual([(e["seq"], e["kind"], e.get("file")) for e in tr], [
            (1, "prompt", None), (2, "tool", "util.py"), (3, "tool", None), (4, "tool", "auth.py")])
        x = self.by_key(review.turn(self.root))
        self.assertEqual({k: v["by"] for k, v in x.items()}, {
            "util.py:slug": ["executor: Fix slugs"], "app/log_in": ["executor: Fix slugs"],
            "app/log_in/count_failures": ["executor: Count"]})
        self.once()

    def test_a_subagent_that_runs_across_it(self):
        self.subagent("link")

    def test_a_subagent_that_runs_across_it_in_a_copy(self):
        self.subagent("copy")

    @contextlib.contextmanager
    def unaware(self):
        """An aic that knows nothing of such moves: S1 and S9 are two sessions."""
        with mock.patch.object(paths, "canonical", lambda root, sid, *a, **k: sid), \
                mock.patch.object(watch.Session, "_follow", lambda *a: None), \
                mock.patch.object(paths, "workers", lambda root: [paths.read_json(os.path.join(
                    paths.aic_dir(self.root), "workers", s + ".json")) for s in self.live]):
            yield

    def test_a_directory_the_new_id_already_has(self):  # (as in the live project)
        self.first_turn()
        nine = paths.session_dir(self.root, "S9")
        with self.unaware():
            self.move()
            self.live = ["S1", "S9", "S2"]
            self.w = watch.Watcher(self.root)
            self.tick()  # reads turn 1 again, as S9's
            self.ask("two")
            self.bash("auth.py", "return 0", "return 1")
            self.tick()
            self.spawn("aa", "Share")
            time.sleep(0.06)
            self.bash("notes.py", 'login("a", "b")', 'login("a", "c")', "aa")
            self.tick()
            sdir, self.sdir = self.sdir, nine
            self.human("auth.py", "import os\n", "import os\nimport re\n")
            self.tick()
            paths.write_json(os.path.join(nine, "state.json"), {"submit_seq": self.w.sessions["S9"].seq})
            self.human("auth.py", "import re\n", "import re\nimport sys\n")
            self.sdir = sdir
            self.tick()
            self.assertEqual([(t["session_id"], t["turn"]) for t in review.turns(self.root)["turns"]],
                             [("S1", 1), ("S9", 2), ("S9", 1)])  # what was wrong
            review.accept(self.root, "S9", 1, unit="util.py:slug")
            review.accept(self.root, "S9", 2, concept="app/log_in/count_failures", doc="app")
            review.record_send(self.root, "S9", "two", {"scope": self.build(5, 5)["receipt"]["scope"]}, 1.0)
            paths.write_text(os.path.join(nine, "chat.md"), "asked there\n")
        self.live = ["S1", "S2"]
        self.w = watch.Watcher(self.root)
        for _ in range(3):
            self.tick()
        tr = self.once()
        self.assertEqual([(e["file"], e["turn"], e["kind"]) for e in tr if e.get("via") or e["kind"] == "human"], [
            ("auth.py", 2, "tool"), ("auth.py", 2, "human"), ("auth.py", 2, "human")])
        self.assertEqual([e["file"] for e in self.trace("S1", "aa") if e.get("via")], ["notes.py"])
        # every decision, of both; the turns once
        self.assertEqual({n: {k: r["state"] for k, r in t.items()} for n, t in paths.read_json(
            os.path.join(self.sdir, "reviews.json")).items()}, {
            "1": {"concept:app:app/log_in": "accepted", "unit:util.py:slug": "accepted"},
            "2": {"concept:app:app/log_in/count_failures": "accepted"}})
        self.assertEqual(self.listed(), [("S1", 2, True, ["app/log_in/count_failures", "app/notes/share"])])
        self.assertEqual({k: v["review"] for k, v in self.by_key(review.turn(self.root)).items()},
                         {"app/log_in/count_failures": "accepted", "app/notes/share": "pending"})
        self.assertEqual(len(paths.read_json(os.path.join(self.sdir, "scopes.json"))), 2)
        self.assertEqual(worker._human_edits_since(self.sdir, paths.read_json(os.path.join(
            self.sdir, "state.json"))["submit_seq"]), ["auth.py:3-3"])  # (the one it was not told of)
        self.assertEqual(paths.read_text(os.path.join(self.sdir, "chat.md")), "asked there\n")
        self.assertFalse(os.path.exists(nine))
        self.assertTrue(os.path.exists(os.path.join(self.sdir, "moved", "S9", "trace.jsonl")))
        self.assertFalse(any("not watching" in n for n in review.turn(self.root)["notes"]))

    def test_a_directory_that_can_not_be_taken_over_stays(self):
        self.first_turn()
        nine = paths.session_dir(self.root, "S9")
        self.move()
        paths.write_text(os.path.join(nine, "trace.jsonl"), '{"id": "x", "kind": "human"}\n')  # (no ts, no turn)
        paths.write_text(os.path.join(nine, "reviews.json"), '{"1": {"unit:x": {"state": "accepted", "at": 1}}}')
        with mock.patch.object(review, "take_over", side_effect=OSError("disk")):
            self.tick()
        self.assertTrue(os.path.exists(os.path.join(nine, "reviews.json")))
        self.ask("two")
        self.tick()
        self.assertEqual([e["text"] for e in self.once() if e["kind"] == "prompt"][-1], "two")
        self.w = watch.Watcher(self.root)
        self.tick()
        self.assertFalse(os.path.exists(nine))
        self.assertIn("unit:x", paths.read_json(os.path.join(self.sdir, "reviews.json"))["1"])

    def test_the_new_one_is_seen_before_the_line_that_says_so(self):
        self.first_turn()
        old = self.tpath
        self.tpath = self.copy("S9")
        self.live = ["S1", "S2", "S9"]
        self.ask("two")
        self.tick()
        self.assertEqual(sorted(self.w.sessions), ["S1", "S2", "S9"])
        self.bash("notes.py", 'login("a", "b")', 'login("a", "c")')
        self.tick()
        self.tpath, new = old, self.tpath
        self.rec({"type": "continued-in", "sessionId": "S1", "continuedInSessionId": "S9"})
        self.tpath = new
        self.tick()
        self.tick()
        self.assertEqual(sorted(self.w.sessions), ["S1", "S2"])
        self.edit("auth.py", "return 0", "return 1")
        self.assertEqual([(e["file"], e["turn"]) for e in self.trace("S9") if e.get("hunks")], [])
        self.tick()
        self.once()
        self.assertEqual(self.listed(), [("S1", 2, True, ["app/log_in/count_failures", "app/notes/share"]),
                                         ("S1", 1, True, ["util.py:slug"])])


class PidTest(Two):
    def test_a_stale_watch_pid(self):
        p = os.path.join(paths.aic_dir(self.root), "watch.pid")
        watch.write_pid(self.root)
        self.assertEqual(paths.read_text(p).split("\n")[0], str(os.getpid()))
        self.assertEqual(paths.watching(self.root), os.getpid())
        other = subprocess.Popen(["sleep", "60"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        started = paths.started(other.pid)
        for text, on in (("%d\n%s\n" % (other.pid, started), other.pid), ("%d\n1\n" % other.pid, None),
                         ("%d" % other.pid, None), ("", None), ("x\ny", None)):
            paths.write_text(p, text)
            self.assertEqual(paths.watching(self.root), on, text)
        paths.write_text(p, "%d\n1\n" % other.pid)  # (another program's by now)
        self.assertFalse(worker.status(self.root)["watching"])
        w = subprocess.Popen([sys.executable, watch.AIC_BIN, "watch", "--no-auto-compile"], cwd=self.root,
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        self.addCleanup(w.stderr.close)
        self.addCleanup(w.wait)
        self.addCleanup(w.kill)
        for _ in range(100):
            if paths.watching(self.root) == w.pid:
                break
            time.sleep(0.05)
        self.assertEqual(paths.watching(self.root), w.pid)
        r = subprocess.run([sys.executable, watch.AIC_BIN, "watch"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual((r.returncode, "already running (pid %d)" % w.pid in r.stderr), (1, True))
        w.terminate()
        w.wait(20)
        self.assertFalse(os.path.exists(p))


if __name__ == "__main__":
    unittest.main()
