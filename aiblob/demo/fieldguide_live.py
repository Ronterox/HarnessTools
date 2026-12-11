"""Review a disposable test-webapp checkout. Use --example, --case ID, or --verify APP."""
import argparse
import difflib
import hashlib
import json
import os
import shlex
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
AIBLOB = HERE.parent
REPO = AIBLOB.parent / "test-webapp"
REV = "92b79ca3283b6d4d8653ea62f0b822c91dfa309e"
MANIFEST = HERE / "edit-cases.json"
REGIONS = {
    "server.js": [(8, 31, "Load saved list"), (33, 34, "Undo memory"), (36, 39, "Shared disk writer"),
                  (54, 56, "URL parsing"), (60, 62, "Health response"), (63, 65, "List response"),
                  (66, 79, "Create task"), (80, 92, "Clear completed"), (93, 100, "Restore batch"),
                  (101, 115, "Toggle or delete"), (117, 119, "HTTP failure")],
    "public/index.html": [(17, 25, "Page controls"), (27, 34, "Tab state"), (36, 54, "Filters"),
                          (56, 70, "Refresh view"), (72, 77, "Clear button"), (79, 83, "Undo button"),
                          (85, 112, "Task row"), (114, 117, "Fetch list"), (119, 131, "Add form")],
    "test.js": [(1, 581, "Regression tests")],
}


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def cases():
    manifest = json.loads(MANIFEST.read_text())
    if manifest["revision"] != REV:
        raise ValueError("Case manifest uses another revision")
    return manifest["cases"]


@dataclass(frozen=True)
class Entry:
    mode: str
    raw: bytes


def baseline():
    files = {}
    for record in git(REPO, "ls-tree", "-rz", REV).split(b'\0'):
        if record:
            meta, name = record.split(b'\t', 1)
            mode, _, oid = meta.split()
            files[os.fsdecode(name)] = Entry(mode.decode(), git(REPO, "cat-file", "blob", oid))
    return files


def inventory(app, mtimes=None):
    files = {}

    def visit(directory):
        for item in os.scandir(directory):
            if item.name == ".git":
                continue
            p = Path(item.path)
            observed = item.stat(follow_symlinks=False)
            mode = observed.st_mode
            if stat.S_ISDIR(mode):
                visit(p)
                continue
            if stat.S_ISREG(mode):
                entry = Entry("100755" if mode & stat.S_IXUSR else "100644", p.read_bytes())
            elif stat.S_ISLNK(mode):
                entry = Entry("120000", os.fsencode(os.readlink(p)))
            else:
                entry = Entry("special", str(stat.S_IFMT(mode)).encode())
            name = str(p.relative_to(app))
            files[name] = entry
            if mtimes is not None:
                mtimes[name] = observed.st_mtime_ns // 1_000_000

    visit(app)
    return files


def digest(tree):
    h = hashlib.sha256()
    for name, entry in sorted(tree.items()):
        h.update(os.fsencode(name) + b'\0' + entry.mode.encode() + b'\0' + hashlib.sha256(entry.raw).digest())
    return h.hexdigest()


def as_lines(entry):
    if entry is None:
        return []
    if b'\0' in entry.raw or entry.mode == "special":
        return None
    try:
        return entry.raw.decode().splitlines(keepends=True)
    except UnicodeDecodeError:
        return None


def identity(entry):
    if entry is not None:
        return {"bytes": len(entry.raw), "sha256": hashlib.sha256(entry.raw).hexdigest(), "mode": entry.mode}


def changes(before, after, tracked, focus):
    result = []
    for name in sorted(before.keys() | after.keys()):
        old, new = before.get(name), after.get(name)
        if old == new:
            continue
        kind = "added" if old is None else "deleted" if new is None else "modified"
        a, b = as_lines(old), as_lines(new)
        scopes = []
        patch = []
        if a is not None and b is not None:
            diff = difflib.unified_diff(a, b, 'a/' + name if old else '/dev/null',
                                        'b/' + name if new else '/dev/null', n=3)
            for line in diff:
                patch.append(line if line.endswith('\n') else line + '\n\\ No newline at end of file\n')
            for op, start, end, _, _ in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
                if op != 'equal':
                    scopes.extend(label for lo, hi, label in REGIONS.get(name, [])
                                  if start + 1 <= hi and max(end, start + 1) >= lo)
        result.append(dict(file=name, kind=kind, outside=name != focus, untracked=new is not None and name not in tracked,
                           scopes=list(dict.fromkeys(scopes)), diff=''.join(patch), before=identity(old), after=identity(new)))
    return result


def load_example(app):
    raw = (AIBLOB / 'web/fieldguide/snapshot.js').read_text()
    patch = json.loads(raw.removeprefix('const SNAPSHOT = ').removesuffix(';\n'))['runs']['both']['diff']
    subprocess.run(['git', 'apply', '--whitespace=nowarn', '-'], cwd=app, input=patch.encode(), check=True)


def apply_case(app, case):
    file = app / case['file']
    content = file.read_text()
    for edit in case['edits']:
        if content.count(edit['before']) != 1:
            raise ValueError('Case edit does not match fixture: ' + case['id'])
        content = content.replace(edit['before'], edit['after'])
    file.write_text(content)


def probe(tree, selected):
    if any(e.mode not in ('100644', '100755') for e in tree.values()):
        return {k: {"error": "Replay requires a tree of regular files; inspect the inventory."} for k in selected}
    with tempfile.TemporaryDirectory(prefix='guide-replay-') as directory:
        app = Path(directory) / 'app'
        app.mkdir()
        for name, entry in tree.items():
            path = app / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(entry.raw)
            path.chmod(int(entry.mode, 8) & 0o777)
        try:
            out = subprocess.run(['node', HERE / 'fieldguide_probe.mjs', app, directory], text=True,
                                 input=json.dumps(selected), capture_output=True, timeout=35, check=True)
            return json.loads(out.stdout)
        except (subprocess.SubprocessError, ValueError, OSError) as error:
            return {k: {"error": str(error)} for k in selected}


def reverse_rule(tree, name, old, new):
    entry = tree.get(name)
    if entry and entry.raw.count(new.encode()) == 1:
        return {**tree, name: Entry(entry.mode, entry.raw.replace(new.encode(), old.encode(), 1))}


def verify(before, after):
    start = time.perf_counter()
    selected = {'undo': None}
    for case in cases():
        selected[case['family']] = case['probe']
    left, right = probe(before, selected), probe(after, selected)
    rules = {}
    def isolate(key, name, old, new, reason):
        reverted = reverse_rule(after, name, old, new)
        if reverted:
            alt = probe(reverted, {key: selected[key]})[key]
            rules[key] = dict(file=name, line=after[name].raw.split(new.encode(), 1)[0].count(b'\n') + 1,
                              old=old, new=new, reason=reason, reverted=alt)
    isolate('undo', 'server.js', 'JSON.stringify({ nextId, todos }', 'JSON.stringify({ nextId, todos, lastCleared }',
            'The writer includes the cleared batch in the file read on startup.')
    matches = []
    for case in cases():
        edit = case['edits'][-1]
        isolate(case['family'], case['file'], edit['before'], edit['after'], case['reason'])
        expected = case['expected']
        source = after.get(case['file'])
        if source and all(e['after'].encode() in source.raw for e in case['edits']):
            matches.append(dict(id=case['id'], family=case['family'], matchesExpected=(
                left[case['family']] == expected['before'] and right[case['family']] == expected['after'])))
    return dict(version=digest(after), before=left, after=right, rules=rules, cases=matches,
                verificationMs=round((time.perf_counter() - start) * 1000))


def predictions(after):
    js = after.get('server.js')
    if not js:
        return []
    hints = []
    if b'JSON.stringify({ nextId, todos, lastCleared }' in js.raw:
        restored = b'lastCleared = batch;' in js.raw
        hints.append(dict(family='undo', text=('Saving the removed batch and loading it at startup should let another client undo after restart.'
                                               if restored else 'The file gains a cleared batch. Check whether startup restores it.')))
    for case in cases():
        rule = case['edits'][-1]['after'].encode()
        if rule in js.raw:
            hints.append(dict(family=case['family'], text=case['reason']))
    return hints


def read_view(app, before, focus, intent):
    mtimes = {}
    after = inventory(app, mtimes)
    tracked = {os.fsdecode(item) for item in git(app, 'ls-files', '-z').split(b'\0') if item}
    return dict(app=str(app), revision=REV, version=digest(after), focus=focus, intent=intent, mtimes=mtimes,
                files=[dict(file=name, before=identity(before.get(name)), after=identity(after.get(name)))
                       for name in sorted(before.keys() | after.keys())],
                beforeCount=len(before), afterCount=len(after), predictions=predictions(after), changes=changes(before, after, tracked, focus),
                command=shlex.join(['python3', str(Path(__file__).resolve()), '--verify', str(app)]))


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, app, originals, focus, intent, **kwargs):
        self.app, self.originals, self.focus, self.intent = app, originals, focus, intent
        super().__init__(*args, directory=AIBLOB / 'web', **kwargs)

    def reply(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if urlsplit(self.path).path != '/fieldguide/_edits.json':
            return super().do_GET()
        try:
            view = read_view(self.app, self.originals, self.focus, self.intent)
            receipt = self.server.receipt
            if receipt and view['version'] == receipt['version']:
                view['receipt'] = receipt
            self.reply(view)
        except (OSError, subprocess.SubprocessError) as error:
            self.reply({'error': str(error)}, 503)

    def do_POST(self):
        if self.path != '/fieldguide/_replay' or self.headers.get('Content-Type') != 'application/json':
            return self.send_error(404)
        try:
            payload = json.loads(self.rfile.read(min(int(self.headers.get('Content-Length', 0)), 200)))
            after = inventory(self.app)
            if payload.get('version') != digest(after):
                return self.reply({'error': 'Files changed before replay began.'}, 409)
            report = verify(self.originals, after)
            self.server.receipt = report
            self.reply(report)
        except (AttributeError, ValueError, OSError, subprocess.SubprocessError) as error:
            self.reply({'error': str(error)}, 503)

    def log_request(self, code='-', size='-'):
        if self.path != '/fieldguide/_edits.json' or code != 200:
            super().log_request(code, size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--focus', default='server.js')
    parser.add_argument('--intent', help='Agent-stated account displayed separately from evidence')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--example', action='store_true', help='Apply the fictional persistent Undo patch')
    mode.add_argument('--case', metavar='ID', help='Apply an exact shared benchmark mutation')
    mode.add_argument('--verify', type=Path, metavar='APP', help='Replay baseline and saved files; print JSON')
    args = parser.parse_args()
    originals = baseline()
    if args.verify:
        print(json.dumps(verify(originals, inventory(args.verify.resolve())), indent=2))
        return
    chosen = {case['id']: case for case in cases()}.get(args.case) if args.case else None
    if args.case and not chosen:
        parser.error('Choose a case from ' + str(MANIFEST))
    app = Path(tempfile.mkdtemp(prefix='aiblob-todos-'))
    subprocess.run(['git', 'clone', '-q', '--no-local', '--no-checkout', str(REPO), app], check=True)
    git(app, 'checkout', '--quiet', '--detach', REV)
    intent = args.intent
    if args.example:
        load_example(app)
        if intent is None:
            intent = 'Keep the last cleared batch available through a server restart. (Demo agent statement.)'
    if chosen:
        apply_case(app, chosen)
        if intent is None:
            intent = 'I extracted the URL base and preserved all public responses. (Fictional agent account.)'
    handler = partial(Handler, app=app, originals=originals, focus=args.focus, intent=intent)
    with ThreadingHTTPServer(('127.0.0.1', args.port), handler) as server:
        server.receipt = verify(originals, inventory(app)) if args.example or chosen else None
        print(f'Open http://127.0.0.1:{server.server_port}/fieldguide/?live=1#bench\nEdit {app}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
