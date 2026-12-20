"""Tiny original Tk game for tests/e2e_game.py (deskpilot game mode). Dodge red squares, catch yellow
circles. Blue player square at the bottom, moved by HELD Left/Right; Space = shield for 300 ms
(a cyan outline; red squares that touch it are destroyed). 60 fps. Score: coin +10, hit -10.

Keys: Left/Right (held), Space (shield), p = pause/resume, r = reset (same seed, paused).
Flags: --seed N, --duration S (game seconds, default 20), --autostart (run at once instead of paused),
--log FILE (also write every line to FILE).

Every line is JSON on stdout (flushed). "t" = time.monotonic() in ms (the same clock as the rig's),
"gt" = game seconds (frozen while paused). Coordinates are screen pixels (object centres); "rel" has
the same in window-relative pixels, "win" is the window's root position, so screen = rel + win.
  {"ev":"up", "wid", "win":[x,y], "size":[w,h], "player_size", "obstacle_size", "coin_d", "danger_gap",
   "seed", "duration"}
  one per frame: {"t","gt","f","run","paused","player":[x,y],"obstacles":[[id,x,y]..],"coins":[[id,x,y]..],
   "score","hits","got","shield","win":[x,y],"rel":{"player","obstacles","coins"}}
  {"ev":"key","k":"Left","down":true,"t"} (auto-repeat filtered)  {"ev":"spawn","id","kind","x","v","gt"}
  {"ev":"danger","id","gt"}  = a red square with a clear line to the player came within danger_gap px
  {"ev":"hit"|"block"|"coin","id"}  {"ev":"reset","run"}  {"ev":"end","run","score","hits","got",
   "blocked","frames","fps"}
Spawns come from the seed alone (pre-generated schedule on game time), so two runs with one seed see the
same obstacles and coins whatever the player does."""
import argparse
import json
import random
import sys
import time
import tkinter as tk

W, H = 480, 520
PS, OS, CD = 36, 30, 22          # player square, obstacle square, coin circle diameter
PLAYER_Y = H - 50
SPEED = 320                      # player px/s while a direction key is held
SHIELD_S = 0.3
DANGER_GAP = 90                  # px between the obstacle's bottom and the player's top
FRAME = 1 / 60
BG, BLUE, RED, YELLOW, CYAN = "#14181f", "#2060ff", "#e02020", "#ffd800", "#00e0e0"

ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, default=1)
ap.add_argument("--duration", type=float, default=20)
ap.add_argument("--autostart", action="store_true")
ap.add_argument("--log")
args = ap.parse_args()
logfile = open(args.log, "w") if args.log else None


def emit(obj):
    line = json.dumps(obj, separators=(",", ":"))
    print(line, flush=True)
    if logfile:
        logfile.write(line + "\n")
        logfile.flush()


def now_ms():
    return round(time.monotonic() * 1000, 1)


def schedule(seed, duration):
    """[(t, kind, x, v)] sorted by time: obstacles every .2-.4 s, coins every .6-1.2 s."""
    rng = random.Random(seed)
    out = []
    for kind, t, gap, vs in (("obstacle", 0.8, (0.2, 0.4), (220, 330)), ("coin", 1.0, (0.6, 1.2), (160, 240))):
        while t < duration + 1:
            out.append((round(t, 3), kind, round(rng.uniform(20, W - 20)), round(rng.uniform(*vs))))
            t += rng.uniform(*gap)
    return sorted(out)


root = tk.Tk()
root.title("deskpilot game")
root.geometry(f"{W}x{H}+40+40")
root.resizable(False, False)
cv = tk.Canvas(root, width=W, height=H, bg=BG, highlightthickness=0, borderwidth=0)
cv.pack()
player_item = cv.create_rectangle(0, 0, 0, 0, fill=BLUE, outline="")
shield_item = cv.create_rectangle(0, 0, 0, 0, outline=CYAN, width=3, state="hidden")
status_item = cv.create_text(W - 8, 8, anchor="ne", fill="#808890", font=("DejaVu Sans", 10), text="")

S = {}  # per-run state, see reset()
held = set()
pending_up = {}


def reset(run, running=False):
    for o in S.get("obj", []):
        cv.delete(o["item"])
    S.update(run=run, gt=0.0, px=W / 2, score=0, hits=0, got=0, blocked=0, frames=0, idx=0, nid=0,
             obj=[], shield_until=-1.0, running=running, ended=False,
             sched=schedule(args.seed, args.duration), wall0=None)
    emit({"ev": "reset", "run": run, "t": now_ms()})


def spawn(t, kind, x, v):
    S["nid"] += 1
    d = OS if kind == "obstacle" else CD
    item = (cv.create_rectangle if kind == "obstacle" else cv.create_oval)(
        0, 0, 0, 0, fill=RED if kind == "obstacle" else YELLOW, outline="")
    S["obj"].append(dict(id=S["nid"], kind=kind, x=x, v=v, t0=t, item=item, d=d, y=-d / 2, danger=False))
    emit({"ev": "spawn", "id": S["nid"], "kind": kind, "x": x, "v": v, "gt": round(t, 3), "t": now_ms()})


def step(dt):
    S["gt"] += dt
    gt = S["gt"]
    dirn = ("Right" in held) - ("Left" in held)
    S["px"] = min(W - PS / 2, max(PS / 2, S["px"] + dirn * SPEED * dt))
    while S["idx"] < len(S["sched"]) and S["sched"][S["idx"]][0] <= gt:
        spawn(*S["sched"][S["idx"]])
        S["idx"] += 1
    px, shield = S["px"], gt < S["shield_until"]
    for o in list(S["obj"]):
        o["y"] = -o["d"] / 2 + o["v"] * (gt - o["t0"])
        near = (PS + o["d"]) / 2
        overlap_x = abs(o["x"] - px) < near
        if overlap_x and abs(o["y"] - PLAYER_Y) < near:
            if o["kind"] == "coin":
                S["score"] += 10
                S["got"] += 1
                emit({"ev": "coin", "id": o["id"], "t": now_ms()})
            elif shield:
                S["blocked"] += 1
                emit({"ev": "block", "id": o["id"], "t": now_ms()})
            else:
                S["score"] -= 10
                S["hits"] += 1
                emit({"ev": "hit", "id": o["id"], "t": now_ms()})
            S["obj"].remove(o)
            cv.delete(o["item"])
        elif o["y"] - o["d"] / 2 > H:
            S["obj"].remove(o)
            cv.delete(o["item"])
        elif o["kind"] == "obstacle" and not o["danger"] and overlap_x \
                and 0 <= (PLAYER_Y - PS / 2) - (o["y"] + o["d"] / 2) <= DANGER_GAP:
            o["danger"] = True
            emit({"ev": "danger", "id": o["id"], "gt": round(gt, 3), "t": now_ms()})
    if gt >= args.duration:
        S["running"], S["ended"] = False, True


def draw():
    px = S["px"]
    cv.coords(player_item, px - PS / 2, PLAYER_Y - PS / 2, px + PS / 2, PLAYER_Y + PS / 2)
    on = S["gt"] < S["shield_until"]
    cv.coords(shield_item, px - PS / 2 - 7, PLAYER_Y - PS / 2 - 7, px + PS / 2 + 7, PLAYER_Y + PS / 2 + 7)
    cv.itemconfig(shield_item, state="normal" if on else "hidden")
    for o in S["obj"]:
        r = o["d"] / 2
        cv.coords(o["item"], o["x"] - r, o["y"] - r, o["x"] + r, o["y"] + r)
    cv.itemconfig(status_item, text=f"score {S['score']}  hits {S['hits']}" + ("  PAUSED" if not S["running"] else ""))
    return on


def frame_line(t, on):
    ox, oy = cv.winfo_rootx(), cv.winfo_rooty()
    pl = [round(S["px"]), PLAYER_Y]
    ob = [[o["id"], round(o["x"]), round(o["y"])] for o in S["obj"] if o["kind"] == "obstacle"]
    co = [[o["id"], round(o["x"]), round(o["y"])] for o in S["obj"] if o["kind"] == "coin"]
    shift = lambda p: [p[0] + ox, p[1] + oy]  # noqa: E731
    emit({"t": t, "gt": round(S["gt"], 4), "f": S["frames"], "run": S["run"], "paused": not S["running"],
          "player": shift(pl), "obstacles": [[i, *shift([x, y])] for i, x, y in ob],
          "coins": [[i, *shift([x, y])] for i, x, y in co], "score": S["score"], "hits": S["hits"],
          "got": S["got"], "shield": int(on), "win": [ox, oy],
          "rel": {"player": pl, "obstacles": ob, "coins": co}})


last = [time.monotonic()]


def tick():
    t0 = time.monotonic()
    dt = min(t0 - last[0], 0.05)
    last[0] = t0
    if S["running"]:
        if S["wall0"] is None:
            S["wall0"] = t0
        step(dt)
        S["frames"] += 1
    on = draw()
    if S["running"] or S["ended"] is False:
        frame_line(round(t0 * 1000, 1), on)
    if S["ended"] and S["wall0"] is not None:
        wall = time.monotonic() - S["wall0"]
        emit({"ev": "end", "run": S["run"], "score": S["score"], "hits": S["hits"], "got": S["got"],
              "blocked": S["blocked"], "frames": S["frames"], "fps": round(S["frames"] / wall, 1),
              "t": now_ms()})
        S["wall0"] = None
    nxt = tick.start + tick.n * FRAME
    tick.n += 1
    root.after(max(1, int((nxt - time.monotonic()) * 1000)), tick)


tick.start, tick.n = time.monotonic(), 1


def key_down(e):
    k = e.keysym
    if k in pending_up:
        root.after_cancel(pending_up.pop(k)[0])  # X auto-repeat: release+press pair, not a real release
        held.add(k)
        return
    if k in held:
        return
    held.add(k)
    emit({"ev": "key", "k": k, "down": True, "t": now_ms(), "gt": round(S["gt"], 4)})
    if k == "space" and S["running"]:
        S["shield_until"] = S["gt"] + SHIELD_S
    elif k == "p" and not S["ended"]:
        S["running"] = not S["running"]
        last[0] = time.monotonic()
    elif k == "r":
        reset(S["run"] + 1)


def key_up(e):
    k = e.keysym
    t = now_ms()

    def confirm():
        pending_up.pop(k, None)
        held.discard(k)
        emit({"ev": "key", "k": k, "down": False, "t": t, "gt": round(S["gt"], 4)})

    pending_up[k] = (root.after(4, confirm),)


root.bind_all("<KeyPress>", key_down)
root.bind_all("<KeyRelease>", key_up)
reset(1, args.autostart)


def up():
    emit({"ev": "up", "wid": root.winfo_id(), "win": [cv.winfo_rootx(), cv.winfo_rooty()], "size": [W, H],
          "player_size": PS, "obstacle_size": OS, "coin_d": CD, "danger_gap": DANGER_GAP,
          "seed": args.seed, "duration": args.duration, "t": now_ms()})
    tick()


root.after(100, up)
root.mainloop()
sys.exit(0)
