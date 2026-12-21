"""`aic turn` and `aic review`: what the AI did in one turn, by concept, and what the human decided about it.

A turn's edits are the worker's and those of every subagent started in it, carried to the code as it is now
(watch.apply_hunks), placed on the unit of code they are in (concepts.unit_at) and so on the concepts whose index
entry has that unit. A build's scope (`scopes.json`, written when it was sent) says which of them it was about;
the decisions are in `reviews.json`. No model, and nothing here reaches the worker: `back` only renders a prompt.
See PROTOCOL.md "Turns".
"""
import glob
import os
import re

from . import anchors, concepts, docs, graph, hook, paths, prompts, readers, style, watch

RANK = {"outside": 3, None: 2, "near": 1, "in": 0}  # (a concept's scope: its edits' worst; None: can't tell)
MAX_SCOPES = 200
MAX_DIFF = 600  # lines of diff a put-back quotes
SURE = 8  # characters a block needs to be looked for elsewhere in its file


# -- the session's files ------------------------------------------------------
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


def record_send(root, sid, header, receipt, at):
    """A rendered prompt was really delivered (worker.send_rendered; `at`: just before): remember the scope it was
    sent with, and mark the change it asks to put back as sent back."""
    sdir = paths.session_dir(root, sid)
    scope, back = receipt.get("scope"), receipt.get("back")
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


def _scope_of(sdir, trace, n):
    """The union of the scopes whose prompt is in turn n, or None. A scope's prompt: the first one from its send
    on that starts with its header, as a write grant's (hook._prompted), each prompt being one scope's."""
    left = [e for e in trace if e.get("kind") == "prompt" and not e.get("system")]
    mine = []
    scopes = paths.read_json(_scopes_path(sdir), [])
    for s in scopes if isinstance(scopes, list) else []:
        if not (isinstance(s, dict) and isinstance(s.get("header"), str) and isinstance(s.get("at"), (int, float))):
            continue
        ev = next((e for e in left if e["ts"] >= s["at"] - 1 and hook._prompted(s, e.get("text"))), None)
        if ev:
            left.remove(ev)
            if ev.get("turn") == n:
                mine.append(s)
    if not mine:
        return None

    def union(k):
        return concepts._uniq(x for s in mine for x in (s.get(k) if isinstance(s.get(k), list) else []))
    files = {}
    for s in mine:
        for f, ids in (s.get("files") if isinstance(s.get("files"), dict) else {}).items():
            files.setdefault(f, set()).update(ids if isinstance(ids, list) else [])
    return {"keys": union("keys"), "own": union("own"), "in": set(union("own") + union("tests")),
            "near": set(union("near")), "files": files}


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


def _ordered(trace, subs):
    """Every event with hunks, [(event, subagent id or None)] in the order the edits were made: a tool's when it
    returned (`done`; a trace from before it: when it was called), never before an earlier one of its trace."""
    out = []
    for aid, evs in [(None, trace)] + sorted(subs.items()):
        last = 0.0
        for e in evs:
            if e.get("kind") in ("tool", "human") and e.get("hunks") and isinstance(e.get("file"), str):
                at = e["ts"]
                if e["kind"] == "tool":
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
    run of changed lines: {ev, agent, removed: the lines it took that were there before the turn, added: how many
    of its lines were left when the turn's last edit was made, deletion, says: not only blank lines}. Ranges say
    where the pieces' lines are now: {start, end, event: the piece, text (None: not known), mark: nothing of it is left there}."""
    pieces, ranges = [], []
    for k, (ev, aid) in enumerate(evs[:]):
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
                pieces.append({"ev": ev, "agent": aid, "added": 0, "deletion": not plus,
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


def _settle(ranges, lines):
    """Check each range against the file's lines now. One that is not there (an edit aic did not see moved it) goes
    to the one place that has its text. -> whether all could be placed."""
    now, sure = [concepts._norm(l) for l in lines], True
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

    def __init__(self, units, rel):
        self.units = {i: u for i, u in units.items() if u["file"] == rel}
        self.rel, self.memo = rel, {}
        text = units.texts.get(rel)
        self.lines = text.split("\n") if text is not None else None

    def at(self, line):
        if line not in self.memo:
            self.memo[line] = concepts.unit_at(self.units, self.rel, line)
        return self.memo[line]


def _parts(f, piece, ranges, gone):
    """One piece as edits: [{start, end, unit (None: the file, outside any unit), added, removed, lines, [deleted]}]."""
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
                                  "removed": 0, "lines": ["+" + l for l in text]})
                k = j
    at = ranges[0]["start"] if ranges else 1
    if not parts and (rest or not dead) and piece["says"]:
        unit = None
        if f.lines is not None:
            a, b = f.at(at), f.at(max(1, at - 1))  # (after a deletion the line there may be the next unit's)
            unit = (b or a) if piece["deletion"] else (a or b)
        parts.append({"start": at, "end": at, "unit": unit, "added": 0, "removed": 0, "lines": []})
    if parts:
        parts[0]["added"] += max(0, piece["added"] - sum(p["added"] for p in parts))  # (changed again since)
        parts[0]["removed"] = len(rest)
        parts[0]["lines"] = ["-" + l for l in rest] + parts[0]["lines"]
    return parts + [{"start": at, "end": at, "unit": i, "added": 0, "removed": len(ls), "deleted": True,
                     "lines": ["-" + l for l in ls]} for i, ls in dead.items()]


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

    def of(self, uid):
        """The most specific concepts of a unit."""
        ks = self.owners.get(uid) or []
        return [k for k in ks if not any(k in self.up[x] for x in ks)]


def _judge(e, scope, reaches):
    """in | near | outside | None (can't tell) for an edit."""
    uid, known = e["unit"], scope["files"].get(e["file"])
    if uid in scope["in"]:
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


def _attached(root, sid=None):
    sid = sid or paths.attached(root)
    sdir = paths.session_dir(root, sid) if sid else None
    trace = [e for e in paths.read_jsonl(os.path.join(sdir, "trace.jsonl")) if isinstance(e, dict)
             and isinstance(e.get("ts"), (int, float)) and isinstance(e.get("id"), str)] if sid else []
    if not trace:
        raise docs.DocError("no trace of a worker yet: `aic watch` writes it (the editor starts it)")
    return sid, sdir, trace


def _build(root, which="last", doc=None, sid=None):
    """turn(), each edit also with its private `_` fields and each entry with its `_id`."""
    sid, sdir, trace = _attached(root, sid)
    if doc:
        docs.resolve(root, doc)
        concepts.load_index(root, doc)  # (raises: not compiled yet)
    asked = [e for e in trace if e.get("kind") == "prompt" and not e.get("midturn") and isinstance(e.get("turn"), int)]
    last = max([e["turn"] for e in asked], default=0)
    try:
        n = last if str(which) == "last" else int(which)
    except ValueError:
        raise docs.DocError("bad turn %r: a number, or last" % (which,))
    prompt = [e for e in asked if e["turn"] == n]
    if not prompt:
        raise docs.DocError("no turn %s (%s)" % (n, "the last one is %d" % last if last else "nothing was asked yet"))
    index = paths.read_json(os.path.join(sdir, "agents.json"), {})
    index = {k: x for k, x in index.items() if isinstance(x, dict)} if isinstance(index, dict) else {}
    subs = {os.path.basename(p)[:-6]: [e for e in paths.read_jsonl(p) if isinstance(e, dict) and "ts" in e]
            for p in glob.glob(os.path.join(sdir, "agents", "*.jsonl"))}
    turns, lost = _agent_turns(trace, index, subs)
    names = {x["agent"]: ": ".join(str(v) for v in (x.get("type"), x.get("description")) if v)
             or "subagent " + x["agent"] for x in index.values() if x.get("agent")}

    def in_turn(e, aid):
        return e["kind"] == "tool" and (turns.get(aid) == n if aid else e.get("turn") == n)

    units = concepts.scan(root)
    unread = readers.notice
    dd = [_Doc(root, d) for d in ([doc] if doc else sorted(concepts.indexed_docs(root)))]
    known = set().union(*(d.known for d in dd)) if dd else set()
    notes, by_file, unsure, unseen = [], {}, [], []
    edits, when = [], {}  # when: an event's place in the order of all
    for e, aid in _ordered(trace, subs):
        when[id(e)] = len(when)
        by_file.setdefault(e["file"], []).append((e, aid))
    code = {u["file"] for u in units.values()}
    for rel, evs in by_file.items():
        mine = [k for k, (e, aid) in enumerate(evs) if in_turn(e, aid)]
        if not mine:
            continue
        if rel not in code and (os.path.isabs(rel) or os.path.exists(os.path.join(root, rel)) or any(
                x.startswith(".") or x in concepts.SKIP_DIRS for x in rel.split("/"))):
            unseen.append(rel)
            continue
        f = _File(units, rel)
        pieces, ranges = _carry(evs, mine)
        if f.lines is not None and not _settle(ranges, f.lines):
            unsure.append(rel)
        coarse = bool(unread) and set(f.units) == {rel} and any(i.startswith(rel + ":") for i in known)
        gone = [] if coarse else sorted(i for i in known if i not in units and i.startswith(rel + ":"))
        for p, piece in enumerate(pieces):
            ev = piece["ev"]
            for x in _parts(f, piece, [r for r in ranges if r["event"] == p], gone):
                uid = x["unit"] or rel
                e = {"event": ev["id"], "agent": piece["agent"], "file": rel, "start": x["start"], "end": x["end"],
                     "unit": uid, "added": x["added"], "removed": x["removed"], "scope": None}
                if ev.get("via"):
                    e["via"] = ev["via"]
                if x.get("deleted") or f.lines is None:
                    e["deleted"] = True
                e.update(_lines=x["lines"], _loose=x["unit"] is None and f.lines is not None, _coarse=coarse,
                         _at=when[id(ev)], _who="worker" if not piece["agent"] else
                         names.get(piece["agent"], "subagent " + piece["agent"]),
                         _test=(units.get(uid) or {}).get("test", concepts._is_test(rel)))
                edits.append(e)
        if coarse:
            notes.append("edits in %s can't be placed on a concept: it is one unit now, and the index maps its "
                         "functions" % rel)
    edits.sort(key=lambda e: e["_at"])

    scope, reviews = _scope_of(sdir, trace, n), _reviews(sdir, n)
    accepted = {i for r in reviews.values() if r.get("state") == "accepted" for i in r.get("units") or []}
    reach = []

    def reaches():  # (a new test file: is what it tests in the scope?)
        if not reach:
            new = [e["unit"] for e in edits if not e["_test"] and e["scope"] == "in"]
            reach.append(set(graph.tests_reaching(graph.build(root, units), scope["own"] + new)))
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
                entries[eid] = dict({"doc": d.doc, "key": k, "line": d.line[k]} if d else {
                    "unit": k, "new": bool(dd) and not e["_loose"] and not e["_coarse"] and k not in known
                    and not e.get("deleted"),
                    "test": e["_test"]}, added=0, removed=0, scope=None, review="pending", by=[], edits=[], _id=eid)
            entries[eid]["edits"].append(e)
    for eid, x in entries.items():
        for e in x["edits"]:
            x["added"] += e["added"]
            x["removed"] += e["removed"]
            if e["_who"] not in x["by"]:
                x["by"].append(e["_who"])
        if scope:
            x["scope"] = max((e["scope"] for e in x["edits"]), key=RANK.get)
        r = reviews.get(eid)
        if r and r.get("state") in ("accepted", "sent-back") and {e["event"] for e in x["edits"]} <= set(r["events"]):
            x["review"] = r["state"]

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
    mine = [e for aid, evs in [(None, trace)] + list(subs.items()) for e in evs
            if e.get("kind") == "tool" and in_turn(e, aid)]
    st = paths.read_json(os.path.join(sdir, "watch.json"), {})
    gaps = st.get("gaps") if isinstance(st, dict) and isinstance(st.get("gaps"), list) else [[0, paths.now()]]
    if any(e.get("tool") == "Bash" and any(a <= (e.get("done") or e["ts"]) <= b for a, b in gaps) for e in mine):
        notes.append("Bash calls were made while aic was not watching: what they edited is not known")
    if any(e.get("tool") == "NotebookEdit" and not e.get("error") for e in mine):
        notes.append("notebook edits are not listed: %s" % ", ".join(sorted({
            str(e.get("file")) for e in mine if e.get("tool") == "NotebookEdit"})))
    if any(e.get("tool") == "SendMessage" for e in mine):
        notes.append("a subagent started in an earlier turn may have been sent on: its edits are listed in that turn")
    if lost.get(n):
        notes.append("%d subagent call(s) have no transcript aic knows of (yet): their edits are not listed"
                     % len(lost[n]))
    if not paths.pid_alive(paths.read_text(os.path.join(paths.aic_dir(root), "watch.pid")).strip()):
        notes.append("`aic watch` is not running: anything done since it stopped is missing")
    busy = n == last and (paths.worker(root, sid) or {}).get("state") in ("busy", "held", "asking")
    text = str(prompt[-1].get("text") or "").strip()
    return {"turn": n, "running": busy or any(x.get("state") == "running" and turns.get(x.get("agent")) == n
                                              for x in index.values()),
            "prompt": text.split("\n")[0],
            "scope": {"keys": scope["keys"], "units": len(scope["own"])} if scope else None,
            "concepts": sorted((x for x in entries.values() if "key" in x), key=lambda x: (x["doc"], x["line"])),
            "uncovered": [x for x in entries.values() if "unit" in x], "notes": notes}


def turn(root, which="last", doc=None, sid=None):
    """What the AI did in turn `which` of the attached worker (a number, or last): see PROTOCOL.md "Turns"."""
    d = _build(root, which, doc, sid)

    def public(x):
        return {k: v for k, v in x.items() if k[0] != "_"}
    for k in ("concepts", "uncovered"):
        d[k] = [dict(public(x), edits=[public(e) for e in x["edits"]]) for x in d[k]]
    return d


def text(d, st=style.PLAIN):
    """turn() as people read it: one line per concept or uncovered unit, outside ones first."""
    out = ["%s%s  %s" % (st("head", "turn %d" % d["turn"]), st("yellow", " (running)") if d["running"] else "",
                         st.prose(d["prompt"]))]
    out.append("%s %s %s" % (st("dim", "scope:"), ", ".join(st.key(k) for k in d["scope"]["keys"]),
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
                else [])))
    if not d["concepts"] and not d["uncovered"]:
        out.append(st("dim", "no edits to the code"))
    return "\n".join(out + ["%s: %s" % (st("note", "note"), st.auto(x)) for x in d["notes"]])


# -- decisions ----------------------------------------------------------------
def _entry(root, which, concept, doc, unit, seen=None, sid=None):
    """(turn number, the entry named, the events in it up to `seen`: what the human had on screen)."""
    d = _build(root, which, doc if concept else None, sid)
    if concept:
        hits = [x for x in d["concepts"] if x["key"] == concept] or \
            [x for x in d["concepts"] if x["key"].endswith("/" + concept)]
    else:
        hits = [x for x in d["uncovered"] if x["unit"] == unit]
    if len(hits) != 1:
        raise docs.DocError("turn %d %s %s" % (d["turn"], "touched several concepts named" if hits else
                                               "did not touch", concept or unit))
    events = concepts._uniq(e["event"] for e in hits[0]["edits"])
    if seen:
        if seen not in events:
            raise docs.DocError("no edit %s in %s" % (seen, concept or unit))
        events = events[:events.index(seen) + 1]
    return d["turn"], hits[0], events


def accept(root, sid, which, concept=None, doc=None, unit=None, undo=False, seen=None):
    """Accept one concept (or uncovered unit) of a turn, or (undo) make it pending again. -> one line."""
    n, x, events = _entry(root, which, concept, doc, unit, seen, sid)
    out = concepts._uniq(e["unit"] for e in x["edits"] if e["_out"] and e["event"] in events)
    _decide(paths.session_dir(root, sid), n, x["_id"], None if undo else {
        "state": "accepted", "events": events, "units": out, "at": paths.now()})
    return "%s %s of turn %d" % ("reopened" if undo else "accepted", x.get("key") or x["unit"], n)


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
                          back={"turn": n, "sid": sid, "id": x["_id"], "events": events, "reason": reason})
