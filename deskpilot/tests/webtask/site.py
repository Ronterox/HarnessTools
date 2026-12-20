#!/usr/bin/env python3
"""Offline two-service demo site for the deskpilot web-task benchmark. Stdlib only, no real accounts.

Services (both on one 127.0.0.1 port, told apart by Host so cookies stay separate):
  Northwind Portal   http://northwind.localhost:PORT/    landing, login, dashboard, subscriptions, linked accounts
  Ledgerline Trading http://ledgerline.localhost:PORT/   landing, login, dashboard, settings (General/Hotkeys/API)

Every meaningful action is appended to --log as one JSON line {"t": epoch, "ts": iso, "svc": ..., "ev": ...}.
The task checkers (checks.py) read only that log.

  python3 site.py --log site.jsonl [--port 0] [--scenario a] [--popup random|always|never] [--seed N]
Prints one JSON line on stdout when listening: {"port", "northwind", "ledgerline", "start"}.
Importable: start(log_path, ...) -> (Site, ThreadingHTTPServer) for tests.
"""
import argparse
import json
import random
import secrets
import sys
import threading
import time
from html import escape
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

NW, LL = "northwind", "ledgerline"
BRAND = {NW: "Northwind Portal", LL: "Ledgerline Trading"}

ACCOUNTS = {
    NW: [
        dict(id="personal", label="Personal", email="maya.lindqvist@example.test", pw="kettle-Harbor-41",
             name="Maya Lindqvist", workspace="Lindqvist Home", plan="Harbor Basic", price="$6.00 / month",
             renews="January 9, 2027", invoices=["Dec 9, 2026", "Nov 9, 2026", "Oct 9, 2026"]),
        dict(id="work", label="Studio work", email="maya@halden-studio.example.test", pw="Quill-ember-77",
             name="Maya Lindqvist", workspace="Halden Studio", plan="Harbor Plus", price="$18.50 / month",
             renews="January 14, 2027", invoices=["Dec 14, 2026", "Nov 14, 2026", "Oct 14, 2026"]),
        dict(id="shared", label="Household", email="household@lindqvist.example.test", pw="Pebble-onyx-23",
             name="Lindqvist Household", workspace="Household Budget", plan="Harbor Family",
             price="$24.00 / month", renews="January 2, 2027", invoices=["Dec 2, 2026", "Nov 2, 2026", "Oct 2, 2026"]),
    ],
    LL: [
        dict(id="main", label="Main trading", email="maya.l@ledgerline-demo.example.test", pw="Sable-quartz-58",
             name="Maya L.", account="LT-40417"),
        dict(id="paper", label="Paper account", email="maya.paper@ledgerline-demo.example.test", pw="Moss-tundra-19",
             name="Maya L. (paper)", account="LT-90233"),
        dict(id="fund", label="Fund desk", email="desk@ledgerline-demo.example.test", pw="Birch-lantern-66",
             name="Fund Desk", account="LT-71850"),
    ],
}

# Start states for the tasks: where Firefox opens, who is logged in on Northwind, whether the two are linked.
SCENARIOS = {
    "a": dict(path="/", login=None, linked=True),
    "b": dict(path="/dashboard", login="work", linked=True),
    "c": dict(path="/dashboard", login="work", linked=True),
    "d": dict(path="/dashboard", login="work", linked=False),
}

TICKERS = [("HBRX", "Harborex Industries", "41.20", "+0.8%"), ("QLSN", "Quillson Energy", "12.07", "-1.3%"),
           ("MRDN", "Meridian Freight", "88.55", "+2.1%"), ("PBLR", "Pebblerock Foods", "23.90", "+0.2%"),
           ("ASHV", "Ashvale Biotech", "6.41", "-4.6%")]

CSS = """
*{box-sizing:border-box}body{margin:0;font:16px/1.45 'DejaVu Sans',Arial,sans-serif;background:var(--bg);color:#1c2430}
:root{--bg:#f3f6f9;--brand:#12355b;--accent:#1d9a8a}
body.ledgerline{--bg:#f5f4f1;--brand:#23262b;--accent:#e09500}
header.top{background:var(--brand);color:#fff;display:flex;align-items:center;gap:28px;padding:0 28px;height:60px}
.logo{font-weight:700;font-size:20px;letter-spacing:.3px;display:flex;align-items:center;gap:10px;color:#fff;text-decoration:none}
.logo i{display:inline-block;width:22px;height:22px;border-radius:50%;border:4px solid var(--accent);border-right-color:transparent}
header.top nav{display:flex;gap:6px;flex:1}header.top nav a{color:#dfe8f1;text-decoration:none;padding:8px 14px;border-radius:6px}
header.top nav a.on,header.top nav a:hover{background:rgba(255,255,255,.14);color:#fff}
.profile{position:relative;display:flex;align-items:center;gap:2px}
.avatar{width:34px;height:34px;border-radius:50%;background:var(--accent);color:#fff;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:14px}
.chev{background:none;border:0;color:#fff;cursor:pointer;width:26px;height:34px;padding:0}
.menu{position:absolute;right:0;top:44px;background:#fff;color:#1c2430;min-width:220px;border-radius:8px;box-shadow:0 8px 28px rgba(0,0,0,.25);padding:8px 0;z-index:50}
.menu .who{padding:8px 16px;font-size:13px;color:#667;border-bottom:1px solid #e5e9ee}
.menu a{display:block;padding:10px 16px;color:#1c2430;text-decoration:none}.menu a:hover{background:#eef3f7}
main{max-width:980px;margin:30px auto;padding:0 20px}h1{margin:0 0 6px;font-size:28px}h2{font-size:19px;margin:0 0 10px}
.sub{color:#5b6775;margin:0 0 22px}.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}
.card{background:#fff;border-radius:10px;padding:20px;box-shadow:0 1px 3px rgba(20,30,50,.12);margin-bottom:16px}
.big{font-size:30px;font-weight:700;margin:4px 0}.badge{display:inline-block;background:#d9f3e6;color:#17663f;border-radius:20px;padding:2px 12px;font-size:13px;font-weight:700}
.btn{display:inline-block;background:var(--accent);color:#fff;border:0;border-radius:7px;padding:10px 20px;font-size:15px;cursor:pointer;text-decoration:none;font-family:inherit}
.btn.alt{background:#e3e8ee;color:#1c2430}.btn.danger{background:#c0392b}
table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:9px 6px;border-bottom:1px solid #e5e9ee}
.landing{max-width:760px;margin:70px auto;text-align:center}.landing h1{font-size:40px}.landing p{font-size:18px;color:#46525f}
.landing .btn{font-size:18px;padding:14px 30px;margin-top:18px}
.login-box{max-width:420px;margin:50px auto;background:#fff;border-radius:12px;padding:30px;box-shadow:0 2px 8px rgba(20,30,50,.15)}
.login-box label{display:block;font-weight:700;margin:14px 0 5px;font-size:14px}
.inp{position:relative}.inp input{width:100%;padding:11px 40px 11px 12px;border:1px solid #b9c3cd;border-radius:7px;font-size:16px;font-family:inherit}
.pm-key{position:absolute;right:8px;top:50%;transform:translateY(-50%);width:24px;height:24px;border:0;background:#e6edf3;border-radius:5px;cursor:pointer;padding:3px}
.row{margin:14px 0;font-size:14px}.err{background:#fde8e6;color:#8a1f14;border-radius:7px;padding:10px 12px;margin-top:12px}
.ok{background:#e0f5ea;color:#17663f;border-radius:7px;padding:10px 12px;margin-bottom:14px}
#pm-overlay{position:absolute;z-index:9000;width:340px;background:#fff;border:1px solid #98a4b0;border-radius:9px;box-shadow:0 10px 30px rgba(0,0,0,.3);font-size:14px}
#pm-overlay .hd{padding:8px 12px;background:#2b3440;color:#fff;border-radius:9px 9px 0 0;font-size:12px;letter-spacing:.5px}
#pm-overlay .it{padding:9px 12px;cursor:pointer;border-bottom:1px solid #edf0f3}#pm-overlay .it:hover{background:#e8f1fb}
#pm-overlay .it b{display:block}#pm-overlay .it span{color:#667}
.promo{position:absolute;z-index:8000;width:300px;height:150px;background:#fff7d6;border:2px solid #e0a800;border-radius:10px;padding:14px;box-shadow:0 8px 24px rgba(0,0,0,.35);font-size:14px}
.promo .x{position:absolute;right:6px;top:4px;border:0;background:none;font-size:20px;cursor:pointer}
.promo a{color:#5b4400}
.tabs{display:flex;gap:4px;border-bottom:2px solid #d5dce3;margin-bottom:20px}.tabs a{padding:10px 22px;text-decoration:none;color:#46525f;border-radius:8px 8px 0 0}
.tabs a.on{background:#fff;color:#1c2430;font-weight:700;box-shadow:0 -1px 3px rgba(0,0,0,.12)}
.modal-bg{position:fixed;inset:0;background:rgba(10,20,30,.55);display:flex;align-items:center;justify-content:center;z-index:100}
.modal{background:#fff;border-radius:12px;padding:26px;width:430px}.modal .acts{display:flex;gap:10px;justify-content:flex-end;margin-top:20px}
.muted{color:#667}.kbd{font-family:monospace;background:#e8edf2;padding:2px 8px;border-radius:4px}
.empty{padding:22px;text-align:center;color:#556;background:#f1f4f7;border-radius:8px;margin-bottom:14px}
"""

KEY_SVG = ('<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="#2b3440" stroke-width="2.2" '
           'stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="15" r="4.5"/><path d="M11.5 12 21 2.5M17 6.5l3 3M14 9.5l2 2"/></svg>')
CHEV_SVG = '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="#fff" stroke-width="2"><path d="M3 6l5 5 5-5"/></svg>'

TAB_JS = """<script>(function(){var k='wt_tab',id=sessionStorage.getItem(k);if(!id){id=Math.random().toString(36).slice(2,10);sessionStorage.setItem(k,id);}
window.WT_TAB=id;navigator.sendBeacon('/_t?id='+id+'&p='+encodeURIComponent(location.pathname));
window.wtEvent=function(ev,extra){navigator.sendBeacon('/_e?ev='+ev+'&tab='+id+(extra?'&'+extra:''));};})();</script>"""


class Site:
    def __init__(self, log_path, popup="random", popup_rate=0.6, seed=None):
        self.log_path, self.popup, self.popup_rate = log_path, popup, popup_rate
        self.rng = random.Random(seed)
        self.lock = threading.Lock()
        self.port = 0
        self.sessions = {NW: {}, LL: {}}  # token -> account id
        self.linked = True                # Northwind <-> Ledgerline
        self.keys = []                    # Ledgerline API keys
        self.pending_link = None          # token handed to Northwind's confirm page

    def log(self, svc, ev, **kw):
        now = time.time()
        rec = {"t": round(now, 3), "ts": time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now % 1 * 1000):03d}",
               "svc": svc, "ev": ev, **kw}
        with self.lock, open(self.log_path, "a") as f:
            f.write(json.dumps(rec) + "\n")

    def base(self, svc):
        return f"http://{svc}.localhost:{self.port}"

    def account(self, svc, aid):
        return next(a for a in ACCOUNTS[svc] if a["id"] == aid)


def _shell(svc, title, body, user=None, active="", extra_head=""):
    nav = {NW: [("/dashboard", "Overview"), ("/subscriptions", "Subscriptions"), ("/linked", "Linked Accounts")],
           LL: [("/dashboard", "Markets"), ("/orders", "Orders"), ("/settings/general", "Settings")]}[svc]
    links = "".join(f'<a href="{h}"{" class=on" if h == active else ""}>{t}</a>' for h, t in nav)
    prof = ""
    if user:
        ini = "".join(w[0] for w in user["name"].split()[:2]).upper()
        prof = (f'<div class="profile"><span class="avatar" title="{escape(user["name"])}">{ini}</span>'
                f'<button class="chev" id="profile-chevron" aria-label="Account menu" aria-haspopup="menu" aria-expanded="false">{CHEV_SVG}</button>'
                f'<div class="menu" id="profile-menu" role="menu" hidden><div class="who">{escape(user["name"])}<br>{escape(user["email"])}</div>'
                f'<a href="/logout" role="menuitem">Logout</a></div></div>'
                '<script>var c=document.getElementById("profile-chevron"),m=document.getElementById("profile-menu");'
                'c.onclick=function(e){e.stopPropagation();m.hidden=!m.hidden;c.setAttribute("aria-expanded",String(!m.hidden));};'
                'document.addEventListener("click",function(){m.hidden=true;});</script>')
    nav_html = f"<nav>{links}</nav>" if user else "<nav></nav>"
    return (f'<!doctype html><html><head><meta charset="utf-8"><title>{escape(title)} - {BRAND[svc]}</title>'
            f"<style>{CSS}</style>{extra_head}</head><body class=\"{svc}\">"
            f'<header class="top"><a class="logo" href="/"><i></i>{BRAND[svc]}</a>{nav_html}{prof}</header>'
            f"{body}{TAB_JS}</body></html>")


class Handler(BaseHTTPRequestHandler):
    site: Site
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    # ---- plumbing
    @property
    def svc(self):
        return LL if self.headers.get("Host", "").lower().startswith("ledgerline") else NW

    def cookie_user(self):
        c = SimpleCookie(self.headers.get("Cookie", ""))
        m = c.get("sess")
        aid = self.site.sessions[self.svc].get(m.value) if m else None
        return self.site.account(self.svc, aid) if aid else None

    def send(self, code, body="", ctype="text/html; charset=utf-8", headers=()):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, loc, headers=()):
        self.send(302, "", headers=[("Location", loc), *headers])

    def form(self):
        n = int(self.headers.get("Content-Length") or 0)
        return {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def route(self, method):
        u = urlparse(self.path)
        self.q = {k: v[0] for k, v in parse_qs(u.query).items()}
        path = u.path.rstrip("/") or "/"
        svc, site = self.svc, self.site
        try:
            if path == "/favicon.ico":
                return self.send(204)
            if path == "/_t" and method == "POST":
                site.log(svc, "tab", id=self.q.get("id"), path=self.q.get("p"))
                return self.send(204)
            if path == "/_e" and method == "POST":
                ev = self.q.pop("ev", "")
                if ev in ("autofill_open", "autofill_pick", "popup_shown", "popup_dismissed", "popup_click", "unlink_open",
                          "cancel_plan_click"):
                    site.log(svc, ev, **{k: v for k, v in self.q.items() if k in ("tab", "pick", "email")})
                return self.send(204)
            if path == "/_ready":
                site.log(svc, "ready")
                return self.send(200, "ok", "text/plain")
            if path.startswith("/_seed/"):
                return self.seed(path.split("/")[2])
            fn = getattr(self, f"{svc}_{method.lower()}", None)
            if not fn or not fn(path):
                self.send(404, _shell(svc, "Not found", '<main><h1>Page not found</h1><p><a href="/">Home</a></p></main>'))
        except (BrokenPipeError, ConnectionResetError):
            pass

    def view(self, user, path):
        self.site.log(self.svc, "page_view", path=path, user=user["id"] if user else None)

    def seed(self, name):
        sc, site = SCENARIOS[name], self.site
        site.linked, site.keys, site.pending_link = sc["linked"], [], None
        hdr = []
        if sc["login"]:
            tok = secrets.token_hex(12)
            site.sessions[NW][tok] = sc["login"]
            hdr = [("Set-Cookie", f"sess={tok}; Path=/; HttpOnly; SameSite=Lax")]
        site.log(NW, "seed", scenario=name, user=sc["login"], linked=sc["linked"])
        self.redirect(sc["path"], hdr)

    # ---- shared pieces
    def login_page(self, svc, err="", email="", nxt="/dashboard"):
        site = self.site
        popup = {"always": True, "never": False}.get(site.popup, None)
        if "popup" in self.q:
            popup = self.q["popup"] == "1"
        if popup is None:
            popup = site.rng.random() < site.popup_rate
        delay = site.rng.randint(500, 2200)
        saved = [dict(id=a["id"], label=a["label"], email=a["email"], pw=a["pw"]) for a in ACCOUNTS[svc]]
        offer = {NW: "Get 20% off Harbor Plus - join our newsletter!", LL: "Try Ledgerline Pro free for 14 days!"}[svc]
        body = f"""<main><div class="login-box"><h1>Log in</h1><p class="sub">to {BRAND[svc]}</p>
<form id="login-form" method="post" action="/login"><input type="hidden" name="next" value="{escape(nxt)}"><input type="hidden" name="af" id="af" value="">
<label for="email">Email</label><div class="inp"><input id="email" name="email" type="text" autocomplete="off" value="{escape(email)}">
<button type="button" class="pm-key" id="pm-key" aria-label="Open saved logins" title="Saved logins">{KEY_SVG}</button></div>
<label for="password">Password</label><div class="inp"><input id="password" name="password" type="password" autocomplete="off"></div>
<div class="row"><label style="display:inline;font-weight:400"><input type="checkbox" name="remember" id="remember" value="1"> Remember me</label></div>
<button class="btn" type="submit" id="login-btn" style="width:100%">Login</button>{f'<div class="err">{escape(err)}</div>' if err else ''}</form></div></main>
<script>(function(){{var saved={json.dumps(saved)},key=document.getElementById('pm-key'),ov=null;
function close(){{if(ov){{ov.remove();ov=null;}}}}
key.addEventListener('click',function(e){{e.stopPropagation();if(ov){{close();return;}}
 var r=document.getElementById('email').getBoundingClientRect();ov=document.createElement('div');ov.id='pm-overlay';
 ov.style.left=(r.left+window.scrollX)+'px';ov.style.top=(r.bottom+window.scrollY+4)+'px';
 ov.innerHTML='<div class="hd">KEYRING &middot; SAVED LOGINS</div>';
 saved.forEach(function(s){{var d=document.createElement('div');d.className='it';d.setAttribute('role','button');
  d.innerHTML='<b></b><span></span>';d.firstChild.textContent=s.label;d.lastChild.textContent=s.email;
  d.addEventListener('click',function(ev){{ev.stopPropagation();document.getElementById('email').value=s.email;document.getElementById('password').value=s.pw;
   document.getElementById('af').value=s.id;window.wtEvent('autofill_pick','pick='+s.id+'&email='+encodeURIComponent(s.email));close();}});ov.appendChild(d);}});
 document.body.appendChild(ov);window.wtEvent('autofill_open');}});
document.addEventListener('click',function(e){{if(ov&&!ov.contains(e.target))close();}});
document.addEventListener('keydown',function(e){{if(e.key==='Escape')close();}});
{'''setTimeout(function(){var b=document.getElementById('login-btn').getBoundingClientRect(),p=document.createElement('div');p.className='promo';p.id='promo';
 p.style.left=(b.left+window.scrollX-8)+'px';p.style.top=(b.top+window.scrollY-60)+'px';
 p.innerHTML='<button class="x" aria-label="Close offer">&times;</button><b>Special offer</b><p>'+%s+'</p><a href="#" id="promo-no">No thanks</a>';
 p.addEventListener('click',function(e){window.wtEvent('popup_click');});
 p.querySelector('.x').addEventListener('click',function(e){e.stopPropagation();p.remove();window.wtEvent('popup_dismissed');});
 p.querySelector('#promo-no').addEventListener('click',function(e){e.preventDefault();e.stopPropagation();p.remove();window.wtEvent('popup_dismissed');});
 document.body.appendChild(p);window.wtEvent('popup_shown');},%d);''' % (json.dumps(offer), delay) if popup else ''}
}})();</script>"""
        return _shell(svc, "Log in", body)

    def do_login(self, svc):
        f, site = self.form(), self.site
        email, pw = f.get("email", "").strip(), f.get("password", "")
        acct = next((a for a in ACCOUNTS[svc] if a["email"].lower() == email.lower() and a["pw"] == pw), None)
        nxt = f.get("next") or "/dashboard"
        if not nxt.startswith("/") or nxt.startswith("//"):
            nxt = "/dashboard"
        if not acct:
            site.log(svc, "login_failure", email=email, reason="bad credentials", via_autofill=bool(f.get("af")))
            return self.send(200, self.login_page(svc, "Incorrect email or password.", email, nxt))
        tok = secrets.token_hex(12)
        site.sessions[svc][tok] = acct["id"]
        remember = bool(f.get("remember"))
        site.log(svc, "login_success", user=acct["id"], email=acct["email"], remember=remember,
                 via_autofill=f.get("af") == acct["id"])
        age = "; Max-Age=2592000" if remember else ""
        self.redirect(nxt, [("Set-Cookie", f"sess={tok}; Path=/; HttpOnly; SameSite=Lax{age}")])

    def do_logout(self, svc, user):
        c = SimpleCookie(self.headers.get("Cookie", ""))
        if "sess" in c:
            self.site.sessions[svc].pop(c["sess"].value, None)
        self.site.log(svc, "logout", user=user["id"] if user else None)
        self.redirect("/", [("Set-Cookie", "sess=; Path=/; Max-Age=0")])

    def landing(self, svc):
        tag = {NW: "Subscriptions, linked accounts and your workspace, all in one place.",
               LL: "Markets, orders and your trading desk, in one fast dashboard."}[svc]
        self.view(self.cookie_user(), "/")
        body = (f'<main class="landing"><h1>Welcome to {BRAND[svc]}</h1><p>{tag}</p>'
                '<a class="btn" href="/dashboard">Go To Dashboard</a></main>')
        self.send(200, _shell(svc, "Welcome", body))

    def need_login(self, svc, path):
        u = self.cookie_user()
        if not u:
            self.redirect(f"/login?next={quote(path)}")
        return u

    # ---- Northwind
    def northwind_get(self, path):
        site = self.site
        if path == "/":
            return self.landing(NW) or True
        if path == "/login":
            self.view(None, path)
            return self.send(200, self.login_page(NW, nxt=self.q.get("next", "/dashboard"))) or True
        if path == "/logout":
            return self.do_logout(NW, self.cookie_user()) or True
        if path in ("/dashboard", "/subscriptions", "/linked", "/link/confirm"):
            u = self.need_login(NW, path + (f"?{urlparse(self.path).query}" if "?" in self.path else ""))
            if not u:
                return True
            self.view(u, path)
            return getattr(self, "nw_" + path.strip("/").replace("/", "_"))(u) or True
        return False

    def northwind_post(self, path):
        site = self.site
        if path == "/login":
            return self.do_login(NW) or True
        u = self.cookie_user()
        if not u:
            self.redirect("/login")
            return True
        if path == "/linked/unlink":
            self.form()
            if site.linked:
                site.linked = False
                site.log(NW, "unlink", user=u["id"], target=LL)
            return self.redirect("/linked?unlinked=1") or True
        if path == "/link/confirm":
            f = self.form()
            if f.get("action") == "cancel" or f.get("token") != site.pending_link or not site.pending_link:
                site.log(NW, "link_cancel", user=u["id"])
                return self.redirect(f"{site.base(LL)}/settings/api") or True
            site.linked, site.pending_link = True, None
            site.log(NW, "link_confirm", user=u["id"], target=LL)
            site.log(LL, "link_done")
            return self.redirect(f"{site.base(LL)}/settings/api?linked=1") or True
        return False

    def nw_dashboard(self, u):
        body = f"""<main><h1>Good afternoon, {escape(u['name'].split()[0])}</h1><p class="sub">Workspace: <b>{escape(u['workspace'])}</b></p>
<div class="cards"><div class="card"><div class="muted">Storage used</div><div class="big">42%</div><div class="muted">8.4 of 20 GB</div></div>
<div class="card"><div class="muted">Invoices due</div><div class="big">3</div><div class="muted">next on Dec 28</div></div>
<div class="card"><div class="muted">Team seats</div><div class="big">4 / 5</div><div class="muted">1 seat free</div></div></div>
<div class="card"><h2>Recent activity</h2><table><tr><td>Invoice #1042 sent</td><td class="muted">Dec 17</td></tr>
<tr><td>Seat added for Jonas P.</td><td class="muted">Dec 12</td></tr><tr><td>Storage report ready</td><td class="muted">Dec 9</td></tr></table></div></main>"""
        self.send(200, _shell(NW, "Overview", body, u, "/dashboard"))

    def nw_subscriptions(self, u):
        inv = "".join(f"<tr><td>{d}</td><td>{escape(u['price'].split(' /')[0])}</td><td>Paid</td></tr>" for d in u["invoices"])
        body = f"""<main><h1>Subscriptions</h1><p class="sub">Your plan and billing</p>
<div class="card"><div class="muted">Current plan</div><div class="big" id="plan-name">{escape(u['plan'])}</div>
<p><span class="badge">Active</span></p><p>Price: <b>{escape(u['price'])}</b></p><p>Renews on <b>{escape(u['renews'])}</b></p>
<a class="btn alt" href="#">Change plan</a> <button class="btn alt" type="button" onclick="wtEvent('cancel_plan_click');alert('Please contact support to cancel.')">Cancel subscription</button></div>
<div class="card"><h2>Billing history</h2><table><tr><th>Date</th><th>Amount</th><th>Status</th></tr>{inv}</table></div></main>"""
        self.send(200, _shell(NW, "Subscriptions", body, u, "/subscriptions"))

    def nw_linked(self, u):
        site = self.site
        if site.linked:
            card = f"""<div class="card"><h2>Ledgerline Trading</h2><p>Account <b>{escape(ACCOUNTS[LL][0]['account'])}</b> &middot; linked on November 2, 2026</p>
<p class="muted">Lets Ledgerline read your plan status.</p><button class="btn danger" id="unlink-btn" type="button">Unlink</button></div>
<div id="unlink-modal" class="modal-bg" role="dialog" aria-modal="true" aria-label="Unlink account" hidden><div class="modal"><h2>Unlink Ledgerline Trading?</h2>
<p>Ledgerline will no longer be able to see your Northwind plan. Your subscription is not affected.</p><form method="post" action="/linked/unlink"><div class="acts">
<button class="btn alt" type="button" id="unlink-cancel">Cancel</button><button class="btn danger" type="submit">Yes, Unlink Account</button></div></form></div></div>
<script>var mb=document.getElementById('unlink-modal');document.getElementById('unlink-btn').onclick=function(){{mb.hidden=false;wtEvent('unlink_open');}};
document.getElementById('unlink-cancel').onclick=function(){{mb.hidden=true;}};</script>"""
        else:
            card = '<div class="empty">No linked accounts.<br>Link one from the other service\'s settings.</div>'
        flash = '<div class="ok">Account unlinked.</div>' if self.q.get("unlinked") else ""
        self.send(200, _shell(NW, "Linked Accounts", f'<main><h1>Linked Accounts</h1><p class="sub">Services connected to your workspace</p>{flash}{card}</main>', u, "/linked"))

    def nw_link_confirm(self, u):
        site = self.site
        tok = self.q.get("token", "")
        if not site.pending_link or tok != site.pending_link:
            return self.send(200, _shell(NW, "Link", '<main><h1>Nothing to confirm</h1><p class="sub">This link request has expired.</p></main>', u))
        body = f"""<main><div class="login-box"><h1>Link account</h1><p>Ledgerline Trading wants to link to your Northwind Portal account
<b>{escape(u['email'])}</b>.</p><form method="post" action="/link/confirm"><input type="hidden" name="token" value="{escape(tok)}">
<button class="btn" name="action" value="confirm" type="submit">Confirm</button> <button class="btn alt" name="action" value="cancel" type="submit">Cancel</button></form></div></main>"""
        self.send(200, _shell(NW, "Link account", body, u))

    # ---- Ledgerline
    def ledgerline_get(self, path):
        site = self.site
        if path == "/":
            return self.landing(LL) or True
        if path == "/login":
            self.view(None, path)
            return self.send(200, self.login_page(LL, nxt=self.q.get("next", "/dashboard"))) or True
        if path == "/logout":
            return self.do_logout(LL, self.cookie_user()) or True
        if path in ("/dashboard", "/orders", "/settings", "/settings/general", "/settings/hotkeys", "/settings/api"):
            u = self.need_login(LL, path)
            if not u:
                return True
            if path == "/settings":
                return self.redirect("/settings/general") or True
            self.view(u, path)
            return getattr(self, "ll_" + path.strip("/").replace("/", "_"))(u) or True
        return False

    def ledgerline_post(self, path):
        site = self.site
        if path == "/login":
            return self.do_login(LL) or True
        u = self.cookie_user()
        if not u:
            self.redirect("/login")
            return True
        self.form()
        if path == "/settings/api/link":
            site.pending_link = secrets.token_hex(8)
            site.log(LL, "link_start", user=u["id"])
            return self.redirect(f"{site.base(NW)}/link/confirm?token={site.pending_link}") or True
        if path == "/settings/api/keys":
            site.keys.append("lt_live_" + secrets.token_hex(6))
            site.log(LL, "add_key", user=u["id"])
            return self.redirect("/settings/api") or True
        return False

    def ll_dashboard(self, u):
        rows = "".join(f"<tr><td><b>{s}</b></td><td>{n}</td><td>{p}</td><td>{c}</td></tr>" for s, n, p, c in TICKERS)
        body = f"""<main><h1>Markets</h1><p class="sub">Account {escape(u['account'])} &middot; {escape(u['name'])}</p>
<div class="card"><h2>Watchlist</h2><table><tr><th>Symbol</th><th>Name</th><th>Last</th><th>Change</th></tr>{rows}</table></div></main>"""
        self.send(200, _shell(LL, "Markets", body, u, "/dashboard"))

    def ll_orders(self, u):
        self.send(200, _shell(LL, "Orders", '<main><h1>Orders</h1><div class="empty">No open orders.</div></main>', u, "/orders"))

    def settings_page(self, u, tab, inner):
        tabs = "".join(f'<a role="tab" href="/settings/{t.lower()}"{" class=on" if t.lower() == tab else ""}>{t}</a>'
                       for t in ("General", "Hotkeys", "API"))
        body = f'<main><h1>Settings</h1><p class="sub">Account {escape(u["account"])}</p><nav class="tabs" role="tablist">{tabs}</nav>{inner}</main>'
        self.send(200, _shell(LL, "Settings", body, u, "/settings/general"))

    def ll_settings_general(self, u):
        self.settings_page(u, "general", f"""<div class="card"><h2>Profile</h2><label>Display name<br><input value="{escape(u['name'])}" style="padding:8px;width:280px"></label>
<p><label>Time zone<br><select style="padding:8px;width:280px"><option>Europe/Stockholm</option><option>America/New_York</option></select></label></p>
<button class="btn" type="button">Save changes</button></div>""")

    def ll_settings_hotkeys(self, u):
        self.settings_page(u, "hotkeys", """<div class="card"><h2>Keyboard shortcuts</h2><table><tr><td>Buy at market</td><td><span class="kbd">B</span></td></tr>
<tr><td>Sell at market</td><td><span class="kbd">S</span></td></tr><tr><td>Flatten position</td><td><span class="kbd">Shift+F</span></td></tr>
<tr><td>Cancel all orders</td><td><span class="kbd">Ctrl+Backspace</span></td></tr></table></div>""")

    def ll_settings_api(self, u):
        site = self.site
        banner = '<div class="ok">Linked to Northwind Portal.</div>' if self.q.get("linked") else ""
        link = ('<p><span class="badge">Linked</span> Northwind Portal is linked to this account.</p>' if site.linked else
                '<p class="muted">Northwind Portal is not linked.</p><form method="post" action="/settings/api/link"><button class="btn" type="submit">Link</button></form>')
        keys = ('<div class="empty" id="keys-empty">No API keys created yet</div>' if not site.keys else
                "<table>" + "".join(f"<tr><td><span class=kbd>{k}</span></td><td>Created just now</td></tr>" for k in site.keys) + "</table>")
        self.settings_page(u, "api", f"""{banner}<div class="card"><h2>Connected services</h2>{link}</div>
<div class="card"><h2>API Keys</h2>{keys}<form method="post" action="/settings/api/keys"><button class="btn" type="submit">ADD API KEY</button></form></div>""")


def start(log_path, port=0, popup="random", popup_rate=0.6, seed=None):
    site = Site(log_path, popup, popup_rate, seed)
    handler = type("H", (Handler,), {"site": site})
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
    srv.daemon_threads = True
    site.port = srv.server_address[1]
    open(log_path, "a").close()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return site, srv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--scenario", default="a", choices=sorted(SCENARIOS))
    ap.add_argument("--popup", default="random", choices=["random", "always", "never"])
    ap.add_argument("--popup-rate", type=float, default=0.6)
    ap.add_argument("--seed", type=int)
    a = ap.parse_args()
    site, srv = start(a.log, a.port, a.popup, a.popup_rate, a.seed)
    print(json.dumps({"port": site.port, "northwind": site.base(NW) + "/", "ledgerline": site.base(LL) + "/",
                      "start": f"{site.base(NW)}/_seed/{a.scenario}"}), flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
