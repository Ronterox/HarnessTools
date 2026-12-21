#!/usr/bin/env python3
"""Helpers for run_bench.sh.

  prep.py config --mcp-config FILE --out FILE --site-json FILE --dir DIR
      Writes the session's MCP config: the deskpilot server from FILE (any build: command, args, env), run
      through boot_server.py with that build's own interpreter, so Firefox is open before the model starts.
  prep.py prompt --task a --site-json FILE
      Prints the session prompt.
"""
import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SITE_NAMES = {"northwind": "Northwind Portal", "ledgerline": "Ledgerline Trading"}


def interpreter(command):
    """The python that runs `command`: itself, or the one in a console script's shebang."""
    path = shutil.which(command) or command
    if os.path.basename(path).startswith("python"):
        return path
    with open(path, "rb") as f:
        first = f.readline().decode(errors="replace").strip()
    if first.startswith("#!"):
        parts = first[2:].split()
        if os.path.basename(parts[0]) == "env" and len(parts) > 1:
            return shutil.which(parts[-1]) or parts[-1]
        return parts[0]
    return sys.executable


def config(a):
    cfg = json.load(open(a.mcp_config))["mcpServers"]
    name = "deskpilot" if "deskpilot" in cfg else next(iter(cfg))
    srv = cfg[name]
    for d in filter(None, srv.get("env", {}).get("PYTHONPATH", "").split(os.pathsep)):
        if not os.path.isdir(d):  # else the "baseline" would silently run the installed (current) code
            sys.exit(f"prep.py: PYTHONPATH dir {d} of {a.mcp_config} is missing; refusing to run")
    site = json.load(open(a.site_json))
    task = next((t for t in json.load(open(os.path.join(HERE, "tasks.json")))["tasks"] if t["id"] == a.task), {})
    env = {**srv.get("env", {}),
           "WEBTASK_START_URL": task.get("url", site["start"]), "WEBTASK_BASE": site["northwind"].rstrip("/"),
           "WEBTASK_LOG": os.path.join(a.dir, "site.jsonl"), "WEBTASK_PROFILE": os.path.join(a.dir, "ff"),
           "WEBTASK_READY": os.path.join(a.dir, "ready.json")}
    out = {"mcpServers": {"deskpilot": {"type": "stdio", "command": interpreter(srv["command"]),
                                        "args": [os.path.join(HERE, "boot_server.py")], "env": env}}}
    json.dump(out, open(a.out, "w"), indent=1)


def prompt(a):
    tasks = {t["id"]: t for t in json.load(open(os.path.join(HERE, "tasks.json")))["tasks"]}
    t = tasks[a.task]
    site = json.load(open(a.site_json))
    text = t["task"].format(port=site["port"])
    loaded = f"{SITE_NAMES[t['start']]} loaded" if t["start"] in SITE_NAMES else "a blank tab"
    print(f"Firefox is already open on the sandbox display with {loaded}; the window is "
          f"'firefox'. You can only use the deskpilot tools. Task: {text}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("config")
    c.add_argument("--mcp-config", required=True)
    c.add_argument("--out", required=True)
    c.add_argument("--site-json", required=True)
    c.add_argument("--dir", required=True)
    c.add_argument("--task", default="")
    c.set_defaults(fn=config)
    p = sub.add_parser("prompt")
    p.add_argument("--task", required=True)
    p.add_argument("--site-json", required=True)
    p.set_defaults(fn=prompt)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
