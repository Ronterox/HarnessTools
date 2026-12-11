"""Show the feature checkout's baseline and subsequent saved text changes on a live aiblob map."""

from datetime import datetime, timezone
from pathlib import Path
import os
import subprocess
import sys
import tempfile
from threading import Thread
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from diffs import BodySink
from live import dumps
from liveserve import serve
from replay import Step
from timeline import Analyzer, Compactor, SCHEMA, _line_delta


def git(app, *args):
    return subprocess.check_output(["git", "-C", str(app), *args])


def source_text(raw):
    if b"\0" not in raw:
        try:
            return raw.decode()
        except UnicodeDecodeError:
            pass
    return None


def baseline(app):
    rev = git(app, "rev-list", "--max-parents=0", "HEAD").decode().strip()
    files = {}
    for entry in git(app, "ls-tree", "-rz", rev).split(b"\0"):
        if not entry:
            continue
        meta, rel = entry.split(b"\t", 1)
        mode, _, oid = meta.split()
        if not mode.startswith(b"100") or rel == b".gitignore":
            continue
        value = source_text(git(app, "cat-file", "blob", oid))
        if value is not None:
            files[os.fsdecode(rel)] = value
    return files


def saved_files(app):
    files = {}
    paths = git(app, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
    for rel in set(paths.split(b"\0")) - {b"", b".gitignore"}:
        name = os.fsdecode(rel)
        path = app / name
        if path.resolve() != path or not path.is_file():
            continue
        try:
            value = source_text(path.read_bytes())
        except FileNotFoundError:  # atomic saves can rename between listing and reading
            continue
        if value is not None:
            files[name] = value
    return files


def watch(app):
    app = app.resolve()
    with tempfile.TemporaryDirectory(prefix="aiblob-worktree-") as temp:
        store = Path(temp)
        (store / "diffs").mkdir()
        (store / "head.json").write_text(dumps(dict(root=str(app), schema=SCHEMA)))
        analyzer = Analyzer(timings=False)
        compact = Compactor()
        analyzer.sink = BodySink(str(store / "diffs/bodies.ndjson"))
        before = {}
        with (
            (store / "steps.ndjson").open("w") as steps,
            (store / "diffs/steps.ndjson").open("w") as diffs,
        ):

            def append(snapshot, index, label):
                changed = sorted(
                    p
                    for p in before.keys() | snapshot.keys()
                    if before.get(p) != snapshot.get(p)
                )
                if index and not changed:
                    return False
                added = removed = 0
                for p in changed:
                    a, r = _line_delta(before.get(p, ""), snapshot.get(p, ""))
                    added += a
                    removed += r
                stamp = datetime.now(timezone.utc).isoformat()
                subject = ", ".join(changed)
                description = "Pre-feature revision" if not index else subject
                step = Step(
                    index,
                    stamp,
                    label,
                    subject,
                    description,
                    index,
                    added,
                    removed,
                    session="Worktree",
                    author="worktree",
                    content=snapshot,
                )
                row = compact.push(analyzer.step(step, snapshot))
                analyzer.sink.flush()
                diffs.write(dumps(analyzer.fv) + "\n")
                diffs.flush()
                steps.write(dumps(row) + "\n")
                steps.flush()
                analyzer.evict()
                return True

            before_start = baseline(app)
            append(before_start, 0, "Baseline")
            before = before_start
            current = saved_files(app)
            last = int(append(current, 1, "Changes already on disk"))
            before = current
            srv, _, stop, poll = serve(str(store), str(store / "labels.json"), port=0)
            http = Thread(target=srv.serve_forever, daemon=True)
            http.start()
            print(f"http://127.0.0.1:{srv.server_port}/index.html?live=1", flush=True)
            try:
                while True:
                    time.sleep(0.6)
                    current = saved_files(app)
                    if append(current, last + 1, "Saved change"):
                        last += 1
                        before = current
            except KeyboardInterrupt:
                pass
            finally:
                stop.set()
                srv.shutdown()
                srv.server_close()
                http.join()
                poll.join()
                analyzer.sink.close()
