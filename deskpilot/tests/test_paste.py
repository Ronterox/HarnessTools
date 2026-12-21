"""clipboard(paste=True): set, read back, click, ctrl+v, proof the app read the clipboard, one retry.
And xutil's clipboard owner (xclip -verbose) counting reads. No X: fakes (a fake xclip on PATH)."""
import os
import stat
import time

import pytest

from deskpilot import server, xutil

WIN = xutil.Win(0x5, 0, 4242, "firefox.firefox", "Excalidraw — Mozilla Firefox", 10, 20, 800, 600)


@pytest.fixture
def fake(monkeypatch):
    """A fake desktop: st["read_on"] = the ctrl+v numbers (1-based) the app reads the clipboard on;
    st["reads"] = None makes the reads unknown (another client owns the clipboard)."""
    st = {"clip": None, "reads": 0, "read_on": {1}, "keys": 0, "calls": [], "sets": 0, "changes": [],
          "readback": None}

    def cset(text):
        st["clip"], st["sets"] = text, st["sets"] + 1
        if st["reads"] is not None:
            st["reads"] = 0

    def cget():
        if st["reads"] is not None:
            st["reads"] += 1  # a read-back is a transfer too
        return st["readback"] if st["readback"] is not None else st["clip"]

    def do_input(a, **kw):
        st["calls"].append((a, kw))
        if a == "key":
            st["keys"] += 1
            if st["keys"] in st["read_on"] and st["reads"] is not None:
                st["reads"] += 1
        return f"{a} ok"

    def after(win, before, mode):
        ch = st["changes"].pop(0) if st["changes"] else None
        return ch, server._change_line(ch), None, None

    monkeypatch.setattr(xutil, "clipboard_set", cset)
    monkeypatch.setattr(xutil, "clipboard_get", cget)
    monkeypatch.setattr(xutil, "clipboard_reads", lambda: st["reads"])
    monkeypatch.setattr(xutil, "resolve_window", lambda w: WIN)
    monkeypatch.setattr(xutil, "active_window_id", lambda: 0x5)
    monkeypatch.setattr(server, "_win_of", lambda wid: WIN)
    monkeypatch.setattr(server, "_do_input", do_input)
    monkeypatch.setattr(server, "_wait", lambda *a, **k: "stable")
    monkeypatch.setattr(server, "_grab_win", lambda win: st["calls"].append(("grab", {})) or "img")
    monkeypatch.setattr(xutil, "focus_window", lambda w: st["calls"].append(("focus", {})))
    monkeypatch.setattr(server, "_screen_after", after)
    monkeypatch.setattr(server, "_status", lambda: "active window: 'Excalidraw' (0x00000005)")
    monkeypatch.setattr(server, "PASTE_READ_S", 0.05)
    return st


PASTED = {"box": [200, 300, 197, 44], "frac": 0.008}
BADGE = {"box": [1234, 793, 46, 20], "frac": 0.0012}  # Tridactyl's mode indicator, not a paste


def test_paste_first_try(fake):
    fake["changes"] = [PASTED]
    out = server.clipboard(text="hello\nworld", paste=True, window="firefox", x=190, y=280, coords="window")
    assert out.startswith("pasted: changed 197x44 at 200,300"), out
    assert "the app read the clipboard" in out and "try 2" not in out
    assert fake["sets"] == 1 and fake["clip"] == "hello\nworld"
    assert [a for a, _ in fake["calls"] if a in ("click", "key")] == ["click", "key"]
    click, key = [kw for a, kw in fake["calls"] if a in ("click", "key")]
    assert (click["x"], click["y"], click["coords"], click["window"]) == (190, 280, "window", WIN.hex)
    assert key["keys"] == "ctrl+v" and key["window"] == WIN.hex


def test_swallowed_ctrl_v_is_retried_once(fake):
    """Tridactyl's <C-v> eats the first ctrl+v: nothing is read, only its mode badge changes. That
    small change must not count as the paste; the retry (re-set, click, ctrl+v) lands."""
    fake["read_on"], fake["changes"] = {2}, [BADGE, PASTED]
    out = server.clipboard(text="story", paste=True, window="firefox", x=190, y=280)
    assert out.startswith("pasted: changed 197x44"), out
    assert "on try 2" in out and "Tridactyl" in out
    assert fake["sets"] == 2 and [a for a, _ in fake["calls"] if a in ("click", "key")] == ["click", "key", "click", "key"]


def test_not_read_after_two_tries_reports_and_never_types(fake):
    fake["read_on"] = set()
    out = server.clipboard(text="story", paste=True, window="firefox")
    assert out.startswith("paste: no visible change after 2 tries ("), out
    assert "never read the clipboard" in out and "still on the clipboard" in out
    assert [a for a, _ in fake["calls"] if a in ("click", "key")] == ["key", "key"]  # no click without x,y; never 'type'


def test_badge_only_change_is_not_a_paste(fake):
    fake["read_on"], fake["changes"] = set(), [BADGE, BADGE]
    out = server.clipboard(text="story", paste=True, window="firefox")
    assert out.startswith("paste: not pasted after 2 tries ("), out
    assert "screen: changed 46x20" in out


def test_read_without_visible_change_is_pasted_and_not_repeated(fake):
    """The app took the text (off-screen, say): no second ctrl+v, which would paste it twice."""
    out = server.clipboard(text="story", paste=True, window="firefox")
    assert out.startswith("pasted: no visible change"), out
    assert fake["keys"] == 1


def test_unknown_reads_fall_back_to_screen_change(fake):
    fake["reads"], fake["changes"] = None, [None, PASTED]
    out = server.clipboard(text="story", paste=True, window="firefox")
    assert out.startswith("pasted: changed 197x44") and "unknown" in out and "on try 2" in out, out
    fake["keys"], fake["changes"] = 0, []
    out = server.clipboard(text="story", paste=True, window="firefox")
    assert out.startswith("paste: no visible change after 2 tries (the clipboard changed owner"), out


def test_readback_mismatch_sends_nothing(fake):
    fake["readback"] = "something else"
    with pytest.raises(Exception, match="didn't read back"):
        server.clipboard(text="story", paste=True, window="firefox")
    assert [a for a, _ in fake["calls"] if a in ("click", "key")] == []


def test_readback_ignores_crlf_translation(fake):
    fake["readback"], fake["changes"] = "a\nb", [PASTED]
    assert server.clipboard(text="a\r\nb", paste=True, window="firefox").startswith("pasted:")


def test_json_object_is_pasted_as_json(fake):
    fake["changes"] = [PASTED]
    server.clipboard(text={"type": "excalidraw/clipboard", "elements": []}, paste=True, window="firefox")
    assert fake["clip"] == '{"type": "excalidraw/clipboard", "elements": []}'


def test_argument_errors(fake):
    with pytest.raises(Exception, match="needs text="):
        server.clipboard(paste=True, window="firefox")
    with pytest.raises(Exception, match="are for paste=True"):
        server.clipboard(text="x", window="firefox")
    with pytest.raises(Exception, match="both x and y"):
        server.clipboard(text="x", paste=True, window="firefox", x=5)
    assert fake["calls"] == [] and fake["sets"] == 0


def test_without_xy_the_window_is_focused_before_the_before_grab(fake):
    """The raise that focusing does must not count as the paste."""
    server.clipboard(text="story", paste=True, window="firefox")
    assert [a for a, _ in fake["calls"]][:3] == ["focus", "grab", "key"]


def test_paste_without_window_and_no_focus_is_a_clear_error(fake, monkeypatch):
    monkeypatch.setattr(xutil, "active_window_id", lambda: 0)
    with pytest.raises(Exception, match="no window has focus; pass window="):
        server.clipboard(text="story", paste=True)
    assert fake["sets"] == 0


def test_plain_set_waits_for_a_paste_in_progress(fake):
    """A parallel clipboard(text=) would swap the xclip whose reads the paste counts."""
    import threading
    done = threading.Event()
    with server._CLIP_LOCK:  # a paste holds it
        t = threading.Thread(target=lambda: (server.clipboard(text="other"), done.set()))
        t.start()
        assert not done.wait(0.2) and fake["sets"] == 0
    t.join(2)
    assert done.is_set() and fake["clip"] == "other"


def test_plain_set_and_get_unchanged(fake):
    assert server.clipboard(text="abc").startswith("clipboard set (3 chars)")
    assert server.clipboard().startswith("abc")
    assert fake["calls"] == []


# ------------------------------------------------- xutil: the xclip owner and its read count

FAKE_XCLIP = r"""#!/bin/sh
# fake xclip -verbose -i: like xclip 0.13, logs "request number N" before each transfer; transfers
# are simulated by lines appended to $FAKE_XCLIP_REQS; exits when $FAKE_XCLIP_LOST exists.
cat > "$FAKE_XCLIP_OUT"
echo "Waiting for selection requests, Control-C to quit" >&2
n=1
echo "  Waiting for selection request number $n" >&2
while [ ! -e "$FAKE_XCLIP_LOST" ]; do
  c=$(cat "$FAKE_XCLIP_REQS" 2>/dev/null | wc -l)
  while [ "$n" -le "$c" ]; do n=$((n + 1)); echo "  Waiting for selection request number $n" >&2; done
  sleep 0.01
done
"""


@pytest.fixture
def fake_xclip(tmp_path, monkeypatch):
    b = tmp_path / "bin"
    b.mkdir()
    (b / "xclip").write_text(FAKE_XCLIP)
    (b / "xclip").chmod(stat.S_IRWXU)
    monkeypatch.setenv("PATH", f"{b}:{os.environ['PATH']}")
    for k in ("OUT", "REQS", "LOST"):
        monkeypatch.setenv(f"FAKE_XCLIP_{k}", str(tmp_path / k.lower()))
    monkeypatch.setattr(xutil, "_clip", [])
    yield tmp_path
    (tmp_path / "lost").touch()
    for p, _, _ in xutil._clip:
        p.wait(timeout=5)
    xutil._clip_unlink()


def test_clipboard_set_waits_for_owner_and_counts_reads(fake_xclip):
    assert xutil.clipboard_reads() is None  # nothing set yet
    xutil.clipboard_set("héllo")
    assert (fake_xclip / "out").read_text() == "héllo"
    assert xutil.clipboard_reads() == 0
    (fake_xclip / "reqs").write_text("1\n2\n")
    deadline = time.time() + 3
    while xutil.clipboard_reads() != 2 and time.time() < deadline:
        time.sleep(0.02)
    assert xutil.clipboard_reads() == 2
    (fake_xclip / "lost").touch()  # someone else took the clipboard: xclip exits
    xutil._clip[0][0].wait(timeout=5)
    assert xutil.clipboard_reads() is None


def test_clipboard_set_replaces_the_old_owner_and_its_log(fake_xclip):
    xutil.clipboard_set("one")
    p1, log1, _ = xutil._clip[0]
    xutil.clipboard_set("two")
    assert len(xutil._clip) == 1 and xutil._clip[0][0] is not p1
    assert not os.path.exists(log1)
    (fake_xclip / "lost").touch()
    p1.wait(timeout=5)


def test_clipboard_set_reports_a_failing_xclip(tmp_path, monkeypatch):
    b = tmp_path / "bin"
    b.mkdir()
    (b / "xclip").write_text("#!/bin/sh\necho \"Error: Can't open display: :99\" >&2\nexit 1\n")
    (b / "xclip").chmod(stat.S_IRWXU)
    monkeypatch.setenv("PATH", f"{b}:{os.environ['PATH']}")
    monkeypatch.setattr(xutil, "_clip", [])
    with pytest.raises(RuntimeError, match="Can't open display"):
        xutil.clipboard_set("x")
    assert xutil._clip == []
