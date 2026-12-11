"""Re-photograph saved terminal texts (t-*.txt, exactly as captured) without re-running the commands."""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright
from capkit import shoot_term
d = Path(sys.argv[1])
with sync_playwright() as p:
    br = p.chromium.launch(channel="chrome", headless=True)
    for t in sorted(d.glob("t-*.txt")):
        text = t.read_text().rstrip("\n")
        cols = max(len(l) for l in text.split("\n"))
        cols = int(sys.argv[2]) if len(sys.argv) > 2 else {True: cols}[True]
        shoot_term(br, text, max(cols, 20), t.with_suffix(".png"), strip_last_prompt=False)
        print(t.name, cols)
    br.close()
