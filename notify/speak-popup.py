#!/usr/bin/env python3
"""speak's on-screen side, two windows in one process:

- the card, top right: the whole reply with the current sentence highlighted.
  Closing it (✕, or the hotkey, by default Super+Shift+X; SPEAK_HOTKEY
  overrides it) stops the speech.
- Super+Shift+S (SPEAK_SKIP_HOTKEY overrides it) skips to the next sentence.
- the caption, bottom centre of the monitor you are working on: the sentence
  being spoken, word by word, with the previous one dimmed above it. It never
  takes focus and clicks go through it.

speak drives it over stdin:
  first line  {"title": "...", "category": "finished|error|attention",
               "sentences": ["..."], "card": true, "caption": true}
              optional: "busy": true for a task of unknown length instead of
              speech (vidhook's render): the counter shows the elapsed time,
              the bar pulses, ✕ reads "Cancel" and no skip key is grabbed;
              "hotkey": "<Super><Shift>v" replaces the close key;
              "feed": "/path" shows the last lines of that file under the
              text, following it as it grows: "kind<TAB>text" per line, kind
              say, tool, result or error
  it answers on stdout: "skip" when the skip hotkey is pressed
  then        "at N MS [S,S,...]"  sentence N (0-based) starts playing, lasting
              MS ms; optionally when each of its words starts, in ms
              "quit"     close (EOF does the same)

It exits 0 only when the user dismisses it, so speak can tell a dismissal from
a crash or a missing GTK (any other exit code), which must not cut speech short.
"""

import fcntl
import json
import os
import subprocess
import sys
import time
import warnings

# Gdk.Screen.get_active_window, Gtk.Window.set_opacity and set_wmclass are
# deprecated in GTK 3 but have no replacement there.
warnings.simplefilter("ignore", DeprecationWarning)

try:
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk, Pango
except Exception as error:  # noqa: BLE001
    print(f"[speak-popup] no GTK: {error}", file=sys.stderr)
    sys.exit(2)

WM_CLASS = "speak-popup"
WIDTH = 500
MARGIN = 24
GAP = 10
MAX_TEXT_HEIGHT = 300
LABEL_WIDTH = WIDTH - 2 * 16 - 2 * 10 - 3  # card padding, label padding, highlight bar
FEED_ROWS = 6
FEED_GLYPHS = {"say": "•", "tool": "▸", "result": "↳", "error": "✕", "wait": "…"}
# GTK accelerator syntax. Grabbed globally only while a popup is open: the
# popup never takes focus, so a plain key press would go to another window.
HOTKEY = os.environ.get("SPEAK_HOTKEY", "<Super><Shift>x")
SKIP_HOTKEY = os.environ.get("SPEAK_SKIP_HOTKEY", "<Super><Shift>s")
# Popups that start together (speak's and vidhook's) take turns measuring where
# to go, each holding this lock until its card is mapped, at most this long (s).
STACK_LOCK = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "speak-popup.lock")
STACK_WAIT = 1.0

# (accent, second gradient stop) per category.
ACCENTS = {
    "finished": ("#34d399", "#60a5fa"),
    "error": ("#f87171", "#fb923c"),
    "attention": ("#fbbf24", "#f472b6"),
}

CSS = """
* { font-family: "Fira Sans", "Ubuntu", "Noto Sans", sans-serif; }
window.speak { background: transparent; }
window.speak.solid { background: #16161e; }
.card {
  background-image: linear-gradient(160deg, mix(@accent, #1c1d2b, 0.84) 0%, #181825 45%, mix(@accent2, #14141c, 0.9) 100%);
  border: 1px solid alpha(@accent, 0.5);
  border-radius: 14px;
  padding: 14px 16px 16px 16px;
}
window.speak.solid .card { border-radius: 0; }
.dot { color: @accent; font-size: 15px; text-shadow: 0 0 6px @accent; }
.speaking .dot { animation: pulse 0.8s ease-in-out infinite alternate; }
@keyframes pulse { from { opacity: 1; } to { opacity: 0.2; } }
.title { color: #eceef8; font-weight: 600; font-size: 15px; }
.counter {
  color: @accent;
  background: alpha(@accent, 0.12);
  border-radius: 8px;
  padding: 2px 9px;
  font-size: 12px;
  font-weight: bold;
}
button.close {
  color: #8b8fa7;
  background: none;
  border: none;
  box-shadow: none;
  min-width: 26px;
  min-height: 26px;
  padding: 0;
  border-radius: 13px;
  font-size: 14px;
}
button.close:hover { color: #ffffff; background: alpha(#f87171, 0.85); }
progressbar trough {
  min-height: 3px;
  background: alpha(#ffffff, 0.07);
  border: none;
  border-radius: 2px;
}
progressbar progress {
  min-height: 3px;
  background-image: linear-gradient(90deg, @accent, @accent2);
  border: none;
  border-radius: 2px;
}
scrolledwindow, viewport { background: transparent; border: none; }
scrollbar, scrollbar trough { background: transparent; border: none; }
scrollbar slider { min-width: 4px; background: alpha(@accent, 0.4); border: none; border-radius: 2px; }
.feed-row { padding: 1px 8px; border-radius: 6px; min-height: 19px; }
.feed-row label { color: #8b8fa7; font-size: 12px; }
.feed-row label.glyph { color: @accent; }
.feed-say label { color: #e4e6f2; }
.feed-tool label { color: #b4b8cf; }
.feed-result { margin-left: 16px; }
.feed-result label, .feed-result label.glyph, .feed-wait label { color: #6a6d86; }
.feed-error label, .feed-error label.glyph { color: #f28b82; }
.feed-new { background: alpha(@accent, 0.12); }
.feed-new.feed-say label, .feed-new.feed-tool label { color: #ffffff; }
.feed-row label.clock { color: @accent; font-size: 11px; }
.sentence {
  color: #a9adc4;
  font-size: 15px;
  padding: 4px 10px;
  border-left: 3px solid transparent;
  border-radius: 0 6px 6px 0;
}
.sentence.done { color: #6a6d86; }
.sentence.now {
  color: #ffffff;
  background-image: linear-gradient(90deg, alpha(@accent, 0.22), alpha(@accent2, 0.06));
  border-left-color: @accent;
}
"""


CAPTION_CSS = """
window.caption { background: transparent; }
.pill {
  background-color: alpha(#14141c, 0.82);
  border: 1px solid alpha(@accent, 0.35);
  border-radius: 18px;
  box-shadow: 0 4px 18px alpha(#000000, 0.35);
}
.caption-prev { color: alpha(#ffffff, 0.42); font-size: 38px; font-weight: 500; }
.caption-line {
  color: #ffffff;
  font-size: 62px;
  font-weight: 600;
  text-shadow: 0 1px 3px alpha(#000000, 0.85);
}
progressbar.caption-bar trough { min-height: 3px; background: alpha(#ffffff, 0.06); border: none; border-radius: 2px; }
progressbar.caption-bar progress {
  min-height: 3px;
  background-image: linear-gradient(90deg, @accent, @accent2);
  border: none;
  border-radius: 2px;
}
"""
# Largest the caption may get, as a share of the monitor. Longer sentences are
# paged to fit.
CAPTION_WIDTH_SHARE = 0.8
CAPTION_HEIGHT_SHARE = 0.4
# Pill height besides the sentence itself: margins, the previous line, the bar.
CAPTION_CHROME = 110
CAPTION_BOTTOM = 56  # px above the monitor's bottom edge
# ffplay takes a moment to start. Without word starts from speak, Piper's
# silence at both ends of a sentence is guessed too.
PLAYER_DELAY = 0.1
CAPTION_LEAD = 0.15
CAPTION_TAIL = 0.15
FADE = 0.18  # s


def word_weight(word: str) -> float:
    """Rough share of a sentence's speaking time, for when speak sends no word
    starts (no worker): letters, plus more for digits, which expand when spoken
    ("2026"), plus a pause after punctuation."""
    letters = sum(ch.isalpha() for ch in word)
    digits = sum(ch.isdigit() for ch in word)
    weight = 1 + letters + 2.5 * digits
    if word[-1:] in ",;:":
        weight += 4
    elif word[-1:] in ".!?":
        weight += 6
    return weight


def monitor_in_use(display):
    """The monitor of the active window, else the pointer's, else the primary."""
    try:
        active = Gdk.Screen.get_default().get_active_window()
        if active:
            return display.get_monitor_at_window(active)
    except Exception:  # noqa: BLE001
        pass
    try:
        _, x, y = display.get_default_seat().get_pointer().get_position()
        return display.get_monitor_at_point(x, y)
    except Exception:  # noqa: BLE001
        return display.get_primary_monitor() or display.get_monitor(0)


class Caption:
    """Subtitles for the sentence being spoken: the spoken words bright, the
    current one in the accent colour, the rest dimmed, and a bar along the
    bottom filling as the sentence plays. A sentence too long for the size
    limits is paged, preferring to break after a comma."""

    def __init__(self, sentences: list[str], accent: str):
        import cairo

        self.sentences = sentences
        self.accent = accent
        self.index = -1
        self.words: list[str] = []
        self.ends: list[float] = []  # cumulative weight at the end of each word
        self.pages: list[tuple[int, int]] = []
        self.shown = (-1, -1)  # (page, word) on screen
        self.start = 0.0
        self.duration = 0.0
        self.fading_out = False

        win = self.win = Gtk.Window(type=Gtk.WindowType.POPUP)  # override-redirect: never focused
        win.get_style_context().add_class("caption")
        win.set_app_paintable(True)
        screen = Gdk.Screen.get_default()
        visual = screen.get_rgba_visual()
        if visual and screen.is_composited():
            win.set_visual(visual)
        win.connect("realize", lambda w: w.input_shape_combine_region(cairo.Region()))  # click-through
        win.connect("size-allocate", lambda *_: self.place())

        pill = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        pill.get_style_context().add_class("pill")
        win.add(pill)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        inner.set_margin_top(12)
        inner.set_margin_start(28)
        inner.set_margin_end(28)
        pill.pack_start(inner, True, True, 0)

        self.prev = Gtk.Label()
        self.prev.get_style_context().add_class("caption-prev")
        self.prev.set_ellipsize(Pango.EllipsizeMode.START)  # keep the words just heard
        self.prev.set_no_show_all(True)
        inner.pack_start(self.prev, False, False, 0)

        self.line = Gtk.Label()
        self.line.get_style_context().add_class("caption-line")
        # No GTK wrapping: paginate() breaks the lines itself, measured with
        # this label's own font, so what was measured is exactly what shows.
        self.line.set_justify(Gtk.Justification.CENTER)
        inner.pack_start(self.line, False, False, 0)

        self.bar = Gtk.ProgressBar()
        self.bar.get_style_context().add_class("caption-bar")
        self.bar.set_margin_top(10)
        self.bar.set_margin_bottom(9)
        self.bar.set_margin_start(18)
        self.bar.set_margin_end(18)
        pill.pack_start(self.bar, False, False, 0)

        self.monitor = monitor_in_use(Gdk.Display.get_default())
        self.size_for_monitor()

    def size_for_monitor(self) -> None:
        geo = self.monitor.get_geometry()
        self.max_text = int(geo.width * CAPTION_WIDTH_SHARE) - 2 * 28
        self.max_text_height = int(geo.height * CAPTION_HEIGHT_SHARE) - CAPTION_CHROME
        self.line_height = self.line.create_pango_layout("Ag").get_pixel_size()[1]
        self.max_lines = max(1, self.max_text_height // self.line_height)
        # The previous line is one ellipsized line; cap its width the same way.
        alphabet = "abcdefghijklmnopqrstuvwxyz "
        char = self.prev.create_pango_layout(alphabet).get_pixel_size()[0] / len(alphabet)
        self.prev.set_max_width_chars(max(10, int(self.max_text / char)))

    def text_width(self, text: str) -> int:
        return self.line.create_pango_layout(text).get_pixel_size()[0]

    def wrap(self, words: list[str], start: int) -> list[tuple[int, int]]:
        """Greedy lines from words[start:], as [a, b) ranges, each within the
        width cap (a single over-long word gets a line of its own)."""
        lines, a = [], start
        while a < len(words):
            b = a + 1
            while b < len(words) and self.text_width(" ".join(words[a : b + 1])) <= self.max_text:
                b += 1
            lines.append((a, b))
            a = b
        return lines

    def paginate(self, words: list[str]) -> list[list[tuple[int, int]]]:
        """Pages of lines, each page within the caption's height limit."""
        pages, start = [], 0
        while start < len(words):
            lines = self.wrap(words, start)
            page = lines[: self.max_lines]
            end = page[-1][1]
            if end < len(words):
                # Full page with more to come: end it after a comma in its later
                # half rather than mid-phrase.
                for cut in range(end - 1, start + (end - start) // 2, -1):
                    if words[cut][-1:] in ",;:":
                        page = self.wrap(words[: cut + 1], start)
                        break
            pages.append(page)
            start = page[-1][1]
        return pages

    def at(self, index: int, ms: int, starts: list[int] | None = None) -> None:
        if not 0 <= index < len(self.sentences):
            return
        previous = self.sentences[self.index] if self.index >= 0 else ""
        self.index = index
        self.words = self.sentences[index].split() or [""]
        total, self.ends = 0.0, []
        for word in self.words:
            total += word_weight(word)
            self.ends.append(total)
        self.starts = [s / 1000 for s in starts] if starts and len(starts) == len(self.words) else None
        self.start = time.monotonic()
        self.duration = max(ms / 1000, 0.1)
        self.shown = (-1, -1)

        monitor = monitor_in_use(Gdk.Display.get_default())
        if monitor != self.monitor:
            self.monitor = monitor
            self.size_for_monitor()
        self.pages = self.paginate(self.words)

        if previous:
            self.prev.set_text(previous)
            # An ellipsizing label asks for almost no width; give it its text's
            # width, up to the cap, so a short new sentence doesn't squeeze it.
            width = self.prev.create_pango_layout(previous).get_pixel_size()[0]
            self.prev.set_size_request(min(width, self.max_text), -1)
            self.prev.show()
        self.win.resize(1, 1)
        self.tick()
        if not self.win.get_visible():
            self.win.set_opacity(0)
            self.win.show_all()
            self.fade(self.win, 0, 1)
        else:
            # Crossfade: the new sentence fades in as the old one moves up.
            self.fade(self.line, 0.15, 1)
            self.fade(self.prev, 0.15, 1)
        if not getattr(self, "ticking", False):
            self.ticking = True
            GLib.timeout_add(33, self.tick)

    def current_word(self) -> int:
        if self.starts:
            elapsed = time.monotonic() - self.start - PLAYER_DELAY
            if elapsed >= self.duration - PLAYER_DELAY:
                return len(self.words)
            return sum(1 for s in self.starts if s <= elapsed) - 1
        speaking = self.duration - CAPTION_LEAD - CAPTION_TAIL
        elapsed = time.monotonic() - self.start - CAPTION_LEAD
        if elapsed < 0:
            return -1
        if speaking <= 0 or elapsed >= speaking:
            return len(self.words)
        target = elapsed / speaking * self.ends[-1]
        for i, end in enumerate(self.ends):
            if target < end:
                return i
        return len(self.words)

    def tick(self) -> bool:
        if self.index < 0 or self.fading_out:
            self.ticking = False
            return False
        self.bar.set_fraction(min(1.0, (time.monotonic() - self.start) / self.duration))
        word = self.current_word()
        anchor = min(max(word, 0), len(self.words) - 1)
        page = next(
            (n for n, lines in enumerate(self.pages) if lines[0][0] <= anchor < lines[-1][1]), len(self.pages) - 1
        )
        if (page, word) != self.shown:
            if self.shown[0] not in (-1, page):
                self.fade(self.line, 0.2, 1)
            self.shown = (page, word)
            rows = []
            for a, b in self.pages[page]:
                parts = []
                for i in range(a, b):
                    text = GLib.markup_escape_text(self.words[i])
                    if i < word:
                        parts.append(text)
                    elif i == word:
                        parts.append(f'<span foreground="{self.accent}">{text}</span>')
                    else:
                        parts.append(f'<span fgalpha="55%">{text}</span>')
                rows.append(" ".join(parts))
            self.line.set_markup("\n".join(rows))
            # GTK windows grow but never shrink by themselves: ask for the
            # smallest size so a short sentence gets a short pill.
            self.win.resize(1, 1)
        return True

    def place(self) -> None:
        geo = self.monitor.get_geometry()
        width, height = self.win.get_size()
        self.win.move(geo.x + (geo.width - width) // 2, geo.y + geo.height - CAPTION_BOTTOM - height)

    def fade(self, widget, start: float, end: float, then=None) -> None:
        began = time.monotonic()
        widget.set_opacity(start)

        def step() -> bool:
            t = min(1.0, (time.monotonic() - began) / FADE)
            widget.set_opacity(start + (end - start) * t)
            if t >= 1:
                if then:
                    then()
                return False
            return True

        GLib.timeout_add(16, step)

    def close(self, then) -> None:
        if not self.win.get_visible() or self.fading_out:
            then()
            return
        self.fading_out = True
        self.fade(self.win, self.win.get_opacity(), 0, then)


def existing_bottom(monitor_area) -> int:
    """Lowest edge of the other speak popups on this monitor, so a new one stacks
    under them instead of on top."""
    try:
        ids = subprocess.run(
            # Exact match: the caption window's class ("Speak-popup.py") also
            # contains the name, and cards must not stack under captions.
            ["xdotool", "search", "--onlyvisible", "--class", f"^{WM_CLASS}$"],
            capture_output=True, text=True, timeout=2,
        ).stdout.split()
    except Exception:  # noqa: BLE001
        return 0
    bottom = 0
    for wid in ids:
        try:
            out = subprocess.run(
                ["xdotool", "getwindowgeometry", "--shell", wid], capture_output=True, text=True, timeout=2
            ).stdout
            geo = dict(line.split("=", 1) for line in out.split() if "=" in line)
            x, y, h = int(geo["X"]), int(geo["Y"]), int(geo["HEIGHT"])
        except Exception:  # noqa: BLE001
            continue
        if monitor_area.x <= x < monitor_area.x + monitor_area.width:
            bottom = max(bottom, y + h)
    return bottom


def stack_lock():
    """The stacking lock's fd, or None if it can't be had within STACK_WAIT
    (then the card goes ahead as if there were no lock)."""
    try:
        fd = os.open(STACK_LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        return None
    deadline = time.monotonic() + STACK_WAIT
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except OSError:
            if time.monotonic() >= deadline:
                os.close(fd)
                return None
            time.sleep(0.02)


def hotkey_label(spec: str) -> str:
    key, mods = Gtk.accelerator_parse(spec)
    return Gtk.accelerator_get_label(key, mods) if key else spec


class Hotkey:
    """A global key grab on the X root window (python-xlib) that calls on_press.
    Only one client can hold a grab: with several popups open the oldest holds
    it, and the others retry until it closes, so each press closes the next one.
    Without X, python-xlib or a valid key, it does nothing."""

    def __init__(self, spec: str, on_press):
        self.on_press = on_press
        try:
            from Xlib import X, error
            from Xlib import display as xdisplay

            key, mods = Gtk.accelerator_parse(spec)
            if not key:
                raise ValueError(f"bad hotkey {spec!r}")
            self.X, self.error = X, error
            self.display = xdisplay.Display()
            self.root = self.display.screen().root
            self.keysym = key
            self.keycodes = self.codes_for_key()
            if not self.keycodes:
                raise ValueError(f"no key for {spec!r}")
            gdk = Gdk.ModifierType
            self.mods = 0
            for gdk_mod, x_mod in (
                (gdk.SHIFT_MASK, X.ShiftMask),
                (gdk.CONTROL_MASK, X.ControlMask),
                (gdk.MOD1_MASK, X.Mod1Mask),
                (gdk.SUPER_MASK, X.Mod4Mask),
                (gdk.MOD4_MASK, X.Mod4Mask),
            ):
                if mods & gdk_mod:
                    self.mods |= x_mod
        except Exception as error:  # noqa: BLE001
            print(f"[speak-popup] no hotkey: {error}", file=sys.stderr)
            return
        self.grabbed = False
        self.last_key = 0.0
        self.raw_opcode = None
        GLib.io_add_watch(self.display.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN, self.on_events)
        self.grab_or_retry()

    def watch_raw_keys(self) -> None:
        # A desktop keyboard grab (such as Mutter's Super overlay key) can
        # prevent the root grab from receiving a chord. XI 2.1 still reports
        # raw events during another client's grab.
        from Xlib.ext import xinput
        from Xlib.protocol import rq

        if not self.mods & self.X.Mod4Mask:
            return
        extension = self.display.query_extension(xinput.extname)
        if not extension or not hasattr(self.display, "ge_add_event_data"):
            return
        version = xinput.XIQueryVersion(
            display=self.display.display, opcode=extension.major_opcode,
            major_version=2, minor_version=1,
        )
        if (version.major_version, version.minor_version) < (2, 1):
            return
        raw_key = rq.Struct(rq.Pad(6), rq.Card32("detail"), rq.Pad(12))
        for kind in (xinput.RawKeyPress, xinput.RawKeyRelease):
            self.display.ge_add_event_data(extension.major_opcode, kind, raw_key)
        self.root.xinput_select_events([
            (xinput.AllMasterDevices, xinput.RawKeyPressMask | xinput.RawKeyReleaseMask),
        ])
        self.refresh_modifiers()
        self.raw_opcode = extension.major_opcode

    def refresh_modifiers(self) -> None:
        ignored = self.X.LockMask | self.X.Mod2Mask
        self.modifier_keys = {
            code: 1 << index
            for index, codes in enumerate(self.display.get_modifier_mapping())
            if not ((1 << index) & ignored)
            for code in codes if code
        }
        pressed = self.display.query_keymap()
        self.held_modifiers = {
            code for code in self.modifier_keys if pressed[code // 8] & (1 << (code % 8))
        }

    def codes_for_key(self) -> list[int]:
        # Every key that types it in any layout group (us, dvorak, ...), since
        # the grab is by key, not by what the key types.
        return sorted({code for code, _ in self.display.keysym_to_keycodes(self.keysym)})

    def grab_or_retry(self) -> None:
        if self.try_grab():
            # Quick, so a second press right after the first popup closes
            # already finds the next one listening.
            GLib.timeout_add(100, self.try_grab)

    def variants(self):
        # Caps Lock and Num Lock (Mod2) are modifiers too: grab with each.
        X = self.X
        for extra in (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask):
            yield self.mods | extra

    def try_grab(self) -> bool:
        """Grab the key; True (keep retrying) while another client holds it."""
        catch = self.error.CatchError(self.error.BadAccess)
        grabs = [(code, mods) for code in self.keycodes for mods in self.variants()]
        for code, mods in grabs:
            self.root.grab_key(code, mods, False, self.X.GrabModeAsync, self.X.GrabModeAsync, onerror=catch)
        self.display.sync()
        failed = catch.get_error()
        if failed:
            for code, mods in grabs:
                self.root.ungrab_key(code, mods)
            self.display.sync()
        else:
            self.grabbed = True
            try:
                self.watch_raw_keys()
            except Exception as error:  # noqa: BLE001
                print(f"[speak-popup] no XInput fallback: {error}", file=sys.stderr)
            # Taken over from a popup that just closed while the key is still
            # held: its autorepeat must not close this one too.
            if self.key_down():
                self.last_key = time.monotonic()
        # sync() reads the socket: events that came with its reply are queued
        # in python-xlib, where the fd watch can't see them.
        GLib.idle_add(lambda: self.on_events() and False)
        return bool(failed)

    def key_down(self) -> bool:
        try:
            pressed = self.display.query_keymap()  # 32 bytes, one bit per keycode
            return any(pressed[code // 8] & (1 << (code % 8)) for code in self.keycodes)
        except Exception:  # noqa: BLE001
            return False

    def regrab(self) -> None:
        """After a keymap change (setxkbmap), also grab the keys that now type
        it. Only adds: switching between the real keyboard and an XTEST device
        reports a keymap change too, and dropping the grab then would lose a
        press mid-chord. The extra keys are only held while the popup is open."""
        new = [code for code in self.codes_for_key() if code not in self.keycodes]
        if not new:
            return
        self.keycodes = sorted(self.keycodes + new)
        if self.grabbed:
            catch = self.error.CatchError(self.error.BadAccess)
            for code in new:
                for mods in self.variants():
                    self.root.grab_key(code, mods, False, self.X.GrabModeAsync, self.X.GrabModeAsync, onerror=catch)
            self.display.sync()
        # Not grabbed yet: the retry loop picks the new keys up.

    # Autorepeat sends a press every ~30 ms while held (non-detectable: with a
    # release before each), so a press only counts after this much quiet.
    REPEAT_GAP = 0.12

    def key_event(self, pressed: bool) -> None:
        now = time.monotonic()
        fresh = now - self.last_key >= self.REPEAT_GAP
        self.last_key = now
        if pressed and fresh:
            self.on_press()

    def on_raw_key(self, event) -> None:
        from Xlib.ext import xinput

        pressed = event.evtype == xinput.RawKeyPress
        code = event.data.detail
        if code in self.keycodes:
            mods = 0
            for held in self.held_modifiers:
                mods |= self.modifier_keys[held]
            if mods == (self.mods & ~(self.X.LockMask | self.X.Mod2Mask)):
                self.key_event(pressed)
        if code in self.modifier_keys:
            if pressed:
                self.held_modifiers.add(code)
            else:
                self.held_modifiers.discard(code)

    def on_events(self, *_) -> bool:
        X = self.X
        while self.display.pending_events():
            event = self.display.next_event()
            if event.type == X.MappingNotify:
                self.display.refresh_keyboard_mapping(event)
                if event.request == X.MappingKeyboard:
                    self.regrab()
                elif event.request == X.MappingModifier and self.raw_opcode is not None:
                    self.refresh_modifiers()
            elif event.type in (X.KeyPress, X.KeyRelease) and event.detail in self.keycodes:
                self.key_event(event.type == X.KeyPress)
            elif self.raw_opcode is not None and getattr(event, "extension", None) == self.raw_opcode:
                self.on_raw_key(event)
        return True


class Card:
    def __init__(
        self, title: str, sentences: list[str], dismiss, hotkey: str = HOTKEY, busy: bool = False, feed: str = ""
    ):
        self.sentences = sentences
        self.dismiss = dismiss
        screen = Gdk.Screen.get_default()

        win = self.win = Gtk.Window(title=title or "speak")
        # WM_CLASS is how stacking finds earlier popups.
        win.set_wmclass(WM_CLASS, WM_CLASS)
        win.get_style_context().add_class("speak")
        win.set_decorated(False)
        win.set_resizable(False)
        win.set_keep_above(True)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.set_accept_focus(False)
        win.set_focus_on_map(False)
        win.set_type_hint(Gdk.WindowTypeHint.NOTIFICATION)
        win.stick()
        visual = screen.get_rgba_visual()
        if visual and screen.is_composited():
            win.set_visual(visual)
            win.set_app_paintable(True)
        else:
            win.get_style_context().add_class("solid")
        win.set_default_size(WIDTH, -1)
        win.connect("delete-event", lambda *_: self.dismiss() or True)

        card = self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.get_style_context().add_class("card")
        card.get_style_context().add_class("speaking")
        card.set_size_request(WIDTH, -1)
        win.add(card)

        header = Gtk.Box(spacing=8)
        dot = Gtk.Label(label="●")
        dot.get_style_context().add_class("dot")
        header.pack_start(dot, False, False, 0)
        title_label = Gtk.Label(label=title or "speak", xalign=0)
        title_label.set_ellipsize(3)  # Pango.EllipsizeMode.END
        title_label.get_style_context().add_class("title")
        header.pack_start(title_label, True, True, 0)
        self.counter = Gtk.Label(label="warming up")
        self.counter.get_style_context().add_class("counter")
        header.pack_start(self.counter, False, False, 0)
        close = Gtk.Button(label="✕")
        close.set_can_focus(False)
        close.get_style_context().add_class("close")
        close.set_tooltip_text(
            f"Cancel ({hotkey_label(hotkey)})"
            if busy
            else f"Stop reading ({hotkey_label(hotkey)})\nSkip a sentence ({hotkey_label(SKIP_HOTKEY)})"
        )
        close.connect("clicked", lambda *_: self.dismiss())
        header.pack_start(close, False, False, 0)
        card.pack_start(header, False, False, 0)

        self.progress = Gtk.ProgressBar()
        self.progress.set_fraction(0)
        card.pack_start(self.progress, False, False, 0)

        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        lines = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.labels: list[Gtk.Label] = []
        for sentence in sentences:
            label = Gtk.Label(label=sentence, xalign=0)
            label.set_line_wrap(True)
            label.set_line_wrap_mode(2)  # Pango.WrapMode.WORD_CHAR
            # A fixed wrap width: left to itself, GTK sizes the scroller for
            # the label's narrowest wrap and leaves empty space below.
            label.set_size_request(LABEL_WIDTH, -1)
            label.get_style_context().add_class("sentence")
            lines.pack_start(label, False, False, 0)
            self.labels.append(label)
        self.scroller.add(lines)
        card.pack_start(self.scroller, False, False, 0)
        if feed:
            self.follow(feed)

        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        area = monitor.get_workarea()
        lock = stack_lock()
        top = max(area.y + MARGIN, existing_bottom(area) + GAP)
        win.move(area.x + area.width - WIDTH - MARGIN, top)
        win.show_all()
        if lock is not None:
            # Held until the card is mapped, so the next popup's measure sees it.
            def unlock(*_):
                nonlocal lock
                if lock is not None:
                    os.close(lock)
                    lock = None
                return False

            win.connect("map-event", lambda *_: GLib.timeout_add(50, unlock) and False)
            GLib.timeout_add(int(STACK_WAIT * 1000), unlock)
        if busy:
            self.started = time.monotonic()
            self.counter.set_text("0:00")
            self.progress.set_pulse_step(0.04)
            GLib.timeout_add(500, self.tick_elapsed)
            GLib.timeout_add(80, lambda: self.progress.pulse() or True)
        # Size the text area from the wrapped sentences ourselves: the scrolled
        # window's own estimate is off for wrapping labels.
        _, natural = lines.get_preferred_height_for_width(LABEL_WIDTH + 2 * 10 + 3)
        self.scroller.set_min_content_height(min(natural, MAX_TEXT_HEIGHT))


    def follow(self, path: str) -> None:
        """Rows for the feed file's last lines, all made now: the card keeps
        its height, since later cards stack under it."""
        self.feed_path, self.feed_file, self.feed_rest = path, None, b""
        self.entries = [("wait", "Starting Claude…")]
        self.newest_at = time.monotonic()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        self.rows = []
        for _ in range(FEED_ROWS):
            row = Gtk.Box(spacing=6)
            glyph, text, clock = Gtk.Label(), Gtk.Label(xalign=0), Gtk.Label()
            glyph.get_style_context().add_class("glyph")
            clock.get_style_context().add_class("clock")
            # Ellipsized to the card's width instead of widening it.
            text.set_ellipsize(Pango.EllipsizeMode.END)
            text.set_max_width_chars(1)
            row.pack_start(glyph, False, False, 0)
            row.pack_start(text, True, True, 0)
            row.pack_start(clock, False, False, 0)
            box.pack_start(row, False, False, 0)
            self.rows.append((row, glyph, text, clock))
        self.card.pack_start(box, False, False, 0)
        self.show_feed()
        GLib.timeout_add(200, self.poll_feed)

    def poll_feed(self) -> bool:
        if self.feed_file is None:
            try:
                self.feed_file = open(self.feed_path, "rb")
            except OSError:
                return True
        chunk = self.feed_file.read()
        if chunk:
            # Only whole lines; a partial last one waits for the rest.
            *lines, self.feed_rest = (self.feed_rest + chunk).split(b"\n")
            new = []
            for line in lines:
                kind, _, text = line.decode("utf-8", "replace").partition("\t")
                if text.strip():
                    new.append((kind if kind in FEED_GLYPHS else "say", text))
            if new:
                if self.entries[0][0] == "wait":
                    self.entries = []
                self.entries = (self.entries + new)[-FEED_ROWS:]
                self.newest_at = time.monotonic()
                self.show_feed()
        # stream-json reports nothing during a long tool call: show how long
        # the newest one has been running, so the card doesn't look frozen.
        kind = self.entries[-1][0]
        seconds = int(time.monotonic() - self.newest_at)
        self.rows[-1][3].set_text(f"{seconds // 60}:{seconds % 60:02d}" if kind == "tool" and seconds >= 3 else "")
        return True

    def show_feed(self) -> None:
        shown = [None] * (FEED_ROWS - len(self.entries)) + self.entries  # newest at the bottom
        for (row, glyph, text, clock), entry in zip(self.rows, shown):
            ctx = row.get_style_context()
            for name in ctx.list_classes():
                ctx.remove_class(name)
            ctx.add_class("feed-row")
            kind, line = entry or ("", "")
            if entry:
                ctx.add_class(f"feed-{kind}")
            if entry is self.entries[-1]:
                ctx.add_class("feed-new")
            glyph.set_text(FEED_GLYPHS.get(kind, ""))
            text.set_text(line)  # plain text: feed lines are never markup
            clock.set_text("")

    def tick_elapsed(self) -> bool:
        seconds = int(time.monotonic() - self.started)
        self.counter.set_text(f"{seconds // 60}:{seconds % 60:02d}")
        return True

    def at(self, index: int) -> None:
        if not 0 <= index < len(self.labels):
            return
        for i, label in enumerate(self.labels):
            ctx = label.get_style_context()
            ctx.remove_class("done")
            ctx.remove_class("now")
            if i < index:
                ctx.add_class("done")
            elif i == index:
                ctx.add_class("now")
        total = len(self.labels)
        self.counter.set_text(f"{index + 1} / {total}")
        self.progress.set_fraction((index + 1) / total)
        GLib.idle_add(self.scroll_to, self.labels[index])

    def scroll_to(self, label: Gtk.Label) -> bool:
        adj = self.scroller.get_vadjustment()
        alloc = label.get_allocation()
        # Keep the current sentence a line below the top so the previous one is
        # still in view for context.
        target = max(0, min(alloc.y - 24, adj.get_upper() - adj.get_page_size()))
        adj.set_value(target)
        return False



class Controller:
    """Reads speak's commands and drives the card and caption."""

    def __init__(self, spec: dict):
        self.dismissed = False
        self.quitting = False
        category = spec.get("category", "finished")
        accent, accent2 = ACCENTS.get(category, ACCENTS["finished"])
        sentences = spec.get("sentences", [])
        provider = Gtk.CssProvider()
        provider.load_from_data(
            f"@define-color accent {accent};\n@define-color accent2 {accent2};\n{CSS}\n{CAPTION_CSS}".encode()
        )
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        busy = bool(spec.get("busy", False))
        hotkey = spec.get("hotkey") or HOTKEY
        self.card = (
            Card(spec.get("title", ""), sentences, self.dismiss, hotkey, busy, spec.get("feed", ""))
            if spec.get("card", True)
            else None
        )
        self.caption = None
        if spec.get("caption", False):
            try:
                self.caption = Caption(sentences, accent)
            except Exception as error:  # noqa: BLE001
                print(f"[speak-popup] no caption: {error}", file=sys.stderr)
        GLib.io_add_watch(0, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, self.on_input)
        self.hotkey = Hotkey(hotkey, self.dismiss)
        self.skip_hotkey = None if busy else Hotkey(SKIP_HOTKEY, self.skip)

    def on_input(self, _fd, condition) -> bool:
        chunk = os.read(0, 65536) if condition & GLib.IO_IN else b""
        if not chunk:
            self.quit()
            return False
        stdin.pending += chunk
        return self.drain()

    def drain(self) -> bool:
        """Run the buffered commands; False once told to quit."""
        for command in stdin.lines():
            if command == "quit":
                self.quit()
                return False
            parts = command.split()
            if len(parts) >= 2 and parts[0] == "at":
                try:
                    index = int(parts[1])
                    ms = int(parts[2]) if len(parts) > 2 else 0
                    starts = [int(s) for s in parts[3].split(",")] if len(parts) > 3 else None
                except ValueError:
                    continue
                if self.card:
                    self.card.at(index)
                if self.caption and ms > 0:
                    self.caption.at(index, ms, starts)
        return True

    def quit(self) -> None:
        # The caption fades out; the card just goes.
        if self.quitting:
            return
        self.quitting = True
        if self.card:
            self.card.win.hide()
        if self.caption:
            self.caption.close(Gtk.main_quit)
        else:
            Gtk.main_quit()

    def dismiss(self) -> None:
        self.dismissed = True
        Gtk.main_quit()

    def skip(self) -> None:
        try:
            print("skip", flush=True)
        except OSError:
            pass  # speak is gone; EOF on stdin closes us shortly


class Stdin:
    """Unbuffered line reader on fd 0. Python's buffered readline would swallow
    commands sent together with the first line, and the fd watch would never see
    them."""

    def __init__(self) -> None:
        self.pending = b""

    def lines(self):
        while b"\n" in self.pending:
            line, self.pending = self.pending.split(b"\n", 1)
            yield line.decode("utf-8", "replace").strip()

    def first_line(self) -> str:
        while b"\n" not in self.pending:
            chunk = os.read(0, 65536)
            if not chunk:
                break
            self.pending += chunk
        if b"\n" not in self.pending:
            self.pending += b"\n"
        return next(self.lines())


stdin = Stdin()


def main() -> int:
    first = stdin.first_line()
    try:
        spec = json.loads(first)
    except json.JSONDecodeError:
        spec = {"title": " ".join(sys.argv[1:]), "sentences": []}
    controller = Controller(spec)
    # Commands that arrived together with the first line won't wake the fd watch.
    GLib.idle_add(lambda: controller.drain() and False)
    Gtk.main()
    return 0 if controller.dismissed else 3


if __name__ == "__main__":
    sys.exit(main())
