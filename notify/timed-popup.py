#!/usr/bin/python3
"""Desktop notification that always goes away: closed after SECONDS, 30 at most.

  timed-popup.py ICON SUMMARY BODY [SECONDS] [URGENCY]   (0 low, 1 normal, 2 critical)

GNOME ignores notify-send's -t: it pins critical notifications until clicked and
keeps normal ones on screen while you're away. Blocks until closed, so run it
detached (setsid -f).
"""
import sys, time
from gi.repository import Gio, GLib

icon, summary, body, seconds, urgency = (sys.argv[1:] + ["30", "1"][len(sys.argv) - 4:])[:5]
seconds = min(float(seconds), 29.5)  # leaves time to close it within 30
bus = Gio.bus_get_sync(Gio.BusType.SESSION)


def call(method, args, reply=None):
    return bus.call_sync("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                         "org.freedesktop.Notifications", method, args, reply,
                         Gio.DBusCallFlags.NONE, -1)


nid = call("Notify", GLib.Variant("(susssasa{sv}i)", ("Claude Code", 0, icon, summary, body, [],
           {"urgency": GLib.Variant("y", int(urgency))}, -1)), GLib.VariantType("(u)")).unpack()[0]
time.sleep(seconds)
call("CloseNotification", GLib.Variant("(u)", (nid,)))
