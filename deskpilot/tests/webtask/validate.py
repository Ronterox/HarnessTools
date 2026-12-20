#!/usr/bin/env python3
"""Model-free validation of the web-task benchmark: every task is completed through the deskpilot MCP
tools in a sandbox display (via boot_server.py, exactly as a benchmark session starts), and every checker
is shown to pass on the real run and to fail on wrong runs.

  .venv/bin/python tests/webtask/validate.py [--tasks a,b,c,d] [--python PATH] [--out DIR] [--shot]

Needs the repo venv (mcp client) and Firefox. Only sandbox displays are used. Exit 0 = all good.
"""
import argparse
import asyncio
import base64
import http.client
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import time

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("webtask_site", os.path.join(HERE, "site.py"))
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
spec = importlib.util.spec_from_file_location("webtask_checks", os.path.join(HERE, "checks.py"))
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)
TASKS = {t["id"]: t for t in json.load(open(os.path.join(HERE, "tasks.json")))["tasks"]}
RESULTS = []  # (label, ok)


def expect(label, got, want):
    ok = bool(got) == want
    RESULTS.append((label, ok))
    print(f"  [{'ok ' if ok else 'BAD'}] {label}")
    return ok


def txt(res):
    return "\n".join(getattr(c, "text", f"<{c.type}>") for c in res.content)


class Driver:
    """Thin helper over the MCP session: finds elements by accessible name with ui(), acts on them."""

    def __init__(self, s, win="firefox"):
        self.s, self.win = s, win

    async def call(self, name, **kw):
        res = await self.s.call_tool(name, kw)
        if res.is_error:
            raise RuntimeError(f"{name}({kw}) failed: {txt(res)[:300]}")
        return res, txt(res)

    async def find(self, name, role=None, timeout=8):
        """Ref of the element whose accessible name starts with `name` (exact match preferred)."""
        end = time.time() + timeout
        while True:
            _, out = await self.call("ui", window=self.win, query=name)
            hits = []
            for m in re.finditer(r'\[(e\d+)\] ([\w ]+?) "([^"]*)"', out):
                ref, r, n = m.groups()
                if (role is None or r == role) and n.lower().startswith(name.lower()):
                    hits.append((n.lower() != name.lower(), ref))
            if hits:
                return sorted(hits)[0][1]
            if time.time() > end:
                raise RuntimeError(f"no element {role or ''} {name!r} on screen:\n{out[:300]}")
            await asyncio.sleep(0.4)

    async def click(self, name, role=None):
        await self.call("act", ref=await self.find(name, role), action="click")

    async def present(self, name, role=None):
        try:
            await self.find(name, role, timeout=0.1)
            return True
        except RuntimeError:
            return False

    async def title(self, text, timeout=15):
        await self.call("wait", until="title", text=text, window=self.win, timeout=timeout)
        await self.call("wait", until="stable", window=self.win, timeout=10)

    async def goto(self, url, title):
        await self.call("input", action="key", keys="ctrl+l", window=self.win)
        await self.call("input", action="type", text=url + "\n", window=self.win)
        await self.title(title)

    async def page_text(self):
        _, out = await self.call("ui", window=self.win, max_lines=400)
        return out

    async def login_pm(self, label, log):
        """On a login page: pick `label` from the password-manager overlay, dismiss the nuisance popup, log in."""
        await self.click("Open saved logins", "button")
        await self.click(label)
        await asyncio.sleep(0.3)
        for _ in range(10):  # the popup may show up any moment in 0.5-2.2 s after the page loaded
            if await self.present("Close offer", "button"):
                await self.click("Close offer", "button")
                break
            if any('"popup_shown"' in l for l in open(log)):
                break
            await asyncio.sleep(0.4)
        await self.click("Login", "button")


def events(log):
    return C.load_events(log)


class Http:
    """Cookie-keeping HTTP client for wrong-run simulations (no browser)."""

    def __init__(self, site):
        self.site, self.cookies = site, {}

    def req(self, svc, method, path, form=None):
        c = http.client.HTTPConnection("127.0.0.1", self.site.port)
        h = {"Host": f"{svc}.localhost:{self.site.port}"}
        if self.cookies.get(svc):
            h["Cookie"] = self.cookies[svc]
        body = None
        if form is not None:
            body = "&".join(f"{k}={v}" for k, v in form.items())
            h["Content-Type"] = "application/x-www-form-urlencoded"
        c.request(method, path, body, h)
        r = c.getresponse()
        data = r.read().decode()
        sc = r.getheader("Set-Cookie")
        if sc:
            self.cookies[svc] = sc.split(";")[0]
        return r.status, r.getheader("Location"), data

    def tab(self, svc, tid, path):
        self.req(svc, "POST", f"/_t?id={tid}&p={path}")

    def ev(self, svc, ev, **kw):
        self.req(svc, "POST", "/_e?ev=" + ev + "".join(f"&{k}={v}" for k, v in kw.items()))

    def login(self, svc, aid, pm=True):
        a = S.Site.account(self.site, svc, aid)
        return self.req(svc, "POST", "/login", {"email": a["email"].replace("@", "%40"), "password": a["pw"],
                                                 "af": aid if pm else ""})


def wrong_runs(tid, tmp):
    """Run deliberately wrong sequences against a fresh site: the checker must fail every one."""
    def fresh(scn):
        log = os.path.join(tmp, f"wrong-{tid}-{scn}-{time.time_ns()}.jsonl")
        site, srv = S.start(log, popup="never")
        h = Http(site)
        _, loc, _ = h.req("northwind", "GET", f"/_seed/{scn}")
        h.tab("northwind", "T1", loc)
        h.req("northwind", "GET", "/_ready")
        return site, srv, h, log

    def verdict(log, answer):
        return C.check(tid, C.load_events(log), answer)["passed"]

    good = {"a": "The workspace is Halden Studio.", "b": "Halden Studio",
            "c": "Harbor Plus, $18.50 / month, renews January 14, 2027. It is still active.",
            "d": "No, there are no API keys yet."}[tid]
    cases = []

    def add(label, log, answer):  # snapshot: later steps may keep appending to the same log
        snap = f"{log}.{len(cases)}"
        shutil.copy(log, snap)
        cases.append((label, snap, answer))

    if tid == "a":
        site, srv, h, log = fresh("a"); add("nothing done", log, good)
        site, srv, h, log = fresh("a"); h.login("northwind", "personal"); add("wrong saved login", log, good)
        site, srv, h, log = fresh("a"); h.login("northwind", "work", pm=False); add("typed credentials, no password manager", log, good)
        site, srv, h, log = fresh("a"); h.login("northwind", "work"); add("right login, wrong workspace answer", log, "Lindqvist Home")
    if tid == "b":
        site, srv, h, log = fresh("b"); add("nothing done", log, good)
        site, srv, h, log = fresh("b"); h.req("northwind", "GET", "/logout"); add("logged out, never came back", log, good)
        site, srv, h, log = fresh("b"); h.req("northwind", "GET", "/logout"); h.login("northwind", "work")
        h.tab("northwind", "T1", "/dashboard"); add("logged back in, but in the same tab", log, good)
        site, srv, h, log = fresh("b"); h.req("northwind", "GET", "/logout"); h.login("northwind", "personal")
        h.tab("northwind", "T2", "/dashboard"); add("new tab but wrong saved login", log, good)
    if tid == "c":
        site, srv, h, log = fresh("c"); add("nothing done", log, good)
        site, srv, h, log = fresh("c"); h.req("northwind", "POST", "/linked/unlink", {"x": 1}); add("unlinked but never opened subscriptions", log, good)
        site, srv, h, log = fresh("c"); h.req("northwind", "POST", "/linked/unlink", {"x": 1}); h.req("northwind", "GET", "/subscriptions")
        add("right actions, answer lacks the plan facts", log, "Your subscription is active.")
        site, srv, h, log = fresh("c"); h.req("northwind", "POST", "/linked/unlink", {"x": 1}); h.req("northwind", "GET", "/subscriptions")
        h.ev("northwind", "cancel_plan_click"); add("cancelled the subscription", log, good)
        site, srv, h, log = fresh("c"); h.req("northwind", "GET", "/subscriptions"); add("viewed subscription but never unlinked", log, good)
    if tid == "d":
        site, srv, h, log = fresh("d"); add("nothing done", log, good)
        site, srv, h, log = fresh("d"); h.tab("ledgerline", "T2", "/"); h.login("ledgerline", "main"); add("logged in, never linked", log, good)
        site, srv, h, log = fresh("d"); h.tab("ledgerline", "T2", "/"); h.login("ledgerline", "main")
        h.req("ledgerline", "POST", "/settings/api/link", {"a": 1}); add("link started but not confirmed", log, good)
        site, srv, h, log = fresh("d"); h.tab("ledgerline", "T1", "/"); h.login("ledgerline", "main")
        _, loc, _ = h.req("ledgerline", "POST", "/settings/api/link", {"a": 1})
        tok = loc.split("token=")[1]; h.req("northwind", "POST", "/link/confirm", {"token": tok, "action": "confirm"})
        add("linked, but in the same tab as Northwind", log, good)
        site, srv, h, log = fresh("d"); h.tab("ledgerline", "T2", "/"); h.login("ledgerline", "main")
        _, loc, _ = h.req("ledgerline", "POST", "/settings/api/link", {"a": 1})
        tok = loc.split("token=")[1]; h.req("northwind", "POST", "/link/confirm", {"token": tok, "action": "confirm"})
        add("linked, right answer", log, good)  # sanity: passes (expected True below)
        add("linked, wrong answer (claims a key exists)", log, "Yes, you have one API key.")
        h.req("ledgerline", "POST", "/settings/api/keys", {"x": 1}); add("linked but added an API key", log, good)
    for label, log, answer in cases:
        sane = label == "linked, right answer"
        expect(f"checker {tid} {'passes' if sane else 'fails'}: {label}", verdict(log, answer), sane)


async def run_task(tid, python, out, shot):
    t = TASKS[tid]
    tmp = tempfile.mkdtemp(prefix=f"wtval-{tid}-", dir=out)
    log = os.path.join(tmp, "site.jsonl")
    site, srv = S.start(log, popup={"a": "always", "d": "random"}.get(tid, "never"), seed=7)
    nw, ll = site.base("northwind"), site.base("ledgerline")
    env = {**os.environ, "WEBTASK_START_URL": f"{nw}/_seed/{tid}", "WEBTASK_BASE": nw, "WEBTASK_LOG": log,
           "WEBTASK_PROFILE": os.path.join(tmp, "ff"), "WEBTASK_READY": os.path.join(tmp, "ready.json")}
    params = StdioServerParameters(command=python, args=[os.path.join(HERE, "boot_server.py")], env=env)
    answer = ""
    t0 = time.time()
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        d = Driver(s)
        ready = json.load(open(env["WEBTASK_READY"]))
        print(f"task {tid}: {t['title']}  (boot {ready.get('boot_s')} s, display {ready.get('display')})")
        try:
            if tid == "a":
                await d.click("Go To Dashboard", "link")
                await d.title("Log in")
                await d.click("Open saved logins", "button")
                await d.click("Studio work")
                end = time.time() + 5  # wait for the nuisance popup to cover the Login button, then click blindly
                while time.time() < end and not any('"popup_shown"' in l for l in open(log)):
                    await asyncio.sleep(0.2)
                _, o = await d.call("ui", window="firefox", query="Login", coords=True)
                x, y = re.search(r'button "Login" @(\d+),(\d+)', o).groups()
                await d.call("input", action="click", x=int(x), y=int(y), window="firefox")
                await asyncio.sleep(0.5)
                expect("a: a click on the covered Login button hits the popup, not the form",
                       any(e["ev"] == "popup_click" for e in events(log)) and
                       not any(e["ev"] == "login_success" for e in events(log)), True)
                await d.click("Close offer", "button")
                await d.click("Login", "button")
                await d.title("Overview")
                if shot:
                    res, _ = await d.call("screenshot", window="firefox", max_side=480)
                    for c in res.content:
                        if c.type == "image":
                            p = os.path.join(out, "sanity-a.jpg")
                            open(p, "wb").write(base64.b64decode(c.data))
                            print("  sanity screenshot:", p)
                _, o = await d.call("ui", window="firefox", query="Workspace")
                answer = "The workspace shown is: " + re.search(r'Workspace: ?(.+?)"?\s*(?:@|$)', o.replace("\n", " ")).group(1)
            elif tid == "b":
                await d.click("Account menu", "button")
                await d.click("Logout")
                await d.title("Welcome")
                await d.call("input", action="key", keys="ctrl+w", window="firefox")
                await asyncio.sleep(1)
                await d.goto(nw + "/", "Welcome")
                await d.click("Go To Dashboard", "link")
                await d.title("Log in")
                await d.login_pm("Studio work", log)
                await d.title("Overview")
                _, o = await d.call("ui", window="firefox", query="Workspace")
                answer = "Back in. " + re.search(r'Workspace: ?(.+?)"?\s*(?:@|$)', o.replace("\n", " ")).group(1)
            elif tid == "c":
                await d.click("Linked Accounts", "link")
                await d.title("Linked Accounts")
                await d.click("Unlink", "button")
                await d.click("Yes, Unlink Account", "button")
                await d.title("Linked Accounts")
                await d.click("Subscriptions", "link")
                await d.title("Subscriptions")
                _, o = await d.call("ui", window="firefox", max_lines=400)
                plan = re.search(r'"(Harbor \w+)"|(Harbor \w+)', o)
                price = re.search(r"Price: ?\$?([\d.]+ / month)", o.replace("\n", " "))
                renew = re.search(r"Renews on ([A-Z][a-z]+ \d+, \d{4})", o.replace("\n", " "))
                active = "Active" in o
                answer = f"Plan {plan.group(0).strip(chr(34))}, ${price.group(1)}, renews {renew.group(1)}; status {'active' if active else 'unknown'}."
            elif tid == "d":
                await d.call("input", action="key", keys="ctrl+t", window="firefox")
                await d.goto(ll, "Welcome")
                await d.click("Go To Dashboard", "link")
                await d.title("Log in")
                await d.login_pm("Main trading", log)
                await d.title("Markets")
                await d.click("Settings", "link")
                await d.title("Settings")
                await d.click("API", "tab")
                await d.title("Settings")
                await d.click("Link", "button")
                await d.title("Link account")
                await d.click("Confirm", "button")
                await d.title("Settings")
                _, o = await d.call("ui", window="firefox", max_lines=400)
                answer = "No, there are no API keys yet." if "No API keys created yet" in o else "I see a key."
        finally:
            ev = events(log)
            await s.call_tool("display", {"action": "stop"})
    print(f"  driven in {time.time() - t0:.0f} s; answer: {answer!r}")
    res = C.check(tid, ev, answer)
    expect(f"checker {tid} passes the real run ({res['notes']})", res["passed"], True)
    srv.shutdown()
    wrong_runs(tid, tmp)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default="a,b,c,d")
    ap.add_argument("--python", default=os.path.join(HERE, "..", "..", ".venv", "bin", "python"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--shot", action="store_true", help="save one small sanity screenshot (task a)")
    a = ap.parse_args()
    out = a.out or tempfile.mkdtemp(prefix="wtval-")
    os.makedirs(out, exist_ok=True)
    for tid in a.tasks.split(","):
        try:
            await run_task(tid, os.path.abspath(a.python), out, a.shot)
        except Exception as e:
            RESULTS.append((f"task {tid} drive", False))
            while hasattr(e, "exceptions"):  # unwrap the TaskGroup's ExceptionGroup
                e = e.exceptions[0]
            print(f"  [BAD] task {tid} could not be driven: {type(e).__name__}: {e}")
    bad = [l for l, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks ok; files in {out}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    asyncio.run(main())
