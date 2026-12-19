"""aic run: what the project's `start` file can run, and running it.

A `start` file is the human's own task runner: an argc script (functions tagged
`# @cmd`, see https://github.com/sigoden/argc) or a plain shell file. Their
`start` shell function (in an interactive bash) runs the one of the current
directory; `send NAME` in a start file opens a tmux window named NAME running
`./start NAME`. aic reuses all of it and adds nothing to it:

- Listing never executes the start file (a cloned repo may contain anything):
  only `argc --argc-export` reads it, which parses and runs nothing.
- Running goes through their `start` function (`bash -ic`), except for a name
  that `start-tool --help` mentions: their function would run start-tool's
  command of that name too (`install` installs things), so those, and every
  run without start-tool, call `./start` directly.
- `--tmux` opens one detached window per command, named after it (their `send`
  convention), through `tmux-run` (it holds the window with `[exit N]`), tagged
  with the window option @aic_run = ["<start dir>", "<name>"]. tmux expands
  `-c DIR` and `-n NAME` as formats (`#(cmd)` would run cmd), so the dir goes
  into the shell line (`builtin cd -- DIR &&`) and a name's `#` is doubled.
- With no $TMUX, tmux is never asked anything (its default server may be someone's live one).
- Text from the start file (names, descriptions...) is shown with its control characters replaced:
  a cloned repo could otherwise drive the terminal (OSC 52 clipboard, title, clear).
"""
import difflib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

from . import style

WHOLE = "."  # the whole start file (a bare `start`): no argc command can be called that
TAG = "@aic_run"
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
USAGE = """usage: aic run [--json]                    list the commands of the nearest start file
       aic run [--tmux [--goto]] NAME [ARGS...]  run one (--tmux: in a new detached tmux window)
       aic run --goto NAME                 switch tmux to the window running NAME
NAME `.` is the whole start file. Everything after NAME goes to the command as it is."""


class RunError(Exception):
    pass


def _clean(s):
    """Text from the start file, safe to show: control characters replaced."""
    return CONTROL.sub("?", str(s if s is not None else ""))


def find(cwd=None):
    """The nearest `start` file from `cwd` up, stopping below $HOME (never $HOME's own), or None.
    Raises RunError when it is someone else's or anybody can write it (running it would run their code):
    never a parent project's instead."""
    d = os.path.abspath(cwd or os.getcwd())
    home = os.path.realpath(os.path.expanduser("~"))
    while os.path.realpath(d) != home:
        p = os.path.join(d, "start")
        if os.path.isfile(p):
            st = os.stat(p)
            if st.st_uid != os.getuid():
                raise RunError("%s belongs to another user (uid %d): aic won't run it; if you trust it, make it "
                               "yours (cp it, then mv the copy over it)" % (_clean(p), st.st_uid))
            if st.st_mode & 0o002:
                raise RunError("%s can be written by anyone: aic won't run it; `chmod o-w %s` if you trust it"
                               % (_clean(p), shlex.quote(_clean(p))))
            return p
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent
    return None


def _first_line(s):
    return next((x.strip() for x in (s or "").splitlines() if x.strip()), "")


def _export(path):
    """argc's description of the file (never runs it) -> (dict | None, error | None)."""
    exe = shutil.which("argc")
    if not exe:
        return None, "argc is not installed (https://github.com/sigoden/argc): only the whole start file is listed"
    try:
        p = subprocess.run([exe, "--argc-export", path], capture_output=True, text=True, timeout=20,
                           stdin=subprocess.DEVNULL, cwd=os.path.dirname(path))
    except (OSError, subprocess.SubprocessError) as e:
        return None, "argc --argc-export failed: %s" % e
    if p.returncode == 0:
        try:
            d = json.loads(p.stdout)
            if isinstance(d, dict):
                return d, None
        except ValueError:
            pass
    return None, "argc can't read the start file: %s" % _clean(_first_line(p.stderr) or _first_line(p.stdout) or
                                                                 "exit %d" % p.returncode)


def _values(choice):
    return [str(v) for v in choice["data"]] if (choice or {}).get("type") == "Values" else []


def _default(o):
    d = o.get("default") or {}
    if d.get("type") == "Value" and d.get("value") is not None:
        return str(d["value"])
    if d.get("type") == "Fn" and d.get("value"):
        return "%s()" % d["value"]
    return None


def _parts(cmd):
    """The signature as [[text, kind]]: kind punct | arg | required | default | choice | flag."""
    out = []

    def one(open_, name, kind, default, values, many, close):
        if out:
            out.append([" ", "punct"])
        out.append([open_, "punct"])
        out.append([name, kind])
        rest = [v for v in values if v != default]
        if default is not None:
            out.append(["=", "punct"])
            out.append([default, "default"])
            for v in rest:
                out.extend([["|", "punct"], [v, "choice"]])
        elif values:
            out.append([":", "punct"])
            for i, v in enumerate(values):
                out.extend(([["|", "punct"]] if i else []) + [[v, "choice"]])
        out.append([close + ("..." if many else ""), "punct"])

    for p in cmd.get("positionals") or []:
        req = bool(p.get("required"))
        one("<" if req else "[", p.get("id") or "arg", "required" if req else "arg", _default(p),
            _values(p.get("choice")), p.get("multiple") or p.get("multiple_values"), ">" if req else "]")
    for o in cmd.get("flag_options") or []:
        if o.get("id") in ("help", "version"):
            continue
        name = o.get("long_name") or o.get("short_name") or o.get("id") or "?"
        req = bool(o.get("required"))
        if o.get("flag"):
            one("[", name, "flag", None, [], False, "]")
            continue
        default, values = _default(o), _values(o.get("choice"))
        if default is None and not values:
            name += " <%s>" % ((o.get("notations") or [o.get("id") or "value"])[0]).lower()
        one("" if req else "[", name, "required" if req else "arg", default, values,
            o.get("multiple_occurs"), "" if req else "]")
    return out


def _fn_line(text, fn):
    if not fn:
        return None
    m = re.search(r"^[ \t]*(?:function[ \t]+%s\b|%s[ \t]*\(\))" % (re.escape(fn), re.escape(fn)), text, re.M)
    return text.count("\n", 0, m.start()) + 1 if m else None


def _entry(name, path, cmd, text):
    """One command. `name`/`path` are the real ones (what runs); `label` and the rest are for showing."""
    parts = [[_clean(t), k] for t, k in _parts(cmd)]
    return {"name": name, "label": _clean(name), "path": path, "aliases": [_clean(a) for a in cmd.get("aliases") or []],
            "description": _clean(_first_line(cmd.get("describe"))), "signature": "".join(t for t, _ in parts),
            "parts": parts, "required": any(k == "required" for _, k in parts),
            "function": cmd.get("command_fn"), "line": _fn_line(text, cmd.get("command_fn"))}


def _walk(cmd, prefix, text, out):
    for s in cmd.get("subcommands") or []:
        path = prefix + [s.get("name") or "?"]
        if s.get("command_fn") or not s.get("subcommands"):
            out.append(_entry(" ".join(path), path, s, text))
        _walk(s, path, text, out)
    return out


# -- tmux ----------------------------------------------------------------------
FIELDS = ("id", "name", "tag", "path", "pid", "dead")


def _tmux(*args, timeout=5):
    try:
        return subprocess.run(["tmux"] + list(args), capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(args, 1, "", str(e))


def _children(pid):
    out = []
    try:
        for t in os.listdir("/proc/%s/task" % pid):
            with open("/proc/%s/task/%s/children" % (pid, t)) as f:
                out += f.read().split()
    except OSError:
        pass
    return out


def _runs_start(pid, name):
    """Does a process under `pid` (the pane's) run `start NAME ...` (as `./start NAME`, `bash ./start NAME`)?"""
    todo, seen = _children(pid), set()
    while todo:
        p = todo.pop()
        if p in seen or len(seen) > 500:
            continue
        seen.add(p)
        try:
            with open("/proc/%s/cmdline" % p, "rb") as f:
                argv = f.read().decode("utf-8", "replace").split("\0")
        except OSError:
            continue
        words = name.split(" ")
        if any(os.path.basename(a) == "start" and argv[i + 1:i + 1 + len(words)] == words for i, a in enumerate(argv)):
            return True
        todo += _children(p)
    return False


def windows():
    """Every tmux window (`list-windows -a`) with its active pane: id, name, tag ([dir, name] | None),
    path, pid, dead (see _state for what counts as running). [] without $TMUX."""
    if not os.environ.get("TMUX") or not shutil.which("tmux"):
        return []
    p = _tmux("list-windows", "-a", "-F", "\t".join("#{%s}" % f for f in (
        "window_id", "window_name", TAG, "pane_current_path", "pane_pid", "pane_dead")))
    out = []
    for line in p.stdout.splitlines() if p.returncode == 0 else []:
        f = line.split("\t")
        if len(f) != len(FIELDS):
            continue
        w = dict(zip(FIELDS, f))
        try:
            tag = json.loads(w["tag"]) if w["tag"] else None
        except ValueError:
            tag = None
        w["tag"] = tag if isinstance(tag, list) and len(tag) == 2 else None
        out.append(w)
    return out


def _exit_code(wid, pid):
    """The `[exit N]` of a window tmux-run holds, or None (still running): the marker on the pane's last
    non-blank line (-J: joined when the pane wrapped it), and nothing left under the pane's shell (a command
    printing that text is not the end of it)."""
    p = _tmux("capture-pane", "-p", "-J", "-t", wid)
    last = [x for x in (p.stdout if p.returncode == 0 else "").splitlines() if x.strip()][-1:]
    m = re.fullmatch(r"\s*\[exit (\d+)\] enter to close\s*", last[0]) if last else None
    return int(m.group(1)) if m and not _children(pid) else None


def _state(ws, d, e):
    """e.running / window / exit from the windows of entry `e` (start file in dir `d`):
    - tagged by aic: running until its pane is dead or tmux-run's `[exit N]` is on it (a fresh window
      loading .bashrc runs already; without tmux-run the window closes when the command ends);
    - opened by the user's `send` (no tag, named after the command, in that dir): only while a process
      under its pane runs `start NAME` (a shell back at its prompt, or another program, is not it)."""
    real = os.path.realpath(d)
    e["running"], e["window"], e["exit"] = False, None, None
    for w in ws:
        if w["tag"]:
            if os.path.realpath(str(w["tag"][0])) != real or w["tag"][1] != e["name"]:
                continue
            code = None if w["dead"] == "1" else _exit_code(w["id"], w["pid"])
            alive = w["dead"] != "1" and code is None
        elif e.get("whole") or w["name"] != e["name"] or os.path.realpath(w["path"] or "/nonexistent") != real:
            continue
        else:
            alive, code = w["dead"] != "1" and _runs_start(w["pid"], e["name"]), None
            if not alive:
                continue
        if alive or not e["running"]:
            e["running"], e["window"], e["exit"] = alive, w["id"], code
    return e


# -- listing --------------------------------------------------------------------
def listing(cwd=None):
    """{start, dir, kind: argc|plain, error, commands: [entry]}; the whole file is the last entry
    (name `.`, whole: true). Raises RunError when there is no start file."""
    path = find(cwd)
    if not path:
        raise RunError("no start file in %s or above (up to %s): `start-tool create` makes one, or in an aic "
                       "project the `start` prompt template asks the worker to write it (`:Aic run` offers it)"
                       % (os.path.abspath(cwd or os.getcwd()), os.path.expanduser("~")))
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError as e:
        raise RunError("can't read %s: %s" % (path, e))
    d = os.path.dirname(path)
    kind = "argc" if re.search(r"--argc-eval|^\s*#\s*@cmd\b", text, re.M) else "plain"
    top, error = _export(path) if kind == "argc" else ({}, None)
    top = top or {}
    cmds = _walk(top, [], text, [])
    whole = _entry(WHOLE, [], top, text)
    whole.update(whole=True, aliases=[], description="the whole start file" + (
        ": " + whole["description"] if whole["description"] else ""))
    whole["line"] = whole["line"] or 1
    cmds.append(whole)
    ws = windows()
    for e in cmds:
        _state(ws, d, e)
    return {"start": path, "dir": d, "kind": kind, "error": error, "commands": cmds}


def resolve(lst, words):
    """The entry that `words` (NAME [ARGS...]) runs: its longest name path, aliases allowed at every level."""
    if words[:1] == [WHOLE]:
        return lst["commands"][-1]
    cmds = lst["commands"][:-1]
    by = {tuple(e["path"]): e for e in cmds}
    alias = {(tuple(e["path"][:-1]), a): e["path"][-1] for e in cmds for a in e["aliases"]}
    path, best = (), None
    for w in words:
        nxt = path + (alias.get((path, w), w),)
        if not any(p[:len(nxt)] == nxt for p in by):
            break
        path, best = nxt, by.get(nxt, best)
    if best:
        return best
    names = [e["label"] for e in lst["commands"][:-1]] + [a for e in lst["commands"] for a in e["aliases"]]
    close = difflib.get_close_matches(words[0], names, n=5, cutoff=0.5)
    raise RunError("no command %r in %s%s" % (words[0], lst["start"], (
        "; closest: %s" % ", ".join(close)) if close else (
        "; commands: %s" % ", ".join(names) if names else
        " (it has no commands: `aic run .` runs the whole file)")))


def _tool_collides(name):
    """Would the user's `start` function also run start-tool's command for `name`? It does when
    `start-tool --help | rg "\\s*NAME"` matches (rg may be smart-case: matched case-insensitively here)."""
    p = subprocess.run(["start-tool", "--help"], capture_output=True, text=True, timeout=20,
                       stdin=subprocess.DEVNULL)
    help_ = (p.stdout or "") + (p.stderr or "")
    try:
        hit = re.search(name, help_, re.I)
    except re.error:
        hit = None
    return bool(hit) or name.lower() in help_.lower() or name in ("-h", "--help", "help")


def direct_argv(lst, words):
    """The start file run without the user's function: ./start, `bash ./start` (an argc file that is not
    executable: their function would skip it), or sourced (a plain one, as their function does)."""
    args = words[1:] if words[:1] == [WHOLE] else words
    if os.access(lst["start"], os.X_OK):
        return ["./start"] + args
    if lst["kind"] == "argc":
        return ["bash", "./start"] + args
    return ["bash", "-c", '. ./start "$@"', "start"] + args


def shell_line(lst, words):
    """The bash line that runs `words` (NAME [ARGS...], or `.` [ARGS...]), from the start file's dir."""
    whole = words[:1] == [WHOLE]
    args = words[1:] if whole else words
    direct = shlex.join(direct_argv(lst, words))
    if whole and args or not shutil.which("start-tool") or (lst["kind"] == "argc" and not os.access(
            lst["start"], os.X_OK)) or (not whole and _tool_collides(words[0])):
        line = direct
    else:
        line = "if declare -F start >/dev/null; then %s; else %s; fi" % (
            "start" + "".join(" " + shlex.quote(a) for a in args), direct)
    return "builtin cd -- %s && %s" % (shlex.quote(lst["dir"]), line)  # (builtin: a .bashrc may wrap cd)


def tmux_start(lst, words, e, go=False):
    """A new tmux window in the current session, named after the command, running it -> window id."""
    if not os.environ.get("TMUX"):
        raise RunError("not inside tmux ($TMUX is unset): `aic run %s` runs it here" % _clean(shlex.join(words)))
    line = shell_line(lst, words)
    argv = ["tmux-run", line] if shutil.which("tmux-run") else ["bash", "-ic", line]
    # (no -c: tmux expands it as a format; the shell line cds. `-n` is a format too: # doubled)
    p = _tmux("new-window", *([] if go else ["-d"]), "-P", "-F", "#{window_id}", "-n",
              ("start" if e.get("whole") else e["name"]).replace("#", "##"), "--", *argv)
    wid = p.stdout.strip()
    if p.returncode or not wid:
        raise RunError("tmux new-window failed: %s" % (_first_line(p.stderr) or "exit %d" % p.returncode))
    _tmux("set-option", "-w", "-t", wid, TAG, json.dumps([lst["dir"], e["name"]]))
    return wid


def goto(wid):
    if _tmux("switch-client", "-t", wid).returncode and _tmux("select-window", "-t", wid).returncode:
        raise RunError("tmux can't show window %s" % wid)


# -- the CLI ----------------------------------------------------------------------
def text(lst, so):
    """The listing for a terminal: name, signature, description, aliases, state."""
    home = os.path.expanduser("~")
    where = lst["start"]
    where = _clean("~" + where[len(home):] if where.startswith(home + "/") else where)
    out = ["%s %s %s" % (so("head", "start"), where, so.aside("(%s)" % lst["kind"]))]
    if lst["error"]:
        out.append("%s: %s" % (so("warning", "warning"), lst["error"]))
    cmds = lst["commands"]
    nw = max(len(e["label"]) for e in cmds)
    sw = min(max(len(e["signature"]) for e in cmds), 44)
    kinds = {"punct": "dim", "arg": "yellow", "required": "bold", "default": "bold", "choice": "magenta",
             "flag": "yellow"}
    for e in cmds:
        sig = "".join(so(kinds[k], t) for t, k in e["parts"]) + " " * max(sw - len(e["signature"]), 0)
        state = so("good", "● running") + " " + so("dim", e["window"]) if e["running"] else \
            so("bad" if e["exit"] else "dim", "exit %d" % e["exit"]) if e["exit"] is not None else ""
        out.append(("  %s %s  %s%s%s" % (so.pad("dim" if e.get("whole") else "head", e["label"], nw), sig,
                                         so("dim", e["description"]),
                                         so("dim", " (%s)" % ", ".join(e["aliases"])) if e["aliases"] else "",
                                         "  " + state if state else "")).rstrip())
    return "\n".join(out)


def main(argv):
    se = style.Style(sys.stderr)
    opts = {"--json": False, "--tmux": False, "--goto": False}
    i = 0
    while i < len(argv) and argv[i].startswith("-"):
        if argv[i] == "--":
            i += 1
            break
        if argv[i] in ("-h", "--help"):
            print(style.help_text(USAGE, style.Style(sys.stdout)))
            return 0
        if argv[i] not in opts:
            sys.stderr.write("%s\n%s run: unknown option %s\n" % (style.help_text(USAGE, se), se("bold", "aic"),
                                                                  se("cyan", argv[i])))
            return 2
        opts[argv[i]] = True
        i += 1
    words = argv[i:]
    so = style.Style(False if opts["--json"] else sys.stdout)
    try:
        if (opts["--tmux"] or opts["--goto"]) and not words:
            raise RunError("--tmux and --goto need a NAME")
        lst = listing()
        if not words:
            print(json.dumps(lst) if opts["--json"] else text(lst, so))
            return 0
        e = resolve(lst, words)
        if opts["--tmux"]:
            wid = tmux_start(lst, words, e, opts["--goto"])
            print(json.dumps({"window": wid, "name": e["name"], "dir": lst["dir"]}) if opts["--json"] else
                  so.say("started %s in tmux window %s" % (e["label"], wid)))
            return 0
        if opts["--goto"]:
            if not os.environ.get("TMUX"):
                raise RunError("not inside tmux ($TMUX is unset)")
            if not e["window"]:
                raise RunError("%s has no tmux window" % e["label"])
            goto(e["window"])
            print(json.dumps({"window": e["window"], "name": e["name"]}) if opts["--json"] else
                  so.say("showing %s (%s)" % (e["label"], e["window"])))
            return 0
        sys.stdout.flush()
        if not sys.stdin.isatty():  # (no terminal: no interactive bash, no job-control warnings)
            os.chdir(lst["dir"])
            argv = direct_argv(lst, words)
            os.execvp(argv[0], argv)
        os.execvp("bash", ["bash", "-ic", shell_line(lst, words)])  # (its exit code is ours; Ctrl-C reaches it)
    except (RunError, OSError, subprocess.SubprocessError) as e:
        sys.stderr.write("%s: %s\n" % (se("error", "aic"), se.auto(style.printable(str(e)))))
        return 1
