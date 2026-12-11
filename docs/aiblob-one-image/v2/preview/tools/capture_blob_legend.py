import subprocess, time, sys
from playwright.sync_api import sync_playwright
srv = subprocess.Popen(["python3", "-m", "http.server", "18790", "--bind", "127.0.0.1"], cwd=sys.argv[1] + "/web",
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    time.sleep(1.2)
    with sync_playwright() as p:
        br = p.chromium.launch(channel="chrome", headless=True)
        pg = br.new_page(viewport={"width": 1280, "height": 800}, device_scale_factor=2)
        pg.goto("http://127.0.0.1:18790/?step=18")
        pg.wait_for_timeout(1800)
        pg.keyboard.press("l")
        pg.wait_for_timeout(500)
        pg.mouse.move(1110, 600)
        pg.mouse.wheel(0, 330)
        pg.wait_for_timeout(600)
        pg.screenshot(path=sys.argv[2] + "/p-legend2.png")
        open(sys.argv[2] + "/p-legend2.json", "w").write('{"w": 1280, "h": 800}')
        pg.mouse.wheel(0, 400)
        pg.wait_for_timeout(600)
        pg.screenshot(path=sys.argv[2] + "/p-legend3.png")
        open(sys.argv[2] + "/p-legend3.json", "w").write('{"w": 1280, "h": 800}')
        br.close()
finally:
    srv.terminate(); srv.wait()
