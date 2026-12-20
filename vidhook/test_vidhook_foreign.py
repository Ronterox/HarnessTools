"""Tests for vidhook-foreign: python3 -m unittest (from vidhook/)."""
import importlib.machinery
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPT = os.path.join(HERE, "vidhook-foreign")
_loader = importlib.machinery.SourceFileLoader("vidhook_foreign", SCRIPT)
_spec = importlib.util.spec_from_loader("vidhook_foreign", _loader)
vf = importlib.util.module_from_spec(_spec)
_loader.exec_module(vf)


# ---- a codex rollout: two turns (two prompt record styles), patches, a FileChange, commands
def rec(ts, typ, payload):
    return {"timestamp": ts, "type": typ, "payload": payload}


PATCH = ("*** Begin Patch\n*** Add File: notes/new.md\n+hello\n*** Update File: /work/demo/src/a.py\n"
         "@@\n-a\n+b\n*** End Patch\n")
CODEX = [
    rec("2026-12-19T01:00:00.000Z", "session_meta", {"id": "T1", "cwd": "/work/demo"}),
    rec("2026-12-19T01:00:00.000Z", "turn_context", {"cwd": "/work/demo", "model": "gpt-test"}),
    rec("2026-12-19T01:00:01.000Z", "event_msg", {"type": "user_message", "message": "Fix\tthe\nparser"}),
    rec("2026-12-19T01:00:02.000Z", "response_item", {"type": "function_call", "name": "exec_command",
                                                       "arguments": json.dumps({"cmd": "rg -n parse src"}),
                                                       "call_id": "f1"}),
    rec("2026-12-19T01:00:02.000Z", "response_item", {"type": "function_call_output", "call_id": "f1",
                                                       "output": "Process exited with code 0\nOutput:\nx\n"}),
    rec("2026-12-19T01:00:03.000Z", "response_item", {"type": "custom_tool_call", "name": "apply_patch",
                                                       "call_id": "p1", "input": PATCH}),
    rec("2026-12-19T01:00:03.000Z", "response_item", {"type": "custom_tool_call_output", "call_id": "p1",
                                                       "output": json.dumps({"output": "Success.",
                                                                             "metadata": {"exit_code": 0}})}),
    rec("2026-12-19T01:00:04.000Z", "response_item", {"type": "custom_tool_call", "name": "apply_patch",
                                                       "call_id": "p2", "input": "*** Begin Patch\n*** Update File:"
                                                       " src/bad.py\n@@\n-x\n+y\n*** End Patch\n"}),
    rec("2026-12-19T01:00:04.000Z", "response_item", {"type": "custom_tool_call_output", "call_id": "p2",
                                                       "output": json.dumps({"output": "apply_patch verification"
                                                                             " failed", "metadata": {"exit_code": 1}})}),
    rec("2026-12-19T01:00:05.000Z", "response_item", {"type": "message", "role": "assistant",
                                                       "content": [{"type": "output_text", "text": "Parser fixed."}]}),
    rec("2026-12-19T01:00:06.000Z", "event_msg", {"type": "task_complete", "last_agent_message": "Parser fixed."}),
    rec("2026-12-19T01:05:00.000Z", "event_msg", {"type": "item_completed", "item": {
        "type": "UserMessage", "id": "m2", "content": [{"type": "text", "text": "and the docs"}]}}),
    rec("2026-12-19T01:05:01.000Z", "event_msg", {"type": "item_completed", "item": {
        "type": "CommandExecution", "id": "e1", "command": ["/bin/bash", "-lc", "make check"],
        "status": "completed", "exit_code": 2}}),
    rec("2026-12-19T01:05:02.000Z", "event_msg", {"type": "item_completed", "item": {
        "type": "FileChange", "id": "e2", "status": "completed",
        "changes": {"/work/demo/README.md": {"type": "update", "unified_diff": "@@ -1 +1 @@\n-a\n+b\n"}}}}),
    rec("2026-12-19T01:05:03.000Z", "response_item", {"type": "message", "role": "assistant",
                                                       "content": [{"type": "output_text", "text": "Docs updated."}]}),
]


# ---- agy: a conversation db with protobuf step blobs (same tiny writer as aipanel's tests)
def _vi(n):
    out = b""
    while True:
        b, n = n & 0x7f, n >> 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def pb(*fields):
    out = b""
    for f, v in fields:
        if isinstance(v, int):
            out += _vi(f << 3) + _vi(v & ((1 << 64) - 1))
        else:
            v = v.encode() if isinstance(v, str) else v
            out += _vi(f << 3 | 2) + _vi(len(v)) + v
    return out


def step(typ, status, sec, *body, call=None):
    meta = [(1, pb((1, sec)))] + ([(4, call)] if call else [])
    return pb((1, typ), (4, status), (5, pb(*meta)), *body)


def tool(typ_status, sec, cid, name, args, result, error=False):
    call = pb((1, cid), (2, name), (3, json.dumps(args)))
    body = [(140, pb((2, pb((1, result)))))]
    if error:
        body.append((31, pb((2, result))))
    return step(132, typ_status, sec, *body, call=call)


T0 = 1797700000                                # 2026-12-19T...Z
AGY = [
    (0, 14, 3, step(14, 3, T0, (19, pb((2, "Check the exits"))))),
    (1, 132, 3, tool(3, T0 + 1, "c1", "run_command", {"CommandLine": "rg -n exit src"}, "ok")),
    (2, 132, 3, tool(3, T0 + 2, "c2", "write_file", {"Path": "/w/a.py", "Content": "print(1)\n"}, "Created file.")),
    (3, 132, 7, tool(7, T0 + 3, "c3", "edit_file", {"Path": "/w/b.py", "Target": "x", "Replacement": "y"},
                     "target content not found", error=True)),
    (4, 15, 3, step(15, 3, T0 + 4, (20, pb((1, "Wrote a.py."))))),
    (5, 14, 3, step(14, 3, T0 + 100, (19, pb((2, "and the docs"))))),
    (6, 132, 3, tool(3, T0 + 101, "c4", "replace_file_content",
                     {"TargetFile": "/w/docs.md", "TargetContent": "old", "ReplacementContent": "new"}, "done")),
    (7, 15, 3, step(15, 3, T0 + 102, (20, pb((1, "Docs updated."))))),
]


def agy_db(path, cwd="/w"):
    con = sqlite3.connect(path)
    con.execute("create table steps (idx integer primary key, step_type integer, status integer, step_payload blob)")
    con.executemany("insert into steps values (?, ?, ?, ?)", AGY)
    con.execute("create table trajectory_metadata_blob (id text, data blob)")
    con.execute("insert into trajectory_metadata_blob values ('main', ?)", (pb((1, pb((1, "file://" + cwd)))),))
    con.commit()
    con.close()


def run(*args, home):
    env = dict(os.environ, HOME=home)
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env, timeout=30)


class Fixtures(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.rollout = os.path.join(self.d, "rollout.jsonl")
        with open(self.rollout, "w") as f:
            f.write("\n".join(json.dumps(r) for r in CODEX) + "\n")
        self.db = os.path.join(self.d, "conv.db")
        agy_db(self.db)

    def tearDown(self):
        self.tmp.cleanup()


class Turns(Fixtures):
    def test_codex_turn_splitting(self):
        ts = vf.turns(vf.read_items("codex", self.rollout))
        self.assertEqual([t["prompt"] for t in ts], ["Fix\tthe\nparser", "and the docs"])
        self.assertEqual([t["id"] for t in ts], ["line-3", "line-12"])
        self.assertEqual(ts[0]["stop"], "2026-12-19T01:05:00.000Z")
        self.assertEqual((ts[0]["final"], ts[1]["final"]), ("Parser fixed.", "Docs updated."))
        self.assertEqual(([t["latest"] for t in ts]), [False, True])
        self.assertEqual([c["cmd"] for c in ts[0]["cmds"]], ["rg -n parse src"])
        self.assertEqual([(c["cmd"], c["note"]) for c in ts[1]["cmds"]], [("make check", "exit 2")])
        self.assertEqual(ts[1]["cwd"], "/work/demo")

    def test_apply_patch_files(self):
        ts = vf.turns(vf.read_items("codex", self.rollout))
        # relative path resolved against the cwd; the failed patch (src/bad.py) is left out
        self.assertEqual([e["file"] for e in ts[0]["edits"]], ["/work/demo/notes/new.md", "/work/demo/src/a.py"])
        self.assertIn("+hello", ts[0]["edits"][0]["snip"])
        self.assertNotIn("a.py", ts[0]["edits"][0]["snip"])          # each file gets its own section
        self.assertEqual([e["file"] for e in ts[1]["edits"]], ["/work/demo/README.md"])
        self.assertEqual(vf.patch_sections(PATCH)[1][:2], ("update", "/work/demo/src/a.py"))

    def test_agy_turns(self):
        ts = vf.turns(vf.read_items("agy", self.db))
        self.assertEqual([t["id"] for t in ts], ["step-0", "step-5"])
        self.assertEqual(ts[0]["ts"], vf.iso_from(T0))
        self.assertEqual([e["file"] for e in ts[0]["edits"]], ["/w/a.py"])     # the failed edit is left out
        self.assertEqual([c["cmd"] for c in ts[0]["cmds"]], ["rg -n exit src"])
        self.assertEqual([e["file"] for e in ts[1]["edits"]], ["/w/docs.md"])
        self.assertIn("new", ts[1]["edits"][0]["snip"])
        self.assertEqual((ts[0]["final"], ts[0]["cwd"]), ("Wrote a.py.", "/w"))


class Cli(Fixtures):
    def test_list_columns(self):
        p = run("list", "codex", self.rollout, home=self.d)
        self.assertEqual(p.returncode, 0, p.stderr)
        rows = [line.split("\t") for line in p.stdout.splitlines()]
        self.assertEqual(rows, [["line-12", "2026-12-19T01:05:00.000Z", "1", "and the docs"],
                                ["line-3", "2026-12-19T01:00:01.000Z", "2", "Fix the parser"]])
        p = run("list", "-n", "1", "agy", self.db, home=self.d)
        self.assertEqual(p.stdout.splitlines(), [f"step-5\t{vf.iso_from(T0 + 100)}\t1\tand the docs"])

    def test_brief_layout(self):
        for cli, path, agent, turn in (("codex", self.rollout, "Codex", "line-3"), ("agy", self.db, "agy", None)):
            p = run("brief", *(["--turn", turn] if turn else []), cli, path, home=self.d)
            self.assertEqual(p.returncode, 0, p.stderr)
            md = p.stdout.strip()
            self.assertTrue(md.startswith(os.path.join(self.d, ".cache", "vidhook", "briefs", "auto-")), md)
            with open(md) as f:
                text = f.read()
            lines = text.splitlines()
            self.assertEqual(lines[0], f"# Turn brief: {'demo' if cli == 'codex' else 'w'} ({agent} session)")
            i = lines.index("Project dir: " + ("/work/demo" if cli == "codex" else "/w"))
            self.assertEqual(lines[i + 1], f"Agent: {agent}")
            u = lines.index("## User prompt")
            self.assertTrue(any(line.startswith("## ") for line in lines[u + 1:]))
            self.assertIn("## Commands run", text)
            self.assertIn("## Edit snippets", text)

    def test_brief_git_sections(self):
        repo = os.path.join(self.d, "repo")
        os.makedirs(repo)
        g = lambda *a: subprocess.run(["git", "-C", repo, *a], capture_output=True, check=True)
        g("init", "-q")
        os.makedirs(os.path.join(repo, "src"))
        with open(os.path.join(repo, "src", "a.py"), "w") as f:
            f.write("a\n")
        g("add", "src/a.py")
        g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        with open(os.path.join(repo, "src", "a.py"), "w") as f:
            f.write("b\n")
        lines = [json.dumps(r).replace("/work/demo", repo) for r in CODEX]
        with open(self.rollout, "w") as f:
            f.write("\n".join(lines) + "\n")
        p = run("brief", "--turn", "line-3", "codex", self.rollout, home=self.d)
        with open(p.stdout.strip()) as f:
            text = f.read()
        top = os.path.realpath(repo)
        self.assertIn(f"## git ({top})", text)
        self.assertIn("This is not the session's latest turn", text)
        self.assertIn(f"## git status --short of the whole repo ({top})", text)
        self.assertTrue(os.path.exists(p.stdout.strip()[:-3] + ".diff"))

    def test_unknown_turn_and_bad_input(self):
        p = run("brief", "--turn", "line-999", "codex", self.rollout, home=self.d)
        self.assertEqual((p.returncode, p.stdout), (1, ""))
        p = run("brief", "agy", os.path.join(self.d, "missing.db"), home=self.d)
        self.assertEqual((p.returncode, p.stdout), (1, ""))
        p = run("brief", "gemini", self.db, home=self.d)
        self.assertEqual((p.returncode, p.stdout), (2, ""))
        self.assertTrue(p.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.d, ".cache", "vidhook", "briefs"))
                         and os.listdir(os.path.join(self.d, ".cache", "vidhook", "briefs")))

    def test_sessions_none_live(self):
        # an empty HOME: whatever codex / agy processes run, none has a transcript under it
        p = run("sessions", home=self.d)
        self.assertEqual((p.returncode, p.stdout), (0, ""), p.stderr)


if __name__ == "__main__":
    unittest.main()
