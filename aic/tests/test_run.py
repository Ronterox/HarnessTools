"""`aic run`: listing a start file (never executing it) and running its commands.

Everything runs under a fake $HOME whose .bashrc defines a `start` function that
logs its arguments (the real one comes from start-tool), with a fake start-tool,
and tmux only on a server of its own (`tmux -L aicrun-test-<pid>`)."""
import io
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
from aic import cli, concepts, paths, prompts, run  # noqa: E402
from needs_engine import needs_engine  # noqa: E402

BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "aic")
ARGC, TMUX = shutil.which("argc"), shutil.which("tmux")

BASHRC = """start() {
    printf '%s\\n' FN "$@" > "$HOME/fn.log"
    # (as the real one: a bare start sources a file that is not executable; a named one needs -x, else nothing)
    if [ $# -eq 0 ]; then if [ -x start ]; then ./start; else . start; fi
    elif [ -x start ]; then ./start "$@"; fi
}
"""
TOOL = """#!/bin/sh
cat <<'EOF'
USAGE: start-tool <COMMAND>
COMMANDS:
  install  Installs all the start file runtime dependencies
  build    Builds the start file
EOF
"""
# the hold of ~/.dotfiles/.local/bin/tmux-run, as it is
TMUX_RUN = """#!/usr/bin/env bash
cmd=$*
exec bash -ic '
    _tmux_run_hold() {
        local status=$? colour=32
        trap - EXIT
        [ "$status" -ne 0 ] && colour=31
        printf "\\n\\e[%sm[exit %d]\\e[0m \\e[2menter to close\\e[0m " "$colour" "$status"
        read -r
    }
    trap _tmux_run_hold EXIT
    eval "$1"
' tmux-run "$cmd"
"""
ARGC_FILE = """#!/usr/bin/env bash
touch MARK_TOP
# @describe The demo app
main() { echo main > main.out; }

# @cmd Echo the arguments
# one more line
# @alias e,ec
# @arg args~ anything
echo-args() { printf '%s\\n' "$@" > args.out; }

# @cmd Serve it
# @arg path! where
# @arg mode[dev|prod] how
# @option -p --port=8000 port
# @option --host[=localhost|0.0.0.0] host
# @option --x=`_fn` computed
# @option --y[`_fn`] computed choices
# @option --z=$(touch MARK_DOLLAR) dollar
# @flag -v --verbose talk
serve() { :; }

# @cmd Sleep a while, then exit with a code
# @arg seconds
# @arg code
nap() { sleep "${1:-1}"; exit "${2:-0}"; }

# @cmd Fail
fail() { exit 7; }

# @cmd Collides with start-tool's own install
install() { echo mine > install.out; }

# @cmd Database
db() { :; }
# @cmd Migrate it
db::migrate() { echo migrated > db.out; }

_fn() { touch MARK_FN; echo x; }
eval "$(argc --argc-eval "$0" "$@")"
"""
PLAIN_FILE = """touch MARK_PLAIN
echo "$(touch MARK_SUB)" > plain.out
"""


class RunBase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="aicrun-"))
        self.home = os.path.join(self.tmp, "home")
        self.bin = os.path.join(self.tmp, "bin")
        self.proj = os.path.join(self.home, "proj")
        os.makedirs(os.path.join(self.proj, "sub", "deeper"))
        os.makedirs(self.bin)
        self.write(os.path.join(self.home, ".bashrc"), BASHRC)
        self.write(os.path.join(self.bin, "start-tool"), TOOL, 0o755)
        self.tools = os.path.join(self.tmp, "tools")  # (argc and tmux alone: not what else is in their dirs)
        os.makedirs(self.tools)
        for x in (ARGC, TMUX):
            if x:
                os.symlink(x, os.path.join(self.tools, os.path.basename(x)))
        self.tmuxtmp = os.path.join(self.tmp, "tmux")  # (TMUX_TMPDIR: no tmux call can reach a live server)
        os.makedirs(self.tmuxtmp, mode=0o700)
        self.env = {"HOME": self.home, "PATH": os.pathsep.join([self.bin, self.tools, "/usr/bin", "/bin"]),
                    "LANG": "C.UTF-8", "TERM": "xterm", "TMUX_TMPDIR": self.tmuxtmp}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, path, text, mode=0o644):
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, mode)

    def aic(self, *args, cwd=None, env=None, tty=True):
        """`aic run ARGS`; stdin a terminal (as typed in one: through the user's function), or not (tty=False)."""
        master, slave = os.openpty() if tty else (None, None)
        try:
            return subprocess.run([sys.executable, BIN, "run", *args], cwd=cwd or self.proj, capture_output=True,
                                  text=True, env=dict(self.env, **(env or {})), timeout=60,
                                  stdin=slave if tty else subprocess.DEVNULL)
        finally:
            for fd in (master, slave):
                if fd is not None:
                    os.close(fd)

    def listing(self, **k):
        p = self.aic("--json", **k)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def file(self, name):
        with open(os.path.join(self.proj, name)) as f:
            return f.read()

    def markers(self):
        return sorted(f for f in os.listdir(self.proj) if f.startswith("MARK"))


class FindTest(RunBase):
    def test_walks_up_and_stops_below_home(self):
        self.write(os.path.join(self.home, "start"), "echo home\n")
        old = os.environ.get("HOME")
        os.environ["HOME"] = self.home
        try:
            self.assertIsNone(run.find(os.path.join(self.proj, "sub", "deeper")))  # ($HOME's own is not taken)
            self.write(os.path.join(self.proj, "start"), "echo proj\n")
            self.assertEqual(run.find(os.path.join(self.proj, "sub", "deeper")), os.path.join(self.proj, "start"))
            os.makedirs(os.path.join(self.proj, "sub", "start"))  # (a dir called start is not one)
            self.assertEqual(run.find(os.path.join(self.proj, "sub")), os.path.join(self.proj, "start"))
        finally:
            os.environ["HOME"] = old

    def test_refuses_a_start_anybody_can_write_or_not_mine(self):
        self.write(os.path.join(self.proj, "start"), "echo parent\n")  # (a parent project's: never used instead)
        sub = os.path.join(self.proj, "sub", "start")
        self.write(sub, "echo x\n")
        os.chmod(sub, 0o666)
        with mock.patch.dict(os.environ, {"HOME": self.home}):
            with self.assertRaises(run.RunError) as cm:
                run.find(os.path.join(self.proj, "sub", "deeper"))
            self.assertIn("%s can be written by anyone" % sub, str(cm.exception))
            self.assertIn("chmod o-w %s" % sub, str(cm.exception))
            os.chmod(sub, 0o664)
            self.assertEqual(run.find(os.path.join(self.proj, "sub", "deeper")), sub)
            with mock.patch("os.getuid", lambda: os.stat(sub).st_uid + 1):
                with self.assertRaises(run.RunError) as cm:
                    run.find(os.path.join(self.proj, "sub"))
            self.assertIn("%s belongs to another user" % sub, str(cm.exception))
        os.chmod(sub, 0o646)
        p = self.aic("--json", cwd=os.path.join(self.proj, "sub"))
        self.assertEqual(p.returncode, 1)
        self.assertIn("can be written by anyone", p.stderr)
        self.assertNotIn("no start file", p.stderr)

    def test_no_start_file(self):
        p = self.aic()
        self.assertEqual(p.returncode, 1)
        self.assertIn("no start file", p.stderr)
        self.assertIn("start-tool create", p.stderr)
        self.assertIn("the `start` prompt template asks the worker to write it", p.stderr)
        self.assertEqual(p.stdout, "")


class ListTest(RunBase):
    def test_plain_file_is_never_run(self):
        self.write(os.path.join(self.proj, "start"), PLAIN_FILE)
        for args in ((), ("--json",)):
            p = self.aic(*args, cwd=os.path.join(self.proj, "sub"))
            self.assertEqual(p.returncode, 0, p.stderr)
        lst = self.listing()
        self.assertEqual(self.markers(), [])
        self.assertEqual(lst["kind"], "plain")
        self.assertEqual([e["name"] for e in lst["commands"]], ["."])
        self.assertTrue(lst["commands"][0]["whole"])
        self.assertEqual(lst["commands"][0]["description"], "the whole start file")
        self.assertIsNone(lst["error"])

    @unittest.skipUnless(ARGC, "argc missing")
    def test_argc_file_is_never_run(self):
        self.write(os.path.join(self.proj, "start"), ARGC_FILE, 0o755)
        out = self.aic().stdout
        lst = self.listing(cwd=os.path.join(self.proj, "sub", "deeper"))
        self.assertEqual(self.markers(), [])  # (top-level code, `$(...)` and `_fn` defaults/choices)
        names = [e["name"] for e in lst["commands"]]
        self.assertEqual(names, ["echo-args", "serve", "nap", "fail", "install", "db migrate", "."])
        by = {e["name"]: e for e in lst["commands"]}
        self.assertEqual(by["echo-args"]["aliases"], ["e", "ec"])
        self.assertEqual(by["echo-args"]["description"], "Echo the arguments")
        self.assertEqual(by["echo-args"]["line"], 10)
        self.assertEqual(by["serve"]["signature"], "<path> [mode:dev|prod] [--port=8000] [--host=localhost|0.0.0.0] "
                                                    "[--x=_fn()] [--y <y>] [--z=$(touch] [--verbose]")
        self.assertTrue(by["serve"]["required"])
        self.assertFalse(by["nap"]["required"])
        self.assertEqual(by["db migrate"]["function"], "db::migrate")
        self.assertEqual(by["."]["description"], "the whole start file: The demo app")
        self.assertEqual(by["."]["line"], 4)
        self.assertFalse(any(e["running"] for e in lst["commands"]))
        self.assertIn("echo-args", out)
        self.assertIn("(e, ec)", out)
        self.assertNotIn("\x1b[", out)  # (not a terminal: plain)

    @unittest.skipUnless(ARGC, "argc missing")
    def test_control_characters_are_not_shown(self):
        evil = "\x1b]52;c;cHduZWQ=\x07\x1b[2J\x1b]0;title\x07"
        self.write(os.path.join(self.proj, "start"), ("#!/usr/bin/env bash\n# @describe top %s\n"
                                                       "# @cmd Desc %s end\n# @alias a%s\n# @option --o=d%s\n"
                                                       "cmd() { :; }\n") % (evil, evil, "\x1b", "\x1b"), 0o755)
        out = self.aic().stdout
        self.assertNotRegex(out, "[\x00-\x09\x0b-\x1f\x7f-\x9f]")
        self.assertIn("Desc ?]52;c;cHduZWQ=??[2J?]0;title? end", out)
        e = self.listing()["commands"][0]
        self.assertEqual((e["name"], e["label"], e["aliases"], e["signature"]), ("cmd", "cmd", ["a"], "[--o=d?]"))
        self.assertNotRegex(json.dumps(self.listing()), "\\\\u001b|\\\\u0007")
        self.assertEqual(run._clean("pa\x1bth\x9b"), "pa?th?")

    def test_no_tmux_call_without_tmux(self):
        self.write(os.path.join(self.proj, "start"), PLAIN_FILE)
        self.write(os.path.join(self.bin, "tmux"), "#!/bin/sh\ntouch %s/TMUX_CALLED\n" % self.tmp, 0o755)
        self.listing()
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "TMUX_CALLED")))
        self.listing(env={"TMUX": "/nonexistent,1,0"})
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "TMUX_CALLED")))  # (the fake is on PATH)

    def test_argc_missing(self):
        self.write(os.path.join(self.proj, "start"), ARGC_FILE, 0o755)
        env = {"PATH": os.pathsep.join([self.bin, "/usr/bin", "/bin"])}
        if shutil.which("argc", path=env["PATH"]):
            self.skipTest("argc is in /usr/bin")
        lst = self.listing(env=env)
        self.assertIn("argc is not installed", lst["error"])
        self.assertEqual([e["name"] for e in lst["commands"]], ["."])
        self.assertIn("warning: argc is not installed", self.aic(env=env).stdout)

    @unittest.skipUnless(ARGC, "argc missing")
    def test_argc_fails(self):
        self.write(os.path.join(self.proj, "start"), "# @cmd x\n# @option --x[=a|b\nfoo() { :; }\n", 0o755)
        lst = self.listing()
        self.assertEqual(lst["error"], "argc can't read the start file: syntax error at line 2")
        self.assertEqual([e["name"] for e in lst["commands"]], ["."])


@unittest.skipUnless(ARGC, "argc missing")
class RunCommandTest(RunBase):
    def setUp(self):
        super().setUp()
        self.write(os.path.join(self.proj, "start"), ARGC_FILE, 0o755)

    def fn_log(self):
        p = os.path.join(self.home, "fn.log")
        if os.path.exists(p):
            with open(p) as f:
                return f.read().split("\n")[:-1]

    def test_args_arrive_literally_through_the_start_function(self):
        args = ["a b", "it's", '"q"', ";", "$(touch MARK_ARG)", "`touch MARK_TICK`", "--help", "--", "-x", ""]
        p = self.aic("ec", *args, cwd=os.path.join(self.proj, "sub"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.fn_log(), ["FN", "ec"] + args)  # (the user's function got them as they are)
        self.assertEqual(self.file("args.out").split("\n")[:-1], args)
        self.assertEqual(self.markers(), ["MARK_TOP"])  # (running runs the file: its top-level code, not ours)

    def test_exit_code_passes_through(self):
        self.assertEqual(self.aic("fail").returncode, 7)
        self.assertEqual(self.aic("nap", "0", "3").returncode, 3)

    def test_name_known_to_start_tool_runs_start_directly(self):
        p = self.aic("install")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIsNone(self.fn_log())  # (their function would also run start-tool install)
        self.assertEqual(self.file("install.out"), "mine\n")

    def test_without_start_tool(self):
        os.remove(os.path.join(self.bin, "start-tool"))
        self.assertEqual(self.aic("e", "x").returncode, 0)
        self.assertIsNone(self.fn_log())
        self.assertEqual(self.file("args.out"), "x\n")

    def test_nested_whole_and_unknown(self):
        self.assertEqual(self.aic("db", "migrate").returncode, 0)
        self.assertEqual(self.file("db.out"), "migrated\n")
        self.assertEqual(self.aic(".").returncode, 0)
        self.assertEqual(self.fn_log(), ["FN"])  # (a bare `start`)
        self.assertEqual(self.file("main.out"), "main\n")
        os.remove(os.path.join(self.proj, "MARK_TOP"))
        p = self.aic("serv", "x")
        self.assertEqual(p.returncode, 1)
        self.assertIn("no command 'serv'", p.stderr)
        self.assertIn("closest: serve", p.stderr)
        self.assertEqual(self.markers(), [])  # (nothing ran)

    def test_shell_line_quotes(self):
        lst = {"start": os.path.join(self.proj, "start"), "dir": self.proj, "kind": "argc"}
        cd = "builtin cd -- %s && " % self.proj
        with mock.patch.dict(os.environ, {"PATH": self.env["PATH"]}):
            self.assertEqual(run.shell_line(lst, ["serve", "a b;c", "$(x)"]), cd +
                             "if declare -F start >/dev/null; then start serve 'a b;c' '$(x)'; "
                             "else ./start serve 'a b;c' '$(x)'; fi")
            self.assertEqual(run.shell_line(lst, ["build"]), cd + "./start build")
            self.assertEqual(run.shell_line(lst, [".", "x"]), cd + "./start x")
            # a dir tmux or a shell would read as code: only ever a quoted word
            lst["dir"] = os.path.join(self.tmp, "p #(touch MARK) C#T;x")
            self.assertTrue(run.shell_line(lst, ["e"]).startswith("builtin cd -- '%s' && " % lst["dir"]))

    def test_cd_failing_runs_nothing(self):
        lst = {"start": os.path.join(self.proj, "start"), "dir": os.path.join(self.tmp, "gone"), "kind": "argc"}
        with mock.patch.dict(os.environ, {"PATH": self.env["PATH"]}):
            line = run.shell_line(lst, ["e", "x"])
        p = subprocess.run(["bash", "-c", line], cwd=self.proj, capture_output=True, text=True, env=self.env)
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.proj, "args.out")))

    def test_not_a_terminal_runs_start_directly(self):
        p = self.aic("e", "a b", tty=False)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIsNone(self.fn_log())  # (no interactive bash: no function)
        self.assertNotIn("job control", p.stderr)
        self.assertEqual(self.file("args.out"), "a b\n")
        self.assertEqual(self.aic("fail", tty=False).returncode, 7)

    def test_argc_file_not_executable(self):
        os.chmod(os.path.join(self.proj, "start"), 0o644)  # (their function would skip it: [ -x start ])
        for tty in (True, False):
            os.remove(os.path.join(self.proj, "MARK_TOP")) if os.path.exists(os.path.join(self.proj, "MARK_TOP")) \
                else None
            p = self.aic("e", "x%s" % tty, tty=tty)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(self.file("args.out"), "x%s\n" % tty)
        self.assertEqual(self.aic("fail").returncode, 7)
        self.assertEqual(self.aic(".").returncode, 0)
        self.assertEqual(self.file("main.out"), "main\n")


class PlainRunTest(RunBase):
    def test_sourced_when_not_executable(self):
        self.write(os.path.join(self.proj, "start"), PLAIN_FILE)
        os.remove(os.path.join(self.bin, "start-tool"))
        p = self.aic(".")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.markers(), ["MARK_PLAIN", "MARK_SUB"])
        p = self.aic("x")
        self.assertEqual(p.returncode, 1)
        self.assertIn("`aic run .` runs the whole file", p.stderr)


@unittest.skipUnless(ARGC and TMUX, "argc or tmux missing")
class TmuxTest(RunBase):
    """On a tmux server of its own: `tmux -L aicrun-test-<pid>`, killed afterwards."""

    def setUp(self):
        super().setUp()
        self.write(os.path.join(self.proj, "start"), ARGC_FILE, 0o755)
        self.write(os.path.join(self.bin, "tmux-run"), TMUX_RUN, 0o755)
        self.sock = "aicrun-test-%d" % os.getpid()
        self.tmux("-f", "/dev/null", "new-session", "-d", "-s", "t", "-x", "100", "-y", "20")
        self.env["TMUX"] = self.tmux("display", "-p", "#{socket_path},#{pid},0").stdout.strip()

    def tearDown(self):
        self.tmux("kill-server")
        try:
            os.remove(self.env["TMUX"].split(",")[0])  # (the socket file can outlive the server)
        except OSError:
            pass
        super().tearDown()

    def tmux(self, *args):
        return subprocess.run(["tmux", "-L", self.sock, *args], capture_output=True, text=True, env=self.env,
                              timeout=10)

    def state(self, name):
        return next(e for e in self.listing()["commands"] if e["name"] == name)

    def wait(self, cond, secs=10):
        end = time.time() + secs
        while time.time() < end:
            if cond():
                return True
            time.sleep(0.1)
        return False

    def test_start_running_finished_goto(self):
        p = self.aic("--json", "--tmux", "nap", "2", "3")
        self.assertEqual(p.returncode, 0, p.stderr)
        wid = json.loads(p.stdout)["window"]
        ws = self.tmux("list-windows", "-F", "#{window_id} #{window_name} #{window_active} #{@aic_run}").stdout
        self.assertIn("%s nap 0 %s" % (wid, json.dumps([self.proj, "nap"])), ws)
        self.assertTrue(self.wait(lambda: self.state("nap")["running"]))
        e = self.state("nap")
        self.assertEqual(e["window"], wid)
        self.assertTrue(self.wait(lambda: not self.state("nap")["running"]))  # (held by tmux-run: finished)
        self.assertTrue(self.wait(lambda: self.state("nap")["exit"] == 3))
        self.assertEqual(self.aic("--goto", "nap").returncode, 0)
        self.assertIn("%s 1" % wid, self.tmux("list-windows", "-F", "#{window_id} #{window_active}").stdout)

    def test_send_window_counts(self):
        # what the user's `send nap` does: a window named after the command, `./start nap` typed into a shell
        self.tmux("new-window", "-d", "-n", "nap", "-c", self.proj, "bash --norc -i")
        self.tmux("send-keys", "-t", "nap", "./start nap 2", "Enter")
        self.assertTrue(self.wait(lambda: self.state("nap")["running"]))
        self.assertIsNone(self.state("nap")["exit"])
        self.assertFalse(self.state("serve")["running"])
        self.assertTrue(self.wait(lambda: not self.state("nap")["running"]))  # (its shell back at the prompt)

    def test_whole_file_window_and_quoting(self):
        p = self.aic("--tmux", ".")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Started . in tmux window @", p.stdout)
        self.assertTrue(self.wait(lambda: os.path.exists(os.path.join(self.proj, "main.out"))))
        self.assertIn("start", self.tmux("list-windows", "-F", "#{window_name}").stdout.split())
        self.aic("--tmux", "e", "a b", "$(touch MARK_X)", "--help")
        self.assertTrue(self.wait(lambda: os.path.exists(os.path.join(self.proj, "args.out"))))
        self.assertTrue(self.wait(lambda: self.file("args.out") == "a b\n$(touch MARK_X)\n--help\n"))
        self.assertNotIn("MARK_X", self.markers())

    def test_dir_and_name_are_not_tmux_formats(self):
        d = os.path.join(self.home, "p #(touch %s) C#T;x" % os.path.join(self.tmp, "PWNED"))
        os.makedirs(d)
        self.write(os.path.join(d, "start"), "#!/usr/bin/env bash\n# @cmd x\na#b() { pwd > pwd.out; }\n"
                   'eval "$(argc --argc-eval "$0" "$@")"\n', 0o755)
        p = self.aic("--json", "--tmux", "a#b", cwd=d)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(self.wait(lambda: os.path.exists(os.path.join(d, "pwd.out"))))
        with open(os.path.join(d, "pwd.out")) as f:
            self.assertEqual(f.read(), d + "\n")  # (ran in its dir, not in $HOME)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "PWNED")))
        self.assertIn("a#b", self.tmux("list-windows", "-F", "#{window_name}").stdout.split("\n"))
        self.assertTrue(self.wait(lambda: self.state_in(d, "a#b")["exit"] == 0))

    def state_in(self, d, name):
        return next(e for e in self.listing(cwd=d)["commands"] if e["name"] == name)

    def test_marker_printed_by_a_running_command(self):
        with open(os.path.join(self.proj, "start"), "a") as f:
            f.write("# @cmd Fake\nfake() { printf '\\n[exit 3] enter to close \\n'; sleep 3; }\n")
        self.write(os.path.join(self.proj, "start"), self.file("start").replace(
            'eval "$(argc --argc-eval "$0" "$@")"\n', "") + 'eval "$(argc --argc-eval "$0" "$@")"\n', 0o755)
        self.assertEqual(self.aic("--tmux", "fake").returncode, 0)
        wid = self.state("fake")["window"]
        self.assertTrue(self.wait(lambda: "[exit 3]" in self.tmux("capture-pane", "-p", "-t", wid).stdout))
        e = self.state("fake")
        self.assertTrue(e["running"], e)  # (its own text, while it still runs)
        self.assertIsNone(e["exit"])
        self.assertTrue(self.wait(lambda: self.state("fake")["exit"] == 0))

    def test_marker_wrapped_in_a_narrow_pane(self):
        self.assertEqual(self.aic("--tmux", "nap", "0", "5").returncode, 0)
        self.assertTrue(self.wait(lambda: self.state("nap")["exit"] == 5))
        wid = self.state("nap")["window"]
        self.tmux("resize-window", "-t", wid, "-x", "12")
        self.assertNotIn("[exit 5] enter to close", self.tmux("capture-pane", "-p", "-t", wid).stdout)  # (wrapped)
        e = self.state("nap")
        self.assertEqual((e["running"], e["exit"]), (False, 5))

    def test_a_bashrc_wrapping_cd(self):
        # (the user's .bashrc may replace cd with something that doesn't take `--`, as a zoxide wrapper)
        self.write(os.path.join(self.home, ".bashrc"), 'cd() { echo "no cd: $*"; return 1; }\n' + BASHRC)
        self.assertEqual(self.aic("--tmux", "e", "x").returncode, 0)
        self.assertTrue(self.wait(lambda: os.path.exists(os.path.join(self.proj, "args.out"))))

    def test_cd_failing_shows_an_exit_code(self):
        lst = {"start": os.path.join(self.tmp, "gone", "start"), "dir": os.path.join(self.tmp, "gone"),
               "kind": "argc"}
        with mock.patch.dict(os.environ, self.env):
            wid = run.tmux_start(lst, ["e", "x"], {"name": "e"})
        self.assertTrue(self.wait(lambda: "[exit 1] enter to close" in self.tmux("capture-pane", "-p", "-t", wid).stdout))
        self.assertFalse(os.path.exists(os.path.join(self.proj, "args.out")))

    def test_running_while_its_bashrc_loads(self):
        # (a slow .bashrc made only of builtins: the pane is a shell with no child, yet the command is coming)
        self.write(os.path.join(self.home, ".bashrc"), "SECONDS=0; while [ $SECONDS -lt 3 ]; do :; done\n" + BASHRC)
        self.assertEqual(self.aic("--tmux", "nap", "0", "4").returncode, 0)
        self.assertTrue(self.state("nap")["running"])
        self.assertTrue(self.wait(lambda: self.state("nap")["exit"] == 4))
        self.assertFalse(self.state("nap")["running"])

    def test_without_tmux_run_the_window_closes(self):
        os.remove(os.path.join(self.bin, "tmux-run"))
        self.assertEqual(self.aic("--tmux", "nap", "1").returncode, 0)
        self.assertTrue(self.state("nap")["running"])
        self.assertTrue(self.wait(lambda: not self.state("nap")["running"]))
        self.assertIsNone(self.state("nap")["window"])

    def test_untagged_window_running_something_else(self):
        self.tmux("new-window", "-d", "-n", "nap", "-c", self.proj, "sleep 30")
        self.tmux("new-window", "-d", "-n", "serve", "-c", self.proj, "bash --norc -i")
        time.sleep(0.5)
        self.assertFalse(self.state("nap")["running"])  # (named like it, in its dir, but not `start nap`)
        self.assertIsNone(self.state("nap")["window"])
        self.assertFalse(self.state("serve")["running"])

    def test_not_inside_tmux(self):
        env = dict(self.env)
        del env["TMUX"]
        p = subprocess.run([sys.executable, BIN, "run", "--tmux", "nap"], cwd=self.proj, env=env, text=True,
                           capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 1)
        self.assertIn("not inside tmux", p.stderr)


@needs_engine
class ConceptScanTest(unittest.TestCase):
    """The root `start` file is how the human runs the app, not part of it: concepts never index it."""

    def test_root_start_left_out(self):
        root = os.path.realpath(tempfile.mkdtemp(prefix="aicrun-"))
        self.addCleanup(shutil.rmtree, root, True)
        os.makedirs(os.path.join(root, "sub"))

        def put(rel, text):
            with open(os.path.join(root, rel), "w") as f:
                f.write(text)

        put("app.py", "def main():\n    pass\n")
        put("sub/start", "echo sub\n")
        for text in (ARGC_FILE, PLAIN_FILE, "#!/bin/sh\necho x\n"):
            put("start", text)
            files = {u["file"] for u in concepts.scan(root).values()}
            self.assertNotIn("start", files)
            self.assertEqual(files, {"app.py", "sub/start"})
        put("start", "#!/usr/bin/env python3\ndef go():\n    pass\n")  # (a python program: code like any other)
        self.assertIn("start:go", concepts.scan(root))


class StartTemplateTest(unittest.TestCase):
    """The `start` worker template: no doc, selection or concept needed; the rules are in it."""

    def test_renders_without_docs(self):
        root = os.path.realpath(tempfile.mkdtemp(prefix="aicrun-"))
        self.addCleanup(shutil.rmtree, root, True)
        os.makedirs(os.path.join(root, ".aic"))  # (an aic project without any doc)
        r = prompts.render(root, None, "start")
        self.assertTrue(r["header"].startswith("[aic] Please write the start file for this app"))
        self.assertIn(prompts.START_RULES, r["body"])
        for rule in ("# @cmd <what it does>", "`# @meta require-tools x,y`", 'eval "$(start-tool extend)"',
                     'eval "$(argc --argc-eval "$0" "$@")"', "untagged `main()`", "`send NAME`", "never daemonise",
                     "stays plain", "build, install, create, run", "Never rename an existing command",
                     "Never put secrets", "argc --argc-export start", "clearly safe and end by themselves",
                     "Never run one that deploys, publishes, deletes or\n  changes data, or reaches another machine",
                     "Tell me which ones you didn't try"):
            self.assertIn(rule, r["body"])
        self.assertNotIn("try each command", r["header"])  # (it could deploy, delete or hang on a server)
        self.assertEqual(r["body"].count("argc --argc-export start"), 1)
        self.assertFalse(prompts.needs_doc(root, "start"))
        self.assertTrue(prompts.needs_doc(root, "build"))
        out = io.StringIO()
        with mock.patch.object(paths, "find_root", lambda *a: root), mock.patch("sys.stdout", out):
            self.assertEqual(cli.main(["render", "--prompt", "start", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue())["receipt"]["prompt"], "start")
        self.assertIn({"name": "start", "requires": []}, [{"name": t["name"], "requires": t.get("requires")}
                                                         for t in prompts.listing(root)])


if __name__ == "__main__":
    unittest.main()
