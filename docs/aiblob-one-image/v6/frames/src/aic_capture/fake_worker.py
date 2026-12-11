"""Write a fake worker transcript (Claude Code's JSONL format, as aic/tests build it) for the throwaway project,
and apply the edit it describes to app.py. No model is involved.

usage: python3 fake_worker.py PROJ TRANSCRIPT
"""
import json
import sys

proj, tpath = sys.argv[1], sys.argv[2]


def rec_user(text, uid, parent=None, ts="2026-12-06T10:00:00Z"):
    return {"type": "user", "uuid": uid, "parentUuid": parent, "timestamp": ts,
            "message": {"role": "user", "content": text}}


def rec_asst(blocks, uid, stop=None, ts="2026-12-06T10:00:01Z"):
    return {"type": "assistant", "uuid": uid, "timestamp": ts,
            "message": {"role": "assistant", "model": "claude-opus-5-5", "content": blocks, "stop_reason": stop,
                        "usage": {"input_tokens": 12000, "output_tokens": 300,
                                  "cache_read_input_tokens": 30000, "cache_creation_input_tokens": 0}}}


def rec_result(tid, result, uid, ts="2026-12-06T10:00:02Z"):
    return {"type": "user", "uuid": uid, "timestamp": ts, "toolUseResult": result,
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": "ok"}]}}


app = proj + "/app.py"
old = 'def main():\n    print("hi")\n'
new = 'def greet(name):\n    return "Hello, %s!" % name\n\n\ndef main():\n    print(greet("world"))\n'
recs = [
    rec_user("add a greet(name) function to app.py and use it in main", "u1", "r0"),
    rec_asst([{"type": "text", "text": "I'll add greet() to app.py and call it from main."}], "a1", "tool_use"),
    rec_asst([{"type": "tool_use", "id": "T1", "name": "Edit",
               "input": {"file_path": app, "old_string": old, "new_string": new}}], "a2", "tool_use"),
    rec_result("T1", {"filePath": app, "structuredPatch": [
        {"oldStart": 4, "oldLines": 2, "newStart": 4, "newLines": 6,
         "lines": ["-def main():", '-    print("hi")', "+def greet(name):", '+    return "Hello, %s!" % name',
                   "+", "+", "+def main():", '+    print(greet("world"))']}]}, "u2"),
    rec_asst([{"type": "text", "text": "Done: greet(name) returns the greeting; main prints greet(\"world\")."}],
             "a3", "end_turn"),
]
src = open(app).read()
open(app, "w").write(src.replace(old, new))
with open(tpath, "a") as f:
    for r in recs:
        f.write(json.dumps(r) + "\n")
print("wrote", len(recs), "records")
