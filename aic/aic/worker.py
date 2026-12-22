"""Worker-facing commands: init, sessions, attach, start, submit, hold, continue.

The human's words reach the worker as real user input, typed into the
worker's tmux pane (recorded by the hook from $TMUX_PANE). Claude Code queues
input typed while it is busy and absorbs it at the next tool boundary, so a
plain submit already redirects mid-turn. `--now` additionally presses Claude
Code's "send now" (ctrl+x ctrl+s), which interrupts the running tool.
"""
import json
import os
import re
import shlex
import shutil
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
DIALOG = re.compile(r"(Do|Would) you (want|like) to|Esc to cancel|Tab to amend|❯ \d+\. ")


class WorkerError(Exception):
    pass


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
    pin = paths.pinned(root)
    seen, out = set(), []
    for w in paths.workers(root):
        seen.add(w["session_id"])
        out.append({"session_id": w["session_id"], "updated": w.get("updated", 0),
                    "state": w.get("state"), "pane": w.get("pane"),
                    "title": _title(w.get("transcript_path"))})
    for t in paths.transcript_sessions(root):
        if t["session_id"] not in seen:
            out.append({"session_id": t["session_id"], "updated": t["updated"], "state": None,
                        "pane": None, "title": _title(t["transcript_path"])})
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
    paths.write_text(p, sid + "\n")
    return sid


# -- start --------------------------------------------------------------------
START_WAIT = 30  # seconds a new worker has to report through its hook
# What a claude that has just started may ask before it works. aic never answers: it says where to.
LOGIN = re.compile(r"Select login method|Not logged in|run /login", re.I)
ASKS = ((re.compile(r"Trust this folder|Do you trust|trust the files"), "whether you trust this folder"),
        (LOGIN, "you to log in"),
        (re.compile(DIALOG.pattern + "|[Ee]nter to confirm"), "a question"))


def live(root):
    """The records of the workers whose Claude Code still runs, the one auto-attach prefers first."""
    out = {}
    for w in paths.workers(root):  # (newest first: of two records of one process, it is in the newer session now)
        if w.get("state") != "ended" and w.get("tty") and paths.tty(w.get("pid")) == w["tty"]:
            out.setdefault(w["pid"], w)
    return sorted(out.values(), key=paths._auto_key, reverse=True)


def _unrecorded(root):
    """(pid, tty) of a claude in a terminal at the project root that never reported to aic (it waits at a
    prompt, or it started before `aic init`), or None."""
    known, here = {w.get("pid") for w in paths.workers(root)}, os.path.realpath(root)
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


def _launch(root):
    """A new claude in a detached tmux window (a detached session outside tmux) -> its worker record."""
    if not _hooked(root):
        raise WorkerError("aic's hooks are not in this project's .claude/settings.local.json: run `aic init` in %s, "
                          "then try again" % root)
    other = _unrecorded(root)
    if other:
        raise WorkerError("claude already runs here (pid %d on %s) but has not reported to aic: answer what it asks "
                          "there, or restart it so it loads aic's hooks" % other)
    cmd, sid = _worker_cmd(), str(uuid.uuid4())
    if not shutil.which("tmux"):
        raise WorkerError("tmux not found on PATH: aic needs it to reach a worker; install it")
    # (-c is a tmux format: # doubled)
    what = ["-P", "-F", "#{pane_id} #{window_id} #{socket_path}", "-n", "claude", "-c", root.replace("#", "##"),
            "--"] + cmd + ["--session-id", sid]
    if os.environ.get("TMUX"):
        out = _tmux("new-window", "-d", *what)
    else:
        name = "aic-%s-%s" % (re.sub(r"[^\w-]", "_", os.path.basename(root)), sid[:4])
        out = _tmux("new-session", "-d", "-s", name, "-x", "200", "-y", "50", *what)
    pane, window, sock = out.strip().split(" ", 2)
    where = "tmux window %s" % window if os.environ.get("TMUX") else "`tmux attach -t %s`" % name
    end = time.time() + START_WAIT
    while True:
        w = paths.worker(root, sid)
        ready = isinstance(w, dict) and bool(w.get("pid") and w.get("pane"))
        try:
            lines = _screen(pane, sock)
        except WorkerError:
            raise WorkerError("claude exited right after it started: run `%s` in %s to see why"
                              % (shlex.join(cmd), root))
        text = "\n".join(lines)
        for rx, asks in ((LOGIN, "you to log in"),) if ready else ASKS:
            if rx.search(text):
                raise WorkerError("the new claude asks %s: answer it in %s, then try again" % (asks, where))
        late = time.time() >= end
        if ready and (late or any(l.lstrip().startswith("❯") for l in lines)):  # (its input box is there)
            return w, where
        if late:
            raise WorkerError("claude started but aic's hook did not report in %d s: look at it in %s (`aic init` "
                              "reinstalls the hooks)" % (START_WAIT, where))
        time.sleep(0.2)


def start(root):
    """Attach to the project's live worker; when there is none, start one first. Calls take turns (a lock),
    so two at once start one. -> {session_id, started, pane, where: how to see a new one (else None), notice: one
    line for the human (else None)}"""
    with paths.locked(os.path.join(paths.aic_dir(root), "start")):
        found, att, where = live(root), paths.attached(root), None
        w = next((x for x in found if x["session_id"] == att), found[0] if found else None)
        started = w is None
        if started:
            w, where = _launch(root)
        sid = w["session_id"]
        if paths.attached(root) != sid:
            attach(root, sid)
    s = paths.read_json(prompts.settings_path(root), {})
    notice = "worker_cmd in .aic/settings.json is ignored: only your own $XDG_CONFIG_HOME/aic/settings.json (default " \
        "~/.config) sets it" if isinstance(s, dict) and "worker_cmd" in s else None
    return {"session_id": sid, "started": started, "pane": w.get("pane"), "where": where, "notice": notice}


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
        "watching": paths.pid_alive(paths.read_text(os.path.join(paths.aic_dir(root), "watch.pid")).strip()),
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
    p = subprocess.run(cmd, input=input, capture_output=True, text=True, timeout=10)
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
    pid = w.get("pid")
    st = paths.proc_stat(pid) if pid else None
    if not st:
        raise WorkerError("worker process not found (it exited?); refusing to type into %s" % pane)
    if paths.tty(pid) != pane_tty:
        raise WorkerError("worker (pid %s) does not own pane %s's terminal; refusing to type" % (pid, pane))
    if st[2] != st[5]:  # pgrp != the terminal's foreground pgrp
        raise WorkerError("worker (pid %s) is not in the foreground of %s; refusing to type" % (pid, pane))
    return pane


def _screen(pane, socket=None):
    # Claude Code draws its prompt as "❯" + NO-BREAK SPACE; normalize it.
    text = _tmux("capture-pane", "-p", "-t", pane, socket=socket).replace("\u00a0", " ")
    return [l for l in text.splitlines() if l.strip()]


def _check_screen(pane, header=None, wait=1.5, socket=None):
    """No dialog at the bottom of the screen and, when `header` is given, our
    text sits in Claude Code's input box. Positive evidence before every
    keystroke batch; polls briefly so a slow redraw isn't mistaken for failure.
    Errors are fail-safe: nothing more is typed."""
    end = time.time() + wait
    while True:
        lines = _screen(pane, socket)
        if DIALOG.search("\n".join(lines[-12:])):
            raise WorkerError("the worker is showing a dialog in %s (permission prompt?). Answer it there; "
                              "aic never types into dialogs" % pane)
        if not header or any(l.lstrip().startswith("❯ " + header[:24]) for l in lines):
            return
        if time.time() >= end:
            raise WorkerError("could not see the typed request in the worker's input box in %s; "
                              "not pressing Enter (clear the input there if needed)" % pane)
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
    if a dialog appeared mid-delivery, digits could pick its options."""
    w = paths.worker(root, sid) or {}
    pane = verify_pane(w)
    sock = w.get("tmux_socket")
    header = " ".join(header.split())
    _check_screen(pane, socket=sock)
    size = os.path.getsize(w["transcript_path"]) if w.get("transcript_path") and os.path.exists(w["transcript_path"]) else 0
    # tmux reads an argument's trailing `;` as a command separator: escape it
    _tmux("send-keys", "-t", pane, "-l", header[:-1] + "\\;" if header.endswith(";") else header, socket=sock)
    time.sleep(0.2)
    _check_screen(pane, header, socket=sock)
    if body:
        _tmux("load-buffer", "-b", "aic", "-", input=paste_text(body), socket=sock)
        _tmux("paste-buffer", "-p", "-d", "-b", "aic", "-t", pane, socket=sock)
    time.sleep(0.3)  # let the TUI absorb the input before submitting it
    _check_screen(pane, header, socket=sock)
    _tmux("send-keys", "-t", pane, "Enter", socket=sock)
    if now:
        time.sleep(0.3)
        _check_screen(pane, socket=sock)
        _tmux("send-keys", "-t", pane, "C-x", "C-s", socket=sock)
    if not _confirm(w.get("transcript_path"), size, header):
        raise WorkerError("typed into %s but the worker did not record it; check that pane" % pane)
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


def target(root, receipt):
    """The session a rendered prompt goes to: the one it was written for (the receipt's `sid`: the human may have
    picked another), whatever is attached now. WorkerError when it does not run, or did not make the change it is
    asked to put back. None: a receipt without `sid` (an older editor's)."""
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
    if sid not in [w["session_id"] for w in live(root)]:
        raise WorkerError("written for session %s, which is not running: nothing was sent" % name(root, sid))
    return sid


def send_rendered(root, sid, header, body, receipt, now=False):
    """Send a rendered (possibly edited) prompt and record its receipt: the
    doc's diff base moves only for a template that marks it sent; the
    hand-edit mark only when the hand edits were in it. Sends to one worker
    are serialized (check, type, record), so two cannot interleave keys."""
    if not isinstance(header, str) or not isinstance(body, str) or not isinstance(receipt, dict):
        raise WorkerError("a rendered prompt needs a string header and body and a receipt")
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
        busy = isinstance(w, dict) and w.get("state") == "busy"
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
    elif now:
        state = "sent now (interrupted the running tool)"
    else:
        state = "queued: the worker reads it at its next tool call"
    return "submitted to %s: %s%s" % (pane, state, ("; " + granted) if granted else "")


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
           tests=None):
    """Render prompt template `prompt` (default: `selection` for a line range,
    else `spec`) and send it without a preview: built-in templates only (a
    project or user template, possibly written by the worker, must be seen
    first: render it and send with send_rendered)."""
    r = prompts.render(root, sid, prompt or ("selection" if line_from else "spec"), doc, line_from, line_to,
                       input_text, builtin_only=True, tests=tests)
    return send_rendered(root, sid, r["header"], r["body"], r["receipt"], now)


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
    return "released; sent to %s" % pane
