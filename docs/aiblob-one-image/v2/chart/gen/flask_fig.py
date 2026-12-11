"""Flask notes app as a chart. Every number comes from facts/flask.md (lines, routes, 22 tests, 9 templates)."""
import sys
from pathlib import Path

from chartkit import Fig, INK, RED, bez, icon

HERE = Path(__file__).resolve().parent
SHOTS = HERE / "shots"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "flask.svg"

BLUE, GREEN, VIOLET = "#2B66F6", "#0FA05A", "#8E44E8"   # who came in: person / link holder / script
DOOR, DATA, SHOW, WIRE = "#1A2947", "#0A5F6B", "#7A2E63", "#55627A"  # kind of work
U = 5  # px of ribbon per route

f = Fig(baseline=745, strip_top=925)
f.text(40, 64, "Private notebook on the web", "title", "start")

# ---------------------------------------------------------------- own code: one membrane, grown from app.py
f.hull([(556, 350), (590, 140), (880, 96), (1250, 96), (1520, 130), (1580, 400), (1584, 640), (1500, 736), (1250, 740), (900, 734), (620, 726), (548, 560)])
f.text(50, 850, "external", "axis", "start")

f.blob("auth", 690, 356, 170, DOOR, "lock", "auth.py")
f.blob("api", 935, 160, 67, DOOR, "braces", "api.py")
f.blob("notes", 935, 356, 104, DOOR, "note", "notes.py")
f.blob("errors", 1265, 255, 36, SHOW, "warn", "errors.py", "below")
f.blob("templates", 1455, 440, 114, SHOW, "pages9", "templates/", "above")
f.blob("models", 1110, 590, 130, DATA, "cards", "models.py")
f.blob("db", 1290, 612, 87, DATA, "grid", "db.py")
f.store("file", 1470, 660, 100, 60, "#BFE6E2", DATA, "instance/notes.sqlite", name_x=1330, name_y=722)
f.blob("app", 575, 640, 37, WIRE, "power", "app.py", "above")

# ---------------------------------------------------------------- who comes in (left) and the literal door
f.actor("robot", 80, 150, "robot", VIOLET)
f.actor("anon", 80, 252, "ghost", GREEN)
f.actor("person", 80, 356, "person", BLUE)
f.add("actors", icon("key", 118, 188, 30, c=VIOLET, bg="#fff", sw=6))
f.add("actors", icon("link", 120, 288, 30, c=GREEN, bg="#fff", sw=6))
f.add("actors", icon("cookie", 122, 396, 30, c=BLUE, bg="#fff"))

g = f.ribbon("r_robot", (128, 152), (892, 158), [(VIOLET, 3 * U)], chev=())
x, y, _ = bez(*g, 0.905)
f.ring(x, y, "key", name="token_required", name_dx=-20, name_dy=48)
cx0 = 146
for lit in ("GET /api/notes", "POST /api/notes", "DELETE /api/notes/<id>"):
    x0, w0 = f.chip(cx0, 130, lit, pad=7)
    cx0 = x0 + w0 + 7

g = f.ribbon("r_anon", (128, 252), (895, 320), [(GREEN, 6)], a1=38, chev=(0.3,))
x, y, _ = bez(*g, 0.62)
f.ring(x, y, "eye", r=19)
f.chip(146, 234, "/share/<token>")

f.ribbon("r_person", (128, 356), (624, 356), [(BLUE, 11 * U)], chev=(0.86,))
f.chip(146, 363, "127.0.0.1:5000/auth/register")
# rule: five wrong keys inside a ten-minute wedge of the clock
f.add("marks", icon("badkey", 330, 440, 46, c=INK, bg="#F2F4F8", sw=5))
f.add("marks", icon("tally", 410, 440, 50, c=INK, sw=5))
f.add("marks", icon("clock10", 490, 440, 50, c=INK, bg="#fff"))
f.text(410, 492, "MAX_FAILED_LOGINS", "r")

f.ribbon("r_auth_notes", (756, 356), (883, 356), [(BLUE, 7 * U)], chev=())
f.ring(820, 356, "cookie", name="login_required", name_dx=8, name_dy=80)
# no cookie: bounced back to the login page
f.add("ribbons", f'<path d="M812,334 C800,262 730,262 716,290" fill="none" stroke="{BLUE}" stroke-width="5" stroke-dasharray="3 7" stroke-linecap="round"/>'
                 f'<path d="M-7,-7 L3,0 L-7,7" transform="translate(716,290) rotate(118)" fill="none" stroke="{BLUE}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>')

# ---------------------------------------------------------------- inward: the shared hub
g = f.ribbon("r_notes_models", (966, 402), (1080, 538), [(GREEN, U), (BLUE, 7 * U)], a0=55, a1=60, chev=(0.85,))
x, y, _ = bez(*g, 0.5)
f.ring(x, y, "person", name="get_owned_note", name_dx=-32, name_dy=8, anchor="end")
f.ribbon("r_api_models", (962, 196), (1118, 528), [(VIOLET, 3 * U)], a0=50, a1=95, k=0.5, chev=(0.6,))
f.ribbon("r_auth_models", (722, 420), (1049, 596), [(BLUE, 3 * U)], a0=65, a1=-5, chev=(0.55,))
f.ribbon("r_models_db", (1166, 598), (1245, 610), [(VIOLET, 3 * U), (GREEN, U), (BLUE, 10 * U)], chev=())
f.ribbon("r_db_sql", (1336, 622), (1422, 654), [(VIOLET, 3 * U), (GREEN, U), (BLUE, 10 * U)], a0=10, a1=25, chev=(0.5,))

# ---------------------------------------------------------------- outward: what comes back (genuine screenshots)
TX, TW, GAP = 1652, 240, 12
h_json = f.thumb("t_json", TX, 100, TW, SHOTS / "api-one.png", VIOLET, "robot")
y_429 = 100 + h_json + GAP
h_429 = f.thumb("t_429", TX, y_429, TW, SHOTS / "v-429.png", BLUE, "person")
y_share = y_429 + h_429 + GAP
h_share = f.thumb("t_share", TX, y_share, TW, SHOTS / "v-share.png", GREEN, "ghost")
y_note = y_share + h_share + GAP
h_note = f.thumb("t_note", TX, y_note, TW, SHOTS / "note.png", BLUE, "person")

f.ribbon("r_api_json", (980, 152), (TX - 4, 100 + h_json / 2), [(VIOLET, 3 * U)], chev=(0.35, 0.8))
f.ribbon("r_notes_tpl", (990, 362), (1398, 432), [(GREEN, U), (BLUE, 7 * U)], a0=5, a1=10, chev=(0.5,))
f.ribbon("r_tpl_share", (1508, 418), (TX - 4, y_share + h_share / 2), [(GREEN, 6)], a0=0, a1=0, chev=(0.6,))
f.ribbon("r_tpl_note", (1498, 468), (TX - 4, y_note + h_note / 2), [(BLUE, 7 * U)], a0=50, a1=0, chev=(0.62,))
f.ribbon("r_api_err", (975, 176), (1234, 246), [(VIOLET, 4)], a0=12, a1=22, chev=(), dash="7 5")
f.ribbon("r_notes_err", (985, 332), (1234, 263), [(BLUE, 4)], a0=-25, a1=-8, chev=(), dash="7 5")
f.ribbon("r_auth_err", (745, 310), (1232, 255), [(BLUE, 4)], a0=-58, a1=6, k=0.3, chev=(), dash="7 5")
f.ribbon("r_err_429", (1298, 255), (TX - 4, y_429 + h_429 / 2), [(BLUE, 6)], a0=0, a1=0, chev=(0.5,))

f.add("marks", icon("badkey", 1470, y_429 + h_429 / 2 - 30, 32, c=INK, bg="#F2F4F8", sw=5.5))
f.add("marks", icon("tally", 1522, y_429 + h_429 / 2 - 30, 34, c=INK, sw=5.5))
f.add("marks", icon("clock10", 1574, y_429 + h_429 / 2 - 30, 34, c=INK, bg="#fff"))

# ---------------------------------------------------------------- how it starts
tw, th, ys = f.terminal(30, 536, ["$ cd aiblob/demo/app", "$ pip3 install --user flask pytest", "$ python3 -m pytest -q", "$ flask --app app run"])
for i in range(22):  # 22 passed
    f.add("top", f'<circle cx="{30 + 16 + 22 * 11.4 + 16 + i * 6.3:.1f}" cy="{ys[2] - 6:.1f}" r="2.3" fill="#3DDC84"/>')
f.add("ribbons", f'<path d="M{30 + tw},{ys[3] - 6} C{30 + tw + 40},{ys[3] - 6} 500,640 541,640" fill="none" stroke="{INK}" stroke-width="7" stroke-linecap="round"/>')
f.add("ribbons", f'<path d="M-5,-8 L5,0 L-5,8" transform="translate(499,657) rotate(-22)" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>')

# ---------------------------------------------------------------- below the ground line: not this app's code
f.rock("flask", 575, 836, 40, "flask", "Flask")
f.rock("cookie", 775, 836, 40, "cookie", "browser cookie")
f.rock("sqlite", 1470, 836, 40, "stack", "SQLite")
f.rock("jinja", 1612, 836, 40, "torii", "Jinja")
f.root("root_flask", (575, 676), (575, 796))
f.root("root_cookie", (692, 430), (775, 796), a0=90, a1=90)

f.root("root_sqlite", (1470, 698), (1470, 796))
f.root("root_jinja", (1508, 458), (1612, 796), a0=35, a1=90)

# ---------------------------------------------------------------- breaks: each way in as a lane; burst = what fails, red = what stops
LANES = [dict(ic="robot", col=VIOLET, wd=9), dict(ic="ghost", col=GREEN, wd=6), dict(ic="person", col=BLUE, wd=17)]
NODES = [dict(id="app", fx=0.06, rows=(2.95, 2.95), ic="power", fill=WIRE),
         dict(id="auth", fx=0.24, rows=(2, 2), ic="lock", fill=DOOR),
         dict(id="api", fx=0.46, rows=(0, 0), ic="braces", fill=DOOR),
         dict(id="notes", fx=0.46, rows=(1, 2), ic="note", fill=DOOR),
         dict(id="file", fx=0.66, rows=(0, 2), ic=None, fill="#BFE6E2", shape="cyl"),
         dict(id="templates", fx=0.86, rows=(1, 2), ic="pages9", fill=SHOW)]
CW, CH, CY = 452, 252, 938
cards = [
    dict(culprit=dict(node="app", ic="restart"), cut={2: 0.35}, link=((0.06, 2.95), (0.35, 2)), label="SECRET_KEY", label_at=(138, 1150, "start")),
    dict(culprit=dict(node=None, fx=0.1, rows=(2, 2), ic="tally"), cut={2: 0.1}),
    dict(culprit=dict(node="templates", gone=True), cut={1: 0.86, 2: 0.86}, label="templates/", label_at=(300, 1176, "start")),
    dict(culprit=dict(node="file", ic="cross"), cut={0: 0.66, 1: 0.66, 2: 0.66}),
]
for i, c in enumerate(cards):
    cx = 30 + i * 469
    la = c.get("label_at")
    f.lane_card(cx, CY, CW, CH, LANES, NODES, c["culprit"], c["cut"], label=c.get("label"),
                label_at=(cx + la[0], la[1], la[2]) if la else None, term=c.get("term", False), link=c.get("link"), lane_gap=54, top=44)

f.save(OUT)
print("wrote", OUT)
