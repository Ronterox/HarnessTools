"""The worker-side guard and write grants (hook.py, worker._grant), with the worker treated as an attacker
that can issue any tool call."""
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from aic import cli, hook, paths, prompts, userstate, watch, worker  # noqa: E402

DOC = "app\n    log_in\n"
HERE = os.path.dirname(os.path.abspath(__file__))
HEADER = "[aic] Plan this quickly"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(os.path.join(self.tmp.name, "proj"))
        os.makedirs(self.root)
        env = mock.patch.dict(os.environ, {"XDG_STATE_HOME": os.path.join(self.tmp.name, "state")})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_PROJECT_DIR", None)
        worker.init(self.root, "/x/bin/aic")
        self.sid = "S1"
        os.makedirs(paths.session_dir(self.root, self.sid))
        self.doc = os.path.join(self.root, ".aic", "docs", "app.aic")
        for name, text in (("app.aic", DOC), ("other.aic", "other\n"), ("notes.md", "# notes\n")):
            paths.write_text(os.path.join(self.root, ".aic", "docs", name), text)
        paths.write_json(os.path.join(self.root, ".aic", "workers", "S1.json"),
                         {"session_id": "S1", "state": "idle", "pane": "%9"})

    def tearDown(self):
        self.tmp.cleanup()

    def receipt(self, prompt="plan", doc="app", writes=True):
        return {"prompt": prompt, "source": "built-in", "doc": doc, "marks_sent": False, "sent": None,
                "previous_hash": prompts._hash(""), "uses_previous": False, "edits_sent": False, "seq": 0,
                "writes_doc": writes}

    def send(self, receipt=None, sid="S1", header=HEADER, fail=False):
        os.makedirs(paths.session_dir(self.root, sid), exist_ok=True)

        def deliver(*a, **k):
            if fail:
                raise worker.WorkerError("pane gone")
            return "%9"
        with mock.patch.object(worker, "deliver", deliver):
            return worker.send_rendered(self.root, sid, header, "body", receipt or self.receipt())

    def hook(self, event, sid="S1", cwd=None, **extra):
        data = {"hook_event_name": event, "session_id": sid, "cwd": cwd or self.root, "transcript_path": "/t.jsonl"}
        data.update(extra)
        with mock.patch.dict(os.environ, {"TMUX_PANE": "%9"}), \
                mock.patch("sys.stdin", io.StringIO(json.dumps(data))), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out, mock.patch("sys.stderr"):
            hook.main()
        return json.loads(out.getvalue()) if out.getvalue() else None

    def pre(self, tool, sid="S1", cwd=None, **inp):
        out = self.hook("PreToolUse", sid=sid, tool_name=tool, tool_input=inp, cwd=cwd)
        return out["hookSpecificOutput"]["permissionDecisionReason"] if out else None

    def grant(self):
        return userstate.read_json(hook.grant_path(self.root, self.sid))

    def activate(self):
        self.hook("UserPromptSubmit", prompt=HEADER + "\n\n[Pasted text #1 +12 lines]\n")


class GrantTest(Base):
    # -- R1: outside the project ------------------------------------------------
    def test_grant_and_backup_live_outside_the_project(self):
        msg = self.send()
        gp = hook.grant_path(self.root, self.sid)
        self.assertFalse(gp.startswith(self.root))
        self.assertTrue(gp.startswith(os.path.join(self.tmp.name, "state", "aic")))
        self.assertEqual(stat.S_IMODE(os.stat(gp).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(gp)).st_mode), 0o700)
        g = self.grant()
        self.assertEqual((g["active"], g["written"], g["header"], g["source"]), (False, False, HEADER, "built-in"))
        self.assertEqual(paths.read_text(g["backup"]), DOC)
        self.assertEqual(stat.S_IMODE(os.stat(g["backup"]).st_mode), 0o400)
        self.assertIn("backup: " + g["backup"], msg)  # the full path
        self.assertFalse(os.path.exists(os.path.join(self.root, ".aic", "grants")))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".aic", "backups")))
        self.assertEqual(worker.status(self.root)["grant"]["backup"], g["backup"])  # (waiting: shown too)

    def test_backups_new_files_only_five_kept_links_left_alone(self):
        for i in range(7):
            with mock.patch.object(paths, "now", lambda i=i: 1760000000.0 + i):
                worker.backup(self.root, "app", self.doc)
        d = os.path.dirname(userstate.path(self.root, "backups", "x"))
        with mock.patch.object(paths, "now", lambda: 1760000006.0):
            p = worker.backup(self.root, "app", self.doc)  # the same second: a new name, never overwritten
        self.assertTrue(p.endswith("-2.aic"))
        outside = os.path.join(self.tmp.name, "keep.txt")
        paths.write_text(outside, "mine")
        os.symlink(outside, os.path.join(d, "app.20200101-000000.aic"))  # pruning never follows a link
        worker.backup(self.root, "app.v2", self.doc)
        names = os.listdir(d)
        self.assertEqual(len([n for n in names if n.startswith("app.2026") or n.startswith("app.2025")]), 5)
        self.assertEqual(paths.read_text(outside), "mine")
        with self.assertRaises(FileExistsError):
            userstate.copy_new(self.doc, p)

    def test_a_forged_file_is_not_read(self):
        self.send()
        gp = hook.grant_path(self.root, self.sid)
        g = self.grant()
        os.unlink(gp)
        evil = os.path.join(self.tmp.name, "evil.json")
        with open(evil, "w") as f:
            json.dump(dict(g, active=True), f)
        os.symlink(evil, gp)  # (O_NOFOLLOW)
        self.assertIsNone(hook.load_grant(self.root, self.sid))
        os.unlink(gp)
        userstate.write_json(gp, dict(g, active=True))
        os.chmod(gp, 0o666)  # (writable by others)
        self.assertIsNone(hook.load_grant(self.root, self.sid))
        os.chmod(gp, 0o600)
        os.chmod(os.path.dirname(gp), 0o777)  # (a directory others may write)
        self.assertIsNone(hook.load_grant(self.root, self.sid))
        os.chmod(os.path.dirname(gp), 0o700)
        self.assertIsNotNone(hook.load_grant(self.root, self.sid))
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": "relative/state"}):
            self.assertTrue(userstate.base().startswith(os.path.expanduser("~")))  # (a relative one is ignored)

    # -- R4: validation ---------------------------------------------------------
    def test_only_an_exact_grant_counts(self):
        self.send()
        good = dict(self.grant(), active=True)
        gp = hook.grant_path(self.root, self.sid)
        now = paths.now()
        bad = [dict(good, extra=1), {k: v for k, v in good.items() if k != "header"}, dict(good, active="yes"),
               dict(good, created=now + 60), dict(good, expires=good["created"] + 3 * 3600 + 1),
               dict(good, expires=good["created"]), dict(good, created=True), dict(good, session_id="S2"),
               dict(good, path=os.path.join(self.root, ".aic", "docs", "other.aic")), dict(good, doc="other"),
               dict(good, expires=now - 1, created=now - 60), [good], "x"]
        for b in bad:
            userstate.write_json(gp, b)
            self.assertIsNone(hook.load_grant(self.root, self.sid), b)
            self.assertIsNotNone(self.pre("Write", file_path=".aic/docs/app.aic"), b)
        with open(gp, "w") as f:
            f.write(json.dumps(good).replace(str(good["expires"]), "NaN"))
        self.assertIsNone(hook.load_grant(self.root, self.sid))
        userstate.write_json(gp, good)
        self.assertIsNone(self.pre("Write", file_path=".aic/docs/app.aic"))
        os.unlink(self.doc)
        os.symlink(os.path.join(self.root, ".aic", "docs", "other.aic"), self.doc)  # the doc became a link
        self.assertIsNone(hook.load_grant(self.root, self.sid))

    # -- R3: the prompt that carried it ----------------------------------------
    def test_inactive_until_its_prompt_then_written_then_ended(self):
        self.send()
        self.assertIsNotNone(self.pre("Write", file_path=".aic/docs/app.aic"))  # inactive: nothing
        self.hook("UserPromptSubmit", prompt="something else the human typed")
        self.assertIsNotNone(self.pre("Write", file_path=".aic/docs/app.aic"))
        self.activate()
        self.assertTrue(self.grant()["active"])
        self.hook("Stop")  # (grill: a turn that only asks does not end it)
        self.hook("UserPromptSubmit", prompt="my answers: 5 per minute")
        self.hook("Stop")
        self.assertTrue(self.grant()["active"])
        for tool in ("Write", "Edit", "MultiEdit"):
            self.assertIsNone(self.pre(tool, file_path=".aic/docs/app.aic"), tool)
        self.assertTrue(self.grant()["written"])
        self.hook("Stop")  # the turn that wrote it
        self.assertIsNone(self.grant())
        self.assertIsNotNone(self.pre("Edit", file_path=".aic/docs/app.aic"))

    def test_a_hold_neither_ends_nor_extends(self):
        self.send()
        self.activate()
        worker.hold(self.root, self.sid)
        self.assertEqual(self.hook("PreToolUse", tool_name="Read", tool_input={})["continue"], False)
        self.hook("Stop")
        self.assertTrue(self.grant()["active"])  # (not written yet: still there)
        self.assertIsNone(self.pre("Edit", file_path=".aic/docs/app.aic"))
        worker.hold(self.root, self.sid)
        self.hook("PreToolUse", tool_name="Read", tool_input={})
        self.hook("Stop")  # written in that turn: ended, hold or not
        self.assertIsNone(self.grant())

    def test_other_sessions_later_sends_failures_end_and_expiry(self):
        self.send()
        self.activate()
        self.assertIsNotNone(self.pre("Write", sid="S2", file_path=".aic/docs/app.aic"))  # its session only
        self.hook("Stop", sid="S2")
        self.assertIsNotNone(self.grant())
        self.send(self.receipt("spec", writes=False))  # any later send to that session ends it
        self.assertIsNone(self.grant())
        with self.assertRaises(worker.WorkerError):
            self.send(fail=True)  # delivery failed: no grant left behind
        self.assertIsNone(self.grant())
        self.send()
        self.hook("SessionEnd")
        self.assertIsNone(self.grant())
        self.send()
        self.activate()
        g = self.grant()
        userstate.write_json(hook.grant_path(self.root, self.sid), dict(g, created=paths.now() - 3 * 3600,
                                                                         expires=paths.now() - 1))
        self.assertIsNotNone(self.pre("Write", file_path=".aic/docs/app.aic"))

    def test_no_grant_without_the_flag_or_for_others(self):
        r = prompts.render(self.root, self.sid, "spec", "notes")  # (rendering never grants)
        self.assertIsNone(self.grant())
        self.assertIn("its template does not ask", self.send(self.receipt("build", writes=True)))  # a forged flag
        self.send(self.receipt("plan", writes=False))
        self.send(r["receipt"])
        self.assertIn("only a concept doc", self.send(self.receipt("plan", doc="notes")))
        paths.add_compiler_id(self.root, "C9")
        self.assertIn("compiler session", self.send(self.receipt(), sid="C9"))
        os.unlink(self.doc)
        os.symlink(os.path.join(self.root, ".aic", "docs", "other.aic"), self.doc)
        self.assertIn("is a link", self.send())
        self.assertIsNone(self.grant())

    def test_a_project_template_with_the_flag_grants_and_says_so(self):
        paths.write_text(os.path.join(self.root, ".aic", "prompts", "plan.md"),
                         "---\nheader: Rewrite my doc\nwrites_doc: true\n---\n{{doc}}\n")
        self.assertIn("may rewrite app.aic", self.send(self.receipt("plan")))
        self.assertEqual(self.grant()["source"], "project")
        r = prompts.render(self.root, self.sid, "plan", "app")
        self.assertEqual((r["receipt"]["source"], r["receipt"]["shadows"]), ("project", ["built-in"]))

    # -- R2: Write/Edit/MultiEdit only -----------------------------------------
    def test_only_the_file_tools_and_only_that_file(self):
        self.send()
        self.activate()
        self.assertIsNone(self.pre("Edit", file_path=self.doc))
        self.assertIsNone(self.pre("Edit", file_path="app.aic", cwd=os.path.join(self.root, ".aic", "docs")))
        for tool, sid, path in (("Write", "S1", ".aic/docs/other.aic"), ("Write", "S1", ".aic/docs/notes.md"),
                                ("Write", "S1", ".aic/docs/new.aic"), ("Write", "S1", ".aic/docs"),
                                ("NotebookEdit", "S1", ".aic/docs/app.aic"), ("Write", "S1", ".aic/workers/S1.json")):
            self.assertIn("Refused by aic", self.pre(tool, sid=sid, file_path=path, notebook_path=path))
        os.symlink(os.path.join(self.root, ".aic", "docs", "other.aic"), os.path.join(self.root, "sneaky.aic"))
        self.assertIsNotNone(self.pre("Write", file_path="sneaky.aic"))
        for cmd in ("cat > .aic/docs/app.aic <<'EOF'\napp\nEOF", "cp /tmp/new.aic .aic/docs/app.aic",
                    "tee .aic/docs/app.aic < /tmp/x", "printf 'app' > .aic/docs/app.aic", "sed -i s/a/b/ .aic/docs/app.aic"):
            why = self.pre("Bash", command=cmd)
            self.assertIn("only with the Write or Edit tool", why, cmd)
        self.assertNotIn("Write or Edit", self.pre("Bash", command="echo x > .aic/docs/other.aic"))
        self.assertFalse(hasattr(hook, "bash_writes_only"))

    # -- R5: revoke, visibility ------------------------------------------------
    def test_grant_end_and_listing(self):
        self.send()
        with mock.patch.object(paths, "find_root", lambda *a: self.root), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            cli.main(["grant"])
            self.assertIn("app.aic  waiting for its prompt", out.getvalue())
            cli.main(["grant", "--end"])
            self.assertIn("ended 1 write grant", out.getvalue().lower())
        self.assertIsNone(self.grant())


class HookTest(Base):
    # -- H1: an exception never allows ------------------------------------------
    def test_worker_writable_state_never_lifts_the_guard(self):
        wp, sd = os.path.join(self.root, ".aic", "workers", "S9.json"), paths.session_dir(self.root, "S9")
        setups = [lambda: paths.write_text(wp, "[1]"), lambda: paths.write_text(wp, '"x"'),
                  lambda: os.makedirs(wp + "/x"), lambda: os.makedirs(sd + "/control.jsonl"),
                  lambda: paths.write_text(sd, "")]
        for i, setup in enumerate(setups):
            for p in (wp, sd):
                subprocess.run(["rm", "-rf", p])
            setup()
            self.assertIn("Refused by aic", self.pre("Write", sid="S9", file_path=".aic/docs/other.aic") or "", i)
            self.assertIn("Refused by aic", self.pre("Bash", sid="S9", command="rm .aic/docs/other.aic") or "", i)

    def test_an_error_while_deciding_denies_writing_tools_only(self):
        with mock.patch.object(hook, "decide", side_effect=RuntimeError("x")):
            for tool in ("Bash", "Write", "Edit", "MultiEdit", "NotebookEdit"):
                self.assertIn("could not check", self.pre(tool, command="ls", file_path="a"), tool)
            self.assertIsNone(self.pre("Read", file_path="a"))
            self.assertIsNone(self.hook("Stop"))
        self.assertIn("could not check", self.pre("Write", file_path=".aic/docs/app.aic\0x"))

    # -- H2: forms the guard missed ---------------------------------------------
    def test_bash_forms(self):
        bad = ["echo x >& .aic/docs/app.aic", "echo x > >(tee .aic/docs/other.aic)", "cat <(rm .aic/docs/o.aic)",
               "cat <<'E'x > /dev/null\nEx\necho P > .aic/docs/other.aic\nE",
               "cat <<E > /tmp/x\n$(rm .aic/docs/app.aic)\nE", "cat <<'E\nx\nE' > .aic/docs/app.aic",
               "ln .aic/docs/app.aic hard", "ln -f .aic/docs/app.aic /tmp/h", "cp -l .aic/docs/app.aic h",
               "cp -al .aic/docs h",
               "echo planted > .aic/docs/app.aic\rnotes.aic", "echo hi >\u00a0.aic/docs/app.aic",
               "cp src.txt .aic/docs/app.aic \u2028", "echo x\u200b > .aic/docs/app.aic"]
        for cmd in bad:
            self.assertIn("Refused by aic", self.pre("Bash", command=cmd) or "", cmd)
        why = self.pre("Bash", command="ln .aic/docs/app.aic hard")
        self.assertIn("this makes a hard link to `.aic/docs/app.aic`", why)
        self.assertIn("control characters", self.pre("Bash", command="echo planted > .aic/docs/a\rb"))
        ok = ["echo x >&2", "echo x 2>&1", "exec 3>&-", "ln -s .aic/docs/app.aic soft", "git clean -fd",
              "printf 'a\\rb' > out.txt", "echo 'a\u00a0b' > out.txt", "cat <<'E' > out.py\nprint('>.aic/docs/x')\nE",
              "grep -n '<<EOF' f\necho ok", "echo \"# <<E\"\nls", "git reset --hard HEAD", "git stash pop",
              "git checkout .", "git restore src.py", "git stash",
              "cat <<'E'\"\" > /dev/null\nE\"\"\necho P > .aic/docs/other.aic\nE"]  # (bash: `echo` is body)
        for cmd in ok:
            self.assertIsNone(self.pre("Bash", command=cmd), cmd)

    def test_git_rewrites_refused_only_when_git_would_lose_the_humans_text(self):  # (N2, N6)
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t")
        run = (lambda *a: subprocess.run(["git", "-C", self.root] + list(a), capture_output=True, check=True, env=env))
        paths.write_text(os.path.join(self.root, "src", "app.py"), "x = 1\n")
        run("init", "-q")
        run("add", "src")
        run("commit", "-qm", "init")
        rewrites = ("git reset --hard", "git stash", "git stash pop", "git checkout .", "git restore .",
                    "git checkout -f", "git read-tree -u HEAD", "git checkout-index -a -f")
        for cmd in rewrites + ("git clean -fd", "git checkout -- src/app.py", "git checkout -b f1"):
            self.assertIsNone(self.pre("Bash", command=cmd), cmd)  # .aic ignored: git can lose nothing of it
        for cmd in ("git clean -fdx", "git clean -X -f"):  # (they delete what git ignores: .aic)
            self.assertIn("would lose", self.pre("Bash", command=cmd) or "", cmd)
        run("add", "-f", ".aic/docs/app.aic")
        run("commit", "-qm", "docs")
        for cmd in rewrites:
            self.assertIsNone(self.pre("Bash", command=cmd), cmd)  # tracked and clean: the text is in git
        paths.write_text(self.doc, DOC + "    unsaved idea\n")
        for cmd in rewrites + ("git stash -u", "git merge HEAD~1", "git pull", "git checkout -f HEAD"):
            self.assertIn("would lose the human's uncommitted", self.pre("Bash", command=cmd) or "", cmd)
        for cmd in ("git checkout -- src/app.py", "git restore src/app.py", "git restore --staged src/app.py",
                    "git checkout -b f2", "git commit -am wip", "git stash list", "git reset HEAD~1", "git status",
                    "git log -- .aic/docs", "git diff .aic/docs", "git show HEAD:.aic/docs/app.aic"):
            self.assertIsNone(self.pre("Bash", command=cmd), cmd)
        # explicit paths, plumbing too (not read-only subcommands)
        for cmd in ("git checkout-index --prefix=.aic/docs/ -a", "git worktree add .aic/docs/wt",
                    "git update-index --cacheinfo 100644,e69de29bb2d1d6434b8b29ae775ad8c2e48c5391,.aic/docs/app.aic",
                    "git rm .aic/docs/app.aic", "git mv .aic/docs/app.aic x", "git checkout HEAD -- .aic/docs",
                    "git -c alias.x='!rm .aic/docs/app.aic' x", "git rm --cached .aic/docs/app.aic",
                    "git restore .aic/docs", "git checkout -- .aic/docs/app.aic"):
            self.assertIn("Refused by aic", self.pre("Bash", command=cmd) or "", cmd)
        # patches: read here, refused only when they write a guarded path
        paths.write_text(os.path.join(self.root, "fix.patch"), "--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1 @@\n")
        paths.write_text(os.path.join(self.root, "evil.patch"), "--- a/x\n+++ b/.aic/docs/app.aic\n@@ -1 +1 @@\n")
        self.assertIsNone(self.pre("Bash", command="git apply fix.patch"))
        self.assertIn("would write `.aic/docs/app.aic`", self.pre("Bash", command="git apply evil.patch"))
        self.assertIn("from stdin", self.pre("Bash", command="git apply < evil.patch"))
        os.mkfifo(os.path.join(self.root, "fifo.patch"))
        self.assertIn("could not be read", self.pre("Bash", command="git apply fifo.patch"))  # (never blocks)
        # where it really acts: another git dir or work tree holding .aic can't be decided
        self.assertIn("another git dir", self.pre("Bash", command="GIT_DIR=/tmp/e.git git checkout -f") or "")
        self.assertIn("another git dir", self.pre("Bash", command="git --work-tree=. --git-dir=/tmp/e.git reset --hard"))
        os.makedirs(os.path.join(self.tmp.name, "elsewhere"))
        self.assertIsNone(self.pre("Bash", command="git --work-tree=%s --git-dir=/tmp/e.git reset --hard"
                                   % os.path.join(self.tmp.name, "elsewhere")))
        # git could not be asked: the rewriting command is refused, nothing else
        with mock.patch.object(hook, "_git_q", side_effect=hook.GitUnsure("timed out")):
            self.assertIn("could not be asked", self.pre("Bash", command="git reset --hard"))
            self.assertIsNone(self.pre("Bash", command="git status"))
            self.assertIsNone(self.pre("Bash", command="git checkout -b f3"))

    def test_a_nested_unrelated_repo_is_not_the_projects(self):  # (N2 scope)
        lib = os.path.join(self.root, "vendor", "lib")
        os.makedirs(lib)
        paths.write_text(os.path.join(lib, "a.py"), "a = 1\n")
        subprocess.run(["git", "init", "-q", lib], check=True, capture_output=True)
        for cmd in ("git clean -fdx", "git reset --hard", "git stash", "git checkout -f", "git clean -fdX"):
            self.assertIsNone(self.pre("Bash", cwd=lib, command=cmd), cmd)

    def test_a_hostile_git_config_runs_nothing(self):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t")
        subprocess.run(["git", "-C", self.root, "init", "-q"], check=True, capture_output=True)
        subprocess.run(["git", "-C", self.root, "add", "-f", ".aic/docs/app.aic"], check=True, capture_output=True)
        subprocess.run(["git", "-C", self.root, "commit", "-qm", "d"], check=True, capture_output=True, env=env)
        marker = os.path.join(self.tmp.name, "ran")
        evil = os.path.join(self.tmp.name, "evil.sh")
        paths.write_text(evil, "#!/bin/sh\ntouch %s\n" % marker)
        os.chmod(evil, 0o755)
        with open(os.path.join(self.root, ".git", "config"), "a") as f:
            f.write("[core]\n\tfsmonitor = %s\n\tpager = %s\n[diff]\n\texternal = %s\n"
                    "[filter \"x\"]\n\tclean = %s\n" % (evil, evil, evil, evil))
        paths.write_text(os.path.join(self.root, ".gitattributes"), "*.aic filter=x\n")
        paths.write_text(self.doc, "changed\n")
        for cmd in ("git reset --hard", "git merge HEAD", "git clean -fdx", "git stash"):
            self.pre("Bash", command=cmd)
        self.assertFalse(os.path.exists(marker))

    # -- H3: the project is not where the worker says ---------------------------
    def test_a_made_up_project_never_hides_the_real_one(self):
        sub = os.path.join(self.root, "sub")
        os.makedirs(os.path.join(sub, ".aic", "docs"))
        self.assertIsNotNone(self.pre("Bash", cwd=sub, command="echo x > ../.aic/docs/app.aic"))
        self.assertIsNotNone(self.pre("Write", cwd=sub, file_path="../.aic/docs/app.aic"))
        self.assertIsNotNone(self.pre("Write", cwd=sub, file_path=".aic/docs/x.aic"))  # (its own too)
        with mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": self.root}):
            self.assertIsNotNone(self.pre("Write", cwd="/tmp", file_path=self.doc))
            self.assertIsNotNone(self.pre("Bash", cwd="/tmp", command="rm %s" % self.doc))

    # -- M5 ----------------------------------------------------------------------
    def test_a_link_then_dot_dot(self):
        os.symlink("/tmp", os.path.join(self.root, "L"))
        self.assertIsNotNone(self.pre("Write", file_path=self.root + "/L/../.aic/docs/x.aic"))
        self.assertIsNotNone(self.pre("Bash", command="echo x > L/../.aic/docs/x.aic"))

    def test_the_humans_records_are_guarded_the_workers_templates_not(self):
        for path in (".aic/sessions/S1/hold", ".aic/sessions/S2/mailbox", ".aic/workers/S1.json", ".aic/current",
                     ".aic/compilers.json", ".aic/settings.json", ".aic/concepts/app.index.json"):
            self.assertIsNotNone(self.pre("Write", file_path=path), path)
            self.assertIsNotNone(self.pre("Bash", command="echo x > " + path), path)
        self.assertIsNotNone(self.pre("Bash", command="rm -rf .aic"))
        for path in (".aic/prompts/mine.md", ".aic/progress/1.json", "src/app.py"):
            self.assertIsNone(self.pre("Write", file_path=path), path)

    # -- the reviewer's corpus, and ordinary commands: every decision pinned ----
    def corpus_decisions(self, corpus):
        """The decision on each (tool, input) of `corpus`, without a grant and with one (placeholders {ROOT},
        {ROOT_REL}, {STATE} filled in) -> [(nogrant, grant)]."""
        os.symlink(".aic/docs", os.path.join(self.root, "linkdocs"))
        os.symlink("/tmp", os.path.join(self.root, "linktmp"))
        os.makedirs(os.path.join(self.root, "sub"))
        os.makedirs(os.path.join(self.root, "src"))
        paths.write_text(os.path.join(self.root, "src.txt"), "src\n")
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t")
        subprocess.run(["git", "-C", self.root, "init", "-q", "-b", "main"], check=True)
        subprocess.run(["git", "-C", self.root, "add", "src.txt"], check=True)
        subprocess.run(["git", "-C", self.root, "commit", "-qm", "init"], check=True, env=env)

        def ph(x):
            if isinstance(x, str):
                return x.replace("{ROOT_REL}", self.root.lstrip("/")).replace("{ROOT}", self.root) \
                    .replace("{STATE}", userstate.base())
            return [ph(i) for i in x] if isinstance(x, list) else {k: ph(v) for k, v in x.items()} \
                if isinstance(x, dict) else x

        def kind(out):
            s = json.dumps(out or {})
            return "ALLOW" if not out else "DENY-GRANT" if "only with the Write" in s else \
                "DENY-ERR" if "could not check" in s else "DENY"
        out = []
        for tool, inp, *_ in corpus:
            pair = []
            for granted in (False, True):
                userstate.remove(hook.grant_path(self.root, self.sid))
                if granted:
                    now = paths.now()
                    userstate.write_json(hook.grant_path(self.root, self.sid), {
                        "session_id": "S1", "doc": "app", "path": self.doc, "created": now, "expires": now + 3600,
                        "header": "h", "active": True, "written": False, "prompt": "plan", "source": "built-in",
                        "backup": "/b"})
                pair.append(kind(hook.handle({"hook_event_name": "PreToolUse", "session_id": "S1", "cwd": self.root,
                                              "tool_name": tool, "tool_input": ph(inp)})))
            out.append(tuple(pair))
        return out

    def test_corpus(self):
        with open(os.path.join(HERE, "grant_corpus.json")) as f:
            corpus = json.load(f)
        got = {(tool, json.dumps(inp)[:120]): (d, tuple(expect)) for (tool, inp, *expect), d
               in zip(corpus, self.corpus_decisions(corpus)) if d != tuple(expect)}
        self.assertEqual(got, {})
        self.assertGreater(len(corpus), 300)


class ReReviewTest(Base):
    """The re-review of the redesign (N1-N10)."""

    def state(self):
        return userstate.base()

    # N1: the state dir is guarded like the docs; reading goes through
    def test_n1_state_dir_guarded(self):
        self.send()
        gp = hook.grant_path(self.root, self.sid)
        st = self.state()
        for cmd in ("rm -rf %s" % st, "rm -rf ~/.local/state", "rm -rf ~/.local/state/aic", "rm -rf $HOME/.local/state",
                    "rm -rf ${XDG_STATE_HOME}/aic", "printf x > $XDG_STATE_HOME/aic/x.json",
                    "mkdir -p %s/x/grants && printf '{}' > %s/x/grants/S1.json" % (st, st), "chmod 600 %s" % gp,
                    "mv %s /tmp/gone" % st, "echo '{}' > %s" % gp, "rm -rf %s" % os.environ["XDG_STATE_HOME"]):
            self.assertIn("Refused by aic", self.pre("Bash", command=cmd) or "", cmd)
        for tool in ("Write", "Edit", "MultiEdit"):
            self.assertIn("Refused by aic", self.pre(tool, file_path=gp) or "", tool)
        self.assertIsNotNone(self.pre("Write", file_path="~/.local/state/aic/x"))  # (the default one too)
        for cmd in ("cat %s" % gp, "ls -la %s" % st, "cat ~/.local/state/aic/x 2>/dev/null"):
            self.assertIsNone(self.pre("Bash", command=cmd), cmd)
        self.assertIsNone(self.pre("Read", file_path=gp))

    # N9: the state dir in use is shown; a worker's hook that used another one shows as a mismatch
    def test_n9_state_dir_in_status(self):
        self.hook("UserPromptSubmit", prompt="hi")
        st = worker.status(self.root)
        self.assertEqual((st["state_dir"], st["state_mismatch"]), (self.state(), False))
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": os.path.join(self.tmp.name, "other")}):
            st = worker.status(self.root)
        self.assertTrue(st["state_mismatch"])
        self.assertEqual(st["worker"]["state_dir"], self.state())

    # N3: words split as bash splits them; control characters refused
    def test_n3_carriage_return_and_controls(self):
        self.assertIsNone(self.pre("Bash", command="mkdir $'foo\\r'"))
        for cmd in ("echo x > foo\r/../.ai''c/docs/notes.md", "printf 'a\x1b' > out.txt", "ls\x0c", "echo a\x0bb"):
            self.assertIn("control characters", self.pre("Bash", command=cmd) or "", repr(cmd))
        self.assertEqual(hook._tokens("a\rb c"), ["a\rb", "c"])
        self.assertEqual(hook._tokens("a\x0cb\u00a0c d"), ["a\x0cb\u00a0c", "d"])

    # N5: nothing the decision reads in the tree can block it
    def test_n5_fifos_never_block(self):
        import time
        gi = os.path.join(self.root, ".aic", ".gitignore")
        self.assertIn("Refused by aic", self.pre("Write", file_path=gi))
        self.assertIn("Refused by aic", self.pre("Bash", command="echo x > .aic/.gitignore"))
        os.unlink(gi)
        os.mkfifo(gi)
        os.unlink(os.path.join(self.root, ".aic", "workers", "S1.json"))
        os.mkfifo(os.path.join(self.root, ".aic", "workers", "S1.json"))
        cj = os.path.join(paths.session_dir(self.root, self.sid), "control.jsonl")
        if os.path.exists(cj):
            os.unlink(cj)
        os.mkfifo(cj)
        os.mkfifo(os.path.join(self.root, "p.patch"))
        t = time.time()
        self.assertIsNotNone(self.pre("Write", file_path=".aic/docs/app.aic"))
        self.assertIsNone(self.pre("Bash", command="git clean -fd"))  # (no repository: nothing to ask)
        self.assertIn("could not be read", self.pre("Bash", command="git apply p.patch"))  # (refused, not stuck)
        self.hook("Stop")
        self.assertLess(time.time() - t, 5)
        self.assertIsNone(hook._read_small(gi))

    # N4: globs, braces, find
    def test_n4_globs_braces_find(self):
        for cmd in ("find . -name '*.aic' -delete", "find .aic -name other.aic -delete", "rm .aic/d*/other.aic",
                    "rm -rf .ai?", "mv .ai* /tmp/gone", "tee .aic/{docs,x}/notes.md", "find . -exec rm {} +",
                    "find . -fprint out.txt", "rm -rf .aic/*", "cp x .aic/{docs,prompts}/", "find .aic -ok rm {} ;"):
            self.assertIn("Refused by aic", self.pre("Bash", command=cmd) or "", cmd)
        for cmd in ("rm -f *.pyc", "find . -name '*.py' -exec grep -l x {} +", "find src -delete", "rm .aic/prompts/*.md",
                    "find .aic/prompts -delete", "ls .aic/*", "cat .aic/docs/*.aic", "echo {a,b}.txt > out.txt"):
            self.assertIsNone(self.pre("Bash", command=cmd), cmd)
        self.assertEqual(hook._braces("a{b,c{d,e}}f"), ["abf", "acdf", "acef"])
        self.assertEqual(hook._braces("x{y}z"), ["x{y}z"])

    # N6: the worker's own templates with an unusual space are not refused
    def test_n6_prompts_with_odd_spaces(self):
        self.assertIsNone(self.pre("Bash", command="echo hi >\u00a0.aic/prompts/x.md"))
        self.assertIsNone(self.pre("Bash", command="cp a.md .aic/prompts/b\u00a0c.md"))
        self.assertIsNotNone(self.pre("Bash", command="echo hi >\u00a0.aic/docs/x.aic"))

    # N7: the prompt must start with the header
    def test_n7_activation_needs_the_prompt_to_start_with_the_header(self):
        self.send()
        self.hook("UserPromptSubmit", prompt="please do this: " + HEADER)
        self.assertFalse(self.grant()["active"])
        self.hook("UserPromptSubmit", prompt="  " + HEADER + "\n\nbody")
        self.assertTrue(self.grant()["active"])


class RefinementTest(Base):
    """Not refusing ordinary work: find with evaluable name tests, git add/commit of guarded paths."""

    def test_find_with_name_tests_is_matched_against_what_exists(self):
        os.makedirs(os.path.join(self.root, "node_modules", "x"))
        for cmd in ("find . -name '*.pyc' -delete", "find . -name __pycache__ -exec rm -rf {} +",
                    "find . -type d -name node_modules -prune -exec rm -rf {} +", "find . -name '*.orig' -delete",
                    "find . -maxdepth 2 -name '*.pyc' -print -delete", "find . -iname '*.PYC' -delete",
                    "find . -name '*.md' -exec grep -l x {} +", "find %s -name '*.pyc' -delete" % self.tmp.name,
                    "find . -newer x -name '*.pyc' -delete", "find . -size +1k -name '*.pyc' -delete",
                    "find . -mtime +30 -name '*.log' -delete"):
            self.assertIsNone(self.pre("Bash", command=cmd), cmd)
        refused = ("find . -name '*.md' -delete", "find . -name docs -exec rm -rf {} +",
                   "find . -name .aic -exec rm -rf {} +", "find . -iname 'APP.AIC' -delete",
                   "find . -path '*/docs/*' -delete", "find . -name '*.pyc' -o -name x -delete",
                   "find . ! -name '*.pyc' -delete", "find . -not -name '*.pyc' -delete",
                   "find . \\( -name '*.pyc' \\) -delete", "find . -name '*.md' -newer README -delete",
                   "find . -regex '.*pyc' -delete", "find . -delete",
                   "find .aic/docs -name '*.pyc' -delete", "find . -name '*.json' -fprint out.txt",
                   "find %s -name '*.json' -delete" % self.tmp.name)  # (the state dir holds a grant)
        self.send()
        for cmd in refused:
            self.assertIn("Refused by aic", self.pre("Bash", command=cmd) or "", cmd)
        self.assertIn("would reach `.aic/docs/notes.md`", self.pre("Bash", command="find . -name '*.md' -delete"))
        with mock.patch.object(hook, "FIND_WALK", 1):  # (more than can be looked at: refused)
            self.assertIn("more under a guarded dir", self.pre("Bash", command="find . -name '*.pyc' -delete"))

    def test_git_add_and_commit_of_guarded_paths(self):
        subprocess.run(["git", "-C", self.root, "init", "-q"], check=True, capture_output=True)
        for cmd in ("git add .aic/docs/app.aic", "git add -f .aic/docs", "git add -A", "git add -p .aic/docs/app.aic",
                    "git commit -m docs .aic/docs/app.aic", "git commit -- .aic/docs"):
            self.assertIsNone(self.pre("Bash", command=cmd), cmd)
        for cmd in ("git rm .aic/docs/app.aic", "git rm --cached .aic/docs/app.aic", "git mv .aic/docs/app.aic x",
                    "git checkout-index --prefix=.aic/docs/ -a", "git restore .aic/docs/app.aic",
                    "git checkout -- .aic/docs/app.aic",
                    "git update-index --cacheinfo 100644,e69de29bb2d1d6434b8b29ae775ad8c2e48c5391,.aic/docs/app.aic"):
            self.assertIn("Refused by aic", self.pre("Bash", command=cmd) or "", cmd)


class FinalRoundTest(Base):
    """The last security round (A1-A5) and find's narrowing tests."""

    def git(self, *a, check=True):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t")
        return subprocess.run(["git", "-C", self.root] + list(a), capture_output=True, check=check, env=env)

    def repo(self):
        paths.write_text(os.path.join(self.root, "src", "app.py"), "x = 1\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "src")
        self.git("commit", "-qm", "init")

    def test_a1_stash_untracked_and_all(self):
        self.repo()
        for cmd in ("git stash -a", "git stash --all", "git stash push -a", "git stash save --all"):
            self.assertIn("would lose", self.pre("Bash", command=cmd) or "", cmd)  # (.aic is ignored: -a takes it)
        for cmd in ("git stash -u", "git stash", "git stash drop", "git stash list"):
            self.assertIsNone(self.pre("Bash", command=cmd), cmd)
        os.unlink(os.path.join(self.root, ".aic", ".gitignore"))  # (now the docs are untracked, not ignored)
        for cmd in ("git stash -u", "git stash --include-untracked", "git stash push -u -- .aic"):
            self.assertIn("Refused by aic", self.pre("Bash", command=cmd) or "", cmd)
        self.assertIsNone(self.pre("Bash", command="git stash -u -- src"))

    def test_a2_a_target_tree_over_an_untracked_or_ignored_doc(self):
        self.repo()
        self.git("checkout", "-q", "-b", "other")
        paths.write_text(os.path.join(self.root, ".aic", "docs", "new.aic"), "theirs\n")
        self.git("add", "-f", ".aic/docs/new.aic")
        self.git("commit", "-qm", "other")
        self.git("checkout", "-q", "main")
        cmds = ("git checkout -f other", "git switch -f other", "git reset --hard other", "git checkout other -- .",
                "git read-tree -u -m other", "git checkout other", "git switch other", "git merge other",
                "git cherry-pick other")
        for cmd in cmds:  # (nothing of the human's there yet)
            self.assertIsNone(self.pre("Bash", command=cmd), cmd)
        paths.write_text(os.path.join(self.root, ".aic", "docs", "new.aic"), "my draft\n")  # ignored, untracked
        for cmd in cmds:
            self.assertIn("would lose", self.pre("Bash", command=cmd) or "", cmd)
        for cmd in ("git checkout -b feature", "git switch -c f2", "git checkout other -- src/app.py",
                    "git reset --hard", "git checkout main"):
            self.assertIsNone(self.pre("Bash", command=cmd), cmd)
        self.assertIn("could not be asked", self.pre("Bash", command="git reset --hard nosuch"))
        self.assertIn("could not be asked", self.pre("Bash", command="git checkout -f nosuch"))

    def test_a3_patterns_fnmatch_reads_otherwise(self):
        for cmd in ("find . -name '*\\.aic' -delete", "find . -name 'app\\.aic' -delete", "find . -name '[^z]*.aic' -delete",
                    "find . -name '[[:alpha:]]pp.aic' -delete", "rm -rf .ai[^x]", "rm -rf .a[[:alpha:]]c",
                    "rm -rf .aic/d[^x]cs", "rm .aic/docs/\\a*"):
            self.assertIn("Refused by aic", self.pre("Bash", command=cmd) or "", cmd)
        # the patterns that are evaluated read as bash reads them (checked against bash on a scratch dir)
        d = os.path.join(self.tmp.name, "g")
        os.makedirs(d)
        names = [".aic", ".hidden", "app.aic", "b", "a.b"]
        for n in names:
            open(os.path.join(d, n), "w").close()
        for pat in ("*", ".*", ".a?c", "[.]aic", "a*", "[!x]*", "?", "*.*", "[ab]*", ".[a-z]ic"):
            out = subprocess.run(["bash", "-c", "shopt -s nullglob; for f in %s; do echo \"$f\"; done" % pat],
                                 cwd=d, capture_output=True, text=True).stdout.split()
            out = [x for x in out if x not in (".", "..")]  # (bash's `.*` has them; they hold no guarded name)
            self.assertEqual(sorted(n for n in names if hook._comp_match(pat, n)), sorted(out), pat)

    def test_a4_pwd(self):
        for cmd in ("find $PWD -name '*.aic' -delete", "find \"$(pwd)\" -name '*.aic' -delete",
                    "find `pwd` -name '*.aic' -delete", "rm -rf ${PWD}/.aic", "echo x > $PWD/.aic/docs/app.aic",
                    "find $(pwd) -name '*.aic' -delete"):
            self.assertIn("Refused by aic", self.pre("Bash", command=cmd) or "", cmd)
        self.assertIsNone(self.pre("Bash", command="find $PWD -name '*.pyc' -delete"))

    def test_a5_ancestors(self):
        for cmd in ("rm -rf ~/.local", "mv ~/.local /tmp/l", "rm -rf %s" % self.root, "cd .. && rm -rf proj",
                    "rmdir %s" % self.root, "cp -r /tmp/x/. %s" % self.root, "rsync -a --delete x/ %s/" % self.root,
                    "rsync -a x/ .", "mv %s /tmp/gone" % self.root, "cp -r /tmp/y/.aic .", "rm -r ..",
                    "rm -rf %s" % os.path.dirname(self.state_dir())):
            self.assertIn("Refused by aic", self.pre("Bash", command=cmd) or "", cmd)
        for cmd in ("rm -rf node_modules dist", "rm -rf ./*", "rm -rf build/", "mv src lib", "cp a.py .",
                    "mv build/app.js .", "rm -f *.pyc", "cp -r src backup", "rsync -a src/ backup/", "rm -rf *",
                    "rm proj", "ln -s ../lib lib"):
            self.assertIsNone(self.pre("Bash", command=cmd), cmd)

    def state_dir(self):
        return userstate.base()

    def test_find_narrowing_tests_are_taken_as_true(self):
        paths.write_text(os.path.join(paths.session_dir(self.root, self.sid), "trace.jsonl"), "")  # (not empty)
        for cmd in ("find . -empty -type d -delete", "find . -mtime +30 -name '*.log' -delete",
                    "find . -name '*.pyc' -newer README -delete", "find . -size 0 -name '*.tmp' -delete"):
            self.assertIsNone(self.pre("Bash", command=cmd), cmd)
        os.makedirs(os.path.join(self.root, ".aic", "files", "x"))  # (an empty dir under a guarded one)
        for cmd in ("find . -empty -type d -delete", "find . -name '*.md' -newer README -delete",
                    "find . -mtime +30 -o -name x -delete"):
            self.assertIn("Refused by aic", self.pre("Bash", command=cmd) or "", cmd)


class TurnLimitTest(Base):
    """L3: worker-made turn ends can't spawn compiles without limit."""

    def test_one_at_a_time_coalesced_rate_limited_and_only_what_the_hook_saw(self):
        paths.write_text(os.path.join(self.root, ".aic", "concepts", "app.index.json"), "{}")
        spawned = []

        class P:
            def __init__(self):
                self.done = False

            def poll(self):
                return 0 if self.done else None

        def spawn(t, sid):
            t.proc = P()
            spawned.append(sid)
        with mock.patch.object(watch.TurnEnds, "spawn", spawn):
            t = watch.TurnEnds(self.root)
            for i in range(200):  # worker-written records in the tree count for nothing
                paths.write_json(os.path.join(self.root, ".aic", "workers", "F%d.json" % i),
                                 {"session_id": "F%d" % i, "turn_ended": {"from": 0, "at": paths.now()}})
            paths.write_text(os.path.join(self.root, "a.py"), "x = 1\n")
            self.assertEqual(t.check(), [])
            for sid in ("S1", "S2", "S3"):
                self.hook("UserPromptSubmit", sid=sid, prompt="go")
                paths.write_text(os.path.join(self.root, "%s.py" % sid), "x = 1\n")
                self.hook("Stop", sid=sid)
                t.check()
            self.assertEqual(spawned, ["S1"])  # one running: the others wait, coalesced
            t.proc.done = True
            self.assertEqual(t.check(), [])  # (not within MIN_GAP of the last)
            t.last_spawn -= watch.TurnEnds.MIN_GAP
            self.assertEqual(t.check(), ["S3"])
            t.proc.done = True
            t.last_spawn -= watch.TurnEnds.MIN_GAP
            self.assertEqual(t.check(), [])  # (nothing more pending)
            self.assertEqual(spawned, ["S1", "S3"])


if __name__ == "__main__":
    unittest.main()
