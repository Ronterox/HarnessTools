#!/usr/bin/python3
"""Popup for a pending Claude Code permission prompt, closed once it's resolved
or after 30 seconds, whichever comes first.

Started detached by notify.sh on PermissionRequest:
  permission-popup.py ICON SUMMARY BODY CLAUDE_PID < hook-payload.json

The payload has no tool_use id, so the call is found in the transcript by name
and input. It's resolved when a "call-started" row (approved) or a tool_result
(refused, auto-blocked) shows up for that id. Meanwhile a marker file
<runtime>/claude-permission-popups-<uid>/<session>.<pid> tells notify.sh not to
notify again; it holds the claimed id, so parallel popups pick different calls.
"""
import fcntl, glob, json, os, signal, sys, time
from datetime import datetime
from gi.repository import Gio, GLib

POLL_MS = 400
TAIL = 4 * 1024 * 1024  # first scan; transcripts can be 100+ MB
GRACE = 3               # seconds to wait for the exact row before guessing
CAP = 29                # no notification stays longer than 30 s; polls every 0.4

icon, summary, body, claude_pid = sys.argv[1:5]
data = json.load(sys.stdin)
name, tool_input = data.get("tool_name"), data.get("tool_input")
session = os.path.basename(data.get("session_id") or "unknown")
main_path = data.get("transcript_path") or ""
agent = data.get("agent_id")
sub_path = agent and os.path.join(main_path.removesuffix(".jsonl"), "subagents",
                                  f"agent-{os.path.basename(agent)}.jsonl")
start = time.time()


class Transcript:
    """Tool calls and their resolutions, read incrementally."""

    def __init__(self, path):
        self.path, self.pos, self.rest = path, None, b""
        self.uses = {}  # id -> (name, input), oldest first
        self.done = {}  # id -> time of resolution

    def read(self):
        try:
            with open(self.path, "rb") as f:
                size = os.fstat(f.fileno()).st_size
                if self.pos is None or size < self.pos:
                    self.pos, self.rest = max(0, size - TAIL), b""
                f.seek(self.pos)
                chunk = f.read()
        except OSError:
            return
        self.pos += len(chunk)
        *lines, self.rest = (self.rest + chunk).split(b"\n")  # keep a partial line
        for line in lines:
            if any(k in line for k in (b"tool_use", b"tool_result", b"call-started")):
                try:
                    self.row(json.loads(line))
                except (ValueError, TypeError, KeyError, AttributeError):
                    pass

    def row(self, row):
        try:
            when = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).timestamp()
        except (KeyError, ValueError):
            when = 0
        if row.get("type") == "call-started":
            self.done[row["toolUseId"]] = when
            return
        content = (row.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if row.get("type") == "assistant" and block.get("type") == "tool_use":
                self.uses[block["id"]] = (block.get("name"), block.get("input"))
            elif row.get("type") == "user" and block.get("type") == "tool_result":
                self.done[block["tool_use_id"]] = when


class Popup:
    def __init__(self):
        self.loop = GLib.MainLoop()
        self.nid = None
        self.log = None
        self.mine, self.exact = None, False
        runtime = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
        self.dir = os.path.join(runtime, f"claude-permission-popups-{os.getuid()}")
        self.marker = os.path.join(self.dir, f"{session}.{os.getpid()}")

    def call(self, method, args, reply=None):
        return self.bus.call_sync("org.freedesktop.Notifications",
                                  "/org/freedesktop/Notifications",
                                  "org.freedesktop.Notifications", method, args, reply,
                                  Gio.DBusCallFlags.NONE, 5000, None)

    def closed(self, *args):
        # Dismissed by the user: stay alive (and marked) until resolved or CAP.
        if args[5].unpack()[0] == self.nid:
            self.nid = None

    def show(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.bus.signal_subscribe(None, "org.freedesktop.Notifications", "NotificationClosed",
                                  "/org/freedesktop/Notifications", None,
                                  Gio.DBusSignalFlags.NONE, self.closed)
        args = GLib.Variant("(susssasa{sv}i)",
                            ("Claude Code", 0, icon, summary, GLib.markup_escape_text(body), [],
                             {"urgency": GLib.Variant("y", 2)}, 0))
        self.nid = self.call("Notify", args, GLib.VariantType("(u)")).unpack()[0]

    def claimed(self):
        """Ids taken by this session's other live popups."""
        ids = set()
        for path in glob.glob(os.path.join(glob.escape(self.dir), glob.escape(session) + ".*")):
            if path != self.marker and os.path.exists("/proc/" + path.rsplit(".", 1)[1]):
                try:
                    with open(path) as f:
                        ids.add(f.read())
                except OSError:
                    pass
        return ids

    def find(self):
        """Pick (or improve on) the tool_use this popup stands for."""
        uses, done = self.log.uses, self.log.done
        late = time.time() - start > GRACE
        with open(os.path.join(self.dir, ".lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            claimed = self.claimed()
            exact = [i for i, u in uses.items() if u == (name, tool_input)]
            pending = [i for i in exact if i not in done and i not in claimed]
            order = list(uses)
            if pending and (not self.exact or order.index(pending[-1]) > order.index(self.mine)):
                self.mine, self.exact = pending[-1], True
            elif not self.mine and late:
                # Resolved before we first looked, else guess by name.
                if exact and exact[-1] not in claimed and done.get(exact[-1], 0) >= start:
                    self.mine = exact[-1]
                else:
                    same = [i for i, u in uses.items()
                            if u[0] == name and i not in done and i not in claimed]
                    self.mine = same[-1] if same else None
            else:
                return
            with open(self.marker, "w") as f:
                f.write(self.mine or "")

    def poll(self):
        try:
            if time.time() - start > CAP or (
                    claude_pid.isdigit() and not os.path.exists("/proc/" + claude_pid)):
                self.loop.quit()
                return False
            path = sub_path if sub_path and os.path.exists(sub_path) else main_path
            if not self.log or self.log.path != path:
                self.log, self.mine, self.exact = Transcript(path), None, False
            self.log.read()
            if self.mine not in self.log.done:
                self.find()
            if self.mine in self.log.done:
                self.loop.quit()
                return False
            return True
        except Exception:
            self.loop.quit()
            return False

    def run(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, self.loop.quit)
        try:
            os.makedirs(self.dir, mode=0o700, exist_ok=True)
            os.chmod(self.dir, 0o700)
            open(self.marker, "w").close()
            self.show()
            if self.poll():
                GLib.timeout_add(POLL_MS, self.poll)
                self.loop.run()
            if self.nid is not None:
                self.call("CloseNotification", GLib.Variant("(u)", (self.nid,)))
        except (GLib.Error, OSError):
            pass  # no D-Bus: notify.sh's Notification hook still covers it
        finally:
            try:
                os.remove(self.marker)
            except OSError:
                pass


Popup().run()
