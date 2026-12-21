"""`aic watch`: tail the attached worker's transcript (plus human/control logs)
into trace.jsonl and keep touched.json current. No AI involved.

The trace is append-only and its numbering (`seq`) is stable: the watcher
persists its read offsets and parser state in watch.json and resumes from
them. It rebuilds from scratch only when that state is missing or does not
match the trace (the rebuild is written as a new file so editors reload).
"""
import glob
import json
import os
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
MAX_GAPS = 50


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
        self.scanned = False
        self.rescan()
        self.scanned = True

    def _stat(self, rel):
        try:
            st = os.stat(os.path.join(self.root, rel))
            return st.st_mtime_ns, st.st_size
        except OSError:
            return None

    def refresh(self, rel):
        st = self._stat(rel)
        lines = _read_lines(os.path.join(self.root, rel)) if st else None
        if lines is None:
            self.files.pop(rel, None)
        else:
            self.files[rel] = (st[0], st[1], lines)

    def rescan(self, skip=()):
        """-> {rel: (old_lines, new_lines)} for files that changed since the last scan (`skip`: left for later)."""
        first = not self.scanned
        changed = {}
        for rel in set(list_files(self.root)) | set(self.files):
            if rel in skip:
                continue
            old = self.files.get(rel)
            st = self._stat(rel)
            if st is None:
                if old is not None:
                    del self.files[rel]
                    changed[rel] = (old[2], [])
                continue
            if old is not None and (old[0], old[1]) == st:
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


class Watcher:
    def __init__(self, root):
        self.root = root
        self.sid = None
        self.snap = None

    # -- persisted state -----------------------------------------------------
    def _state_path(self):
        return os.path.join(self.dir, "watch.json")

    def save_state(self):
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
                self.offsets.pop("agent:" + aid, None)
                self.gaps = [[0, paths.now()]]
                continue  # read again from the start (its Bash edits are not in the transcript)
            p = Parser(self.root, sidechain=True)
            p.from_state(a.get("parser") or {})
            self.agents[aid] = dict(a, parser=p)
        t = paths.read_json(os.path.join(self.dir, "touched.json"), {})
        self.touched = t if isinstance(t, dict) else {}
        return True

    def reset(self, sid):
        self.sid = sid
        self.dir = paths.session_dir(self.root, sid)
        os.makedirs(self.dir, exist_ok=True)
        self.parser = Parser(self.root)
        self.offsets = {}
        self.seq = 0
        self.touched = {}
        self.agents = {}  # subagent id -> {seq, calls, tool, type, description, parser}
        self.index = None  # agents.json as last written
        self.gaps = [[0, paths.now()]]  # [from, to]: when nobody watched, so edits made through Bash are not known
        self.trace_path = os.path.join(self.dir, "trace.jsonl")
        self.tpath = paths.transcript_path(self.root, sid)
        self.snap = None
        if self.resume():
            log("resumed %s at seq %d" % (sid, self.seq))
        else:
            self.rebuild()
        for aid, evs in self.read_agents()[1].items():  # (what they did before the snapshot is no later change)
            self.emit_agent(aid, evs)
        self.save_state()
        self.snap = Snapshot(self.root)  # Bash attribution works from here on
        self.gaps[-1][1] = paths.now()
        if self.parser.last_usage:
            usage.record_worker(self.dir, self.parser.model, self.parser.last_usage, self.parser.turn)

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

    def _feed(self, parser, path, key):
        """The events of the new records of transcript `path`; a tool's has `done`, when it returned (`ts`: when
        it was called), which orders the edits of agents working at once."""
        evs = []
        for rec in self._new_records(path, key):
            try:
                got = parser.feed(rec)
            except Exception as e:  # one odd record must not stop the trace
                log("skipped a transcript record: %r" % e, warn=True)
                continue
            for ev in got:
                ev["ts"] = to_ts(ev.get("ts"))
                if ev["kind"] == "tool":
                    ev["done"] = to_ts(rec["timestamp"]) if rec.get("timestamp") else ev["ts"]
                evs.append(ev)
        return evs

    def read_transcript(self):
        if not self.tpath:
            self.tpath = paths.transcript_path(self.root, self.sid)
        return self._feed(self.parser, self.tpath, "transcript")

    def read_side(self, name):
        evs = []
        for rec in self._new_records(os.path.join(self.dir, name), name):
            ts = to_ts(rec.get("ts"))
            kind = str(rec.get("kind") or "human")
            ev = {"id": "%s-%.6f" % (kind, ts), "ts": ts, "kind": kind,
                  "turn": self.parser.turn, "side": True}
            if kind == "human":
                if not isinstance(rec.get("file"), str) or not isinstance(rec.get("hunks"), list):
                    continue
                ev.update(file=rec["file"], hunks=[h for h in rec["hunks"] if isinstance(h, dict)])
            else:
                ev.update({k: v for k, v in rec.items() if k not in ("ts", "kind")})
            evs.append(ev)
        return evs

    # -- subagents ------------------------------------------------------------
    def agents_dir(self):
        """Claude Code keeps a subagent's transcript next to its parent's:
        <transcript without .jsonl>/subagents/agent-<id>.jsonl (+ .meta.json)."""
        return os.path.join(os.path.splitext(self.tpath)[0], "subagents") if self.tpath else None

    def read_agents(self):
        """What each subagent's transcript has that is new: -> (was anything read, {subagent id: its events}).
        emit_agent writes them; agents.json indexes the subagents by the trace id of the Agent call that
        started them."""
        d = self.agents_dir()
        read, out = False, {}
        for p in sorted(glob.glob(os.path.join(d, "agent-*.jsonl"))) if d else []:
            aid = os.path.basename(p)[len("agent-"):-len(".jsonl")]
            a = self.agents.get(aid)
            if a is None:
                a = self.agents[aid] = {"seq": 0, "calls": 0, "tool": None, "type": None,
                                        "description": None, "parser": Parser(self.root, sidechain=True)}
            # the meta file can come after the transcript, and gets "finished" when the subagent is done
            mp = p[:-len(".jsonl")] + ".meta.json"
            try:
                mt = os.path.getmtime(mp)
            except OSError:
                mt = None
            if mt is not None and mt != a.get("meta_mtime"):
                meta = paths.read_json(mp)
                if isinstance(meta, dict) and isinstance(meta.get("toolUseId"), str):
                    a.update(tool=meta["toolUseId"], type=meta.get("agentType"), description=meta.get("description"),
                             finished=bool(meta.get("finished")), meta_mtime=mt)
                    read = True
            off = self.offsets.get("agent:" + aid)
            evs = self._feed(a["parser"], p, "agent:" + aid)
            read = read or self.offsets.get("agent:" + aid) != off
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
        d = self.agents_dir()
        if not d:
            return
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
                quiet = paths.now() - os.path.getmtime(os.path.join(d, "agent-%s.jsonl" % aid))
            except OSError:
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

    # -- Bash attribution ----------------------------------------------------
    def in_flight(self):
        """Files an Edit/Write call that has not returned yet is about: what changed there is that call's."""
        out = set()
        for p in [self.parser] + [a["parser"] for a in self.agents.values()]:
            for t in p.tools.values():
                f = (t.get("input") or {}).get("file_path")
                if t.get("name") in ("Edit", "Write", "MultiEdit") and isinstance(f, str) \
                        and paths.now() - to_ts(t.get("ts")) < IN_FLIGHT:
                    out.add(os.path.relpath(os.path.join(self.root, f), self.root))
        return out

    def attribute_bash(self, evs, agents=None):
        """After a Bash call of the worker or of a subagent (`agents`: {id: its events}, changed in place),
        changes found in the tree become their own tool events, of the first of these calls to return: a change
        is credited once. Files touched by this batch's Edit/Write/human events are refreshed first, and those
        of an Edit still running left out, so they are not counted twice. Attribution means "seen after this
        Bash call": another agent's Bash call or a background process editing at the same moment would be
        credited to it as well. -> evs with the worker's."""
        if self.snap is None:
            return evs
        lists = [evs] + list((agents or {}).values())
        calls = []
        for batch in lists:
            for ev in batch:
                f = ev.get("file")
                if ev.get("kind") in ("human", "tool") and isinstance(f, str) and not os.path.isabs(f) \
                        and ev.get("tool") not in ("Bash", "Read"):
                    self.snap.refresh(f)
                if ev.get("kind") == "tool" and ev.get("tool") == "Bash" and not f:
                    calls.append((ev.get("done", ev["ts"]), len(calls), ev, batch))
        if not calls:
            return evs
        _, _, ev, batch = min(calls, key=lambda c: c[:2])
        found = []
        for rel, (old, new) in sorted(self.snap.rescan(self.in_flight()).items()):
            hunks = diff_hunks(old, new)
            h = hunks[0] if hunks else {"start": 1, "count": 0}
            found.append(dict(
                ev, id="%s:%s" % (ev["id"], rel), file=rel, hunks=hunks, via="Bash",
                title="Bash edit %s:%d-%d%s" % (rel, h["start"], h["start"] + max(h["count"], 1) - 1,
                                                "" if new else " (deleted)")))
        at = next(i for i, x in enumerate(batch) if x is ev) + 1
        batch[at:at] = found
        return evs

    # -- output --------------------------------------------------------------
    def emit(self, evs, force=False):
        if evs:
            with open(self.trace_path, "a", encoding="utf-8") as f:
                for ev in evs:
                    ev.pop("side", None)
                    self.seq += 1
                    ev["seq"] = self.seq
                    f.write(json.dumps(ev, ensure_ascii=False) + "\n")
                    if ev.get("hunks") and isinstance(ev.get("file"), str):
                        rs = self.touched.setdefault(ev["file"], [])
                        try:
                            apply_hunks(rs, ev["hunks"], ev["id"],
                                        "human" if ev["kind"] == "human" else "worker")
                        except (TypeError, ValueError, KeyError) as e:
                            log("bad hunk in %s: %r" % (ev["id"], e), warn=True)
        if evs or force:
            paths.write_json(os.path.join(self.dir, "touched.json"), self.touched)
        self.save_state()

    def tick(self):
        sid = paths.attached(self.root)
        if not sid:
            return
        if sid != self.sid:
            self.reset(sid)
            return
        # human saves first: they refresh the snapshot, so a Bash call running
        # at the same moment isn't blamed for the human's edit
        before = dict(self.offsets)
        evs = self.read_side("human.jsonl") + self.read_transcript() + self.read_side("control.jsonl")
        read, agents = self.read_agents()
        evs = self.attribute_bash(evs, agents)
        for aid, got in agents.items():
            self.emit_agent(aid, got)
        if evs:
            self.emit(evs)
        elif self.offsets != before or read:
            self.save_state()
        self.write_index()
        if self.offsets.get("transcript") != before.get("transcript") and self.parser.last_usage:
            try:
                usage.record_worker(self.dir, self.parser.model, self.parser.last_usage, self.parser.turn)
            except Exception as e:  # display only
                log("usage: %r" % e, warn=True)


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


def main(root, auto=True):
    pidfile = os.path.join(paths.aic_dir(root), "watch.pid")
    old = paths.read_text(pidfile).strip()
    if old and old != str(os.getpid()) and paths.pid_alive(old):
        se = style.Style(sys.stderr)
        sys.stderr.write("%s already running (pid %s)\n" % (se("warning", "aic watch:"), se("bold", str(old))))
        return 1
    paths.write_text(pidfile, str(os.getpid()))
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
                w.sid = None  # resume cleanly from persisted state next time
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
        if paths.read_text(pidfile).strip() == str(os.getpid()):
            os.unlink(pidfile)
    return 0
