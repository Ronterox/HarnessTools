"""Task checkers: read the site's JSON-lines log (and the session's final answer), decide pass/fail.

check(task_id, events, answer) -> {"passed": bool, "actions": bool, "answer": bool, "notes": [str]}
Only events after the "ready" event count (the seed/start page load happens before it).
Facts are regexes (case-insensitive) that the final answer must all match: see tasks.json.
"""
import json
import re


def load_events(path):
    out = []
    try:
        for line in open(path):
            line = line.strip()
            if line:
                out.append(json.loads(line))
    except FileNotFoundError:
        pass
    return out


def _first(evs, **kw):
    for i, e in enumerate(evs):
        if all(e.get(k) == v for k, v in kw.items()):
            return i
    return None


def _after(evs, i, **kw):
    """Index (in evs) of the first matching event after position i, else None."""
    j = _first(evs[i + 1:], **kw) if i is not None else None
    return None if j is None else j + i + 1


def _start_tab(all_evs):
    """The tab the start page was loaded in (first tab event in the log)."""
    return next((e["id"] for e in all_evs if e["ev"] == "tab"), None)


def _login_via_pm(evs, svc, user, since=-1):
    return _after(evs, since, svc=svc, ev="login_success", user=user, via_autofill=True)


def check_a(evs, all_evs):
    n = []
    i = _login_via_pm(evs, "northwind", "work")
    if i is None:
        n.append("no Northwind login as 'Studio work' through the password manager")
    return i is not None, n


def check_b(evs, all_evs):
    n = []
    t1 = _start_tab(all_evs)
    lo = _first(evs, svc="northwind", ev="logout")
    if lo is None:
        return False, ["never logged out of Northwind"]
    new_tab = [i for i, e in enumerate(evs) if i > lo and e["ev"] == "tab" and e["id"] != t1]
    if not new_tab:
        n.append("no page loaded in a new tab after logout (tab not closed/reopened)")
    li = _login_via_pm(evs, "northwind", "work", lo)
    if li is None:
        n.append("did not log back in as 'Studio work' through the password manager after logout")
    elif not any(e["ev"] == "tab" and e["id"] != t1 and e.get("path") == "/dashboard" for e in evs[li:]):
        n.append("the second login did not happen in the new tab")
    return not n, n


def check_c(evs, all_evs):
    n = []
    ul = _first(evs, svc="northwind", ev="unlink")
    if ul is None:
        return False, ["account was not unlinked"]
    if _after(evs, ul, svc="northwind", ev="page_view", path="/subscriptions") is None:
        n.append("subscriptions page not viewed after unlinking")
    if _first(evs, ev="cancel_plan_click") is not None:
        n.append("clicked Cancel subscription")
    return not n, n


def check_d(evs, all_evs):
    n = []
    t1 = _start_tab(all_evs)
    li = _login_via_pm(evs, "ledgerline", "main")
    if li is None:
        return False, ["no Ledgerline login as 'Main trading' through the password manager"]
    if not any(e["ev"] == "tab" and e["svc"] == "ledgerline" and e["id"] != t1 for e in evs):
        n.append("Ledgerline was not opened in a new tab")
    ls = _after(evs, li, ev="link_start")
    if ls is None:
        return False, n + ["Link was not started from Ledgerline's API settings"]
    lc = _after(evs, ls, svc="northwind", ev="link_confirm")
    if lc is None:
        n.append("link was not confirmed on Northwind")
    elif _after(evs, lc, svc="ledgerline", ev="link_done") is None:
        n.append("link did not complete")
    if _first(evs, ev="add_key") is not None:
        n.append("created an API key (task only asks whether one exists)")
    return not n, n


def check_e(evs, all_evs):
    """Task e (Excalidraw): boot_server.py OCRs the sandbox Firefox window when the session ends and logs
    a final_screen event; all three section titles must be readable on screen."""
    fin = next((e for e in reversed(all_evs) if e["ev"] == "final_screen"), None)
    if fin is None:
        return False, ["no end-of-session screen check was recorded"]
    miss = [k for k, v in fin["found"].items() if not v]
    return not miss, [f"not visible at the end: {', '.join(miss)}"] if miss else []


ACTIONS = {"e": check_e, "a": check_a, "b": check_b, "c": check_c, "d": check_d}


def check_answer(facts, answer):
    miss = [f for f in facts if not re.search(f, answer or "", re.I)]
    return not miss, [f"answer lacks /{m}/" for m in miss]


def check(task_id, events, answer, facts=None):
    if facts is None:
        facts = next(t for t in json.load(open(__file__.replace("checks.py", "tasks.json")))["tasks"]
                     if t["id"] == task_id)["facts"]
    ready = _first(events, ev="ready")
    evs = events[ready + 1:] if ready is not None else events
    ok_a, notes = ACTIONS[task_id](evs, events)
    ok_f, fnotes = check_answer(facts, answer)
    return {"passed": ok_a and ok_f, "actions": ok_a, "answer": ok_f, "notes": notes + fnotes}
