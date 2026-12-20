"""display(action='show'): the live view-only mirror. Runs on sandboxes only: the source is the deskpilot
sandbox, and the viewer's own 'desktop' is a second private Xvfb, so nothing opens on your screen."""
import shutil
import subprocess
import time

import pytest

from deskpilot import procs, server, xutil

pytestmark = pytest.mark.skipif(not shutil.which("Xvfb"), reason="needs Xvfb")


@pytest.fixture
def two_displays():
    sb = procs.start_sandbox("640x480")
    disp2, claim2 = procs._claim_display()
    x2 = subprocess.Popen(["Xvfb", disp2, "-screen", "0", "1280x800x24", "-nolisten", "tcp"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 10
    while procs._x_lock_pid(disp2) != x2.pid and time.time() < deadline:
        time.sleep(0.05)
    try:
        yield sb, disp2
    finally:
        server._viewer_hide("test end")
        if procs.SANDBOX:
            procs.stop_sandbox()
        x2.terminate()
        x2.wait()
        procs._release_claim(claim2)


def viewer_windows(disp):
    from Xlib import display as xdisplay
    d = xdisplay.Display(disp)
    out = []
    for c in d.screen().root.query_tree().children:
        name = c.get_wm_name()
        if name:
            h = c.get_wm_hints()
            out.append((name, h.input if h else None, [d.get_atom_name(a) for a in (c.get_wm_protocols() or [])]))
    d.close()
    return out


def test_viewer_mirrors_the_sandbox_without_taking_focus_and_closes_with_it(two_displays):
    sb, disp2 = two_displays
    msg = server._viewer_show(view_display=disp2)
    assert f"deskpilot sandbox {sb.display} (view only)" in msg
    v = server._VIEWER[0]
    deadline = time.time() + 10
    while v.frames < 5 and time.time() < deadline:
        time.sleep(0.05)
    assert v.alive and v.frames >= 5 and v.out == (640, 480)
    wins = viewer_windows(disp2)
    assert (f"deskpilot sandbox {sb.display} (view only)", 0, ["WM_DELETE_WINDOW"]) in wins  # never takes focus
    assert "already open" in server._viewer_show(view_display=disp2)
    # deskpilot refuses to drive it
    w = xutil.Win(1, 0, v.pid, "Tk", f"deskpilot sandbox {sb.display} (view only)")
    with pytest.raises(RuntimeError, match="view-only mirror"):
        server._refuse_viewer(w)
    c = v.cpu()
    assert 0 <= c["total"] < 1.0
    procs.stop_sandbox()  # the sandbox goes: the viewer closes by itself
    deadline = time.time() + 5
    while v.alive and time.time() < deadline:
        time.sleep(0.05)
    assert not v.alive and v.proc.poll() is not None and v.why_stopped.startswith("sandbox gone")


def test_hide_closes_it_and_reports_cpu(two_displays):
    sb, disp2 = two_displays
    server._viewer_show(view_display=disp2)
    v = server._VIEWER[0]
    time.sleep(1)
    msg = server._viewer_hide("hidden")
    assert msg.startswith("live view closed after") and "of one core" in msg
    assert v.proc.poll() is not None and not server._VIEWER
    assert server._viewer_hide("again") == "no live view open"


def test_show_needs_a_sandbox(monkeypatch):
    monkeypatch.setattr(procs, "SANDBOX", None)
    with pytest.raises(RuntimeError, match="no sandbox is running"):
        server._viewer_show(view_display=":0")
