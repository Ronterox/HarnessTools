"""Live view-only mirror of the hidden sandbox display, in a small window on the user's real desktop.

The server grabs the sandbox screen (capture.Grabber: shared memory on the sandbox's X server) in a
background thread, shrinks it to fit VIEW_W px, and hands each frame to a separate Tk process (like
osd.py) through a shared buffer; the process says when it has drawn it, so frames are never torn and
a slow viewer only lowers its own frame rate. The window asks the window manager never to give it
keyboard focus (WM_HINTS input=False, no WM_TAKE_FOCUS, _NET_WM_USER_TIME 0 so mapping it doesn't
focus it either), and deskpilot refuses to target it. Closing the window, display(action='hide') or
the sandbox stopping ends it."""
from __future__ import annotations

import mmap
import os
import select
import subprocess
import sys
import threading
import time

VIEW_W, VIEW_H = 960, 720   # fit inside this
FPS = 12
TITLE = "deskpilot sandbox {disp} (view only)"


def _cpu_s(pid: int) -> float:
    """CPU seconds (user + system) a process has used."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            v = f.read().rsplit(")", 1)[1].split()
        return (int(v[11]) + int(v[12])) / os.sysconf("SC_CLK_TCK")
    except (OSError, IndexError, ValueError):
        return 0.0


class Viewer:
    """One viewer: grabs src_display, shows it on view_display (default: the user's desktop)."""

    def __init__(self, src_display: str, size: tuple[int, int], view_display: str | None = None,
                 fps: float = FPS):
        from . import capture
        self.src, self.size, self.fps = src_display, size, fps
        w, h = size
        k = min(1.0, VIEW_W / w, VIEW_H / h)
        self.out = (max(1, round(w * k)), max(1, round(h * k)))
        self.frames = 0
        self.why_stopped = ""
        self._stop = threading.Event()
        # hide_pins=False: the user sees deskpilot's pins/say bubbles on the sandbox through this mirror
        self._grabber = capture.Grabber((0, 0, w, h), display=src_display, hide_pins=False)
        self._size = self.out[0] * self.out[1] * 3  # raw RGB
        self._memfd = os.memfd_create("deskpilot-view", 0)
        os.ftruncate(self._memfd, self._size)
        self._mm = mmap.mmap(self._memfd, self._size)
        env = dict(os.environ)
        if view_display:
            env["DISPLAY"] = view_display
        env.pop("DESKPILOT_OSD", None)
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "deskpilot.viewer", str(self._memfd), str(self._size),
             TITLE.format(disp=src_display), str(self.out[0]), str(self.out[1])],
            pass_fds=(self._memfd,), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, env=env, start_new_session=True)
        self.pid = self.proc.pid
        self.started = time.monotonic()
        self._cpu0 = time.thread_time()
        self.loop_cpu = 0.0
        self._thread = threading.Thread(target=self._loop, name="deskpilot-viewer", daemon=True)
        self._thread.start()

    @property
    def alive(self) -> bool:
        return self._thread.is_alive() and self.proc.poll() is None

    def cpu(self) -> dict:
        """Share of one core: the grab thread here, the viewer process, together."""
        wall = max(1e-6, time.monotonic() - self.started)
        here, there = self.loop_cpu / wall, _cpu_s(self.pid) / wall
        return {"grab_thread": here, "viewer_process": there, "total": here + there}

    def stop(self, why: str = "hidden") -> None:
        if not self.why_stopped:
            self.why_stopped = why
        self._stop.set()
        self._thread.join(3)
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()

    def _loop(self) -> None:
        import numpy as np
        import cv2
        t0 = time.thread_time()
        body = np.frombuffer(self._mm, np.uint8, self._size).reshape(self.out[1], self.out[0], 3)
        try:
            while not self._stop.is_set():
                tick = time.monotonic()
                try:
                    f = self._grabber.grab()
                except Exception as e:
                    self.why_stopped = self.why_stopped or f"sandbox gone ({e})"
                    break
                if f.shape[1::-1] != self.out:
                    step = max(1, int(f.shape[1] / (2 * self.out[0])))
                    f = cv2.resize(f[::step, ::step], self.out, interpolation=cv2.INTER_LINEAR)
                cv2.cvtColor(f, cv2.COLOR_BGR2RGB, dst=body)
                try:
                    self.proc.stdin.write(b"f\n")
                    self.proc.stdin.flush()
                except (OSError, ValueError):
                    self.why_stopped = self.why_stopped or "viewer window closed"
                    break
                # Wait for "drawn" before touching the buffer again (no torn frames).
                if not select.select([self.proc.stdout], [], [], 2.0)[0] or not self.proc.stdout.readline():
                    self.why_stopped = self.why_stopped or "viewer window closed"
                    break
                self.frames += 1
                self.loop_cpu = time.thread_time() - t0
                left = 1 / self.fps - (time.monotonic() - tick)
                if left > 0:
                    self._stop.wait(left)
        finally:
            self.loop_cpu = time.thread_time() - t0
            del body
            try:
                self._grabber.close()
            except Exception:
                pass
            if self.proc.poll() is None:
                try:
                    self.proc.stdin.close()
                except OSError:
                    pass
                try:
                    self.proc.wait(2)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            try:
                self._mm.close()
            except BufferError:
                pass
            os.close(self._memfd)


# ---------------------------------------------------------------- the viewer process

def _no_focus(root) -> None:
    """Never take keyboard focus, not even when it appears: before mapping (for the map) and again
    after it (Tk rewrites WM_HINTS and WM_PROTOCOLS when it maps the window)."""
    try:
        from Xlib import Xatom, display as xdisplay
    except Exception:
        return
    d = xdisplay.Display()
    w = d.create_resource_object("window", int(root.wm_frame(), 16))
    w.set_wm_hints(flags=1, input=0)  # InputHint set, input False
    w.change_property(d.intern_atom("WM_PROTOCOLS"), Xatom.ATOM, 32, [d.intern_atom("WM_DELETE_WINDOW")])
    w.change_property(d.intern_atom("_NET_WM_USER_TIME"), Xatom.CARDINAL, 32, [0])
    d.flush()
    d.close()


def _run_viewer(fd: int, size: int, title: str, w: int, h: int) -> None:
    import tkinter as tk
    from PIL import Image, ImageTk
    mm = mmap.mmap(fd, size, prot=mmap.PROT_READ)
    root = tk.Tk()
    root.withdraw()
    root.title(title)
    root.resizable(False, False)
    root.configure(bg="#1f1e1d")
    photo = ImageTk.PhotoImage("RGB", (w, h))  # paste() goes straight into Tk's photo (no decoding)
    tk.Label(root, image=photo, bd=0, takefocus=0).pack()
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.wm_focusmodel("active")  # Tk's own WM_HINTS then say input=False (it rewrites them at times)
    root.update_idletasks()
    _no_focus(root)
    root.deiconify()
    root.update()
    _no_focus(root)
    root.after(300, lambda: _no_focus(root))  # once more, after Tk's own late hint updates
    out = sys.stdout.buffer

    def on_input(*_):
        line = sys.stdin.buffer.readline()
        if not line:  # the server is done (hide, sandbox stopped, server exit)
            root.destroy()
            return
        photo.paste(Image.frombuffer("RGB", (w, h), mm, "raw", "RGB", 0, 1))
        root.update_idletasks()
        out.write(b"ok\n")
        out.flush()
    root.tk.createfilehandler(sys.stdin, tk.READABLE, on_input)
    root.mainloop()


if __name__ == "__main__":
    _run_viewer(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3], int(sys.argv[4]), int(sys.argv[5]))
