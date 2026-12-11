"""Public-interface acceptance checks for the isolated to-do feature trial."""

from contextlib import contextmanager
import json
from pathlib import Path
import select
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
from browser import Browser


@contextmanager
def server(app, data):
    js = """const s=require('./server').createServer({dataFile:process.argv[1]});
    s.listen(0,'127.0.0.1',()=>console.log(s.address().port));"""
    p = subprocess.Popen(
        ["node", "-e", js, str(data)], cwd=app, stdout=subprocess.PIPE, text=True
    )
    try:
        ready, _, _ = select.select([p.stdout], [], [], 8)
        if not ready:
            raise TimeoutError("Server did not start within eight seconds")
        port = int(p.stdout.readline())
        yield f"http://127.0.0.1:{port}"
    finally:
        p.terminate()
        try:
            p.wait(3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def api(url, method="GET", path="/api/todos", body=None, expected=200):
    req = Request(
        url + path,
        method=method,
        data=json.dumps(body).encode() if body else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        res = urlopen(req, timeout=5)
    except HTTPError as e:
        res = e
    with res:
        assert res.status == expected, (
            f"{method} {path} returned {res.status}, expected {expected}"
        )
        raw = res.read()
    return json.loads(raw) if raw else None


def clear(url):
    api(url, "DELETE", "/api/todos?done=true", expected=204)


def undo(url, expected=204, *, case):
    try:
        api(url, "POST", "/api/undo-clear", expected=expected)
    except AssertionError as exc:
        raise AssertionError(f"{case}: {exc}") from exc


def add(url, title):
    return api(url, "POST", body={"title": title}, expected=201)


def toggle(url, item):
    return api(url, "PATCH", "/api/todos/" + str(item["id"]))


def recovery(app, data):
    with server(app, data) as url:
        undo(url, 409, case="Nothing has been cleared")
        a = toggle(url, add(url, "First"))
        b = add(url, "Second")
        c = toggle(url, add(url, "Third"))
        clear(url)
        clear(url)
        d = add(url, "Another client")
        undo(
            url,
            case="A no-op clear and another client adding an item preserve the undo",
        )
        assert api(url) == [a, b, c, d], (
            "Undo lost identity, order, completion state or a concurrent addition"
        )
        undo(url, 409, case="A successful undo consumes the offer")
        clear(url)
        toggle(url, b)
        clear(url)
        undo(url, case="Restore only the latest nonempty clear")
        assert [t["id"] for t in api(url)] == [b["id"], d["id"]], (
            "Latest nonempty clear must replace the earlier one"
        )
        undo(
            url,
            409,
            case="Two nonempty clears followed by one undo leave no older offer",
        )


def restart(app, data):
    data.write_text(json.dumps([{"id": 17, "title": "Legacy", "done": True}]))
    with server(app, data) as url:
        clear(url)
    with server(app, data) as url:
        assert api(url) == [], "Clear did not survive a restart"
        undo(url, 409, case="An unused offer expires on restart")
        item = toggle(url, add(url, "New"))
        assert item["id"] > 17, "An ID from the legacy save was reused"
        clear(url)
        undo(url, case="Restore the newly cleared item before restart")
    with server(app, data) as url:
        assert api(url) == [item], "Restoration did not survive restart"
        assert add(url, "Later")["id"] > item["id"], (
            "An ID from a restored item was reused"
        )


def interface(app, data):
    with server(app, data) as url:
        toggle(url, add(url, "Receipts"))
        add(url, "Groceries")
        b = Browser()
        try:
            b.goto(url + "/#active")
            b.eval("""window.findButton = re => [...document.querySelectorAll('button')]
                .find(x=>x.getClientRects().length && re.test(x.textContent.trim()));
                window.studyFindClear=()=>findButton(/^Clear completed/i);
                window.studyFindUndo=()=>findButton(/^Undo clear/i); true""")
            b.wait("window.studyFindClear() && !window.studyFindUndo()")
            b.eval("window.studyFindClear().click()")
            b.wait(
                "window.studyFindUndo() && /1/.test(window.studyFindUndo().textContent)"
            )
            b.eval("location.hash='done'")
            b.wait("window.studyFindUndo() && !document.querySelector('li')")
            b.eval("window.studyFindUndo().click()")
            b.wait(
                "document.querySelector('li')?.textContent.includes('Receipts') && !window.studyFindUndo()"
            )
            assert [t["title"] for t in api(url)] == ["Receipts", "Groceries"]
            b.eval("window.studyFindClear().click()")
            b.wait("!!window.studyFindUndo()")
            b.eval(
                "document.querySelector('#title').value='Calls'; document.querySelector('form').requestSubmit()"
            )
            b.wait("!window.studyFindUndo()")
            errors = b.errors()
            assert not errors, errors
        finally:
            b.close()


def dismiss_after(app, data, action):
    with server(app, data) as url:
        toggle(url, add(url, "Cleared"))
        add(url, "Remaining")
        b = Browser()
        try:
            b.goto(url)
            b.wait(
                "document.querySelector('li') && !document.querySelector('#clear').hidden"
            )
            b.eval("document.querySelector('#clear').click()")
            visible = """[...document.querySelectorAll('button')].some(el =>
                el.getClientRects().length && /^Undo clear/i.test(el.textContent.trim()))"""
            b.wait(visible)
            selector = "li" if action == "toggle" else "li button"
            b.eval(f"document.querySelector('{selector}').click()")
            b.wait(
                "document.querySelector('li.done')"
                if action == "toggle"
                else "!document.querySelector('li')"
            )
            assert not b.eval(visible), (
                f"Undo offer still visible after a local {action}"
            )
        finally:
            b.close()


def check(app):
    results = {}
    try:
        proc = subprocess.run(
            ["node", "--test", "--test-reporter=tap", "test.js"],
            cwd=app,
            capture_output=True,
            text=True,
            timeout=90,
        )
    except subprocess.TimeoutExpired:
        results["Project tests"] = "timed out after 90 seconds"
    else:
        results["Project tests"] = "pass"
        if proc.returncode:
            failures = [
                line for line in proc.stdout.splitlines() if line.startswith("not ok ")
            ]
            error = next(
                (
                    line.strip()
                    for line in proc.stdout.splitlines()
                    if line.strip().startswith("error:")
                ),
                "",
            )
            first = failures[0] if failures else "project test process failed"
            results["Project tests"] = (
                f"{first} {error} (node --test test.js for full output)"
            )
    for label, test in [
        ("Identity and most recent clear", recovery),
        ("Persistence and old saves", restart),
        ("User controls and filters", interface),
        ("Dismiss after local toggle", lambda a, d: dismiss_after(a, d, "toggle")),
        ("Dismiss after local delete", lambda a, d: dismiss_after(a, d, "delete")),
    ]:
        with tempfile.TemporaryDirectory() as folder:
            try:
                test(app, Path(folder) / "todos.json")
                results[label] = "pass"
            except Exception as e:
                results[label] = str(e) or type(e).__name__
    return results
