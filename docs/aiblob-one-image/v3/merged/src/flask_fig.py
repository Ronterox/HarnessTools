"""Flask notes app, book figure.  uv run --with pillow --with shapely --with fonttools --with brotli python flask_fig.py OUT.svg"""
import sys
from pathlib import Path

from book import Fig, P

CAP = Path(__file__).resolve().parents[3] / "v2" / "preview" / "captures" / "flask"
C = dict(app="#f2b33d", auth="#f0705a", notes="#4fcf86", api="#ff9b4f", models="#a98bf5", db="#6f8ef7",
         tpl="#5fd0d8", err="#f07bb8", tests="#c3cbd6")


def H(i, c0, c1):
    """Box around columns c0..c1 of terminal line i (for a highlight)."""
    return (14 + c0 * 9.6 - 1, 12 + 22.08 * i + 1, (c1 - c0) * 9.6 + 2, 20.5)


def L(i, j=None, c0=0, c1=45):
    """Box of terminal lines i..j, columns c0..c1, in CSS px of a terminal capture."""
    j = i if j is None else j
    return (8 + c0 * 9.6, 12 + 22.08 * i, 12 + (c1 - c0) * 9.6, 22.08 * (j - i + 1))


f = Fig("Private notebook on the web")

# ================================================================ line 1: the run, as seen
TOP = 150
TS, AS = 0.66, 0.56
pagew = None
GAPW = 22
tw1 = 12 + 40 * 9.6 * TS + 6
tw8 = 12 + 45.6 * 9.6 * AS + 6
PS = ((1860 - 7 * GAPW - tw1 - tw8) / 6 - 6) / 300
widths = [tw1] + [300 * PS + 6] * 6 + [tw8]
xs = [30]
for w in widths[:-1]:
    xs.append(xs[-1] + w + GAPW)
X = [v + 3 for v in xs]

c1 = f.capture("c1", CAP / "t-start.png", xs[0], TOP, TS, [L(0, 1, 0, 34), L(3, 4, 0, 40), L(10, 10, 0, 40)],
               frame="term", color=C["app"], after=True, hl=[(1, H(3, 0, 19)), (2, H(10, 3, 36))])
c2 = f.capture("c2", CAP / "p-login-first.png", X[1], TOP, PS, [(0, 66, 300, 92)], url="/auth/login?next=/",
               color=C["auth"], before=True, after=True, url_size=16)
c3 = f.capture("c3", CAP / "p-register.png", X[2], TOP, PS, [(0, 66, 300, 186)], url="/auth/register",
               color=C["auth"], before=True, hl=[(0, (16, 156.9, 268, 21))])
c4 = f.capture("c4", CAP / "p-list.png", X[3], TOP, PS, [(0, 24, 300, 176)],
               color=C["notes"], hl=[(0, (16, 156.9, 120, 36))])
c5 = f.capture("c5", CAP / "p-new.png", X[4], TOP, PS, [(0, 92, 300, 108)], url="/notes/new",
               color=C["notes"], before=True, after=True, hl=[(0, (16, 175, 280, 21))])
c6 = f.capture("c6", CAP / "p-note.png", X[5], TOP, PS, [(0, 90, 300, 56), (0, 266, 300, 36)], url="/notes/1",
               color=C["notes"], before=True, after=True, hl=[(1, (16, 276.9, 268, 17))])
c7 = f.capture("c7", CAP / "p-share.png", X[6], TOP, PS, [(0, 72, 300, 122)], url="/share/<token>",
               color=C["notes"], before=True, hl=[(0, (16, 139.9, 151.1, 15))])
c8 = f.capture("c8", CAP / "t-api.png", xs[7], TOP, AS, [L(0, 1, 0, 45), L(3, 4, 0, 45), L(9, 9, 0, 45), L(13, 13, 0, 10)],
               frame="term", color=C["api"], hl=[(1, H(3, 0, 44)[:3] + (42.6,)), (2, H(9, 0, 33)), (3, H(13, 0, 3))])
cards = [c1, c2, c3, c4, c5, c6, c7, c8]
for i, c in enumerate(cards):
    f.dice(f"d{i + 1}", c.x + 16, TOP - 26, i + 1)
    if i:
        f.chevron(f"v{i}", c.x - GAPW / 2 - 1, TOP + 64, s=8)

# who, beside the number of their first card
f.emoji("🧑‍💻", c1.x + 50, TOP - 28, 30, iid="dev")
f.chip(c1.x + 78, TOP - 19, "cd aiblob/demo/app", 18, iid="cd")
f.emoji("🧑", c2.x + 54, TOP - 28, 32, iid="ic_person")
f.name(c2.x + 76, TOP - 18, "person", iid="n_person")
f.emoji("🍪", c2.x + 172, TOP - 28, 26, iid="ic_cookie")
f.emoji("🔗", c7.x + 52, TOP - 28, 28, iid="ic_anyone")
f.name(c7.x + 72, TOP - 18, "anyone", iid="n_anyone")
f.emoji("🤖", c8.x + 54, TOP - 28, 32, iid="ic_prog")
f.name(c8.x + 76, TOP - 18, "program", iid="n_prog")
f.emoji("🔑", c8.x + 200, TOP - 28, 26, iid="ic_key")

# ================================================================ membrane: own code
f.membrane([(40, 560), (120, 466), (420, 456), (800, 462), (1200, 456), (1600, 460), (1860, 486), (1892, 610),
            (1840, 758), (1500, 774), (1100, 766), (700, 776), (300, 772), (70, 740), (30, 650)])
K = 34
tests = f.blob("tests", 112, 620, 305, C["tests"], 3, K, hollow=True, icon="✅")
app = f.blob("app", 262, 556, 37, C["app"], 5, K, icon="▶️")
auth = f.blob("auth", 520, 575, 170, C["auth"], 7, K, icon="🚪")
err = f.blob("err", 360, 712, 36, C["err"], 19, K, icon="⛔")
tpl = f.blob("tpl", 800, 700, 114, C["tpl"], 17, K, icon="📄")
notes = f.blob("notes", 1180, 575, 104, C["notes"], 11, K, icon="📝")
models = f.blob("models", 1290, 705, 130, C["models"], 23, K, icon="🗂️")
db = f.blob("db", 1480, 705, 87, C["db"], 29, K, icon="🗄️")
api = f.blob("api", 1800, 590, 67, C["api"], 13, K, icon="🤖")

f.name(tests.cx, tests.cy + tests.r + 24, "tests/", anchor="middle", iid="n_tests")
f.name(app.cx + app.r + 8, app.cy + 8, "app.py", iid="n_app")
f.name(auth.cx - auth.r - 6, auth.cy + 40, "auth.py", anchor="end", iid="n_auth")
f.name(err.cx + err.r + 8, err.cy + 8, "errors.py", iid="n_err")
f.name(tpl.cx + tpl.r + 8, tpl.cy + 30, "templates/", iid="n_tpl")
f.name(notes.cx + notes.r + 10, notes.cy + 4, "notes.py", iid="n_notes")
f.name(models.cx - models.r - 6, models.cy + 44, "models.py", anchor="end", iid="n_models")
f.name(db.cx, db.cy - db.r - 12, "db.py", anchor="middle", iid="n_db")
f.name(api.cx - api.r - 8, api.cy - 8, "api.py", anchor="end", iid="n_api")


# ---------------- tendrils up: a blob makes what that card shows
def up(iid, blob, card, ax, color, deg=90, mid=None, w0=9):
    p0 = blob.at(deg, 0.85)
    pts = [p0] + (mid or []) + [(ax, card.y + card.h - 2)]
    return f.tendril(iid, pts, color, blob.id, card.id, w0=w0, w1=3)


up("u_tests", tests, c1, c1.x + 70, C["tests"], deg=80, mid=[(122, 452)], w0=7)
up("u_app", app, c1, c1.x + 210, C["app"], deg=90, mid=[(256, 452)])
up("u_c2", auth, c2, c2.x + 22, C["auth"], deg=135, mid=[(c2.x + 24, 455)])
up("u_c3", auth, c3, c3.x + c3.w - 22, C["auth"], deg=45, mid=[(c3.x + c3.w - 30, 462)])
up("u_c4", notes, c4, c4.x + c4.w - 22, C["notes"], deg=150, mid=[(c4.x + c4.w - 16, 470)])
up("u_c5", notes, c5, c5.x + c5.w - 22, C["notes"], deg=120, mid=[(c5.x + c5.w - 18, 462)])
up("u_c6", notes, c6, c6.x + 22, C["notes"], deg=75, mid=[(c6.x + 22, 455)])
up("u_c7", notes, c7, c7.x + 22, C["notes"], deg=30, mid=[(c7.x + 10, 478)])
up("u_c8", api, c8, c8.x + c8.w - 22, C["api"], deg=70, mid=[(c8.x + c8.w - 24, 462)])

# ---------------- rules: a gate on the line where it bites, the real refusal beside it
GY = 362
f.gate("g_lock", c2.x + 24, GY, on=("u_c2",))
r2a = f.capture("r2a", CAP / "t-lockout.png", c2.x + 46, GY - 44, 0.62, [L(0, 0, 0, 28), L(4, 4, 0, 28)], frame="term",
                color=P["rule"], hl=[(0, H(0, 25, 28)), (1, H(4, 20, 23))], hlcolor=P["rule"])
f.lit(c2.x + 46, r2a.y + r2a.h + 22, "MAX_FAILED_LOGINS = 5", 16, iid="n_max")
f.lit(c2.x + 46, r2a.y + r2a.h + 44, "LOGIN_WINDOW_SECONDS = 10 * 60", 16, iid="n_win")
f.gate("g_len", c3.x + c3.w - 24, GY + 20, on=("u_c3",))
r3 = f.capture("r3", CAP / "e-short.png", c4.x + 6, GY - 12, 0.5, [(16, 75, 268, 54)], frame="bare", color=P["rule"])
r3b = f.capture("r3b", CAP / "e-taken.png", c4.x + 6, r3.y + r3.h + 10, 0.5, [(16, 75, 268, 36)], frame="bare", color=P["rule"])
f.gate("g_req", c4.x + c4.w - 24, GY + 30, on=("u_c4",))
r4 = f.capture("r4", CAP / "t-restart.png", c4.x + c4.w + 4, GY + 6, 0.5, [L(7, 7, 0, 19), L(8, 8, 0, 22)], frame="term",
               color=P["rule"], hl=[(0, H(7, 16, 19)), (1, H(8, 4, 22))], hlcolor=P["rule"])
f.gate("g_own", c6.x + 24, GY, on=("u_c6",))
r6a = f.capture("r6a", CAP / "e-403.png", c6.x + 48, GY - 30, 0.5, [(16, 98, 268, 40)], frame="bare", color=P["rule"])
r6b = f.capture("r6b", CAP / "e-404.png", c6.x + 48, r6a.y + r6a.h + 10, 0.5, [(16, 98, 268, 40)], frame="bare", color=P["rule"])
f.gate("g_tok", c8.x + c8.w - 24, GY, on=("u_c8",))
f.emoji("🍪", c8.x + 2, GY + 6, 26, iid="cookie")
r8 = f.capture("r8", CAP / "e-cookie-api.png", c8.x + 26, GY - 14, 0.56, [(0, 30, 300, 17), (0, 137, 300, 17)], frame="bare",
               color=P["rule"], hl=[(0, (2, 30, 128, 17)), (1, (246, 137, 30, 17))], hlcolor=P["rule"])
f.chip(c8.x + c8.w - 48 - 259, c8.y + c8.h + 30, "GET POST DELETE /api/notes", 16, iid="n_verbs")

# ---------------- calls inside (few; none cross)
f.tendril("e_at", [auth.at(-30, .9), (680, 670), tpl.at(170, .9)], C["auth"], "auth", "tpl", w0=6, w1=2.5, opacity=.6)
f.tendril("e_nt", [notes.at(200, .9), (1000, 650), tpl.at(15, .9)], C["notes"], "notes", "tpl", w0=6, w1=2.5, opacity=.6)
f.tendril("e_nm", [notes.at(-75, .9), models.at(140, .9)], C["notes"], "notes", "models", w0=6, w1=2.5, opacity=.6)
f.tendril("e_am", [api.at(200, .9), (1520, 602), models.at(45, .9)], C["api"], "api", "models", w0=6, w1=2.5, opacity=.6)
f.tendril("e_md", [models.at(0, .9), db.at(180, .9)], C["models"], "models", "db", w0=6, w1=2.5, opacity=.6)

# ================================================================ the band of foreign things
BY0, BY1 = 790, 872
f.band(BY0, BY1)
BC = (BY0 + BY1) / 2
flask = f.ext("x_flask", 300, BC, 26, "Flask")
hashlib = f.ext("x_hash", 600, BC, 26, "hashlib")
jinja = f.ext("x_jinja", 810, BC, 26, "Jinja")
sqlite = f.ext("x_sqlite", 1480, BC, 26, "SQLite")
cyl = f.cylinder("x_file", 1576, 705, 36, 40)
f.lit(1604, 713, "instance/notes.sqlite", 18, iid="n_file")


def down(iid, blob, ext, deg=-90, mid=None):
    pts = [blob.at(deg, .85)] + (mid or []) + [(ext.cx, ext.cy - ext.r * 0.86)]
    f.tendril(iid, pts, "#8a98a8", blob.id, ext.id, w0=3, w1=3, dash="6 6", opacity=.8)


down("h_app", app, flask, -80, [(275, 660)])
down("h_err", err, flask, -110)
down("h_auth", auth, hashlib, -60, [(580, 720)])
down("h_tpl", tpl, jinja, -90)
down("h_db", db, sqlite, -90)
f.tendril("h_file", [db.at(0, .85), (cyl.cx - 20, 705)], C["db"], "db", "x_file", w0=5, w1=3, opacity=.7)

# ================================================================ breaks: one card each, lanes per way in
CY0, CH = 888, 300
NCARD = 4
CW = (1860 - (NCARD - 1) * 20) / NCARD
lanes = ["🧑", "🔗", "🤖"]


def brk(n, culprit, fails, evidence):
    x0 = 30 + (n - 1) * (CW + 20)
    f.card(f"k{n}", x0, CY0, CW, CH)
    f.burst(f"kb{n}", x0 + 32, CY0 + 36, 18)
    culprit(x0 + 62, CY0 + 36)
    for i, ic in enumerate(lanes):
        y = CY0 + 88 + i * 46
        f.emoji(ic, x0 + 32, y, 28, iid=f"kl{n}{i}")
        f.lane(f"kL{n}{i}", x0 + 56, x0 + CW - 62, y, color="#6f808c", b=f"ke{n}{i}")
        if fails[i]:
            f.burst(f"kx{n}{i}", x0 + 150, y, 15, on=(f"kL{n}{i}",))
            f.cross(f"ke{n}{i}", x0 + CW - 46, y, 14, on=(f"kL{n}{i}",))
        else:
            f.tick(f"ke{n}{i}", x0 + CW - 46, y, 14, on=(f"kL{n}{i}",))
    evidence(x0 + 24, CY0 + 214)


def chip(s, icon=None):
    def draw(x, y):
        if icon:
            f.emoji(icon, x + 12, y, 28, iid=f"ci_{s[:6]}")
            x += 36
        f.chip(x + 8, y + 7, s, 19, iid=f"kc_{s[:6]}", color=P["brk"])
    return draw


def stranger(x, y):
    f.emoji("🥷", x + 12, y, 30, iid="ninja")
    for k in range(5):
        f.cross(f"five{k}", x + 46 + k * 30, y, 11)


def ev1(x, y):
    f.capture("ev1", CAP / "t-restart.png", x, y, 0.66, [L(3, 3, 0, 21), L(7, 7, 0, 21)], frame="term",
              color="#55636e", hl=[(0, H(3, 16, 19)), (1, H(7, 16, 19))], hlcolor=P["brk"])


def ev2(x, y):
    f.capture("ev2", CAP / "e-429.png", x, y, 0.55, [(16, 80, 268, 76)], frame="bare", color=P["brk"])


def ev3(x, y):
    f.capture("ev3", CAP / "e-500.png", x, y, 0.55, [(16, 80, 268, 76)], frame="bare", color=P["brk"])


def ev4(x, y):
    f.capture("ev4", CAP / "t-rm-db.png", x, y, 0.62, [L(0, 0, 0, 34), L(3, 3, 0, 34)], frame="term",
              color="#55636e", hl=[(1, H(3, 9, 12))], hlcolor=P["brk"])


brk(1, chip("SECRET_KEY", "🔄"), (1, 0, 0), ev1)
brk(2, stranger, (1, 0, 0), ev2)
brk(3, chip("ADD COLUMN pinned"), (1, 1, 1), ev3)
brk(4, chip("templates/", "🗑️"), (1, 1, 0), lambda x, y: None)

bad = f.check()
f.save(sys.argv[1])
sys.exit(2 if bad else 0)
