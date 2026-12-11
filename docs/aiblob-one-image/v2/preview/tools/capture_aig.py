"""Capture aigource's real command-line behaviour in a disposable copy (no window is ever opened: DISPLAY is unset).

usage: uv run --with playwright python capture_aig.py SCRATCH OUT_DIR
SCRATCH holds aigource/ (a copy with vendor/), your-repo/ and cfg/ (the structure fixture laid out as a repo
with its sessions, the way tests/serve.py does it), and empty/.
"""
import hashlib
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

import capkit
from capkit import Term, shoot_term

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
AIG, REPO, CFG, EMPTY = ROOT / "aigource", ROOT / "your-repo", ROOT / "cfg", ROOT / "empty"
EMPTY.mkdir(exist_ok=True)
HOME = ROOT / "home"
HOME.mkdir(exist_ok=True)
ENV = {"PATH": f"{AIG}/build:/usr/bin:/bin", "HOME": str(HOME), "CLAUDE_CONFIG_DIR": str(CFG), "LANG": "C.UTF-8",
       "AIG_SERVE_IDLE": "20", "ROOT_SHA1": hashlib.sha1(str(REPO).encode()).hexdigest()[:16]}

capkit.kill_server()
try:
    with sync_playwright() as p:
        br = p.chromium.launch(channel="chrome", headless=True)

        # 1. build it, ask what it is
        t = Term("b", 45, 14, AIG, ENV)
        t.run("make -j8 >/dev/null && ls -sh build/aigource", 300)
        t.run("./build/aigource --help 2>&1 | head -2")
        shoot_term(br, t.text(), 45, OUT / "t-build.png")
        t.kill()

        # 2. the same history without a window: the event stream
        t = Term("d", 45, 16, REPO, ENV)
        t.run("aigource -a --dump | jq -r '\"\\(.kind) \\(.path//.text)\"' | grep -E '^(turn|read|edit|create)' | head -7")
        shoot_term(br, t.text(), 45, OUT / "t-dump.png")
        t.run("clear")
        t.run("aigource -a --dump | head -3 | tail -1")
        shoot_term(br, t.text(), 45, OUT / "t-dump-raw.png")

        # 3. a program asks who wrote each line (what the Neovim plugin does)
        t.run("clear")
        t.run("aigource --serve 2>/dev/null &")
        time.sleep(1.5)
        t.run("echo '{\"cmd\":\"blame\",\"file\":\"src/new.py\"}' | socat - ABSTRACT-CONNECT:aigource/$ROOT_SHA1 | jq -c '.runs, .turns[].prompt'")
        shoot_term(br, t.text(), 45, OUT / "t-serve.png")
        t.run("echo '{\"cmd\":\"quit\"}' | socat - ABSTRACT-CONNECT:aigource/$ROOT_SHA1")
        time.sleep(0.5)

        # 4. no display
        t.run("true")
        t.run("clear")
        t.run("DISPLAY= aigource --shot x.png; echo $?", 60)
        shoot_term(br, t.text(), 45, OUT / "t-nodisplay.png")

        # 5. a renamed transcript field
        t.run("clear")
        t.run("aigource -a --dump | grep -c -E 'edit|create|delete'")
        t.run("sed -i s/bashEditDiff/bashEditDiffX/ $CLAUDE_CONFIG_DIR/projects/*/*.jsonl")
        t.run("aigource -a --dump | grep -c -E 'edit|create|delete'")
        shoot_term(br, t.text(), 45, OUT / "t-rename.png")
        t.run("sed -i s/bashEditDiffX/bashEditDiff/ $CLAUDE_CONFIG_DIR/projects/*/*.jsonl")
        t.kill()

        # 6. a folder with no sessions
        t = Term("e", 45, 10, EMPTY, ENV)
        t.run("aigource; echo $?", 30)
        shoot_term(br, t.text(), 45, OUT / "t-nosessions.png")
        t.kill()
        br.close()
finally:
    capkit.kill_server()
print("done")
