"""Live test of say() and pin() over MCP stdio, entirely on a sandbox X display (nothing touches your
desktop). Ground truth is read straight from the sandbox X server with python-xlib (not through
deskpilot), so it sees the overlay; deskpilot's own screenshot()/read_screen() must not.

Checks: 1 shapes visible raw / invisible to deskpilot (+ OCR under a pin, overlay windows unmanaged);
2 click-through; 3 hover X button closes a pin and the next result says so; 4 pin follows its window and
reports window_gone; 5 say bubble visible then gone, never in deskpilot shots; 6 hidden() overhead.

Run: .venv/bin/python tests/e2e_pins.py     (prints PASS/FAIL per check, exits 1 on any FAIL)
"""
import asyncio
import base64
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time

import numpy as np
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from PIL import Image
from Xlib import X, display as xdisplay

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("E2E_PINS_OUT", "/tmp/claude-1000/s/535331782024/scratchpad")
os.makedirs(OUT, exist_ok=True)
ACCENT = (217, 119, 87)
DARK = (31, 30, 29)
# Window origin on the sandbox screen (no window manager: exact) and the widgets inside it.
WIN = (100, 100, 520, 320)
BTN = (160, 160, 200, 60)      # Target button, screen coords
LABEL = (160, 300, 300, 50)    # "Quantum ledger" label, screen coords (generous)

results: list[tuple[str, bool, str]] = []


def text_of(res) -> str:
    return "\n".join(getattr(c, "text", f"<{c.type}>") for c in res.content)


class Raw:
    """Raw grabs of the sandbox, never through deskpilot."""

    def __init__(self, name):
        self.d = xdisplay.Display(name)
        self.root = self.d.screen().root
        g = self.root.get_geometry()
        self.w, self.h = g.width, g.height

    def grab(self, rect=None) -> np.ndarray:
        x, y, w, h = rect or (0, 0, self.w, self.h)
        raw = self.root.get_image(x, y, w, h, X.ZPixmap, 0xFFFFFFFF)
        a = np.frombuffer(raw.data, dtype=np.uint8).reshape(h, w, 4)
        return a[:, :, [2, 1, 0]].copy()  # BGRX -> RGB

    def pin_windows(self):
        """Mapped top-level windows of class deskpilot-pin: [(x, y, w, h)]."""
        out = []
        for c in self.root.query_tree().children:
            try:
                cls = c.get_wm_class()
                at = c.get_attributes()
                if cls and "deskpilot-pin" in cls and at.map_state == X.IsViewable:
                    g = c.get_geometry()
                    out.append((g.x, g.y, g.width, g.height))
            except Exception:
                pass
        return out


def near(img, color, tol):
    return (np.abs(img.astype(int) - np.array(color)).max(axis=2) <= tol)


def overlay_px(img):
    return int((near(img, ACCENT, 12) | near(img, DARK, 1)).sum())


def orange_px(img):  # tolerant of JPEG
    r, g, b = (img[:, :, i].astype(int) for i in range(3))
    return int(((r > 170) & (r - b > 90) & (r - g > 40)).sum())


def save(name, img):
    p = os.path.join(OUT, f"e2e_pins_{name}.png")
    Image.fromarray(img).save(p)
    return p


async def main():
    env = {**os.environ, "PYTHONPATH": os.path.join(HERE, "..", "src")}
    env.pop("DESKPILOT_PINS", None)
    params = StdioServerParameters(command=sys.executable, args=["-m", "deskpilot.server"], env=env)
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()

        async def call(name, ok=True, **kw):
            res = await s.call_tool(name, kw)
            out = text_of(res)
            if res.is_error and ok:
                raise RuntimeError(f"{name} error: {out}")
            return res, out

        async def dp_shot(rect):
            """deskpilot's own screenshot of a screen rect -> RGB array (no scaling)."""
            res, _ = await call("screenshot", region="%d,%d,%d,%d" % rect, max_side=2000, quality=95)
            img = next(c for c in res.content if c.type == "image")
            return np.array(Image.open(io.BytesIO(base64.b64decode(img.data))).convert("RGB"))

        async def pin_add(**kw):
            _, out = await call("pin", action="add", **{k: v for k, v in kw.items() if v is not None})
            m = re.search(r"#(\d+)", out)
            assert m, out
            return int(m.group(1)), out

        async def clear_all():
            await call("pin", action="clear")
            await asyncio.sleep(0.5)

        async def check(name, fn):
            try:
                detail = await fn()
                results.append((name, True, detail or ""))
            except Exception as e:
                import traceback
                results.append((name, False, f"{type(e).__name__}: {e}"))
                traceback.print_exc()
            ok, det = results[-1][1], results[-1][2]
            print(f"{'PASS' if ok else 'FAIL'}  {name}  {det}", flush=True)

        pid = None
        logf = tempfile.mktemp(prefix="pinclicks_", suffix=".jsonl")
        try:
            await call("display", action="sandbox", size="1000x700")
            _, st = await call("display", action="status")
            raw = Raw(re.search(r"sandbox (:\d+)", st).group(1))
            sdisp = re.search(r"sandbox (:\d+)", st).group(1)
            _, out = await call("window", action="launch",
                                target=f"{sys.executable} {HERE}/pin_probe_app.py {logf}")
            pid = int(re.search(r"pid (\d+)", out).group(1))
            win = f"pid:{pid}"
            await call("wait", until="text", text="Quantum", window=win)
            await asyncio.sleep(0.5)

            base_raw = raw.grab()
            base_dp = await dp_shot((0, 0, raw.w, raw.h))
            bp = save("base_raw", base_raw)
            assert overlay_px(base_raw) < 20, f"app itself shows overlay-coloured pixels ({bp})"

            # ---- 1. shapes: visible raw, invisible to deskpilot -------------------------------------
            async def c1():
                notes, problems = [], []
                for shape, extra in [("circle", {}), ("box", {}), ("arrow", {}),
                                     ("note", {"text": "Press this"})]:
                    pid_, _ = await pin_add(shape=shape, at="s:%d,%d,%d,%d" % BTN, **extra)
                    await asyncio.sleep(0.7)
                    g = raw.grab()
                    n = overlay_px(g)
                    p = save(f"shape_{shape}", g)
                    assert n >= 150, f"{shape}: only {n} overlay pixels in raw grab ({p})"
                    dp = await dp_shot((0, 0, raw.w, raw.h))
                    o = orange_px(dp)
                    diff = int((np.abs(dp.astype(int) - base_dp.astype(int)).max(axis=2) > 40).sum())
                    save(f"shape_{shape}_dp", dp)
                    if o > 5:
                        problems.append(f"{shape}: {o} orange px in deskpilot screenshot")
                    if diff > 20:
                        problems.append(f"{shape}: deskpilot screenshot differs from baseline in {diff} px "
                                        f"(unmap exposed an unrepainted app? see {p} / e2e_pins_shape_{shape}_dp.png)")
                    notes.append(f"{shape}={n}px")
                    await call("pin", action="clear", id=pid_)
                    await asyncio.sleep(0.5)
                # OCR under a pin that sits on the text
                await pin_add(shape="box", at="s:%d,%d,%d,%d" % (160, 290, 300, 50), text="check")
                await asyncio.sleep(0.7)
                assert overlay_px(raw.grab((140, 270, 400, 120))) >= 100, "label pin not visible raw"
                assert raw.pin_windows(), "no mapped deskpilot-pin windows found on the sandbox display"
                _, txt = await call("read_screen", window=win)
                assert "Quantum" in txt and "ledger" in txt.lower(), f"OCR under pin lost text: {txt[:200]}"
                _, wl = await call("windows")
                assert "deskpilot-pin" not in wl, "overlay listed in windows()"
                assert not any("pin" in ln.lower() and "deskpilot" in ln.lower() for ln in wl.splitlines())
                await clear_all()
                assert not problems, "; ".join(problems)
                return " ".join(notes)
            await check("1 shapes visible raw, hidden from deskpilot, OCR intact", c1)

            # ---- 2. click-through --------------------------------------------------------------------
            async def c2():
                open(logf, "w").close()
                for shape in ("circle", "note"):
                    await pin_add(shape=shape, at="s:%d,%d,%d,%d" % BTN, text="x" if shape == "note" else None)
                    await asyncio.sleep(0.7)
                    cx, cy = BTN[0] + BTN[2] // 2, BTN[1] + BTN[3] // 2
                    subprocess.run(["xdotool", "mousemove", str(cx), str(cy), "click", "1"],
                                   env={**os.environ, "DISPLAY": sdisp}, check=True)
                    await asyncio.sleep(0.4)
                    await clear_all()
                ev = [json.loads(ln) for ln in open(logf) if ln.strip()]
                clicks = [e for e in ev if e["ev"] == "clicked"]
                assert len(clicks) == 2, f"expected 2 button clicks through pins, got {ev}"
                return f"{len(clicks)} clicks reached the app"
            await check("2 click-through", c2)

            # ---- 3. hover X closes a pin -------------------------------------------------------------
            async def c3():
                subprocess.run(["xdotool", "mousemove", "900", "650"], env={**os.environ, "DISPLAY": sdisp})
                pid_, _ = await pin_add(shape="box", at="s:%d,%d,%d,%d" % BTN)
                await asyncio.sleep(0.7)
                before = raw.pin_windows()
                subprocess.run(["xdotool", "mousemove", str(BTN[0] + 100), str(BTN[1] + 30)],
                               env={**os.environ, "DISPLAY": sdisp})
                await asyncio.sleep(0.6)
                after = raw.pin_windows()
                small = [p for p in after if p[2] <= 40 and p[3] <= 40 and p not in before]
                save("hover", raw.grab())
                assert small, f"no small X window appeared on hover: before={before} after={after}"
                x, y, ww, hh = small[0]
                subprocess.run(["xdotool", "mousemove", str(x + ww // 2), str(y + hh // 2), "click", "1"],
                               env={**os.environ, "DISPLAY": sdisp}, check=True)
                await asyncio.sleep(0.5)
                _, out = await call("pin", action="list")
                assert f"the user closed pin #{pid_}" in out, f"no close notice: {out!r}"
                await asyncio.sleep(0.4)
                g = raw.grab()
                assert overlay_px(g) < 20, f"pin still drawn after close ({save('after_close', g)})"
                return f"X window {small[0]}, notice seen"
            await check("3 hover X closes pin, next result says so", c3)
            await clear_all()
            subprocess.run(["xdotool", "mousemove", "900", "650"], env={**os.environ, "DISPLAY": sdisp})

            # ---- 4. follow + window_gone -------------------------------------------------------------
            async def c4():
                pid_, _ = await pin_add(shape="box", at="w:60,60,200,60", window=win)
                await asyncio.sleep(0.8)
                assert overlay_px(raw.grab((BTN[0] - 20, BTN[1] - 20, 240, 100))) >= 100, "pin not at start"
                await call("window", action="move", target=win, x=400, y=350)
                dx, dy = 300, 250
                moved = (BTN[0] + dx - 20, BTN[1] + dy - 20, 240, 100)
                ok = False
                for _ in range(20):
                    await asyncio.sleep(0.25)
                    if overlay_px(raw.grab(moved)) >= 100:
                        ok = True
                        break
                g = raw.grab()
                p = save("follow", g)
                assert ok, f"pin did not follow the moved window ({p})"
                assert overlay_px(raw.grab((BTN[0] - 20, BTN[1] - 20, 240, 100))) < 20, "pin also left at old spot"
                _, seen = await call("process", action="kill", pid=pid)
                seen += "\n"
                for _ in range(16):
                    _, out = await call("windows")
                    seen += out
                    if f"pin #{pid_} removed" in seen:
                        break
                    await asyncio.sleep(0.25)
                _, lst = await call("pin", action="list")
                assert f"pin #{pid_} removed: its window closed" in seen, \
                    f"no window_gone notice; pin list then: {lst!r}; last result {seen[-120:]!r}"
                await asyncio.sleep(0.3)
                assert overlay_px(raw.grab()) < 20, "pin still drawn after its window closed"
                return "moved with window, removed on close"
            await check("4 pin follows window, window_gone notice", c4)

            # relaunch the app for the remaining checks
            _, out = await call("window", action="launch",
                                target=f"{sys.executable} {HERE}/pin_probe_app.py {logf}")
            pid = int(re.search(r"pid (\d+)", out).group(1))
            win = f"pid:{pid}"
            await call("wait", until="text", text="Quantum", window=win)
            await asyncio.sleep(0.5)
            base_raw = raw.grab()
            base_dp = await dp_shot((0, 0, raw.w, raw.h))

            # ---- 5. say ------------------------------------------------------------------------------
            async def c5():
                t0 = time.monotonic()
                _, out = await call("say", text="Hello from Claude", seconds=3)
                await asyncio.sleep(0.6)
                g = raw.grab()
                n = int((np.abs(g.astype(int) - base_raw.astype(int)).max(axis=2) > 40).sum())
                p = save("say", g)
                assert n >= 500, f"bubble not visible in raw grab: {n} changed px ({p}); say said {out!r}"
                dp = await dp_shot((0, 0, raw.w, raw.h))
                d = int((np.abs(dp.astype(int) - base_dp.astype(int)).max(axis=2) > 40).sum())
                assert d <= 20, f"bubble leaked into deskpilot screenshot: {d} px"
                await asyncio.sleep(max(0, 3 + 0.5 - (time.monotonic() - t0)))
                await asyncio.sleep(0.4)  # fade-out margin
                g2 = raw.grab()
                n2 = int((np.abs(g2.astype(int) - base_raw.astype(int)).max(axis=2) > 40).sum())
                assert n2 <= 20, f"bubble still visible {time.monotonic() - t0:.1f}s after say: {n2} px ({save('say_late', g2)})"
                return f"visible {n} px, gone after seconds+0.5"
            await check("5 say bubble visible then gone, never in deskpilot shots", c5)

            # ---- 6. timing ---------------------------------------------------------------------------
            async def timed_shots(n=8):
                ts = []
                for _ in range(n):
                    await asyncio.sleep(0.7)  # let the overlay come back between shots
                    t = time.perf_counter()
                    await call("screenshot", window=win, max_side=800)
                    ts.append(time.perf_counter() - t)
                return sorted(ts)[len(ts) // 2]

            async def c6():
                await clear_all()
                m0 = await timed_shots()
                for shape in ("circle", "box", "note"):
                    await pin_add(shape=shape, at="s:%d,%d,%d,%d" % BTN, text="t" if shape == "note" else None)
                await asyncio.sleep(0.7)
                m1 = await timed_shots()
                over = (m1 - m0) * 1000
                msg = f"screenshot median {m0 * 1000:.0f} ms bare, {m1 * 1000:.0f} ms with pins: overhead {over:.0f} ms"
                assert over <= 100, msg
                code = "for _ in range(90):\n    api.frame()\n    api.wait(33)\nprint('DONE')"

                async def frames():
                    t = time.perf_counter()
                    _, o = await call("run", window=win, code=code, timeout_s=60)
                    assert "DONE" in o, o
                    return round(90 / (time.perf_counter() - t), 2)
                rates = {"bare": [], "pins": []}
                for _ in range(3):
                    await call("pin", action="clear")
                    await asyncio.sleep(0.5)
                    rates["bare"].append(await frames())
                    for shape in ("circle", "box", "note"):
                        await pin_add(shape=shape, at="s:%d,%d,%d,%d" % BTN, text="t" if shape == "note" else None)
                    await asyncio.sleep(0.7)
                    rates["pins"].append(await frames())
                b, p = sorted(rates["bare"])[1], sorted(rates["pins"])[1]  # medians of 3
                slow = (b - p) / b * 100
                msg += f"; run() frames/s bare {rates['bare']} pins {rates['pins']}: slowdown {slow:.1f}%"
                assert slow <= 5, msg
                t_back = time.perf_counter()
                n = 0
                while time.perf_counter() - t_back < 4 and n < 150:
                    await asyncio.sleep(0.2)
                    n = overlay_px(raw.grab())
                _, lst = await call("pin", action="list")
                late = ""
                if n < 150:
                    await asyncio.sleep(1.0)
                    late = f" (after a later pin('list') + 1 s: {overlay_px(raw.grab())} px)"
                msg += f"; pins back {time.perf_counter() - t_back:.1f}s after the loop"
                assert n >= 150, f"pins did not come back within 4 s after the run() frame loop{late} ({save('after_loop', raw.grab())}); list: {lst!r}"
                return msg
            await check("6 hidden() overhead and frame loop", c6)
        finally:
            try:
                if pid:
                    subprocess.run(["kill", str(pid)], stderr=subprocess.DEVNULL)
                await call("display", action="stop", ok=False)
            except Exception:
                pass
    bad = [n for n, ok, _ in results if not ok]
    print(f"\n{len(results) - len(bad)}/{len(results)} checks passed")
    sys.exit(1 if bad or len(results) < 6 else 0)


asyncio.run(main())
