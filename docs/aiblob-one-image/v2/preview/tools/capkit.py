"""Capture helpers: a private tmux server for real terminal output, Playwright (system Chrome, headless) for pages.

Terminal previews are made by running the commands in a real shell inside tmux (own socket `aiprev`),
reading the pane text with `capture-pane`, and photographing that text, unchanged, as a <pre> in headless Chrome.
"""
import html
import re
import json
import subprocess
import time
from pathlib import Path

SOCK = "aiprev"


def tm(*a, out=False):
    r = subprocess.run(["tmux", "-L", SOCK, "-f", "/dev/null", *map(str, a)], capture_output=True, text=True)
    if r.returncode and not out:
        raise RuntimeError(r.stderr)
    return r.stdout


class Term:
    def __init__(self, name, cols, rows, cwd, env):
        self.name, self.cols = name, cols
        envargs = [f"{k}={v}" for k, v in env.items()]
        tm("new-session", "-d", "-s", name, "-x", cols, "-y", rows, "-c", cwd,
           "env", "-i", *envargs, "TERM=xterm", "PS1=\\W $ ", "bash", "--norc", "--noprofile")
        tm("set", "-g", "status", "off")
        tm("resize-window", "-t", name, "-x", cols, "-y", rows)
        time.sleep(0.4)

    def text(self):
        return tm("capture-pane", "-p", "-t", self.name).rstrip("\n")

    def type(self, s, enter=True):
        tm("send-keys", "-t", self.name, "-l", s)
        if enter:
            tm("send-keys", "-t", self.name, "Enter")

    def key(self, k):
        tm("send-keys", "-t", self.name, k)

    def wait(self, pred, timeout=90):
        t0 = time.time()
        while time.time() - t0 < timeout:
            t = self.text()
            if pred(t):
                return t
            time.sleep(0.2)
        raise TimeoutError(self.text())

    def run(self, s, timeout=90):
        """Type a command and wait until the prompt is back."""
        before = self.text().count("\n")
        self.type(s)
        time.sleep(0.3)
        return self.wait(lambda t: t.rstrip().endswith("\n$") or t.strip() == "$" or t.rstrip().endswith("$"), timeout)

    def kill(self):
        tm("kill-session", "-t", self.name, out=True)


def kill_server():
    tm("kill-server", out=True)


TERM_CSS = """html,body{margin:0;background:#0b0e13}
pre{margin:0;padding:12px 14px;font:16px/1.38 'JetBrains Mono',monospace;color:#d5dde8;background:#0b0e13;
width:%dch;white-space:pre}"""


def shoot_term(browser, text, cols, png, strip_last_prompt=True):
    """Photograph terminal text exactly as captured."""
    lines = text.split("\n")
    if strip_last_prompt and lines and re.fullmatch(r"[\w.-]* ?\$", lines[-1].strip()):
        lines = lines[:-1]
    text = "\n".join(lines)
    pg = browser.new_page(viewport={"width": 900, "height": 200}, device_scale_factor=2)
    pg.set_content(f"<style>{TERM_CSS % cols}</style><pre>{html.escape(text)}</pre>")
    pg.wait_for_timeout(150)
    el = pg.locator("pre")
    el.screenshot(path=str(png))
    box = el.bounding_box()
    pg.close()
    Path(str(png)[:-4] + ".txt").write_text(text + "\n")
    Path(str(png)[:-4] + ".json").write_text(json.dumps({"w": box["width"], "h": box["height"], "lines": len(lines)}))


def shoot_page(pg, png, regions=None, width=None):
    """Screenshot of the page from the top to the end of its content, plus the CSS-pixel boxes of named regions.
    `width` crops the right side (a long unbreakable link can make the page wider than the viewport)."""
    pg.wait_for_timeout(120)
    pg.evaluate("window.scrollTo(0,0)")
    w = width or pg.viewport_size["width"]
    h = pg.evaluate("Math.ceil(document.body.getBoundingClientRect().bottom + 14)")
    pg.screenshot(path=str(png), clip={"x": 0, "y": 0, "width": w, "height": h}, full_page=True)
    reg = {}
    for k, sel in (regions or {}).items():
        loc = pg.locator(sel).first
        if loc.count():
            b = loc.bounding_box()
            reg[k] = [round(b["x"], 1), round(b["y"], 1), round(min(b["width"], w - b["x"]), 1), round(b["height"], 1)]
    Path(str(png)[:-4] + ".json").write_text(json.dumps({"w": w, "h": h, "url": pg.url, "regions": reg}))
