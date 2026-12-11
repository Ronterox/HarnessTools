"""Prepare or run a feature-ownership study in an independent local checkout."""

import argparse
from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import shlex
import subprocess
import sys
import uuid

from check import check

HERE = Path(__file__).resolve().parent
AIBLOB = HERE.parents[1]
BASE = "cf4d015486a1f865a4014764e746e45a27d7a65d"
FILES = [".gitignore", "server.js", "public/index.html", "test.js"]
PLAN = """# Before editing

What does the current app do from a browser action through a restart? Where did you verify that?

Which boundaries does the new feature cross? What will each part own, and why?

Describe a plausible alternative and predict one user-visible outcome that would differ.

What will you run to verify your prediction and one neighboring behavior?
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def git(app, *args):
    return subprocess.check_output(["git", "-C", str(app), *args])


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


def make_map(app, out):
    # Existing aiblob parser, export and viewer, all scoped to the baseline snapshot.
    sys.path.insert(0, str(AIBLOB))
    from replay import Step
    from diffs import Static
    from timeline import analyzed_steps, compact, SCHEMA

    files = {p: (app / p).read_text() for p in FILES if p != ".gitignore"}
    out.mkdir()
    writer = Static(str(out / "timeline.diffs"))
    step = Step(0, "2026-01-01T00:00:00Z", "Snapshot", "", "", 0, content=files)
    steps = compact(analyzed_steps([(step, files)], timings=False, diffs=writer))
    writer.close()
    save(
        out / "timeline.json",
        dict(root="Todos", session="Pre-feature snapshot", schema=SCHEMA, steps=steps),
    )
    for name in ["index.html", "review.css", "review.js"]:
        (out / name).symlink_to(AIBLOB / "web" / name)


def prepare(folder):
    folder.mkdir(parents=True, exist_ok=False)
    app = folder / "app"
    app.mkdir()
    for name in FILES:
        out = app / name
        out.parent.mkdir(exist_ok=True)
        out.write_bytes(git(AIBLOB.parent / "test-webapp", "show", f"{BASE}:{name}"))
    git(app, "init", "-q")
    git(app, "add", ".")
    git(
        app,
        "-c",
        "user.name=Study",
        "-c",
        "user.email=study@localhost",
        "-c",
        "commit.gpgSign=false",
        "commit",
        "-qm",
        "Pre-feature snapshot",
    )
    (folder / "BRIEF.md").write_bytes((HERE / "brief.md").read_bytes())
    (folder / "design.md").write_text(PLAN)
    script = folder / "trial"
    script.write_text(
        "#!/bin/sh\nexec "
        + shlex.quote(str(AIBLOB / ".venv/bin/python"))
        + " "
        + shlex.quote(str(Path(__file__).resolve()))
        + " --workspace "
        + shlex.quote(str(folder))
        + ' "$@"\n'
    )
    script.chmod(0o755)
    arm = secrets.choice(["editor", "editor + baseline map"])
    if arm != "editor":
        make_map(app, folder / "map")
    record = dict(
        id=str(uuid.uuid4()),
        scope="feature-undo-v1",
        base=BASE,
        condition=arm,
        prepared_at=now(),
        started_at=None,
        checks=[],
        finished_at=None,
    )
    save(folder / "report.json", record)
    print(f"Prepared {folder}\nStart with {script} start")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workspace", type=Path)
    ap.add_argument(
        "action",
        choices=(
            "prepare",
            "start",
            "plan",
            "check",
            "finish",
            "map",
            "live-map",
            "verify",
        ),
    )
    a = ap.parse_args()
    if a.action == "prepare":
        folder = a.workspace or (
            AIBLOB / ".study-runs" / ("feature-" + uuid.uuid4().hex[:10])
        )
        prepare(folder.resolve())
        return
    if not a.workspace:
        ap.error("use the trial launcher in the prepared workspace")
    folder = a.workspace.resolve()
    path, app = folder / "report.json", folder / "app"
    r = json.loads(path.read_text())
    if a.action == "live-map":
        from worktree import watch

        if r["started_at"] and not r["finished_at"]:
            with (folder / "live-map-starts.log").open("a") as log:
                print(now(), file=log)
        watch(app)
        return
    if a.action == "verify":
        current = check(app)
        for name, result in current.items():
            print(f"{name}: {result}")
        sys.exit(int(any(value != "pass" for value in current.values())))
    if r["finished_at"]:
        print("Completed report:", path)
        return
    if a.action == "start":
        if not r["started_at"]:
            r["familiarity"] = dict(
                product=input("Experience using this kind of app? "),
                code=input(
                    "Which parts of this particular codebase or feature have you seen before? "
                ),
            )
            r["started_at"] = now()
            save(path, r)
        print((folder / "BRIEF.md").read_text())
        print(
            f"Working directory: {app}\nDesign worksheet: {folder}/design.md\nCondition: {r['condition']}"
        )
        if r["condition"] != "editor":
            print(f"Open the baseline map with {folder}/trial map")
        return
    if not r["started_at"]:
        ap.error("run trial start first")
    if a.action == "map":
        if r["condition"] == "editor":
            ap.error("this assignment uses your editor and the running app")
        with ThreadingHTTPServer(
            ("127.0.0.1", 0),
            partial(SimpleHTTPRequestHandler, directory=str(folder / "map")),
        ) as srv:
            print(f"http://127.0.0.1:{srv.server_port}/index.html", flush=True)
            with (folder / "map-starts.log").open("a") as log:
                print(now(), file=log)
            srv.serve_forever()
        return
    base_commit = git(app, "rev-list", "--max-parents=0", "HEAD").decode().strip()
    if a.action == "plan":
        text = (folder / "design.md").read_text()
        if "plan" in r or text.strip() == PLAN.strip():
            ap.error(
                "the prediction is already recorded or the worksheet is still blank"
            )
        r["plan"] = dict(
            at=now(),
            text=text,
            workspace_status=git(app, "status", "--short").decode(),
            changed_from_baseline=git(app, "diff", "--name-only", base_commit)
            .decode()
            .splitlines(),
        )
        save(path, r)
        print("Prediction recorded. Implement and test in", app)
        return
    if "plan" not in r:
        ap.error("record your pre-edit design with trial plan first")
    started_check = now()
    result = check(app)
    r["checks"].append(
        dict(command=a.action, started_at=started_check, at=now(), results=result)
    )
    save(path, r)
    for k, v in result.items():
        print(f"{k}: {v}")
    if a.action == "finish":
        r["reflection"] = input(
            "What did your prediction miss? Where did the editor or map help? Include interruptions, AI help and anything still unverified. "
        )
        r["finished_at"] = now()
        map_log = folder / "map-starts.log"
        r["map_server_started_at"] = (
            map_log.read_text().splitlines() if map_log.exists() else []
        )
        live_log = folder / "live-map-starts.log"
        r["live_map_started_at"] = (
            live_log.read_text().splitlines() if live_log.exists() else []
        )
        # Capture newly added source as well as tracked edits without changing the editor's index.
        r["tracked_patch"] = git(app, "diff", "--binary", base_commit).decode()
        r["new_text_files"] = {}
        for name in (
            git(app, "ls-files", "--others", "--exclude-standard", "-z")
            .decode()
            .split("\0")
        ):
            f = app / name
            if name and f.is_file() and not f.is_symlink():
                try:
                    r["new_text_files"][name] = f.read_text()
                except UnicodeDecodeError:
                    pass
        save(path, r)
        print("Study report:", path)
    if any(v != "pass" for v in result.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
