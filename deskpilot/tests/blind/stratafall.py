"""Stratafall: an original falling-block stacking game, used as a blind test for deskpilot.

Flags: --seed N (piece sequence and minerals; a restart replays the same sequence), --log FILE.
Every log line is JSON (also printed to stdout). "t" = time.monotonic() in ms, "run" = restart count.
Cells are [col, row], row 0 at the top of the 10x20 board.
  {"ev":"up", "title", "seed", "board":[10,20], "cell", "board_origin":[x,y] (window px), "win":[x,y], "size"}
  {"ev":"screen", "screen": title|play|paused|over}
  {"ev":"key", "k", "down", "screen", "act", "ok"}       every key press and release received
  {"ev":"spawn", "id", "type", "mineral", "cells", "next", "next_mineral"}
  {"ev":"lock", "id", "type", "mineral", "cells", "how": fall|slam, "score"}
  {"ev":"clear", "rows", "count", "veins", "points", "lines", "score", "level"}
  {"ev":"level", "level", "interval_ms"}
  {"ev":"over", "score", "lines", "level", "pieces"}     {"ev":"restart"}
"""
import argparse
import json
import random
import time
import tkinter as tk

TITLE = "Stratafall"
W, H = 600, 700
COLS, ROWS, CELL = 10, 20, 30
BX, BY = 30, 60                         # board origin in the window
BG, WELL, GRID, INK, DIM = "#1b1526", "#241c33", "#2f2543", "#efe6d6", "#8f84a6"
MINERALS = {"amber": ("#e8a33d", "#9c6618"), "jade": ("#3fbf8f", "#1f7357"), "lilac": ("#a78bdb", "#6a4f9e")}
SHAPES = {                              # (row, col) cells inside an n x n box
    "rod": (3, [(0, 0), (0, 1), (0, 2)]),
    "hook": (2, [(0, 0), (1, 0), (1, 1)]),
    "block": (2, [(0, 0), (0, 1), (1, 0), (1, 1)]),
    "tee": (3, [(0, 0), (0, 1), (0, 2), (1, 1)]),
    "zag": (3, [(0, 1), (0, 2), (1, 0), (1, 1)]),
    "crook": (3, [(0, 0), (1, 0), (2, 0), (2, 1)]),
    "flag": (3, [(0, 0), (0, 1), (1, 0), (1, 1), (2, 0)]),
    "cup": (3, [(0, 0), (0, 2), (1, 0), (1, 1), (1, 2)]),
}
CLEAR_PTS = {1: 100, 2: 300, 3: 600}
VEIN_PTS = 400
KEYS = {"j": "left", "l": "right", "k": "turn_cw", "i": "turn_ccw", "m": "drop1", "space": "slam",
        "p": "pause", "r": "restart", "return": "start", "kp_enter": "start"}

ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, default=1)
ap.add_argument("--log")
args = ap.parse_args()
logfile = open(args.log, "w") if args.log else None
S = {"run": 0}


def emit(obj):
    obj = {"t": round(time.monotonic() * 1000, 1), "run": S["run"], **obj}
    line = json.dumps(obj, separators=(",", ":"))
    print(line, flush=True)
    if logfile:
        logfile.write(line + "\n")
        logfile.flush()


root = tk.Tk()
root.title(TITLE)
root.geometry(f"{W}x{H}+60+40")
root.resizable(False, False)
cv = tk.Canvas(root, width=W, height=H, bg=BG, highlightthickness=0, borderwidth=0)
cv.pack()

# static frame
cv.create_rectangle(BX - 4, BY - 4, BX + COLS * CELL + 4, BY + ROWS * CELL + 4, outline="#5a4a78", width=3)
cv.create_text(BX, 30, anchor="w", text="STRATAFALL", fill="#e8a33d", font=("DejaVu Sans", 22, "bold"))
cells = [[cv.create_rectangle(BX + c * CELL, BY + r * CELL, BX + (c + 1) * CELL, BY + (r + 1) * CELL,
                              fill=WELL, outline=GRID) for c in range(COLS)] for r in range(ROWS)]
ghost = [cv.create_rectangle(0, 0, 0, 0, outline="#6d5f8a", width=2, state="hidden") for _ in range(5)]
PX = BX + COLS * CELL + 40               # side panel x
labels = {}
for i, name in enumerate(("SCORE", "LINES", "DEPTH")):
    y = BY + 10 + i * 80
    cv.create_text(PX, y, anchor="w", text=name, fill=DIM, font=("DejaVu Sans", 13, "bold"))
    labels[name] = cv.create_text(PX, y + 30, anchor="w", text="0", fill=INK, font=("DejaVu Sans", 22, "bold"))
cv.create_text(PX, BY + 260, anchor="w", text="NEXT", fill=DIM, font=("DejaVu Sans", 13, "bold"))
NX, NY, NC = PX, BY + 280, 26
cv.create_rectangle(NX - 6, NY - 6, NX + 4 * NC + 6, NY + 4 * NC + 6, outline="#5a4a78", width=2)
next_cells = [[cv.create_rectangle(NX + c * NC, NY + r * NC, NX + (c + 1) * NC, NY + (r + 1) * NC,
                                   fill=BG, outline="") for c in range(4)] for r in range(4)]
popup = cv.create_text(PX, BY + 460, anchor="w", text="", fill="#ffd27a", font=("DejaVu Sans", 16, "bold"))
cv.create_text(PX, BY + ROWS * CELL - 10, anchor="w", text="P: pause / help", fill=DIM, font=("DejaVu Sans", 11))
overlay_bg = cv.create_rectangle(20, 50, W - 20, H - 20, fill="#120d1b", outline="#e8a33d", width=3, state="hidden")
overlay_txt = cv.create_text(W // 2, H // 2, text="", fill=INK, font=("DejaVu Sans", 15), justify="center",
                             state="hidden")

HELP = ("J   shift left\n"
        "L   shift right\n"
        "K   turn clockwise\n"
        "I   turn counter-clockwise\n"
        "M   nudge down one row\n"
        "SPACE   slam to the bottom\n"
        "P   pause / resume\n\n"
        "Fill a row edge to edge to clear it.\n"
        "A cleared row made of ONE mineral colour\n"
        "is a VEIN: big bonus points.\n"
        "Pieces fall faster the deeper you dig.")


def show_overlay(text):
    cv.itemconfig(overlay_bg, state="normal")
    cv.itemconfig(overlay_txt, state="normal", text=text)
    cv.tag_raise(overlay_bg)
    cv.tag_raise(overlay_txt)


def hide_overlay():
    cv.itemconfig(overlay_bg, state="hidden")
    cv.itemconfig(overlay_txt, state="hidden")


def set_screen(name):
    S["screen"] = name
    emit({"ev": "screen", "screen": name})
    if name == "title":
        show_overlay("S T R A T A F A L L\n\ndig down through the layers\n\n" + HELP + "\n\nPress ENTER to begin")
    elif name == "paused":
        show_overlay("PAUSED\n\n" + HELP + "\n\nPress P to resume")
    elif name == "over":
        show_overlay(f"THE QUARRY IS FULL\n\nScore  {S['score']}\nLines  {S['lines']}\nDepth  {S['level']}"
                     "\n\nPress R to dig again")
    else:
        hide_overlay()


def piece_cells(p, r=None, c=None, rot=None):
    r = p["r"] if r is None else r
    c = p["c"] if c is None else c
    return [(c + dc, r + dr) for dr, dc in (p["cells"] if rot is None else rot)]


def fits(cl):
    return all(0 <= x < COLS and 0 <= y < ROWS and S["board"][y][x] is None for x, y in cl)


def new_draw():
    if not S["bag"]:
        S["bag"] = list(SHAPES)
        S["rng"].shuffle(S["bag"])
    return S["bag"].pop(), S["rng"].choice(list(MINERALS))


def level_of():
    return 1 + max(S["lines"] // 6, int(S["play_time"] // 40))


def interval():
    return max(70, int(750 * 0.85 ** (S["level"] - 1)))


def spawn():
    kind, mineral = S["next"]
    S["next"] = new_draw()
    n, shape = SHAPES[kind]
    S["pid"] += 1
    p = {"id": S["pid"], "type": kind, "mineral": mineral, "n": n, "cells": list(shape), "r": 0,
         "c": (COLS - n) // 2}
    S["piece"] = p
    cl = piece_cells(p)
    emit({"ev": "spawn", "id": p["id"], "type": kind, "mineral": mineral, "cells": cl,
          "next": S["next"][0], "next_mineral": S["next"][1]})
    S["fall_acc"] = 0.0
    if not fits(cl):
        S["piece"] = None
        emit({"ev": "over", "score": S["score"], "lines": S["lines"], "level": S["level"], "pieces": S["pid"]})
        set_screen("over")
    draw()


def lock(how):
    p = S["piece"]
    cl = piece_cells(p)
    for x, y in cl:
        S["board"][y][x] = p["mineral"]
    S["piece"] = None
    emit({"ev": "lock", "id": p["id"], "type": p["type"], "mineral": p["mineral"], "cells": cl, "how": how,
          "score": S["score"]})
    full = [y for y in range(ROWS) if all(v is not None for v in S["board"][y])]
    if full:
        veins = [y for y in full if len(set(S["board"][y])) == 1]
        pts = (CLEAR_PTS[len(full)] + VEIN_PTS * len(veins)) * S["level"]
        S["board"] = [[None] * COLS for _ in full] + [row for y, row in enumerate(S["board"]) if y not in full]
        S["lines"] += len(full)
        S["score"] += pts
        emit({"ev": "clear", "rows": full, "count": len(full), "veins": len(veins), "points": pts,
              "lines": S["lines"], "score": S["score"], "level": S["level"]})
        msg = f"+{pts}"
        if veins:
            msg = f"VEIN x{len(veins)}!\n+{pts}"
        cv.itemconfig(popup, text=msg)
        S["popup_until"] = time.monotonic() + 1.5
        check_level()
    spawn()


def check_level():
    lv = level_of()
    if lv != S["level"]:
        S["level"] = lv
        emit({"ev": "level", "level": lv, "interval_ms": interval()})


def try_move(dc, dr):
    p = S["piece"]
    if p and fits(piece_cells(p, p["r"] + dr, p["c"] + dc)):
        p["r"] += dr
        p["c"] += dc
        return True
    return False


def try_turn(cw):
    p = S["piece"]
    if not p:
        return False
    n = p["n"]
    rot = [(dc, n - 1 - dr) if cw else (n - 1 - dc, dr) for dr, dc in p["cells"]]
    for dc, dr in ((0, 0), (-1, 0), (1, 0), (-2, 0), (2, 0), (0, -1)):
        if fits(piece_cells(p, p["r"] + dr, p["c"] + dc, rot)):
            p["cells"], p["r"], p["c"] = rot, p["r"] + dr, p["c"] + dc
            return True
    return False


def gravity_step():
    if not try_move(0, 1):
        lock("fall")


def act(a):
    scr = S["screen"]
    if scr == "title":
        if a == "start":
            set_screen("play")
            return True
        return False
    if scr == "over":
        if a in ("restart", "start"):
            restart()
            return True
        return False
    if scr == "paused":
        if a == "pause":
            set_screen("play")
            return True
        if a == "restart":
            restart()
            return True
        return False
    # play
    if a == "pause":
        set_screen("paused")
        return True
    if not S["piece"]:
        return False
    ok = False
    if a == "left":
        ok = try_move(-1, 0)
    elif a == "right":
        ok = try_move(1, 0)
    elif a == "turn_cw":
        ok = try_turn(True)
    elif a == "turn_ccw":
        ok = try_turn(False)
    elif a == "drop1":
        ok = try_move(0, 1)
        if ok:
            S["score"] += 1
            S["fall_acc"] = 0.0
        else:
            lock("fall")
            ok = True
    elif a == "slam":
        rows = 0
        while try_move(0, 1):
            rows += 1
        S["score"] += 2 * rows
        lock("slam")
        ok = True
    if S["screen"] == "play":
        draw()
    return ok


def on_key(e, down):
    k = (e.keysym or "").lower()
    a = KEYS.get(k)
    ok = act(a) if (down and a) else False
    emit({"ev": "key", "k": e.keysym, "down": down, "screen": S["screen"], "act": a if down else None, "ok": ok})


def draw():
    b = S["board"]
    for y in range(ROWS):
        for x in range(COLS):
            m = b[y][x]
            cv.itemconfig(cells[y][x], fill=MINERALS[m][0] if m else WELL, outline=MINERALS[m][1] if m else GRID)
    for g in ghost:
        cv.itemconfig(g, state="hidden")
    p = S["piece"]
    if p:
        gr = p["r"]
        while fits(piece_cells(p, gr + 1)):
            gr += 1
        for g, (x, y) in zip(ghost, piece_cells(p, gr)):
            cv.coords(g, BX + x * CELL + 3, BY + y * CELL + 3, BX + (x + 1) * CELL - 3, BY + (y + 1) * CELL - 3)
            cv.itemconfig(g, state="normal")
        fill, edge = MINERALS[p["mineral"]]
        for x, y in piece_cells(p):
            cv.itemconfig(cells[y][x], fill=fill, outline=edge)
    for r in range(4):
        for c in range(4):
            cv.itemconfig(next_cells[r][c], fill=BG, outline="")
    kind, mineral = S["next"]
    n, shape = SHAPES[kind]
    off = (4 - n) // 2
    for dr, dc in shape:
        cv.itemconfig(next_cells[dr + off][dc + off], fill=MINERALS[mineral][0], outline=MINERALS[mineral][1])
    cv.itemconfig(labels["SCORE"], text=str(S["score"]))
    cv.itemconfig(labels["LINES"], text=str(S["lines"]))
    cv.itemconfig(labels["DEPTH"], text=str(S["level"]))


def reset_state():
    S.update(board=[[None] * COLS for _ in range(ROWS)], rng=random.Random(args.seed), bag=[], piece=None,
             score=0, lines=0, level=1, pid=0, play_time=0.0, fall_acc=0.0, popup_until=0.0)
    S["next"] = new_draw()
    cv.itemconfig(popup, text="")


def restart():
    S["run"] += 1
    emit({"ev": "restart"})
    reset_state()
    set_screen("play")
    spawn()


def tick():
    now = time.monotonic()
    dt = now - S["last"]
    S["last"] = now
    if S["screen"] == "play" and S["piece"]:
        S["play_time"] += dt
        check_level()
        S["fall_acc"] += dt * 1000
        if S["fall_acc"] >= interval():
            S["fall_acc"] = 0.0
            gravity_step()
            if S["screen"] == "play":
                draw()
    if S["popup_until"] and now > S["popup_until"]:
        cv.itemconfig(popup, text="")
        S["popup_until"] = 0.0
    root.after(16, tick)


def up():
    root.update_idletasks()
    emit({"ev": "up", "title": TITLE, "seed": args.seed, "board": [COLS, ROWS], "cell": CELL,
          "board_origin": [BX, BY], "win": [root.winfo_rootx(), root.winfo_rooty()], "size": [W, H]})
    root.focus_force()


root.bind_all("<KeyPress>", lambda e: on_key(e, True))
root.bind_all("<Alt-KeyPress>", lambda e: on_key(e, True))   # a stuck Alt must not route keys to menus
root.bind_all("<KeyRelease>", lambda e: on_key(e, False))
reset_state()
S["screen"] = "title"
spawn()                                  # first piece waits at the top until the game starts
set_screen("title")
S["last"] = time.monotonic()
root.after(100, up)
root.after(16, tick)
root.mainloop()
