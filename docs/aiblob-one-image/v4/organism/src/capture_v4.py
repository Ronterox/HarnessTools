"""Round-4 captures of the Flask notes app, on a disposable copy, port 58431.

usage: uv run --with playwright python capture_v4.py ROOT OUT
ROOT holds demo/app (a copy of aiblob/demo/app) and .venv/ (flask, pytest, rich).

Pages: headless system Chrome (Playwright), viewport 380 CSS px, scale 2, plus CSS boxes of named regions.
Terminals: real bash in a private tmux server (socket `aiv4`), pane read with `capture-pane -e` (colours kept)
and photographed unchanged as a <pre>; a `keep` list of line numbers drops the command lines.
"""
import html
import json
import re
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
APP = ROOT / "demo" / "app"
PORT = 58431
BASE = f"http://127.0.0.1:{PORT}"
HOME = ROOT / "home"
HOME.mkdir(exist_ok=True)
ENV = {"PATH": f"{ROOT}/.venv/bin:/usr/bin:/bin", "HOME": str(HOME), "LANG": "C.UTF-8", "COLORTERM": "truecolor"}
SOCK = "aiv4"
VW = 380


def tm(*a, check=True):
    r = subprocess.run(["tmux", "-L", SOCK, "-f", "/dev/null", *map(str, a)], capture_output=True, text=True)
    if r.returncode and check:
        raise RuntimeError(r.stderr)
    return r.stdout


class Term:
    def __init__(self, name, cols, rows, env):
        self.name = name
        envargs = [f"{k}={v}" for k, v in env.items()]
        tm("new-session", "-d", "-s", name, "-x", cols, "-y", rows, "-c", APP,
           "env", "-i", *envargs, "TERM=xterm-256color", "PS1=$ ", "bash", "--norc", "--noprofile")
        tm("set", "-g", "status", "off")
        time.sleep(0.4)

    def text(self, ansi=False):
        a = ["capture-pane", "-p", "-t", self.name] + (["-e"] if ansi else [])
        return tm(*a).rstrip("\n")

    def run(self, s, timeout=120):
        tm("send-keys", "-t", self.name, "-l", s)
        tm("send-keys", "-t", self.name, "Enter")
        time.sleep(0.4)
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.text().rstrip().endswith("$"):
                return
            time.sleep(0.2)
        raise TimeoutError(self.text())

    def clear(self):
        self.run("clear")
        tm("clear-history", "-t", self.name)


from termphoto import shoot_term  # noqa: E402


def shoot_page(pg, png, regions=None):
    pg.wait_for_timeout(120)
    h = pg.evaluate("Math.ceil(document.body.getBoundingClientRect().bottom + 14)")
    pg.screenshot(path=str(png), clip={"x": 0, "y": 0, "width": VW, "height": h}, full_page=True)
    reg = {}
    for k, sel in (regions or {}).items():
        loc = pg.locator(sel).first
        if loc.count():
            b = loc.bounding_box()
            reg[k] = [round(b["x"], 1), round(b["y"], 1), round(min(b["width"], VW - b["x"]), 1), round(b["height"], 1)]
    Path(str(png)[:-4] + ".json").write_text(json.dumps({"w": VW, "h": h, "url": pg.url, "regions": reg}))


tm("kill-server", check=False)
try:
    with sync_playwright() as p:
        br = p.chromium.launch(channel="chrome", headless=True)
        srv = Term("srv", 60, 12, ENV)
        srv.run("python3 -m pytest -q", 300)
        shoot_term(br, srv.text(ansi=True), OUT / "t-pytest.png")
        srv.clear()
        tm("send-keys", "-t", "srv", "-l", f"flask --app app run --port {PORT}")
        tm("send-keys", "-t", "srv", "Enter")
        for _ in range(100):
            if "CTRL+C" in srv.text():
                break
            time.sleep(0.2)
        shoot_term(br, srv.text(ansi=True), OUT / "t-run.png")

        ca = br.new_context(viewport={"width": VW, "height": 700}, device_scale_factor=2)
        a = ca.new_page()
        a.goto(BASE + "/")
        shoot_page(a, OUT / "p-login.png", {"h1": "h1", "form": "body > form", "nav": "nav"})
        a.goto(BASE + "/auth/register")
        a.fill("input[name=username]", "alice")
        a.fill("input[name=password]", "correct-horse-9")
        shoot_page(a, OUT / "p-register.png", {"h1": "h1", "form": "body > form"})
        a.click("body > form button")
        a.wait_for_url(BASE + "/")
        for title, body in (("Trip plan", "Lisbon in May"), ("Groceries", "milk, eggs, coffee"), ("Old draft", "...")):
            a.goto(BASE + "/notes/new")
            a.fill("input[name=title]", title)
            a.fill("textarea[name=body]", body)
            if title == "Groceries":
                shoot_page(a, OUT / "p-new.png", {"h1": "h1", "form": "body > form", "title": "input[name=title]"})
            a.click("body > form button")
            a.wait_for_url("**/notes/*")
        a.goto(BASE + "/")
        shoot_page(a, OUT / "p-list.png", {"h1": "h1", "ul": "ul", "nav": "nav"})
        a.goto(BASE + "/notes/1")
        shoot_page(a, OUT / "p-view.png", {"h1": "h1", "pre": "pre", "edit": "a[href$='/edit']",
                                         "delete": "form[action$='/delete']", "share": "form[action$='/share']"})
        a.goto(BASE + "/notes/1/edit")
        a.fill("textarea[name=body]", "Lisbon in May")
        shoot_page(a, OUT / "p-edit.png", {"h1": "h1", "form": "body > form"})
        a.click("body > form button")
        a.wait_for_url("**/notes/1")
        a.click("form[action$='/share'] button")
        a.wait_for_selector("#share-link")
        share_url = a.get_attribute("#share-link", "href")
        shoot_page(a, OUT / "p-shared-on.png", {"h1": "h1", "link": "#share-link", "unshare": "form[action$='/unshare']"})
        a.goto(BASE + "/notes/2")
        a.click("form[action$='/share'] button")
        a.wait_for_selector("#share-link")
        a.click("form[action$='/unshare'] button")
        a.wait_for_selector("form[action$='/share']")
        shoot_page(a, OUT / "p-unshared.png", {"h1": "h1", "share": "form[action$='/share']", "pre": "pre"})
        a.goto(BASE + "/notes/3")
        a.click("form[action$='/delete'] button")
        a.wait_for_url(BASE + "/")
        shoot_page(a, OUT / "p-deleted.png", {"flash": ".flash", "h1": "h1", "ul": "ul"})
        a.goto(BASE + "/auth/token")
        shoot_page(a, OUT / "p-token.png", {"h1": "h1", "token": "#token", "code": "code"})
        token = a.locator("#token").inner_text().strip()
        a.click("nav form button")
        a.wait_for_url("**/auth/login")
        shoot_page(a, OUT / "p-logout.png", {"h1": "h1", "nav": "nav", "form": "body > form"})

        cs = br.new_context(viewport={"width": VW, "height": 700}, device_scale_factor=2)
        s = cs.new_page()
        s.goto(share_url)
        shoot_page(s, OUT / "p-share-page.png", {"h1": "h1", "small": "small", "pre": "pre", "nav": "nav"})
        cs.close()

        bot = Term("bot", 72, 40, dict(ENV, TOKEN=token))
        H = f'-H "Authorization: Bearer $TOKEN"'
        bot.run(f"curl -s -o r.json -w '%{{http_code}}\\n' {H} {BASE}/api/notes; jq -C -c '.[]|{{id,title,shared}}' r.json")
        shoot_term(br, bot.text(ansi=True), OUT / "t-get.png")
        bot.run(f"jq -C '.[0]' r.json")
        txt = bot.text(ansi=True)
        shoot_term(br, txt, OUT / "t-get-one.png")
        bot.clear()
        bot.run(f"curl -s -o r.json -w '%{{http_code}}\\n' {H} -H 'Content-Type: application/json' -d '{{\"title\":\"from a script\"}}' {BASE}/api/notes; jq -C -c '{{id,title,shared}}' r.json")
        shoot_term(br, bot.text(ansi=True), OUT / "t-post.png")
        bot.clear()
        bot.run(f"curl -s -o r.json -w '%{{http_code}}\\n' {H} {BASE}/api/notes; jq -C '.[]|select(.id==1)' r.json")
        shoot_term(br, bot.text(ansi=True), OUT / "t-get-full.png")
        bot.clear()
        bot.run(f"curl -s -o r.json -w '%{{http_code}}\\n' {H} -H 'Content-Type: application/json' -d '{{\"title\":\"from a script\"}}' {BASE}/api/notes; jq -C . r.json")
        shoot_term(br, bot.text(ansi=True), OUT / "t-post-full.png")
        bot.clear()
        bot.run(f"curl -s -o /dev/null -w '%{{http_code}}\\n' -X DELETE {H} {BASE}/api/notes/5")
        shoot_term(br, bot.text(ansi=True), OUT / "t-delete5.png")
        bot.clear()
        bot.run(f"curl -s -o /dev/null -w '%{{http_code}}\\n' -X DELETE {H} {BASE}/api/notes/4")
        shoot_term(br, bot.text(ansi=True), OUT / "t-delete.png")
        bot.clear()
        PY = ("python3 -c \"from app import create_app; import models; from rich.pretty import pprint; "
              "app = create_app(); app.app_context().push(); "
              "pprint(models.get_note(1), expand_all=True, max_string=14, indent_guides=False); "
              "pprint(models.get_user(1), expand_all=True, max_string=14, indent_guides=False)\"")
        bot.run(PY)
        shoot_term(br, bot.text(ansi=True), OUT / "t-models.png")
        bot.clear()
        bot.run(f"curl -s -o /dev/null -d username=alice -d password=not-my-password {BASE}/auth/login")
        bot.clear()
        tm("send-keys", "-t", "bot", "-l", "sqlite3 instance/notes.sqlite")
        tm("send-keys", "-t", "bot", "Enter")
        time.sleep(0.8)
        for line in (".mode box", "select * from login_attempts"):
            tm("send-keys", "-t", "bot", "-l", line)
            if line.startswith("select"):
                tm("send-keys", "-t", "bot", "-H", "3b")  # ';' (a trailing ';' is tmux's command separator)
            tm("send-keys", "-t", "bot", "Enter")
            time.sleep(0.6)
        shoot_term(br, bot.text(ansi=True), OUT / "t-attempts.png")
        tm("send-keys", "-t", "bot", "-l", ".quit")
        tm("send-keys", "-t", "bot", "Enter")
        time.sleep(0.5)
        bot.clear()
        bot.run("sqlite3 instance/notes.sqlite .tables")
        shoot_term(br, bot.text(ansi=True), OUT / "t-tables.png")
        bot.clear()
        bot.run("ls instance")
        shoot_term(br, bot.text(ansi=True), OUT / "t-ls.png")
        bot.clear()
        bot.run("sed -n 26,27p auth.py")
        shoot_term(br, bot.text(ansi=True), OUT / "t-const.png")
        bot.clear()
        bot.run("sed -n 26,27p auth.py | pygmentize -l python -f terminal256 -O style=monokai")
        shoot_term(br, bot.text(ansi=True), OUT / "t-const-c.png")
        bot.clear()
        bot.run("sed -n 3,5p auth.py | pygmentize -l python -f terminal256 -O style=monokai")
        shoot_term(br, bot.text(ansi=True), OUT / "t-imports.png")
        bot.clear()
        bot.run("sed -n 28,32p db.py | pygmentize -l sql -f terminal256 -O style=monokai")
        shoot_term(br, bot.text(ansi=True), OUT / "t-schema.png")
        rm = OUT / "r.json"
        (APP / "r.json").unlink(missing_ok=True)
        tm("send-keys", "-t", "srv", "C-c")
        time.sleep(0.8)
        br.close()
finally:
    tm("kill-server", check=False)
print("done")
