"""Line crops of the round-5 captures, plus round 6's (answers without the curl command line) (text and colours unchanged; outlines mark what matters,
irrelevant text becomes a grey '…', context lines are dimmed).

usage: uv run --with playwright python photo_v5.py SHOTS
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from termphoto import shoot_term

SHOTS = Path(sys.argv[1]).resolve()
HOST = r"(?:htt|ht|h)?(?:p://127\.0\.0\.1)?:58517"
STAMP = r" - - \[\d\d/\w{3}/\d{4} [\d:]+\]"
# name: (source capture, kept pane lines (0-based), outlined substrings, greyed regexes, dimmed lines)
CROPS = {
    "req": ("t-req", [0, 1, 2], [], [], [0]),
    "tests": ("t-ls-tests", [7, 8], ["test_app.py"], [], [7]),
    "templates": ("t-ls-tests", [1, 2, 4, 5], [], [], [1, 4]),
    "pytest": ("t-pytest", [2], ["22 passed"], [r" in [\d.]+s"], []),
    "server": ("t-srvlog", [1, 3, 5, 7, 8, 11, 12, 50, 51, 52], ["Running on", "development server"],
               [STAMP, r":58517", r" Do not use it.*$"], [1]),
    "ls": ("t-ls", [0, 1], ["notes.sqlite"], [], [0]),
    "redirect": ("t-redirect", [1, 2], ["302", "/auth/login?next="], [], []),
    "cookie": ("t-cookie", [2, 4], ["Set-Cookie", "session="], [r"(?<=session=eyJ1c2VyX2lkIjozfQ)\.[^;]+"], []),
    "getfull": ("t-get-full", list(range(0, 12)), ["200", "shared"], [HOST], [0, 1]),
    "post": ("t-post-full", [0, 1, 2, 3, 7, 9], ["201"], [HOST, r"(?<= )htt$"], [0, 1, 2]),
    "delete": ("t-delete5", [0, 1, 2], ["204"], [HOST], [0, 1]),
    "json403": ("t-403json", [2, 3, 4, 7, 8], ["403", '"error"'], [], []),
    "json401": ("t-401json", [2, 3, 4, 9, 10], ["401"], [], []),
    "note": ("t-models", list(range(5, 14)), ["share_token"], [], []),
    "user": ("t-models", list(range(14, 22)), ["api_token"], [], []),
    "attempts": ("t-attempts", [4, 5, 6, 7, 8, 9], ["login_attempts"], [], [4]),
    "create_app": ("s-create_app", [1, 2, 3, 4, 5, 13, 15, 16, 17, 18, 19, 20],
                   ["create_app", "SECRET_KEY", "makedirs", "init_app", "register_blueprint", "errors"], [], [2, 3, 5, 20]),
    "load_user": ("s-load_user", [1, 2, 3, 4], ["load_logged_in_user", "session"], [], [1]),
    "login_required": ("s-login_required", [1, 4, 5], ["redirect"], [], []),
    "gate": ("s-gate", [1, 2, 3, 4, 5, 6, 7], ["404", "403"], [], []),
    "view": ("s-routes", [20, 21, 22, 23], ["get_owned_note", "render_template"], [], [20]),
    "token_required": ("s-token_required", [1, 4, 5, 6, 7], ["get_user_by_token", "401"], [], []),
    "close_db": ("s-close_db", [8, 9, 10, 11], ["close_db"], [], []),
    "init_app": ("s-init_app", [1, 2, 3, 4], ["close_db", "init_db"], [], []),
    "helpers": ("s-helpers", [1, 11], ["query", "execute"], [], []),
    "errors": ("s-errors", [1, 2, 3, 4, 5, 18, 19, 20, 21, 22], ["/api/", "application/json", "jsonify", "error.html"], [], []),
    "schema": ("s-schema", list(range(2, 10)) + list(range(11, 20)) + list(range(23, 28)), ["api_token", "share_token", "login_attempts"], [], []),
    "const": ("s-const", [1, 2], ["MAX_FAILED_LOGINS"], [], [2]),
    "imports": ("s-imports", [1, 2, 3], [], [], []),
    "getjson": ("t-get-full", list(range(2, 12)), ["200", "shared"], [], []),
    "postjson": ("t-post-full", [3, 4, 7, 9, 12], ["201"], [], []),
    "del204": ("t-delete5", [2], ["204"], [], []),
    "register": ("s-register", [17, 18, 19, 20, 21], ["create_user", "session"], [], []),
    "create_user": ("s-models", [32, 33, 34, 35, 36], ["new_token"], [], [33]),
    "to_dict": ("s-models", [20, 21, 22], ["shared", "share_token"], [], []),
}

if __name__ == "__main__":
    only = sys.argv[2:]
    with sync_playwright() as p:
        br = p.chromium.launch(channel="chrome", headless=True)
        for name, (src, keep, hl, grey, dim) in CROPS.items():
            if only and name not in only:
                continue
            ansi = (SHOTS / f"{src}.ansi").read_text().rstrip("\n")
            shoot_term(br, ansi, SHOTS / f"ph-{name}.png", keep=keep, hl=hl, grey=grey, dim_lines=dim)
        br.close()
    print("done")
