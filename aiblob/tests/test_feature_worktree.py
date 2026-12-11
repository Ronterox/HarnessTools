"""A real save should reach the open viewer and identify a previously opened blob."""

import signal
import subprocess
import sys
from pathlib import Path

import pytest

from browser import Browser, CHROME


@pytest.mark.skipif(not CHROME, reason="needs a browser")
def test_save_updates_open_trial_map(tmp_path):
    feature = Path(__file__).resolve().parents[1] / "demo/feature"
    app = tmp_path / "app"
    app.mkdir()

    def git(*args):
        subprocess.run(["git", *args], cwd=app, check=True, capture_output=True)

    git("init", "-q")
    page_file = app / "public.html"
    page_file.write_text("<h1>Before</h1>\n")
    (app / "neighbor.html").write_text("<h1>Neighbour</h1>\n")
    git("add", ".")
    git(
        "-c",
        "user.name=Study",
        "-c",
        "user.email=test@localhost",
        "-c",
        "commit.gpgSign=false",
        "commit",
        "-qm",
        "Baseline",
    )
    server = subprocess.Popen(
        [
            sys.executable,
            "-u",
            "-c",
            "import sys; from worktree import watch; from pathlib import Path; watch(Path(sys.argv[1]))",
            str(app),
        ],
        cwd=feature,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        url = server.stdout.readline().strip()
        assert url.startswith("http://127.0.0.1:")
        b = Browser()
        try:
            b.goto(url)
            b.wait("BOOTED && STEPS.length === 1 && DV.on")
            b.eval("openDrill(STEPS[0].blobs.find(b=>b.path==='public.html').id)")
            page_file.write_text("<h1>After</h1>\n")
            b.wait(
                "cur === 1 && document.querySelector('#said').textContent.includes('Opened on an earlier step')"
            )
            assert b.eval("STEPS[1].file") == "public.html"
            assert b.eval("[STEPS[1].added, STEPS[1].removed]") == [1, 1]
            page_file.unlink()
            b.wait(
                "cur === 2 && document.querySelector('#said').textContent.includes('(removed)')"
            )
            b.eval("""closeDrill(); setAreas(false); window.drawnLabels = new Set();
                const draw = ctx.fillText.bind(ctx);
                ctx.fillText = (text, ...args) => { drawnLabels.add(text); draw(text, ...args); }; true""")
            (app / "arrived.html").write_text("<h1>New page</h1>\n")
            b.wait("cur === 3 && drawnLabels.has('arrived.html')")
            (app / "neighbor.html").write_text("<p>more lines</p>\n" * 30)
            b.wait("cur === 4")
            # New sizes must fit on both the flat map and the packed area view, before reload.
            assert b.eval("""(() => {
              const [n, a] = ['file:neighbor.html','file:arrived.html'].map(id => U.get(id));
              const fits = (p,q) => Math.hypot(p.x-q.x,p.y-q.y) >= p.R+q.R-1;
              const area = AU.get(IDX[cur].blobs.get(n.id).area);
              const local = area.local.get(n.id);
              return fits(n,a) && local.R === n.R && fits(local,area.local.get(a.id));
            })()""")
            assert not b.errors()
        finally:
            b.close()
    finally:
        server.send_signal(signal.SIGINT)
        server.wait(timeout=8)
