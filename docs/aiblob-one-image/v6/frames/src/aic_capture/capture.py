"""Captures of aic for the frames figure, on a throwaway git project in the scratchpad.

usage: uv run --with playwright python capture.py V        (V: a scratch dir; proj/, home/, shots/ are made there)

aic is run from V/aic_head, an export of the committed aic (`git archive HEAD aic | tar -x -C V/aic_head`):
the fact sheet describes that version, and the working tree may hold other sessions' uncommitted changes.

Real program output only: aic's CLI, its hook (fed Claude Code's hook-event JSON on stdin, with the TMUX/TMUX_PANE
a hook inherits), `aic watch`, and Neovim with aic/nvim on its runtime path, in a private tmux server (socket
`aiv7`; only this script's own sessions are killed). No model is ever called: HOME is a scratch dir and a fake
`claude` (fakebin/claude: fixed diagnostics and answer) is first on PATH. The worker's transcript is fake
(fake_worker.py), written in Claude Code's format as aic/tests do. Nothing is ever submitted to the stand-in pane
(it is a shell, not Claude Code).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / "v5" / "map" / "src"))
from termphoto import shoot_term  # noqa: E402

V = Path(sys.argv[1]).resolve()
PROJ, HOME, OUT, EV = V / "proj", V / "home", V / "shots", V / "events"
HT = str(V / "aic_head")  # holds aic/ as committed (see the docstring)
AIC = HT + "/aic"
ENV = {"PATH": f"{HERE}/fakebin:{AIC}/bin:/usr/local/bin:/usr/bin:/bin", "HOME": str(HOME), "LANG": "C.UTF-8",
       "AIC_SRC": AIC,
       "COLORTERM": "truecolor", "XDG_CONFIG_HOME": str(HOME / ".config"), "XDG_STATE_HOME": str(HOME / ".state")}
SOCK = "aiv7"
SESSIONS = []
SID = "5f0c2a1e-7b3d-4c11-9e2a-6d8f4b2c9a10"
ENC = re.sub(r"[^A-Za-z0-9]", "-", str(PROJ))
TPATH = HOME / ".claude" / "projects" / ENC / f"{SID}.jsonl"
HOOK = ("TMUX_PANE=$(tmux -L aiv7 display-message -p -t v7wk '#{pane_id}') "
        "TMUX=$(tmux -L aiv7 display-message -p '#{socket_path}'),0,0 aic-hook")  # as Claude Code's hooks inherit


def tm(*a, check=True):
    r = subprocess.run(["tmux", "-L", SOCK, "-f", "/dev/null", *map(str, a)], capture_output=True, text=True)
    if r.returncode and check:
        raise RuntimeError(r.stderr)
    return r.stdout


class Term:
    def __init__(self, name, cols, rows, cmd=("bash", "--norc", "--noprofile"), cwd=PROJ):
        self.name = name
        envargs = [f"{k}={v}" for k, v in ENV.items()]
        tm("new-session", "-d", "-s", name, "-x", cols, "-y", rows, "-c", cwd,
           "env", "-i", *envargs, "TERM=xterm-256color", "PS1=$ ", *cmd)
        SESSIONS.append(name)
        tm("set", "-t", name, "status", "off")
        time.sleep(0.5)

    def text(self, ansi=False):
        return tm(*(["capture-pane", "-p", "-t", self.name] + (["-e"] if ansi else []))).rstrip("\n")

    def run(self, s, timeout=120):
        tm("send-keys", "-t", self.name, "-l", "--", s)
        tm("send-keys", "-t", self.name, "Enter")
        time.sleep(0.4)
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.text().rstrip().endswith("$"):
                return
            time.sleep(0.2)
        raise TimeoutError(self.text())

    def clear(self):
        self.run("clear")
        tm("clear-history", "-t", self.name)

    def shot(self, cmd, png, timeout=120):
        self.clear()
        self.run(cmd, timeout)
        shoot_term(br, self.text(ansi=True), OUT / png)


def nv(keys, wait=1.2):
    """Type into the Neovim pane: literal text, or one of a few tmux key names."""
    for k in keys:
        if k in ("Enter", "Escape", "Tab", "Space"):
            tm("send-keys", "-t", "v7nv", k)
        else:
            tm("send-keys", "-t", "v7nv", "-l", "--", k)
        time.sleep(0.15)
    time.sleep(wait)


def nvshot(png):
    shoot_term(br, tm("capture-pane", "-p", "-e", "-t", "v7nv").rstrip("\n"), OUT / png)


def event(name, **kw):
    d = {"hook_event_name": name, "session_id": SID, "transcript_path": str(TPATH), "cwd": str(PROJ)}
    d.update(kw)
    p = EV / f"ev-{len(list(EV.glob('ev-*'))):02d}-{name}.json"
    p.write_text(json.dumps(d))
    return p


# a fresh throwaway project
for d in (PROJ, HOME, OUT, EV):
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
(PROJ / "app.py").write_text('"""A tiny greeting service."""\n\n\ndef main():\n    print("hi")\n')
subprocess.run(["git", "init", "-q"], cwd=PROJ, check=True)
subprocess.run(["git", "add", "app.py"], cwd=PROJ, check=True)
subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init"], cwd=PROJ, check=True)
TPATH.parent.mkdir(parents=True, exist_ok=True)
try:
    with sync_playwright() as p:
        br = p.chromium.launch(channel="chrome", headless=True)
        sh = Term("v7sh", 110, 48)
        wk = Term("v7wk", 100, 20)  # stands in for the worker's pane: hook events are run from here
        # ---- install, test, start
        sh.shot("aic init", "t-init.png")
        sh.shot("jq -r '.hooks | keys[]' .claude/settings.local.json", "t-hooks.png")
        # ---- the worker starts and works: Claude Code fires hook events into aic-hook
        wk.run(f"{HOOK} < {event('SessionStart', source='startup')}")
        wk.run(f"{HOOK} < {event('UserPromptSubmit', prompt='add a greet(name) function to app.py')}")
        wk.run(f"python3 {HERE}/fake_worker.py {PROJ} {TPATH}")
        wk.run(f"{HOOK} < {event('PreToolUse', tool_name='Edit', tool_input={'file_path': str(PROJ / 'app.py')})}")
        wk.run(f"{HOOK} < {event('PostToolUse', tool_name='Edit', tool_input={'file_path': str(PROJ / 'app.py')})}")
        wk.run(f"{HOOK} < {event('Stop')}")
        sh.shot(f"jq . .aic/workers/{SID}.json", "t-worker.png")
        # ---- Neovim: :Aic opens the history (it starts `aic watch`)
        Term("v7nv", 120, 48, cmd=("nvim", "-u", str(HERE / "init.lua"), "app.py"))
        time.sleep(1.5)
        nvshot("n-app.png")
        nv([":Aic", "Enter"], 3.0)
        nv(["Enter"], 1.0)  # open turn 1
        nvshot("n-trace.png")
        sh.shot(f"jq -c '{{seq, kind, title}}' .aic/sessions/{SID}/trace.jsonl", "t-trace.png")
        sh.shot(f"cat .aic/sessions/{SID}/touched.json; echo; cat .aic/watch.pid", "t-touched.png")
        # ---- the human writes a doc; :w compiles it (fake claude)
        nv([":AicDocNew spec", "Enter"], 1.0)
        nv(["1", "Enter"], 1.0)  # compile when saved? Yes
        nv(["G", "i- `greet(name)` returns \"Hello, <name>!\".", "Enter", "- An empty name raises ValueError.", "Escape"], 0.5)
        nv([":w", "Enter"], 4.0)
        nvshot("n-doc.png")
        sh.shot(f"jq . .aic/sessions/{SID}/diagnostics.spec.json", "t-diag.png")
        # ---- ask at the cursor (line 4 of the doc)
        nv([":4", "Enter", " z?"], 1.0)
        nv(["Does greet refuse an empty name?", "Enter"], 4.0)
        nvshot("n-ask.png")
        nv(["Escape", ":AicQuestions", "Enter"], 1.5)
        nvshot("n-questions.png")
        # ---- submit: picker -> preview (not sent)
        nv([":e .aic/docs/spec.md", "Enter", " zs"], 1.5)
        nvshot("n-submit-pick.png")
        nv(["4", "Enter"], 2.0)  # 4: [built-in] spec
        nvshot("n-preview.png")
        nv(["Escape", ":nmap <Space>z", "Enter"], 1.5)
        nvshot("n-keys.png")
        nv(["q"], 0.5)
        # ---- hold, and the docs guard, at the worker's next tool call
        sh.shot("aic hold", "t-hold.png")
        wk.clear()
        wk.run(f"{HOOK} < {event('PreToolUse', tool_name='Bash', tool_input={'command': 'pytest -q'})} | jq .")
        shoot_term(br, wk.text(ansi=True), OUT / "t-held.png")
        wk.clear()
        guard = event("PreToolUse", tool_name="Write", tool_input={"file_path": str(PROJ / ".aic/docs/spec.md")})
        wk.run(f"{HOOK} < {guard} | jq .")
        shoot_term(br, wk.text(ansi=True), OUT / "t-guard.png")
        # ---- records, the standalone path, the index
        sh.shot(f"jq . .aic/sessions/{SID}/state.json", "t-state.png")
        sh.shot("aic compile app.py; echo exit=$?", "t-compile-file.png")
        sh.shot("aic -h", "t-help.png")
        # ---- tests
        sh.shot(f"cd {HT} && python3 -m unittest discover -s aic/tests 2>&1 | tail -n 3; cd {PROJ}", "t-unittest.png", 300)
        sh.shot(f"cd {AIC}/nvim && nvim --headless -u NONE -l tests/smoke.lua 2>&1 | tail -n 2; cd {PROJ}", "t-smoke.png", 300)
        nv(["Escape", ":qa!", "Enter"], 1.0)
        br.close()
finally:
    for name in SESSIONS:
        tm("kill-session", "-t", name, check=False)
    pidf = PROJ / ".aic" / "watch.pid"
    if pidf.exists():
        try:
            os.kill(int(pidf.read_text().split()[0]), 15)
        except (ValueError, ProcessLookupError):
            pass
print("done")
