"""End-to-end game-mode test over MCP stdio, entirely on a sandbox X display (nothing touches your
desktop). Launches tests/game_app.py (seeded, so every run sees the same obstacles and coins) and:
  1. smoke: held Left/Right and Space through input(), checked in the game's own log;
  2. freeze: pause the game, check the logged screen coordinates against real pixels of the sandbox
     screen (blue player, red obstacles, yellow coins);
  3. with the track tool: learn sprites by colour and by template, track(look) vs ground truth, frozen
     and while the game moves;
  4. with the play tool: dodge/collect rules for 20 s, then a do-nothing baseline run with the same seed;
     reports score, hits, coins, fps, and reaction latency (game log: obstacle enters the danger zone ->
     Space keydown).
Without the track/play tools (not built yet) it runs steps 1-2 and the baseline twice (determinism).

Run: .venv/bin/python tests/e2e_game.py [--seed 7] [--duration 20]
"""
import argparse
import asyncio
import json
import os
import re
import statistics
import sys
import tempfile
import time

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, default=7)
ap.add_argument("--duration", type=float, default=20)
ARGS = ap.parse_args()

RULES = {"rules": [
    # Shield (0.3 s per Space) while ANY obstacle is near, above or beside us, not just the nearest one.
    {"if": "any(enemy, abs(enemy.dx) < 60 and enemy.dy > -120 and enemy.dy < 40)", "tap": "space",
     "cooldown_ms": 120},
    # Chase the nearest coin still above us; "move" rules: only the first true one acts.
    {"if": "nearest(coin, coin.dy < 20 and coin.dy > -300).dx > 12", "hold": "Right", "group": "move"},
    {"if": "nearest(coin, coin.dy < 20 and coin.dy > -300).dx < -12", "hold": "Left", "group": "move"},
], "duration_s": ARGS.duration + 1, "fps": 60}


def text_of(res) -> str:
    return "\n".join(getattr(c, "text", f"<{c.type}>") for c in res.content)


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else float("nan")


def load(path):
    """Game log -> list of dicts, each with "_run" (the run it belongs to)."""
    out, run = [], 1
    with open(path) as f:
        for line in f:
            if not line.startswith("{") or not line.endswith("}\n"):
                continue
            e = json.loads(line)
            if e.get("ev") == "reset":
                run = e["run"]
            e["_run"] = run
            out.append(e)
    return out


def frames_of(recs, run):
    return [e for e in recs if e["_run"] == run and "player" in e]


def kind_truth(fr, kind):
    """Object centres of a kind in a frame record (screen px). Kinds: player enemy coin."""
    if kind == "player":
        return [fr["player"]]
    return [o[1:] for o in fr["obstacles" if kind == "enemy" else "coins"]]


def kind_of(name):
    for k in ("player", "enemy", "coin"):
        if name.startswith(k):
            return k


def inside(p, win, size, m):
    return win[0] + m <= p[0] <= win[0] + size[0] - m and win[1] + m <= p[1] <= win[1] + size[1] - m


def parse_look(out):
    return [(m[0], int(m[1]), int(m[2]), int(m[3])) for m in
            re.findall(r"([A-Za-z_]\w*)#(\d+)\s+(-?\d+),(-?\d+)", out)]


def score_look(dets, truth_frames, up):
    """Per detection: distance to the nearest same-kind truth object in any of truth_frames (a bracket of
    frames around the look). Returns (errors, false_detections, missed, visible_truth)."""
    errs, false = [], 0
    for name, _, x, y in dets:
        k = kind_of(name)
        if not k:
            continue
        best = min(((x - tx) ** 2 + (y - ty) ** 2) ** .5 for fr in truth_frames for tx, ty in kind_truth(fr, k)) \
            if any(kind_truth(fr, k) for fr in truth_frames) else None
        if best is None or best > 25:
            false += 1
        else:
            errs.append(best)
    fr = truth_frames[len(truth_frames) // 2]
    vis = [(k, p) for k in ("player", "enemy", "coin") for p in kind_truth(fr, k) if inside(p, up["win"], up["size"], 12)]
    return errs, false, vis


def reaction(recs, run):
    """Reaction latency from the game's own log: danger entry -> first Space keydown before the obstacle
    resolved (hit/block) or 0.6 s passed."""
    ev = [e for e in recs if e["_run"] == run]
    spaces = [e["t"] for e in ev if e.get("ev") == "key" and e["k"] == "space" and e["down"]]
    done = {e["id"]: (e["ev"], e["t"]) for e in ev if e.get("ev") in ("hit", "block")}
    fr = frames_of(recs, run)
    lat, outcome = [], {"hit": 0, "block": 0, "dodged": 0}
    pre = 0
    for d in (e for e in ev if e.get("ev") == "danger"):
        res, t_res = done.get(d["id"], ("dodged", d["t"] + 600))
        outcome[res] += 1
        near = min(fr, key=lambda f: abs(f["t"] - d["t"]))
        if near["shield"]:
            pre += 1
            continue
        s = next((t for t in spaces if d["t"] <= t <= min(t_res, d["t"] + 600)), None)
        if s is not None:
            lat.append(s - d["t"])
    return lat, outcome, pre


def hit_sides(recs, run, up):
    """Hits by where the obstacle came from: 'top' (it fell on us) or 'side' (we, or it, came in from the
    side: in the frame before the hit it already overlapped us vertically)."""
    ev = [e for e in recs if e["_run"] == run]
    reach = (up["player_size"] + up["obstacle_size"]) / 2
    out = {"top": 0, "side": 0}
    last = {}  # obstacle id -> (its y, player y) in the latest frame
    for e in ev:
        if "player" in e:
            for i, _, y in e["obstacles"]:
                last[i] = (y, e["player"][1])
        elif e.get("ev") == "hit" and e["id"] in last:
            y, py = last[e["id"]]
            out["side" if abs(y - py) < reach else "top"] += 1
    return out


def summary(recs, run):
    end = next((e for e in recs if e["_run"] == run and e.get("ev") == "end"), None)
    fr = [f for f in frames_of(recs, run) if not f["paused"]]
    dts = [b["t"] - a["t"] for a, b in zip(fr, fr[1:])]
    return end, dts


async def main():
    tmp = tempfile.mkdtemp(prefix="e2e_game_")
    logp = os.path.join(tmp, "game.jsonl")
    env = {**os.environ, "PYTHONPATH": os.path.join(HERE, "..", "src")}
    params = StdioServerParameters(command=sys.executable, args=["-m", "deskpilot.server"], env=env)
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        tools = {t.name for t in (await s.list_tools()).tools}
        has_track, has_play = "track" in tools, "play" in tools
        print(f"tools: track={has_track} play={has_play}" + ("" if has_track and has_play else
              "  -> running the available parts (game checks + baseline only)"))

        async def call(tool_name, quiet=False, **kw):
            res = await s.call_tool(tool_name, kw)
            out = text_of(res)
            if res.is_error:
                raise RuntimeError(f"{tool_name} error: {out}")
            if not quiet:
                print(f"{tool_name}: {out[:300]}")
            return out

        async def until(cond, timeout, what):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                v = cond(load(logp))
                if v:
                    return v
                await asyncio.sleep(0.05)
            raise AssertionError(f"timed out waiting for {what}")

        async def key(win, keys, hold_ms=None):
            kw = {"hold_ms": hold_ms} if hold_ms else {}
            await call("input", action="key", keys=keys, window=win, quiet=True, **kw)

        try:
            await call("display", action="sandbox", size="800x600")
            out = await call("window", action="launch", target=(
                f"{sys.executable} {HERE}/game_app.py --seed {ARGS.seed} --duration {ARGS.duration} --log {logp}"))
            pid = int(re.search(r"pid (\d+)", out).group(1))
            win = f"pid:{pid}"
            await call("wait", until="title", text="deskpilot game", window=win, timeout=10)
            up = (await until(lambda L: [e for e in L if e.get("ev") == "up"], 5, "game 'up' event"))[0]
            wm = re.search(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", out)
            print(f"game up: window root {up['win']} size {up['size']}; deskpilot sees window at +{wm[3]}+{wm[4]}")
            assert [int(wm[3]), int(wm[4])] == up["win"], "logged window position differs from the real one"
            st = await call("display", action="status", quiet=True)
            sandbox = re.search(r"sandbox (:\d+)", st).group(1)
            from Xlib import X, display as xdisplay

            def pixel(x, y):
                d = xdisplay.Display(sandbox)
                try:
                    b = d.screen().root.get_image(x, y, 1, 1, X.ZPixmap, 0xFFFFFFFF).data
                finally:
                    d.close()
                return b[2], b[1], b[0]  # r, g, b

            # ---- 1. smoke: held keys and Space reach the game --------------------------------------------
            await key(win, "p")  # run 1 starts paused
            await key(win, "Right", hold_ms=400)
            await key(win, "space")
            await key(win, "Left", hold_ms=400)
            await key(win, "p")
            L = await until(lambda L: len([e for e in L if e.get("ev") == "key" and e["k"] == "Left" and not e["down"]]) and L,
                            5, "Left release")
            keys = [e for e in L if e.get("ev") == "key" and e["_run"] == 1]
            holds = {k: next(u["t"] for u in keys if u["k"] == k and not u["down"]) - next(d["t"] for d in keys if d["k"] == k and d["down"])
                     for k in ("Right", "Left")}
            fr1 = [f for f in frames_of(L, 1) if not f["paused"]]
            xs = [f["rel"]["player"][0] for f in fr1]
            print(f"smoke: Right held {holds['Right']:.0f} ms, Left {holds['Left']:.0f} ms; player x range "
                  f"{min(xs)}..{max(xs)} (start {xs[0]}); shield frames {sum(f['shield'] for f in fr1)}; "
                  f"{len(fr1)} frames")
            assert max(xs) - xs[0] > 80 and abs(xs[-1] - xs[0]) < 60, "player did not move right then back left"
            assert any(f["shield"] for f in fr1), "Space did not raise the shield"
            assert all(f["player"][0] - f["win"][0] == f["rel"]["player"][0] for f in fr1), "screen != rel + win"

            # ---- 2. freeze: logged coordinates vs real pixels --------------------------------------------
            await key(win, "r")
            await key(win, "p")
            run = 2
            await until(lambda L: any(f["obstacles"] and f["coins"] and f["obstacles"][0][2] > 40 and f["coins"][0][2] > 40
                                      for f in frames_of(L, run)), 6, "an obstacle and a coin on screen")
            await key(win, "p")
            L = await until(lambda L: [f for f in frames_of(L, run) if f["paused"]][-1:] and L, 3, "a paused frame")
            await asyncio.sleep(0.2)
            frz = [f for f in frames_of(load(logp), run) if f["paused"]][-1]
            bad = []
            for kind, want in (("player", (32, 96, 255)), ("enemy", (224, 32, 32)), ("coin", (255, 216, 0))):
                for x, y in kind_truth(frz, kind):
                    if inside((x, y), up["win"], up["size"], 6):
                        got = pixel(x, y)
                        if max(abs(a - b) for a, b in zip(got, want)) > 12:
                            bad.append((kind, (x, y), got))
            print(f"freeze: {len(frz['obstacles'])} obstacles, {len(frz['coins'])} coins; pixel check at logged "
                  f"coordinates: {'OK' if not bad else bad}")
            assert not bad, bad

            if has_track:
                await tracking(call, s, win, frz, up, logp, key, run)

            # ---- 3. runs: play (if available) and baseline -----------------------------------------------
            results = {}

            async def game_run(label, runner):
                nonlocal run
                await key(win, "r")
                run += 1
                await key(win, "p")
                if runner:
                    await runner()
                L = await until(lambda L: any(e.get("ev") == "end" and e["_run"] == run for e in L) and L,
                                ARGS.duration + 25, f"end of run {run}")
                results[label] = (run, L)

            if has_play:
                async def play():
                    res = await s.call_tool("play", {"window": win, "rules": json.dumps(RULES), "duration_s": RULES["duration_s"]})
                    print("play:", text_of(res)[:1500], "(error)" if res.is_error else "")
                await game_run("play", play)
            await game_run("baseline", None)
            if not has_play:
                await game_run("baseline2", None)

            # ---- report ----------------------------------------------------------------------------------
            print(f"\nseed {ARGS.seed}, {ARGS.duration:.0f} s game time")
            print(f"{'run':<10}{'score':>6}{'hits':>6}{'coins':>6}{'blocked':>8}{'fps':>7}{'frame ms p50/p95/max':>24}")
            for label, (n, L) in results.items():
                end, dts = summary(L, n)
                print(f"{label:<10}{end['score']:>6}{end['hits']:>6}{end['got']:>6}{end['blocked']:>8}{end['fps']:>7}"
                      f"{statistics.median(dts):>11.1f}/{pct(dts, .95):.1f}/{max(dts):.1f}")
                lat, outcome, pre = reaction(L, n)
                print(f"   hits from {hit_sides(L, n, up)}; danger entries: {outcome} (already shielded: {pre}); "
                      f"reaction latency Space after "
                      f"danger entry, n={len(lat)}: " + (f"p50 {pct(lat, .5):.0f} ms, p95 {pct(lat, .95):.0f} ms" if lat else "n/a"))
            sp = lambda L, n: [(e["id"], e["kind"], e["x"], e["v"]) for e in L if e.get("ev") == "spawn" and e["_run"] == n]  # noqa: E731
            labels = list(results)
            a, b = results[labels[0]], results[labels[1] if len(labels) > 1 else labels[0]]
            assert sp(a[1], a[0]) == sp(b[1], b[0]) and sp(a[1], a[0]), "same seed gave different spawns"
            print(f"same seed -> identical spawn sequence in runs {labels[:2]}: OK ({len(sp(a[1], a[0]))} spawns)")
            if "play" in results:
                p, bl = summary(results['play'][1], results['play'][0])[0], summary(results['baseline'][1], results['baseline'][0])[0]
                print(f"play vs baseline: score {p['score']} vs {bl['score']}, hits {p['hits']} vs {bl['hits']}, "
                      f"coins {p['got']} vs {bl['got']}")
            else:
                e1, e2 = (summary(v[1], v[0])[0] for v in list(results.values())[:2])
                assert abs(e1["hits"] - e2["hits"]) <= 1 and abs(e1["got"] - e2["got"]) <= 1, (e1, e2)
            await call("process", action="kill", pid=pid)
        finally:
            await call("display", action="stop")
        print("PASS")


async def tracking(call, s, win, frz, up, logp, key, run):
    """track(learn) by colour and template from the frozen frame, then look vs ground truth."""
    ob, co, pl = frz["obstacles"][0][1:], frz["coins"][0][1:], frz["player"]
    colors = {"player": (32, 96, 255), "enemy": (224, 32, 32), "coin": (255, 216, 0)}
    for name, rgb in colors.items():
        tried = []
        for fmt in ("#%02x%02x%02x", "%d,%d,%d", "%02x%02x%02x"):
            val = fmt % rgb
            res = await s.call_tool("track", {"action": "learn", "window": win, "name": name, "color": val, "tol": 30})
            if not res.is_error:
                print(f"track learn {name} color={val}: {text_of(res)[:200]}")
                break
            tried.append(text_of(res)[:120])
        else:
            raise AssertionError(f"track learn colour {name} failed: {tried}")
    for name, (x, y), d in (("enemy_t", ob, 30), ("coin_t", co, 22), ("player_t", pl, 36)):
        region = f"{x - d // 2},{y - d // 2},{d},{d}"
        print(f"track learn {name} region={region}: ", end="")
        await call("track", action="learn", window=win, name=name, region=region)
    await call("track", action="list", window=win)

    def report(label, errs, false, missed, n):
        print(f"{label}: {n} looks, {len(errs)} matched, {false} false, {missed} missed; position error px "
              f"median {statistics.median(errs):.1f} max {max(errs):.1f}" if errs else f"{label}: no matches ({false} false, {missed} missed)")

    # Frozen: exact truth.
    out = await call("track", action="look", window=win)
    errs, false, vis = score_look(parse_look(out), [frz], up)
    dets = parse_look(out)
    missed = sum(1 for k, p in vis if not any(kind_of(n) == k and abs(x - p[0]) < 25 and abs(y - p[1]) < 25
                                              for n, _, x, y in dets))
    report("frozen look", errs, false, missed, 1)
    # Moving: bracket each look with the game's own frames.
    await key(win, "p")
    errs, false, missed, n = [], 0, 0, 12
    wall = []
    for _ in range(n):
        t0 = time.monotonic() * 1000
        out = await call("track", action="look", window=win, quiet=True)
        t1 = time.monotonic() * 1000
        wall.append(t1 - t0)
        await asyncio.sleep(0.05)
        fr = [f for f in frames_of(load(logp), run) if t0 - 20 <= f["t"] <= t1 and not f["paused"]]
        if not fr:
            continue
        e, f, vis = score_look(parse_look(out), fr, up)
        errs += e
        false += f
        missed += sum(1 for k, p in vis if not any(kind_of(nm) == k and abs(x - p[0]) < 40 and abs(y - p[1]) < 40
                                                 for nm, _, x, y in parse_look(out)))
    report("moving look (truth = nearest object in any game frame during the call)", errs, false, missed, n)
    print(f"track(look) wall time p50 {pct(wall, .5):.0f} ms p95 {pct(wall, .95):.0f} ms")
    await key(win, "p")


asyncio.run(main())
