#!/usr/bin/env python3
"""The deskpilot MCP server, with Firefox already open on a sandbox display before it answers anything.

Run by the benchmark as the session's only MCP server, with the *build under test's* interpreter
(run_bench.sh derives it from --mcp-config). It is the unmodified deskpilot.server, plus one step
before mcp.run(): start the sandbox, launch Firefox on $WEBTASK_START_URL through the window() tool,
wait until the page has loaded (the site logged a tab event), tell the site "ready" and write
$WEBTASK_READY (JSON). The server's clock ("t+N s") is restarted so the model never sees the boot.

Env: WEBTASK_START_URL, WEBTASK_BASE (site url for /_ready), WEBTASK_LOG (site log), WEBTASK_PROFILE (dir),
     WEBTASK_READY (file), WEBTASK_SIZE (default 1280x800).
"""
import json
import os
import sys
import time
import urllib.request

PREFS = {  # no first-run screens, no password-save / translate / default-browser prompts
    "browser.shell.checkDefaultBrowser": False, "browser.aboutwelcome.enabled": False,
    "browser.preonboarding.enabled": False, "trailhead.firstrun.didSeeAboutWelcome": True,
    "browser.startup.homepage_override.mstone": "ignore", "startup.homepage_welcome_url": "",
    "startup.homepage_welcome_url.additional": "", "browser.startup.firstrunSkipsHomepage": True,
    "datareporting.policy.dataSubmissionPolicyBypassNotification": True,
    "toolkit.telemetry.reportingpolicy.firstRun": False, "datareporting.healthreport.uploadEnabled": False,
    "app.update.auto": False, "app.update.enabled": False, "browser.tabs.warnOnClose": False,
    "browser.tabs.closeWindowWithLastTab": False,  # closing the only tab leaves a blank tab, not no browser
    "toolkit.cosmeticAnimations.enabled": False, "ui.prefersReducedMotion": 1,
    "browser.newtabpage.enabled": False, "browser.startup.page": 0, "browser.startup.homepage": "about:blank",
    "signon.rememberSignons": False, "signon.autofillForms": False, "extensions.formautofill.addresses.enabled": False,
    "extensions.formautofill.creditCards.enabled": False, "browser.translations.automaticallyPopup": False,
    "browser.contentblocking.report.hide_vpn_banner": True, "network.proxy.type": 0,
    "network.dns.localDomains": "northwind.localhost,ledgerline.localhost",
    "browser.sessionstore.resume_from_crash": False, "browser.urlbar.suggest.quicksuggest.nonsponsored": False,
    "browser.urlbar.suggest.quicksuggest.sponsored": False, "dom.webnotifications.enabled": False,
    "browser.toolbars.bookmarks.visibility": "never",
}


def write_profile(prof):
    os.makedirs(prof, exist_ok=True)
    with open(os.path.join(prof, "user.js"), "w") as f:
        f.writelines(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in PREFS.items())


def preboot(server):
    t0 = time.time()
    env = os.environ
    prof, ready = env["WEBTASK_PROFILE"], env["WEBTASK_READY"]
    try:
        write_profile(prof)
        server.display(action="sandbox", size=env.get("WEBTASK_SIZE", "1280x800"))
        out = server.window(action="launch", display="sandbox", timeout=60,
                            target=f"firefox --new-instance --no-remote --profile {prof} {env['WEBTASK_START_URL']}")
        deadline = time.time() + 90
        blank = env["WEBTASK_START_URL"] == "about:blank"  # no page, so the site logs no tab event
        while not blank and not any('"ev": "tab"' in l for l in open(env["WEBTASK_LOG"])):
            if time.time() > deadline:
                raise RuntimeError("the start page never loaded in Firefox: " + str(out)[:300])
            time.sleep(0.2)
        try:
            server.wait(until="stable", window="firefox", timeout=10)
        except Exception:
            pass
        # Firefox's accessibility tree starts out with unlaid-out elements (@-2,-2): a click on one lands nowhere.
        # Query it until the page's elements have real positions, so the first click of a session works.
        end = time.time() + 10
        while time.time() < end:
            try:
                if "@-" not in server.ui(window="firefox", interactive_only=True, coords=True):
                    break
            except Exception:
                pass
            time.sleep(0.3)
        urllib.request.urlopen(env["WEBTASK_BASE"] + "/_ready", timeout=5).read()
        info = {"ok": True, "boot_s": round(time.time() - t0, 1), "launch": str(out)[:300],
                "display": server.xutil.current_display()}
    except BaseException as e:
        info = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        open(ready, "w").write(json.dumps(info))
        raise
    open(ready, "w").write(json.dumps(info))
    getattr(server, "_T0", []).clear()  # the model's "t+N s" starts at its first call, not at the boot


def final_screen(server):
    """Task e: save a screenshot of the Firefox window as the session ends, before the sandbox is stopped
    (final.png next to the site log). run_bench.sh then OCRs it with final_ocr.py: OCR here is too slow, the
    server is killed seconds after the session closes."""
    try:
        from deskpilot import vision
        w = server.xutil.resolve_window("firefox")
        vision.grab((w.x, w.y, w.w, w.h)).save(os.path.join(os.path.dirname(os.environ["WEBTASK_LOG"]), "final.png"))
    except BaseException:
        pass


def main():
    from deskpilot import server, procs
    if os.environ["WEBTASK_START_URL"] == "about:blank":
        stop, done = procs.stop_sandbox, []

        def stop_after_check(*a, **kw):  # the exit paths (atexit, SIGTERM, SIGHUP) all call procs.stop_sandbox
            if not done:
                done.append(1)
                final_screen(server)
            return stop(*a, **kw)

        procs.stop_sandbox = stop_after_check
    run = server.mcp.run

    def run_after_boot(*a, **kw):
        preboot(server)
        return run(*a, **kw)

    server.mcp.run = run_after_boot
    server.main()


if __name__ == "__main__":
    main()
