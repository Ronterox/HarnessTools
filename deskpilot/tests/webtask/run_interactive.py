#!/usr/bin/env python3
"""Interactive-session benchmark runner (Code Mode needs an interactive `claude`; `claude -p` cannot run it).

  python3 tests/webtask/run_interactive.py [--models claude-haiku-5-5:low,claude-sonnet-5-5:medium] [--tasks a,b,c,d]
        [--mcp-config FILE] [--out DIR] [--timeout SEC] [--popup random|always|never] [--code-mode | --no-code-mode]
  game:  ... --prompt-file PROMPT.txt --game-log LOG.jsonl     ({log} in the prompt text = the session's game log)

Same flags as run_bench.sh / run_r4.sh (empty cwd, --setting-sources "", --strict-mcp-config, only the deskpilot MCP,
built-in tools disabled, bypassPermissions) except: each session is an interactive `claude` inside a PRIVATE tmux
server (always `tmux -L dp-bench`; no other server or socket is ever touched), the prompt is the positional argument,
CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=1 and `--tools REPL,WaitForMcpServers` (--no-code-mode: no env var and
`--tools WaitForMcpServers`, the control). Both set ENABLE_TOOL_SEARCH=false: MCP tools load upfront.

Per session: the pane is read to answer the first-run dialogs (each answered only with its one expected choice, every
dialog logged to dialogs.jsonl) and to confirm "Code Mode (experimental) is on" (anything else = run INVALID).
The end is read from the transcript (~/.claude/projects/<cwd-slug>/<session>.jsonl): last assistant message has
stop_reason end_turn and the file has not changed for 5 s; then /exit. --timeout is a hard cap per session.
Output per session dir: transcript.jsonl, stream.jsonl (transcript rows + a synthesized `result` event, so score.py
reads it unchanged), meta.json, interactive.json (calls by name, REPL runs, calls made inside code, images, tokens,
cost), dialogs.jsonl, pane-*.txt, site.jsonl (web tasks). Webtask scores come from score.py, game scores from the game log.
"""
import argparse
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SOCKET = "dp-bench"
SESSION = "bench"
SETTLE_S = 5.0
DISALLOWED = "Bash,Read,Write,Edit,Glob,Grep,NotebookEdit,WebFetch,WebSearch,Agent,Task,Skill"
BANNER = re.compile(r"Code Mode \(experimental\)\s*(\S[^\n]*)")
# (name, text identifying the dialog, the one choice we answer it with)
DIALOGS = [("trust", "Trust this folder?", "Yes, I trust this folder"),
           ("code_mode", "Yes, turn on Code Mode", "Yes, turn on Code Mode"),
           ("bypass", "Claude Code running in Bypass Permissions mode", "Yes, I accept")]
# A child claude must not think it is nested in the orchestrating session; auth variables are kept.
_DROP = re.compile(r"^(TMUX|TMUX_PANE|CLAUDECODE|CLAUDE_PID|CLAUDE_EFFORT|CLAUDE_CODE_(?!.*(OAUTH|AUTH|API|USE_|CONFIG)).*)$")
ENV = {k: v for k, v in os.environ.items() if not _DROP.match(k)}


def load_module(name, fname):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, fname))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tmux(*a, timeout=20):
    """The only way this file talks to tmux: always the private socket."""
    return subprocess.run(["tmux", "-L", SOCKET, *a], env=ENV, capture_output=True, text=True, timeout=timeout)


def alive():
    return tmux("has-session", "-t", SESSION).returncode == 0


def pane(full=False):
    r = tmux("capture-pane", "-p", *(["-S", "-"] if full else []), "-t", SESSION)
    return r.stdout if r.returncode == 0 else ""


def slug(path):
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def transcript_path(cwd, sid):
    proj = os.path.expanduser(f"~/.claude/projects/{slug(cwd)}")
    p = os.path.join(proj, sid + ".jsonl")
    if os.path.exists(p):
        return p
    others = sorted((os.path.join(proj, f) for f in os.listdir(proj) if f.endswith(".jsonl")), key=os.path.getmtime) if os.path.isdir(proj) else []
    return others[-1] if others else None  # a restart may rename the session; this cwd is private to the session


def read_rows(path):
    rows = []
    for line in open(path, errors="replace"):
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


def is_done(path):
    """Last assistant message ended its turn and the transcript has been still for SETTLE_S."""
    if time.time() - os.path.getmtime(path) < SETTLE_S:
        return False
    msgs = [r for r in read_rows(path) if r.get("type") in ("user", "assistant")]
    return bool(msgs) and msgs[-1]["type"] == "assistant" and (msgs[-1].get("message") or {}).get("stop_reason") == "end_turn"


def dialog_in(text):
    """The first-run dialog on screen, or None; ('unknown', ..) for any other confirm-style screen."""
    if "enter to confirm" not in text:
        return None
    for name, ident, choice in DIALOGS:
        if ident in text:
            return name, choice
    return "unknown", None


def answer_dialog(d, name, choice, text, log):
    """Move the cursor onto `choice` (re-reading the pane after each key) and press Enter only when it is there."""
    for _ in range(6):
        cur = next((l.strip() for l in pane().splitlines() if l.strip().startswith("❯")), "")
        if choice in cur:
            tmux("send-keys", "-t", SESSION, "Enter")
            log.write(json.dumps({"t": time.time(), "dialog": name, "answer": choice, "screen": text.strip()[-1200:]}) + "\n")
            log.flush()
            time.sleep(1)
            return True
        tmux("send-keys", "-t", SESSION, "Down")
        time.sleep(0.4)
    return False


def launch(d, cwd, model, effort, prompt, mcp, sid, code_mode):
    # WaitForMcpServers: an interactive session starts before deskpilot has connected, and with tool search off
    # (all MCP tools loaded upfront, so Code Mode needn't look each one up) that is how Claude waits for it.
    tools = "REPL,WaitForMcpServers" if code_mode else "WaitForMcpServers"
    cmd = " ".join(["claude", shlex.quote(prompt), "--model", model, "--effort", effort, "--setting-sources", "''",
                    "--strict-mcp-config", "--mcp-config", shlex.quote(mcp), "--tools", shlex.quote(tools),
                    "--disallowedTools", shlex.quote(DISALLOWED), "--permission-mode", "bypassPermissions",
                    "--session-id", sid])
    env = ["-e", "MCP_TIMEOUT=120000", "-e", "ENABLE_TOOL_SEARCH=false"] + (["-e", "CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=1"] if code_mode else [])
    r = tmux("new-session", "-d", "-s", SESSION, "-x", "200", "-y", "50", "-c", cwd, *env, cmd)
    if r.returncode:
        raise RuntimeError("tmux new-session failed: " + r.stderr.strip())


def stop_session():
    """/exit, then C-c, then kill-session of our own session; the private server goes with its last session."""
    if alive():
        tmux("send-keys", "-t", SESSION, "-l", "/exit")
        time.sleep(0.7)
        tmux("send-keys", "-t", SESSION, "Enter")
    for step in ("wait", "ctrl-c", "kill"):
        for _ in range(12):
            if not alive():
                return
            time.sleep(0.5)
        if step == "ctrl-c":
            tmux("send-keys", "-t", SESSION, "C-c")
        elif step == "kill":
            tmux("kill-session", "-t", SESSION)


def drive(d, cwd, args_timeout, code_mode, sid):
    """Run the dialogs / banner / end-detection loop. Returns (status, invalid_reason, banner_line, transcript_path)."""
    t0 = time.time()
    banner, invalid, tr, ready_at = None, None, None, None
    log = open(os.path.join(d, "dialogs.jsonl"), "a")
    unknown = 0
    while True:
        if time.time() - t0 > args_timeout:
            return "timeout", invalid, banner, tr
        if not alive():
            return "exited", invalid, banner, tr
        text = pane()
        dlg = dialog_in(text)
        if dlg:
            name, choice = dlg
            if name == "unknown":
                unknown += 1
                if unknown == 1:
                    log.write(json.dumps({"t": time.time(), "dialog": "unknown", "answer": None, "screen": text.strip()[-1200:]}) + "\n")
                    log.flush()
                if unknown > 10:
                    return "invalid", "unexpected dialog (not answered), see dialogs.jsonl", banner, tr
            elif not answer_dialog(d, name, choice, text, log):
                return "invalid", f"could not put the cursor on '{choice}' in the {name} dialog", banner, tr
            time.sleep(0.5)
            continue
        if banner is None:
            lines = [m.group(0).strip(" ⚠") for m in BANNER.finditer(pane(full=True)) if m.group(1).strip()]
            lines = [l for l in lines if l != "Code Mode (experimental)"]
            if lines:
                banner = lines[0]
                if code_mode and "is on" not in banner:
                    return "invalid", banner, banner, tr
        tr = tr if tr and os.path.exists(tr) else transcript_path(cwd, sid)
        if ready_at is None and ("bypass permissions on" in text or tr):
            ready_at = time.time()
        if code_mode and banner is None and ready_at and time.time() - ready_at > 8:
            return "invalid", "no 'Code Mode (experimental) is on' line on screen", banner, tr
        if tr and is_done(tr):
            return "done", invalid, banner, tr
        time.sleep(1)


def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)


def summarize(rows, sid):
    """Transcript -> metrics. Messages are deduped by id (a message is written once per content block)."""
    direct, code, repl, images, ids = Counter(), Counter(), 0, 0, {}
    last_text, ts = "", []
    for r in rows:
        if r.get("timestamp"):
            ts.append(r["timestamp"])
        m = r.get("message") or {}
        if r.get("type") == "assistant" and str(m.get("id", "")).startswith("msg_"):  # rows for calls made from code carry no API message
            u = m.get("usage") or {}
            cur = ids.setdefault(m["id"], {"in": 0, "cr": 0, "cc": 0, "out": 0})
            if not cur["in"] + cur["cr"] + cur["cc"]:
                cur.update({"in": u.get("input_tokens", 0), "cr": u.get("cache_read_input_tokens", 0), "cc": u.get("cache_creation_input_tokens", 0)})
            cur["out"] = max(cur["out"], u.get("output_tokens", 0))
        if r.get("type") == "assistant":
            for b in m.get("content") or []:
                if b.get("type") == "text" and b.get("text", "").strip():
                    last_text = b["text"]
        if r.get("type") in ("assistant", "user"):
            for b in walk(r.get("message")):
                if b.get("type") == "tool_use":
                    name = b["name"].split("__")[-1]
                    if str(b.get("id", "")).startswith(("repl_", "toolu_cc_")):
                        code[name] += 1
                    elif name == "REPL":
                        repl += 1
                    else:
                        direct[name] += 1
                elif b.get("type") == "image":
                    images += 1
    return {"direct_calls": dict(direct), "repl_runs": repl, "code_calls": dict(code), "images": images, "turns": len(ids),
            "input_tokens": sum(v["in"] + v["cr"] + v["cc"] for v in ids.values()),
            "cached_input_tokens": sum(v["cr"] + v["cc"] for v in ids.values()),
            "fresh_input_tokens": sum(v["in"] for v in ids.values()), "output_tokens": sum(v["out"] for v in ids.values()),
            "first_ts": ts[0] if ts else None, "last_ts": ts[-1] if ts else None, "answer": last_text,
            "usage": {"input_tokens": sum(v["in"] for v in ids.values()), "cache_read_input_tokens": sum(v["cr"] for v in ids.values()),
                      "cache_creation_input_tokens": sum(v["cc"] for v in ids.values()), "output_tokens": sum(v["out"] for v in ids.values())}}


def epoch(s):
    from datetime import datetime
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def session_cost(cwd, sid):
    try:
        p = json.load(open(os.path.expanduser("~/.claude.json")))["projects"].get(cwd, {})
        return p.get("lastCost") if p.get("lastSessionId") == sid else None
    except (OSError, ValueError, KeyError):
        return None


def game_score(path):
    """Same reading of the game log as the game benchmark's score.py (Stratafall: over/clear/lock; dodge: frames)."""
    if not os.path.exists(path):
        return "no log (game never launched)"
    ev = []
    for l in open(path):
        if l.strip().startswith("{"):
            try:
                ev.append(json.loads(l))
            except ValueError:
                pass
    if any(e.get("ev") in ("over", "clear", "lock") for e in ev):
        scores = [e.get("score", 0) for e in ev if "score" in e and e.get("ev") in ("over", "clear", "lock")]
        lines = max([e.get("lines", 0) for e in ev if e.get("ev") in ("clear", "over")] or [0])
        veins = sum(e.get("veins", 0) for e in ev if e.get("ev") == "clear")
        return f"best score {max(scores or [0])}, lines {lines}, veins {veins}, games over {sum(1 for e in ev if e.get('ev') == 'over')}"
    runs = defaultdict(list)
    for e in ev:
        if "score" in e and "player" in e:
            runs[e.get("run")].append(e)
    if not runs:
        return "no frames"
    last = max(runs.values(), key=lambda fs: fs[-1]["score"])[-1]
    return f"best run: score {last['score']}, hits {last['hits']}, coins {last['got']} (runs {len(runs)})"


def run_session(a, model, effort, task, scorer, mcp, prompt_text, game_log):
    tag = f"{model}-{effort}-{task}"
    d = os.path.join(a.out, tag)
    cwd = os.path.join(d, "empty")
    os.makedirs(cwd, exist_ok=True)
    cwd = os.path.realpath(cwd)
    sid, site = str(uuid.uuid4()), None
    if task == "game":
        prompt = prompt_text.replace("{log}", game_log)
        open(game_log, "w").close()
        for sub in ("policies", "scripts"):  # as the game benchmark: no learned policies carried between runs
            shutil.rmtree(os.path.expanduser(f"~/.cache/deskpilot/{sub}"), ignore_errors=True)
        cfg = mcp
    else:
        open(os.path.join(d, "site.jsonl"), "w").close()
        sj = os.path.join(d, "site.json")
        site = subprocess.Popen([sys.executable, os.path.join(HERE, "site.py"), "--log", os.path.join(d, "site.jsonl"), "--scenario", task,
                                 "--popup", a.popup, "--seed", str(ord(task[0]) * 7)], stdout=open(sj, "w"))
        for _ in range(50):
            if os.path.getsize(sj):
                break
            time.sleep(0.1)
        cfg = os.path.join(d, "mcp.json")
        subprocess.run([sys.executable, os.path.join(HERE, "prep.py"), "config", "--mcp-config", mcp, "--out", cfg, "--site-json", sj, "--dir", d], check=True)
        prompt = subprocess.run([sys.executable, os.path.join(HERE, "prep.py"), "prompt", "--task", task, "--site-json", sj],
                                capture_output=True, text=True, check=True).stdout.strip()
    open(os.path.join(d, "prompt.txt"), "w").write(prompt + "\n")
    t0 = time.time()
    status, invalid, banner, tr = "error", None, None, None
    try:
        launch(d, cwd, model, effort, prompt, cfg, sid, a.code_mode)
        status, invalid, banner, tr = drive(d, cwd, a.timeout, a.code_mode, sid)
        for name, full in (("final", False), ("full", True)):
            open(os.path.join(d, f"pane-{name}.txt"), "w").write(pane(full))
    finally:
        stop_session()
        if site:
            site.terminate()
            subprocess.run(["pkill", "-f", "--", f"--profile {d}/ff"], capture_output=True)
    t1 = time.time()
    tr = tr if tr and os.path.exists(tr) else transcript_path(cwd, sid)
    rows = read_rows(tr) if tr else []
    if tr:
        shutil.copy(tr, os.path.join(d, "transcript.jsonl"))
    s = summarize(rows, sid)
    finished = status == "done" and not invalid
    cost = session_cost(cwd, sid)
    t_start = epoch(s["first_ts"]) if s["first_ts"] else t0
    t_end = epoch(s["last_ts"]) if s["last_ts"] else t1
    result = {"type": "result", "subtype": "success" if finished else (invalid and "invalid") or status, "is_error": not finished,
              "result": s["answer"], "num_turns": s["turns"], "duration_ms": int((t_end - t_start) * 1000), "usage": s["usage"], "total_cost_usd": cost}
    with open(os.path.join(d, "stream.jsonl"), "w") as f:
        for r in rows:
            if r.get("type") in ("user", "assistant"):
                f.write(json.dumps(r) + "\n")
        f.write(json.dumps(result) + "\n")
    meta = {"model": model, "effort": effort, "task": task, "t_start": t_start, "t_end": t_end, "exit": 0 if finished else 1,
            "code_mode": a.code_mode, "banner": banner, "status": status, "invalid": invalid, "session_id": sid}
    json.dump(meta, open(os.path.join(d, "meta.json"), "w"))
    json.dump({**{k: v for k, v in s.items() if k not in ("usage", "answer")}, "cost_usd": cost, "wall_s": round(t_end - t_start, 1),
               "status": status, "invalid": invalid, "banner": banner}, open(os.path.join(d, "interactive.json"), "w"), indent=1)
    if task == "game":
        verdict = game_score(game_log)
    else:
        r = scorer.score(d)
        verdict = f"{'PASS' if r['passed'] else 'FAIL'} {r['notes'] if r['notes'] else ''}"
    cost_s = f"${cost:.3f}" if cost is not None else "n/a"
    tag_s = "INVALID(" + invalid + ")" if invalid else ("ok" if finished else status.upper())
    line = (f"{tag:<34} {tag_s}  wall {t_end - t_start:6.1f}s  turns {s['turns']}  REPL {s['repl_runs']}  direct {s['direct_calls']}  "
            f"in-code {s['code_calls']}  img {s['images']}  in {s['input_tokens']} out {s['output_tokens']}  {cost_s}  banner={banner!r}  -> {verdict}")
    print(line, flush=True)
    return line


def main():
    ap = argparse.ArgumentParser(description="Interactive Claude Code (Code Mode) benchmark runner")
    ap.add_argument("--models", default="claude-haiku-5-5:low,claude-sonnet-5-5:medium")
    ap.add_argument("--tasks", default="a,b,c,d")
    ap.add_argument("--mcp-config", default=os.path.join(REPO, "deskpilot.mcp.json"))
    ap.add_argument("--out", default=os.path.join(HERE, "runs", "i" + time.strftime("%Y%m%d-%H%M%S")))
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--popup", default="random", choices=["random", "always", "never"])
    ap.add_argument("--code-mode", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--prompt-file", help="game mode: the prompt text ({log} = the session's game log)")
    ap.add_argument("--game-log", help="game mode: where the game writes its log (scored from it)")
    a = ap.parse_args()
    if bool(a.prompt_file) != bool(a.game_log):
        sys.exit("--prompt-file and --game-log go together")
    if a.prompt_file:
        a.tasks = "game"
    a.out = os.path.realpath(a.out)
    a.mcp_config = os.path.realpath(a.mcp_config)
    os.makedirs(a.out, exist_ok=True)
    print(f"results in {a.out}  (code mode {'on' if a.code_mode else 'off'}, tmux -L {SOCKET})", flush=True)
    scorer = load_module("webtask_score", "score.py")
    models = [(m.split(":")[0], m.split(":")[1] if ":" in m else "medium") for m in a.models.split(",")]
    tasks = a.tasks.split(",")
    prompt_text = open(a.prompt_file).read().strip() if a.prompt_file else ""
    n = len(models) * len(tasks)
    lines = []
    try:
        for model, effort in models:
            for task in tasks:
                log = ""
                if a.game_log:
                    root, ext = os.path.splitext(os.path.realpath(a.game_log))
                    log = a.game_log if n == 1 else f"{root}-{model}-{effort}{ext}"
                    log = os.path.realpath(log)
                lines.append(run_session(a, model, effort, task, scorer, a.mcp_config, prompt_text, log))
    finally:
        tmux("kill-server")  # only ever our own socket (-L dp-bench)
        left = tmux("ls")
        print(f"tmux -L {SOCKET}: " + ("gone" if left.returncode else "STILL RUNNING: " + left.stdout.strip()), flush=True)
    print("ALL DONE")
    if not a.prompt_file:
        subprocess.run([sys.executable, os.path.join(HERE, "score.py"), a.out])


if __name__ == "__main__":
    main()
