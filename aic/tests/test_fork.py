"""`aic ask --fork`: a read-only copy of the worker answers about a change (compiler.ask_fork), with a fake
`claude` that keeps session files as the real one does."""
import json
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from test_review import Project  # noqa: E402

from aic import compiler, history, hook, paths, usage, worker  # noqa: E402

# logs the call; --resume needs that session's file, a new session writes its own (beside the worker's, and where
# aic looks for a project's sessions)
CLAUDE = r'''#!%s
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
a, root = sys.argv[1:], os.getcwd()
def val(k):
    return a[a.index(k) + 1] if k in a else None
with open(os.path.join(here, "log"), "a") as f:
    f.write(json.dumps({"argv": a, "cwd": root, "role": os.environ.get("AIC_ROLE"), "prompt": sys.stdin.read(),
                        "compilers": json.load(open(os.path.join(root, ".aic", "compilers.json")))}) + "\n")
if os.path.exists(os.path.join(here, "fail")):
    sys.exit("API down")
time.sleep(0.2)
late = os.path.join(here, "late")  # (fails once its session file is there)
while os.path.exists(os.path.join(here, "slow")) and open(os.path.join(here, "slow")).read() == val("--resume"):
    time.sleep(0.02)
dirs = [os.path.join(root, ".claude"), os.path.join(os.environ["HOME"], ".claude", "projects", "".join(
    c if c.isalnum() else "-" for c in root))]
src = os.path.join(dirs[0], {"S1": "T"}.get(val("--resume"), val("--resume")) + ".jsonl")
if not os.path.exists(src):
    sys.exit("No conversation found")
sid = val("--session-id") or val("--resume")
for d in dirs:
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, sid + ".jsonl"), "a") as f:
        f.write("{}\n")
if os.path.exists(late):
    how = open(late).read()
    if how == "hang":
        time.sleep(60)
    if how == "api":
        print(json.dumps({"type": "result", "is_error": True, "result": "overloaded"}))
    sys.exit("API down")
print(json.dumps({"type": "result", "result": "Because of the ticket.", "session_id": sid, "total_cost_usd": 0.01,
                  "usage": {"cache_read_input_tokens": 7, "cache_creation_input_tokens": 5}}))
''' % sys.executable


class ForkTest(Project):
    def setUp(self):
        super().setUp()
        self.bin, home = self.path("bin"), self.path("home")
        self.put("bin/claude", CLAUDE)
        os.chmod(self.path("bin/claude"), 0o755)
        p = mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + os.environ["PATH"], "HOME": home,
                                         "AIC_PROGRESS": "", "AIC_ROLE": ""})
        p.start()
        self.addCleanup(p.stop)
        self.ask("raise the limit")
        self.say("I raise it for the ticket.")
        self.edit("auth.py", "LIMIT = 5", "LIMIT = 6")
        self.edit("util.py", "text.lower()", "text.lower().strip()")
        self.tick()

    def say(self, text, model="claude-haiku-5-5"):
        self.rec({"type": "assistant", "cwd": self.root, "message": {
            "role": "assistant", "model": model, "content": [{"type": "text", "text": text}],
            "usage": {"input_tokens": 2, "cache_read_input_tokens": 30000, "cache_creation_input_tokens": 1000}}})

    def fork(self, *argv, code=0):
        got, out = self.aic("ask", "--fork", "--json", *argv)
        self.assertEqual(got, code, sys.stderr.getvalue())
        return json.loads(out) if out else None

    def limit(self, question="Why?", *argv):
        return self.fork("--turn", "1", "--concept", "app/log_in", "--doc", "app", *argv, "--", question)

    def log(self):
        return [json.loads(l) for l in paths.read_text(os.path.join(self.bin, "log")).splitlines()]

    def test_a_new_copy_then_a_follow_up(self):
        self.call("Bash", {"command": "sleep 100"})  # (the worker is in the middle of a tool call)
        before = paths.read_text(self.tpath)
        a, b = self.limit("Why 6?"), self.limit("Sure?")
        self.assertEqual(paths.read_text(self.tpath), before)
        sid = a["session_id"]
        self.assertEqual(a, {"new": True, "turn": 1, "session_id": sid, "model": "claude-haiku-5-5",
                             "context_tokens": 31002, "answer": "Because of the ticket."})
        self.assertEqual(b, dict(a, new=False))
        one, two = self.log()
        self.assertEqual(one["argv"][-5:], ["--resume", "S1", "--fork-session", "--session-id", sid])
        self.assertEqual(two["argv"][-2:], ["--resume", sid])
        self.assertNotIn("--fork-session", two["argv"])
        for c in (one, two):  # read-only, as every compiler call; its own settings, hooks and MCP servers: none
            text = " ".join(c["argv"])
            for want in ("-p --model claude-haiku-5-5", "--setting-sources  --permission-mode default --strict-mcp-config",
                         "--tools Read Grep Glob --allowedTools Read Grep Glob --disallowedTools Edit Write Bash"):
                self.assertIn(want, text)
            self.assertNotIn("--append-system-prompt", text)
            self.assertEqual((c["cwd"], c["role"]), (self.root, "compiler"))
            self.assertIn(sid, c["compilers"])  # (before claude makes its session file)
            for want in ("== THE CHANGE UNDER REVIEW (turn 1) ==", "app/log_in", "-LIMIT = 5\n+LIMIT = 6", "auth.py:3-3, by you"):
                self.assertIn(want, c["prompt"])
        self.assertIn("Why 6?", one["prompt"])
        self.assertNotIn("SINCE THIS COPY WAS MADE", one["prompt"])
        self.assertIn("SINCE THIS COPY WAS MADE", two["prompt"])  # (the worker may have gone on)
        self.assertIn(self.tpath, two["prompt"])

    def test_one_copy_for_every_change_until_the_next_turn(self):
        a = self.limit()
        b = self.fork("--unit", "util.py:slug", "--", "And this?")
        self.assertIn("text.lower().strip()", self.log()[1]["prompt"])
        self.edit("auth.py", "LIMIT = 6", "LIMIT = 7")  # (still the same turn)
        self.tick()
        c = self.fork("In general?")
        self.assertNotIn("CHANGE UNDER REVIEW", self.log()[2]["prompt"])
        self.assertEqual({x["session_id"] for x in (a, b, c)}, {a["session_id"]})
        self.assertEqual([x["new"] for x in (a, b, c)], [True, False, False])
        self.ask("next thing")
        self.say("ok", "claude-opus-5-6")
        self.say("API error", "<synthetic>")  # (no model's name)
        self.tick()
        d = self.limit()  # about turn 1, asked in turn 2
        self.assertEqual((d["new"], d["turn"], d["model"]), (True, 2, "claude-opus-5-6"))
        self.assertNotEqual(d["session_id"], a["session_id"])

    def second(self):
        """A second session of the project, S2, on another model, with one turn; S1 stays attached."""
        t = self.path(".claude/S2.jsonl")
        paths.write_text(t, "".join(json.dumps(dict(r, cwd=self.root, sessionId="S2")) + "\n" for r in (
            {"type": "user", "uuid": "u1", "message": {"role": "user", "content": "another task"}},
            {"type": "assistant", "message": {"role": "assistant", "model": "claude-opus-5-6", "content": [
                {"type": "text", "text": "done"}], "usage": {"input_tokens": 5}}})))
        paths.write_json(self.path(".aic/workers/S2.json"), {"session_id": "S2", "state": "busy", "transcript_path": t})
        self.assertEqual(paths.attached(self.root), "S1")
        return t

    def test_a_copy_of_another_session(self):
        t, sdir = self.second(), paths.session_dir(self.root, "S2")
        before = [paths.read_text(p) for p in (t, self.tpath)]
        want = {"new": True, "turn": 1, "session_id": None, "model": "claude-opus-5-6", "context_tokens": 5}
        self.assertEqual(self.fork("--session", "S2", "--dry-run", "Why?"), want)
        self.assertEqual((self.log(), compiler._state(sdir)), ([], {}))
        mine = self.limit()["session_id"]
        a = self.fork("--session", "S2", "Why?")
        b = self.fork("--session", "S2", "Sure?")
        self.assertEqual((a["new"], b["new"], a["session_id"]), (True, False, b["session_id"]))
        self.assertNotEqual(a["session_id"], mine)
        one, two = self.log()[1:]
        self.assertEqual(one["argv"][-5:], ["--resume", "S2", "--fork-session", "--session-id", a["session_id"]])
        self.assertEqual(two["argv"][-2:], ["--resume", a["session_id"]])
        self.assertIn("--tools Read Grep Glob --allowedTools Read Grep Glob --disallowedTools Edit Write Bash",
                      " ".join(one["argv"]))
        self.assertIn(a["session_id"], one["compilers"])
        self.assertIn(t, two["prompt"])  # (what came after the copy: in ITS transcript)
        self.assertEqual([paths.read_text(p) for p in (t, self.tpath)], before)
        self.assertEqual([compiler._state(d)["fork.1"] for d in (self.sdir, sdir)], [mine, a["session_id"]])
        self.assertIn("Sure?", paths.read_text(os.path.join(sdir, "chat.md")))
        self.assertNotIn("Sure?", paths.read_text(os.path.join(self.sdir, "chat.md")))
        self.next_turn()
        self.limit()  # (S1's new copy replaces S1's, not S2's)
        self.assertEqual((self.files(mine)[0], os.path.exists(self.path(".claude/%s.jsonl" % a["session_id"]))),
                         (False, True))

    def test_a_session_that_went_on_under_a_new_id(self):
        """The copy is of what it is now, and the worker's own."""
        with open(self.tpath, "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "continued-in", "sessionId": "S1", "continuedInSessionId": "N1"}) + "\n")
        paths.write_text(self.path(".claude/N1.jsonl"), json.dumps({"type": "derived-from", "sessions": [
            {"type": "claude_code_session", "id": "S1"}]}) + "\n" + paths.read_text(self.tpath))
        a = self.fork("--session", "N1", "Why?")
        self.assertEqual(self.log()[0]["argv"][-5:], ["--resume", "N1", "--fork-session", "--session-id", a["session_id"]])
        self.assertFalse(self.fork("--session", "S1", "Sure?")["new"])
        self.assertEqual(compiler._state(self.sdir)["fork.1"], a["session_id"])

    def test_only_a_session_of_the_project(self):
        copy = self.limit()["session_id"]
        for bad in ("nope", "../S1", "", copy):  # (a copy is not a worker)
            self.fork("--session", bad, "Why?", code=1)
            self.assertIn("no session %s in this project" % bad, sys.stderr.getvalue())
        self.assertEqual(len(self.log()), 1)

    def test_two_at_once_make_one_copy(self):
        ts = [threading.Thread(target=compiler.ask_fork, args=(self.root, "S1", "q%d" % i)) for i in range(2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(sum("--fork-session" in c["argv"] for c in self.log()), 1)
        self.assertEqual(len(self.log()), 2)

    def test_a_copy_whose_file_is_gone_is_made_again(self):
        a = self.limit()
        os.unlink(self.path(".claude/%s.jsonl" % a["session_id"]))
        self.assertTrue(self.limit("Why?", "--dry-run")["new"])
        b = self.limit()
        self.assertTrue(b["new"])
        self.assertNotEqual(a["session_id"], b["session_id"])

    def files(self, sid):
        """Which traces of copy `sid` are left: its transcript, its id, its place in state.json."""
        return (os.path.exists(self.path(".claude/%s.jsonl" % sid)), sid in paths.compiler_ids(self.root),
                sid in compiler._state(self.sdir).values())

    def next_turn(self):
        self.ask("next")
        self.say("ok")
        self.tick()

    def test_a_new_copy_replaces_the_old_one(self):
        a = self.limit()["session_id"]
        self.limit("Sure?")
        self.assertEqual(self.files(a), (True, True, True))  # (a follow-up replaces nothing)
        self.next_turn()
        self.limit("Why?", "--dry-run")
        self.assertEqual(self.files(a), (True, True, True))
        b = self.limit()["session_id"]
        self.assertEqual((self.files(a), self.files(b)), ((False, False, False), (True, True, True)))
        self.assertTrue(os.path.exists(self.tpath))
        self.assertFalse(self.limit()["new"])

    def test_only_recorded_copies_are_forgotten(self):
        me, other, foreign, registered = ("%08d-0000-0000-0000-000000000000" % i for i in range(4))
        for s in (me, other, foreign, registered):
            self.put(".claude/%s.jsonl" % s, "{}\n")
        paths.write_json(os.path.join(paths.aic_dir(self.root), "workers", registered + ".json"),
                         {"session_id": registered})
        for s in (me, other, registered):
            paths.add_compiler_id(self.root, s)
        # me: the worker itself; foreign: not an id aic made; other: aic's, but another kind of session
        compiler._set_state(self.sdir, **{"fork.1": me, "fork.2": foreign, "fork.3": registered, "ask": other,
                                          "compile": other, "fork.x": other, "fork.9": other})
        with mock.patch.object(paths, "session_dir", lambda *a: self.sdir):
            compiler._forget_copies(self.root, me, {"turn": 5, "path": self.tpath})
        for s in (me, other, foreign, registered):
            self.assertTrue(os.path.exists(self.path(".claude/%s.jsonl" % s)), s)
        self.assertEqual(paths.compiler_ids(self.root), {me, other, registered})

    def test_a_copy_in_use_is_kept_until_the_next_time(self):
        a = self.limit()["session_id"]
        self.next_turn()
        with paths.locked(os.path.join(self.sdir, "claude-fork.1")):  # (as run_claude holds it while it asks)
            b = self.limit()["session_id"]
            self.assertEqual(self.files(a), (True, True, True))
        self.next_turn()
        self.limit()
        self.assertEqual((self.files(a), self.files(b)), ((False, False, False),) * 2)

    def test_a_slow_ask_keeps_the_copy_it_uses(self):
        """For real: another ask is inside claude, on the old copy, while a new copy is made."""
        a = self.limit()["session_id"]
        self.put("bin/slow", a)
        got = []
        t = threading.Thread(target=lambda: got.append(compiler.ask_fork(self.root, "S1", "slow")))
        t.start()
        end = time.time() + 10
        while len(self.log()) < 2 and time.time() < end:
            time.sleep(0.02)
        self.next_turn()
        self.assertTrue(self.limit()["new"])
        self.assertEqual(self.files(a), (True, True, True))
        os.unlink(self.path("bin/slow"))
        t.join()
        self.assertEqual((got[0]["session_id"], got[0]["answer"]), (a, "Because of the ticket."))

    def test_a_failed_cleanup_never_costs_the_answer(self):
        a = self.limit()["session_id"]
        self.next_turn()
        with mock.patch.object(paths, "forget_compiler", side_effect=OSError("read-only")):
            self.assertEqual(self.limit()["answer"], "Because of the ticket.")
        self.assertEqual(self.files(a), (True, True, True))
        self.next_turn()
        real = os.unlink

        def unlink(p, *k, **kw):
            if str(p).endswith(a + ".jsonl"):
                raise PermissionError(p)
            return real(p, *k, **kw)
        with mock.patch.object(os, "unlink", unlink):
            self.assertEqual(self.limit()["answer"], "Because of the ticket.")
        self.assertEqual(self.files(a), (True, True, True))  # (its id stays: without it, it would look like a worker)

    def test_a_failed_new_copy_leaves_the_old_one(self):
        a = self.limit()["session_id"]
        self.next_turn()
        self.put("bin/fail", "")
        self.fork("Why?", code=1)
        self.assertEqual(self.files(a), (True, True, True))
        self.assertEqual(compiler._state(self.sdir), {"fork.1": a})

    def test_a_copy_whose_first_call_fails_is_deleted(self):
        before = sorted(os.listdir(self.path(".claude")))
        for how in ("exit", "api"):
            self.put("bin/late", how)
            self.fork("Why?", code=1)
            self.assertEqual((sorted(os.listdir(self.path(".claude"))), paths.compiler_ids(self.root)), (before, set()))
        self.put("bin/late", "hang")
        real = compiler.run_claude
        with mock.patch.object(compiler, "run_claude", lambda *a, **k: real(*a, timeout=1.5, **k)):
            self.fork("Why?", code=1)
        self.assertIn("timed out", sys.stderr.getvalue())
        self.assertEqual((sorted(os.listdir(self.path(".claude"))), paths.compiler_ids(self.root)), (before, set()))
        with mock.patch.object(compiler, "_result", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.fork("Why?")
        self.assertEqual(paths.compiler_ids(self.root), set())
        self.assertEqual(len(self.log()), 3)

    def test_a_failed_follow_up_keeps_the_copy(self):
        a = self.limit()["session_id"]
        self.put("bin/late", "api")
        self.fork("Why?", code=1)
        self.assertEqual(self.files(a), (True, True, True))
        os.unlink(self.path("bin/late"))
        self.assertEqual(self.limit()["session_id"], a)

    def test_dry_run_asks_and_writes_nothing(self):
        state = os.path.join(self.sdir, "state.json")
        want = {"new": True, "turn": 1, "session_id": None, "model": "claude-haiku-5-5", "context_tokens": 31002}
        self.assertEqual(self.limit("Why?", "--dry-run"), want)
        self.assertEqual((self.log(), os.path.exists(state), os.path.exists(os.path.join(self.sdir, "chat.md"))),
                         ([], False, False))
        self.assertIn("31002 tokens", self.aic("ask", "--fork", "--dry-run", "Why?")[1])
        self.assertIn("== QUESTION FROM THE HUMAN ==\nWhy?", self.aic("ask", "--fork", "--print", "Why?")[1])
        sid = self.limit()["session_id"]
        self.assertEqual(self.limit("Why?", "--dry-run"), dict(want, new=False, session_id=sid))
        self.assertEqual(len(self.log()), 1)

    def test_a_copy_is_never_a_worker(self):
        sid = self.limit()["session_id"]
        self.assertTrue(os.path.exists(os.path.join(paths.claude_project_dir(self.root), sid + ".jsonl")))
        self.assertEqual([s["session_id"] for s in worker.sessions(self.root)], ["S1"])
        with mock.patch.dict(os.environ, {"AIC_ROLE": "compiler"}):  # (its hooks, were they on)
            hook.handle({"hook_event_name": "SessionStart", "session_id": sid, "cwd": self.root})
        self.assertIsNone(paths.worker(self.root, sid))
        os.unlink(os.path.join(paths.aic_dir(self.root), "current"))
        os.unlink(os.path.join(paths.aic_dir(self.root), "workers", "S1.json"))
        self.assertIsNone(paths.attached(self.root))

    def test_a_subagents_edit_names_its_transcript(self):
        r = self.build(2, 2)
        self.send(r)
        self.say("on it")
        a = self.spawn("aa", "Tidy slugs")
        self.edit("util.py", ".strip()", '.strip("-")', "aa")
        self.result(a)
        self.tick()
        self.fork("--unit", "util.py:slug", "--", "Why?")
        c = self.log()[0]
        side = self.path(".claude/T/subagents")
        self.assertIn("aic judges it outside what was asked for.", c["prompt"])
        self.assertIn("- executor: Tidy slugs: %s/agent-aa.jsonl" % side, c["prompt"])
        self.assertEqual(c["argv"][c["argv"].index("--add-dir") + 1], side)

    def test_an_undone_change_can_still_be_asked_about(self):
        from aic import docs, review
        with mock.patch.object(review, "change_text", side_effect=docs.DocError("nothing is left of that change")):
            self.assertEqual(self.limit("Why was it undone?")["answer"], "Because of the ticket.")
        self.assertIn("Edits to app/log_in. Nothing of them is left in the code", self.log()[0]["prompt"])

    def test_answer_chat_and_usage(self):
        code, out = self.aic("ask", "--fork", "--concept", "app/log_in", "Why", "6?")
        self.assertEqual((code, out), (0, "Because of the ticket.\n"))
        self.assertEqual(paths.read_text(os.path.join(self.sdir, "chat.md")),
                         "## You (to a copy of the worker) — turn 1, app/log_in\nWhy 6?\n\n"
                         "## Compiler\nBecause of the ticket.\n\n")
        self.assertEqual([q["text"] for q in history.questions(self.root)], ["Why 6?"])
        c = usage.calls(self.root, "S1")[-1]
        self.assertEqual((c["key"], c["task"], c["doc"], c["note"], c["cache_read"], c["cache_write"]),
                         ("fork", "ask", "app", "fork turn 1, app/log_in", 7, 5))

    def test_errors(self):
        self.fork("--concept", "app/export", "--", "Why?", code=1)
        self.assertIn("did not touch", sys.stderr.getvalue())
        self.put("bin/fail", "")
        self.fork("Why?", code=1)
        self.assertIn("API down", sys.stderr.getvalue())
        self.assertFalse(os.path.exists(os.path.join(self.sdir, "chat.md")))
        os.unlink(self.path("bin/fail"))
        self.assertTrue(self.fork("Why?")["new"])  # (the failed one is not resumed)
        paths.write_text(self.tpath, "")
        self.fork("Why?", code=1)
        self.assertIn("has not answered anything yet", sys.stderr.getvalue())
        for bad in (["--session", "S1", "q"], ["--turn", "1", "q"],
                    ["--json", "q"], ["--dry-run", "q"], ["--fork", "--turn", "1", "q"],
                    ["--fork", "--whatif", "q"], ["--fork", "--unit", "u", "--concept", "c", "q"]):
            with self.assertRaises(SystemExit) as e:
                self.aic("ask", *bad)
            self.assertEqual(e.exception.code, 2, bad)


if __name__ == "__main__":
    unittest.main()
