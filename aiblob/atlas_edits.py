"""Execute one fixed, pinned edit in a disposable checkout for both Atlas trial views."""
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "demo/edit-cases.json"
PROJECT = ROOT.parent / "test-webapp"


def clock_ms():
    return time.monotonic_ns() / 1e6


def assignment(arm):
    manifest = json.loads(MANIFEST.read_bytes())
    first = arm // 2 % 2
    result = []
    for number in range(2):
        family = ("list-order", "health-type")[first ^ number]
        changed = bool((arm // 4) ^ number)
        case = next(item for item in manifest["cases"] if item["family"] == family and item["changed"] == changed)
        result.append((case, "Atlas" if (arm % 2) == number else "Git diff"))
    return result


def setup(arm):
    return [{"brief": case["brief"], "probe": case["probe"], "presentation": mode}
            for case, mode in assignment(arm)]


def command(args, folder):
    return subprocess.run(args, cwd=folder, capture_output=True, check=True, timeout=8,
                          encoding="utf-8").stdout


def probe(folder, case):
    data = folder / "seed.json"
    data.write_text(json.dumps(case["probe"]["seed"]))
    return json.loads(command(["node", str(ROOT / "demo/probe-edit.mjs"), str(folder / case["file"]),
                               str(data), case["probe"]["method"], case["probe"]["path"]], folder))


def run_edit(arm, index):
    case, mode = assignment(arm)[index]
    revision = json.loads(MANIFEST.read_bytes())["revision"]
    name = case["file"]
    original = command(["git", "show", f"{revision}:{name}"], PROJECT)
    changed = original
    for edit in case["edits"]:
        if changed.count(edit["before"]) != 1:
            raise ValueError("Edit does not match the pinned fixture")
        changed = changed.replace(edit["before"], edit["after"])
    with TemporaryDirectory(prefix="atlas-saved-edit-") as temp:
        folder = Path(temp)
        source = folder / name
        source.write_text(original)
        command(["git", "init", "-q"], folder)
        command(["git", "add", "--", name], folder)
        before = probe(folder, case)
        pending = folder / "pending"
        pending.write_text(changed)
        pending.replace(source)
        saved = clock_ms()
        patch = command(["git", "diff", "--no-ext-diff", "--no-color", "--unified=1", "--", name], folder)
        after = probe(folder, case)
        if not patch or {"before": before, "after": after} != case["expected"]:
            raise ValueError("Execution disagrees with the fixture key")
    return {"savedMs": saved, "preparedMs": clock_ms(), "presentation": mode,
            "glance": case["glance"] if mode == "Atlas" else patch,
            "evidence": {"case": case["id"], "revision": revision, "file": name, "diff": patch,
                         "manifestSha256": hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
                         "editedSha256": hashlib.sha256(changed.encode()).hexdigest(),
                         "probe": case["probe"], "before": before, "after": after,
                         "changed": case["changed"], "what": case["what"],
                         "prediction": case["prediction"], "reason": case["reason"]}}
