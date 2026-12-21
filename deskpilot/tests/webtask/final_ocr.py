#!/usr/bin/env python3
"""Task e's end-of-session check: OCR <session dir>/final.png (the Firefox window at session end, saved by
boot_server.py) with deskpilot's vision.ocr_lines and log a final_screen event in the site log (read by
checks.check_e). Run with the main checkout's venv python:  .venv/bin/python final_ocr.py SESSION_DIR"""
import json
import os
import re
import sys
import time

from PIL import Image, ImageChops

from deskpilot import vision

SECTIONS = {"GAME LOOP": r"game\s*loop", "CHARACTERS": r"characters?", "STORY": r"\bstory\b"}


def main(d):
    png = os.path.join(d, "final.png")
    for _ in range(150):  # the server writes it while it shuts down
        if os.path.exists(png):
            break
        time.sleep(0.1)
    ocr, found, err = [], {k: False for k in SECTIONS}, None
    try:
        time.sleep(0.5)
        img = Image.open(png).convert("RGB")
        # Excalidraw's coloured handwriting titles are missed by plain grayscale OCR: also read the red and
        # blue channels and the per-pixel darkest channel, and pool the lines.
        r, g, b = img.split()
        passes = [img] + [c.convert("RGB") for c in (r, b, ImageChops.darker(ImageChops.darker(r, g), b))]
        for im in passes:
            ocr += [t for _, _, t in vision.ocr_lines((0, 0, im.width, im.height), img=im, min_conf=30)]
        text = " ".join(ocr).lower()
        found = {k: bool(re.search(p, text)) for k, p in SECTIONS.items()}
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
    with open(os.path.join(d, "site.jsonl"), "a") as f:
        f.write(json.dumps({"ev": "final_screen", "t": time.time(), "found": found, "ocr": ocr, "error": err}) + "\n")
    print("final_screen", found, err or "")


if __name__ == "__main__":
    main(sys.argv[1])
