"""`aic watch`: tail the transcripts of the project's live workers and of the attached one (plus human/control
logs) into each one's trace.jsonl and keep its touched.json current. No AI involved.

The trace is append-only and its numbering (`seq`) is stable: the watcher
persists its read offsets and parser state in watch.json and resumes from
them. It rebuilds from scratch only when that state is missing or does not
match the trace (the rebuild is written as a new file so editors reload).
"""
import glob
import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime

from . import paths, style, usage
from .transcript import Parser

POLL = 0.3
SKIP_DIRS = {".git", ".aic", ".omc", ".claude", "node_modules", "__pycache__", ".venv", "venv",
             "dist", "build", ".next", ".cache", "target", "coverage", ".pytest_cache", "out"}
MAX_FILE = 512 * 1024
MAX_FILES = 5000
AGENT_TOOLS = ("Agent", "Task")
AGENT_QUIET = 120  # s without a transcript write after which an unfinished subagent counts as stopped
AGENT_STUCK = 1800  # ...even with a call in flight (its process was killed mid-call)
IN_FLIGHT = 120  # s an Edit/Write without a result is waited for (its change is its own, not a Bash call's)
BASH_IN_FLIGHT = 660  # ...and a Bash call (Claude Code stops one after 10 min)
SLACK = 0.05  # s a file's time may be off the transcripts' (the kernel's clock ticks every few ms)
FRESH = 0.5  # s a call may be in no transcript yet: with several sessions, a change this new is credited a bit later
MAX_GAPS = 50
LOOK = 1.0  # s between two looks for sessions that started or ended (reading every worker's record)


def log(msg, warn=False):
    st = style.Style(sys.stdout)
    sys.stdout.write("%s %s\n" % (st("warning" if warn else "head", "aic watch:"), st.auto(msg)))
    sys.stdout.flush()


def to_ts(v):
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
    return paths.now()


# -- touched-line bookkeeping -------------------------------------------------
def apply_hunks(ranges, hunks, event_id, actor):
    """Move existing ranges through each hunk, then add the hunk's new lines.

    Hunks come in order with `start` in new-file coordinates, so once earlier
    hunks are applied the current file agrees with that numbering up to here.
    Context lines map 1:1, '-' lines vanish, everything after shifts by delta.
    """
    for h in hunks:
        if not isinstance(h, dict):
            continue
        start = int(h.get("start") or 1)
        lines = [l for l in (h.get("lines") or []) if isinstance(l, str)]
        o = n = start
        mapping, added = {}, []
        for l in lines:
            c = l[:1]
            if c == "-":
                o += 1
            elif c == "+":
                added.append(n)
                n += 1
            else:
                mapping[o] = n
                o += 1
                n += 1
        old_end, delta = o, n - o  # old lines [start, old_end) were covered

        def move(line, start=start, old_end=old_end, delta=delta, mapping=mapping):
            if line < start:
                return line
            if line >= old_end:
                return line + delta
            return mapping.get(line)  # None: the line was deleted

        kept = []
        for r in ranges:
            s = r["start"]
            while s <= r["end"] and move(s) is None:
                s += 1
            e = r["end"]
            while e >= s and move(e) is None:
                e -= 1
            if s <= e:
                kept.append(dict(r, start=move(s), end=move(e)))
        ranges[:] = kept
        if not added and lines:
            added = [start]  # pure deletion: mark where it happened
        run = None
        for p in added:
            if run and p == run["end"] + 1:
                run["end"] = p
            else:
                run = {"start": p, "end": p, "event": event_id, "actor": actor}
                ranges.append(run)
    ranges.sort(key=lambda r: r["start"])


def _flat(line):
    """A line as Claude Code's patches have it: each leading tab as two spaces, no CR."""
    return re.sub(r"\A\t+", lambda m: "  " * len(m.group()), line).rstrip("\r")


def undo_hunks(lines, hunks):
    """`lines`, a file with an edit's `hunks` in it, without them; None: they are not in it. A hunk that something
    moved since is looked for: the place nearest to where it was that has its lines."""
    out = list(lines)
    for h in reversed(hunks):
        ls = [l for l in h.get("lines") or [] if isinstance(l, str) and l[:1] != "\\"]
        new, at = [_flat(l[1:]) for l in ls if l[:1] != "-"], max(int(h.get("start") or 1) - 1, 0)
        flat, count = [_flat(l) for l in out], h.get("count")
        if isinstance(count, int) and count > len(new) == len(ls):  # (a long new file's: transcript.MAX_HUNK_LINES)
            if flat[:len(new)] != new or len(out) < count:
                return None
            out = out[count:]
            continue
        if flat[at:at + len(new)] != new:
            at = min((i for i in range(len(flat) - len(new) + 1) if flat[i:i + len(new)] == new),
                     key=lambda i: abs(i - at), default=None)
            if at is None:
                return None
        was, k = [], at
        for l in ls:
            if l[:1] == "-":
                was.append(l[1:])
            else:
                was += [out[k]] * (l[:1] != "+")
                k += 1
        out[at:k] = was
    return out


def redo_hunks(lines, hunks):
    """`lines`, a file without an edit's `hunks`, with them; None: what they change is not in it."""
    back, moved = [], 0
    for h in hunks:
        ls = [l for l in h.get("lines") or [] if isinstance(l, str) and l[:1] != "\\"]
        new, old = sum(l[:1] != "-" for l in ls), sum(l[:1] != "+" for l in ls)
        if isinstance(h.get("count"), int) and h["count"] > new:  # (a cut one)
            return None
        back.append({"start": int(h.get("start") or 1) - moved, "count": old, "lines": [
            {"+": "-", "-": "+"}.get(l[:1], l[:1]) + l[1:] for l in ls]})
        moved += new - old
    return undo_hunks(lines, back)


def _size(old, new):
    return sum(len(h["lines"]) for h in diff_hunks(old, new))


def _keep(old, new):
    """`new` with the lines that only differ from `old`'s as patches write them (_flat) as `old` has them."""
    import difflib
    a, b, out = [_flat(l) for l in old], [_flat(l) for l in new], list(new)
    if a == b:
        return list(old)
    for i, j, n in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        out[j:j + n] = old[i:i + n]
    return out


# -- file snapshots: catch edits the worker makes through Bash ----------------
def _read_lines(path):
    try:
        if os.path.getsize(path) > MAX_FILE:
            return None
        with open(path, "rb") as f:
            data = f.read()
        if b"\0" in data[:4096]:
            return None
        return data.decode("utf-8", "replace").splitlines()
    except OSError:
        return None


def list_files(root):
    """Project files: git's view when available (respects .gitignore)."""
    try:
        p = subprocess.run(["git", "-c", "core.fsmonitor=", "-C", root, "ls-files", "-co", "--exclude-standard", "-z"],
                           capture_output=True, timeout=10)
        if p.returncode == 0:
            out = [rel for rel in p.stdout.decode("utf-8", "replace").split("\0")
                   if rel and not any(part in SKIP_DIRS for part in rel.split("/")[:-1])]
            return out[:MAX_FILES]
    except (OSError, subprocess.SubprocessError):
        pass
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for name in files:
            out.append(os.path.relpath(os.path.join(d, name), root))
            if len(out) >= MAX_FILES:
                return out
    return out


class Snapshot:
    """{rel: (mtime_ns, size, lines)}; a rescan reads only files whose stat changed.
    A file counts as deleted only if it is really gone (never because a
    listing was capped)."""

    def __init__(self, root):
        self.root = root
        self.files = {}
        self.at = paths.now()
        self.scanned = False
        self.rescan()
        self.scanned = True

    def _stat(self, rel):
        try:
            st = os.stat(os.path.join(self.root, rel))
            return st.st_mtime_ns, st.st_size
        except OSError:
            return None

    def read(self, rel):
        """What `files` would have for it now: None when it is gone or not text."""
        st = self._stat(rel)
        lines = _read_lines(os.path.join(self.root, rel)) if st else None
        return None if lines is None else (st[0], st[1], lines)

    def changed_at(self, rel):
        """(when the file last changed, False), or, when it is gone, (the latest it can have been deleted, True)."""
        p = os.path.join(self.root, rel)
        try:
            return os.stat(p).st_ctime, False  # (not mtime: `mv` and `cp -p` keep it)
        except OSError:
            while True:
                p = os.path.dirname(p)
                try:
                    return os.stat(p).st_mtime, True
                except OSError:
                    if p in ("", os.sep):
                        return paths.now(), True

    def rescan(self, skip=(), later=lambda rel: False):
        """-> {rel: (old_lines, new_lines)} for files that changed since the last scan (`skip`, and those `later`
        says yes to: left for a later one)."""
        first = not self.scanned
        changed = {}
        for rel in set(list_files(self.root)) | set(self.files):
            if rel in skip:
                continue
            old = self.files.get(rel)
            st = self._stat(rel)
            if st is None:
                if old is not None and not later(rel):
                    del self.files[rel]
                    changed[rel] = (old[2], [])
                continue
            if old is not None and (old[0], old[1]) == st:
                continue
            if not first and later(rel):
                continue
            lines = _read_lines(os.path.join(self.root, rel))
            if lines is None:
                self.files.pop(rel, None)
                continue
            self.files[rel] = (st[0], st[1], lines)
            if old is None:
                if not first:
                    changed[rel] = ([], lines)
            elif old[2] != lines:
                changed[rel] = (old[2], lines)
        return changed


def diff_hunks(old, new):
    """Hunks in PROTOCOL format (no context) turning `old` lines into `new`."""
    import difflib
    hunks = []
    sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        lines = ["-" + l for l in old[i1:i2]] + ["+" + l for l in new[j1:j2]]
        hunks.append({"start": j1 + 1, "count": j2 - j1, "lines": lines})
    return hunks


def _command(t):
    """The command of a Bash call (one of transcript.Parser.tools), or ""."""
    c = ((t or {}).get("input") or {}).get("command")
    return c if isinstance(c, str) else ""


def _uuids(path, upto):
    """The uuids of the records in the first `upto` bytes of a transcript."""
    out = set()
    try:
        with open(path, "rb") as f:
            for raw in f.read(upto).splitlines():
                if b'"uuid"' in raw:
                    try:
                        out.add(json.loads(raw).get("uuid"))
                    except (ValueError, AttributeError):
                        continue
    except OSError:
        pass
    return out - {None}


def _both(a, b):
    """The times that are in both lists of [from, to]."""
    got = [[max(x[0], y[0]), min(x[1], y[1])] for x in a for y in b]
    return sorted(g for g in got if g[0] < g[1])


class Session:
    """One worker session: its transcript and logs, read into its trace. Claude Code can go on with it under a new
    id (it moves it to the background): the old transcript then ends with a `continued-in` line, and the new one
    starts as a copy of the old. All of them are read here, in order, each record (its uuid) once: to aic it stays
    the one session, `sid` being its first id (paths.canonical)."""

    def __init__(self, root, sid):
        self.root, self.sid = root, sid
        self.dir = paths.session_dir(root, sid)
        os.makedirs(self.dir, exist_ok=True)
        self.parser = Parser(root)
        self.offsets, self.saved = {}, None  # saved: the offsets as last written
        self.seq = 0
        self.touched = {}
        self.agents = {}  # subagent id -> {seq, calls, tool, type, description, parser}
        self.index = None  # agents.json as last written
        self.gaps = [[0, paths.now()]]  # [from, to]: when nobody watched, so edits made through Bash are not known
        self.trace_path = os.path.join(self.dir, "trace.jsonl")
        self.ids, self.files, self.seen = [sid], [], {}  # its ids, its transcripts (read_transcript), and the uuids
        self.stuck = set()  # read, of those that have copies (read_copies); stuck: ids absorb() failed on
        self._first()
        self.commands = {}  # what the Bash calls that returned in this tick ran, whole: {event id: command}
        self.before = []  # the events there already were (for what is done before the first tick)
        if self.resume():
            log("resumed %s at seq %d" % (sid, self.seq))
        else:
            self.rebuild()
        for aid, evs in self.read_agents()[1].items():
            self.emit_agent(aid, evs)
            self.before += evs
        self.save_state()
        self.count_usage()

    # -- persisted state -----------------------------------------------------
    def _state_path(self):
        return os.path.join(self.dir, "watch.json")

    def save_state(self):
        self.saved = dict(self.offsets)
        paths.write_json(self._state_path(), {
            "session_id": self.sid, "seq": self.seq, "offsets": self.offsets, "saved": paths.now(), "gaps": self.gaps,
            "parser": self.parser.to_state(),
            "agents": {aid: dict(a, parser=a["parser"].to_state()) for aid, a in self.agents.items()}})

    def resume(self):
        st = paths.read_json(self._state_path())
        last = paths.last_seq(self.dir)
        if not (isinstance(st, dict) and st.get("session_id") == self.sid and st.get("seq") == last
                and isinstance(st.get("offsets"), dict)):
            return False
        self.seq = last
        self.offsets = st["offsets"]
        self.parser.from_state(st.get("parser") or {})
        # Bash edits made while no one watched were not seen (a state from before `gaps`: none of the subagents')
        known = isinstance(st.get("gaps"), list) and isinstance(st.get("saved"), (int, float))
        self.gaps = st["gaps"][-MAX_GAPS:] + [[st["saved"], paths.now()]] if known else [[0, paths.now()]]
        for aid, a in (st.get("agents") or {}).items():
            if not isinstance(a, dict):
                continue
            sub = os.path.join(self.dir, "agents", aid + ".jsonl")
            tr = paths.read_jsonl(sub)
            if (tr[-1].get("seq", 0) if tr else 0) != a.get("seq"):  # (a crash between its append and save_state)
                if os.path.exists(sub):
                    os.unlink(sub)
                for k in [k for k in self.offsets if (k + ":").startswith("agent:%s:" % aid)]:
                    del self.offsets[k]
                self.gaps = [[0, paths.now()]]
                continue  # read again from the start (its Bash edits are not in the transcript)
            p = Parser(self.root, sidechain=True)
            p.from_state(a.get("parser") or {})
            self.agents[aid] = dict(a, parser=p)
        t = paths.read_json(os.path.join(self.dir, "touched.json"), {})
        self.touched = t if isinstance(t, dict) else {}
        return True

    def rebuild(self):
        """Everything that already exists, merged by time, written as a new
        file (new inode) so editors know to reload instead of appending."""
        for p in glob.glob(os.path.join(self.dir, "agents", "*.jsonl")):
            os.unlink(p)  # re-read from the start below (and their readers see the files go)
        evs = self.read_transcript() + self.read_side("human.jsonl") + self.read_side("control.jsonl")
        evs.sort(key=lambda e: e["ts"])
        turn = 0
        for ev in evs:
            if ev["kind"] == "prompt":
                turn = ev["turn"]
            elif ev.get("side"):
                ev["turn"] = turn
        final, self.trace_path = self.trace_path, self.trace_path + ".new"
        open(self.trace_path, "w").close()
        try:
            self.emit(evs, force=True)
            os.replace(self.trace_path, final)
        finally:
            self.trace_path = final
        self.before = evs
        log("rebuilt %s (%d events)" % (self.sid, len(evs)))

    # -- reading -------------------------------------------------------------
    def _new_records(self, path, key):
        """Complete new JSON objects since the last read (partial lines wait)."""
        if not path or not os.path.exists(path):
            return []
        off = self.offsets.get(key, 0)
        size = os.path.getsize(path)
        if size < off:
            off = 0
        if size == off:
            return []
        with open(path, "rb") as f:
            f.seek(off)
            chunk = f.read()
        end = chunk.rfind(b"\n")
        if end < 0:
            return []
        self.offsets[key] = off + end + 1
        out = []
        for raw in chunk[: end + 1].splitlines():
            try:
                rec = json.loads(raw)
            except ValueError:
                continue
            if isinstance(rec, dict):
                out.append(rec)
        return out

    # -- its transcripts -------------------------------------------------------
    def _first(self):
        """Its first transcript, and those that go on from it by what they say now."""
        rec = paths.read_json(os.path.join(paths.aic_dir(self.root), "workers", self.sid + ".json"), {})
        known = (rec.get("transcript_path") if isinstance(rec, dict) else None) \
            or paths.transcript_path(self.root, self.sid)
        own = known and os.path.join(os.path.dirname(known), self.sid + ".jsonl")
        self.files = [own if own and os.path.exists(own) else known] if known else []
        for p in self.files:  # (it grows)
            try:
                with open(p, "rb") as f:
                    lines = [l for l in f if b'"continued-in"' in l]
            except OSError:
                continue
            for l in lines:
                try:
                    self._follow(json.loads(l), p)
                except ValueError:
                    continue

    def _follow(self, rec, path):
        """`rec`, of transcript `path`, may say that the session goes on in another."""
        sid = rec.get("continuedInSessionId") if isinstance(rec, dict) and rec.get("type") == "continued-in" else None
        if not isinstance(sid, str) or not re.match(r"[\w-]+\Z", sid) or sid in self.ids:
            return
        w = paths.read_json(os.path.join(paths.aic_dir(self.root), "workers", sid + ".json"), {})
        p = (w.get("transcript_path") if isinstance(w, dict) else None) or os.path.join(
            os.path.dirname(path), sid + ".jsonl")
        self.ids.append(sid)
        if p not in self.files:
            self.files.append(p)
            log("%s goes on as %s" % (self.sid, sid))

    def read_copies(self, parser, files, key):
        """The events of the new records of transcripts `files`, each a copy of the one before it that went on."""
        evs = []
        for i, p in enumerate(files):  # (self.files grows while its transcripts are read)
            keys = [key if n == 0 else "%s:%s" % (key, x) for n, x in enumerate(files)]
            if len(files) > 1 and key not in self.seen:
                self.seen[key] = set().union(*(_uuids(x, self.offsets.get(k, 0)) for k, x in zip(keys, files)))
            evs += self._feed(parser, p, keys[i], self.seen.get(key))
        return evs

    def _feed(self, parser, path, key, seen=None):
        """The events of the new records of transcript `path`; a tool's has `done`, when it returned (`ts`: when
        it was called), which orders the edits of agents working at once. seen: uuids to skip, the new ones added."""
        evs = []
        for rec in self._new_records(path, key):
            if seen is not None and rec.get("uuid"):
                if rec["uuid"] in seen:
                    continue
                seen.add(rec["uuid"])
            if not parser.sidechain:
                self._follow(rec, path)
            running = dict(parser.tools)
            try:
                got = parser.feed(rec)
            except Exception as e:  # one odd record must not stop the trace
                log("skipped a transcript record: %r" % e, warn=True)
                continue
            for ev in got:
                ev["ts"] = to_ts(ev.get("ts"))
                if ev["kind"] == "tool":
                    ev["done"] = to_ts(rec["timestamp"]) if rec.get("timestamp") else ev["ts"]
                    if ev["tool"] == "Bash":
                        self.commands[ev["id"]] = _command(running.get(ev["id"][2:]))
                evs.append(ev)
        return evs

    def read_transcript(self):
        if not self.files:
            self._first()
        return self.read_copies(self.parser, self.files, "transcript")

    def read_side(self, name):
        return [ev for ev in map(self._side, self._new_records(os.path.join(self.dir, name), name)) if ev]

    def _side(self, rec):
        """The event of a line of human.jsonl or control.jsonl, or None."""
        ts = to_ts(rec.get("ts"))
        kind = str(rec.get("kind") or "human")
        ev = {"id": "%s-%.6f" % (kind, ts), "ts": ts, "kind": kind, "turn": self.parser.turn, "side": True}
        if kind != "human":
            return dict(ev, **{k: v for k, v in rec.items() if k not in ("ts", "kind")})
        if not isinstance(rec.get("file"), str) or not isinstance(rec.get("hunks"), list):
            return None
        return dict(ev, file=rec["file"], hunks=[h for h in rec["hunks"] if isinstance(h, dict)])

    # -- subagents ------------------------------------------------------------
    def agent_files(self):
        """{subagent id: its transcripts}: Claude Code keeps a subagent's transcript next to its parent's, <transcript
        without .jsonl>/subagents/agent-<id>.jsonl (+ .meta.json). A session that goes on under a new id has links to
        the old ones there (left out), or copies that went on."""
        out, real = {}, set()
        for f in self.files:
            for p in sorted(glob.glob(os.path.join(os.path.splitext(f)[0], "subagents", "agent-*.jsonl"))):
                if os.path.realpath(p) not in real:
                    real.add(os.path.realpath(p))
                    out.setdefault(os.path.basename(p)[len("agent-"):-len(".jsonl")], []).append(p)
        return out

    def read_agents(self):
        """What each subagent's transcript has that is new: -> (was anything read, {subagent id: its events}).
        emit_agent writes them; agents.json indexes the subagents by the trace id of the Agent call that
        started them."""
        read, out = False, {}
        for aid, files in self.agent_files().items():
            a = self.agents.get(aid)
            if a is None:
                a = self.agents[aid] = {"seq": 0, "calls": 0, "tool": None, "type": None,
                                        "description": None, "parser": Parser(self.root, sidechain=True)}
            # the meta file can come after the transcript, and gets "finished" when the subagent is done
            mt, mp = max(((os.path.getmtime(m), m) for m in (p[:-len(".jsonl")] + ".meta.json" for p in files)
                          if os.path.exists(m)), default=(None, None))
            if mt is not None and mt != a.get("meta_mtime"):
                meta = paths.read_json(mp)
                if isinstance(meta, dict) and isinstance(meta.get("toolUseId"), str):
                    a.update(tool=meta["toolUseId"], type=meta.get("agentType"), description=meta.get("description"),
                             finished=bool(meta.get("finished")), meta_mtime=mt)
                    read = True
            off = dict(self.offsets)
            evs = self.read_copies(a["parser"], files, "agent:" + aid)
            read = read or self.offsets != off
            if evs:
                out[aid] = evs
        return read, out

    def emit_agent(self, aid, evs):
        """Append a subagent's events to agents/<id>.jsonl, with its own seq."""
        a = self.agents[aid]
        os.makedirs(os.path.join(self.dir, "agents"), exist_ok=True)
        with open(os.path.join(self.dir, "agents", aid + ".jsonl"), "a", encoding="utf-8") as f:
            for ev in evs:
                a["seq"] += 1
                ev["seq"] = a["seq"]
                a["calls"] += ev["kind"] == "tool" and ev.get("via") != "Bash"
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")

    def write_index(self):
        """agents.json: {"t-<tool_use_id>": {agent, type, description, events,
        calls, state, running?, in?}}. `running` is the event of an Agent call
        still in flight (a trace has it only once it returns); `in` the subagent
        that made that call (absent: the worker itself). Written after the
        trace, so a returned call is never in neither."""
        if not self.files:
            return
        files = self.agent_files()
        parsers = [(None, self.parser)] + [(aid, a["parser"]) for aid, a in self.agents.items()]
        busy = {tid for _, p in parsers for tid in p.tools}
        index = {}
        for aid, p in parsers:
            for tid, t in p.tools.items():
                if t.get("name") in AGENT_TOOLS:
                    ev = p.running_tool(tid)
                    ev["ts"] = to_ts(ev["ts"]) if ev.get("ts") else 0.0  # (never "now": the index would change every tick)
                    index["t-" + tid] = dict({"running": ev}, **({"in": aid} if aid else {}))
        for aid, a in self.agents.items():
            if not a["tool"]:
                continue
            try:
                quiet = paths.now() - max(os.path.getmtime(p) for p in files.get(aid, []))
            except (OSError, ValueError):
                quiet = AGENT_QUIET
            sp = a["parser"]
            st = "done" if a.get("finished") or (sp.stopped and not sp.tools) else \
                "running" if a["tool"] in busy or quiet < AGENT_QUIET or (sp.tools and quiet < AGENT_STUCK) \
                else "stopped"
            index.setdefault("t-" + a["tool"], {}).update(
                agent=aid, type=a["type"], description=a["description"], events=a["seq"], calls=a["calls"], state=st)
        if index != self.index:
            paths.write_json(os.path.join(self.dir, "agents.json"), index)
            self.index = index

    # -- calls in flight ------------------------------------------------------
    def in_flight(self):
        """What has not returned yet: (the files its Edit/Write calls are about: what changed there is that call's;
        when each Bash call started, and its command)."""
        files, bash = set(), []
        for p in [self.parser] + [a["parser"] for a in self.agents.values()]:
            for t in p.tools.values():
                f, at = (t.get("input") or {}).get("file_path"), to_ts(t.get("ts"))
                if t.get("name") == "Bash" and paths.now() - at < BASH_IN_FLIGHT:
                    bash.append((at, _command(t)))
                elif t.get("name") in ("Edit", "Write", "MultiEdit") and isinstance(f, str) \
                        and paths.now() - at < IN_FLIGHT:
                    files.add(os.path.relpath(os.path.join(self.root, f), self.root))
        return files, bash

    # -- output --------------------------------------------------------------
    def emit(self, evs, force=False):
        if evs:
            with open(self.trace_path, "a", encoding="utf-8") as f:
                for ev in evs:
                    ev.pop("side", None)
                    self.seq += 1
                    ev["seq"] = self.seq
                    ranged, after = "_after" not in ev, ev.pop("_after", None)
                    f.write(json.dumps(ev, ensure_ascii=False) + "\n")
                    if ev.get("hunks") and isinstance(ev.get("file"), str) and (ranged or after is not None):
                        rs = self.touched.setdefault(ev["file"], [])
                        try:
                            if after is not None:  # (the ranges moved when the change was seen: only its own are new)
                                mine = []
                                apply_hunks(mine, ev["hunks"], ev["id"], "worker")
                                for hunks in after:
                                    apply_hunks(mine, hunks, None, None)
                                rs[:] = sorted(rs + [r for r in mine if r["event"]], key=lambda r: r["start"])
                                continue
                            apply_hunks(rs, ev["hunks"], ev["id"],
                                        "human" if ev["kind"] == "human" else "worker")
                        except (TypeError, ValueError, KeyError) as e:
                            log("bad hunk in %s: %r" % (ev["id"], e), warn=True)
        if evs or force:
            paths.write_json(os.path.join(self.dir, "touched.json"), self.touched)
        self.save_state()

    def shift(self, evs):
        """Others' edits `evs` move this session's touched lines, and are none of them."""
        moved = False
        for ev in evs:
            rs = self.touched.get(ev["file"])
            if rs:
                try:
                    apply_hunks(rs, ev["hunks"], None, None)
                except (TypeError, ValueError, KeyError):  # (said where it is emitted)
                    pass
                rs[:] = [r for r in rs if r["event"] is not None]
                moved = True
        if moved:
            paths.write_json(os.path.join(self.dir, "touched.json"), self.touched)

    def count_usage(self):
        if self.parser.last_usage:
            try:
                usage.record_worker(self.dir, self.parser.model, self.parser.last_usage, self.parser.turn)
            except Exception as e:  # display only
                log("usage: %r" % e, warn=True)

    def write(self, evs, agents, read):
        """Put a tick's events in the traces (`read`: a subagent's file had something new)."""
        said = any(k.startswith("transcript") and v != (self.saved or {}).get(k) for k, v in self.offsets.items())
        for aid, got in agents.items():
            self.emit_agent(aid, got)
        if evs:
            self.emit(evs)
        elif self.offsets != self.saved or read:
            self.save_state()
        self.write_index()
        if said:
            self.count_usage()


    # -- another id's directory -------------------------------------------------
    def absorb(self):
        """An id this session went on under may have a session directory of its own, from an aic that did not know, or
        from the moment before the `continued-in` line was there: what only that one has (Bash edits seen live, the
        human's saves, decisions, scopes) becomes this one's, and the directory is kept in moved/."""
        for sid in self.ids[1:]:
            d = paths.session_dir(self.root, sid)
            if sid in self.stuck or not os.path.isdir(d):
                continue
            try:
                self._absorb(sid, d)
            except Exception as e:  # (nothing of it is lost: it stays where it is)
                self.stuck.add(sid)
                log("can't take over %s: %r" % (d, e), warn=True)

    def _absorb(self, sid, d):
        def lines(name):
            return paths.read_text(os.path.join(d, name)).splitlines()
        for name in ("human.jsonl", "control.jsonl"):  # (a line of this one's own that was not read yet comes first)
            p = os.path.join(self.dir, name)
            if os.path.exists(p) and os.path.getsize(p) != self.offsets.get(name, 0):
                return
        # its turns by this one's numbers: the prompts have the same ids
        mine, theirs = paths.read_jsonl(self.trace_path), paths.read_jsonl(os.path.join(d, "trace.jsonl"))
        turn_of = {e["id"]: e["turn"] for e in mine if e.get("kind") == "prompt"}
        turns = {e["turn"]: turn_of[e["id"]] for e in theirs if e.get("kind") == "prompt" and e.get("id") in turn_of}
        have = {e.get("id") for e in mine}

        def new(evs):
            """Its events that no transcript has, as they were made (`made`: in their place among the others)."""
            for e in evs:
                if e.get("id") not in have and (e.get("via") == "Bash" or e.get("kind") not in (
                        "prompt", "tool", "text", "compact")):
                    e = {k: v for k, v in e.items() if k != "seq"}
                    yield dict(e, made=e.get("made", e.get("done", e["ts"]))) if e.get("via") else e
        evs = [dict(e, turn=turns.get(e.get("turn"), e.get("turn"))) for e in new(theirs)]
        known = have | {e["id"] for e in evs}
        for name in ("human.jsonl", "control.jsonl"):
            p = os.path.join(self.dir, name)
            old = set(paths.read_text(p).splitlines())
            add = [l for l in lines(name) if l.strip() and l not in old]
            if add:
                with open(p, "a", encoding="utf-8") as f:
                    f.write("".join(l + "\n" for l in add))
                self.offsets[name] = os.path.getsize(p)
            for l in add:
                try:
                    ev = self._side(json.loads(l))
                except (ValueError, AttributeError):
                    continue
                if ev and ev["id"] not in known:  # (no watcher had read it)
                    evs.append(ev)
        # the human's saves it already told the worker of stay told
        st, own = (paths.read_json(os.path.join(x, "state.json"), {}) or {} for x in (d, self.dir))
        upto = st.get("submit_seq", 0)
        told = {e["id"] for e in theirs if e.get("kind") == "human" and e.get("seq", 0) <= upto}
        untold = any(e.get("kind") == "human" and e["seq"] > own.get("submit_seq", 0) for e in mine)
        first = [e for e in evs if e.get("kind") != "human" or e["id"] in told]
        ranges = paths.read_json(os.path.join(d, "touched.json"), {}) or {}
        for part in (first, [e for e in evs if e not in first]):
            if part:
                ids = {e["id"] for e in part}
                self.emit([dict(e, _after=None) if e.get("hunks") else e for e in part])
                for f, rs in ranges.items():
                    rs = [r for r in rs if r.get("event") in ids]
                    if rs:
                        self.touched[f] = sorted(self.touched.get(f, []) + rs, key=lambda r: r["start"])
            if part is first and told and not untold:
                paths.update_json(os.path.join(self.dir, "state.json"), submit_seq=self.seq)
        paths.write_json(os.path.join(self.dir, "touched.json"), self.touched)
        for p in sorted(glob.glob(os.path.join(d, "agents", "*.jsonl"))):
            aid = os.path.basename(p)[:-len(".jsonl")]
            if aid in self.agents:
                have = {e.get("id") for e in paths.read_jsonl(os.path.join(self.dir, "agents", aid + ".jsonl"))}
                got = list(new(paths.read_jsonl(p)))
                if got:
                    self.emit_agent(aid, got)
        w = paths.read_json(os.path.join(d, "watch.json"), {}) or {}
        if isinstance(w.get("gaps"), list) and isinstance(w.get("saved"), (int, float)):
            self.gaps = _both(self.gaps, w["gaps"] + [[w["saved"], paths.now()]])[-MAX_GAPS:]
        from . import review
        review.take_over(self.dir, d, turns)
        for name in sorted(os.listdir(d)):
            p, q = os.path.join(d, name), os.path.join(self.dir, name)
            if name.startswith(("sent.", "diagnostics.", "fixes.")) and not name.endswith(".lock") and (
                    not os.path.exists(q) or os.path.getmtime(p) > os.path.getmtime(q)):
                paths.write_text(q, paths.read_text(p))
        chat, q = paths.read_text(os.path.join(d, "chat.md")), os.path.join(self.dir, "chat.md")
        if chat.strip() and chat not in paths.read_text(q):
            paths.write_text(q, paths.read_text(q) + chat)
        seen = [(paths.read_json(os.path.join(x, "seen.json"), {}) or {}).get("seen") or [] for x in (self.dir, d)]
        if seen[1]:
            paths.write_json(os.path.join(self.dir, "seen.json"), {"seen": list(dict.fromkeys(seen[0] + seen[1]))})
        self.save_state()
        to = os.path.join(self.dir, "moved", sid)
        os.makedirs(os.path.dirname(to), exist_ok=True)
        n = 1
        while os.path.exists(to if n == 1 else "%s-%d" % (to, n)):
            n += 1
        os.rename(d, to if n == 1 else "%s-%d" % (to, n))
        log("took over %s: %d events; it is in %s now" % (sid, len(evs), os.path.relpath(to, self.root)))


class Watcher:
    """The project's live worker sessions, and the attached one (live or not). One snapshot of the tree for all of
    them: a change is credited once, to the session that made it."""

    def __init__(self, root):
        self.root = root
        self.sessions = {}  # session id -> Session
        self.snap = None
        self.first = {}  # session id -> the first one of its chain (one)
        self.live, self.looked = [], 0.0  # the live workers' ids, and when they were asked for
        self.doubt = {}  # file -> the sessions that may have made its change, when it waits for a call to return
        self.held = []  # Bash calls that returned, with changes still to credit (attribute_bash)
        self.left = {}  # file -> (when it changed, its snapshot then, whose calls may have) of those changes
        self.waiting = []  # changes to a file that changed again before they were credited (wait)

    def one(self, sid):
        """paths.canonical, asked once per look."""
        if sid not in self.first:
            self.first[sid] = paths.canonical(self.root, sid)
        return self.first[sid]

    def rename(self, sid, to):
        """Session `sid` turned out to be `to`, gone on: `to` reads it from here on (and absorbs its directory)."""
        del self.sessions[sid]
        for cs in [self.held] + [p["calls"] for p in self.waiting]:
            cs[:] = [c[:3] + ((to, c[3][1]),) + c[4:] if c[3][0] == sid else c for c in cs]
        for ids in list(self.doubt.values()) + [p["doubt"] for p in self.waiting] + [x[2] for x in self.left.values()]:
            if sid in ids:
                ids.remove(sid)
                ids.add(to)

    def attribute_bash(self, batches, before=()):
        """After a Bash call, of a worker or of a subagent, changes found in the tree become their own tool events,
        right after that call. `batches`: {(session id, subagent id or None): its new events}, changed in place;
        `before`: events from before a session was followed. What their Edit/Write/human events changed is taken
        out first (take_edits), and files of an Edit still running are left out, so nothing is counted twice. A
        change is credited once, by whose()."""
        calls, now = [], paths.now()  # (when it returned, order, when it was called, whose, event, command)
        edits = [(ev.get("done", ev["ts"]), n, ev) for n, ev in enumerate(before)]
        for who, evs in batches.items():
            for ev in evs:
                f = ev.get("file")
                if ev.get("kind") in ("human", "tool") and isinstance(f, str) and not os.path.isabs(f) \
                        and ev.get("tool") not in ("Bash", "Read") and not ev.get("error"):
                    edits.append((ev.get("done", ev["ts"]), len(edits), ev))
                if ev.get("kind") == "tool" and ev.get("tool") == "Bash" and not f:
                    calls.append((ev.get("done", ev["ts"]), len(calls), ev["ts"], who, ev,
                                  self.sessions[who[0]].commands.get(ev["id"], "")))
        files, running = set(), []
        for sid, s in self.sessions.items():
            fs, starts = s.in_flight()
            files |= fs
            running += [(at, sid, cmd) for at, cmd in starts]
        for p in self.waiting:
            p["calls"] += calls
        calls, new = sorted(self.held + calls, key=lambda c: c[:2]), {c[4]["id"] for c in calls}
        for rel, (at, was, _) in list(self.left.items()):
            if self.snap.changed_at(rel)[0] != at:  # (it changed again: what it was then is a change of its own)
                self.wait(rel, was[2], at, False, calls, self.left[rel][2] | self.doubt.pop(rel, set()))
                self.snap.files[rel] = was
                del self.left[rel]
        self.take_edits(sorted(edits, key=lambda e: e[:2]), calls, running)
        self.held, found = [], []

        def later(rel):
            at, gone = self.snap.changed_at(rel)
            # (calls read together: an earlier one may have changed it too, before the change its time tells of)
            also = {c[3][0] for c in calls if c[4]["id"] in new and c[2] - SLACK <= at} | (
                self.left[rel][2] if rel in self.left else set())
            if len(self.sessions) > 1 and now - at < FRESH and now - calls[-1][0] < 4 * FRESH:
                self.held = [c for c in calls if now - c[0] < 4 * FRESH]  # (not for ever: a file written all the time)
                was = self.snap.read(rel)
                if was:
                    self.left[rel] = at, was, also
                return True
            self.left.pop(rel, None)
            got = self.whose(rel, at, gone, calls, running, self.doubt.pop(rel, set()) | also)
            if got[0] is None:
                self.doubt[rel] = got[1]
            else:
                whose[rel] = got
            return got[0] is None

        whose = {}
        if calls:
            for rel, (old, lines) in sorted(self.snap.rescan(files, later).items()):
                found.append((rel, old, lines, whose[rel], {}))
        for p in list(self.waiting):
            if p["calls"] and now - p["seen"] >= FRESH and p["file"] not in files:
                got = self.whose(p["file"], p["at"], p["upto"], sorted(p["calls"], key=lambda c: c[:2]), running,
                                 p["doubt"], p["until"])
                if got[0] is None:
                    p["doubt"] = got[1]
                    continue
                found.append((p["file"], p["old"], p["new"], got, {"made": p["at"], "_after": p["after"]}))
                self.waiting.remove(p)
        for rel, old, lines, ((_, _, _, who, ev, _), maybe), more in reversed(found):
            hunks = diff_hunks(old, lines)
            h = hunks[0] if hunks else {"start": 1, "count": 0}
            evs = batches.setdefault(who, [])
            at = next((i + 1 for i, x in enumerate(evs) if x is ev), 0)  # (0: the call is in the trace already)
            evs.insert(at, dict(
                ev, id="%s:%s%s" % (ev["id"], rel, "@%.4f" % more["made"] if more else ""), file=rel, hunks=hunks,
                via="Bash", title="Bash edit %s:%d-%d%s" % (rel, h["start"], h["start"] + max(h["count"], 1) - 1,
                                                            "" if lines else " (deleted)"),
                **dict(more, **({"maybe": maybe} if maybe else {}))))

    def whose(self, rel, at, upto, calls, running, doubt, until=None):
        """Which of the Bash `calls` that returned changed file `rel` at time `at` (`upto`: then or before): the one
        that ran then; of several, the first to return of those whose command names the file (none does: of all).
        -> (call, the other sessions that may have: those that ran one then, and `doubt`). (None, sessions): one
        still running did, wait for it. None ran then (a background process, another program): the first call to
        return, whoever's it is. until: it may have been made later than `at`, up to then: the calls that had started
        by then are others that may have (and when none ran at `at`, the ones to choose from)."""
        could = [c for c in calls if c[2] - SLACK <= at and (upto or at <= c[0] + SLACK)]
        flying = [r for r in running if r[0] - SLACK <= at]
        if until is not None:
            by_then = [c for c in calls if c[2] - SLACK <= until], [r for r in running if r[0] - SLACK <= until]
            doubt = doubt | {c[3][0] for c in by_then[0]} | {r[1] for r in by_then[1]}
            if not could and not flying:
                could, flying = by_then
        others = {c[3][0] for c in could} | {r[1] for r in flying} | doubt
        name = os.path.basename(rel)
        if any(name in x[-1] for x in could + flying):  # (a test run beside the call that wrote it)
            could, flying = ([x for x in xs if name in x[-1]] for xs in (could, flying))
        if flying and not could:
            return None, others
        c = (could or calls)[0]
        return c, sorted((others if could else set(self.sessions)) - {c[3][0]})

    def wait(self, rel, new, at, upto, calls, doubt=(), until=None):
        """The snapshot's file `rel` became `new` at time `at` (`upto`: then or before; until: or up to then), and
        changed again since: a change of its own, credited when it can be told whose. doubt: sessions that may have."""
        old = self.snap.files[rel][2] if rel in self.snap.files else []
        hunks = diff_hunks(old, new)
        if hunks:
            self.waiting.append({"file": rel, "old": old, "new": new, "at": at, "upto": upto, "calls": list(calls),
                                 "seen": paths.now(), "doubt": set(doubt), "until": until, "after": []})
            for s in self.sessions.values():
                s.shift([{"file": rel, "hunks": hunks}])

    def take_edits(self, edits, calls, running):
        """Take what Edit/Write/human events ([(when, order, event)], in order) changed into the snapshot. What else
        is different in their files is another's change (apart)."""
        by_file = {}
        for at, _, ev in edits:
            by_file.setdefault(ev["file"], []).append((at, ev))
        for rel, evs in by_file.items():
            for p in [p for p in self.waiting if p["file"] == rel]:  # (seen before its event was read: not another's)
                for x in reversed(evs[:]):
                    new = undo_hunks(p["new"], x[1].get("hunks") or [])
                    if new is None:
                        continue
                    new = _keep(p["old"], new)
                    if _size(p["old"], new) < _size(p["old"], p["new"]):
                        for s in self.sessions.values():
                            s.shift([{"file": rel, "hunks": diff_hunks(p["new"], new)}])
                        p["new"] = new
                        evs.remove(x)
                if p["new"] == p["old"]:
                    self.waiting.remove(p)
            was, now = self.snap.files.get(rel), self.snap.read(rel)
            if not evs or now is None and self.snap._stat(rel) is None:
                continue  # (gone since: a deletion, found as any other)
            if now is None:
                self.snap.files.pop(rel, None)
                continue
            doubt = self.doubt.pop(rel, set()) | self.left.pop(rel, (0, 0, set()))[2]
            if was is None or was[2] != now[2]:
                now = self.apart(rel, was, now, evs, calls, running, doubt)
            self.snap.files[rel] = now

    def apart(self, rel, was, now, evs, calls, running, doubt):
        """File `rel` was `was` in the snapshot and is `now`, with the edits `evs` in it: what else changed is not
        theirs. -> what the snapshot has from here on. Made before them, it waits for whose(); made after them, the
        snapshot is the file with the edits only, and the rest is found as any change. When the two can't be told
        apart, the last of the edits says it (`mixed`: the sessions whose calls may have made it, review.py)."""
        old, new, before, after = was[2] if was else [], now[2], now[2], was[2] if was else None
        for _, ev in reversed(evs):
            before = undo_hunks(before, ev["hunks"]) if before is not None and ev.get("hunks") else None
        for _, ev in evs:
            after = redo_hunks(after, ev["hunks"]) if after is not None and ev.get("hunks") else None
        before = before if before is None else _keep(old, before)
        after = after if after is None else _keep(new, after)
        if before == old or after == new:
            return now

        def blind(sign):  # (a save's hunks have no context: one that only adds, or only takes, fits anywhere)
            return any(all(l[:1] == sign for l in h.get("lines") or []) for _, ev in evs for h in ev.get("hunks") or [])
        if before is not None and blind("-") and _size(old, before) > _size(old, new):
            before = None
        if after is not None and blind("+") and _size(after, new) > _size(old, new):
            after = None
        if was is None and before is not None and not (before and rel in list_files(self.root)):
            return now  # (a file the snapshot does not follow)
        last, at = evs[-1][0], self.snap.changed_at(rel)[0]
        until = max(last, at)  # (changed at `at`: when that is after the last edit returned, by something else)
        if after is not None and (before is None or at > last and _size(after, new) <= _size(old, before)):
            self.doubt[rel] = doubt | {c[3][0] for c in calls if c[2] - SLACK <= until}
            return 0, 0, after
        if before is not None:
            self.wait(rel, before, evs[0][0] - 1e-4, True, calls, doubt, until)
        else:
            evs[-1][1]["mixed"] = sorted(doubt | {c[3][0] for c in calls if c[2] - SLACK <= until}
                                         | {r[1] for r in running if r[0] - SLACK <= until})
        return now

    def tick(self):
        from . import worker
        att, new = paths.attached(self.root), []
        if paths.now() - self.looked >= LOOK:
            self.first = {}
            self.live = list(dict.fromkeys(self.one(w["session_id"]) for w in worker.live(self.root)))
            self.looked = paths.now()
            for sid in [sid for sid in self.sessions if self.one(sid) != sid]:
                self.rename(sid, self.one(sid))
        att = att and self.one(att)
        for sid in ([att] if att else []) + self.live:
            if sid not in self.sessions:
                try:
                    self.sessions[sid] = Session(self.root, sid)
                except Exception as e:  # (one session's files must not stop the others' traces)
                    log("can't follow %s: %r" % (sid, e), warn=True)
                    continue
                new.append(self.sessions[sid])
        if not self.sessions:
            return
        if self.snap is None:
            self.snap = Snapshot(self.root)  # Bash attribution works from here on
        before = []  # (since the snapshot: its own, and no later Bash call's)
        for s in new:
            before += [ev for ev in s.before if ev.get("hunks") and ev.get("done", 0) >= self.snap.at
                       and isinstance(ev.get("file"), str) and not os.path.isabs(ev["file"])]
            s.before, s.gaps[-1][1] = [], paths.now()
        # human saves first: a Bash call running at the same moment isn't blamed for the human's edit
        got = {(sid, None): s.read_side("human.jsonl") for sid, s in self.sessions.items()}
        read = {}
        for sid, s in self.sessions.items():
            got[sid, None] += s.read_transcript() + s.read_side("control.jsonl")
            read[sid], agents = s.read_agents()
            got.update({(sid, aid): evs for aid, evs in agents.items()})
        self.attribute_bash(got, before)
        for s in self.sessions.values():
            s.commands = {}
        for sid, s in self.sessions.items():
            s.write(got[sid, None], {aid: evs for (x, aid), evs in got.items() if x == sid and aid}, read[sid])
        edits = sorted(((ev.get("done", ev["ts"]), n, who, ev) for who, evs in got.items() for n, ev in enumerate(evs)
                        if ev.get("hunks") and isinstance(ev.get("file"), str)), key=lambda e: e[:2])
        edits = [e for e in edits if "made" not in e[3]]  # (those moved the ranges when they were seen)
        for sid, s in self.sessions.items():
            s.shift([ev for _, _, who, ev in edits if who != (sid, None)])
        for p in self.waiting:
            p["after"] += [ev["hunks"] for _, _, _, ev in edits if ev["file"] == p["file"]]
        busy = {c[3][0] for cs in [self.held] + [p["calls"] for p in self.waiting] for c in cs}
        for s in self.sessions.values():
            s.absorb()
        for sid in set(self.sessions) - {att, *self.live} - busy:
            del self.sessions[sid]  # (it ended; what it wrote last is read)


AIC_BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "bin", "aic")


def auto_compile(root):
    """The project's switch (.aic/settings.json `auto_compile`, default on) for recompiling after a turn."""
    s = paths.read_json(os.path.join(paths.aic_dir(root), "settings.json"), {})
    return not (isinstance(s, dict) and s.get("auto_compile") is False)


def project_files(root):
    """{rel path: mtime} of what a turn's changes are looked for in: concepts.scan's files and the concept docs."""
    from . import concepts
    rels = concepts._files(root) + [os.path.relpath(p, root) for p in
                                    glob.glob(os.path.join(paths.aic_dir(root), "docs", "*.aic"))]
    out = {}
    for rel in rels:
        try:
            out[rel] = os.stat(os.path.join(root, rel)).st_mtime
        except OSError:
            continue
    return out


class TurnEnds:
    """A worker's turn ended (the hook writes turns/<sid>.json in the user's state dir, outside the project, at
    Stop) with files in the project changed, added, deleted or renamed since the last turn end seen (or since
    that turn began): recompile the concept docs that have an index, in the background (`aic compile
    --after-turn`). Only while this watcher runs, which is while someone watches (the editor starts it): tokens
    are never spent for nobody, and the compile stops with it. At most one such compile at a time; turn ends
    meanwhile are coalesced into one more, and two never start less than MIN_GAP apart. Turn ends from before
    it started are not its. Compiler sessions never reach the hook, and are skipped if they ever do."""

    MIN_GAP = 5.0
    SETTLED_NS = 2 * 10 ** 9  # a file whose ctime was this old when read is unchanged while its stat is (_read)

    def __init__(self, root, auto=True):
        self.root, self.auto = root, auto
        self.proc, self.pending, self.last_spawn = None, None, 0.0
        self.cache = {}  # path -> (its stat, what reading it gave): a file read once while it stays the same
        self.seen = self.ends()
        self.last_end = max((t["at"] for t in self.seen.values()), default=None)
        self.files = project_files(root)

    def _read(self, path, read, also=(), follow=False):
        """read(path), or what it gave last time when the file (and `also`: the stat of what else the answer
        depends on) has the same stat and its ctime was SETTLED_NS old then: any change since (a write, a
        replace, a chmod) gives it a ctime of the time it happened, so a settled file's stat changes with it.
        A file changed recently is always read (two changes in one tick of the file system's clock). follow:
        `read` follows a symlink (the stat is the file's it reads), else it never does (the link's)."""
        try:
            st = os.stat(path) if follow else os.lstat(path)
            sig = (st.st_ino, st.st_dev, st.st_mode, st.st_uid, st.st_size, st.st_mtime_ns, st.st_ctime_ns, also)
        except OSError:
            sig = None
        hit = self.cache.get(path)
        if sig is not None and hit is not None and hit[0] == sig:
            return hit[1]
        now = time.time_ns()
        got = read(path)
        if sig is not None and now - sig[6] >= self.SETTLED_NS:
            self.cache[path] = (sig, got)
        else:
            self.cache.pop(path, None)
        return got

    def ends(self):
        from . import hook, userstate
        d = os.path.dirname(userstate.path(self.root, "turns", "x"))
        cp = os.path.join(paths.aic_dir(self.root), "compilers.json")
        skip = set(self._read(cp, lambda p: paths.read_json(p, []) or [], follow=True))  # (paths.compiler_ids)
        try:  # (userstate.read_json checks the directory too: what it checks is part of each file's stat)
            dst = os.lstat(d)
            dsig = (dst.st_ino, dst.st_dev, dst.st_mode, dst.st_uid)
        except OSError:
            dsig = None
        out, names = {}, os.listdir(d) if os.path.isdir(d) else []
        listed = set(names)
        for p in [p for p in self.cache if os.path.dirname(p) == d and os.path.basename(p) not in listed]:
            del self.cache[p]  # (a turn file removed)
        for n in names:
            sid = n[:-5]
            t = self._read(os.path.join(d, n), userstate.read_json, dsig) \
                if n.endswith(".json") and hook.SID.match(sid) else None
            if sid not in skip and isinstance(t, dict) and isinstance(t.get("at"), (int, float)) \
                    and not isinstance(t.get("at"), bool) and abs(t["at"]) < 1e11:
                out[sid] = t
        return out

    def check(self):
        """-> the sessions whose turn end started a compile now."""
        if self.proc is not None and self.proc.poll() is not None:
            self.proc = None
        new = [(sid, t) for sid, t in sorted(self.ends().items()) if (self.seen.get(sid) or {}).get("at") != t["at"]]
        if new:
            for sid, t in new:
                self.seen[sid] = t
            froms = [t["from"] if isinstance(t.get("from"), (int, float)) else t["at"] for _, t in new]
            since = self.last_end if self.last_end is not None else min(froms)
            self.last_end = max(t["at"] for _, t in new)
            files = project_files(self.root)
            changed = set(files) != set(self.files) or any(m >= since for m in files.values())
            self.files = files
            if changed and self.auto and auto_compile(self.root):
                from . import concepts
                if concepts.indexed_docs(self.root):
                    self.pending = new[-1][0]
        if self.pending and self.proc is None and time.time() - self.last_spawn >= self.MIN_GAP:
            sid, self.pending, self.last_spawn = self.pending, None, time.time()
            self.spawn(sid)
            return [sid]
        return []

    def spawn(self, sid):
        log("turn of %s ended with changes: recompiling the concept docs" % sid)
        self.proc = subprocess.Popen(
            [sys.executable, AIC_BIN, "compile", "--after-turn", sid], cwd=self.root,
            env=dict(os.environ, AIC_PROGRESS="1", NO_COLOR="1"), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def stop(self):
        """The editor stops watching: so do the compiles it would not see."""
        if self.proc is not None and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except OSError:
                pass


def write_pid(root):
    """watch.pid: this process's pid, and on a second line when it started (paths.watching). -> its path."""
    p = os.path.join(paths.aic_dir(root), "watch.pid")
    paths.write_text(p, "%d\n%s\n" % (os.getpid(), paths.started(os.getpid()) or ""))
    return p


def main(root, auto=True):
    old = paths.watching(root)
    if old and old != os.getpid():
        se = style.Style(sys.stderr)
        sys.stderr.write("%s already running (pid %s)\n" % (se("warning", "aic watch:"), se("bold", str(old))))
        return 1
    pidfile = write_pid(root)
    parent = os.getppid()
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    w = Watcher(root)
    turns = None
    try:
        while not stop:
            try:
                w.tick()
            except Exception as e:  # keep watching; the next tick may succeed
                log("tick failed: %r" % e, warn=True)
                w = Watcher(root)  # resume cleanly from persisted state next time
            try:
                turns = turns or TurnEnds(root, auto)
                turns.check()
            except Exception as e:
                log("turn end: %r" % e, warn=True)
            if os.getppid() != parent:  # editor died without telling us
                break
            time.sleep(POLL)
    except KeyboardInterrupt:
        pass
    finally:
        if turns:
            turns.stop()
        if paths.watching(root) == os.getpid():
            os.unlink(pidfile)
    return 0
