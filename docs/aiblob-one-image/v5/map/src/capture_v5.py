"""Round-5 captures of the Flask notes app, on a disposable copy, port 58517.

usage: uv run --with playwright python capture_v5.py ROOT OUT
ROOT holds demo/app (a copy of aiblob/demo/app) and .venv/ (flask, pytest, rich, pygments).

Same method as round 4 (capture_v4.py): pages in headless system Chrome (viewport 380 CSS px, scale 2, plus CSS boxes of
named regions); terminals are real bash in a private tmux server (socket `aiv5`), read with `capture-pane -e`. New in
round 5: the code path (source of create_app, the cookie reader, login_required, the ownership gate, token_required,
close_db, the error handler, SCHEMA and the query helpers), the login redirect and cookie headers, a 403 as HTML page
and as JSON, the server's request log. Only this script's own tmux sessions are ever killed.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from termphoto import shoot_term

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
APP = ROOT / "demo" / "app"
PORT = 58517
BASE = f"http://127.0.0.1:{PORT}"
HOME = ROOT / "home"
HOME.mkdir(exist_ok=True)
ENV = {"PATH": f"{ROOT}/.venv/bin:/usr/bin:/bin", "HOME": str(HOME), "LANG": "C.UTF-8", "COLORTERM": "truecolor"}
SOCK = "aiv5"
VW = 380
SESSIONS = []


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
        SESSIONS.append(name)
        tm("set", "-t", name, "status", "off")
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

    def shot(self, cmd, png, timeout=120):
        self.clear()
        self.run(cmd, timeout)
        txt = self.text(ansi=True)
        shoot_term(br, txt, OUT / png)
        return txt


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


def py(src, a, b, lexer="python"):
    return f"sed -n {a},{b}p {src} | pygmentize -l {lexer} -f terminal256 -O style=monokai"


try:
    with sync_playwright() as p:
        br = p.chromium.launch(channel="chrome", headless=True)
        sh = Term("v5sh", 110, 44, ENV)
        # ---- install, tests, start
        sh.shot("cat requirements.txt", "t-req.png")
        sh.shot("ls tests templates templates/notes", "t-ls-tests.png")
        sh.shot("python3 -m pytest -q", "t-pytest.png", 300)
        srv = Term("v5srv", 110, 40, ENV)
        tm("send-keys", "-t", "v5srv", "-l", f"flask --app app run --port {PORT}")
        tm("send-keys", "-t", "v5srv", "Enter")
        for _ in range(100):
            if "CTRL+C" in srv.text():
                break
            time.sleep(0.2)
        shoot_term(br, srv.text(ansi=True), OUT / "t-run.png")
        sh.shot("ls instance", "t-ls.png")

        # ---- the browser: sign up, write, share (as round 4)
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

        # ---- a second person: bob opens alice's note in his browser (403 page) and writes a note of his own
        cb = br.new_context(viewport={"width": VW, "height": 700}, device_scale_factor=2)
        b = cb.new_page()
        b.goto(BASE + "/auth/register")
        b.fill("input[name=username]", "bob")
        b.fill("input[name=password]", "battery-staple-7")
        b.click("body > form button")
        b.wait_for_url(BASE + "/")
        b.goto(BASE + "/notes/new")
        b.fill("input[name=title]", "Bob's list")
        b.click("body > form button")
        b.wait_for_url("**/notes/*")
        bob_note = b.url.rstrip("/").split("/")[-1]
        b.goto(BASE + "/notes/1")
        shoot_page(b, OUT / "p-403.png", {"h1": "h1", "p": "body > p", "nav": "nav"})
        cb.close()

        a.click("nav form button")
        a.wait_for_url("**/auth/login")
        shoot_page(a, OUT / "p-logout.png", {"h1": "h1", "nav": "nav", "form": "body > form"})

        cs = br.new_context(viewport={"width": VW, "height": 700}, device_scale_factor=2)
        s = cs.new_page()
        s.goto(share_url)
        shoot_page(s, OUT / "p-share-page.png", {"h1": "h1", "small": "small", "pre": "pre", "nav": "nav"})
        cs.close()

        # ---- the same requests from a terminal: the redirect, the cookie
        sh.shot(f"curl -si {BASE}/notes/1 | grep -iE '^(HTTP|Location)'", "t-redirect.png")
        sh.shot(f"curl -si -d username=carol -d password=correct-horse-9 {BASE}/auth/register | grep -iE '^(HTTP|Location|Set-Cookie)'",
                "t-cookie.png")

        # ---- the script with the API token (as round 4) + errors as JSON
        bot = Term("v5bot", 72, 40, dict(ENV, TOKEN=token))
        H = '-H "Authorization: Bearer $TOKEN"'
        bot.shot(f"curl -s -o r.json -w '%{{http_code}}\\n' {H} {BASE}/api/notes; jq -C '.[]|select(.id==1)' r.json", "t-get-full.png")
        bot.shot(f"curl -s -o r.json -w '%{{http_code}}\\n' {H} -H 'Content-Type: application/json' -d '{{\"title\":\"from a script\"}}' {BASE}/api/notes; jq -C . r.json",
                 "t-post-full.png")
        bot.shot(f"curl -s -o /dev/null -w '%{{http_code}}\\n' -X DELETE {H} {BASE}/api/notes/5", "t-delete5.png")
        bot.shot(f"curl -s -o r.json -w '%{{http_code}}\\n' -X DELETE {H} {BASE}/api/notes/{bob_note}; jq -C . r.json", "t-403json.png")
        bot.shot(f"curl -s -o r.json -w '%{{http_code}}\\n' {BASE}/api/notes; jq -C . r.json", "t-401json.png")
        PY = ("python3 -c \"from app import create_app; import models; from rich.pretty import pprint; "
              "app = create_app(); app.app_context().push(); "
              "pprint(models.get_note(1), expand_all=True, max_string=14, indent_guides=False); "
              "pprint(models.get_user(1), expand_all=True, max_string=14, indent_guides=False)\"")
        bot.shot(PY, "t-models.png")
        bot.run(f"curl -s -o /dev/null -d username=alice -d password=not-my-password {BASE}/auth/login")
        bot.clear()
        tm("send-keys", "-t", "v5bot", "-l", "sqlite3 instance/notes.sqlite")
        tm("send-keys", "-t", "v5bot", "Enter")
        time.sleep(0.8)
        for line in (".mode box", "select * from login_attempts"):
            tm("send-keys", "-t", "v5bot", "-l", line)
            if line.startswith("select"):
                tm("send-keys", "-t", "v5bot", "-H", "3b")  # ';' (a trailing ';' is tmux's command separator)
            tm("send-keys", "-t", "v5bot", "Enter")
            time.sleep(0.6)
        shoot_term(br, bot.text(ansi=True), OUT / "t-attempts.png")
        tm("send-keys", "-t", "v5bot", "-l", ".quit")
        tm("send-keys", "-t", "v5bot", "Enter")
        time.sleep(0.5)

        # ---- the code path, as source
        for name, (src, a0, a1) in {
            "create_app": ("app.py", 14, 33), "load_user": ("auth.py", 82, 86), "login_required": ("auth.py", 88, 96),
            "gate": ("notes.py", 10, 16), "routes": ("notes.py", 30, 52), "token_required": ("api.py", 22, 31),
            "close_db": ("db.py", 46, 57), "init_app": ("db.py", 84, 87), "helpers": ("db.py", 64, 81),
            "errors": ("errors.py", 8, 36), "models": ("models.py", 1, 60), "const": ("auth.py", 26, 27),
            "imports": ("auth.py", 3, 5), "register": ("auth.py", 107, 127),
        }.items():
            sh.shot(py(src, a0, a1), f"s-{name}.png")
        sh.shot(py("db.py", 6, 36, "sql"), "s-schema.png")

        # ---- the server's own request log (taken last, so it holds every request above)
        rows = int(tm("display", "-p", "-t", "v5srv", "#{pane_height}").strip() or 40)
        tm("resize-window", "-t", "v5srv", "-y", 200, check=False)
        log = tm("capture-pane", "-p", "-e", "-S", "-400", "-t", "v5srv").rstrip("\n")
        shoot_term(br, log, OUT / "t-srvlog.png")
        (APP / "r.json").unlink(missing_ok=True)
        tm("send-keys", "-t", "v5srv", "C-c")
        time.sleep(0.8)
        br.close()
finally:
    for name in SESSIONS:
        tm("kill-session", "-t", name, check=False)
print("done")
