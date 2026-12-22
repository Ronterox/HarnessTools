"""`aic turn` and `aic review`: what the AI did in one turn, by concept, and what the human decided about it.

A turn's edits are the worker's and those of every subagent started in it, carried to the code as it is now
(watch.apply_hunks), placed on the unit of code they are in (concepts.unit_at) and so on the concepts whose index
entry has that unit. A build's scope (`scopes.json`, written when it was sent) says which of them it was about;
the decisions are in `reviews.json`. No model, and nothing here reaches the worker: `back` only renders a prompt.
See PROTOCOL.md "Turns".
"""
import glob
import json
import os
import re

from . import anchors, concepts, docs, graph, hook, paths, prompts, readers, style, watch

RANK = {"outside": 3, None: 2, "near": 1, "in": 0}  # (a concept's scope: its edits' worst; None: can't tell)
MAX_SCOPES = 200
MAX_PENDING = 10  # earlier turns with undecided changes that `aic turn --all` lists, per session
MAX_ENDED = 3  # sessions that ended with undecided changes it lists
ENDED_DAYS = 7  # ...at most this long ago
MAX_DIFF = 600  # lines of diff a put-back quotes
OTHER = "another session"  # (whose edit it is, where a subagent's id is expected)
SURE = 8  # characters a block needs to be looked for elsewhere in its file


# -- the session's files ------------------------------------------------------
def _dir(root, sid):
    """A session's directory: its first id's, when Claude Code went on with it under another."""
    return paths.session_dir(root, paths.canonical(root, sid))


def _scopes_path(sdir):
    return os.path.join(sdir, "scopes.json")


def _reviews_path(sdir):
    return os.path.join(sdir, "reviews.json")


def _reviews(sdir, n):
    """{entry id: {state, events, units, ...}} of turn n."""
    d = paths.read_json(_reviews_path(sdir), {})
    d = d.get(str(n)) if isinstance(d, dict) else None
    return {k: r for k, r in d.items() if isinstance(r, dict) and isinstance(r.get("events"), list)} \
        if isinstance(d, dict) else {}


def _decide(sdir, n, eid, rec):
    """Record (or, rec None, forget) the decision on entry `eid` of turn n."""
    p = _reviews_path(sdir)
    with paths.locked(p):
        d = paths.read_json(p, {})
        d = d if isinstance(d, dict) else {}
        t = d.get(str(n)) if isinstance(d.get(str(n)), dict) else {}
        t.pop(eid, None)
        d[str(n)] = dict(t, **{eid: rec}) if rec else t
        paths.write_json(p, d)


def take_over(sdir, old, turns):
    """The decisions and scopes in session directory `old`, of the same conversation under another id, become
    `sdir`'s. turns: {a turn there: its number here}. Of two decisions on one entry the later one stays."""
    theirs = paths.read_json(_reviews_path(old), {})
    if isinstance(theirs, dict) and theirs:
        with paths.locked(_reviews_path(sdir)):
            d = paths.read_json(_reviews_path(sdir), {})
            d = d if isinstance(d, dict) else {}
            for n, recs in theirs.items():
                to = d.setdefault(str(turns.get(int(n), n)) if str(n).isdigit() else n, {})
                for eid, r in recs.items() if isinstance(recs, dict) and isinstance(to, dict) else ():
                    if isinstance(r, dict) and (eid not in to or (to[eid].get("at") or 0) < (r.get("at") or 0)):
                        to[eid] = r
            paths.write_json(_reviews_path(sdir), d)
    theirs = paths.read_json(_scopes_path(old), [])
    if isinstance(theirs, list) and theirs:
        with paths.locked(_scopes_path(sdir)):
            mine = paths.read_json(_scopes_path(sdir), [])
            mine = mine if isinstance(mine, list) else []
            both = [s for s in mine + [s for s in theirs if s not in mine] if isinstance(s, dict)]
            paths.write_json(_scopes_path(sdir), sorted(both, key=lambda s: s.get("at") or 0)[-MAX_SCOPES:])


def record_send(root, sid, header, receipt, at):
    """A rendered prompt was really delivered (worker.send_rendered; `at`: just before): remember the scope it was
    sent with, and mark the change it asks to put back as sent back."""
    sdir = _dir(root, sid)
    scope, back = receipt.get("scope"), receipt.get("back")
    if isinstance(back, dict) and back.get("units"):  # (undoing them is what was asked, whatever else the turn is)
        scope = {"undo": back["units"], "undo_keys": back.get("keys") or []}
    if isinstance(scope, dict):
        p = _scopes_path(sdir)
        with paths.locked(p):
            old = paths.read_json(p, [])
            old = old if isinstance(old, list) else []
            paths.write_json(p, (old + [dict(scope, at=at, header=header, prompt=receipt.get("prompt"),
                                             doc=receipt.get("doc"))])[-MAX_SCOPES:])
    if isinstance(back, dict):
        _decide(sdir, back["turn"], back["id"], {"state": "sent-back", "events": back["events"], "at": at,
                                                 "reason": back.get("reason")})


def _sent(sdir, trace):
    """[(scope, its prompt's turn)] of every scope sent whose prompt is in the trace. A scope's prompt: the first one
    from its send on that starts with its header, as a write grant's (hook._prompted), each prompt being one scope's."""
    left = [e for e in trace if e.get("kind") == "prompt" and not e.get("system")]
    out = []
    scopes = paths.read_json(_scopes_path(sdir), [])
    for s in scopes if isinstance(scopes, list) else []:
        if not (isinstance(s, dict) and isinstance(s.get("header"), str) and isinstance(s.get("at"), (int, float))):
            continue
        ev = next((e for e in left if e["ts"] >= s["at"] - 1 and hook._prompted(s, e.get("text"))), None)
        if ev:
            left.remove(ev)
            out.append((s, ev.get("turn")))
    return out


def _scope_of(sent, n):
    """The union of the scopes (_sent) whose prompt is in turn n, or None."""
    mine = [s for s, m in sent if m == n]
    if not mine:
        return None

    def union(k):
        return concepts._uniq(x for s in mine for x in (s.get(k) if isinstance(s.get(k), list) else []))
    files = {}
    for s in mine:
        for f, ids in (s.get("files") if isinstance(s.get("files"), dict) else {}).items():
            files.setdefault(f, set()).update(ids if isinstance(ids, list) else [])
    return {"keys": concepts._uniq(union("keys") + union("undo_keys")), "own": union("own"),
            "in": set(union("own") + union("tests")), "near": set(union("near")), "files": files,
            "asked": {(s.get("doc"), k) for s in mine if isinstance(s.get("keys"), list) for k in s["keys"]},
            "undo": set(union("undo"))}  # (kept apart: a put back makes nothing else in or near)


# -- a turn's edits, where they are now ---------------------------------------
def _agent_turns(trace, index, subs):
    """{subagent id: the worker's turn it was started in} (nested ones: their starter's), and {turn: [Agent calls
    whose subagent is not known]}."""
    def calls(evs):
        return [(e["id"], e.get("turn")) for e in evs if e.get("kind") == "tool"
                and e.get("tool") in watch.AGENT_TOOLS]
    running = {}  # (calls in flight are in no trace yet)
    for cid, x in index.items():
        if isinstance(x.get("running"), dict):
            running.setdefault(x.get("in"), []).append((cid, x["running"].get("turn")))
    turns, lost, todo = {}, {}, calls(trace) + running.get(None, [])
    while todo:
        cid, n = todo.pop()
        aid = (index.get(cid) or {}).get("agent")
        if not aid:
            lost.setdefault(n, set()).add(cid)
        elif aid not in turns:
            turns[aid] = n
            todo += [(c, n) for c, _ in calls(subs.get(aid, [])) + running.get(aid, [])]
    return turns, lost


def _ordered(trace, subs, others=()):
    """Every event with hunks, [(event, subagent id or None, or OTHER)] in the order the edits were made: a tool's
    when it returned (`done`; a trace from before it: when it was called), never before an earlier one of its trace,
    or when the watcher says it was `made`. others: the traces of the project's other sessions (their edits move
    this one's)."""
    out = []
    for aid, evs in [(None, trace)] + sorted(subs.items()) + [(OTHER, evs) for evs in others]:
        last = 0.0
        for e in evs:
            if e.get("kind") in ("tool", "human") and e.get("hunks") and isinstance(e.get("file"), str):
                at = e["ts"]
                if isinstance(e.get("made"), (int, float)):  # (told later than others that came after it)
                    at = e["made"]
                elif e["kind"] == "tool":
                    at = last = max(last, e.get("done") or at)
                out.append((at, len(out), e, aid))
    return [(e, aid) for _, _, e, aid in sorted(out, key=lambda x: x[:2])]


def _changes(ev):
    """An event's hunks as runs of changed lines without context, [(hunk, whether its text is whole)], each
    starting where the file is once the ones before it are applied (as hunks do)."""
    for h in ev["hunks"]:
        n = h.get("start") if isinstance(h.get("start"), int) else 1
        lines = [l for l in h.get("lines") or [] if isinstance(l, str) and l[:1] != "\\"]
        count = h.get("count")
        more = count - len(lines) if isinstance(count, int) and all(l[:1] == "+" for l in lines) else 0
        lines += ["+"] * more  # (a long new file's hunk is cut: transcript.MAX_HUNK_LINES)
        at, run = n, []
        for l in lines + [" "]:
            if l[:1] in ("+", "-"):
                if not run:
                    at = n
                run.append(l)
                n += l[0] == "+"
                continue
            if run:
                yield {"start": at, "lines": run}, more <= 0
            run = []
            n += 1


def _split(ranges, line):
    """Cut the range `line` is inside of, so that `line` starts one."""
    out = []
    for r in ranges:
        if r["start"] < line <= r["end"]:
            k, t = line - r["start"], r["text"]
            out += [dict(r, end=line - 1, text=t and t[:k]), dict(r, start=line, text=t and t[k:])]
        else:
            out.append(r)
    return out


def _carry(evs, mine):
    """One file's events in order, those of the turn being the indexes `mine`: -> (pieces, ranges). A piece is one
    run of changed lines: {ev, agent, place, removed: the lines it took that were there before the turn, added: how many
    of its lines were left when the turn's last edit was made, deletion, says: not only blank lines}. Ranges say
    where the pieces' lines are now: {start, end, event: the piece, text (None: not known), mark: nothing of it is left there}."""
    pieces, ranges = [], []
    for k, (ev, aid, place) in enumerate(evs):
        if k < min(mine):
            continue
        for h, whole in _changes(ev):
            minus = [l[1:] for l in h["lines"] if l[0] == "-"]
            plus = [l[1:] for l in h["lines"] if l[0] == "+"]
            at, pid = h["start"], None
            ranges = _split(_split(ranges, at), at + len(minus))
            if k in mine:
                over = [r for r in ranges if not r["mark"] and at <= r["start"] < at + len(minus)]
                pid = len(pieces)
                pieces.append({"ev": ev, "agent": aid, "place": place, "added": 0, "deletion": not plus,
                               "says": any(l.strip() for l in minus + plus) or not whole, "removed": [
                    l for i, l in enumerate(minus) if not any(r["start"] <= at + i <= r["end"] for r in over)]})
            watch.apply_hunks(ranges, [h], pid, None)
            ranges = [r if "mark" in r else dict(r, mark=not plus, text=plus if plus and whole else None)
                      for r in ranges if r["event"] is not None]
            left = {r["event"] for r in ranges}
            ranges += [{"start": at, "end": at, "event": p, "mark": True, "text": None}
                       for p in range(len(pieces)) if p not in left]
        if k == max(mine):
            for r in ranges:
                pieces[r["event"]]["added"] += 0 if r["mark"] else r["end"] - r["start"] + 1
    return pieces, ranges


def _settle(ranges, now):
    """Check each range against the file's lines `now` (_File.norm). One that is not there (an edit aic did not see
    moved it) goes to the one place that has its text. -> whether all could be placed."""
    sure = True
    for r in ranges:
        want = [concepts._norm(l) for l in r["text"] or ()]
        if want and now[r["start"] - 1:r["end"]] != want:
            hits = [i for i, l in enumerate(now) if l == want[0] and now[i:i + len(want)] == want] \
                if len("".join(want)) >= SURE else []
            if len(hits) == 1:
                r["start"], r["end"] = hits[0] + 1, hits[0] + len(want)
            else:
                sure = False
        r["end"] = max(1, min(r["end"], len(now)))
        r["start"] = max(1, min(r["start"], r["end"]))
    return sure


def _definition(uid):
    """A regex for a line that defines unit `uid`'s symbol."""
    name = re.escape(uid.rpartition(":")[2].rpartition(".")[2])
    return re.compile(
        r"^\s*(?:[\w@]+\s+)*(?:def|class|function|func(?:\s*\([^)]*\))?|fn|fun|const|let|var|type|interface|struct|enum"
        r"|trait|module|sub|macro|block|signal)\s+[*&]?%s\b|^%s\s*(?::[^=]*)?=(?!=)"
        r"|^\s*(?!(?:if|while|for|switch|return|else|catch)\b)[^;=]*\b%s\s*\([^;]*\{\s*$" % (name, name, name))


def _deleted(removed, gone):
    """Which of a piece's removed lines were the units `gone` (ids known to an index, not in the code any more):
    -> ({unit id: its lines}, the other lines)."""
    out, rest, cur = {}, [], None
    rx = [(i, _definition(i)) for i in gone]
    for l in removed:
        hit = next((i for i, r in rx if i not in out and r.search(l)), None)
        if hit:
            cur = out[hit] = []
            while rest and rest[-1].lstrip()[:1] in ("@", "#", "/", "*") and rest[-1].strip():
                cur.insert(0, rest.pop())  # (its decorators and the comment on it)
        (rest if cur is None else cur).append(l)
    return out, rest if any(l.strip() for l in rest) or not out else []


class _File:
    """One file's units now, by line."""

    def __init__(self, units, text):
        """units: the file's ({id: unit}); text: the file's, None when it is gone."""
        self.units, self.owner = units, {}  # owner: line -> unit id, as concepts.unit_at tells for one line
        for _, _, a, b, i in sorted((((u.get("symbol") is None and u.get("kind") == "file", b - a), k, a, b, u["id"])
                                     for k, u in enumerate(units.values()) for a, b, _ in u["pieces"]), reverse=True):
            self.owner.update(dict.fromkeys(range(a, b + 1), i))  # (the innermost last)
        self.lines = text.split("\n") if text is not None else None
        self.norm = [concepts._norm(l) for l in self.lines or ()]
        self.has = set(self.norm) - {""}

    def at(self, line):
        return self.owner.get(line)


def _back(f, removed, at):
    """Are the lines a deletion took, `removed`, there again, around line `at` where it was?"""
    want, k = [l for l in map(concepts._norm, removed) if l], len(removed) + 3
    near = [l for l in f.norm[max(0, at - 1 - k):at - 1 + k] if l]
    return any(near[i:i + len(want)] == want for i in range(len(near) - len(want) + 1))


def _parts(f, piece, ranges, gone):
    """One piece as edits: [{start, end, unit (None: the file, outside any unit), added, removed, lines, [deleted],
    left: whether it is still there (None: the turn itself went over it, so what it made of it tells)}]."""
    dead, rest = _deleted(piece["removed"], gone)
    parts, live = [], [r for r in ranges if not r["mark"]]
    for r in sorted(live, key=lambda r: r["start"]) if f.lines is not None else ():
        at = [f.at(n) for n in range(r["start"], r["end"] + 1)]
        for k in range(1, len(at)):  # (a blank line or a comment in the run: the unit's before it, else after it)
            at[k] = at[k] or at[k - 1]
        first = next((u for u in at if u), None)
        at = [u or first for u in at]
        k = 0
        for j in range(1, len(at) + 1):
            if j == len(at) or at[j] != at[k]:
                text = (r["text"] or f.lines[r["start"] - 1:r["end"]])[k:j]
                if at[k] or any(l.strip() for l in text):
                    parts.append({"start": r["start"] + k, "end": r["start"] + j - 1, "unit": at[k], "added": j - k,
                                  "removed": 0, "lines": ["+" + l for l in text], "left": not piece["says"] or any(
                                      concepts._norm(l) in f.has for l in text)})
                k = j
    at = ranges[0]["start"] if ranges else 1
    if not parts and (rest or not dead) and piece["says"]:
        unit = None
        if f.lines is not None:
            a, b = f.at(at), f.at(max(1, at - 1))  # (after a deletion the line there may be the next unit's)
            unit = (b or a) if piece["deletion"] else (a or b)
        left = False if piece["added"] else None if not piece["deletion"] or not any(l.strip() for l in rest) \
            else not _back(f, rest, at)
        parts.append({"start": at, "end": at, "unit": unit, "added": 0, "removed": 0, "lines": [], "left": left})
    if parts:
        parts[0]["added"] += max(0, piece["added"] - sum(p["added"] for p in parts))  # (changed again since)
        parts[0]["removed"] = len(rest)
        parts[0]["lines"] = ["-" + l for l in rest] + parts[0]["lines"]
    return parts + [{"start": at, "end": at, "unit": i, "added": 0, "removed": len(ls), "deleted": True,
                     "left": True, "lines": ["-" + l for l in ls]} for i, ls in dead.items()]


# -- the concepts -------------------------------------------------------------
class _Doc:
    """One concept doc's index against the doc and the code now."""

    def __init__(self, root, doc):
        text = []
        self.doc = doc
        self.nodes, self.by_key, syms, idx = concepts._current(root, doc, text)
        self.stale = "doc_sha" in idx and idx["doc_sha"] != concepts._hash(text[0])
        self.gone = idx["gone"] if isinstance(idx.get("gone"), dict) else {}
        self.known = set(syms) | set(self.gone)
        by_line = {n["line"]: n for n in self.nodes}
        self.owners, self.up = {}, {}  # unit id -> its concepts' keys; concept key -> its ancestors' keys
        for n in self.nodes:
            e = self.by_key.get(n["key"]) or {}
            o = concepts._shape(self.nodes, n, by_line)
            self.up[n["key"]] = {a["key"] for a in concepts.ancestors(self.nodes, n, by_line)}
            for i in list(e.get("code") or []) + [i for i, ks in self.gone.items() if e.get("key") in ks]:
                if o["key"] not in self.owners.setdefault(i, []):
                    self.owners[i].append(o["key"])
        self.line = {n["key"]: n["line"] for n in self.nodes}

    def asked(self, key, scope):
        """Was concept `key`, or one above it, itself what a build of `scope` asked for? By the key the index has it
        under (concepts.match: its siblings of the same name may have moved since)."""
        return any((self.doc, (self.by_key.get(a) or {}).get("key", a)) in scope["asked"] for a in self.up[key] | {key})

    def of(self, uid):
        """The most specific concepts of a unit."""
        ks = self.owners.get(uid) or []
        return [k for k in ks if not any(k in self.up[x] for x in ks)]


def _judge(e, scope, reaches):
    """in | near | outside | None (can't tell) for an edit."""
    uid, known = e["unit"], scope["files"].get(e["file"])
    if uid in scope["in"] or uid in scope["undo"]:
        return "in"
    if uid in scope["near"]:
        return "near"
    if known is None:
        return "in" if e["_test"] and uid in reaches() else "outside"
    if e["_loose"]:  # (its imports, a comment between definitions)
        return "in" if scope["in"] & known else "near"
    if e["_coarse"]:
        return None
    return "outside" if uid in known or e.get("deleted") else "in"


class _Now:
    """The project as it is now: what the turns of all its sessions are read against."""

    def __init__(self, root, doc=None):
        if doc:
            docs.resolve(root, doc)
            concepts.load_index(root, doc)  # (raises: not compiled yet)
        self.root, self.units = root, concepts.scan(root)
        self.unread = readers.notice
        self.docs = [_Doc(root, d) for d in ([doc] if doc else sorted(concepts.indexed_docs(root)))]
        self.known = set().union(*(d.known for d in self.docs)) if self.docs else set()
        self.code = {}  # file -> its units
        for i, u in self.units.items():
            self.code.setdefault(u["file"], {})[i] = u
        self._graph, self._edits, self._files = None, {}, {}

    def file(self, rel):
        if rel not in self._files:
            self._files[rel] = _File(self.code.get(rel, {}), self.units.texts.get(rel))
        return self._files[rel]

    def graph(self):
        self._graph = self._graph or graph.build(self.root, self.units)
        return self._graph

    def others(self, sid, since, mine):
        """[(session id, one trace's events with hunks)] of the sessions but `sid` whose trace changed after `since`,
        without the events `mine` (ids): a session that is a copy of another has its calls too."""
        out, seen = [], set(mine)
        for p in sorted(glob.glob(os.path.join(paths.aic_dir(self.root), "sessions", "*", "trace.jsonl"))
                        + glob.glob(os.path.join(paths.aic_dir(self.root), "sessions", "*", "agents", "*.jsonl"))):
            x = os.path.relpath(p, os.path.join(paths.aic_dir(self.root), "sessions")).split(os.sep)[0]
            try:
                if x == sid or os.path.getmtime(p) < since - 1:  # (the clocks can be a little off)
                    continue
                if p not in self._edits:  # (only the lines with hunks are parsed: a trace can be long)
                    with open(p, encoding="utf-8") as f:
                        self._edits[p] = [e for e in (json.loads(l) for l in f if '"hunks": [{' in l)
                                          if isinstance(e, dict) and isinstance(e.get("ts"), (int, float))]
            except (OSError, ValueError):
                continue
            evs = [e for e in self._edits[p] if e.get("id") not in seen]
            seen |= {e.get("id") for e in evs}
            out.append((x, evs))
        return out


def _live(root):
    from . import worker  # (worker imports this module)
    return concepts._uniq(paths.canonical(root, w["session_id"]) for w in worker.live(root))


class _Session:
    """A worker session as its traces tell it (default: the attached one)."""

    def __init__(self, root, sid=None, live=None):
        """live: the ids of the live sessions, when the caller has them."""
        self.sid = sid or paths.attached(root)
        self.sid = self.sid and paths.canonical(root, self.sid)
        self.dir = paths.session_dir(root, self.sid) if self.sid else None
        self.trace = [e for e in paths.read_jsonl(os.path.join(self.dir, "trace.jsonl")) if isinstance(e, dict)
                      and isinstance(e.get("ts"), (int, float)) and isinstance(e.get("id"), str)] if self.sid else []
        if not self.trace:
            raise docs.DocError("no trace of a worker yet: `aic watch` writes it (the editor starts it)")
        self.asked = [e for e in self.trace if e.get("kind") == "prompt" and not e.get("midturn")
                      and isinstance(e.get("turn"), int)]
        self.last = max([e["turn"] for e in self.asked], default=0)
        index = paths.read_json(os.path.join(self.dir, "agents.json"), {})
        self.index = {k: x for k, x in index.items() if isinstance(x, dict)} if isinstance(index, dict) else {}
        self.subs = {os.path.basename(p)[:-6]: [e for e in paths.read_jsonl(p) if isinstance(e, dict) and "ts" in e]
                     for p in glob.glob(os.path.join(self.dir, "agents", "*.jsonl"))}
        self.turns, self.lost = _agent_turns(self.trace, self.index, self.subs)
        self.names = {x["agent"]: ": ".join(str(v) for v in (x.get("type"), x.get("description")) if v)
                      or "subagent " + x["agent"] for x in self.index.values() if x.get("agent")}
        w = paths.worker(root, self.sid) or {}
        self.over = w.get("state") == "ended" or bool(w.get("tty")) and self.sid not in (_live(root) if live is None
                                                                                          else live)
        self.busy = not self.over and w.get("state") in ("busy", "held", "asking")
        self.sent = _sent(self.dir, self.trace)
        self._order, self._mine, self.calls = None, None, {}  # calls: turn -> its tool events
        for aid, evs in [(None, self.trace)] + list(self.subs.items()):
            for e in evs:
                self.calls.setdefault(self.turn_of(e, aid), []).append(e)

    def running(self, n):
        """Is turn n still going on, or one of its subagents?"""
        return self.busy and n == self.last or not self.over and any(
            x.get("state") == "running" and self.turns.get(x.get("agent")) == n for x in self.index.values())

    def undone(self, rec):
        """Had the worker its turn to do the put back `rec` (a decision) asks for? (An older aic's: not known, no.)"""
        n = next((n for x, n in self.sent if x.get("undo") and x["at"] == rec.get("at")), None)
        return n is not None and (n < self.last or not self.running(n))

    def files(self, now, since, n):
        """[(file, its events in order, the places of turn n's in them)] of the files turn n edited."""
        by_file = self.order(now, since)[1]
        if self._mine is None:
            self._mine = {}
            for rel, evs in by_file.items():
                for k, (e, aid, _) in enumerate(evs):
                    self._mine.setdefault(self.turn_of(e, aid), {}).setdefault(rel, []).append(k)
        return [(rel, by_file[rel], ks) for rel, ks in self._mine.get(n, {}).items()]

    def turn_of(self, e, aid):
        """The turn event e, of subagent aid's trace (None: the worker's), belongs to; None: no AI's of here."""
        return None if e["kind"] != "tool" else self.turns.get(aid) if aid else e.get("turn")

    def order(self, now, since):
        """(the traces of other sessions that changed after `since`, {file: [(event, subagent id, its place in the
        order of all)]}). The first call's `since` counts: callers start with the oldest turn."""
        if self._order is None:
            others = now.others(self.sid, since, {e.get("id") for evs in [self.trace] + list(self.subs.values())
                                                  for e in evs})
            files = {}
            for k, (e, aid) in enumerate(_ordered(self.trace, self.subs, [evs for _, evs in others])):
                files.setdefault(e["file"], []).append((e, aid, k))
            self._order = others, files
        return self._order


def _build(root, which="last", doc=None, sid=None, now=None, left=False):
    """turn(), each edit also with its private `_` fields, each entry with `_events`: all of its edits', in order.
    now: the _Now of `doc`, sid: a _Session, when the caller has them. left: of an earlier turn, only the edits that
    are still there (not rewritten or undone since), as every decision is about."""
    s = sid if isinstance(sid, _Session) else _Session(root, sid)
    sid, sdir, trace, asked, last = s.sid, s.dir, s.trace, s.asked, s.last
    try:
        n = last if str(which) == "last" else int(which)
    except ValueError:
        raise docs.DocError("bad turn %r: a number, or last" % (which,))
    prompt = [e for e in asked if e["turn"] == n]
    if not prompt:
        raise docs.DocError("no turn %s (%s)" % (n, "the last one is %d" % last if last else "nothing was asked yet"))

    now = now or _Now(root, doc)
    units, unread, dd, known = now.units, now.unread, now.docs, now.known
    scope = _scope_of(s.sent, n)
    known_or_undone = known | (scope["undo"] if scope else set())  # (new code put back is in no index)
    others = s.order(now, prompt[0]["ts"])[0]
    notes, unsure, unseen, edits = [], [], [], []
    for rel, evs, mine in s.files(now, prompt[0]["ts"], n):
        if rel not in now.code and (os.path.isabs(rel) or os.path.exists(os.path.join(root, rel)) or any(
                x.startswith(".") or x in concepts.SKIP_DIRS for x in rel.split("/"))):
            unseen.append(rel)
            continue
        f = now.file(rel)
        pieces, ranges = _carry(evs, mine)
        if f.lines is not None and not _settle(ranges, f.norm):
            unsure.append(rel)
        coarse = bool(unread) and set(f.units) == {rel} and any(i.startswith(rel + ":") for i in known)
        gone = [] if coarse else sorted(i for i in known_or_undone if i not in units
                                           and i.startswith(rel + ":"))
        for p, piece in enumerate(pieces):
            ev, run = piece["ev"], []  # (run: the edits this one run of changed lines is)
            for x in _parts(f, piece, [r for r in ranges if r["event"] == p], gone):
                uid = x["unit"] or rel
                e = {"event": ev["id"], "agent": piece["agent"], "file": rel, "start": x["start"], "end": x["end"],
                     "unit": uid, "added": x["added"], "removed": x["removed"], "scope": None}
                if ev.get("via"):
                    e["via"] = ev["via"]
                if x.get("deleted") or f.lines is None:
                    e["deleted"] = True
                e.update(_lines=x["lines"], _loose=x["unit"] is None and f.lines is not None, _coarse=coarse,
                         _at=piece["place"], _run=run, _who="worker" if not piece["agent"] else
                         s.names.get(piece["agent"], "subagent " + piece["agent"]),
                         _there=x["left"], _left=n == last and not s.over or x["left"],
                         _test=(units.get(uid) or {}).get("test", concepts._is_test(rel)))
                edits.append(e)
                run.append(e)
        if coarse:
            notes.append("edits in %s can't be placed on a concept: it is one unit now, and the index maps its "
                         "functions" % rel)
    edits.sort(key=lambda e: e["_at"])
    there = {(e["file"], e["unit"]) for e in edits if e["_left"]}
    for e in edits:
        e["_left"] = (e["file"], e["unit"]) in there if e["_left"] is None else e["_left"]

    reviews = _reviews(sdir, n)
    accepted = {i for r in reviews.values() if r.get("state") == "accepted" for i in r.get("units") or []}
    reach = []

    def reaches():  # (a new test file: is what it tests in the scope?)
        if not reach:
            bare = dict(scope, undo=set())  # (code put back brings no tests in)
            new = [e["unit"] for e in edits if not e["_test"] and _judge(e, bare, reaches) == "in"]
            reach.append(set(graph.tests_reaching(now.graph(), scope["own"] + new)))
        return reach[0]
    for e in sorted(edits, key=lambda e: e["_test"]) if scope else ():
        e["scope"] = _judge(e, scope, reaches)
    for e in edits:  # (after all are judged: accepting one makes no other in)
        e["_out"] = e["scope"] == "outside"
        if e["_out"] and e["unit"] in accepted:
            e["scope"] = "in"

    entries = {}
    for e in edits:
        keys = [] if e["_loose"] or e["_coarse"] else [(d, k) for d in dd for k in d.of(e["unit"])]
        for d, k in keys or [(None, e["unit"])]:
            eid = "concept:%s:%s" % (d.doc, k) if d else "unit:" + k
            if eid not in entries:
                entries[eid] = dict({"id": eid}, **{"doc": d.doc, "key": k, "line": d.line[k]} if d else {
                    "unit": k, "new": bool(dd) and not e["_loose"] and not e["_coarse"] and k not in known
                    and not e.get("deleted"),
                    "test": e["_test"]}, added=0, removed=0, scope=None, review="pending", by=[], edits=[])
            # (an asked one's code went where it fits, maybe into a neighbour's: that one's entry still tells, also
            # once this one is accepted)
            entries[eid]["edits"].append(dict(e, scope="in", _out=False) if d and scope and d.asked(k, scope) else e)
    for eid, x in list(entries.items()):
        x["_events"] = concepts._uniq(e["event"] for e in x["edits"])
        still = [e for e in x["edits"] if e["_left"]]
        if left:
            x["edits"] = still
            if not still:
                del entries[eid]
                continue
        for e in x["edits"]:
            x["added"] += e["added"]
            x["removed"] += e["removed"]
            if e["_who"] not in x["by"]:
                x["by"].append(e["_who"])
        if scope:
            x["scope"] = max((e["scope"] for e in x["edits"]), key=RANK.get)
        r = reviews.get(eid)
        if r and r.get("state") in ("accepted", "sent-back") and {e["event"] for e in still or x["edits"]} \
                <= set(r["events"]):
            x["review"] = r["state"]
        if r and r.get("state") == "sent-back" and s.undone(r) and any(
                e["_there"] and e["event"] in r["events"] for e in x["edits"]):
            x.update(review="pending", declined=True)

    # what can't be known is said
    if unread:
        notes[:0] = [l[5:] if l.startswith("aic: ") else l for l in unread.split("\n")]
    if not dd:
        notes.append("no concept doc has an index yet, so no edit can be placed on a concept (`aic compile --doc D`)")
    notes += ["%s changed since its last compile: concepts are as they were then" % d.doc for d in dd if d.stale]
    notes += ["%s changed in ways aic did not see: where the edits in it are now is a guess" % f for f in unsure]
    if unseen:
        notes.append("edited too, but not in aic's scan of the code: " + ", ".join(unseen))
    if any(e.get("via") == "Bash" for e in edits):
        notes.append("some edits were only seen after a Bash call: with several agents (or you) at work, another may "
                     "have made them")
    mine = s.calls.get(n, [])
    until = min([e["ts"] for e in asked if e["turn"] > n], default=float("inf"))
    alone = set()  # files that something else, no known call, changed at the same moment as an edit
    either, mixed = {}, {}  # (session, whether the edit is listed there) -> files; (session, who edited) -> files

    def ids(e, k):  # (as they were when it was written: a session may go on under another id since)
        return {paths.canonical(root, o) for o in e[k] if isinstance(o, str)} if isinstance(e.get(k), list) else ()
    saves = [e for e in trace if e["kind"] == "human" and e.get("turn") == n]
    for x, e in [(None, e) for e in mine] + [(sid, e) for e in saves] + [
            (x, e) for x, evs in others for e in evs if prompt[0]["ts"] <= (e.get("done") or e["ts"]) < until]:
        for o in ids(e, "maybe"):
            if o != sid if x is None else o == sid:
                either.setdefault((x or o, x is not None), set()).add(str(e.get("file")))
        if e.get("mixed") == [] and (x is None or e["kind"] == "human" and x == sid):
            alone.add(str(e.get("file")))
        for o in ids(e, "mixed"):
            if x is None or o == sid:
                mixed.setdefault((o, "you" if e["kind"] == "human" else x or sid), set()).add(str(e.get("file")))
    if either or mixed:
        from . import worker  # (worker imports this module)

        def of(o):
            return "this session" if o == sid else 'session "%s"' % worker.name(root, o)
        notes += ["%s changed while a Bash call of %s ran too: either may have done it%s" % (
            ", ".join(sorted(files)), of(o), ", it is listed in that session's turn" if there else "")
            for (o, there), files in sorted(either.items())]
        notes += ["%s was edited by %s while a Bash call of %s ran: what that call changed in it is not known" % (
            ", ".join(sorted(files)), who if who == "you" else of(who), of(o))
            for (o, who), files in sorted(mixed.items())]
    if alone:
        notes.append("%s changed in another way as it was edited (a hook, another program?): what that changed is not "
                     "known" % ", ".join(sorted(alone)))
    st = paths.read_json(os.path.join(sdir, "watch.json"), {})
    gaps = st.get("gaps") if isinstance(st, dict) and isinstance(st.get("gaps"), list) else [[0, paths.now()]]
    if any(e.get("tool") == "Bash" and any(a <= (e.get("done") or e["ts"]) <= b for a, b in gaps) for e in mine):
        notes.append("Bash calls were made while aic was not watching: what they edited is not known")
    if any(e.get("tool") == "NotebookEdit" and not e.get("error") for e in mine):
        notes.append("notebook edits are not listed: %s" % ", ".join(sorted({
            str(e.get("file")) for e in mine if e.get("tool") == "NotebookEdit"})))
    if any(e.get("tool") == "SendMessage" for e in mine):
        notes.append("a subagent started in an earlier turn may have been sent on: its edits are listed in that turn")
    if s.lost.get(n):
        notes.append("%d subagent call(s) have no transcript aic knows of (yet): their edits are not listed"
                     % len(s.lost[n]))
    if not s.over and not paths.watching(root):
        notes.append("`aic watch` is not running: anything done since it stopped is missing")
    text = str(prompt[-1].get("text") or "").strip()
    return {"turn": n, "running": s.running(n),
            "prompt": text.split("\n")[0],
            "scope": {"keys": scope["keys"], "units": len(set(scope["own"]) | scope["undo"])} if scope else None,
            "concepts": sorted((x for x in entries.values() if "key" in x), key=lambda x: (x["doc"], x["line"])),
            "uncovered": [x for x in entries.values() if "unit" in x], "notes": notes}


def _public(d):
    for k in ("concepts", "uncovered"):
        d[k] = [dict({a: v for a, v in x.items() if a[0] != "_"}, edits=[
            {a: v for a, v in e.items() if a[0] != "_"} for e in x["edits"]]) for x in d[k]]
    return d


def turn(root, which="last", doc=None, sid=None):
    """What the AI did in turn `which` (a number, or last) of worker `sid` (default: the attached one): see
    PROTOCOL.md "Turns"."""
    return _public(_build(root, which, doc, sid))


def turns(root, doc=None):
    """{"turns": [turn() and session_id, title, attached, last, ended]} of every live worker session, the attached one
    first (also when it ended): its last turn, then, newest first, the MAX_PENDING newest earlier ones with changes
    that are still there and not decided on, and only those changes. Then the MAX_ENDED newest sessions that ended
    with such changes, only those (of the last turn too). A session that was asked nothing yet is left out."""
    from . import worker  # (worker imports this module)
    att, now, out, live = paths.attached(root), _Now(root, doc), [], _live(root)
    att = att and paths.canonical(root, att)
    old = {}  # session id -> when it was last heard of
    for w in paths.workers(root):
        sid = paths.canonical(root, w["session_id"])
        if sid not in live and sid != att and sid not in old:
            try:
                old[sid] = w.get("updated") or os.path.getmtime(
                    os.path.join(paths.session_dir(root, sid), "trace.jsonl"))
            except OSError:  # (no trace)
                pass

    def listed(sid, whole):
        """Session sid's; whole: its last turn as it is, whatever is decided."""
        try:
            s = _Session(root, sid, live)
        except docs.DocError:  # (no trace)
            return []
        if not whole and not s.over:
            return []
        edited = {n for n, evs in s.calls.items() if any(e.get("hunks") for e in evs)}
        asked, got, more = {e["turn"]: e["ts"] for e in reversed(s.asked)}, [], 0
        whole = whole and not (s.over and sid != att)
        ns = sorted((edited | ({s.last} if whole else set())) & set(asked), reverse=True)
        if ns:
            s.order(now, asked[ns[-1]])
        for n in ns:
            d = _build(root, n, doc, s, now, left=True)
            if n != s.last or not whole:
                for k in ("concepts", "uncovered"):
                    d[k] = [x for x in d[k] if x["review"] == "pending"]
                if not d["concepts"] and not d["uncovered"]:
                    continue
                if sum(x["turn"] != s.last for x in got) >= MAX_PENDING:
                    more += 1
                    continue
            got.append(dict(_public(d), session_id=sid, title=worker.name(root, sid), attached=sid == att,
                            last=n == s.last, ended=s.over))
        if more:
            got[0]["notes"].append("%d more earlier turn%s undecided changes: only the %d newest are listed" % (
                more, " has" if more == 1 else "s have", MAX_PENDING))
        return got
    for sid in concepts._uniq([att] * bool(att) + live):
        out += listed(sid, True)
    ended = 0
    for sid in sorted(old, key=old.get, reverse=True):
        if ended == MAX_ENDED or old[sid] < paths.now() - ENDED_DAYS * 86400:
            break
        got = listed(sid, False)
        ended += bool(got)
        out += got
    return {"turns": out}


def turns_text(d, st=style.PLAIN):
    out, said = [], set()
    for t in d["turns"]:
        notes = [x for x in t["notes"] if (t["session_id"], x) not in said]  # (said once a session)
        said |= {(t["session_id"], x) for x in notes}
        out.append("%s%s\n%s" % (st("bold", t["title"]), st("dim", "%s%s" % (
            " (attached)" if t["attached"] else "", " (ended, not decided yet)" if t["ended"] and not t["attached"]
            else "" if t["last"] else " (earlier, not decided yet)")),
            text(dict(t, notes=notes), st)))
    return "\n\n".join(out) or st("dim", "no live session was asked anything")


def text(d, st=style.PLAIN):
    """turn() as people read it: one line per concept or uncovered unit, outside ones first."""
    out = ["%s%s  %s" % (st("head", "turn %d" % d["turn"]), st("yellow", " (running)") if d["running"] else "",
                         st.prose(d["prompt"]))]
    out.append("%s %s %s" % (st("dim", "scope:"), ", ".join(st.key(k) for k in d["scope"]["keys"]) or "a put back",
                             st.aside("(%d units)" % d["scope"]["units"]))
               if d["scope"] else st("dim", "no scope: nothing was sent through aic to judge it by"))
    colour = {"outside": "warning", "near": "cyan", "in": "good", None: "dim"}
    for x in sorted(d["concepts"] + d["uncovered"], key=lambda x: -RANK[x["scope"]] if d["scope"] else 0):
        what = "%s %s" % (st.line(x["line"]), st.key(x["key"])) if "key" in x else "%s %s" % (
            st.unit(x["unit"]), st.aside("(%s)" % ("a test" if x["test"] else "new, no concept yet" if x["new"]
                                                   else "no concept")))
        out.append("  ".join([st.pad(colour[x["scope"]], x["scope"] or ("?" if d["scope"] else ""), 7)]
                             * bool(d["scope"]) + [
            st("good", "+%d" % x["added"]) + " " + st("bad", "-%d" % x["removed"]), what,
            st("dim", "by " + ", ".join(x["by"]))] + (
                [st("ok" if x["review"] == "accepted" else "yellow", x["review"])] if x["review"] != "pending"
                else [st("warning", "put back declined")] if x.get("declined") else [])))
    if not d["concepts"] and not d["uncovered"]:
        out.append(st("dim", "no edits to the code"))
    return "\n".join(out + ["%s: %s" % (st("note", "note"), st.auto(x)) for x in d["notes"]])


# -- decisions ----------------------------------------------------------------
def _entry(root, which, concept, doc, unit, seen=None, sid=None):
    """(turn number, the entry named, the events in it up to `seen`: what the human had on screen)."""
    d = _build(root, which, doc if concept else None, sid, left=True)
    if concept:
        hits = [x for x in d["concepts"] if x["key"] == concept] or \
            [x for x in d["concepts"] if x["key"].endswith("/" + concept)]
    else:
        hits = [x for x in d["uncovered"] if x["unit"] == unit]
    if len(hits) != 1:
        raise docs.DocError("turn %d %s %s" % (d["turn"], "touched several concepts named" if hits else
                                               "did not touch, or nothing is left of what it did to",
                                               concept or unit))
    events = hits[0]["_events"]
    if seen:
        if seen not in events:
            raise docs.DocError("no edit %s in %s" % (seen, concept or unit))
        events = events[:events.index(seen) + 1]
    return d["turn"], hits[0], events


def _undo_units(x, events):
    """The units that putting entry `x`'s edits `events` of turn n back touches: theirs, and of a unit that was
    deleted, what the same run of lines put in its place (a rename, a rewrite), or the other way round."""
    mine = [e for e in x["edits"] if e["event"] in events]
    return concepts._uniq([e["unit"] for e in mine] + [
        o["unit"] for e in mine for o in e["_run"] if bool(o.get("deleted")) != bool(e.get("deleted"))])


def _accept(root, sid, n, x, events):
    out = concepts._uniq(e["unit"] for e in x["edits"] if e["_out"] and e["event"] in events)
    _decide(_dir(root, sid), n, x["id"], {"state": "accepted", "events": events, "units": out,
                                                       "at": paths.now()})


def accept(root, sid, which, concept=None, doc=None, unit=None, undo=False, seen=None):
    """Accept one concept (or uncovered unit) of a turn, or (undo) make it pending again. -> one line."""
    n, x, events = _entry(root, which, concept, doc, unit, seen, sid)
    if undo:
        _decide(_dir(root, sid), n, x["id"], None)
    else:
        _accept(root, sid, n, x, events)
    return "%s %s of turn %d" % ("reopened" if undo else "accepted", x.get("key") or x["unit"], n)


def accept_in_scope(root, sid, which="last", doc=None, seen=None):
    """Accept every pending change of a turn that is in its scope. seen: {entry id: the last edit of it the human
    saw}: only those, and only where nothing came after. Never one whose put back was declined: that takes a decision
    of its own. -> {"accepted": [names], "skipped": [names]}."""
    d = _build(root, which, doc, sid, left=True)
    out = {"accepted": [], "skipped": []}
    for x in d["concepts"] + d["uncovered"]:
        name, events = x.get("key") or x["unit"], x["_events"]
        new = events[events.index(seen[x["id"]]) + 1:] if (seen or {}).get(x["id"]) in events else events
        if x["review"] != "pending" or x["scope"] != "in" and x["id"] not in (seen or {}):
            continue
        if x["scope"] == "in" and not x.get("declined") and (
                seen is None or not any(e["event"] in new for e in x["edits"])):
            _accept(root, sid, d["turn"], x, events)
            out["accepted"].append(name)
        else:
            out["skipped"].append(name)
    return out


def change_text(x, events):
    """An entry (_entry) as text for an AI: which concept or code, then its edits up to those `events`, as diffs
    with file:line and who made them. (`aic review back` and `aic ask --fork --turn` send it.)"""
    out = ["The concept: %s (concept doc `%s`, line %d)" % (x["key"], x["doc"], x["line"]) if "key" in x else
           "The code: %s (no concept of my doc covers it)" % x["unit"], "",
           "Its edits, oldest first. File and lines are where they are now; `-` lines were there before, `+` lines "
           "were added:"]
    left = MAX_DIFF
    for e in x["edits"]:
        ls = e["_lines"]
        if e["event"] not in events or not ls:
            continue
        where = "%s:%d-%d" % (e["file"], e["start"], e["end"])
        who = "you" if e["agent"] is None else "your subagent \"%s\"" % e["_who"]
        out += ["", "%s, by %s%s%s" % (where, who, " (seen after a Bash call)" if e.get("via") else "",
                                       ", %s was deleted" % e["unit"] if e.get("deleted") else "")]
        if left <= 0:
            out.append("(%d changed lines, not shown)" % len(ls))
            continue
        fence = "`" * max([3] + [len(m) + 1 for l in ls for m in re.findall(r"`{3,}", l)])
        out += [fence + "diff"] + ls[:left] + [fence]
        if len(ls) > left:
            out.append("(and %d more changed lines there)" % (len(ls) - left))
        left -= len(ls)
    if left == MAX_DIFF:
        raise docs.DocError("nothing is left of that change")
    return "\n".join(out)


def back(root, sid, which, reason, concept=None, doc=None, unit=None, seen=None):
    """Render (never send) the prompt that asks the worker to put one concept's (or uncovered unit's) edits of a
    turn back: prompts.render()'s answer. Sending it marks them sent-back (record_send)."""
    if not (reason or "").strip():
        raise docs.DocError("say why it should be put back (--reason)")
    n, x, events = _entry(root, which, concept, doc, unit, seen, sid)
    return prompts.render(root, sid, "putback", x.get("doc") or docs.DEFAULT, input_text=reason,
                          change=change_text(x, events),
                          back={"turn": n, "sid": sid, "id": x["id"], "events": events, "reason": reason,
                                "units": _undo_units(x, events), "keys": [x["key"]] if "key" in x else []})
