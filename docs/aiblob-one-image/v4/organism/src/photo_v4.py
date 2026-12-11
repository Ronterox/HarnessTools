"""Line crops of the captured terminals (text and colours unchanged; outlines mark what matters).

usage: uv run --with playwright python photo_v4.py SHOTS
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from termphoto import shoot_term

SHOTS = Path(sys.argv[1]).resolve()
# name: (source capture, kept line numbers of its pane, outlined substrings)
CROPS = {
    "pytest": ("t-pytest", [2], ["22 passed"]),
    "get": ("t-get", [3, 4, 5], ["200"]),
    "post": ("t-post", [3, 4], ["201"]),
    "delete": ("t-delete5", [2], ["204"]),
    "getfull": ("t-get-full", list(range(2, 12)), ["200"]),
    "postcrop": ("t-post-full", [3, 7, 9], ["201"]),
    "imports": ("t-imports", [2, 3, 4], []),
    "note": ("t-models", list(range(5, 14)), ["share_token"]),
    "user": ("t-models", list(range(14, 22)), ["api_token"]),
    "tables": ("t-tables", [0, 1], []),
    "ls": ("t-ls", [0, 1], []),
    "attempts": ("t-attempts", [4, 5, 6, 7, 8, 9], ["login_attempts"]),
    "const": ("t-const-c", [2], ["MAX_FAILED_LOGINS"]),
    "schema": ("t-schema", [2, 3, 4, 5, 6], ["login_attempts"]),
}

with sync_playwright() as p:
    br = p.chromium.launch(channel="chrome", headless=True)
    for name, (src, keep, hl) in CROPS.items():
        ansi = (SHOTS / f"{src}.ansi").read_text().rstrip("\n")
        shoot_term(br, ansi, SHOTS / f"ph-{name}.png", keep=keep, hl=hl)
    br.close()
print("done")
