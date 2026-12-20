"""Game mode: run the model's rules once per frame (grab -> detect -> evaluate -> input).

An LLM round trip takes seconds, so the model sets rules and this loop reacts in milliseconds.
Rule conditions go through a whitelist ast evaluator (never eval/exec). Everything that touches X
is injected (grab, detect, send, release_all, Guard probes), so the loop runs in tests without X."""
from __future__ import annotations

import ast
import json
import math
import time
from collections import deque
from dataclasses import dataclass, field

MAX_DURATION_S = 120.0
DEFAULT_DURATION_S = 20.0
DEFAULT_FPS = 60.0
MAX_FPS = 240.0
DEFAULT_COOLDOWN_MS = 150.0
DEFAULT_TAP_MS = 50.0  # a tap's key stays down this long (several frames, so polling games see it)
MAX_EVENTS = 40
MAX_EXPR = 500

ATTRS = ("x", "y", "vx", "vy", "w", "h", "dx", "dy")
FUNCS = {"abs": (1, 1), "min": (2, 16), "max": (2, 16), "count": (1, 2), "any": (2, 2), "nearest": (1, 2),
         "dist": (2, 2)}
_OVER = ("count", "any", "nearest")  # f(kind[, cond]): over every instance, kind bound to each in cond
_BOOL = (ast.And, ast.Or)
_BIN = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
        ast.Div: lambda a, b: a / b}
_CMP = {ast.Lt: lambda a, b: a < b, ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b,
        ast.GtE: lambda a, b: a >= b, ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b}


class _Missing(Exception):
    """A kind the scene doesn't hold (or no player for dx/dy): the condition is false."""


class Scene:
    """One frame's objects, by kind. X = the instance of kind X nearest the reference kind (ref,
    default "player"; the first instance when there's none). dx/dy are relative to it."""

    def __init__(self, objs, t: float, ref: str = "player"):
        self.t, self.ref = t, ref
        self.by: dict[str, list] = {}
        for o in objs:
            self.by.setdefault(o.name, []).append(o)
        self.player = self.by[ref][0] if self.by.get(ref) else None
        self._pick: dict[str, object] = {}
        self.bound: dict[str, object] = {}  # kind -> the instance count/any/nearest's cond is looking at

    def nearest(self, lst):
        p = self.player
        if not lst:
            return None
        if p is None or lst[0].name == self.ref:
            return lst[0]
        return min(lst, key=lambda o: (o.x - p.x) ** 2 + (o.y - p.y) ** 2)

    def pick(self, kind: str):
        if kind not in self._pick:
            self._pick[kind] = self.nearest(self.by.get(kind))
        return self._pick[kind]

    def need(self, kind: str):
        o = self.bound[kind] if kind in self.bound else self.pick(kind)
        if o is None:
            raise _Missing(kind)
        return o


def _check(node: ast.AST) -> None:
    """Raise ValueError unless every node is on the whitelist."""
    if isinstance(node, ast.Expression):
        return _check(node.body)
    if isinstance(node, ast.BoolOp) and type(node.op) in _BOOL:
        for v in node.values:
            _check(v)
        return None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Not, ast.USub, ast.UAdd)):
        return _check(node.operand)
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        _check(node.left)
        return _check(node.right)
    if isinstance(node, ast.Compare) and all(type(o) in _CMP for o in node.ops):
        for c in [node.left, *node.comparators]:
            _check(c)
        return None
    if isinstance(node, ast.Constant) and type(node.value) in (int, float, bool):
        return None
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        if node.id.startswith("_") or node.id in FUNCS:
            raise ValueError(f"name {node.id!r} not allowed")
        return None
    if isinstance(node, ast.Attribute):
        v = node.value
        ok = (isinstance(v, ast.Name) and v.id != "t") or (
            isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "nearest")
        if not ok or node.attr not in ATTRS:
            raise ValueError(f"only <kind>.{{{','.join(ATTRS)}}} and nearest(...).<attr> are allowed, "
                             f"not .{node.attr}")
        return _check(v)
    if isinstance(node, ast.Call):
        fn = node.func.id if isinstance(node.func, ast.Name) else None
        if fn not in FUNCS:
            raise ValueError(f"only calls to {', '.join(FUNCS)} are allowed")
        lo, hi = FUNCS[fn]
        if node.keywords or not lo <= len(node.args) <= hi or any(isinstance(a, ast.Starred) for a in node.args):
            raise ValueError(f"{fn}() takes {lo}{'' if lo == hi else f'-{hi}'} plain arguments")
        kinds = node.args if fn == "dist" else node.args[:1] if fn in _OVER else []
        if not all(isinstance(a, ast.Name) and a.id != "t" for a in kinds):
            raise ValueError(f"{fn}() takes kind names" if fn == "dist" else f"{fn}() takes a kind name first")
        for a in node.args:
            _check(a)
        return None
    raise ValueError(f"{type(node).__name__} not allowed")


class Cond:
    """A compiled condition. eval() never raises: missing kinds and math errors are False."""

    def __init__(self, src: str):
        src = str(src).strip()
        if not src or len(src) > MAX_EXPR:
            raise ValueError(f"expression empty or longer than {MAX_EXPR} chars")
        try:
            tree = ast.parse(src, mode="eval")
        except (SyntaxError, ValueError, RecursionError, MemoryError) as e:
            raise ValueError(f"bad expression {src!r}: {e}") from None
        try:
            _check(tree)
        except RecursionError:
            raise ValueError("expression nested too deeply") from None
        self.src, self._tree = src, tree.body
        self.kinds = sorted({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - {"t"} - set(FUNCS))
        # Reads positions relative to the reference kind (dx/dy; X = nearest instance needs it too)
        self.relative = any(isinstance(n, ast.Attribute) and n.attr in ("dx", "dy") for n in ast.walk(tree))

    def eval(self, scene: Scene, trace: list | None = None) -> bool:
        try:
            return bool(self._ev(self._tree, scene, trace))
        except Exception:  # _Missing, ZeroDivisionError, TypeError (an object compared to a number)…
            return False

    def explain(self, scene: Scene) -> str:
        """The values the condition read, for the event log: 'enemy.dx=96 count(enemy)=2'."""
        trace: list[str] = []
        self.eval(scene, trace)
        return " ".join(dict.fromkeys(trace))  # dedup, keep order

    def _ev(self, n, s: Scene, tr):
        ev = self._ev
        if isinstance(n, ast.BoolOp):
            vals = (ev(v, s, tr) for v in n.values)
            if isinstance(n.op, ast.And):
                out = True
                for v in vals:
                    out = v
                    if not v:
                        break
                return out
            out = False
            for v in vals:
                out = v
                if v:
                    break
            return out
        if isinstance(n, ast.UnaryOp):
            v = ev(n.operand, s, tr)
            return (not v) if isinstance(n.op, ast.Not) else -v if isinstance(n.op, ast.USub) else +v
        if isinstance(n, ast.BinOp):
            return _BIN[type(n.op)](ev(n.left, s, tr), ev(n.right, s, tr))
        if isinstance(n, ast.Compare):
            left = ev(n.left, s, tr)
            for op, c in zip(n.ops, n.comparators):
                right = ev(c, s, tr)
                if not _CMP[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, ast.Name):
            return s.t if n.id == "t" else s.need(n.id)
        if isinstance(n, ast.Attribute):
            a = n.attr
            if isinstance(n.value, ast.Name):
                o, label = s.need(n.value.id), n.value.id
            else:
                o, label = ev(n.value, s, None), f"nearest({n.value.args[0].id})"
            if a in ("dx", "dy"):
                p = s.player
                if p is None:
                    raise _Missing(s.ref)
                v = o.x - p.x if a == "dx" else o.y - p.y
            else:
                v = getattr(o, a)
            if tr is not None:
                tr.append(f"{label}.{a}={v:.0f}")
            return v
        fn = n.func.id  # ast.Call: _check allowed only FUNCS
        if fn in _OVER:
            kind = n.args[0].id
            lst = s.by.get(kind, [])
            if len(n.args) == 2:
                lst = [o for o in lst if self._holds(n.args[1], s, kind, o)]
            if fn == "nearest":
                o = s.nearest(lst)
                if o is None:
                    raise _Missing(kind)
                return o
            v = len(lst) if fn == "count" else bool(lst)
        elif fn == "dist":
            a, b = s.need(n.args[0].id), s.need(n.args[1].id)
            v = math.hypot(a.x - b.x, a.y - b.y)
        else:
            return {"abs": abs, "min": min, "max": max}[fn](*(ev(a, s, tr) for a in n.args))
        if tr is not None:
            tr.append(f"{fn}({n.args[0].id}{', …' if len(n.args) == 2 and fn != 'dist' else ''}"
                      f"{',' + n.args[1].id if fn == 'dist' else ''})={v:.0f}")
        return v

    def _holds(self, cond, s: Scene, kind: str, o) -> bool:
        """cond with kind bound to instance o; a missing kind or math error there = False."""
        had, old = kind in s.bound, s.bound.get(kind)
        s.bound[kind] = o
        try:
            return bool(self._ev(cond, s, None))
        except Exception:
            return False
        finally:
            if had:
                s.bound[kind] = old
            else:
                del s.bound[kind]


_RULE_KEYS = {"if", "tap", "hold", "click", "cooldown_ms", "tap_ms", "group"}


@dataclass
class Rule:
    cond: Cond
    action: str  # tap | hold | click
    arg: str     # key combo (tap/hold) or kind (click)
    cooldown: float = DEFAULT_COOLDOWN_MS / 1000
    tap_s: float = DEFAULT_TAP_MS / 1000
    group: str | None = None  # of rules sharing a group, only the first true one (in list order) acts
    last: float = -1e9  # when it last fired (tap/click)


@dataclass
class Rules:
    rules: list[Rule]
    stop_if: Cond | None = None
    duration_s: float = DEFAULT_DURATION_S
    fps: float = DEFAULT_FPS
    ref: str = "player"  # the reference kind: dx/dy relative to it, X = the instance nearest it

    @property
    def relative(self) -> int:
        """How many conditions use .dx/.dy (meaningless without a `ref` object)."""
        return sum(c.relative for c in [r.cond for r in self.rules] + ([self.stop_if] if self.stop_if else []))

    @property
    def kinds(self) -> list[str]:
        ks = {k for r in self.rules for k in r.cond.kinds} | {r.arg for r in self.rules if r.action == "click"}
        return sorted(ks | set(self.stop_if.kinds if self.stop_if else ()))


def parse(rules, stop_if: str | None = None, duration_s: float | None = None,
          fps: float | None = None, ref: str | None = None) -> Rules:
    """Rules from the model: a JSON string, a list of rule dicts, or {"rules": [...], "stop_if": ...,
    "duration_s": ..., "fps": ...} (explicit arguments win). ValueError says what is wrong."""
    if isinstance(rules, str):
        try:
            rules = json.loads(rules)
        except json.JSONDecodeError as e:
            raise ValueError(f"rules is not valid JSON: {e}") from None
    if isinstance(rules, dict):
        extra = set(rules) - {"rules", "stop_if", "duration_s", "fps", "ref"}
        if extra:
            raise ValueError(f"unknown keys {sorted(extra)}")
        ref = ref if ref is not None else rules.get("ref")
        stop_if = stop_if if stop_if is not None else rules.get("stop_if")
        duration_s = duration_s if duration_s is not None else rules.get("duration_s")
        fps = fps if fps is not None else rules.get("fps")
        rules = rules.get("rules", [])
    if not isinstance(rules, list) or not rules:
        raise ValueError("rules must be a non-empty list of {\"if\": ..., \"tap\"|\"hold\"|\"click\": ...}")
    out = []
    for i, r in enumerate(rules):
        try:
            if not isinstance(r, dict):
                raise ValueError("not an object")
            extra = set(r) - _RULE_KEYS
            if extra:
                raise ValueError(f"unknown keys {sorted(extra)}")
            acts = [a for a in ("tap", "hold", "click") if a in r]
            if "if" not in r or len(acts) != 1:
                raise ValueError("needs \"if\" and exactly one of tap, hold, click")
            arg = r[acts[0]]
            if not isinstance(arg, str) or not arg.strip() or (acts[0] == "click" and not arg.isidentifier()):
                raise ValueError(f"{acts[0]} needs a {'kind name' if acts[0] == 'click' else 'key'} string")
            cd = float(r.get("cooldown_ms", DEFAULT_COOLDOWN_MS))
            tap = float(r.get("tap_ms", DEFAULT_TAP_MS))
            if not (0 <= cd <= 60000 and 0 < tap <= 2000):
                raise ValueError("cooldown_ms must be 0-60000, tap_ms 1-2000")
            grp = r.get("group")
            if grp is not None and (not isinstance(grp, str) or not grp):
                raise ValueError("group must be a non-empty string")
            out.append(Rule(Cond(r["if"]), acts[0], arg.strip(), cd / 1000, tap / 1000, grp))
        except (ValueError, TypeError) as e:
            raise ValueError(f"rule {i}: {e}") from None
    dur = float(duration_s if duration_s is not None else DEFAULT_DURATION_S)
    f = float(fps if fps is not None else DEFAULT_FPS)
    if not (dur > 0 and math.isfinite(dur)) or not (f > 0 and math.isfinite(f)):
        raise ValueError("duration_s and fps must be positive")
    ref = "player" if ref is None else ref
    if not isinstance(ref, str) or not ref.isidentifier() or ref.startswith("_") or ref == "t" or ref in FUNCS:
        raise ValueError(f"ref must be a kind name, not {ref!r}")
    return Rules(out, Cond(stop_if) if stop_if else None, min(dur, MAX_DURATION_S), min(f, MAX_FPS), ref)


def percentile(xs: list[float], q: float) -> float | None:
    """Nearest-rank percentile (q in 0..1); None for no samples."""
    if not xs:
        return None
    s = sorted(xs)
    return s[min(len(s) - 1, max(0, math.ceil(q * len(s)) - 1))]


@dataclass
class Result:
    reason: str
    frames: int = 0
    elapsed: float = 0.0
    latencies_ms: list[float] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    objs: list = field(default_factory=list)
    inputs: int = 0
    # policy mode
    logs: list[str] = field(default_factory=list)     # ctx.log lines (at most MAX_EVENTS)
    step_ms: list[float] = field(default_factory=list)  # step(ctx) time in the child
    ipc_ms: list[float] = field(default_factory=list)   # frame -> child -> actions back, minus step time
    over_budget: int = 0
    traceback: str = ""
    ref_seen: int = 0  # rules: frames that had the reference kind

    @property
    def fps(self) -> float:
        return self.frames / self.elapsed if self.elapsed > 0 else 0.0

    @property
    def p50(self) -> float | None:
        return percentile(self.latencies_ms, 0.5)

    @property
    def p95(self) -> float | None:
        return percentile(self.latencies_ms, 0.95)


class _Log:
    """Event log of at most MAX_EVENTS lines: the first ones, a skipped-count line, the last ones."""

    def __init__(self, cap: int = MAX_EVENTS):
        self.head_cap, self.head, self.tail, self.skipped = cap * 3 // 4, [], deque(maxlen=cap - cap * 3 // 4 - 1), 0

    def add(self, line: str) -> None:
        if len(self.head) < self.head_cap:
            self.head.append(line)
            return
        if len(self.tail) == self.tail.maxlen:
            self.skipped += 1
        self.tail.append(line)

    def lines(self) -> list[str]:
        mid = [f"… {self.skipped} events skipped"] if self.skipped else []
        return self.head + mid + list(self.tail)


class Guard:
    """Mandatory safety stops, checked every frame. Probes are injected:
    active() -> focused window id; rect() -> (x, y, w, h) of the target, raises once it is gone;
    probe() -> (pointer x, pointer y, button mask, keymap bytes) or raises; own_terminal(wid) -> bool;
    codes_of(combo) -> keycodes our own key_down(combo) holds; ignore: keycodes never counted as the
    user's (say, modifiers a sandbox picks up from the host)."""

    def __init__(self, target: int, *, active, rect, probe, own_terminal=lambda wid: False,
                 codes_of=lambda combo: set(), ignore=()):
        self.target, self._active, self._rect, self._probe = target, active, rect, probe
        self._own, self._codes_of, self._ignore = own_terminal, codes_of, set(ignore)
        self._codes: dict[str, set[int]] = {}
        self.rect = None
        self._ptr = None
        self._base: set[int] = set()

    @staticmethod
    def _down(keymap) -> set[int]:
        return {i * 8 + b for i, byte in enumerate(keymap) for b in range(8) if byte >> b & 1}

    def _ours(self, combos) -> set[int]:
        out: set[int] = set()
        for c in combos:
            if c not in self._codes:
                try:
                    self._codes[c] = set(self._codes_of(c))
                except Exception:  # unknown codes: our own key then reads as the user's (fail closed)
                    self._codes[c] = set()
            out |= self._codes[c]
        return out

    def start(self) -> None:
        """Raise RuntimeError (nothing sent yet) unless the target is focused and safe to drive."""
        aid = self._active()
        if self._own(aid):
            raise RuntimeError("refusing: the focused window is the terminal running Claude itself")
        if aid != self.target:
            raise RuntimeError("the target window is not focused; nothing sent")
        self.rect = tuple(self._rect())
        try:
            px, py, _, keymap = self._probe()
        except Exception as e:
            raise RuntimeError(f"refusing: can't watch the pointer and keyboard for user input ({e})") from None
        self._ptr, self._base = (px, py), self._down(keymap)

    def expect_pointer(self, x: int, y: int) -> None:
        """We moved the pointer there ourselves (a click action)."""
        self._ptr = (x, y)

    def check(self, held=()) -> str | None:
        """A stop reason, or None. held: combos deskpilot holds down right now."""
        try:
            self.rect = tuple(self._rect())
        except Exception:
            return "window vanished"
        aid = self._active()
        if aid != self.target:
            return "own terminal focused" if self._own(aid) else "lost focus"
        try:
            px, py, buttons, keymap = self._probe()
        except Exception as e:
            return f"input probe failed ({e})"
        if (px, py) != self._ptr:
            return f"user input: pointer moved to {px},{py}"
        if buttons:
            return "user input: mouse button"
        down = self._down(keymap)
        self._base &= down  # a key held at the start and since released counts if pressed again
        new = down - self._base - self._ours(held) - self._ignore
        if new:
            return f"user input: key (keycode {min(new)})"
        return None


def run(rules: Rules, *, grab, detect, send, release_all, guard: Guard | None = None, origin=(0, 0),
        move=None, clock=time.monotonic, sleep=time.sleep) -> Result:
    """Run rules until a stop. grab() -> frame; detect(frame, t) -> objects (.name .x .y .w .h .vx
    .vy, frame coords); send(action, arg): ('keydown'|'keyup', combo) or ('click', (x, y)) in screen
    coords; release_all() runs whatever happens. guard: safety stops (its start() must have passed).
    move(rect): the target moved/resized (follow it with the grabber). origin: frame (0,0) on screen."""
    log, res = _Log(), Result("?")
    down: set[str] = set()           # combos we hold now
    holds: set[str] = set()          # ... because a hold rule is true
    taps: dict[str, float] = {}      # combo -> when its tap releases
    ox, oy = origin
    rect = guard.rect if guard else None
    t0 = clock()
    try:
        while True:
            now = clock()
            el = now - t0
            for c, at in list(taps.items()):  # finish taps whose time is up
                if now >= at:
                    del taps[c]
                    if c not in holds:
                        send("keyup", c)
                        down.discard(c)
            if el >= rules.duration_s:
                res.reason = f"duration {rules.duration_s:g}s"
                break
            if guard:
                why = guard.check(down)
                if why:
                    res.reason = why
                    break
                if guard.rect != rect:
                    rect = guard.rect
                    ox, oy = rect[0], rect[1]
                    if move:
                        move(rect)
            g0 = clock()
            try:
                frame = grab()
                objs = detect(frame, g0)
            except Exception as e:
                res.reason = f"capture/detect failed: {type(e).__name__}: {e}"
                break
            res.frames += 1
            res.objs = objs
            scene = Scene(objs, g0 - t0, rules.ref)
            if scene.player is not None:
                res.ref_seen += 1
            ts = f"t={scene.t:.2f}"
            if rules.stop_if and rules.stop_if.eval(scene):
                res.reason = f"stop_if ({rules.stop_if.src}; {rules.stop_if.explain(scene)})"
                break
            reacted = None  # when this frame's first reaction input went out
            want: set[str] = set()
            taken: set[str] = set()  # groups whose first true rule has been found this frame
            for r in rules.rules:
                if r.group is not None:
                    if r.group in taken or not r.cond.eval(scene):
                        continue
                    taken.add(r.group)  # claims the group even while its own cooldown runs
                if r.action == "hold":
                    if r.group is not None or r.cond.eval(scene):
                        if r.arg not in holds and r.arg not in want:
                            log.add(f"{ts} hold {r.arg} ({r.cond.explain(scene)})")
                        want.add(r.arg)
                    continue
                if scene.t - r.last < r.cooldown or (r.group is None and not r.cond.eval(scene)):
                    continue
                if r.action == "tap":
                    if r.arg in down:
                        continue
                    send("keydown", r.arg)
                    down.add(r.arg)
                    taps[r.arg] = clock() + r.tap_s
                    log.add(f"{ts} tap {r.arg} ({r.cond.explain(scene)})")
                else:  # click on the chosen instance of that kind
                    o = scene.pick(r.arg)
                    if o is None:
                        continue
                    x, y = int(ox + o.x), int(oy + o.y)
                    send("click", (x, y))
                    if guard:
                        guard.expect_pointer(x, y)
                    log.add(f"{ts} click {r.arg} at {x},{y} ({r.cond.explain(scene)})")
                r.last = scene.t
                res.inputs += 1
                reacted = reacted or clock()
            for c in sorted(holds - want):
                holds.discard(c)
                if c not in taps:
                    send("keyup", c)
                    down.discard(c)
                log.add(f"{ts} release {c}")
            for c in sorted(want - holds):
                holds.add(c)
                taps.pop(c, None)  # a hold takes over a tap's key
                if c not in down:
                    send("keydown", c)
                    down.add(c)
                    res.inputs += 1
                    reacted = reacted or clock()
            if reacted is not None:
                res.latencies_ms.append((reacted - g0) * 1000)
            left = now + 1 / rules.fps - clock()
            if left > 0:
                sleep(left)
    except Exception as e:  # an input that failed: stop, report it
        res.reason = f"input failed: {type(e).__name__}: {e}"
    finally:
        res.elapsed = clock() - t0
        try:
            release_all()
        except Exception as e:
            res.reason += f"; releasing keys failed: {e}"
        log.add(f"t={res.elapsed:.2f} stop: {res.reason}")
        res.events = log.lines()
    return res


class _Stop(Exception):
    pass


def run_policy(pol, *, duration_s: float, fps: float, grab, detect, send, release_all, guard: Guard | None = None,
               origin=(0, 0), move=None, norm=lambda combo: combo, clock=time.monotonic,
               sleep=time.sleep) -> Result:
    """Run a policy (policy.Policy, or anything with .step(frame, t, dt, objs, pending) -> (actions,
    logs, step_ms) and .budget_ms) until a stop. Same guards, input and release_all as run(); the
    policy's actions: ["tap", key, ms] | ["down", key] | ["up", key] | ["keys", "a b c", gap_ms] (queued,
    sent between frames) | ["click", x, y] (frame coords) | ["stop", reason]. norm(key) -> the combo
    as send() holds it (raises ValueError for a bad one)."""
    from .policy import PolicyError
    duration_s, fps = min(float(duration_s), MAX_DURATION_S), min(float(fps), MAX_FPS)
    log, plog, res = _Log(), _Log(), Result("?")
    down: set[str] = set()              # combos we hold now
    taps: dict[str, float] = {}          # combo -> when its tap/queued press releases
    queue: deque = deque()               # (when, combo, hold_s) presses still to send
    ox, oy = origin
    rect = guard.rect if guard else None
    t0 = clock()
    last_g = None
    frame_wh = (0, 0)

    def due(now: float) -> None:
        """Release taps whose time is up; press queued keys whose time came (guard-checked)."""
        for c, at in list(taps.items()):
            if now >= at:
                del taps[c]
                send("keyup", c)
                down.discard(c)
        while queue and queue[0][0] <= now:
            _, c, hold = queue.popleft()
            if c in down:  # held by a "down" action (or still in a tap): press it again after release
                if c not in taps:
                    continue
                send("keyup", c)
                down.discard(c)
                del taps[c]
            if guard:
                why = guard.check(down)
                if why:
                    res.reason = why
                    raise _Stop
            send("keydown", c)
            down.add(c)
            taps[c] = clock() + hold
            res.inputs += 1

    try:
        while True:
            now = clock()
            due(now)
            if now - t0 >= duration_s:
                res.reason = f"duration {duration_s:g}s"
                break
            if guard:
                why = guard.check(down)
                if why:
                    res.reason = why
                    break
                if guard.rect != rect:
                    rect = guard.rect
                    ox, oy = rect[0], rect[1]
                    if move:
                        move(rect)
            g0 = clock()
            try:
                frame = grab()
                objs = detect(frame, g0) if detect else []
            except Exception as e:
                res.reason = f"capture/detect failed: {type(e).__name__}: {e}"
                break
            res.frames += 1
            res.objs = objs
            frame_wh = (frame.shape[1], frame.shape[0])
            t = g0 - t0
            ts = f"t={t:.2f}"
            s0 = clock()
            try:
                actions, logs, ms = pol.step(frame, t, 0.0 if last_g is None else g0 - last_g, objs, len(queue))
            except PolicyError as e:
                res.reason = f"policy {e.kind}: {e.msg}"
                res.traceback = e.tb
                break
            last_g = g0
            res.step_ms.append(ms)
            res.ipc_ms.append(max(0.0, (clock() - s0) * 1000 - ms))
            if ms > pol.budget_ms:
                res.over_budget += 1
            for line in logs:
                plog.add(f"{ts} {line}")
            reacted = None
            stop = None
            try:
                for a in actions:
                    k = a[0]
                    if k == "stop":
                        stop = f"policy stop: {a[1][:200]}"
                        break
                    if k == "click":
                        x, y = int(a[1]), int(a[2])
                        if not (0 <= x < frame_wh[0] and 0 <= y < frame_wh[1]):
                            raise ValueError(f"click {x},{y} is outside the window ({frame_wh[0]}x{frame_wh[1]})")
                        send("click", (ox + x, oy + y))
                        if guard:
                            guard.expect_pointer(ox + x, oy + y)
                        log.add(f"{ts} click {x},{y}")
                    elif k == "keys":
                        gap = a[2] / 1000
                        at = max(clock(), queue[-1][0] + gap if queue else 0.0)
                        toks = [norm(tok) for tok in a[1].split()]
                        for i, c in enumerate(toks):
                            queue.append((at + i * gap, c, max(0.005, min(DEFAULT_TAP_MS / 1000, gap * 0.6))))
                        log.add(f"{ts} keys {a[1][:120]}")
                        continue  # queued: not a reaction in this frame
                    else:
                        c = norm(a[1])
                        if k == "tap":
                            if c in down:
                                continue
                            send("keydown", c)
                            down.add(c)
                            taps[c] = clock() + a[2] / 1000
                        elif k == "down":
                            taps.pop(c, None)
                            if c in down:
                                continue
                            send("keydown", c)
                            down.add(c)
                        else:  # up
                            taps.pop(c, None)
                            if c not in down:
                                continue
                            send("keyup", c)
                            down.discard(c)
                        log.add(f"{ts} {k} {c}")
                    res.inputs += 1
                    reacted = reacted or clock()
            except ValueError as e:  # a bad key or click from the policy
                res.reason = f"policy error: bad action: {e}"
                break
            if reacted is not None:
                res.latencies_ms.append((reacted - g0) * 1000)
            if stop:
                res.reason = stop
                break
            nxt = now + 1 / fps
            while True:  # until the next frame, sending queued keys on time
                t_ = clock()
                due(t_)
                if t_ >= nxt:
                    break
                wake = min([nxt] + [q[0] for q in list(queue)[:1]] + list(taps.values()))
                sleep(max(0.0, min(wake, nxt) - t_))
    except _Stop:
        pass
    except Exception as e:  # an input that failed: stop, report it
        res.reason = f"input failed: {type(e).__name__}: {e}"
    finally:
        res.elapsed = clock() - t0
        try:
            release_all()
        except Exception as e:
            res.reason += f"; releasing keys failed: {e}"
        log.add(f"t={res.elapsed:.2f} stop: {res.reason}")
        res.events = log.lines()
        res.logs = plog.lines() if plog.head else []
    return res


class ScriptApi:
    """Parent side of run()'s api: serves the script's calls. Every call first passes the guard (focus,
    vanished window, user takeover), input goes through send() as in play(), coordinates are window
    coordinates. Injected: grab() -> frame of the window; put_frame(frame) -> reply for the child;
    ocr(region_or_None) -> [(x, y, text)] window coords; wait_for(cond, text, timeout, quiet_ms) ->
    str (raises on timeout) for title/stable/text; title() -> str; detect(frame, t) -> objs or None;
    take_image(shape) -> the shown image; ui(query) -> str; act(ref, text, mark, action, value, role,
    verify, timeout) -> str (an input: refused in a look-only run()); marks(show) -> (legend, BGR image).
    Handlers raise policy.ApiStop to end the script."""

    def __init__(self, *, guard: Guard | None, send, grab, put_frame, ocr, wait_for, title, take_image,
                 detect=None, match=None, norm=lambda c: c, clip=None, ui=None, act=None, marks=None,
                 clock=time.monotonic, sleep=time.sleep):
        self.guard, self.send, self.grab, self.put_frame, self.ocr_fn = guard, send, grab, put_frame, ocr
        self.wait_for, self.title_fn, self.take_image, self.detect = wait_for, title, take_image, detect
        self.match, self.norm, self.clock, self.sleep, self.clip_fn = match, norm, clock, sleep, clip
        self.ui_fn, self.act_fn, self.marks_fn = ui, act, marks
        self.down: set[str] = set()
        self.inputs = 0
        self.log = _Log()
        self.image = None
        self.t0 = clock()

    def handlers(self) -> dict:
        return {n: getattr(self, "h_" + n) for n in ("frame", "ocr", "keys", "tap", "down", "up", "click", "wait",
                                                     "wait_until", "title", "track_look", "show", "clip",
                                                     "ui", "act", "screenshot_marks")}

    # -- plumbing
    def _check(self) -> None:
        from .policy import ApiStop
        if self.guard:
            why = self.guard.check(self.down)
            if why:
                raise ApiStop(why)

    def _left(self, deadline: float) -> float:
        from .policy import ApiStop
        left = deadline - self.clock()
        if left <= 0:
            raise ApiStop("timed out (timeout_s)")
        return left

    def _pause(self, s: float, deadline: float) -> None:
        """Sleep s seconds (cut at the deadline), checking the guard every 30 ms."""
        end = min(self.clock() + s, deadline)
        while True:
            self._check()
            left = end - self.clock()
            if left <= 0:
                break
            self.sleep(min(0.03, left))
        self._left(deadline)

    def _rect(self):
        return self.guard.rect if self.guard else None

    def _ev(self, what: str) -> None:
        self.log.add(f"t={self.clock() - self.t0:.2f} {what}")

    # -- reading
    def h_frame(self, kw, deadline):
        self._check()
        return self.put_frame(self.grab())

    def h_title(self, kw, deadline):
        self._check()
        return self.title_fn()

    def h_ocr(self, kw, deadline):
        self._check()
        region = kw.get("region")
        if region is not None:
            if not (isinstance(region, list) and len(region) == 4 and all(isinstance(v, (int, float)) for v in region)):
                raise ValueError("region must be (x, y, w, h) in window coordinates")
            region = tuple(int(v) for v in region)
        lines = self.ocr_fn(region)
        find = kw.get("find")
        if find:
            lines = self.match(lines, str(find)) if self.match else [t for t in lines if str(find).lower() in t[2].lower()]
        return [list(t) for t in lines]

    def h_track_look(self, kw, deadline):
        from .policy import _obj
        self._check()
        if self.detect is None:
            return []
        return [_obj(o) for o in self.detect(self.grab(), self.clock())]

    def h_wait(self, kw, deadline):
        ms = float(kw.get("ms", 0))
        if not 0 <= ms <= 120000:
            raise ValueError("wait ms must be 0-120000")
        self._pause(ms / 1000, deadline)
        return None

    def h_wait_until(self, kw, deadline):
        from .policy import diff
        cond = kw.get("cond")
        timeout = min(float(kw.get("timeout", 5)), max(0.0, self._left(deadline) - 0.05))
        self._check()
        t0 = self.clock()
        if cond in ("title", "stable", "text"):
            if cond != "stable" and not kw.get("text"):
                raise ValueError(f"wait_until('{cond}') needs text=")
            try:
                got = self.wait_for(cond, kw.get("text"), timeout, float(kw.get("quiet_ms", 300)))
                ok = True
            except RuntimeError as e:
                got, ok = str(e), False
            self._check()
            return {"ok": ok, "ms": round((self.clock() - t0) * 1000), "what": got}
        if cond != "change":
            raise ValueError("wait_until cond must be change | stable | title | text")
        region = kw.get("region")

        def cut(f):
            if not region:
                return f
            x, y, w, h = (int(v) for v in region)
            return f[max(0, y):y + h, max(0, x):x + w]
        thr = float(kw.get("threshold", 0.001))
        f0 = cut(self.grab()).copy()
        while True:
            self._pause(0.015, deadline)
            f = cut(self.grab())
            d = diff(f0, f) if f.shape == f0.shape else {"bbox": None, "fraction": 1.0}
            if d["fraction"] > thr:
                return {"ok": True, "ms": round((self.clock() - t0) * 1000), **d}
            if self.clock() - t0 >= timeout:
                return {"ok": False, "ms": round((self.clock() - t0) * 1000), **d}

    # -- input (guarded)
    def _press(self, c: str) -> None:
        self._check()
        self.send("keydown", c)
        self.down.add(c)
        self.inputs += 1

    def _release(self, c: str) -> None:
        if c in self.down:
            self.send("keyup", c)
            self.down.discard(c)

    def h_keys(self, kw, deadline):
        gap = float(kw.get("gap_ms", 60)) / 1000
        if not 0 < gap <= 5:
            raise ValueError("gap_ms must be 1-5000")
        toks = [self.norm(t) for t in str(kw.get("keys", "")).split()]
        if not toks:
            raise ValueError("keys needs keys")
        hold = max(0.005, min(DEFAULT_TAP_MS / 1000, gap * 0.6))
        self._ev(f"keys {' '.join(toks)[:120]}")
        for i, c in enumerate(toks):
            was = c in self.down
            if was:  # held by api.down(): press it again
                self._release(c)
            self._press(c)
            try:
                self._pause(hold, deadline)
            finally:
                self._release(c)
            if i < len(toks) - 1:
                self._pause(gap - hold, deadline)
        return len(toks)

    def h_tap(self, kw, deadline):
        c = self.norm(str(kw.get("key", "")))
        ms = float(kw.get("ms", 60))
        if not 0 < ms <= 5000:
            raise ValueError("tap ms must be 1-5000")
        self._ev(f"tap {c}")
        self._release(c)
        self._press(c)
        try:
            self._pause(ms / 1000, deadline)
        finally:
            self._release(c)
        return None

    def h_down(self, kw, deadline):
        c = self.norm(str(kw.get("key", "")))
        if c not in self.down:
            self._ev(f"down {c}")
            self._press(c)
        return None

    def h_up(self, kw, deadline):
        c = self.norm(str(kw.get("key", "")))
        if c in self.down:
            self._ev(f"up {c}")
        self._release(c)
        return None

    def h_click(self, kw, deadline):
        self._check()
        x, y = int(kw.get("x", -1)), int(kw.get("y", -1))
        r = self._rect()
        if r is not None:
            if not (0 <= x < r[2] and 0 <= y < r[3]):
                raise ValueError(f"click {x},{y} is outside the window ({r[2]}x{r[3]})")
            x, y = x + r[0], y + r[1]
        self._ev(f"click {kw.get('x')},{kw.get('y')}")
        self.send("click", (x, y))
        self.inputs += 1
        if self.guard:
            self.guard.expect_pointer(x, y)
        return None

    def h_clip(self, kw, deadline):
        """Recorded frames: clip(seconds, frames, after) -> ((n, h, w, 3) array, [time offsets])."""
        self._check()
        if self.clip_fn is None:
            raise ValueError("no recording available")
        seconds, n = float(kw.get("seconds", 2)), int(kw.get("frames", 6))
        if not (0 < seconds <= 10 and 1 <= n <= 30):
            raise ValueError("clip: seconds 0-10, frames 1-30")
        if kw.get("after") and self.clock() + seconds > deadline:
            raise ValueError(f"clip(after=True) of {seconds:g} s would run past timeout_s")
        stack, times = self.clip_fn(seconds, n, bool(kw.get("after")))
        rep = self.put_frame(stack)
        rep["times"] = times
        return rep

    # -- accessibility tree and marks (served by the server's ui()/act()/screenshot(marks=True))
    def h_ui(self, kw, deadline):
        self._check()
        if self.ui_fn is None:
            raise ValueError("no accessibility tree available")
        q = kw.get("query")
        return self.ui_fn(None if q is None else str(q))

    def h_act(self, kw, deadline):
        self._check()
        if self.act_fn is None or self.guard is None:
            raise ValueError("api.act() sends input: not available in a look-only run()")
        target, mark = kw.get("target"), kw.get("mark")
        ref = text = None
        if mark is None and isinstance(target, (int, float)) and not isinstance(target, bool):
            mark = int(target)
        elif mark is None:
            t = str(target or "").strip()
            if not t:
                raise ValueError("api.act() needs a ref ('e12'), a mark number or the element's text")
            if t.strip("[]").startswith("e") and t.strip("[]")[1:].isdigit():
                ref = t.strip("[]")
            else:
                text = t
        action = str(kw.get("action") or "click")
        self._ev(f"act {action} {ref or (f'mark {mark}' if mark is not None else repr(text))}"[:120])
        out = self.act_fn(ref=ref, text=text, mark=mark, action=action,
                          value=None if kw.get("text") is None else str(kw.get("text")),
                          role=None if kw.get("role") is None else str(kw.get("role")),
                          verify=bool(kw.get("verify", True)), timeout=min(3.0, max(0.0, self._left(deadline) - 0.2)))
        self.inputs += 1
        self._check()
        return out

    def h_screenshot_marks(self, kw, deadline):
        self._check()
        if self.marks_fn is None:
            raise ValueError("marks unavailable")
        legend, img = self.marks_fn()
        if kw.get("show"):
            if self.image is not None:
                raise ValueError("api.show() works once per run()")
            self.image = img
        return legend

    def h_show(self, kw, deadline):
        if self.image is not None:
            raise ValueError("api.show() works once per run()")
        self.image = self.take_image(kw.get("shape"))
        return None
