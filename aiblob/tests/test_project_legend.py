"""The sign used on a card must keep its meaning in both project keys."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
from threading import Thread

import pytest

from browser import Browser, CHROME


@pytest.mark.skipif(not (CHROME and shutil.which('node')), reason='needs Chrome and node')
def test_recorded_patterns_and_project_isolation():
    web = Path(__file__).resolve().parents[1] / 'web'
    with ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(web))) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        url = f'http://127.0.0.1:{server.server_port}/'
        page = Browser()
        try:
            page.goto(url + '?src=connection-pair.json&step=0&review=1&resource=ctx%3Ag.db')
            page.wait("document.querySelector('.flow .project-sign')")
            page.eval("document.querySelector('#reviewKey > summary').click()")
            page.wait("document.querySelector('#reviewKey .sign')")
            meanings = page.eval("""Object.fromEntries([...document.querySelectorAll('.flow .project-sign')]
                .map(node => [node.textContent, node.title]))""")
            assert meanings['∅✎◇'] == 'write context field when absent'
            assert meanings['−◇'] == 'remove context field'
            for mark, title in page.eval("""Array.from(document.querySelectorAll('#reviewKey .row'),
                    row => [row.firstElementChild.textContent, row.lastElementChild.textContent])"""):
                if mark in meanings:
                    assert meanings.pop(mark) == title
            assert not meanings
            assert '🗄️₁ → 🗄️₁' in page.eval("document.querySelector('#reviewKey').textContent")
            for step, expected in [(0,'🗄️₁ → 🗄️₁'), (1,'🗄️₁ → 🗄️₂')]:
                page.goto(url + f'?src=connection-pair.json&step={step}&review=1')
                page.wait("document.querySelector('#reviewBody .wrap .project-sign')")
                assert page.eval("document.querySelector('#reviewBody .wrap .project-sign').textContent") == expected
            # An old recording has ordinary change signs, but no verified context-field operations.
            page.goto(url + '?src=sample-timeline.json')
            page.wait("document.querySelector('#empty') === null")
            page.eval("document.querySelector('#legendBtn').click()")
            text = page.eval("document.querySelector('#projectLegend').textContent")
            assert '+⬡' in text and '∅✎◇' not in text and 'Map labels' in text
            assert not page.errors()
        finally:
            page.close()
            server.shutdown()
