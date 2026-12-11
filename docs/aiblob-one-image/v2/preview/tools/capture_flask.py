"""Capture the Flask notes app in real use, in a disposable copy.

usage: uv run --with playwright python capture_flask.py SCRATCH_FLASK_DIR OUT_DIR
SCRATCH_FLASK_DIR holds app/ (a copy of aiblob/demo/app) and .venv/ (flask, pytest).
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

import capkit
from capkit import Term, shoot_page, shoot_term

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
APP = ROOT / "demo" / "app"
PORT = 58417
BASE = f"http://127.0.0.1:{PORT}"
HOME = ROOT / "home"
HOME.mkdir(exist_ok=True)
ENV = {"PATH": f"{ROOT}/.venv/bin:/usr/bin:/bin", "HOME": str(HOME), "PIP_DISABLE_PIP_VERSION_CHECK": "1",
       "LANG": "C.UTF-8"}
VW = 300  # page viewport width, CSS px
PW_ALICE = "correct-horse-9"
PW_BOB = "bob-password-1"

capkit.kill_server()
srv = None
try:
    with sync_playwright() as p:
        br = p.chromium.launch(channel="chrome", headless=True)

        # ---- 1. start: install, tests, run (real shell) ----
        srv = Term("srv", 41, 18, APP, ENV)
        srv.run("pip install -q flask pytest", 180)
        srv.run("python3 -m pytest -q", 240)
        srv.type(f"flask --app app run --port {PORT}")
        t = srv.wait(lambda t: "CTRL+C" in t, 30)
        shoot_term(br, t, 41, OUT / "t-start.png")

        def ctx():
            c = br.new_context(viewport={"width": VW, "height": 700}, device_scale_factor=2)
            return c, c.new_page()

        # ---- 2. alice: sign up, write, list, share ----
        ca, a = ctx()
        a.goto(BASE + "/")  # redirected to the login page
        shoot_page(a, OUT / "p-login-first.png", {"form": "form[method=post]:not(nav form)", "nav": "nav"})
        a.goto(BASE + "/auth/register")
        a.fill("input[name=username]", "alice")
        a.fill("input[name=password]", PW_ALICE)
        shoot_page(a, OUT / "p-register.png", {"form": "body > form", "nav": "nav", "user": "input[name=username]",
                                               "pass": "input[name=password]", "button": "body > form button"})
        a.click("body > form button")
        a.wait_for_url(BASE + "/")
        for title, body in (("Groceries", "milk, eggs, coffee"), ("Trip ideas", "Lisbon in May")):
            a.goto(BASE + "/notes/new")
            a.fill("input[name=title]", title)
            a.fill("textarea[name=body]", body)
            if title == "Trip ideas":
                shoot_page(a, OUT / "p-new.png", {"form": "body > form"})
            a.click("body > form button")
            a.wait_for_url("**/notes/*")
        a.goto(BASE + "/")
        shoot_page(a, OUT / "p-list.png", {"nav": "nav", "list": "ul", "h1": "h1", "new": "nav a:nth-child(2)",
                                           "token": "nav a:nth-child(3)", "logout": "nav form"})
        a.goto(BASE + "/notes/1")
        shoot_page(a, OUT / "p-note-unshared.png", {"share": "form[action$='/share']"})
        a.click("form[action$='/share'] button")
        a.wait_for_selector("#share-link")
        share_url = a.get_attribute("#share-link", "href")
        share_tok = share_url.rsplit("/", 1)[1]
        shoot_page(a, OUT / "p-note.png", width=VW, regions={"nav": "nav", "h1": "h1", "body": "pre", "delete": "form[action$='/delete']",
                                           "link": "#share-link", "unshare": "form[action$='/unshare']"})
        a.goto(BASE + "/auth/token")
        shoot_page(a, OUT / "p-token.png", width=VW, regions={"token": "#token", "hint": "code"})
        token = a.locator("#token").inner_text().strip()

        # ---- 3. a stranger opens the share link (no cookie) ----
        cs, s = ctx()
        s.goto(share_url)
        shoot_page(s, OUT / "p-share.png", {"nav": "nav", "h1": "h1", "by": "small", "body": "pre"})
        cs.close()

        # ---- 4. refused sign-ups ----
        cx, x = ctx()
        x.goto(BASE + "/auth/register")
        x.fill("input[name=username]", "alice")
        x.fill("input[name=password]", "another-password")
        x.click("body > form button")
        shoot_page(x, OUT / "e-taken.png", {"flash": ".flash"})
        x.goto(BASE + "/auth/register")
        x.fill("input[name=username]", "bob")
        x.fill("input[name=password]", "short")
        # the browser's own minlength check would stop the form; drop it so the server's answer is seen
        x.evaluate("document.querySelector('input[name=password]').removeAttribute('minlength')")
        x.click("body > form button")
        shoot_page(x, OUT / "e-short.png", {"flash": ".flash"})
        cx.close()

        # ---- 5. bob signs up and opens alice's note ----
        cb, b = ctx()
        b.goto(BASE + "/auth/register")
        b.fill("input[name=username]", "bob")
        b.fill("input[name=password]", PW_BOB)
        b.click("body > form button")
        b.wait_for_url(BASE + "/")
        b.goto(BASE + "/notes/1")
        shoot_page(b, OUT / "e-403.png", {"h1": "h1", "nav": "nav"})
        b.goto(BASE + "/notes/99")
        shoot_page(b, OUT / "e-404.png", {"h1": "h1"})
        # bob's login cookie does not open the API
        b.goto(BASE + "/api/notes")
        shoot_page(b, OUT / "e-cookie-api.png", {})

        # ---- 6. a script with alice's token ----
        env2 = dict(ENV, TOKEN=token, S=share_tok)
        bot = Term("bot", 45, 30, APP, env2)
        bot.run(f"curl -H \"Authorization: Bearer $TOKEN\" 127.0.0.1:{PORT}/api/notes | jq -c '.[]|{{id,title,shared}}'")
        bot.run("clear")
        bot.run(f"curl -s -H \"Authorization: Bearer $TOKEN\" 127.0.0.1:{PORT}/api/notes | jq -c '.[]|{{id,title,shared}}'")
        bot.run(f"curl -s -H \"Authorization: Bearer $TOKEN\" -H 'Content-Type: application/json' -d '{{\"title\":\"from a script\"}}' 127.0.0.1:{PORT}/api/notes | jq -c '{{id,title}}'")
        bot.run(f"curl -X DELETE -H \"Authorization: Bearer $TOKEN\" -w '%{{http_code}}\\n' 127.0.0.1:{PORT}/api/notes/3")
        shoot_term(br, bot.text(), 45, OUT / "t-api.png")
        bot.run("clear")
        bot.run(f"curl -s 127.0.0.1:{PORT}/api/notes")
        shoot_term(br, bot.text(), 45, OUT / "t-api-401.png")

        # ---- 7. five wrong passwords for bob's username, then the right one ----
        cl, l = ctx()
        for i in range(5):
            l.goto(BASE + "/auth/login")
            l.fill("input[name=username]", "bob")
            l.fill("input[name=password]", f"wrong-guess-{i + 1}")
            l.click("body > form button")
        shoot_page(l, OUT / "e-login-wrong.png", {"flash": ".flash", "form": "body > form"})
        l.goto(BASE + "/auth/login")
        l.fill("input[name=username]", "bob")
        l.fill("input[name=password]", PW_BOB)  # the correct password
        l.click("body > form button")
        shoot_page(l, OUT / "e-429.png", {"h1": "h1"})
        cl.close()
        # bob's already-open browser still works
        b.goto(BASE + "/")
        shoot_page(b, OUT / "p-bob-after-lock.png", {})

        # ---- 7b. the same from a shell: five wrong passwords, then the right one ----
        cc, c = ctx()
        c.goto(BASE + "/auth/register")
        c.fill("input[name=username]", "carol")
        c.fill("input[name=password]", "carol-password-1")
        c.click("body > form button")
        c.wait_for_url(BASE + "/")
        cc.close()
        lk = Term("lk", 45, 12, APP, dict(ENV, PW="carol-password-1"))
        lk.run(f"for p in a b c d e $PW; do curl -so /dev/null -w '%{{http_code}} ' -d username=carol -d password=$p 127.0.0.1:{PORT}/auth/login; done; echo")
        shoot_term(br, lk.text(), 45, OUT / "t-lockout.png")
        lk.kill()

        # ---- 8. started from the wrong folder ----
        wf = Term("wf", 38, 14, APP.parent, ENV)
        wf.run("flask --app app run")
        shoot_term(br, wf.text(), 38, OUT / "t-wrong-folder.png")
        wf.kill()

        # ---- 9. restart without SECRET_KEY: the same browser is sent back to the login page ----
        srv.key("C-c")
        time.sleep(1.0)
        GREP = f"flask --app app run --port {PORT} 2>&1 | grep -o 'GET /.*'"
        rst = Term("rst", 38, 14, APP, ENV)
        rst.type(GREP)
        time.sleep(2.5)
        cr, r = ctx()
        r.goto(BASE + "/auth/login")
        r.fill("input[name=username]", "alice")
        r.fill("input[name=password]", PW_ALICE)
        r.click("body > form button")
        r.wait_for_url(BASE + "/")
        shoot_page(r, OUT / "p-before-restart.png", {})
        time.sleep(0.5)
        rst.key("C-c")
        time.sleep(1.0)
        rst.type(GREP)
        time.sleep(2.5)
        r.goto(BASE + "/")          # same browser, same cookie
        time.sleep(0.5)
        shoot_page(r, OUT / "e-after-restart.png", {"form": "body > form"})
        shoot_term(br, rst.text(), 38, OUT / "t-restart.png")
        cr.close()

        # ---- 10. add a column by hand: the same share link, before and after ----
        bot.run("clear")
        bot.run(f"curl -sI 127.0.0.1:{PORT}/share/$S | head -1")
        bot.run("sqlite3 instance/notes.sqlite 'ALTER TABLE notes ADD COLUMN pinned'")
        bot.run(f"curl -sI 127.0.0.1:{PORT}/share/$S | head -1")
        bot.run(f"curl -sI -H \"Authorization: Bearer $TOKEN\" 127.0.0.1:{PORT}/api/notes | head -1")
        shoot_term(br, bot.text(), 45, OUT / "t-column.png")
        b.goto(BASE + "/")
        shoot_page(b, OUT / "e-500-list.png", {"h1": "h1"})
        cs, s = ctx()
        s.goto(share_url)
        shoot_page(s, OUT / "e-500.png", {"h1": "h1", "nav": "nav"})
        s.goto(BASE + "/auth/login")
        shoot_page(s, OUT / "p-login-still.png", {})
        cs.close()

        # ---- 11. delete the database file while running ----
        bot.run("clear")
        bot.run("rm instance/notes.sqlite")
        bot.run(f"curl -sI 127.0.0.1:{PORT}/share/$S | head -1")
        bot.run(f"curl -sI 127.0.0.1:{PORT}/auth/login | head -1")
        shoot_term(br, bot.text(), 45, OUT / "t-rm-db.png")

        rst.key("C-c")
        time.sleep(0.5)
        (OUT / "flask-session.txt").write_text(f"share_token_len={len(share_tok)} api_token_len={len(token)}\n")
        br.close()
finally:
    capkit.kill_server()
print("done")
