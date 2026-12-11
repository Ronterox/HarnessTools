"""Serve the three static maps and optionally save map review trials on loopback."""
import argparse
import atlas_edits
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
from tempfile import NamedTemporaryFile
from threading import Lock

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
LOCK = Lock()
LIMIT = 12 * 1024 * 1024


class StudyHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        if self.server.runs:
            self.send_header("X-Aiblob-Study", "1")
        super().end_headers()

    def json_reply(self, data):
        raw = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/atlas/edit-trial/clock":
            return self.json_reply({"serverMs": atlas_edits.clock_ms()})
        match = re.fullmatch(r"/atlas/edit-trial/setup/([0-7])", self.path)
        if match:
            return self.json_reply(atlas_edits.setup(int(match[1])))
        super().do_GET()

    def do_POST(self):
        edit = re.fullmatch(r"/atlas/edit-trial/save/([0-7])/([01])", self.path)
        if edit:
            host = self.headers.get("Host", "")
            if (host not in {f"{h}:{self.server.server_port}" for h in ("localhost", "127.0.0.1")}
                    or self.headers.get("Origin") != "http://" + host):
                return self.send_error(403)
            try:
                result = atlas_edits.run_edit(*(int(i) for i in edit.groups()))
            except (OSError, ValueError, subprocess.SubprocessError):
                return self.send_error(500, "Could not verify the pinned edit")
            return self.json_reply(result)
        match = re.fullmatch(r"/study/runs/([a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})", self.path)
        if not self.server.runs or not match:
            return self.send_error(404)
        host = self.headers.get("Host", "")
        if host not in {f"{h}:{self.server.server_port}" for h in ("127.0.0.1", "localhost")}:
            return self.send_error(403)
        if self.headers.get("Origin") != "http://" + host:
            return self.send_error(403)
        if self.headers.get_content_type() != "application/json":
            return self.send_error(415)
        try:
            size = int(self.headers.get("Content-Length", 0))
        except ValueError:
            return self.send_error(400)
        if not 0 < size <= LIMIT:
            return self.send_error(413)
        try:
            raw = self.rfile.read(size)
            run = json.loads(raw)
            if not (isinstance(run, dict) and run.get("id") == match[1]
                    and type(run.get("revision")) is int and run["revision"] > 0
                    and run.get("version") == 1 and isinstance(run.get("responses"), list)):
                return self.send_error(400)
        except (ValueError, RecursionError):
            return self.send_error(400)
        dest = self.server.runs / (match[1] + ".json")
        with LOCK:
            if dest.exists() and json.loads(dest.read_bytes())["revision"] >= run["revision"]:
                return self.send_error(409, "A newer or equal revision is already saved")
            with NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
                tmp.write(raw)
            Path(tmp.name).replace(dest)
        self.send_response(204)
        self.end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8798)
    parser.add_argument("--verbose", action="store_true", help="save study reports outside the served web directory")
    parser.add_argument("--runs", type=Path, default=ROOT / ".study-runs")
    args = parser.parse_args()
    runs = args.runs.resolve() if args.verbose else None
    if runs:
        if runs.is_relative_to(WEB):
            parser.error("choose a report directory outside the served web directory")
        runs.mkdir(mode=0o700, parents=True, exist_ok=True)
    with ThreadingHTTPServer(("127.0.0.1", args.port), partial(StudyHandler, directory=str(WEB))) as httpd:
        httpd.runs = runs
        print(f"http://127.0.0.1:{httpd.server_port}/study.html", flush=True)
        httpd.serve_forever()


if __name__ == "__main__":
    main()
