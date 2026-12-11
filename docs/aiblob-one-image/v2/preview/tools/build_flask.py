"""Flask notes app: preview-first figure.  usage: uv run --with pillow python build_flask.py OUT.svg"""
import sys
from pathlib import Path

from figkit import Fig, RED, FOREIGN, INK, DIM, anchor

CAP = Path(__file__).resolve().parents[1] / "captures" / "flask"
f = Fig("A private notebook on the web", waterline=962)

# colours of the app's own parts
C = dict(app="#f2b33d", auth="#f0705a", notes="#4fcf86", api="#4fb4f2", models="#a98bf5", db="#7b8ef7",
         tpl="#f08bc4", err="#e3d44f", tests="#c9d3df")
SHARE = "#ffd479"

# ------------------------------------------------------------------ the strip: real use, in order
Y = 142
PS = 0.82   # page scale
TS = 0.80   # terminal scale
t_start = f.picture(CAP / "t-start.png", 24, Y - 24, TS)
f.terminal(t_start, pips=1)
f.emoji("📂", 78, 99, 26)
f.lit(96, 105, "cd aiblob/demo/app", size=17)
p_reg = f.picture(CAP / "p-register.png", 400, Y, PS)
f.browser(p_reg, "/auth/register", pips=2, color=C["tpl"], sw=2.5)
p_list = f.picture(CAP / "p-list.png", 682, Y, PS)
f.browser(p_list, "/", pips=3, color=C["tpl"], sw=2.5)
p_note = f.picture(CAP / "p-note.png", 964, Y, PS)
f.browser(p_note, "/notes/1", pips=4, color=C["tpl"], sw=2.5)
p_share = f.picture(CAP / "p-share.png", 1246, Y, PS)
f.browser(p_share, "/share/<token>", pips=5, color=C["tpl"], sw=2.5)
t_api = f.picture(CAP / "t-api.png", 1530, Y - 24, TS)
f.terminal(t_api, pips=6)

# who is at each preview, and the gate they pass
UY = 58
f.add("mark", f'<path d="M398,{UY + 36} L398,{UY + 26} L1213,{UY + 26} L1213,{UY + 36}" fill="none" stroke="{DIM}" stroke-width="2"/>')
f.emoji("🧑", 706, UY, 40)
f.name(732, UY + 8, "person", size=21)
f.emoji("🔑", 822, UY + 2, 26)
f.emoji("👥", 1286, UY + 12, 40)
f.name(1314, UY + 20, "anyone", size=21)
f.emoji("🔗", 1414, UY + 14, 26)
f.emoji("🤖", 1556, UY, 40)
f.name(1582, UY + 8, "program", size=21)
f.emoji("🗝", 1690, UY + 2, 26)

# ------------------------------------------------------------------ own code: blobs sized by lines
K = 70
tests = f.blob(118, 486, 305, C["tests"], 3, K, hollow=True, squash=1.22)
app = f.blob(304, 440, 37, C["app"], 5, K)
auth = f.blob(590, 700, 170, C["auth"], 7, K)
tpl = f.blob(800, 476, 114, C["tpl"], 17, K)
notes = f.blob(1092, 548, 104, C["notes"], 11, K)
err = f.blob(1456, 536, 36, C["err"], 19, K)
api = f.blob(1724, 560, 67, C["api"], 13, K)
models = f.blob(960, 770, 130, C["models"], 23, K)
db = f.blob(1236, 836, 87, C["db"], 29, K)

f.emoji("✅", tests.cx, tests.cy - 20, 46)
f.name(tests.cx, tests.cy + 34, "tests/", anchor="middle")
f.emoji("▶", app.cx, app.cy, 24)
f.name(app.cx - 40, app.cy + 8, "app.py", anchor="end")
f.emoji("🚪", auth.cx, auth.cy - 4, 50)
f.name(auth.cx + auth.r + 8, auth.cy + 30, "auth.py")
f.emoji("🔑", 660, 628, 26)
f.lit(678, 634, "login_required", size=17, fill=C["auth"])
f.emoji("📄", tpl.cx, tpl.cy - 2, 40)
f.name(tpl.cx + 4, tpl.cy + tpl.r + 26, "templates/", anchor="middle")
f.emoji("📝", notes.cx, notes.cy, 42)
f.name(notes.cx + notes.r + 6, notes.cy + 22, "notes.py")
f.emoji("⛔", err.cx, err.cy, 24)
f.name(err.cx + 38, err.cy + 8, "errors.py")
f.emoji("🤖", api.cx, api.cy - 2, 34)
f.name(api.cx - 6, api.cy + api.r + 26, "api.py", anchor="middle")
f.emoji("👤", models.cx - 20, models.cy, 34)
f.emoji("📝", models.cx + 20, models.cy, 34)
f.name(models.cx - models.r - 8, models.cy + 44, "models.py", anchor="end")
f.emoji("🗄", db.cx, db.cy, 34)
f.name(db.cx + db.r + 8, db.cy + 8, "db.py")

# tendrils: this blob makes that region
r_tests = f.region(t_start, t_start.line(1, 3), C["tests"])
f.vine([tests.at(100, .9), (96, 400), (92, r_tests[1] + r_tests[3])], C["tests"], w0=11)
r_app = f.region(t_start, t_start.line(4), C["app"])
f.vine([app.at(100, .8), (296, 380), (300, t_start.bottom + 6), (300, r_app[1] + r_app[3])], C["app"], w0=9)

r_form = f.region(p_reg, "form", C["auth"])
f.vine([auth.at(160, .8), (430, 660), (383, 560), (381, 330), (r_form[0], r_form[1] + 60)], C["auth"], w0=15)

r_list = f.region(p_list, "list", C["notes"])
f.vine([notes.at(150, .8), (975, 470), (947, 400), (946, r_list[1] + 30), (r_list[0] + r_list[2], r_list[1] + 14)], C["notes"], w0=12)
r_note = f.region(p_note, (16, 98, 268, 256), C["notes"])
f.vine([notes.at(92, .8), (1092, 460), (1090, r_note[1] + r_note[3])], C["notes"], w0=22, w1=10)
r_shared = f.region(p_share, (16, 80, 268, 112), C["notes"])
f.vine([notes.at(40, .8), (1200, 450), (1229, 400), (1230, r_shared[1] + 70), (r_shared[0], r_shared[1] + 50)], C["notes"], w0=12)

for ln in ((3, 4), (9, 9), (13, 13)):
    r_api = f.region(t_api, t_api.line(*ln), C["api"])
f.vine([api.at(60, .8), (1880, 470), (1886, 410), (r_api[0] + r_api[2] - 6, r_api[1] + r_api[3])], C["api"], w0=13)

# templates make every page frame (the frames carry its colour)
f.vine([tpl.at(150, .8), (700, 400), (642, 372), (640, p_reg.bottom + 4)], C["tpl"], w0=11)
f.vine([tpl.at(60, .8), (880, 370), (896, p_list.bottom + 4)], C["tpl"], w0=11)
f.vine([tpl.at(10, .8), (910, 440), (958, 420), (961, 404)], C["tpl"], w0=9)


# calls between blobs: thick at the caller
def call(a, b, w0=12, color="#dfe6f0", op=.5, bend=0.5, vertical=True):
    f.tendril(a.toward((b.cx, b.cy), 0.85), b.toward((a.cx, a.cy), 0.9), color, w0=w0, w1=2, opacity=op, layer="ribbon",
              bend=bend, vertical=vertical)


call(auth, models, vertical=False)
call(notes, models)
call(api, models, vertical=False, bend=.6)
call(models, db, w0=18, vertical=False)

# ------------------------------------------------------------------ rules: felt on the preview
# five strikes: wrong, wrong, wrong, wrong, wrong -> 429
e_wrong = f.picture(CAP / "e-login-wrong.png", 402, 374, 0.62, crop=(8, 66, 284, 106))
f.stamp(e_wrong, color=C["auth"])
e_count = f.picture(CAP / "t-lockout.png", 402, 450, 1.0, crop=(0, 97, 252, 28))
f.terminal(e_count, color=C["auth"])
for i in range(5):
    x = 402 + 14 + 38.4 * i + 14.4
    f.add("mark", f'<path d="M{x - 7:.1f},{484} l14,14 m0,-14 l-14,14" stroke="{RED}" stroke-width="4.5" stroke-linecap="round"/>')
f.add("mark", f'<rect x="{402 + 10}" y="{452}" width="{38.4 * 5 - 4}" height="24" rx="5" fill="none" stroke="{C["auth"]}" stroke-width="2"/>')
f.add("mark", f'<rect x="{402 + 14 + 38.4 * 5 - 5}" y="{452}" width="{39}" height="24" rx="5" fill="none" stroke="{RED}" stroke-width="2.5"/>')
f.emoji("🔒", 402 + 14 + 38.4 * 5 + 14.4, 492, 22)
e_429 = f.picture(CAP / "e-429.png", 402, 512, 0.62, crop=(8, 70, 284, 160))
f.stamp(e_429, color=C["err"])
f.emoji("⏱", 612, 540, 36)
# input limits: pinned at the password field
e_short = f.picture(CAP / "e-short.png", 690, 330, 0.6, crop=(8, 66, 284, 72))
f.stamp(e_short, color=C["auth"])
pw = p_reg.box("pass")
f.vine([(e_short.x - 3, e_short.y + 22), (668, 340), (pw[0] + pw[2] - 2, pw[1] + pw[3] / 2)], C["auth"], w0=3, w1=3, dash="1 7")
f.emoji("📏", 862, 330, 26)
e_taken = f.picture(CAP / "e-taken.png", 690, 380, 0.6, crop=(8, 66, 284, 54))
f.stamp(e_taken, color=C["auth"])
# mine only: someone else gets 403
e_403 = f.picture(CAP / "e-403.png", 1262, 326, 0.56, crop=(8, 22, 284, 232))
f.stamp(e_403, color=C["err"])
f.emoji("🔒", 1262, 328, 36)
e_404 = f.picture(CAP / "e-404.png", 1262, 466, 0.56, crop=(8, 92, 284, 48))
f.stamp(e_404, color=C["err"])

h1 = p_note.box("h1")
f.vine([(1256, 340), (1236, 290), (h1[0] + 150, h1[1] + h1[3] / 2)], C["err"], w0=3, w1=3, dash="1 7")
# one secret link per note
f.region(p_note, "link", SHARE, pad=2)
f.emoji("🔗", 1229, p_note.box("link")[1] + 6, 28)
# two keys, two doors: no token, no entry
e_401 = f.picture(CAP / "t-api-401.png", 1536, 404, 0.68, crop=(0, 0, 460, 62))
f.terminal(e_401, color=C["err"])
f.emoji("🍪", 1512, 426, 28)
f.cross(1512, 426, 12)
f.emoji("🗝", 1600, 476, 26)
f.lit(1618, 482, "token_required", size=17, fill=C["api"])

# errors.py makes every error answer
e_500_y = 700
f.vine([err.at(120, .8), (1440, 470), (e_403.x + e_403.w + 4, 430)], C["err"], w0=9)
f.vine([err.at(40, .8), (1520, 480), (1560, e_401.bottom + 6)], C["err"], w0=8)
f.vine([err.at(-80, .8), (1470, 640), (1500, e_500_y - 4)], C["err"], w0=8)

# ------------------------------------------------------------------ below the waterline: foreign things
wz = f.crystal(140, 1070, 62, 1)
fl = f.crystal(372, 1080, 76, 2)
hl = f.crystal(590, 1050, 52, 3)
sc = f.crystal(748, 1122, 48, 4)
jj = f.crystal(860, 1064, 56, 5)
sq = f.crystal(1180, 1086, 60, 6)
dbf = f.cylinder(1356, 986, 92, 92, color="#c9d0ff", fill=C["db"], top="#aab6ff")
f.name(wz.cx, wz.cy + 7, "Werkzeug", anchor="middle", fill="#cdeaf6", size=20, halo="#123445")
f.name(fl.cx, fl.cy + 8, "Flask", anchor="middle", fill="#cdeaf6", size=24, halo="#123445")
f.name(hl.cx, hl.cy + 7, "hashlib", anchor="middle", fill="#cdeaf6", size=20, halo="#123445")
f.name(sc.cx, sc.cy + 7, "secrets", anchor="middle", fill="#cdeaf6", size=20, halo="#123445")
f.name(jj.cx, jj.cy + 7, "Jinja", anchor="middle", fill="#cdeaf6", size=20, halo="#123445")
f.name(sq.cx, sq.cy + 7, "SQLite", anchor="middle", fill="#cdeaf6", size=20, halo="#123445")
f.lit(dbf.cx - 112, dbf.cy + 84, "instance/notes.sqlite", size=17)
bw = f.crystal(1010, 1126, 58, 8)
f.emoji("🌐", bw.cx - 14, bw.cy - 18, 28)
f.emoji("🍪", bw.cx + 16, bw.cy - 16, 24)
f.name(bw.cx, bw.cy + 18, "browser", anchor="middle", fill="#cdeaf6", size=20, halo="#123445")
ck = f.crystal(482, 1136, 36, 9)
f.emoji("🕒", ck.cx, ck.cy, 34)


def root(pts, w0=8):
    f.vine(pts, FOREIGN, w0=w0, w1=4, opacity=.85, layer="ribbon")


root([app.at(-80, .8), (316, 600), (330, 900), fl.at(100, .95)], 7)
root([auth.at(-90, .85), (590, 880), hl.at(90, .95)], 10)
root([auth.at(-120, .85), (520, 900), (490, 1040), ck.at(90, .95)], 6)
root([auth.at(-60, .85), (680, 880), (745, 1000), sc.at(90, .95)], 7)
root([tpl.at(-60, .85), (850, 640), (850, 900), jj.at(95, .95)], 9)
root([db.at(-100, .85), (1200, 960), sq.at(90, .95)], 14)
root([sq.at(20, .95), (1290, 1050), (dbf.cx - 30, dbf.cy + 44)], 12)
root([fl.at(180, .95), wz.at(0, .95)], 9)

# ------------------------------------------------------------------ breaks: real failures, red tendril to the cause
BS = 0.86
b_folder = f.picture(CAP / "t-wrong-folder.png", 22, 584, BS)
f.terminal(b_folder, broken=True)
f.crack(22, 584, 28)
f.emoji("📁", 64, 570, 26)
f.lit(82, 576, "cd aiblob/demo", size=17, fill=RED)
f.vine([(b_folder.x + b_folder.w - 20, b_folder.y - 6), (330, 540), app.at(-90, 1.0)], RED, w0=5, dash="3 10")

# restart: the same browser, before and after
GY = 778
f.add("back", f'<rect x="17" y="{GY - 5}" width="348" height="178" rx="8" fill="#0b0e13" stroke="{RED}" stroke-width="3" filter="url(#shadow)"/>')
r_before = f.picture(CAP / "p-before-restart.png", 24, GY + 2, 0.5, crop=(0, 22, 300, 130))
r_after = f.picture(CAP / "e-after-restart.png", 208, GY + 2, 0.5, crop=(0, 22, 300, 130))
f.emoji("🔄", 191, GY + 34, 30)
r_cmd = f.picture(CAP / "t-restart.png", 24, GY + 76, BS, crop=(0, 12 + 4 * 22.08, 392.8, 46))
f.emoji("🎲", 44, GY + 150, 26)
f.lit(62, GY + 156, "SECRET_KEY", size=17, fill=C["app"])
f.crack(22, GY - 2, 28)
f.vine([(366, GY + 40), (378, 700), (374, 580), (352, 500), app.at(-50, 1.0)], RED, w0=5, dash="3 10")

b_col = f.picture(CAP / "t-column.png", 1500, 958, 0.86)
f.terminal(b_col, broken=True)
f.crack(1500, 958, 28)
for ln, col in ((2, C["notes"]), (7, RED), (10, RED)):
    f.region(b_col, b_col.line(ln), col, pad=1)
f.vine([(b_col.x - 6, b_col.y + 30), (1440, 1000), (dbf.cx + 48, dbf.cy)], RED, w0=5, dash="3 10")
f.vine([(dbf.cx + 10, dbf.cy - 50), (1380, 860), (1300, 760), (1150, 740), models.at(10, 1.0)], RED, w0=5, dash="3 10")
f.crack(models.cx + 44, models.cy - 38, 20)
e_500 = f.picture(CAP / "e-500.png", 1470, e_500_y, 0.56, crop=(8, 70, 284, 150))
f.stamp(e_500, color=C["err"])
f.vine([models.at(35, 1.0), (1200, 660), (e_500.x - 4, e_500.y + 30)], RED, w0=5, dash="3 10")

f.save(sys.argv[1])
