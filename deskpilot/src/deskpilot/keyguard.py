"""Watcher that releases keys deskpilot holds if deskpilot dies without releasing them (SIGKILL).

The X server keeps an XTEST key down after the client that pressed it is gone, so a killed server
would leave e.g. Right held in a game. xutil starts this process on the first key_down and tells it
over stdin which keycodes it pressed and released: "d <keycode> <display>" / "u <keycode> <display>",
and mouse buttons likewise: "bd <button> <display>" / "bu <button> <display>".
When stdin reaches EOF (the parent exited or was killed: the kernel closes its end) or the parent
pid is gone, it releases what is still marked down, on each display, and exits. Only what
deskpilot reported pressing is ever released, never a key or button the user holds.

Run: python keyguard.py <parent pid>   (no imports from deskpilot: it must start without the server)
"""
import os
import select
import signal
import sys


def _release(held: dict) -> None:
    from Xlib import X, display as xdisplay
    from Xlib.ext import xtest  # noqa: F401  (registers xtest_fake_input)
    by_display: dict[str, list[tuple[str, int]]] = {}
    for kind, code, disp in held:
        by_display.setdefault(disp, []).append((kind, code))
    for disp, items in by_display.items():
        try:
            d = xdisplay.Display(disp)
        except Exception:
            continue  # that display is gone: so are its keys
        try:
            for kind, code in reversed(items):
                d.xtest_fake_input(X.ButtonRelease if kind == "b" else X.KeyRelease, code)
            d.sync()
        except Exception:
            pass
        finally:
            try:
                d.close()
            except Exception:
                pass


def main() -> None:
    parent = int(sys.argv[1])
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # only EOF or the parent's death end us
    held: dict[tuple[str, int, str], None] = {}  # ("k" key / "b" button, code, display), press order
    buf = b""
    while True:
        r, _, _ = select.select([0], [], [], 0.05)
        if os.getppid() != parent:
            break
        if not r:
            continue
        chunk = os.read(0, 65536)
        if not chunk:
            break
        buf += chunk
        *lines, buf = buf.split(b"\n")
        for line in lines:
            parts = line.decode(errors="replace").split(" ", 2)
            if len(parts) != 3 or not parts[1].isdigit():
                continue
            op = parts[0]
            key = ("b" if op.startswith("b") else "k", int(parts[1]), parts[2])
            if op in ("d", "bd"):
                held[key] = None
            elif op in ("u", "bu"):
                held.pop(key, None)
    if held:
        signal.alarm(5)  # a frozen X server must not keep us around forever
        _release(held)


if __name__ == "__main__":
    main()
