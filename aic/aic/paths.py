"""Project/session discovery and small file helpers shared by every command."""
import contextlib
import json
import os
import re
import stat
import time

from . import userstate

# (fcntl, glob, shutil and tempfile are imported where they are used: `aic hook` imports this module on every
# worker tool call, and most of its runs need none of them)

AIC = ".aic"


def find_root(start=None):
    """Nearest ancestor of `start` that contains .aic/, or None."""
    d = os.path.abspath(start or os.getcwd())
    while True:
        if os.path.isdir(os.path.join(d, AIC)):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def init_root(start=None):
    """Where `aic init` creates .aic/: an existing root above, else the cwd.
    (Not the git root: the worker's cwd is what Claude Code keys sessions by.)"""
    return find_root(start) or os.path.abspath(start or os.getcwd())


def aic_dir(root):
    return os.path.join(root, AIC)


def session_dir(root, sid):
    return os.path.join(root, AIC, "sessions", sid)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    write_text(path, json.dumps(data, ensure_ascii=False))


@contextlib.contextmanager
def locked(path):
    """Exclusive advisory lock on `path`.lock for read-modify-write cycles."""
    import fcntl
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def update_json(path, **changes):
    """Re-read under a lock and set only `changes`, so concurrent compile/ask/
    submit processes never revert each other's keys."""
    with locked(path):
        data = read_json(path, {})
        data = data if isinstance(data, dict) else {}  # (a broken or hostile file is started over)
        data.update(changes)
        write_json(path, data)
        return data


def write_text(path, text):
    """Atomic write (tmp + rename) so editors never see half a file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = _mkstemp(os.path.dirname(path), ".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


_TMP_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789_"


def _mkstemp(d, prefix):
    """tempfile.mkstemp(dir=d, prefix=prefix) without importing tempfile (and random): the same flags (a new
    file, never through a symlink, mode 0600) and names (prefix + 8 random characters of the same alphabet)."""
    flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0) \
        | getattr(os, "O_BINARY", 0)
    for _ in range(10000):  # (tempfile.TMP_MAX)
        name = prefix + "".join(_TMP_CHARS[b % len(_TMP_CHARS)] for b in os.urandom(8))
        p = os.path.abspath(os.path.join(d, name))
        try:
            return os.open(p, flags, 0o600), p
        except FileExistsError:
            continue
    raise FileExistsError(17, "No usable temporary file name found")


def read_text(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return default


def append_jsonl(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def read_jsonl(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def last_seq(sdir):
    """`seq` of the session's newest trace event (0: none yet): read_jsonl(...)[-1], read from the file's end (in
    blocks, back to the last line that parses) instead of parsing every line from the first."""
    try:
        f = open(os.path.join(sdir, "trace.jsonl"), "rb")
    except OSError:
        return 0
    with f:
        try:
            pos = f.seek(0, os.SEEK_END)
        except OSError:
            pos = None
        if pos is None:  # (not seekable: read it all, as read_jsonl does)
            tr = read_jsonl(os.path.join(sdir, "trace.jsonl"))
            return tr[-1].get("seq", 0) if tr else 0
        head, step = b"", 8192
        while True:
            n = min(pos, step)
            pos -= n
            f.seek(pos)
            buf = f.read(n) + head
            parts = re.split(rb"[\r\n]", buf)  # (the line ends of text mode: \n, \r\n, \r)
            head = parts.pop(0) if pos else b""  # (the first may go on before this block: read with the next)
            for line in reversed(parts):
                text = line.decode("utf-8").strip()
                if text:
                    try:
                        ev = json.loads(text)
                    except ValueError:
                        continue
                    return ev.get("seq", 0)
            if not pos:
                return 0
            step = min(step * 4, 1 << 20)


def control(root, sid, kind, **extra):
    """Record a hold/submit/... in control.jsonl (the watcher puts it in the trace)."""
    ev = {"ts": now(), "kind": kind}
    ev.update(extra)
    append_jsonl(os.path.join(session_dir(root, sid), "control.jsonl"), ev)


def claude_project_dir(root):
    """~/.claude/projects/<encoded root> — where Claude Code keeps transcripts."""
    enc = re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(root))
    return os.path.join(os.path.expanduser("~/.claude/projects"), enc)


def compiler_ids(root):
    return set(read_json(os.path.join(aic_dir(root), "compilers.json"), []) or [])


def add_compiler_id(root, sid):
    p = os.path.join(aic_dir(root), "compilers.json")
    with locked(p):
        write_json(p, sorted(set(read_json(p, []) or []) | {sid}))


def forget_compiler(root, sid, where=None):
    """Drop a finished compiler session: its id and its transcript (in `where`, default the project's). -> done;
    a transcript that can't be deleted keeps its id: a listed id keeps it out of the worker pickers."""
    if not isinstance(sid, str) or not re.fullmatch(r"[0-9a-f-]{36}", sid):
        return False
    base = os.path.join(where or claude_project_dir(root), sid)
    with contextlib.suppress(OSError):
        os.unlink(base + ".jsonl")
    if os.path.lexists(base + ".jsonl"):
        return False
    import shutil
    shutil.rmtree(base, ignore_errors=True)
    p = os.path.join(aic_dir(root), "compilers.json")
    with locked(p):
        write_json(p, sorted(set(read_json(p, []) or []) - {sid}))
    return True


# -- one conversation, several session ids -----------------------------------------
# Claude Code can go on with a session in another process, under a new id and in a new transcript (a copy of the old
# lines, then the new ones): the old transcript then ends with a `continued-in` line. To aic it is one session, and its
# id is the first one. Only that line links two ids. What was found is kept in the user's state dir, so a hook finds it
# with one read: next/<id>.json and prev/<id>.json, {"id"}.
_ID = re.compile(r"[\w-]{1,128}\Z")
_LINKS = {}  # (root, "next" | "prev", id) -> id, or None: not kept when this process looked
_ENDS = {}  # (transcript, id) -> ((size, mtime), the id it is continued in)
_FROM = {}  # transcript -> the ids it says it was made from
_FIRST = set()  # (root, id) whose transcript says it was made from no session


def _part(path, n, end=False):
    """The first (`end`: last) `n` bytes of a regular file; b"" when it is none (never blocks)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except (OSError, TypeError, ValueError):
        return b""
    try:
        st = os.fstat(fd)
        return (os.pread(fd, n, max(0, st.st_size - n) if end else 0) if stat.S_ISREG(st.st_mode) else b"")
    except OSError:
        return b""
    finally:
        os.close(fd)


def _record(root, sid):
    """workers/<sid>.json as it is, or None."""
    try:
        w = json.loads(_part(os.path.join(aic_dir(root), "workers", sid + ".json"), 1 << 20))
    except ValueError:
        return None
    return w if isinstance(w, dict) else None


def _transcript(root, sid):
    """Where session id `sid` has its own transcript: its record says (one that went on under another id: beside that
    one's), else Claude Code's directory for the project."""
    w, first, n = _record(root, sid), sid, 0
    while not w and n < 100:  # (its events go to the first id's record)
        first, n = _kept(root, "prev", first), n + 1
        if not first:
            break
        w = _record(root, first)
    p = w.get("transcript_path") if w else None
    if not (isinstance(p, str) and p):
        return os.path.join(claude_project_dir(root), sid + ".jsonl")
    return p if w.get("current", first) == sid else os.path.join(os.path.dirname(p), sid + ".jsonl")


def _json_line(line, kind):
    try:
        r = json.loads(line)
    except ValueError:
        return None
    return r if isinstance(r, dict) and r.get("type") == kind else None


def _continued(path, sid):
    """The id that transcript `path` of session `sid` says it is continued in, or None."""
    try:
        st = os.stat(path)
    except (OSError, TypeError, ValueError):
        return None
    key = st.st_size, st.st_mtime_ns
    if _ENDS.get((path, sid), (None,))[0] != key:
        got, tail = None, _part(path, 1 << 14, True)
        if b'"continued-in"' in tail:
            for line in tail.split(b"\n"):
                r = _json_line(line, "continued-in") or {}
                to = r.get("continuedInSessionId")
                if isinstance(to, str) and _ID.match(to) and r.get("sessionId") == sid != to:
                    got = to
        _ENDS[path, sid] = key, got
    return _ENDS[path, sid][1]


def _derived(path):
    """The session ids transcript `path` says it was made from (a move, but also any fork): where to look for the
    line that tells. None: it does not say (an older Claude Code, or nothing written yet)."""
    if path not in _FROM:
        head = _part(path, 1 << 16)
        i = head.find(b'"derived-from"')
        if i < 0:
            return None
        a, b = head.rfind(b"\n", 0, i) + 1, head.find(b"\n", i)
        r = _json_line(head[a:b if b >= 0 else len(head)], "derived-from")
        if not r:
            return None
        ss = r.get("sessions")
        _FROM[path] = [s["id"] for s in (ss if isinstance(ss, list) else []) if isinstance(s, dict)
                       and isinstance(s.get("id"), str) and _ID.match(s["id"])]
    return _FROM[path]


def _kept(root, which, sid):
    key = root, which, sid
    if key not in _LINKS:
        r = userstate.read_json(userstate.path(root, which, sid + ".json"))
        to = r.get("id") if isinstance(r, dict) else None
        _LINKS[key] = to if isinstance(to, str) and _ID.match(to) else None
    return _LINKS[key]


def _link(root, old, new):
    for which, a, b in (("next", old, new), ("prev", new, old)):
        if _LINKS.get((root, which, a)) != b:
            _LINKS[root, which, a] = b
            with contextlib.suppress(OSError):  # (not kept: found again)
                userstate.write_json(userstate.path(root, which, a + ".json"), {"id": b})


def _after(root, sid, path=None):
    """The id session `sid` is continued in, or None."""
    to = _kept(root, "next", sid)
    if not to:
        to = _continued(path or _transcript(root, sid), sid)
        if to:
            _link(root, sid, to)
    return to


def _before(root, sid, path=None, scan=True):
    """The id session `sid` continues, or None. `path`: its transcript as Claude Code itself names it (the hook): only
    that one and those beside it are read then. `scan`: when it does not say what it was made from, look at every
    worker's."""
    old = _kept(root, "prev", sid)
    if old or (root, sid) in _FIRST:
        return old
    mine = path or _transcript(root, sid)
    ids = _derived(mine)
    if ids == []:
        _FIRST.add((root, sid))
    if ids is None and scan:
        try:
            ids = [n[:-5] for n in os.listdir(os.path.join(aic_dir(root), "workers")) if n.endswith(".json")]
        except OSError:
            pass
    for x in ids or ():
        if x != sid and _ID.match(x) and _continued(os.path.join(os.path.dirname(mine), x + ".jsonl") if path
                                                    else _transcript(root, x), x) == sid:
            _link(root, x, sid)
            return x
    return None


def canonical(root, sid, path=None, scan=True):
    """The id aic knows session `sid` by: the first of its conversation (`path`, `scan`: see _before)."""
    seen = [sid]
    while isinstance(seen[-1], str) and _ID.match(seen[-1]) and len(seen) < 100:
        old = _before(root, seen[-1], path, scan)
        if not old or old in seen:
            break
        seen.append(old)
        path = path and os.path.join(os.path.dirname(path), old + ".jsonl")
    return seen[-1]


def chain(root, sid):
    """Every id of `sid`'s conversation, the first (canonical) to the newest (current)."""
    ids = [canonical(root, sid)]
    while isinstance(ids[-1], str) and _ID.match(ids[-1]) and len(ids) < 100:
        new = _after(root, ids[-1])
        if not new or new in ids:
            break
        ids.append(new)
    return ids


def current(root, sid):
    """The newest id of session `sid`'s conversation: what Claude Code calls it now."""
    return chain(root, sid)[-1]


def merged(ids, records):
    """One record of the conversation `ids` from those of its ids: what runs is the one last heard of, the pane is the
    newest one known, with the process that shows it there (pane_pid, pane_tty). `current`: the newest id (`resumed`:
    the human took up an older one again, that one)."""
    rs = sorted((r for r in records if r), key=lambda r: r.get("updated") or 0)
    if not rs or len(ids) == 1:
        return rs[-1] if rs else None
    last = ([r for r in rs if r.get("state") != "ended"] or rs)[-1]
    had = last.get("current") or last.get("session_id")
    now = had if last.get("resumed") and had in ids else ids[-1]
    w = dict(last, session_id=ids[0], current=now)
    if now != had and isinstance(w.get("transcript_path"), str):  # (it has not reported yet)
        w["transcript_path"] = os.path.join(os.path.dirname(w["transcript_path"]), now + ".jsonl")
    shown = next((r for r in reversed(rs) if r.get("pane")), None)
    if shown:
        w.update(pane=shown["pane"], tmux_socket=shown.get("tmux_socket"), paned=True,
                 pane_pid=shown.get("pane_pid") or shown.get("pid"), pane_tty=shown.get("pane_tty") or shown.get("tty"))
    w["prompted"] = max(r.get("prompted") or 0 for r in rs)
    return w


def workers(root):
    """Hook-registered workers, most recently updated first; a conversation that went on under other ids once."""
    import glob
    recs = {}
    for p in glob.glob(os.path.join(aic_dir(root), "workers", "*.json")):
        w = read_json(p)
        if isinstance(w, dict) and w.get("session_id"):
            recs[w["session_id"]] = w
    old = {}
    for sid, w in recs.items():
        if isinstance(sid, str) and _ID.match(sid):
            new = _after(root, sid, w.get("transcript_path") if not w.get("current") else None)
            if new:
                old[new] = sid
    out, done = [], set()
    for sid, w in recs.items():
        if sid in done:
            continue
        if sid in old or _LINKS.get((root, "next", sid)) or _kept(root, "prev", sid):
            ids = chain(root, sid)
            done.update(ids)
            w = merged(ids, [recs.get(i) for i in ids])
        out.append(w)
    out.sort(key=lambda w: w.get("updated", 0), reverse=True)
    return out


def background(w):
    """A session of Claude Code's own (a spare, or one started from its list of agents): it never had a tmux pane, and
    goes on with no conversation. Never attached on its own, never sent to. (An older hook did not say `paned`.)"""
    return "pane" in w and not w["pane"] and not w.get("paned") and not w.get("current") \
        and ("paned" in w or w.get("state") != "ended")


def _auto_key(w):
    # Sticky: rank by the last time the human *started* something there
    # (prompt/session start), not by tool calls, so two busy workers don't
    # make aic flip between them on every tool call.
    return (w.get("state") != "ended", w.get("prompted", 0), w.get("updated", 0))


def worker(root, sid):
    """Session `sid`'s record (any id of its conversation), or None."""
    ids = chain(root, sid)
    if len(ids) == 1:
        return read_json(os.path.join(aic_dir(root), "workers", ids[0] + ".json"))
    return merged(ids, [_record(root, i) for i in ids])


def transcript_sessions(root):
    """Sessions found on disk (covers workers started before `aic init`): a conversation once, by its first id, with
    its newest transcript."""
    import glob
    skip = compiler_ids(root)
    out = []
    for p in glob.glob(os.path.join(claude_project_dir(root), "*.jsonl")):
        sid = os.path.basename(p)[:-6]
        if sid in skip:
            continue
        if _ID.match(sid) and _after(root, sid, p):
            continue
        out.append({"session_id": canonical(root, sid, p, False), "transcript_path": p,
                    "updated": os.path.getmtime(p)})
    out.sort(key=lambda s: s["updated"], reverse=True)
    return out


def pinned(root):
    sid = read_text(os.path.join(aic_dir(root), "current")).strip()
    return sid or None


def attached(root):
    """The worker session aic follows: pinned, else most recent hook-registered,
    else most recent transcript on disk."""
    sid = pinned(root)
    if sid:
        return canonical(root, sid)
    every = workers(root)
    ws = sorted((w for w in every if not background(w)), key=_auto_key, reverse=True)
    if ws:
        return ws[0]["session_id"]
    ts = [t for t in transcript_sessions(root) if t["session_id"] not in [w["session_id"] for w in every]]
    return ts[0]["session_id"] if ts else None


def transcript_path(root, sid):
    w = worker(root, sid)
    if w and w.get("transcript_path"):
        return w["transcript_path"]
    p = os.path.join(claude_project_dir(root), current(root, sid) + ".jsonl")
    return p if os.path.exists(p) else None


def proc_stat(pid):
    """The fields of /proc/<pid>/stat after the command name (state, ppid,
    pgrp, session, tty_nr, tpgid, ...), or None (gone, or not Linux)."""
    try:
        with open("/proc/%d/stat" % int(pid)) as f:
            return f.read().rsplit(")", 1)[1].split()
    except (OSError, ValueError, IndexError, TypeError):
        return None


def tty(pid):
    """The terminal on `pid`'s stdin, or None."""
    try:
        t = os.readlink("/proc/%d/fd/0" % int(pid))
    except (OSError, ValueError, TypeError):
        return None
    return t if t.startswith("/dev/pts/") or t.startswith("/dev/tty") else None


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def started(pid):
    """When process `pid` started, in clock ticks since boot, as text; None: gone, or not Linux."""
    st = proc_stat(pid)
    return st[19] if st and len(st) > 19 else None


def watching(root):
    """The pid of the project's running `aic watch`, or None. watch.pid outlives a killed one, and its pid may be
    another program's by now: the second line says when it started (none: an older aic's, its command tells)."""
    pid, _, at = read_text(os.path.join(aic_dir(root), "watch.pid")).strip().partition("\n")
    if not pid_alive(pid):
        return None
    if at.strip():
        ok = started(pid) in (None, at.strip())
    else:
        try:
            with open("/proc/%d/cmdline" % int(pid), "rb") as f:
                ok = b"watch" in f.read().split(b"\0")
        except OSError:
            ok = True
    return int(pid) if ok else None


def now():
    return time.time()
