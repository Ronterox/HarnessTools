"""Photograph captured terminal text (ANSI colours kept, text unchanged) as a PNG via headless Chrome."""
import html
import re
from pathlib import Path

# ---------------------------------------------------------------- ANSI -> HTML (colours only, text unchanged)
BASE16 = ["#1b232c", "#ff7b8a", "#8fe39a", "#ffd479", "#7fb8ff", "#d4a5ff", "#6fe3d6", "#e6edf2",
          "#5d6b78", "#ff9aa6", "#a9f0b2", "#ffe39f", "#a3ccff", "#e2c2ff", "#9cf0e6", "#ffffff"]


def c256(n):
    if n < 16:
        return BASE16[n]
    if n < 232:
        n -= 16
        v = [0, 95, 135, 175, 215, 255]
        return "#%02x%02x%02x" % (v[n // 36], v[n // 6 % 6], v[n % 6])
    g = 8 + (n - 232) * 10
    return "#%02x%02x%02x" % (g, g, g)


def ansi_html(line):
    out, st = [], {"fg": None, "b": False, "i": False}
    pos = 0
    for m in re.finditer(r"\x1b\[([0-9;]*)m", line):
        if m.start() > pos:
            out.append(span(line[pos:m.start()], st))
        codes = [int(c) if c else 0 for c in m.group(1).split(";")]
        i = 0
        while i < len(codes):
            c = codes[i]
            if c == 0:
                st = {"fg": None, "b": False, "i": False}
            elif c == 1:
                st["b"] = True
            elif c == 3:
                st["i"] = True
            elif c in (22,):
                st["b"] = False
            elif c == 23:
                st["i"] = False
            elif 30 <= c <= 37:
                st["fg"] = BASE16[c - 30 + (8 if st["b"] and c == 30 else 0)]
            elif 90 <= c <= 97:
                st["fg"] = BASE16[c - 90 + 8]
            elif c == 39:
                st["fg"] = None
            elif c == 38 and i + 2 < len(codes) and codes[i + 1] == 5:
                st["fg"] = c256(codes[i + 2]); i += 2
            elif c == 38 and i + 4 < len(codes) and codes[i + 1] == 2:
                st["fg"] = "#%02x%02x%02x" % tuple(codes[i + 2:i + 5]); i += 4
            elif c in (48,):
                i += 2 if codes[i + 1] == 5 else 4
            i += 1
        pos = m.end()
    out.append(span(line[pos:], st))
    return "".join(out)


def span(s, st):
    if not s:
        return ""
    sty = []
    if st["fg"]:
        sty.append(f"color:{st['fg']}")
    if st["b"]:
        sty.append("font-weight:700")
    if st["i"]:
        sty.append("font-style:italic")
    e = html.escape(s)
    return f'<span style="{";".join(sty)}">{e}</span>' if sty else e


TERM_CSS = """html,body{margin:0;background:#0b1117}
pre{margin:0;padding:10px 14px;font:17px/1.42 'JetBrains Mono','DejaVu Sans Mono',monospace;color:#d5dde8;background:#0b1117;
display:inline-block;white-space:pre}
.hl{outline:2.5px solid #ffd479;outline-offset:1px;border-radius:3px}
.gap{color:#5d6b78}
.dim{opacity:.38}"""


def shoot_term(br, ansi_text, png, keep=None, hl=(), grey=(), dim_lines=()):
    """keep: line indices to keep (others dropped; a dropped run between kept lines becomes one '…' line).
    hl: substrings (plain text) to outline. grey: regexes whose matches (irrelevant text) become a grey '…'.
    dim_lines: kept line indices shown dimmed (context, not the point)."""
    lines = ansi_text.split("\n")
    for rx in grey:
        lines = [re.sub(rx, "\x00", l) for l in lines]
    plain = [re.sub(r"\x1b\[[0-9;]*m", "", l) for l in lines]
    idx = keep if keep is not None else list(range(len(lines)))
    rows, prev = [], None
    for i in idx:
        if prev is not None and i != prev + 1:
            rows.append('<span class="gap">…</span>')
        h = ansi_html(lines[i]).rstrip().replace("\x00", '<span class="gap">…</span>')
        for s in hl:
            if s in plain[i]:
                h = h.replace(html.escape(s), f'<span class="hl">{html.escape(s)}</span>', 1) if html.escape(s) in h else f'<span class="hl">{h}</span>'
        rows.append(f'<span class="dim">{h}</span>' if i in dim_lines else h)
        prev = i
    pg = br.new_page(viewport={"width": 1800, "height": 300}, device_scale_factor=2)
    pg.set_content(f"<style>{TERM_CSS}</style><pre>{chr(10).join(rows)}</pre>")
    pg.wait_for_timeout(150)
    pg.locator("pre").screenshot(path=str(png))
    pg.close()
    plain = [re.sub(r"\x1b\[[0-9;]*m", "", l).replace("\x00", "…") for l in lines]
    Path(str(png)[:-4] + ".txt").write_text("\n".join(plain[i] for i in idx) + "\n")
    Path(str(png)[:-4] + ".ansi").write_text(ansi_text + "\n")


