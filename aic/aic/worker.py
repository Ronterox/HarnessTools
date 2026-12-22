"""Worker-facing commands: init, sessions, attach, start, submit, hold, continue.

The human's words reach the worker as real user input, typed into the
worker's tmux pane (recorded by the hook from $TMUX_PANE). Claude Code queues
input typed while it is busy and absorbs it at the next tool boundary, so a
plain submit already redirects mid-turn. `--now` additionally presses Claude
Code's "send now" (ctrl+x ctrl+s), which interrupts the running tool.
"""
import contextlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import uuid

from . import docs, hook, paths, prompts, style, userstate

SKILLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills")
HOOK_EVENTS = ["SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse",
               "Stop", "Notification", "SessionEnd"]
HOOK_MATCHERS = {
    "PreToolUse": "Bash|Write|Edit|MultiEdit|NotebookEdit",
    "PostToolUse": "Write|Edit|MultiEdit",
}

BACKUPS = 5  # backups kept per doc (userstate backups/, outside the project): one per write grant
# Claude Code dialogs that would swallow typed keys (and Enter would answer them).
DIALOG = re.compile(r"(Do|Would) you (want|like) to|Esc to cancel|Tab to amend|❯ \d+\. ", re.I)
# a key in one of Claude Code's lines of them ("enter to select · esc to cancel"), and what tells a dialog's from another view's
KEY = re.compile(r"(?:hold )?\S+(?: \S)? to \w.*|\? for shortcuts", re.I)
CANCEL, RETURN = re.compile(r"esc to cancel|enter to (confirm|select)", re.I), re.compile(r"(esc|enter) to return", re.I)
RULE = re.compile(r"─{3}(.*─)?\s*\Z")  # over and under Claude Code's input box (over it: maybe with a title)


class WorkerError(Exception):
    pass


class Dialog(WorkerError):
    """aic can't type there now: `asks`, one line, is what the worker asks its human (`dialog`) or what else is in the
    way. Out of deliver(): and no key was typed yet, so it may be waited on."""

    def __init__(self, pane, asks, dialog=False):
        super().__init__(IN_DIALOG % pane if dialog else "%s (tmux pane %s); nothing was typed" % (asks, pane))
        self.pane, self.asks, self.dialog = pane, asks, dialog


class Sent(str):
    """What was sent, in words; `warning`: what the human should look at (None: nothing)."""
    warning = None


IN_DIALOG = "the worker is showing a dialog in %s (permission prompt?). Answer it there; aic never types into dialogs"
NO_BOX = "something aic does not know (no input box)"
AGENTS = "the worker shows its list of agents"
SUBAGENT = "the worker shows a subagent (@%s)"
OTHER = "the worker's window shows another session (%s)"
ELSEWHERE = "the worker shows another view than its own session"
DRAFT = "the worker's input box has text in it: send or clear it"
LEFT = "the worker's input box still holds a prompt that aic typed and did not send: clear it there, don't send it"
SCROLLED = "the worker's window is scrolled back (tmux copy mode; q leaves it)"
MODES = tuple("123456789")  # #{pane_in_mode}: how many modes it is in
MIXED = "the worker's input box does not hold exactly what aic typed (did you type there too?)"
_term = {"hold": False, "got": False, "parent": None}  # SIGTERM: held back now? came? who started this command


def stoppable():
    """SIGTERM from here on exits 143, but never halfway through a step (_uncut; a delivery from its first key on,
    which is finished and reported)."""
    def stop(*_):
        _term["got"] = True
        if not _term["hold"]:
            sys.exit(143)
    _term.update(hold=False, got=False, parent=os.getppid())
    signal.signal(signal.SIGTERM, stop)


def _wanted():
    """End as on SIGTERM when what started this command is gone (stoppable() ones: an editor that was killed never
    stops its waits)."""
    if _term["parent"] and os.getppid() != _term["parent"]:
        sys.exit(143)


@contextlib.contextmanager
def _uncut():
    _term["hold"] = True
    try:
        yield
    finally:
        _term["hold"] = False
        if _term["got"]:
            sys.exit(143)


# -- init ---------------------------------------------------------------------
def _ours(h):
    c = h.get("command") or ""
    return c.endswith("/aic hook") or c.endswith("/aic-hook")


# commands that run others, given at once or later: never allowed
_WRAP = re.compile(r"(?:env|sudo|doas|su|ssh|xargs|parallel|nohup|nice|ionice|time|timeout|setsid|stdbuf|watch|busybox"
                   r"|exec|eval|command|builtin|source|\.|find|[gmn]?awk|expect|script|screen|tmux|strace|ltrace|gdb"
                   r"|lldb|i?pdb|pudb|i[rp]b|pry|ipython|bpython|ptpython|code|bdb|runpy|timeit|c?profile|trace|ghci"
                   r"|jshell|iex|erl|utop|nix-shell)\Z", re.I)
# interpreters: a script (or `-m MODULE`) must follow. -> the options that may come before it, alone / with a value
_RUNS = tuple((re.compile(r"(?:%s)\Z" % n), re.compile(r"(?:%s)\Z" % (f or "(?!)")), v) for n, f, v in (
    (r"(?:ba|da|z|fi|k|mk|c|tc|a)?sh", r"-[eluvx]+|--(?:norc|noprofile|posix|login)", ("-o", "+o", "-O", "+O")),
    (r"python|pypy", r"-[bBdEIOPqRsSuvx]+|-[WX].+", ("-W", "-X")),
    (r"node(?:js)?|bun|deno|ts-node|tsx", r"--(?!eval|print)[\w-]+=.+", ("-r", "--require", "--import", "--loader")),
    (r"perl", r"-[tTUwWX]+|-[IM].+", ("-I",)),
    (r"ruby", r"-w|-[WIrC].+", ("-I", "-r", "-C")),
    (r"php|lua|luajit|tclsh|Rscript|R|julia|osascript|pwsh|powershell|scala|kotlin|groovy|clojure|clj|guile|racket"
     r"|ocaml|runghc|runhaskell|swift", "", ())))
# runners: what they run must be named, and is looked at in its turn (_INSIDE: after where it runs, a container or pod)
_RUNNER = {k: [x.split() for x in v.split("|")] for k, v in {
    "npx": "", "bunx": "", "uvx": "", "pnpx": "", "uv": "run|tool run", "npm": "exec|x", "pnpm": "exec|dlx",
    "yarn": "exec|dlx", "bun": "run|x", "deno": "run|eval|repl", "pipx": "run", "poetry": "run|shell",
    "pipenv": "run|shell", "pdm": "run", "hatch": "run|shell", "rye": "run", "conda": "run", "mamba": "run",
    "bundle": "exec", "direnv": "exec", "mise": "exec|x", "asdf": "exec", "coverage": "run", "go": "run",
    "docker": "run|exec|compose run|compose exec", "podman": "run|exec", "docker-compose": "run|exec",
    "kubectl": "exec|run", "oc": "exec|run"}.items()}
_INSIDE = ("docker", "podman", "docker-compose", "kubectl", "oc")


def _open_ended(words):
    """Why a command line starting with `words` could run anything at all, or None: it names what it runs."""
    rest = words[:]
    while rest and re.match(r"[A-Za-z_]\w*=", rest[0]):
        rest.pop(0)
    exe = re.sub(r"(?<=[a-zA-Z])[\d.]*(?:-dbg|-debug)?\Z", "", os.path.basename(rest.pop(0))) if rest else ""
    if not exe or exe.startswith("-") or _WRAP.match(exe):
        return "it would allow any command"
    if exe == "yarn" and rest[:1] == ["node"]:
        return _open_ended(rest)
    for sub in _RUNNER.get(exe, ()):
        if rest[:len(sub)] == sub or rest == sub[:len(rest)]:  # (or `sub` may still follow)
            rest = rest[len(sub):]
            if exe in _INSIDE and rest[:1] and not rest[0].startswith("-"):
                rest.pop(0)
            rest = rest[1:] if rest[:1] == ["--"] else rest
            if not rest or rest[0].startswith("-"):
                return "%s alone would allow any command; name what it runs, right after it" % " ".join(words)
            return _open_ended(rest)
    flags, valued = next(((f, v) for n, f, v in _RUNS if n.match(exe)), (None, None))
    if flags is None:
        return None
    while rest and (rest[0] in valued or flags.match(rest[0])):
        rest = rest[2:] if rest[0] in valued else rest[1:]
    if exe in ("python", "pypy") and rest[:1] == ["-m"] and rest[1:]:
        return _open_ended(rest[1:])
    if exe in ("node", "nodejs") and rest[:1] == ["--test"]:
        return None
    if not rest or rest[0][0] in "-+" or rest[0].startswith("/dev/"):
        return "%s alone would allow any code; name the script or module it runs, right after it" % exe
    return None


def allow_rule(cmd):
    """The permission rule that lets the worker run `cmd` (with any arguments) without asking."""
    words = cmd.split()
    why = "no command" if not words else \
        "shell metacharacters; give a plain command, like './start test'" \
        if re.search(r"[\x00-\x1f\x7f;&|<>$`\\\"'(){}\[\]*?!#]", cmd) else _open_ended(words)
    if why:
        raise WorkerError("init --allow %r: %s; nothing was changed" % (cmd, why))
    return "Bash(%s:*)" % " ".join(words)


def test_hint(root):
    """The `aic init` line that lets the worker run the project's own tests (./start test) unasked, or None."""
    from . import run
    try:
        lst = run.listing(root)
    except (run.RunError, OSError):
        return None
    if os.path.realpath(lst["dir"]) != os.path.realpath(root) or "test" not in [e["name"] for e in lst["commands"]]:
        return None
    s = paths.read_json(os.path.join(root, ".claude", "settings.local.json"), {})
    perms = s.get("permissions") if isinstance(s, dict) else None
    allowed = perms.get("allow") if isinstance(perms, dict) else None
    if isinstance(allowed, list) and allow_rule("./start test") in allowed:
        return None
    return "aic init --allow './start test'"


def init(root, bin_path, allow=()):
    rules = [allow_rule(c) for c in allow]  # (refused before anything is written)
    d = paths.aic_dir(root)
    for sub in ("sessions", "workers"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    paths.write_text(os.path.join(d, ".gitignore"), "*\n")
    settings_path = os.path.join(root, ".claude", "settings.local.json")
    settings = {}
    if os.path.exists(settings_path):
        try:
            with open(settings_path, encoding="utf-8") as f:
                settings = json.load(f)
        except ValueError as e:
            raise WorkerError("%s is not valid JSON (%s); fix it, then rerun init" % (settings_path, e))
        if not isinstance(settings, dict):
            raise WorkerError("%s is not a JSON object" % settings_path)
        paths.write_text(settings_path + ".aic-backup", paths.read_text(settings_path))
    if rules:
        perms = settings.setdefault("permissions", {})
        allowed = perms.setdefault("allow", []) if isinstance(perms, dict) else None
        if not isinstance(allowed, list):
            raise WorkerError("permissions.allow in %s is not a list; fix it, then rerun init" % settings_path)
        allowed += [r for r in dict.fromkeys(rules) if r not in allowed]
    hooks = settings.setdefault("hooks", {})
    cmd = "%s-hook" % bin_path

    for ev in HOOK_EVENTS:
        groups = [g for g in hooks.get(ev, []) if not any(_ours(h) for h in g.get("hooks", []))]
        entry = {"hooks": [{"type": "command", "command": cmd, "timeout": 10}]}
        if ev in HOOK_MATCHERS:
            entry["matcher"] = HOOK_MATCHERS[ev]
        groups.append(entry)
        hooks[ev] = groups
    # Drop legacy PostToolUseFailure entries installed by earlier versions of aic.
    if "PostToolUseFailure" in hooks:
        kept = [g for g in hooks["PostToolUseFailure"] if not any(_ours(h) for h in g.get("hooks", []))]
        if kept:
            hooks["PostToolUseFailure"] = kept
        else:
            del hooks["PostToolUseFailure"]
    paths.write_text(settings_path, json.dumps(settings, indent=2) + "\n")
    return settings_path


def install_skill(root, bin_path, name="aic-prompts"):
    """Copy aic's skill `name` into the project's .claude/skills/ (where the
    worker finds it as /<name>), with `{AIC}` = the aic executable."""
    text = paths.read_text(os.path.join(SKILLS, name, "SKILL.md"))
    if not text:
        raise WorkerError("no skill %r in %s" % (name, SKILLS))
    dst = os.path.join(root, ".claude", "skills", name, "SKILL.md")
    paths.write_text(dst, text.replace("{AIC}", bin_path))
    return dst


# -- sessions -----------------------------------------------------------------
def _title(transcript):
    """Last ai-title (or first prompt) from the tail/head of a transcript."""
    if not transcript or not os.path.exists(transcript):
        return ""
    title = ""
    try:
        with open(transcript, "rb") as f:
            f.seek(max(0, os.path.getsize(transcript) - 200000))
            for raw in f:
                if b'"ai-title"' in raw:
                    try:
                        title = json.loads(raw).get("aiTitle") or title
                    except ValueError:
                        pass
    except OSError:
        pass
    return title


def sessions(root):
    att = paths.attached(root)
    pin = paths.pinned(root) and paths.canonical(root, paths.pinned(root))
    seen, out = set(), []
    for w in paths.workers(root):
        seen.add(w["session_id"])
        out.append({"session_id": w["session_id"], "updated": w.get("updated", 0),
                    "state": w.get("state"), "pane": w.get("pane"),
                    "title": _title(w.get("transcript_path")), "reachable": reachable(w)})
    for t in paths.transcript_sessions(root):
        if t["session_id"] not in seen:
            out.append({"session_id": t["session_id"], "updated": t["updated"], "state": None,
                        "pane": None, "title": _title(t["transcript_path"]), "reachable": False})
    out.sort(key=lambda s: s["updated"], reverse=True)
    for s in out:
        s["attached"] = s["session_id"] == att
        s["pinned"] = s["session_id"] == pin
    return out


def attach(root, sid):
    p = os.path.join(paths.aic_dir(root), "current")
    if sid in (None, "auto", "--auto"):
        if os.path.exists(p):
            os.unlink(p)
        return paths.attached(root)
    sid = paths.canonical(root, sid)
    paths.write_text(p, sid + "\n")
    return sid


# -- start --------------------------------------------------------------------
START_WAIT = 30  # seconds a new worker has to report through its hook
# What a claude that has just started may ask before it works. aic never answers: it says where to.
LOGIN = re.compile(r"Select login method|Not logged in|run /login", re.I)
ASKS = ((re.compile(r"Trust this folder|Do you trust|trust the files"), "whether you trust this folder"),
        (LOGIN, "you to log in"),
        (re.compile(DIALOG.pattern + "|Enter to confirm", re.I), "a question"))


def live(root):
    """The records of the workers whose Claude Code still runs, the one auto-attach prefers first."""
    out = {}
    for w in paths.workers(root):  # (newest first: of two records of one process, it is in the newer session now)
        if w.get("state") != "ended" and w.get("tty") and paths.tty(w.get("pid")) == w["tty"]:
            out.setdefault(w["pid"], w)
    return sorted(out.values(), key=paths._auto_key, reverse=True)


def reachable(w):
    """Its Claude Code runs, and the process that shows it is in the tmux pane aic knows: a prompt can be sent to it."""
    tty = w.get("pane_tty") or w.get("tty")
    return bool(w.get("pane") and w.get("state") != "ended" and tty
                and paths.tty(w.get("pane_pid") or w.get("pid")) == tty and paths.tty(w.get("pid")) == w.get("tty"))


def _unrecorded(root):
    """(pid, tty) of a claude in a terminal at the project root that never reported to aic (it waits at a
    prompt, or it started before `aic init`), or None."""
    known, here = {w.get(k) for w in paths.workers(root) for k in ("pid", "pane_pid")}, os.path.realpath(root)
    for pid in (int(p) for p in (os.listdir("/proc") if os.path.isdir("/proc") else []) if p.isdigit()):
        try:
            if pid in known or os.readlink("/proc/%d/cwd" % pid) != here:
                continue
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                argv = f.read().decode("utf-8", "replace").split("\0")
        except OSError:
            continue
        tty = paths.tty(pid)  # (a `claude -p` of aic's has a pipe there)
        if tty and not {"-p", "--print"} & set(argv) \
                and any({"claude", "claude-code"} & set(a.split("/")) for a in argv[:2]):
            return pid, tty
    return None


def _hooked(root):
    for name in ("settings.local.json", "settings.json"):
        try:
            groups = paths.read_json(os.path.join(root, ".claude", name), {})["hooks"]["SessionStart"]
            if any(_ours(h) for g in groups for h in g["hooks"]):
                return True
        except (KeyError, TypeError, AttributeError):
            pass
    return False


def _worker_cmd():
    """The argv that starts a worker: `worker_cmd` of the user's own $XDG_CONFIG_HOME/aic/settings.json, default
    `claude`. Never the project's: it is a command to run, and a project can come from anywhere."""
    from . import readers
    p = os.path.join(os.path.dirname(readers.user_dir()), "settings.json")
    s = paths.read_json(p, {})
    cmd = s.get("worker_cmd", "claude") if isinstance(s, dict) else "claude"
    try:
        words = shlex.split(cmd) if isinstance(cmd, str) else []
    except ValueError:
        words = []
    if not words:
        raise WorkerError("worker_cmd in %s is not a command line: %r" % (p, cmd))
    exe = shutil.which(os.path.expanduser(words[0]))
    if not exe:
        raise WorkerError("`%s` not found on PATH: install Claude Code, or set worker_cmd in %s" % (words[0], p))
    return [os.path.abspath(exe)] + words[1:]


def _who(pid):
    """[pid, when it started]: a process, told apart from a later one with its pid."""
    return [pid, (paths.proc_stat(pid) or [None] * 20)[19]]


def _alive(who):
    return who[1] is not None and _who(who[0]) == who


def _starting(root):
    """The claudes `aic start` launched and has not handed to a caller yet: {sid, pane, socket, where, cmd,
    claude: its process, by: the `aic start` waiting for it}. Only those still running and never prompted (the
    human took one up on their own: it is a worker like any other)."""
    out = []
    for p in userstate.read_json(userstate.path(root, "start", "new.json")) or []:
        w = paths.worker(root, p["sid"])
        if _alive(p["claude"]) and not os.path.exists(userstate.path(root, "turns", p["sid"] + ".json")) \
                and not (isinstance(w, dict) and w.get("state") == "ended"):
            out.append(p)
    return out


def _remember(root, starting):
    with contextlib.suppress(OSError):  # (a state dir we can't write: a later call finds it by _unrecorded)
        userstate.write_json(userstate.path(root, "start", "new.json"), starting)


def _launch(root, new):
    """A new claude in a detached tmux window (a detached session outside tmux) -> its _starting entry."""
    if not _hooked(root):
        raise WorkerError("aic's hooks are not in this project's .claude/settings.local.json: run `aic init` in %s, "
                          "then try again" % root)
    other = None if new else _unrecorded(root)
    if other:
        raise WorkerError("claude already runs here (pid %d on %s) but has not reported to aic: answer what it asks "
                          "there, or restart it so it loads aic's hooks" % other)
    cmd, sid = _worker_cmd(), str(uuid.uuid4())
    if not shutil.which("tmux"):
        raise WorkerError("tmux not found on PATH: aic needs it to reach a worker; install it")
    # (-c is a tmux format: # doubled)
    what = ["-P", "-F", "#{pane_id} #{window_id} #{pane_pid} #{socket_path}", "-n", "claude", "-c",
            root.replace("#", "##"), "--"] + cmd + ["--session-id", sid]
    if os.environ.get("TMUX"):
        out = _tmux("new-window", "-d", *what)
    else:
        name = "aic-%s-%s" % (re.sub(r"[^\w-]", "_", os.path.basename(root)), sid[:4])
        out = _tmux("new-session", "-d", "-s", name, "-x", "200", "-y", "50", *what)
    pane, window, pid, sock = out.strip().split(" ", 3)
    return {"sid": sid, "pane": pane, "socket": sock, "claude": _who(int(pid)), "by": _who(os.getpid()),
            "cmd": shlex.join(cmd),
            "where": "tmux window %s" % window if os.environ.get("TMUX") else "`tmux attach -t %s`" % name}


def _place(pane, sock):
    """Where `pane` is: {socket: its server's, window, here: the caller is in that server, attach: the command that
    goes there from outside}. WorkerError: gone."""
    try:
        out = _tmux("display-message", "-p", "-t", pane, "#{window_id} #{socket_path} #{session_name}", socket=sock)
        window, real, session = out.rstrip("\n").split(" ", 2)
    except (WorkerError, ValueError):
        raise WorkerError("worker pane %s is gone" % pane)
    mine = (os.environ.get("TMUX") or "").split(",")[0]
    default = os.path.join(os.environ.get("TMUX_TMPDIR") or "/tmp", "tmux-%d" % os.getuid(), "default")
    server = "" if os.path.realpath(default) == os.path.realpath(real) else "-S %s " % shlex.quote(real)
    return {"socket": real, "window": window, "here": bool(mine) and os.path.realpath(mine) == os.path.realpath(real),
            "attach": "tmux %sattach -t %s" % (server, shlex.quote("%s:%s" % (session, window)))}


def _opened(root):
    """The claude the human opened here that has not reported to aic, as a _starting entry with no `sid` and no `by`;
    None: there is none, or it is not in a tmux pane (what it shows can't be seen)."""
    pid, tty = _unrecorded(root) or (None, None)
    if not pid:
        return None
    try:
        with open("/proc/%d/environ" % pid, "rb") as f:
            env = dict(x.split("=", 1) for x in f.read().decode("utf-8", "replace").split("\0") if "=" in x)
        pane, sock = env["TMUX_PANE"], env["TMUX"].split(",")[0]
        if _tmux("display-message", "-p", "-t", pane, "#{pane_tty}", socket=sock).strip() != tty:
            return None  # (a terminal inside that pane, like an editor's)
        at = _place(pane, sock)
    except (OSError, KeyError, WorkerError):
        return None
    return {"sid": None, "pane": pane, "socket": sock, "claude": _who(pid),
            "where": "tmux window %s" % at["window"] if at["here"] else "`%s`" % at["attach"]}


def _asked(root, p):
    """The claude `p` now -> (its worker record once it reported, what it asks or None, its input box or None)."""
    w = paths.worker(root, p["sid"]) if p["sid"] else next(
        (x for x in paths.workers(root) if p["claude"][0] in (x.get("pid"), x.get("pane_pid")) and x.get("state") != "ended"), None)
    w = w if isinstance(w, dict) and w.get("pid") and w.get("pane") else None
    lines, box = _screen(p["pane"], p["socket"])
    text = "\n".join(lines)
    could = ((LOGIN, "you to log in"),) if w or box else ASKS
    return w, next((a for rx, a in could if rx.search(text)), None), box


def _ready(root, p, waiting):
    """Wait until the claude `p` has reported and shows its input box -> its worker record. What it asks
    meanwhile is an error, or, with `waiting`, told to it and waited on."""
    end, said, seen = time.time() + START_WAIT, None, None
    who = "the new claude" if p["sid"] else "the claude you opened"
    while True:
        if waiting:
            _wanted()
        try:
            w, asks, box = _asked(root, p)
        except WorkerError:
            raise WorkerError("claude exited right after it started: run `%s` in %s to see why" % (p["cmd"], root)
                              if p["sid"] else "the claude you opened has ended; try again")
        if asks and asks != seen:  # (a half-drawn screen can look like a question: look twice)
            seen = asks
        elif asks:
            if not waiting:
                raise WorkerError("%s asks %s: answer it in %s, then try again" % (who, asks, p["where"]))
            if asks != said:
                waiting(dict({"waiting": "%s asks %s" % (who, asks), "where": p["where"], "pane": p["pane"]},
                             **({"session_id": p["sid"]} if p["sid"] else {})))
            said, end = asks, time.time() + START_WAIT  # (the human's time is not claude's)
        else:
            seen, late = None, time.time() >= end
            if w and (late or box):
                return w
            if late:
                raise WorkerError("claude started but aic's hook did not report in %d s: look at it in %s (`aic init` "
                                  "reinstalls the hooks)" % (START_WAIT, p["where"]))
        time.sleep(0.2)


def start(root, new=False, waiting=None):
    """Attach to the project's live worker; when there is none, start one first. `new`: start one more, which is
    attached only when nothing live was. The lock covers choosing and launching, not the wait for the new claude:
    a second call at once finds it written down and waits for the same one, and so does a later call when this one
    failed or was stopped. `waiting`: called with what the new claude asks, which is then waited on; so is one the
    human opened that still asks something.
    -> {session_id, started, pane, where: how to see a new one (else None), notice: one line for the human (else
    None)}"""
    lock = os.path.join(paths.aic_dir(root), "start")
    with paths.locked(lock):
        starting, att, p = _starting(root), paths.attached(root), None
        ours = [x["sid"] for x in starting]
        found = [x for x in live(root) if x["session_id"] not in ours and reachable(x)]
        w = None if new else next((x for x in found if x["session_id"] == att), found[0] if found else None)
        if w is None:
            if new and att in [x["session_id"] for x in found] and not paths.pinned(root):
                attach(root, att)  # (auto-attach would go to the newest)
            p = next((x for x in starting if not (new and _alive(x["by"]))), None)
            if p is None and waiting and not new and _hooked(root):
                mine = _opened(root)
                with contextlib.suppress(WorkerError):
                    p = mine if mine and _asked(root, mine)[1] else None  # (not at a question: it may never report)
            if p is None or p["sid"]:
                with _uncut():  # (launched and written down, or neither)
                    if p is None:
                        p = _launch(root, new)
                        starting.append(p)
                    if not _alive(p["by"]):
                        p["by"] = _who(os.getpid())
                    _remember(root, starting)
    if p:
        w = _ready(root, p, waiting)
    sid, started = w["session_id"], False
    with paths.locked(lock):
        if p and p["sid"]:
            starting = _starting(root)
            left = next((x for x in starting if x["sid"] == sid), None)
            # (this call has it, or the one that had it is gone; else that one says it started it)
            started = p["by"] == _who(os.getpid()) or bool(left) and not _alive(left["by"])
            if started:
                if waiting:
                    _wanted()
                _term["hold"] = True  # (it is the caller's now: say so)
                _remember(root, [x for x in starting if x["sid"] != sid])
        att = paths.attached(root)
        if att != sid and not (new and att in [x["session_id"] for x in live(root)]):
            attach(root, sid)
    s = paths.read_json(prompts.settings_path(root), {})
    notice = "worker_cmd in .aic/settings.json is ignored: only your own $XDG_CONFIG_HOME/aic/settings.json (default " \
        "~/.config) sets it" if isinstance(s, dict) and "worker_cmd" in s else None
    return {"session_id": sid, "started": started, "pane": w.get("pane"), "where": p["where"] if started else None,
            "notice": notice}


def show(root, sid=None):
    """Bring the human's tmux client to a worker's window: `sid`, else a claude that has just started (`aic start`'s,
    or the human's own) and asks something, else a worker that does, else the attached one. No key is typed. -> one
    line: done, or how to get there from here."""
    def asks(x):
        with contextlib.suppress(WorkerError):
            if "sid" in x:
                return _asked(root, x)[1]
            # (the screen, not the state "asking": that lags at both ends, and AskUserQuestion never sets it)
            return x.get("pane") and _question(*_screen(x["pane"], x.get("tmux_socket")))
    sid = sid and paths.canonical(root, sid)
    found, starting = [x for x in live(root) if sid or not paths.background(x)], _starting(root)
    if not sid and not starting:  # (one of `starting` has not reported either)
        starting = [x for x in [_opened(root)] if x]
    want = sid or paths.attached(root)
    new = next((x for x in starting if (x["sid"] == sid if sid else asks(x))), None)
    w = None if new else next((x for x in found if not sid and asks(x)), None) or next(
        (x for x in found if x["session_id"] == want), None)
    if not (w or new or sid):
        new = next(iter(starting), None)
    if not (w or new):
        raise WorkerError("session %s is not running" % name(root, want) if want else
                          "no worker runs here; `aic start` starts one")
    pane, sock = (new["pane"], new["socket"]) if new else (w.get("pane"), w.get("tmux_socket"))
    if not pane:
        raise WorkerError("session %s is not in tmux (it is on %s): aic can't bring you there" % (
            name(root, w["session_id"]), w["tty"]))
    at = _place(pane, sock)
    title = name(root, w["session_id"]) if w else "the new claude" if new["sid"] else "the claude you opened"
    if at["here"]:
        with contextlib.suppress(WorkerError):  # (nobody looks at this tmux session now)
            _tmux("switch-client", "-t", pane, socket=at["socket"])  # (in the caller's client)
            return "showing %s (tmux window %s)" % (title, at["window"])
    return "%s is in %s: `%s`" % (title, "another tmux server; from a terminal outside this one"
                                  if os.environ.get("TMUX") and not at["here"] else "tmux", at["attach"])


def status(root):
    sid = paths.attached(root)
    sdir = paths.session_dir(root, sid) if sid else None
    w = paths.worker(root, sid) if sid else None
    from . import concepts
    from .compiler import compiling
    return {
        "root": root, "session_id": sid, "dir": sdir, "worker": w,
        "pinned": paths.pinned(root) is not None,
        "hold": bool(sdir and os.path.exists(os.path.join(sdir, "hold"))),
        "compiling": bool(sdir and os.path.isdir(sdir) and compiling(sdir)) or concepts.compiling(root),
        "watching": paths.watching(root) is not None,
        "grant": hook.load_grant(root, sid) if sid else None,  # the doc the worker may write (active or waiting)
        # where grants and backups are; a worker's hook that used another one (another XDG_STATE_HOME) splits them
        "state_dir": userstate.base(),
        "state_mismatch": isinstance(w, dict) and isinstance(w.get("state_dir"), str)
        and w["state_dir"] != userstate.base(),
    }


# -- delivery -----------------------------------------------------------------
def _tmux(*args, input=None, socket=None):
    """tmux on the worker's own server (`socket` from the hook) when known,
    never whatever server the caller happens to be in."""
    cmd = ["tmux"] + (["-S", socket] if socket else []) + list(args)
    try:
        p = subprocess.run(cmd, input=input, capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired as e:
        raise WorkerError("tmux %s did not answer in 10 s" % args[0]) from e
    if p.returncode != 0:
        raise WorkerError("tmux %s failed: %s" % (args[0], p.stderr.strip()))
    return p.stdout


def verify_pane(w):
    """The pane must still be the live Claude Code TUI of this session: its
    process alive, owning the pane's terminal, and in the foreground. Anything
    else (Claude exited back to a shell, a `claude -p` inside an editor's
    terminal, a reused pane) and typing there could run text as commands."""
    pane = w.get("pane")
    if not pane:
        raise WorkerError("worker pane unknown (or the session ended): run the worker inside tmux "
                          "in a project with `aic init` hooks")
    try:
        pane_tty = _tmux("display-message", "-p", "-t", pane, "#{pane_tty}", socket=w.get("tmux_socket")).strip()
    except WorkerError:
        raise WorkerError("worker pane %s is gone" % pane)
    pid = w.get("pane_pid") or w.get("pid")  # (a session moved to another process: the one that shows it there)
    st = paths.proc_stat(pid) if pid else None
    if not st:
        raise WorkerError("worker process not found (it exited?); refusing to type into %s" % pane)
    if paths.tty(pid) != pane_tty:
        raise WorkerError("worker (pid %s) does not own pane %s's terminal; refusing to type" % (pid, pane))
    if st[2] != st[5]:  # pgrp != the terminal's foreground pgrp
        raise WorkerError("worker (pid %s) is not in the foreground of %s; refusing to type" % (pid, pane))
    return pane


_ESC = re.compile(r"\x1b\[([\d;:]*)m|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[^@-~]*[@-~]|\x1b[()].|[\x0e\x0f]|(\n)"
                  r"|([^\x1b\n\x0e\x0f]+)")


def _faint(codes, faint):
    """The state (dim, grey, inverse) after the SGR `codes`: its placeholders and hints are dim or grey."""
    dim, grey, inv = faint
    n = [int(c or 0) for c in re.split("[;:]", codes)]
    while n:
        c = n.pop(0)
        if c in (38, 48, 58):
            size = 1 if n[:1] == [5] else 3 if n[:1] == [2] else 0
            v, n = n[1:1 + size], n[1 + size:]
            if c == 38:
                grey = size == 1 and v[:1] and (v[0] == 8 or 240 <= v[0] <= 250) or \
                    len(v) == 3 and max(v) - min(v) <= 12 and 80 <= v[0] <= 190
        elif c == 0:
            dim = grey = inv = False
        elif c in (2, 22):
            dim = c == 2
        elif c in (7, 27):
            inv = c == 7
        elif 30 <= c <= 39 or 90 <= c <= 97:
            grey = c == 90
    return dim, bool(grey), inv


def _rows(text):
    """The lines of `text` (capture-pane -e) -> [(all of it, only what is neither dim nor grey)]."""
    rows, row, state = [], [], (False, False, False)
    for m in _ESC.finditer(text + ("" if text.endswith("\n") else "\n")):
        if m.group(1) is not None:
            state = _faint(m.group(1), state)
        elif m.group(3):
            row.append((m.group(3), state[0] or state[1], state[2]))
        elif m.group(2):
            # (the cursor stands on a placeholder's first character: inverse, the rest of it dim)
            keep = [t for i, (t, faint, inv) in enumerate(row) if not faint and not (
                inv and len(t) == 1 and row[i + 1:] and row[i + 1][1])]
            rows.append(("".join(t for t, _, _ in row), "".join(keep)))
            row = []
    return rows


def _squash(s):
    """`s` to compare with what a screen shows of it: without white space (it wraps) and marks tmux may drop."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFC", s) if not c.isspace()
                   and unicodedata.category(c) not in ("Cc", "Cf", "Mn"))


def _screen(pane, socket=None):
    """-> (its lines that are not blank, Claude Code's input box: {text: what was typed in it (_squash; not a dim
    placeholder), empty, view: None in the worker's own session, else what is shown instead}; None: there is none)."""
    rows = _rows(_tmux("capture-pane", "-p", "-e", "-t", pane, socket=socket))
    # (it draws its prompt as "❯" + NO-BREAK SPACE)
    return [p.replace("\u00a0", " ") for p, _ in rows if p.strip()], _box(rows)


def _keys(line):
    """The keys that `line` under the input box names, when it is one of Claude Code's own lines of them (all of it, or
    after the mode: "⏵⏵ accept edits · enter to return"); else none: a status line can say anything."""
    segs = line.strip().split(" · ")
    if re.match(r"⏵⏵|⏸", segs[0]):
        segs.pop(0)
    return segs if all(KEY.fullmatch(x) for x in segs) else []


def _box(rows):
    """The input box: `❯` at the left edge between the last two rules, only status lines under them. A dialog takes its
    place; the list of agents has one like it, which starts a new session."""
    a, b = ([None, None] + [i for i, (p, _) in enumerate(rows) if RULE.match(p)])[-2:]
    inside = rows[a + 1:b] if a is not None else []
    under = "\n".join(p.replace("\u00a0", " ") for p, _ in rows[b + 1:]) if inside else ""
    keys = [k for l in under.split("\n") for k in _keys(l)]
    # (a `❯` under it is on an option, but for the list of subagents; words alone tell nothing: a status line's)
    if not inside or not inside[0][0].startswith("❯") or re.search(r"(?m)^\s*❯ (?![●◯] )\S", under) \
            or any(CANCEL.fullmatch(k) for k in keys):
        return None
    text = _squash("\n".join(t for _, t in inside))
    text = text[1:] if text.startswith("❯") else text
    # (a subagent's: its box says whom it writes to until something is typed, and in the list of agents under the box the
    # `●` is on it, not on `main`)
    hint = None if text else re.fullmatch(r"Message @(\S+)…", " ".join(" ".join(p for p, _ in inside)[1:].split()))
    agents = re.findall(r"(?m)^([❯ ]) ([●◯]) (.+?)(?=  |\s*$)", under)
    listed = any(dot == "◯" and n == "main" for _, dot, n in agents)
    on = next((n for cur, dot, n in agents if dot == "●" and n != "main" and (cur == "❯" or listed)), None)
    view = None
    if inside[0][0][1:2] != "\u00a0":
        view = AGENTS
    elif hint or on:
        view = SUBAGENT % " ".join(style.printable(hint.group(1) if hint else on).split())
    elif any(RETURN.fullmatch(k) for k in keys):
        view = ELSEWHERE
    # (a blank line in it is a draft too: a line break)
    title = re.match(r"─{3,} (.+?) ─+\s*\Z", rows[a][0])
    return {"text": text, "empty": not text and all(p.strip() for p, _ in inside), "view": view,
            "title": title.group(1) if title else None}


def _question(lines, box):
    """What the dialog at the bottom of the screen asks, in one line; None: there is no dialog (what the worker says
    over its input box is not one), or none that aic knows."""
    if box or not DIALOG.search("\n".join(lines[-12:])):
        return None
    lines = [l.strip(" │┃|") for l in lines]
    top = next((i for i in reversed(range(len(lines))) if re.match(r"❯ \S", lines[i])), len(lines))  # (chosen option)
    if top < len(lines) and re.match(r"❯ \d", lines[top]):
        top = next((i for i in range(top, -1, -1) if re.match(r"(❯ )?1\. ", lines[i])), top)  # (the first one)
    q = next((i for i in range(top - 1, max(top - 9, -1), -1) if "?" in lines[i]), None)
    if q is None:
        return "a question"
    said = lines[q]
    if re.match(r"(Do|Would) you (want|like) to (proceed|continue)\?", said):  # (what: its title and command)
        rule = next((i for i in range(q - 1, -1, -1) if RULE.match(lines[i])), None)
        block = lines[rule + 1:q] if rule is not None else []
        inner = next((i for i, l in enumerate(block) if l.startswith("╌╌╌")), 0)  # (the command is under one)
        said = ": ".join(block[:1] + block[inner + 1:inner + 2]) or said
    return " ".join(style.printable(said).split())[:200]


def _names(w):
    """What Claude Code may call the session of record `w` over its input box. Only for one that moved to the
    background: its window is then a view, that shows any session its human opens there."""
    if not w.get("current"):
        return ()
    out, path = set(), w.get("transcript_path")
    for raw in (paths._part(path, 1 << 16) + b"\n" + paths._part(path, 200000, True)).split(b"\n"):
        if b'"ai-title"' in raw or b'"agent-name"' in raw or b'"custom-title"' in raw:
            with contextlib.suppress(ValueError):
                r = json.loads(raw)
                out |= {r[k] for k in ("aiTitle", "agentName", "customTitle") if isinstance(r.get(k), str)}
    return tuple(_squash(n) for n in out)


def _no_dialog(w):
    """The worker's pane, verified, when aic can type into it now; else Dialog."""
    pane = verify_pane(w)
    _check_screen(pane, socket=w.get("tmux_socket"), names=_names(w))
    return pane


def _check_screen(pane, header=None, body=None, wait=1.5, socket=None, names=()):
    """The worker's own input box is on the screen (so no dialog is) and it is
    empty, or holds exactly the `header` aic typed and the `body` it pasted.
    Positive evidence before every keystroke batch; polls briefly so a slow
    redraw isn't mistaken for failure. Else Dialog: nothing more is typed.
    `names`: the session's, when the window may show another one (_names)."""
    want = re.escape(_squash(header or ""))
    if body:  # (folded, as every paste of 3 newlines or more is; or, should it not be, as it is)
        want += r"(?:\[Pastedtext#\d+(?:\+\d+lines?)?\]|%s)" % re.escape(_squash(body))
    end, seen = time.time() + wait, None
    while True:
        asks = None
        # (keys sent to a pane in copy mode go to that mode; with no client attached, tmux next-3.7 even dies of it)
        if (_tmux("display-message", "-p", "-t", pane, "#{pane_in_mode}", socket=socket) or "").strip() in MODES:
            why = SCROLLED
        else:
            lines, box = _screen(pane, socket)
            asks = _question(lines, box)
            title = _squash(box["title"] or "").rstrip("…") if box and names else ""
            why = asks or NO_BOX if not box else box["view"] or (
                OTHER % style.printable(box["title"]) if title and not any(n.startswith(title) for n in names) else
                None if (re.fullmatch(want, box["text"]) if header else box["empty"]) else MIXED if header else
                LEFT if box["text"].startswith("[aic]") else DRAFT)
        if not why:
            return
        if asks and asks == seen or time.time() >= end:  # (a dialog: seen twice, not a half-drawn screen)
            raise Dialog(pane, why, bool(asks))
        seen = asks
        time.sleep(0.2)


def paste_text(body):
    """What is pasted under the header. Claude Code marks a paste as
    <pasted_content> (data) only from 3 newlines on (or ~800 characters):
    shorter ones are inlined as if typed. Blank lines around the body make
    every body a paste, so it is never read as the human's own words."""
    return "\n\n" + body + "\n"


def deliver(root, sid, header, body=None, now=False):
    """Type `header` into the worker's prompt as the human, paste `body` under it,
    and press Enter. The header is typed (not pasted) on purpose: Claude Code
    marks pasted text as untrusted data, so the human's own typed words are what
    ask the worker to act on the pasted spec/diff. Headers carry no digits:
    if a dialog appeared mid-delivery, digits could pick its options.
    Only into an empty box, and Enter only when the box holds that and nothing
    else. After Enter it counts as sent, whatever happens: -> Sent, the pane."""
    w = paths.worker(root, sid) or {}
    pane = Sent(_no_dialog(w))
    sock = w.get("tmux_socket")
    header = " ".join(header.split())
    names = _names(w)
    size = os.path.getsize(w["transcript_path"]) if w.get("transcript_path") and os.path.exists(w["transcript_path"]) else 0
    _wanted()
    _term["hold"] = True  # (from the first key on it is finished)
    try:
        # tmux reads an argument's trailing `;` as a command separator: escape it
        _tmux("send-keys", "-t", pane, "-l", header[:-1] + "\\;" if header.endswith(";") else header, socket=sock)
        time.sleep(0.2)
        _check_screen(pane, header, wait=5, socket=sock, names=names)
        if body:
            _tmux("load-buffer", "-b", "aic", "-", input=paste_text(body), socket=sock)
            _tmux("paste-buffer", "-p", "-d", "-b", "aic", "-t", pane, socket=sock)
        time.sleep(0.3)  # let the TUI absorb the input before submitting it
        _check_screen(pane, header, body, wait=5, socket=sock, names=names)
    except Dialog as e:  # (keys were typed: this send is over, never waited on or typed again)
        raise WorkerError("%s, while aic was typing in %s: the prompt was not sent. Clear what is left of it in the "
                          "worker's input box, then send it again" % (
                              "the worker showed a dialog" if e.dialog else e.asks, pane))
    try:
        _tmux("send-keys", "-t", pane, "Enter", socket=sock)
    except WorkerError as e:
        if not isinstance(e.__cause__, subprocess.TimeoutExpired):  # (else it may have gone through)
            raise
    if now:
        try:
            time.sleep(0.3)
            _check_screen(pane, socket=sock, names=names)
            _tmux("send-keys", "-t", pane, "C-x", "C-s", socket=sock)
        except WorkerError as e:
            pane.warning = "sent, but the running tool was not interrupted: %s" % (
                "the worker shows a dialog" if getattr(e, "dialog", False) else getattr(e, "asks", None) or e)
    if not _confirm(w.get("transcript_path"), size, header):
        pane.warning = "sent, but not confirmed: look at the worker"
    return pane


def _confirm(transcript, offset, header, timeout=5.0):
    """True once the worker's transcript shows our message (sent or queued)."""
    if not transcript:
        return True  # nothing to check against
    needle = json.dumps(header[:60], ensure_ascii=False)[1:-1]
    end = time.time() + timeout
    while time.time() < end:
        try:
            with open(transcript, encoding="utf-8") as f:
                f.seek(offset)
                if needle in f.read():
                    return True
        except OSError:
            pass
        time.sleep(0.2)
    return False


# -- submit / hold / continue -------------------------------------------------
def _human_edits_since(sdir, seq):
    """Where the human's edits are *now* (touched.json follows later shifts),
    falling back to the line numbers at the time of the edit."""
    touched = paths.read_json(os.path.join(sdir, "touched.json"), {}) or {}
    out = []
    for e in paths.read_jsonl(os.path.join(sdir, "trace.jsonl")):
        if e.get("kind") != "human" or e.get("seq", 0) <= seq:
            continue
        now = [r for r in touched.get(e.get("file"), []) if isinstance(r, dict) and r.get("event") == e.get("id")]
        if now:
            out += ["%s:%d-%d" % (e["file"], r["start"], r["end"]) for r in now]
            continue
        for h in e.get("hunks") or []:
            if isinstance(h, dict) and isinstance(h.get("start"), int):
                end = h["start"] + max(h.get("count") or 1, 1) - 1
                out.append("%s:%d-%d" % (e.get("file"), h["start"], end))
    return out


def name(root, sid):
    """Session `sid` for a person: its title, else the start of its id."""
    return " ".join(_title(paths.transcript_path(root, sid)).split()) or sid[:8]


def _own_ids(root, receipt):
    """`receipt` with aic's id for each session in it (it may be from before one went on under a new id)."""
    def own(d, *keys):
        return dict(d, **{k: paths.canonical(root, d[k]) for k in keys if isinstance(d.get(k), str)})
    r = own(receipt, "sid", "seq_of")
    if isinstance(r.get("back"), dict):
        r["back"] = own(r["back"], "sid")
    return r


def target(root, receipt):
    """The session a rendered prompt goes to: the one it was written for (the receipt's `sid`: the human may have
    picked another), whatever is attached now. WorkerError when it does not run, or did not make the change it is
    asked to put back. None: a receipt without `sid` (an older editor's)."""
    receipt = _own_ids(root, receipt)
    sid, back = receipt.get("sid"), receipt.get("back")
    if (back is not None or receipt.get("prompt") == "putback") and not (
            isinstance(back, dict) and isinstance(back.get("sid"), str) and "sid" in receipt):
        raise WorkerError("this asks to put a change back but not which session made it: nothing was sent; render "
                          "it again")
    if "sid" not in receipt:
        return None
    if sid is None:
        raise WorkerError("written before there was a session: nothing was sent; choose the session it is for "
                          "(`aic start` starts one)")
    if not isinstance(sid, str) or not hook.SID.match(sid):
        raise WorkerError("bad receipt: sid")
    if back and back["sid"] != sid:
        raise WorkerError("session %s made the change this asks to put back, not session %s: nothing was sent"
                          % (name(root, back["sid"]), name(root, sid)))
    _running(root, sid)
    return sid


def _running(root, sid):
    if sid not in [w["session_id"] for w in live(root)]:
        raise WorkerError("written for session %s, which is not running: nothing was sent" % name(root, sid))


def _until_answered(root, sid, d, said, waiting):
    """Wait, holding no lock, until the dialog `d` (or draft...) and those after it are gone; each new one is told to
    `waiting` (`said`: the last one told). -> the last one told."""
    clear = 0
    while clear < 2:  # (twice in a row: the next question often follows at once)
        if d and d.asks != said:
            said = d.asks
            waiting({"waiting": said, "pane": d.pane, "session_id": sid})
        time.sleep(0.5)
        _wanted()
        _running(root, sid)
        try:
            _no_dialog(paths.worker(root, sid) or {})
            d, clear = None, clear + 1
        except Dialog as e:
            d, clear = e, 0
        except WorkerError:  # (its pane goes a moment before its process does)
            time.sleep(0.5)
            _running(root, sid)
            raise
    return said


def send_rendered(root, sid, header, body, receipt, now=False, waiting=None):
    """Send a rendered prompt (_send). `waiting`: a dialog, or text in the input box, seen before the first key is
    typed is told to it and waited on, then everything is checked again; without it, and later, it is an error.
    -> Sent."""
    said = None
    while True:
        try:
            return _send(root, sid, header, body, receipt, now, waiting is not None)
        except Dialog as e:
            if not waiting:
                raise
            said = _until_answered(root, sid, e, said, waiting)


def _send(root, sid, header, body, receipt, now, look):
    """Send a rendered (possibly edited) prompt and record its receipt: the
    doc's diff base moves only for a template that marks it sent; the
    hand-edit mark only when the hand edits were in it. Sends to one worker
    are serialized (check, type, record), so two cannot interleave keys."""
    if not isinstance(header, str) or not isinstance(body, str) or not isinstance(receipt, dict):
        raise WorkerError("a rendered prompt needs a string header and body and a receipt")
    sid, receipt = paths.canonical(root, sid), _own_ids(root, receipt)
    if receipt.get("sid", sid) != sid:
        raise WorkerError("bad receipt: written for another session")
    sdir = paths.session_dir(root, sid)
    with paths.locked(os.path.join(sdir, "deliver")):
        try:
            header = prompts.check_header(header)
            prompts.check_body(body)
            prompts.check_receipt(root, sid, receipt)
        except prompts.PromptError as e:
            raise WorkerError(str(e))
        except docs.DocError as e:
            raise WorkerError("bad receipt: %s" % e)
        w = paths.worker(root, sid)
        # (asking: also after the answer, until its next hook event)
        busy = isinstance(w, dict) and w.get("state") in ("busy", "asking", "held")
        if look:  # (before the grant of the turn that asks is ended)
            _no_dialog(w or {})
        end_grants(root, sid)  # (a later send to this session ends what an earlier one granted)
        gp, granted = None, ""
        if receipt.get("writes_doc"):  # written before the prompt goes out, inactive: the hook activates it
            try:  # when this session's prompt carries this header
                gp, granted = _grant(root, sid, receipt, header)
            except (docs.DocError, OSError) as e:
                granted = "no write grant: %s" % e
        at = paths.now()
        try:
            pane = deliver(root, sid, header, body, now=now and busy)
        except BaseException:
            if gp:
                userstate.remove(gp)
            raise
        if receipt["marks_sent"] and receipt.get("sent") is not None:  # exactly what was rendered
            paths.write_text(docs.sent_path(sdir, receipt["doc"]), receipt["sent"])
        if receipt.get("edits_sent") and receipt.get("seq_of", sid) == sid:  # (`seq` is in that one's trace)
            st = paths.read_json(os.path.join(sdir, "state.json"), {})
            cur = st.get("submit_seq") if isinstance(st, dict) and isinstance(st.get("submit_seq"), int) else 0
            paths.update_json(os.path.join(sdir, "state.json"), submit_seq=max(cur, receipt["seq"]))
        paths.control(root, sid, "submit", text=header + "\n" + body, now=bool(now),
                prompt=receipt.get("prompt"), doc=receipt.get("doc"))
        # bookkeeping for later renders: never in the way of recording what was delivered (above)
        try:
            if isinstance(receipt.get("tests"), bool):  # (the {{tests}} choice that went out is the project's last)
                prompts.tests_choice(root, receipt["tests"])
            if receipt.get("built"):  # (a build: which concept texts went out, for the next build and hover)
                from . import concepts
                concepts.record_sent(root, receipt["doc"], receipt["built"])
            from . import review  # (the scope it was sent with; a put-back: what it asks to put back)
            review.record_send(root, sid, header, receipt, at)
        except (OSError, ValueError, TypeError, AttributeError) as e:
            se = style.Style(sys.stderr)
            sys.stderr.write("%s: delivered, but not remembered for the next build: %s\n" % (
                se("warning", "aic"), se.auto(style.printable(str(e)))))
    if not busy:
        state = "sent"
    elif now and not getattr(pane, "warning", None):
        state = "sent now (interrupted the running tool)"
    else:
        state = "queued: the worker reads it at its next tool call"
    msg = Sent("submitted to %s: %s%s" % (pane, state, ("; " + granted) if granted else ""))
    msg.warning = getattr(pane, "warning", None)
    return msg


def backup(root, doc, src):
    """Copy concept doc `doc` (real path `src`) to the user's state dir, outside the project
    (userstate: backups/<doc>.<YYYYmmdd-HHMMSS>.aic, created new, never through a link, read-only), keeping
    the BACKUPS newest of that doc. -> the copy's full path."""
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(paths.now()))
    n = 1
    while True:
        p = userstate.path(root, "backups", "%s.%s%s.aic" % (doc, stamp, "" if n == 1 else "-%d" % n))
        try:
            userstate.copy_new(src, p)
            break
        except FileExistsError:
            n += 1
    d = os.path.dirname(p)
    mine = re.compile(re.escape(doc) + r"\.\d{8}-\d{6}(?:-\d+)?\.aic\Z")
    ours = []
    for f in os.listdir(d):
        try:
            st = os.lstat(os.path.join(d, f))
        except OSError:
            continue
        if mine.match(f) and not os.path.islink(os.path.join(d, f)):
            ours.append((st.st_mtime, f))
    for _, f in sorted(ours)[:-BACKUPS]:
        os.unlink(os.path.join(d, f))
    return p


def end_grants(root, sid=None):
    """End session `sid`'s write grant (None: every session's in this project). -> how many there were."""
    d = os.path.dirname(hook.grant_path(root, "x"))
    names = [sid + ".json"] if sid else (os.listdir(d) if os.path.isdir(d) else [])
    return sum(userstate.remove(os.path.join(d, n)) for n in names if n.endswith(".json"))


def grants(root):
    """The project's write grants, well-formed ones only (active or waiting for their prompt)."""
    d = os.path.dirname(hook.grant_path(root, "x"))
    out = []
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        g = hook.load_grant(root, n[:-5]) if n.endswith(".json") else None
        if g:
            out.append(g)
    return out


def _grant(root, sid, receipt, header):
    """A send whose template has `writes_doc` lets this worker session write its concept doc (Write, Edit,
    MultiEdit; hook.py enforces it) for the prompt `header` starts, after backing the doc up. Written before
    the prompt goes out, inactive; the hook activates it at that session's UserPromptSubmit carrying the
    header, and ends it after a turn that wrote the doc. Never for a template without the flag (the template is
    read again: a receipt is only a file), a compiler session or a doc that is not a concept doc.
    -> (the grant's path or None, one line for the notice)."""
    doc = receipt.get("doc")
    try:
        t = prompts.find(root, receipt.get("prompt"))
    except (prompts.PromptError, TypeError):
        t = None
    if not (t and t["meta"]["writes_doc"]):
        return None, "the worker may not write %s: its template does not ask it to" % doc
    if sid in paths.compiler_ids(root) or not hook.SID.match(sid or ""):
        return None, "no write grant for a compiler session"
    if not docs.is_concept(root, doc):
        return None, "the worker may not write %s: only a concept doc (.aic) can be granted" % doc
    p = docs.path(root, doc)
    real = os.path.realpath(p)
    if os.path.islink(p) or not os.path.isfile(real) \
            or os.path.dirname(real) != os.path.join(os.path.realpath(paths.aic_dir(root)), "docs"):
        return None, "the worker may not write %s: it is a link or not a plain file in .aic/docs" % doc
    copy = backup(root, doc, real)
    now = paths.now()
    gp = hook.grant_path(root, sid)
    userstate.write_json(gp, {
        "session_id": sid, "doc": doc, "path": real, "created": now, "expires": now + hook.GRANT_HOURS * 3600,
        "header": header, "active": False, "written": False, "prompt": t["name"], "source": t["source"],
        "backup": copy})
    return gp, ("the worker may rewrite %s.aic with Write/Edit for this request (until a turn that writes it "
                "ends; %d h at most; `aic grant --end` ends it now); backup: %s" % (doc, hook.GRANT_HOURS, copy))


def submit(root, sid, line_from=None, line_to=None, now=False, doc=docs.DEFAULT, prompt=None, input_text=None,
           tests=None, waiting=None):
    """Render prompt template `prompt` (default: `selection` for a line range,
    else `spec`) and send it without a preview: built-in templates only (a
    project or user template, possibly written by the worker, must be seen
    first: render it and send with send_rendered)."""
    r = prompts.render(root, sid, prompt or ("selection" if line_from else "spec"), doc, line_from, line_to,
                       input_text, builtin_only=True, tests=tests)
    return send_rendered(root, sid, r["header"], r["body"], r["receipt"], now, waiting)


def hold(root, sid):
    sdir = paths.session_dir(root, sid)
    paths.write_text(os.path.join(sdir, "hold"), str(paths.now()))
    paths.control(root, sid, "hold")
    w = paths.worker(root, sid) or {}
    if w.get("state") != "busy":
        return "hold armed (worker is %s; it will stop at its next tool call)" % (w.get("state") or "unknown")
    return "hold armed: worker stops at its next tool call"


def cont(root, sid, message=None):
    sdir = paths.session_dir(root, sid)
    if message:  # free text may hold digits: paste it under a fixed typed line
        pane = deliver(root, sid, "[aic] Continue, and:", message)
    else:
        pane = deliver(root, sid, "Continue.")
    h = os.path.join(sdir, "hold")
    if os.path.exists(h):
        os.unlink(h)
    paths.control(root, sid, "release")
    msg = Sent("released; sent to %s" % pane)
    msg.warning = pane.warning
    return msg
