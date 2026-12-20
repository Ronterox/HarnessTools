"""Latency benchmark for deskpilot over MCP stdio, entirely on a sandbox X display.

Scenario (mirrors a slow real run): open a page, type a URL + Enter, wait for the result text, press
End, snapshot. Offline: a local HTTP server answers /search?q=X after a known delay with a dense page.
Firefox is used if it runs in the sandbox, else a Tk app with the same behaviour.

Run:   .venv/bin/python tests/bench_latency.py [--json out.json] [--reps 5] [--app firefox|tk] [--src DIR]
(--src: benchmark another checkout's src/, e.g. `git archive HEAD src | tar -x -C /tmp/x` then --src /tmp/x/src)
Diff before/after:  diff <(jq -S . before.json) <(jq -S . after.json)
Rows are wall ms per MCP call (time.perf_counter around call_tool); 'n/a' = until= value not supported.
"""
import argparse
import asyncio
import json
import os
import re
import statistics
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

HERE = os.path.dirname(os.path.abspath(__file__))
DELAY = 0.8  # server-side delay of /search, seconds
HOLD_MS = 60  # deskpilot's default key hold
LOREM = ("The quick brown fox jumps over the lazy dog while benchmark paragraphs keep the page dense "
         "with ordinary words that an OCR pass has to read line after line. ") * 4

arrivals: dict[str, float] = {}  # query -> perf_counter when the request arrived


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/search":
            q = parse_qs(u.query).get("q", [""])[0]
            arrivals[q] = time.perf_counter()
            time.sleep(DELAY)
            title, body = f"Result for {q}", f"<h1>Result for {q}</h1>"
            body += "".join(f"<p>{i}. {LOREM}</p>" for i in range(40)) + "<p>END OF PAGE marker</p>"
        else:
            title, body = "Bench start", "<h1>Bench start page READY</h1><p>Waiting for a query.</p>"
        data = f"<html><head><title>{title}</title></head><body style='font-size:20px'>{body}</body></html>".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


TK_APP = '''
import sys, tkinter as tk, urllib.request, threading
root = tk.Tk(); root.title("bench tk"); root.geometry("900x600+0+0")
lab = tk.Label(root, text="Bench start page READY", font=("DejaVu Sans", 22), justify="left", anchor="nw")
ent = tk.Entry(root, font=("DejaVu Sans", 14)); ent.pack(fill="x"); lab.pack(fill="both", expand=True)
ent.focus_force(); root.bind("<Control-l>", lambda e: (ent.focus_force(), ent.select_range(0, "end"), "break")[-1])
def go(_e=None):
    url = ent.get(); ent.delete(0, "end")
    def work():
        txt = urllib.request.urlopen(url).read().decode()
        import re; t = re.sub(r"<[^>]+>", "\\n", txt.split("</title>")[1])
        root.after(0, lambda: (lab.config(text="\\n".join(l for l in t.splitlines() if l.strip())[:3000]),
                               root.title(re.search("<title>(.*?)</title>", txt).group(1))))
    threading.Thread(target=work, daemon=True).start()
ent.bind("<Return>", go); root.mainloop()
'''


def text_of(res) -> str:
    return "\n".join(getattr(c, "text", f"<{c.type}>") for c in res.content)


def med(xs):
    return round(statistics.median(xs), 1) if xs else None


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="write results to this path")
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--src", default=os.path.join(HERE, "..", "src"), help="deskpilot src dir to benchmark")
    ap.add_argument("--app", choices=["firefox", "tk"], help="force the app (default: firefox, else tk)")
    args = ap.parse_args()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    tmp = tempfile.mkdtemp(prefix="dpbench-")

    env = {**os.environ, "PYTHONPATH": args.src}
    params = StdioServerParameters(command=sys.executable, args=["-m", "deskpilot.server"], env=env)
    results: dict = {}
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()

        async def raw(name, **kw):
            t0 = time.perf_counter()
            res = await s.call_tool(name, kw)
            t1 = time.perf_counter()
            return res, text_of(res), t0, t1

        async def timed(name, **kw):
            res, out, t0, t1 = await raw(name, **kw)
            if res.is_error:
                if name == "wait":
                    print("screen was:", (await s.call_tool("read_screen", {"window": kw.get("window")}))
                          .content[0].text[:500])
                raise RuntimeError(f"{name} error: {out[:300]}")
            return (t1 - t0) * 1000, out

        async def repeat(label, n, fn):
            ms = []
            for _ in range(n):
                ms.append(await fn())
            results[label] = {"median_ms": med(ms), "min_ms": round(min(ms), 1), "max_ms": round(max(ms), 1),
                              "runs": [round(m, 1) for m in ms]}
            print(f"  {label:<42} {results[label]['median_ms']:>8} ms  (min {results[label]['min_ms']}, max {results[label]['max_ms']})", flush=True)

        def na(label):
            results[label] = None
            print(f"  {label:<42} {'n/a':>8}", flush=True)

        try:
            await timed("display", action="sandbox", size="1280x800")
            app = None
            if args.app != "tk":
                prof = os.path.join(tmp, "ff")
                os.makedirs(prof)
                prefs = {  # no first-run animation, welcome/terms prompts, update or telemetry notices
                    "browser.shell.checkDefaultBrowser": False, "browser.aboutwelcome.enabled": False,
                    "trailhead.firstrun.didSeeAboutWelcome": True, "browser.startup.homepage_override.mstone": "ignore",
                    "startup.homepage_welcome_url": "", "startup.homepage_welcome_url.additional": "",
                    "browser.startup.firstrunSkipsHomepage": True,
                    "datareporting.policy.dataSubmissionPolicyBypassNotification": True,
                    "toolkit.telemetry.reportingpolicy.firstRun": False,
                    "datareporting.healthreport.uploadEnabled": False, "app.update.auto": False,
                    "browser.tabs.warnOnClose": False, "toolkit.cosmeticAnimations.enabled": False,
                    "ui.prefersReducedMotion": 1, "browser.newtabpage.enabled": False, "browser.startup.page": 0,
                }
                with open(os.path.join(prof, "user.js"), "w") as f:
                    f.writelines(f"user_pref({k!r}, {json.dumps(v)});\n".replace("'", '"') for k, v in prefs.items())
                _, out = await timed("window", action="launch", timeout=60,
                                     target=f"firefox --new-instance --no-remote --profile {prof} {base}/", display="sandbox")
                # Firefox hands off to a child process, so the window may not be the launched pid's: address
                # it by app name. Start-up (and the page) is not part of the measurement.
                win = "firefox"
                res, o, *_ = await raw("wait", until="text", text="READY", window=win, timeout=90)
                await asyncio.sleep(3)
                res, o, *_ = await raw("wait", until="window", target="Bench start", timeout=30)
                if res.is_error:
                    print("firefox: expected page title 'Bench start' not found:", o[:200])
                else:
                    res, o, *_ = await raw("wait", until="text", text="READY", window=win, timeout=30)
                    if not res.is_error:
                        app = "firefox"
                if not app:
                    await raw("process", action="kill", pid=int(re.search(r"pid (\d+)", out).group(1)))
                    print("firefox not usable in the sandbox; falling back to tk")
            if not app:
                if args.app == "firefox":
                    raise SystemExit("firefox not usable in the sandbox")
                script = os.path.join(tmp, "tkapp.py")
                open(script, "w").write(TK_APP)
                _, out = await timed("window", action="launch", target=f"{sys.executable} {script}", display="sandbox")
                win = "pid:" + re.search(r"pid (\d+)", out).group(1)
                await timed("wait", until="text", text="READY", window=win, timeout=20)
                app = "tk"
            results["_app"] = app
            # Sanity: expected page title and one small screenshot (inspect it: no prompt may be up).
            await timed("wait", until="window", target="Bench start" if app == "firefox" else "bench tk", timeout=10)
            shot = await s.call_tool("screenshot", {"window": win, "max_side": 480})
            for c in shot.content:
                if c.type == "image":
                    import base64
                    path = os.path.join(tmp, "sanity.jpg")
                    open(path, "wb").write(base64.b64decode(c.data))
                    print("sanity screenshot:", path)
            print(f"app: {app}; server delay {DELAY * 1000:.0f} ms; reps {args.reps}")
            print(f"  {'call':<42} {'median':>8}")
            n = args.reps
            urlkey = "ctrl+l"
            q_i = [0]

            def fresh_url():
                q_i[0] += 1
                q = f"quokka{q_i[0]}x"
                return q, f"{base}/search?q={q}"

            async def c_windows():
                return (await timed("windows"))[0]

            async def c_key():
                return (await timed("input", action="key", keys="shift", window=win))[0]

            async def c_type():
                await timed("input", action="key", keys=urlkey, window=win)
                ms = (await timed("input", action="type", text="abcdefghijklmnopqrstuv", window=win))[0]
                await timed("input", action="key", keys="ctrl+a BackSpace Escape Escape", window=win)
                return ms

            async def c_seq5():
                return (await timed("sequence", window=win,
                                    steps=[{"do": "key", "keys": "shift"}] * 5))[0]

            async def c_wait_text():
                return (await timed("wait", until="text", text="READY", window=win, timeout=10))[0]

            def reaction(until):
                async def f():
                    q, url = fresh_url()
                    await timed("input", action="key", keys=urlkey, window=win)
                    await timed("input", action="type", text=url + "\n", window=win)
                    kw = dict(until=until, window=win, timeout=15)
                    kw["text"] = f"Result for {q}" if until in ("text", "title") else None
                    if kw["text"] is None:
                        del kw["text"]
                    res, out, t0, t1 = await raw("wait", **kw)
                    if res.is_error:
                        print("screen was:", (await s.call_tool("read_screen", {"window": win})).content[0].text[:400])
                        raise RuntimeError(out[:200])
                    # arrival may lag the Enter slightly; the page is ready DELAY after arrival
                    return (t1 - (arrivals[q] + DELAY)) * 1000
                return f

            async def c_scenario_seq():
                q, url = fresh_url()
                ms, out = await timed("sequence", window=win, steps=[
                    {"do": "key", "keys": urlkey},
                    {"do": "type", "text": url + "\n"},
                    {"do": "wait", "until": "text", "text": f"Result for {q}", "timeout": 15},
                    {"do": "key", "keys": "End"},
                    {"do": "shot", "label": "end"},
                ])
                if "all 5 steps ok" not in out:
                    raise RuntimeError(out[:300])
                return ms

            async def c_scenario_calls():
                q, url = fresh_url()
                t0 = time.perf_counter()
                await timed("input", action="key", keys=urlkey, window=win)
                await timed("input", action="type", text=url + "\n", window=win)
                await timed("wait", until="text", text=f"Result for {q}", window=win, timeout=15)
                await timed("input", action="key", keys="End", window=win)
                await timed("screenshot", window=win)
                return (time.perf_counter() - t0) * 1000

            await repeat("windows()", n, c_windows)
            await repeat("input key (1 key)", n, c_key)
            await repeat("input type (22 chars)", n, c_type)
            await repeat("sequence 5 key steps (total)", n, c_seq5)
            if results["sequence 5 key steps (total)"]:
                per = [(m - 5 * HOLD_MS) / 5 for m in results["sequence 5 key steps (total)"]["runs"]]
                results["sequence per-step overhead"] = {"median_ms": med(per), "min_ms": round(min(per), 1),
                                                         "max_ms": round(max(per), 1), "runs": [round(p, 1) for p in per]}
                print(f"  {'  per-step overhead (total-5*hold)/5':<42} {med(per):>8} ms")
            await repeat("wait text already on screen", n, c_wait_text)
            await repeat("wait text reaction latency (past ready)", 3, reaction("text"))
            async def supported(**kw):  # False if the server rejects this until= value
                res, out, *_ = await raw("wait", window=win, timeout=2, **kw)
                return not (res.is_error and "until must be" in out)

            label = "wait title reaction latency (past ready)"
            if await supported(until="title", text="Result"):
                await repeat(label, 3, reaction("title"))
            else:
                na(label)
            label = "wait stable on static screen"
            if await supported(until="stable"):
                async def c_stable():
                    return (await timed("wait", until="stable", window=win, timeout=10))[0]
                await repeat(label, n, c_stable)
            else:
                na(label)
            await repeat("scenario as one sequence (total)", 3, c_scenario_seq)
            await repeat("scenario as separate calls (total)", 3, c_scenario_calls)
        finally:
            await raw("display", action="stop")
            srv.shutdown()
    if args.json:
        with open(args.json, "w") as f:
            json.dump(results, f, indent=1)
        print("wrote", args.json)


asyncio.run(main())
