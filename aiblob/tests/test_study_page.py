"""A pending canvas frame must not paint into the study's hidden map iframe."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
from threading import Thread

import pytest

import browser


@pytest.mark.skipif(not (browser.CHROME and shutil.which('node')), reason='needs Chrome and node')
def test_map_render_loop_survives_answer_and_pause():
    web = Path(__file__).resolve().parents[1] / 'web'
    with ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(web))) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        b = browser.Browser()
        try:
            b.goto(f'http://127.0.0.1:{server.server_port}/study.html')
            b.eval("""window.clickButton = label => [...document.querySelectorAll('button')]
                .find(el => el.textContent === label && el.offsetWidth).click();
                clickButton('Start trial')""")
            b.wait("document.querySelector('#controls button')?.textContent === 'Answer'")
            # Hold the next frame. Browsers differ in whether they deliver it after display:none.
            b.eval("""window.mapWindow = document.querySelector('iframe').contentWindow;
                window.pendingFrames = new Map();
                let id = 0;
                mapWindow.requestAnimationFrame = cb => { pendingFrames.set(++id, cb); return id };
                mapWindow.cancelAnimationFrame = id => pendingFrames.delete(id);
                window.draw = () => {
                    const frames = [...pendingFrames.values()];
                    pendingFrames.clear();
                    frames.forEach(cb => cb(mapWindow.performance.now()));
                }; 1""")
            b.wait("pendingFrames.size === 1")
            b.eval("clickButton('Answer')")
            assert b.eval("pendingFrames.size") == 0
            b.eval("""document.querySelector('[name=choice]').click();
                document.querySelector('[name=basis]').click(); clickButton('Submit answer')""")
            b.wait("document.querySelector('#where').textContent.includes('Question 2')")
            assert b.eval("mapWindow === document.querySelector('iframe').contentWindow")
            b.eval("draw()")
            assert b.eval("pendingFrames.size") == 1
            b.eval("clickButton('Pause')")
            assert b.eval("pendingFrames.size") == 0
            b.eval("clickButton('Resume trial'); draw()")
            assert b.eval("pendingFrames.size") == 1
            assert b.errors() == []
        finally:
            b.close()
            server.shutdown()
