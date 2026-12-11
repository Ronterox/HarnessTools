"""Context and cost per session (compile, ask, worker) in usage.json, plus the
account quota read from the OMC HUD cache when present (never fetched).

"How full is the context" is the prompt size of a session's latest model
call: input + cache read + cache write of the last assistant message in that
session's transcript. The totals in a `claude -p` result are summed over every
call of the run, so they are only used for cost.
"""
import json
import os
from datetime import datetime

from . import live, paths, style

MAX_CALLS = 30
OMC_CACHE = os.path.expanduser("~/.claude/plugins/oh-my-claudecode/.usage-cache-anthropic.json")


def ctx_tokens(u):
    if not isinstance(u, dict):
        return None
    return sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens",
                                             "cache_read_input_tokens"))


def last_assistant_usage(transcript, tail_bytes=400000):
    """(model, usage) of the newest assistant message in a transcript, or (None, None)."""
    try:
        with open(transcript, "rb") as f:
            f.seek(max(0, os.path.getsize(transcript) - tail_bytes))
            lines = f.read().splitlines()
    except OSError:
        return None, None
    for raw in reversed(lines):
        if b'"compact_boundary"' in raw:  # compacted after the last reply: use its size
            try:
                meta = json.loads(raw).get("compactMetadata") or {}
            except ValueError:
                meta = {}
            if isinstance(meta.get("postTokens"), int):
                return None, {"input_tokens": meta["postTokens"]}
        if b'"assistant"' not in raw or b'"usage"' not in raw:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        m = d.get("message") if isinstance(d, dict) else None
        if isinstance(m, dict) and isinstance(m.get("usage"), dict) and not d.get("isSidechain"):
            return m.get("model"), m["usage"]
    return None, None


def _path(sdir):
    return os.path.join(sdir, "usage.json")


def modify(sdir, fn):
    p = _path(sdir)
    with paths.locked(p):
        data = paths.read_json(p, {}) or {}
        fn(data)
        paths.write_json(p, data)
        return data


def record_call(root, sdir, key, out, note, task=None, doc=None, stats=None, extra=None):
    """After a compiler call: context from its transcript, cost from the result.
    task, doc: what it was for; stats: {tools, seconds} when it was streamed (live.Call);
    extra: merged into the call's record (run_claude's usage_extra: a concept compile's
    {"concepts": n, "units": n, "files": {file: units}})."""
    sid = out.get("session_id")
    model, u = last_assistant_usage(os.path.join(paths.claude_project_dir(root), "%s.jsonl" % sid))
    mu = out.get("modelUsage") if isinstance(out.get("modelUsage"), dict) else {}
    windows = {m: v.get("contextWindow") for m, v in mu.items()
               if isinstance(v, dict) and isinstance(v.get("contextWindow"), int)}
    model = model or (max(mu, key=lambda m: (mu[m] or {}).get("costUSD") or 0) if mu else None)
    total = out.get("usage") if isinstance(out.get("usage"), dict) else {}
    cost = float(out.get("total_cost_usd") or 0)

    def upd(d):
        d.setdefault("windows", {}).update(windows)
        e = d.get(key) if isinstance(d.get(key), dict) else {}
        if e.get("session_id") != sid:  # a new session (first call or after compact/reset)
            e = {"compacted_from": e.get("compacted_from"), "calls": e.get("calls", [])}
        e.update(session_id=sid, model=model, updated=paths.now(),
                 turns=int(e.get("turns") or 0) + 1,
                 cost_usd=round(float(e.get("cost_usd") or 0) + cost, 4))
        if u:
            e["ctx_tokens"] = ctx_tokens(u)
        e["ctx_window"] = d["windows"].get(model) or e.get("ctx_window")
        call = {
            "ts": paths.now(), "note": note, "cost": round(cost, 4),
            "in": int(total.get("input_tokens") or 0),
            "cache_read": int(total.get("cache_read_input_tokens") or 0),
            "cache_write": int(total.get("cache_creation_input_tokens") or 0),
            "out": int(total.get("output_tokens") or 0),
            "task": task or key.partition(".")[0], "doc": doc or key.partition(".")[2] or None,
            "model": model, "turns": out.get("num_turns"),
            "seconds": (stats or {}).get("seconds") or _s(out.get("duration_ms")),
            "api_seconds": _s(out.get("duration_api_ms"))}
        if stats and stats.get("tools") is not None:
            call["tools"] = stats["tools"]
        if isinstance(extra, dict):
            call.update({k: v for k, v in extra.items() if k not in call})
        e["calls"] = (e.get("calls") or [])[-(MAX_CALLS - 1):] + [call]
        d[key] = e
    return modify(sdir, upd)


def _s(ms):
    return round(ms / 1000.0, 1) if isinstance(ms, (int, float)) and not isinstance(ms, bool) else None


def restart(sdir, key, old_sid):
    """A compact/reset: the next call opens a fresh session."""
    def upd(d):
        e = d.get(key) if isinstance(d.get(key), dict) else {}
        d[key] = {"session_id": None, "model": e.get("model"), "ctx_tokens": 0,
                  "ctx_window": e.get("ctx_window"), "turns": 0, "cost_usd": 0.0,
                  "compacted_from": old_sid, "calls": e.get("calls", []), "updated": paths.now()}
    modify(sdir, upd)


def record_worker(sdir, model, u, turn):
    tokens = ctx_tokens(u)

    def upd(d):
        old = d.get("worker") or {}
        m = model or old.get("model")
        if (old.get("ctx_tokens"), old.get("model"), old.get("turn")) == (tokens, m, turn):
            return
        d["worker"] = {"model": m, "ctx_tokens": tokens, "turn": turn, "updated": paths.now(),
                       "ctx_window": (d.get("windows") or {}).get(m)}
    modify(sdir, upd)


def _until(v):
    """Seconds from now to `v` (ISO 8601, or epoch s/ms), or None."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        t = v / 1000.0 if v > 1e11 else float(v)
    elif isinstance(v, str):
        try:
            t = datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    else:
        return None
    return int(t - paths.now())


def quota():
    """Account quota from the OMC HUD cache, or None. Never makes a request."""
    d = paths.read_json(OMC_CACHE)
    if not isinstance(d, dict) or not isinstance(d.get("data"), dict) or d.get("error"):
        return None
    q = d["data"]
    ts = d.get("lastSuccessAt") or d.get("timestamp")
    return {
        "five_hour": q.get("fiveHourPercent"), "five_hour_resets_in": _until(q.get("fiveHourResetsAt")),
        "weekly": q.get("weeklyPercent"), "weekly_resets_in": _until(q.get("weeklyResetsAt")),
        "buckets": [{"id": b.get("id"), "label": b.get("label"), "percent": b.get("percent"),
                     "resets_in": _until(b.get("resetsAt")), "active": b.get("isActive")}
                    for b in q.get("scopedWeeklyBuckets") or [] if isinstance(b, dict)],
        "age_s": int(paths.now() - ts / 1000.0) if isinstance(ts, (int, float)) else None,
    }


def report(root, sid):
    """sid: the worker session (None: none attached; its sessions are then empty)."""
    return {"sessions": paths.read_json(_path(paths.session_dir(root, sid)), {}) or {} if sid else {},
            "quota": quota(), "calls": calls(root, sid)}


def calls(root, sid=None):
    """Every recorded model call of the project, oldest first: the worker session's
    compile/ask, the concept doc calls (.aic/concepts) and `aic compile FILE` (.aic/files)."""
    aic = paths.aic_dir(root)
    where = [(_path(paths.session_dir(root, sid)), "session")] if sid else []
    where.append((os.path.join(aic, "concepts", "usage.json"), "concepts"))
    for d, _, names in os.walk(os.path.join(aic, "files")):
        if "usage.json" in names:
            where.append((os.path.join(d, "usage.json"), "file"))
    out = []
    for p, source in where:
        data = paths.read_json(p, {}) or {}
        for key, e in data.items() if isinstance(data, dict) else ():
            for c in (e.get("calls") or []) if isinstance(e, dict) and key not in ("worker", "windows") else ():
                if isinstance(c, dict):
                    c = dict(c, source=source, key=key)
                    if not c.get("task"):  # (recorded before calls had a task)
                        c["task"] = "compact" if c.get("note") == "handoff" else key.partition(".")[0]
                        c["doc"] = key.partition(".")[2] or None
                    out.append(c)
    return sorted(out, key=lambda c: c.get("ts") or 0)


def _k(n):
    return "%dk" % round((n or 0) / 1000.0) if (n or 0) >= 1000 else str(n or 0)


def _dur(sec):
    sec = float(sec or 0)
    return "%.1fs" % sec if sec < 60 else "%dm%02ds" % (sec // 60, sec % 60)


def _prompt(c):
    return int(c.get("in") or 0) + int(c.get("cache_read") or 0) + int(c.get("cache_write") or 0)


def text(rep, st=style.PLAIN, recent=15):
    """Sessions (context, cost), quota, then the recent calls and their totals by task, doc and file."""
    lines = []
    for key in ("compile", "ask", "worker"):
        e = rep["sessions"].get(key)
        if not isinstance(e, dict):
            lines.append("%s %s" % (st.pad("head", key, 8), st("dim", "(no session yet)")))
            continue
        win = e.get("ctx_window")
        pct = 100 * (e.get("ctx_tokens") or 0) // win if win else None
        ctx = "%s/%s (%d%%)" % (_k(e.get("ctx_tokens")), _k(win), pct) if win else _k(e.get("ctx_tokens"))
        hot = "bad" if pct is not None and pct >= 80 else "yellow" if pct is not None and pct >= 50 else None
        if key == "worker":
            extra = "turn %s" % e.get("turn")
        else:
            extra = "%s calls  $%.2f" % (e.get("turns", 0), e.get("cost_usd") or 0)
        lines.append("%s %s %s %s %s" % (st.pad("head", key, 8), st.pad("bold", e.get("model") or "?", 20),
                                         st("dim", "ctx"), st.pad(hot, ctx, 18) if hot else st.figures("%-18s" % ctx),
                                         st.figures(extra)))
    q = rep.get("quota")
    if q:
        lines.append("%s %s" % (st.pad("head", "quota", 8), st.figures("5h %s%%  weekly %s%%%s" % (
            q.get("five_hour"), q.get("weekly"), "".join("  %s %s%%" % (b["label"], b["percent"])
                                                         for b in q["buckets"])))))
    calls = rep.get("calls") or []
    if not calls:
        return "\n".join(lines)
    lines += ["", st("head", "recent calls") + st("dim", " (last %d of %d; time = wall clock, api = model time)"
                                                  % (min(recent, len(calls)), len(calls)))]
    lines.append(st("dim", "  %-5s  %-8s %-18s %-12s %7s %7s %7s %6s %7s %6s %5s" % (
        "time", "task", "doc / file", "model", "time", "api", "in", "out", "cache", "cost", "tools")))
    for c in calls[-recent:]:
        doc = c.get("doc") or "-"
        lines.append("  %s  %s %s %s %s" % (
            st("dim", datetime.fromtimestamp(c.get("ts") or 0).strftime("%H:%M")), st.pad("cyan", c["task"][:8], 8),
            st.pad("bold", doc if len(doc) <= 18 else "…" + doc[-17:], 18),
            st.pad("dim", (c.get("model") or "?").replace("claude-", "")[:12], 12), st.figures(
                "%7s %7s %7s %6s %7s %6s %5s" % (
                    _dur(c.get("seconds")) if c.get("seconds") is not None else "-",
                    _dur(c.get("api_seconds")) if c.get("api_seconds") is not None else "-",
                    live.k(_prompt(c)), live.k(c.get("out")), live.k(c.get("cache_read")),
                    "$%.2f" % (c.get("cost") or 0), c["tools"] if c.get("tools") is not None else "-"))))

    def group(name, keyf):
        g = {}
        for c in calls:
            kk = keyf(c)
            if kk:
                x = g.setdefault(kk, [0, None, 0, 0, 0.0])
                x[0] += 1
                if c.get("seconds") is not None:  # (calls recorded before aic timed them have none)
                    x[1] = (x[1] or 0) + float(c["seconds"])
                x[2] += _prompt(c)
                x[3] += int(c.get("out") or 0)
                x[4] += float(c.get("cost") or 0)
        lines.extend(["", st("head", name)])
        for kk, (n, sec, i, o, cost) in sorted(g.items(), key=lambda kv: -kv[1][4]):
            lines.append("  %s %s" % (st.pad("bold", kk if len(kk) <= 24 else "…" + kk[-23:], 24), st.figures(
                "%3d call%s %8s  %7s in / %6s out  $%.2f" % (n, " " if n == 1 else "s", "-" if sec is None else _dur(sec),
                                                            live.k(i), live.k(o), cost))))

    group("by task", lambda c: c["task"])
    group("by doc / file", lambda c: c.get("doc"))
    files = {}
    for c in calls:
        for f, n in (c.get("files") or {}).items():
            x = files.setdefault(f, [0, 0, 0.0])
            x[0] += 1
            x[1] += n
            x[2] += float(c.get("seconds") or 0)
    if files:
        lines += ["", st("head", "concept compiles by file") + st(
            "dim", " (the units of each file whose code was in the call; one call's time is not split by file)")]
        for f, (n, u, sec) in sorted(files.items(), key=lambda kv: -kv[1][1]):
            lines.append("  %s %s  %s" % (
                st.pad("bold", f if len(f) <= 32 else "…" + f[-31:], 32), st.figures("%3d call%s %4d unit%s" % (
                    n, " " if n == 1 else "s", u, " " if u == 1 else "s")),
                st("dim", "in calls of %s together" % _dur(sec))))
    tot = [len(calls), sum(float(c.get("seconds") or 0) for c in calls), sum(_prompt(c) for c in calls),
           sum(int(c.get("out") or 0) for c in calls), sum(float(c.get("cost") or 0) for c in calls)]
    lines += ["", "%s %s" % (st("head", "total"), st.figures("%d calls  %s  %s in / %s out  $%.2f" % (
        tot[0], _dur(tot[1]), live.k(tot[2]), live.k(tot[3]), tot[4])))]
    return "\n".join(lines)
