#!/usr/bin/env python3
"""Score web-task benchmark sessions (stdlib only).

  python3 score.py RUN_DIR [RUN_DIR ...] [--json]
RUN_DIR is a run_bench.sh output dir (holding <model>-<effort>-<task>/ sessions) or one session dir.
Per session: pass/fail from the site log (+ the answer's facts), wall time (site ready -> session end, so the
Firefox boot is excluded), model turns, tool calls by name, images returned to the model, input/output tokens, cost.
"""
import glob
import importlib.util
import json
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("webtask_checks", os.path.join(HERE, "checks.py"))
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)


def read_stream(path):
    calls, images, result, last_text = Counter(), 0, None, ""
    try:
        lines = open(path).read().splitlines()
    except FileNotFoundError:
        lines = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") == "assistant":
            for b in e["message"].get("content", []):
                if b.get("type") == "tool_use":
                    calls[b["name"].split("__")[-1]] += 1
                elif b.get("type") == "text" and b.get("text", "").strip():
                    last_text = b["text"]
        elif e.get("type") == "user":
            content = e["message"].get("content", [])
            for b in content if isinstance(content, list) else []:
                if b.get("type") == "tool_result" and isinstance(b.get("content"), list):
                    images += sum(1 for x in b["content"] if x.get("type") == "image")
        elif e.get("type") == "result":
            result = e
    return calls, images, result, last_text


def score(d):
    meta = json.load(open(os.path.join(d, "meta.json")))
    calls, images, result, last_text = read_stream(os.path.join(d, "stream.jsonl"))
    answer = (result or {}).get("result") or last_text
    events = C.load_events(os.path.join(d, "site.jsonl"))
    verdict = C.check(meta["task"], events, answer)
    ready = next((e["t"] for e in events if e["ev"] == "ready"), meta["t_start"])
    u = (result or {}).get("usage", {})
    cache = u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
    return {"session": os.path.basename(d), "model": meta["model"], "effort": meta["effort"], "task": meta["task"],
            "passed": verdict["passed"], "actions_ok": verdict["actions"], "answer_ok": verdict["answer"],
            "notes": verdict["notes"], "wall_s": round(meta["t_end"] - ready, 1), "turns": (result or {}).get("num_turns"),
            "tool_calls": dict(calls), "n_calls": sum(calls.values()), "images": images,
            "input_tokens": u.get("input_tokens", 0) + cache, "cached_input_tokens": cache,
            "output_tokens": u.get("output_tokens", 0), "cost_usd": (result or {}).get("total_cost_usd"),
            "finished": bool(result) and not result.get("is_error"), "exit": meta["exit"], "answer": answer}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit(__doc__)
    dirs = []
    for a in args:
        dirs += [os.path.dirname(p) for p in sorted(glob.glob(os.path.join(a, "meta.json")) + glob.glob(os.path.join(a, "*", "meta.json")))]
    rows = [score(d) for d in dirs]
    if "--json" in sys.argv:
        print(json.dumps(rows, indent=1))
        return
    for r in rows:
        calls = " ".join(f"{k}:{v}" for k, v in sorted(r["tool_calls"].items(), key=lambda kv: -kv[1]))
        cost = f"${r['cost_usd']:.3f}" if r["cost_usd"] is not None else "n/a"
        print(f"{r['session']:<34} {'PASS' if r['passed'] else 'FAIL'}  {r['wall_s']:>6.1f}s  turns {r['turns'] if r['turns'] is not None else '-':>3}  "
              f"calls {r['n_calls']:>3} ({calls})  img {r['images']}  in {r['input_tokens']}  out {r['output_tokens']}  {cost}"
              + ("" if r["finished"] else f"  [no clean result, exit {r['exit']}]"))
        for n in r["notes"]:
            print(f"    - {n}")
    by = {}
    for r in rows:
        by.setdefault((r["model"], r["effort"]), []).append(r)
    if len(by) > 0:
        print("\nper model:  passed  mean wall  mean turns  mean calls  total cost")
        for (m, e), rs in by.items():
            n = len(rs)
            turns = [r["turns"] for r in rs if r["turns"] is not None]
            print(f"{m}:{e:<8} {sum(r['passed'] for r in rs)}/{n}  {sum(r['wall_s'] for r in rs) / n:>8.1f}s  "
                  f"{(sum(turns) / len(turns) if turns else 0):>10.1f}  {sum(r['n_calls'] for r in rs) / n:>10.1f}  "
                  f"${sum(r['cost_usd'] or 0 for r in rs):.3f}")


if __name__ == "__main__":
    main()
