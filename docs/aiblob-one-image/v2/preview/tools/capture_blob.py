"""Capture aiblob's real behaviour in a disposable copy (static server and live server on free high ports).

usage: uv run --with playwright python capture_blob.py SCRATCH_AIBLOB_COPY OUT_DIR
"""
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

import capkit
from capkit import Term, shoot_term

APP = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
PORT, LPORT = 18790, 18791
HOME = os.path.expanduser("~")
SESSION = f"{HOME}/.claude/projects/-home-rontero-Documents-Projects-AIProjects-HarnessTools-aiblob-demo-app"
ENV = {"PATH": "/usr/bin:/bin", "HOME": HOME, "LANG": "C.UTF-8", "SESSION": SESSION}


def page_shot(br, url, png, keys=(), wait=1800, click=None):
    pg = br.new_page(viewport={"width": 1280, "height": 800}, device_scale_factor=2)
    pg.goto(url)
    pg.wait_for_timeout(wait)
    if click:
        pg.mouse.click(*click)
        pg.wait_for_timeout(1500)
    for k in keys:
        pg.keyboard.press(k)
        pg.wait_for_timeout(500)
    pg.screenshot(path=str(png))
    Path(str(png)[:-4] + ".json").write_text('{"w": 1280, "h": 800, "url": "%s"}' % url)
    pg.close()


capkit.kill_server()
try:
    with sync_playwright() as p:
        br = p.chromium.launch(channel="chrome", headless=True)

        # 1. build the map, serve the page
        t = Term("a", 45, 16, APP, ENV)
        b = None
        t.run("make -s timeline", 120)
        t.type(f"cd web && python3 -m http.server {PORT} --bind 127.0.0.1")
        time.sleep(1.5)
        shoot_term(br, t.text(), 45, OUT / "t-start.png")
        base = f"http://127.0.0.1:{PORT}"
        page_shot(br, base + "/?step=18", OUT / "p-map.png")
        page_shot(br, base + "/?step=18", OUT / "p-legend.png", keys=["l"])
        page_shot(br, base + "/?step=18&areas=1", OUT / "p-areas.png")
        page_shot(br, base + "/?step=9", OUT / "p-step9.png")
        page_shot(br, base + "/?step=18", OUT / "p-drill.png", click=(790, 445))

        # 2. breaks
        b = Term("b", 45, 16, APP, ENV)
        b.run("jq -c 'del(.schema)' web/timeline.json > web/noschema.json")
        page_shot(br, base + "/?src=noschema.json&step=18", OUT / "e-noschema.png")
        shoot_term(br, b.text(), 45, OUT / "t-noschema.png")
        b.run("clear")
        b.run(".venv/bin/python timeline.py $SESSION --root /elsewhere --no-timings -o web/empty.json")
        shoot_term(br, b.text(), 45, OUT / "t-wrongroot.png")
        page_shot(br, base + "/?src=empty.json", OUT / "e-wrongroot.png")
        b.run("clear")
        b.run("cp resource_facts.py ../resource_facts.keep")
        b.run("clear")
        b.run("rm resource_facts.py")
        b.run("make -s timeline 2>&1 | tail -2", 60)
        shoot_term(br, b.text(), 45, OUT / "t-nomodule.png")
        b.run("mv ../resource_facts.keep resource_facts.py")

        # 3. live mode (each server prints its line after the prompt is back; Enter brings a fresh prompt)
        b.run("clear")
        b.type("make -s live NAME=demo &")
        time.sleep(5)
        b.type("")
        time.sleep(0.4)
        b.type(f"make -s live-serve NAME=demo LIVE_PORT={LPORT} LIVE_SERVE_ARGS=--no-ask &")
        time.sleep(4)
        b.type("")
        time.sleep(0.4)
        b.run(f"curl -s 127.0.0.1:{LPORT}/live/status | jq -c '{{ready,steps}}'")
        shoot_term(br, b.text(), 45, OUT / "t-live.png")
        page_shot(br, f"http://127.0.0.1:{LPORT}/", OUT / "p-live.png", wait=3000)
        b.type("make -s live-stop NAME=demo; make -s live-serve-stop NAME=demo")
        time.sleep(3)
        t.key("C-c")
        time.sleep(0.5)
        br.close()
finally:
    capkit.kill_server()
print("done")
