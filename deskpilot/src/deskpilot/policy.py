"""Policy mode: model-written Python that decides every frame, run in a locked-down child process.

The parent (play() in react.py/server.py) owns the display: it grabs frames, writes them to a
shared-memory buffer, asks the child for actions over a pipe and sends all input itself, with play's
guards. The child never sees X, the environment or the user's files:
  - python -I, empty environment, cwd an empty temp dir, its own fds only (pipes, the frame buffer);
  - the source is checked statically (no _private/dunder attributes, frame/code attributes, imports
    outside an allow-list) and runs with builtins lacking open/exec/eval/compile/__import__/...;
    allowed modules are read-only proxies that hide submodules and file/code functions;
  - then the OS: RLIMIT_AS/NOFILE/NPROC/CPU/FSIZE, and a seccomp filter (x86-64) that refuses
    opening files, sockets, exec, fork, kill, ptrace and path changes;
  - PR_SET_PDEATHSIG: it dies with the parent; the parent kills it when play() ends or a step runs
    over budget.
Run as a child: python -I policy.py --child ..."""
from __future__ import annotations

import ast
import json
import os
import select
import signal
import struct
import subprocess
import sys
import tempfile
import time

ALLOWED_IMPORTS = ("math", "random", "itertools", "collections", "functools", "heapq", "bisect", "statistics",
                   "numpy", "cv2")
# Submodules a policy may reach (as proxies); every other module attribute is hidden.
SUBMODULES = {"numpy.linalg", "numpy.random", "numpy.fft", "collections.abc"}
# Attributes that reach frames, code, globals or raw memory/files, refused by name everywhere.
BAD_ATTRS = {"gi_frame", "gi_code", "gi_yieldfrom", "cr_frame", "cr_code", "cr_await", "cr_origin",
             "ag_frame", "ag_code", "ag_await", "f_back", "f_globals", "f_locals", "f_builtins", "f_code",
             "f_trace", "tb_frame", "tb_next", "func_globals", "func_code", "mro", "ctypes", "tofile", "dump",
             "co_code", "co_consts", "co_names"}
_NUMPY_DENY = {"load", "save", "savez", "savez_compressed", "loadtxt", "savetxt", "genfromtxt", "fromfile",
               "fromregex", "memmap", "DataSource", "ctypeslib", "testing", "f2py", "distutils", "show_config",
               "show_runtime", "info", "lookfor", "source", "get_include", "test", "lib", "ndarray"}
_CV2_OK = {
    "cvtColor", "inRange", "threshold", "adaptiveThreshold", "resize", "GaussianBlur", "blur", "medianBlur",
    "absdiff", "add", "subtract", "multiply", "addWeighted", "bitwise_and", "bitwise_or", "bitwise_not",
    "bitwise_xor", "countNonZero", "findNonZero", "findContours", "contourArea", "boundingRect", "minAreaRect",
    "minEnclosingCircle", "moments", "arcLength", "approxPolyDP", "convexHull", "matchTemplate", "minMaxLoc",
    "connectedComponents", "connectedComponentsWithStats", "dilate", "erode", "morphologyEx",
    "getStructuringElement", "Canny", "HoughCircles", "HoughLinesP", "split", "merge", "mean", "meanStdDev",
    "calcHist", "compareHist", "normalize", "flip", "rotate", "distanceTransform", "pyrDown", "pyrUp", "Sobel",
    "Laplacian", "goodFeaturesToTrack", "calcOpticalFlowPyrLK", "integral", "reduce", "sumElems", "LUT",
}
STATE_MAX = 1 << 20      # bytes of JSON kept across play() calls
MSG_MAX = 4 << 20        # largest message the parent accepts from the child
LOG_PER_STEP = 20
SETUP_TIMEOUT_S = 5.0
START_TIMEOUT_S = 20.0   # child start: interpreter + numpy + cv2 imports
MEM_LIMIT = 1 << 30      # RLIMIT_AS headroom above what the imports already use


# ---------------------------------------------------------------- static check (parent and child)

def check(source: str, need_step: bool = True) -> ast.Module:
    """Parse and check policy (or run() script) source; ValueError says what is refused."""
    if not isinstance(source, str) or not source.strip():
        raise ValueError("policy must be Python source defining step(ctx)" if need_step else "code is empty")
    if len(source) > 200_000:
        raise ValueError("policy source over 200 kB")
    try:
        tree = ast.parse(source, "<policy>")
    except SyntaxError as e:
        raise ValueError(f"policy syntax error line {e.lineno}: {e.msg}") from None
    for n in ast.walk(tree):
        line = getattr(n, "lineno", "?")
        if isinstance(n, ast.Attribute) and (n.attr.startswith("_") or n.attr in BAD_ATTRS):
            raise ValueError(f"line {line}: attribute .{n.attr} is not allowed in a policy")
        if isinstance(n, ast.Name) and n.id.startswith("__"):
            raise ValueError(f"line {line}: name {n.id} is not allowed in a policy")
        if isinstance(n, ast.MatchClass) and any(a.startswith("_") or a in BAD_ATTRS for a in n.kwd_attrs):
            raise ValueError(f"line {line}: pattern attribute not allowed in a policy")
        if isinstance(n, ast.Import):
            for a in n.names:
                if not _import_ok(a.name):
                    raise ValueError(f"line {line}: import {a.name} not allowed (allowed: {', '.join(ALLOWED_IMPORTS)})")
        if isinstance(n, ast.ImportFrom):
            if n.level or not n.module or not _import_ok(n.module):
                raise ValueError(f"line {line}: from {'.' * n.level}{n.module or ''} import not allowed "
                                 f"(allowed: {', '.join(ALLOWED_IMPORTS)})")
            if any(a.name == "*" or a.name.startswith("_") for a in n.names):
                raise ValueError(f"line {line}: import * / private names not allowed")
    if need_step and not any(isinstance(n, ast.FunctionDef) and n.name == "step" for n in tree.body):
        raise ValueError("policy must define step(ctx) at top level")
    return tree


def _import_ok(name: str) -> bool:
    return name in ALLOWED_IMPORTS or name in SUBMODULES


# ---------------------------------------------------------------- framing (both sides)

def _send(fd: int, obj) -> None:
    data = json.dumps(obj, separators=(",", ":")).encode()
    buf = struct.pack("<I", len(data)) + data
    while buf:
        buf = buf[os.write(fd, buf):]


def _read_exact(fd: int, n: int, deadline: float | None) -> bytes | None:
    """n bytes, or None on EOF; TimeoutError past deadline (monotonic)."""
    out = bytearray()
    while len(out) < n:
        if deadline is not None:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([fd], [], [], left)[0]:
                raise TimeoutError
        chunk = os.read(fd, n - len(out))
        if not chunk:
            return None
        out += chunk
    return bytes(out)


def _recv(fd: int, deadline: float | None = None, limit: int = MSG_MAX):
    head = _read_exact(fd, 4, deadline)
    if head is None:
        return None
    (n,) = struct.unpack("<I", head)
    if n > limit:
        raise ValueError(f"message of {n} bytes over the {limit} limit")
    data = _read_exact(fd, n, deadline)
    return None if data is None else json.loads(data)


# ---------------------------------------------------------------- parent side

class PolicyError(RuntimeError):
    """kind: error (the policy raised; tb = its traceback) | killed (over budget / CPU) | died | bad."""

    def __init__(self, kind: str, msg: str, tb: str = ""):
        super().__init__(msg)
        self.kind, self.msg, self.tb = kind, msg, tb


_ACTIONS = {"tap", "down", "up", "keys", "click", "stop"}


def _valid_action(a) -> list:
    """The parent re-checks every action from the child (which is untrusted)."""
    if not isinstance(a, list) or not a or a[0] not in _ACTIONS:
        raise PolicyError("bad", f"bad action {a!r}")
    k = a[0]
    ok = (k in ("tap", "down", "up", "keys", "stop") and len(a) >= 2 and isinstance(a[1], str) and 0 < len(a[1]) < 2000
          and (k not in ("tap", "keys") or len(a) == 3 and isinstance(a[2], (int, float)) and 0 < a[2] <= 5000)
          ) or (k == "click" and len(a) == 3 and all(isinstance(v, (int, float)) for v in a[1:]))
    if not ok:
        raise PolicyError("bad", f"bad action {a!r}")
    return a


class Policy:
    """Parent handle of one policy child for one play() call."""
    NEED_STEP = True
    FIRST_CAP = 1 << 20  # frame buffer bytes to start with (grown by the parent as frames need)

    def __init__(self, source: str, *, args=None, state: dict | None = None, budget_ms: float = 50,
                 cpu_s: float = 140):
        check(source, self.NEED_STEP)
        self.source, self.args, self.state = source, {} if args is None else args, dict(state or {})
        self.budget_ms = float(budget_ms)
        self.cpu_s = int(cpu_s) + 1
        self.proc = None
        self.pid = None
        self._cap = 0
        self._mm = None
        self._memfd = -1
        self._tmp = None

    # -- life cycle
    def start(self) -> list[str]:
        """Spawn the child, run setup(ctx). Returns setup's log lines; PolicyError on failure."""
        self._spawn()
        rep = self._call({"op": "init", "source": self.source, "args": self.args, "state": self.state},
                         SETUP_TIMEOUT_S, "setup")
        return rep.get("logs", [])

    def _spawn(self) -> None:
        if sys.platform != "linux" or os.uname().machine != "x86_64":
            raise PolicyError("bad", "policy mode needs Linux x86-64 (its sandbox uses an x86-64 seccomp filter)")
        self._tmp = tempfile.TemporaryDirectory(prefix="deskpilot-policy-")
        self._memfd = os.memfd_create("deskpilot-frame", 0)
        self._grow(self.FIRST_CAP)
        p2c_r, p2c_w = os.pipe()
        c2p_r, c2p_w = os.pipe()
        self._err_path = os.path.join(self._tmp.name, "stderr")
        paths = [p for p in sys.path if p and os.path.isdir(p)]  # to find numpy/cv2 as we do
        with open(self._err_path, "wb") as err:
            self.proc = subprocess.Popen(
                [sys.executable, "-I", os.path.abspath(__file__), "--child", str(p2c_r), str(c2p_w),
                 str(self._memfd), str(os.getpid()), str(self.cpu_s), json.dumps(paths)],
                pass_fds=(p2c_r, c2p_w, self._memfd), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=err, cwd=self._tmp.name, close_fds=True, start_new_session=True,
                env={"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"})
        os.close(p2c_r)
        os.close(c2p_w)
        self.pid, self._w, self._r = self.proc.pid, p2c_w, c2p_r
        self._call(None, START_TIMEOUT_S, "start")  # the child's "ready"

    def _grow(self, n: int) -> None:
        import mmap
        if n <= self._cap:
            return
        cap = max(n, self._cap * 2)
        if self._mm is not None:
            self._mm.close()
        os.ftruncate(self._memfd, cap)
        self._mm = mmap.mmap(self._memfd, cap)
        self._cap = cap

    def _call(self, msg, timeout: float, what: str) -> dict:
        try:
            if msg is not None:
                _send(self._w, msg)
            rep = _recv(self._r, time.monotonic() + timeout)
        except TimeoutError:
            self.close()
            raise PolicyError("killed", f"{what} took over {timeout * 1000:.0f} ms; policy process killed") from None
        except (OSError, ValueError) as e:
            rep, err = None, e
        else:
            err = None
        if rep is None:
            raise PolicyError("died", f"policy process died during {what}: {self._death(err)}")
        if not isinstance(rep, dict):
            raise PolicyError("bad", f"bad reply from the policy process during {what}")
        if "error" in rep:
            raise PolicyError("error", str(rep.get("msg", "policy raised"))[:500], str(rep["error"])[-6000:])
        return rep

    def _death(self, err) -> str:
        try:
            code = self.proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.close()
            code = self.proc.returncode
        why = {-signal.SIGXCPU: "CPU time limit", -signal.SIGKILL: "killed (memory or limits)",
               -signal.SIGSEGV: "crashed (SIGSEGV)", -signal.SIGSYS: "refused system call"}.get(code, f"exit {code}")
        try:
            with open(self._err_path, "rb") as f:
                tail = f.read()[-600:].decode(errors="replace").strip()
        except OSError:
            tail = ""
        return why + (f" ({err})" if err else "") + (f"; stderr: {tail}" if tail else "")

    def step(self, frame, t: float, dt: float, objs: list, pending: int) -> tuple[list, list, float]:
        """(actions, log lines, ms the policy's step took in the child). PolicyError stops play."""
        import numpy as np
        f = np.ascontiguousarray(frame)
        n = f.nbytes
        if n > self._cap:
            self._grow(n)
        np.frombuffer(self._mm, np.uint8, n)[:] = f.reshape(-1)
        rep = self._call({"op": "step", "shape": list(f.shape), "cap": self._cap, "t": t, "dt": dt,
                          "pending": pending, "objs": [_obj(o) for o in objs]},
                         self.budget_ms * 4 / 1000, "a step")
        acts = rep.get("actions", [])
        if not isinstance(acts, list):
            raise PolicyError("bad", "bad actions from the policy process")
        return [_valid_action(a) for a in acts], [str(x)[:300] for x in rep.get("logs", [])][:LOG_PER_STEP], \
            float(rep.get("ms", 0))

    def finish(self) -> dict | None:
        """Ask for ctx.state and end the child. None if it can't be had (dead child, not JSON)."""
        state = None
        if self.proc and self.proc.poll() is None:
            try:
                rep = self._call({"op": "end"}, 1.0, "end")
                st = rep.get("state")
                if isinstance(st, dict) and len(json.dumps(st)) <= STATE_MAX:
                    state = st
                self.state_error = rep.get("state_error")
            except PolicyError as e:
                self.state_error = e.msg
        self.close()
        return state

    def close(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except OSError:
                pass
            self.proc.wait()
        for fd in ("_w", "_r"):
            v = getattr(self, fd, -1)
            if v >= 0:
                try:
                    os.close(v)
                except OSError:
                    pass
                setattr(self, fd, -1)
        if self._mm is not None:
            self._mm.close()
            self._mm = None
        if self._memfd >= 0:
            os.close(self._memfd)
            self._memfd = -1
        if self._tmp is not None:
            self._tmp.cleanup()
            self._tmp = None

    state_error = None


class ApiStop(Exception):
    """Raised by a run() api handler in the parent: stop the script now (a guard tripped, time is up)."""


class Script(Policy):
    """Parent handle of one run() script: executed once in the same sandboxed child as a policy.
    Its api calls come back over the pipe and are served by handlers (in the parent, with guards)."""
    NEED_STEP = False
    FIRST_CAP = 4 << 20  # room for api.show()'s image too (the child can't grow the buffer)
    SHOW_MAX = 1024

    def __init__(self, source: str, *, args=None, state: dict | None = None, timeout_s: float = 10):
        super().__init__(source, args=args, state=state, cpu_s=timeout_s + 5)
        self.timeout_s = float(timeout_s)

    def put_frame(self, frame) -> dict:
        """Frame into the shared buffer; the reply the child's api.frame() reads it with."""
        import numpy as np
        f = np.ascontiguousarray(frame, dtype=np.uint8)
        if f.ndim not in (3, 4) or f.shape[-1] != 3:
            raise ValueError(f"frame must be (h, w, 3) or (n, h, w, 3), not {f.shape}")
        if f.nbytes > self._cap:
            self._grow(f.nbytes)
        np.frombuffer(self._mm, np.uint8, f.nbytes)[:] = f.reshape(-1)
        return {"shape": list(f.shape), "cap": self._cap}

    def take_image(self, shape):
        """The image api.show() wrote into the shared buffer, checked: (h, w, 3) uint8 copy."""
        import numpy as np
        if (not isinstance(shape, list) or len(shape) != 3 or shape[2] != 3
                or not all(isinstance(v, int) and 0 < v <= self.SHOW_MAX for v in shape[:2])):
            raise ValueError(f"bad image shape {shape!r}")
        n = shape[0] * shape[1] * 3
        return np.frombuffer(self._mm, np.uint8, n).reshape(shape).copy()

    def run(self, handlers: dict) -> dict:
        """Run the script to the end. handlers: api name -> fn(kwargs, deadline) -> JSON value, may raise
        ApiStop (stops the script: result kind 'stopped') or another error (raised in the script).
        Returns {"output", "result", "state", "error", "msg", "kind", "image"(shape)}; never raises."""
        try:
            self._spawn()
        except PolicyError as e:
            return {"kind": e.kind, "msg": e.msg, "output": ""}
        deadline = time.monotonic() + self.timeout_s
        _send(self._w, {"op": "init", "mode": "script", "source": self.source, "args": self.args,
                        "state": self.state, "cap": self._cap})
        while True:
            try:
                msg = _recv(self._r, deadline)
            except TimeoutError:
                self.close()
                return {"kind": "killed", "msg": f"timed out after {self.timeout_s:g} s; script killed", "output": ""}
            except (OSError, ValueError) as e:
                msg, err = None, e
            else:
                err = None
            if msg is None:
                return {"kind": "died", "msg": f"script process died: {self._death(err)}", "output": ""}
            if not isinstance(msg, dict):
                self.close()
                return {"kind": "bad", "msg": "bad message from the script process", "output": ""}
            if msg.get("op") != "call":
                self.close()
                msg.setdefault("kind", "error" if "error" in msg else "done")
                return msg
            fn, kw = msg.get("fn"), msg.get("kw")
            h = handlers.get(fn) if isinstance(fn, str) else None
            try:
                if h is None or not isinstance(kw, dict):
                    raise ValueError(f"no api.{fn}()")
                out = {"ok": h(kw, deadline)}
            except ApiStop as e:
                self.close()
                return {"kind": "stopped", "msg": str(e), "output": "", "at": fn}
            except Exception as e:  # the script sees it as an exception of its api call
                out = {"error": f"{type(e).__name__}: {e}"[:500]}
            try:
                _send(self._w, out)
            except OSError:
                pass  # it died: the next _recv says so


def _obj(o) -> dict:
    return {k: (float(getattr(o, k, 0)) if k in ("vx", "vy", "score") else int(getattr(o, k, 0)))
            for k in ("x", "y", "w", "h", "vx", "vy", "score", "id")} | {"name": str(o.name)}


# ---------------------------------------------------------------- child side

_X86_64 = 0xC000003E
_DENY_SYSCALLS = (  # x86-64 numbers: refused with EPERM once the policy runs
    2, 16, 22, 32, 33, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 62, 76, 77,
    80, 81, 82, 83, 84, 85, 86, 87, 88, 90, 91, 92, 93, 94, 101, 129, 132, 133, 135, 155, 157, 159, 160, 161, 163,
    164, 165, 166, 167, 168, 169, 170, 171, 172, 173, 175, 176, 179, 188, 189, 190, 197, 198, 199, 200, 213, 227,
    234, 235, 246, 248, 249, 250, 253, 254, 257, 258, 259, 260, 261, 263, 264, 265, 266, 268, 272, 275, 276, 280,
    282, 283, 284, 288, 289, 290, 291, 292, 293, 294, 297, 298, 300, 301, 302, 303, 304, 308, 310, 311, 312, 313,
    316, 317, 319, 320, 321, 322, 323, 326, 424, 425, 426, 427, 428, 429, 430, 431, 432, 433, 434, 435, 437, 438,
    440, 442, 447)


def _seccomp() -> None:
    import ctypes
    ins = [(0x20, 0, 0, 4), (0x15, 1, 0, _X86_64), (0x06, 0, 0, 0x00050001),  # wrong arch: EPERM all
           (0x20, 0, 0, 0), (0x35, 0, 1, 0x40000000), (0x06, 0, 0, 0x00050001)]  # x32 ABI: EPERM
    for nr in _DENY_SYSCALLS:
        ins += [(0x15, 0, 1, nr), (0x06, 0, 0, 0x00050001)]
    ins.append((0x06, 0, 0, 0x7FFF0000))  # allow the rest

    class F(ctypes.Structure):
        _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte), ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint)]

    class P(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(F))]
    arr = (F * len(ins))(*[F(*i) for i in ins])
    prog = P(len(ins), arr)
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    if libc.prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS
        raise OSError(ctypes.get_errno(), "PR_SET_NO_NEW_PRIVS failed")
    if libc.prctl(22, 2, ctypes.addressof(prog), 0, 0) != 0:  # PR_SET_SECCOMP, SECCOMP_MODE_FILTER
        raise OSError(ctypes.get_errno(), "seccomp filter refused")


def _lockdown(cpu_s: int) -> None:
    """Resource limits, then the seccomp filter. After this no new fd, process or file change."""
    import resource
    with open("/proc/self/status") as f:
        vm = next(int(l.split()[1]) * 1024 for l in f if l.startswith("VmSize:"))
    top = max(int(n) for n in os.listdir("/proc/self/fd"))
    for lim, v in ((resource.RLIMIT_AS, vm + MEM_LIMIT), (resource.RLIMIT_CPU, cpu_s),
                   (resource.RLIMIT_NOFILE, top + 1), (resource.RLIMIT_NPROC, 0),
                   (resource.RLIMIT_FSIZE, 1 << 20), (resource.RLIMIT_CORE, 0)):
        resource.setrlimit(lim, (v, v))
    _seccomp()


class _Module:
    """Read-only view of an allowed module: no private names, no submodules beyond SUBMODULES,
    no file/code functions."""
    __slots__ = ("_m",)

    def __init__(self, m):
        object.__setattr__(self, "_m", m)

    def __getattr__(self, name):
        m = object.__getattribute__(self, "_m")
        mod = m.__name__
        full = f"{mod}.{name}"
        if name.startswith("_") or name in BAD_ATTRS or (mod.startswith("numpy") and name in _NUMPY_DENY):
            raise AttributeError(f"{full} is not available to a policy")
        if mod == "cv2" and name not in _CV2_OK:
            v = getattr(m, name, None)
            if isinstance(v, (int, float)):  # constants such as cv2.COLOR_BGR2HSV
                return v
            raise AttributeError(f"cv2.{name} is not available to a policy (image functions and constants only)")
        v = getattr(m, name)
        if type(v).__name__ == "module":
            if v.__name__ in SUBMODULES:
                return _Module(v)
            raise AttributeError(f"{full} is not available to a policy")
        return v

    def __setattr__(self, name, value):
        raise AttributeError("modules are read-only in a policy")

    def __delattr__(self, name):
        raise AttributeError("modules are read-only in a policy")

    def __dir__(self):
        return [n for n in dir(object.__getattribute__(self, "_m")) if not n.startswith("_")]

    def __repr__(self):
        return f"<module {object.__getattribute__(self, '_m').__name__}>"


class Ctx:
    """What step(ctx) sees. See the contract / play() docs."""
    __slots__ = ("frame", "t", "dt", "objs", "state", "args", "pending", "_logs")

    def __init__(self, state, args):
        self.frame, self.t, self.dt, self.objs, self.pending = None, 0.0, 0.0, [], 0
        self.state, self.args, self._logs = state, args, []

    def log(self, *msg) -> None:
        if len(self._logs) < LOG_PER_STEP:
            self._logs.append(" ".join(str(m) for m in msg)[:300])

    def grid(self, x, y, w, h, rows, cols):
        """Mean BGR per cell of the frame region x,y,w,h split into rows x cols: (rows, cols, 3) float32."""
        return _grid(self.frame, x, y, w, h, rows, cols)


def _grid(frame, x, y, w, h, rows, cols):
    import numpy as np
    import cv2
    x, y, w, h, rows, cols = (int(v) for v in (x, y, w, h, rows, cols))
    if rows <= 0 or cols <= 0 or w <= 0 or h <= 0:
        raise ValueError("grid needs positive w, h, rows, cols")
    fh, fw = frame.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(fw, x + w), min(fh, y + h)
    out = np.zeros((rows, cols, 3), np.float32)
    if x1 <= x0 or y1 <= y0:
        return out
    region = np.zeros((h, w, 3), np.uint8)
    region[y0 - y:y1 - y, x0 - x:x1 - x] = frame[y0:y1, x0:x1]
    if h % rows == 0 and w % cols == 0:
        return region.reshape(rows, h // rows, cols, w // cols, 3).mean(axis=(1, 3), dtype=np.float32)
    return cv2.resize(region.astype(np.float32), (cols, rows), interpolation=cv2.INTER_AREA)


def diff(a, b, tol: int = 24) -> dict:
    """Where two frames differ: {"bbox": (x, y, w, h) or None, "fraction": changed share of pixels}.
    A pixel changed when any channel moved by more than tol."""
    import numpy as np
    a, b = np.asarray(a), np.asarray(b)
    if a.shape != b.shape:
        raise ValueError(f"frames differ in shape: {a.shape} vs {b.shape}")
    d = np.abs(a.astype(np.int16) - b.astype(np.int16))
    m = (d.max(axis=2) if d.ndim == 3 else d) > tol
    if not m.any():
        return {"bbox": None, "fraction": 0.0}
    ys, xs = np.nonzero(m.any(axis=1))[0], np.nonzero(m.any(axis=0))[0]
    return {"bbox": (int(xs[0]), int(ys[0]), int(xs[-1] - xs[0] + 1), int(ys[-1] - ys[0] + 1)),
            "fraction": round(float(m.mean()), 6)}


class Api:
    """run()'s api object, in the child. Each call is served by the parent, which owns the display
    and sends input with play's guards; coordinates are window coordinates."""
    __slots__ = ("state", "args", "_call", "_mm", "_cap", "_memfd", "_shown")

    def __init__(self, call, memfd, cap, state, args):
        import mmap
        self._call, self._memfd, self._cap = call, memfd, cap
        self._mm = mmap.mmap(memfd, cap)
        self.state, self.args, self._shown = state, args, False

    def _read(self, rep):
        import mmap
        import numpy as np
        if rep["cap"] != self._cap:  # the parent grew the buffer
            self._mm, self._cap = mmap.mmap(self._memfd, rep["cap"]), rep["cap"]
        shape = tuple(rep["shape"])
        n = 1
        for v in shape:
            n *= v
        return np.frombuffer(self._mm, np.uint8, n).reshape(shape).copy()

    def frame(self):
        """The window now: numpy (h, w, 3) uint8 BGR."""
        return self._read(self._call("frame"))

    def grid(self, x, y, w, h, rows, cols, frame=None):
        """Mean BGR per cell of region x,y,w,h of frame (default: a fresh one): (rows, cols, 3)."""
        return _grid(self.frame() if frame is None else frame, x, y, w, h, rows, cols)

    def diff(self, a, b, tol=24):
        """{"bbox": (x, y, w, h) or None, "fraction": share of pixels changed} between two frames."""
        return diff(a, b, tol)

    def ocr(self, region=None, find=None):
        """[(x, y, text)] OCR'd lines (centres) in the window or region (x, y, w, h); find= filters."""
        return [tuple(t) for t in self._call("ocr", region=list(region) if region else None, find=find)]

    def keys(self, keys, gap_ms=60):
        """Press each space-separated key in turn, gap_ms apart (each held 60% of the gap, <= 50 ms)."""
        return self._call("keys", keys=str(keys), gap_ms=float(gap_ms))

    def tap(self, key, ms=60):
        return self._call("tap", key=str(key), ms=float(ms))

    def down(self, key):
        return self._call("down", key=str(key))

    def up(self, key):
        return self._call("up", key=str(key))

    def click(self, x, y):
        return self._call("click", x=float(x), y=float(y))

    def wait(self, ms):
        return self._call("wait", ms=float(ms))

    def wait_until(self, cond, text=None, timeout=5, quiet_ms=300, threshold=0.001, region=None):
        """Block until cond: "change" (pixels in region, default the window, change by > threshold
        of the area) | "stable" (no change for quiet_ms) | "title" / "text" (window title / OCR shows
        text=). Returns {"ok", "ms", ...}; ok False on timeout (no exception)."""
        return self._call("wait_until", cond=str(cond), text=text, timeout=float(timeout),
                          quiet_ms=float(quiet_ms), threshold=float(threshold),
                          region=list(region) if region else None)

    def title(self):
        """The window's title now."""
        return self._call("title")

    def track_look(self):
        """Objects track() learned for this window, on a fresh frame (.name .x .y .w .h .vx .vy)."""
        return [_Obj(d) for d in self._call("track_look")]

    def clip(self, seconds=2, frames=6, after=False):
        """Recent motion from deskpilot's background recording of the window: (frames, times), frames
        a (n, h, w, 3) uint8 BGR array of small frames, times their offsets in s (negative = ago).
        after=True: the NEXT seconds instead (blocks that long)."""
        rep = self._call("clip", seconds=float(seconds), frames=int(frames), after=bool(after))
        return self._read(rep), list(rep["times"])

    def ui(self, query=None):
        """The window's accessibility tree as ui() prints it (query=: matching elements only)."""
        return self._call("ui", query=query)

    def act(self, target, action="click", text=None, role=None, verify=True):
        """act() on one element: target = a ref ('e12'), a mark number from screenshot_marks(), or the
        element's text (its name, as act(text=)). text = what set_text/type enters. Returns act()'s
        result, with the AFTER summary unless verify=False."""
        return self._call("act", target=target if isinstance(target, (int, float)) else str(target),
                          action=str(action), text=text, role=role, verify=bool(verify))

    def screenshot_marks(self, show=False):
        """Number the window's clickable things, as screenshot(marks=True): returns the legend
        ('12 button "Login"' lines) for api.act(12). show=True attaches the marked image to the result."""
        return self._call("screenshot_marks", show=bool(show))

    def show(self, img, max_side=512, labels=None):
        """Attach ONE small image (a frame, a crop, or several frames (n, h, w, 3) shown side by side,
        e.g. api.clip()'s, with optional labels) to run()'s result; shrunk to max_side px."""
        import numpy as np
        import cv2
        if self._shown:
            raise RuntimeError("api.show() works once per run()")
        a = np.asarray(img)
        if a.ndim == 4 and a.shape[0] and a.shape[-1] == 3:
            parts = []
            for i, f in enumerate(a):
                f = np.ascontiguousarray(f, dtype=np.uint8).copy()
                if labels is not None and i < len(labels):
                    cv2.putText(f, str(labels[i])[:20], (3, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1,
                                cv2.LINE_AA)
                parts += [f, np.full((f.shape[0], 4, 3), 128, np.uint8)]
            a = np.hstack(parts[:-1])
        if a.ndim == 2:
            a = np.repeat(a[:, :, None], 3, axis=2)
        if a.ndim != 3 or a.shape[2] != 3 or not a.size:
            raise ValueError(f"show() takes an (h, w, 3) image, not {a.shape}")
        side = max(16, min(int(max_side), Script.SHOW_MAX))
        k = side / max(a.shape[:2])
        if k < 1:
            a = cv2.resize(a, (max(1, round(a.shape[1] * k)), max(1, round(a.shape[0] * k))),
                           interpolation=cv2.INTER_AREA)
        a = np.ascontiguousarray(a, dtype=np.uint8)
        np.frombuffer(self._mm, np.uint8, a.nbytes)[:] = a.reshape(-1)
        self._shown = True
        return self._call("show", shape=list(a.shape))


class _Obj:
    __slots__ = ("name", "x", "y", "w", "h", "vx", "vy", "score", "id")

    def __init__(self, d):
        for k in self.__slots__:
            setattr(self, k, d.get(k, 0))

    def __repr__(self):
        return f"{self.name}#{self.id} {self.x},{self.y}"


def _safe_builtins(mods: dict, log) -> dict:
    import builtins

    def _name_ok(name):
        if not isinstance(name, str) or name.startswith("_") or name in BAD_ATTRS:
            raise AttributeError(f"attribute {name!r} is not allowed in a policy")
        return name

    def s_getattr(obj, name, *default):
        _name_ok(name)
        return getattr(obj, name, *default)

    def s_hasattr(obj, name):
        try:
            _name_ok(name)
        except AttributeError:
            return False
        return hasattr(obj, name)

    def s_setattr(obj, name, value):
        setattr(obj, _name_ok(name), value)

    def s_delattr(obj, name):
        delattr(obj, _name_ok(name))

    def s_import(name, globals=None, locals=None, fromlist=(), level=0):
        if isinstance(fromlist, list) and name in sys.modules:
            # C code (numpy's own lookups via PyImport_Import, fromlist []) running under the policy's
            # builtins; import statements pass None or a tuple, and policy source can't name
            # __import__. Only modules already loaded: nothing new is imported.
            return sys.modules[name]
        if level or not _import_ok(name):
            raise ImportError(f"import {name} not allowed in a policy")
        if fromlist:
            return mods[name]
        return mods[name.split(".")[0]]

    def s_print(*a, sep=" ", end="\n", file=None, flush=False):
        log(sep.join(str(x) for x in a), end)

    b = {k: v for k, v in builtins.__dict__.items() if not k.startswith("_") or k == "__build_class__"}
    for k in ("open", "exec", "eval", "compile", "input", "breakpoint", "globals", "locals", "vars", "help",
              "exit", "quit", "copyright", "credits", "license", "memoryview"):
        b.pop(k, None)
    b.update(getattr=s_getattr, hasattr=s_hasattr, setattr=s_setattr, delattr=s_delattr, print=s_print,
             __import__=s_import)
    return b


def _jsonable(o):
    import numpy as np
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, (set, frozenset, tuple)):
        return list(o)
    raise TypeError(f"{type(o).__name__} can't be kept in ctx.state (JSON values, lists, dicts, numpy arrays)")


def _tb(e: BaseException) -> str:
    import traceback
    frames = [f for f in traceback.extract_tb(e.__traceback__) if f.filename in ("<policy>", "<script>")]
    lines = traceback.format_list(frames) + traceback.format_exception_only(type(e), e)
    return "Traceback (most recent call last):\n" + "".join(lines)


def _norm_actions(acts) -> list:
    if acts is None:
        return []
    if isinstance(acts, tuple) and acts and isinstance(acts[0], str):
        acts = [acts]  # a single action
    out = []
    for a in acts:
        if not isinstance(a, (tuple, list)) or not a or a[0] not in _ACTIONS:
            raise ValueError(f"bad action {a!r}: use ('tap'|'down'|'up', key), ('keys', 'a b c'[, gap_ms]), "
                             f"('click', x, y) or ('stop', reason)")
        k = a[0]
        if k == "click":
            if len(a) != 3:
                raise ValueError(f"bad action {a!r}: ('click', x, y)")
            out.append(["click", float(a[1]), float(a[2])])
            continue
        if len(a) < 2 or not isinstance(a[1], str) or not a[1].strip():
            raise ValueError(f"bad action {a!r}: needs a key string")
        if k == "keys":
            extra = a[2] if len(a) > 2 else 25
            gap = extra.get("gap_ms", 25) if isinstance(extra, dict) else extra
            out.append(["keys", a[1], float(gap)])
        elif k == "tap":
            out.append(["tap", a[1], float(a[2]) if len(a) > 2 else 50.0])
        else:
            out.append([k, str(a[1])])
    return out


def _child_main(argv: list[str]) -> None:
    import ctypes
    import mmap
    r, w, memfd, ppid, cpu_s = (int(v) for v in argv[:5])
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl(1, signal.SIGKILL, 0, 0, 0)  # PR_SET_PDEATHSIG: die with the parent
    if os.getppid() != ppid:
        os._exit(1)
    paths = json.loads(argv[5])  # the parent's, in its order: the same numpy and cv2
    sys.path[:] = paths + [p for p in sys.path if p and p not in paths]
    import collections.abc  # noqa: F401  everything a policy may import, before the lockdown
    import bisect, functools, heapq, itertools, math, random, statistics  # noqa: E401,F401
    import linecache
    import traceback  # noqa: F401
    import numpy as np
    import numpy.fft, numpy.linalg, numpy.random  # noqa: E401,F401
    import cv2
    cv2.setNumThreads(1)
    mods = {}
    for name in ALLOWED_IMPORTS + tuple(SUBMODULES):
        mods[name] = _Module(sys.modules[name])
    _send(w, {"ready": True})
    init = _recv(r)
    if not init or init.get("op") != "init":
        os._exit(0)
    state = init.get("state") or {}
    ctx = Ctx(state, init.get("args"))
    _lockdown(cpu_s)
    if init.get("mode") == "script":
        _child_script(init, r, w, memfd, mods, linecache)
    mm, cap = None, 0
    src = init["source"]
    linecache.cache["<policy>"] = (len(src), None, src.splitlines(True), "<policy>")
    g = {"__builtins__": _safe_builtins(mods, lambda m, end="": ctx.log(m)), "__name__": "policy"}
    try:
        check(src)
        exec(compile(src, "<policy>", "exec"), g)
        if callable(g.get("setup")):
            g["setup"](ctx)
        rep = {"ok": True}
    except BaseException as e:  # noqa: BLE001  any error of the policy's goes back to the parent
        rep = {"error": _tb(e), "msg": f"{type(e).__name__}: {e}"}
    rep["logs"], ctx._logs = ctx._logs, []
    _send(w, rep)
    step = g.get("step")
    while True:
        msg = _recv(r)
        if not msg or msg.get("op") == "end":
            if msg:
                try:
                    data = json.dumps(ctx.state, default=_jsonable)
                    out = {"state": json.loads(data)} if len(data) <= STATE_MAX else \
                        {"state_error": f"ctx.state is {len(data)} bytes of JSON, over {STATE_MAX}"}
                except (TypeError, ValueError) as e:
                    out = {"state_error": str(e)}
                _send(w, out)
            os._exit(0)
        if msg["cap"] != cap:  # the parent grew the frame buffer (old views stay mapped)
            mm, cap = mmap.mmap(memfd, msg["cap"]), msg["cap"]
        shape = tuple(msg["shape"])
        n = 1
        for v in shape:
            n *= v
        ctx.frame = np.frombuffer(mm, np.uint8, n).reshape(shape).copy()
        ctx.t, ctx.pending = msg["t"], msg["pending"]
        ctx.dt = msg["dt"]
        ctx.objs = [_Obj(d) for d in msg["objs"]]
        t0 = time.perf_counter()
        try:
            rep = {"actions": _norm_actions(step(ctx))}
        except BaseException as e:  # noqa: BLE001
            rep = {"error": _tb(e), "msg": f"{type(e).__name__}: {e}"}
        rep["ms"] = (time.perf_counter() - t0) * 1000
        rep["logs"], ctx._logs = ctx._logs, []
        try:
            _send(w, rep)
        except OSError:
            os._exit(0)


OUTPUT_MAX = 4096  # characters of a run() script's print() output returned


class _Out:
    def __init__(self):
        self.parts, self.n, self.dropped = [], 0, 0

    def write(self, text: str, end: str = "\n") -> None:
        text = f"{text}{end}"
        room = OUTPUT_MAX - self.n
        if room > 0:
            self.parts.append(text[:room])
        self.n += min(len(text), max(room, 0))
        self.dropped += max(0, len(text) - max(room, 0))

    def text(self) -> str:
        return "".join(self.parts) + (f"\n… output capped at {OUTPUT_MAX} chars ({self.dropped} more not shown)"
                                      if self.dropped else "")


def _child_script(init, r, w, memfd, mods, linecache) -> None:
    """run(): execute the script once; its last expression (if any) is the result. Exits."""
    out = _Out()

    def call(fn, **kw):
        _send(w, {"op": "call", "fn": fn, "kw": kw})
        rep = _recv(r)
        if rep is None:
            os._exit(0)
        if "error" in rep:
            raise RuntimeError(rep["error"])
        return rep.get("ok")
    src = init["source"]
    linecache.cache["<script>"] = (len(src), None, src.splitlines(True), "<script>")
    api = Api(call, memfd, init["cap"], init.get("state") or {}, init.get("args"))
    g = {"__builtins__": _safe_builtins(mods, out.write), "__name__": "script", "api": api}
    rep = {}
    try:
        tree = check(src, need_step=False)
        if tree.body and isinstance(tree.body[-1], ast.Expr):  # a trailing expression is the result
            tree.body[-1] = ast.copy_location(ast.Assign(targets=[ast.Name("__result__", ast.Store())],
                                                         value=tree.body[-1].value), tree.body[-1])
            ast.fix_missing_locations(tree)
        exec(compile(tree, "<script>", "exec"), g)
        res = g.get("__result__")
        if res is not None:
            try:
                rep["result"] = json.dumps(res, default=_jsonable)[:2000]
            except (TypeError, ValueError):
                rep["result"] = repr(res)[:2000]
    except BaseException as e:  # noqa: BLE001
        rep.update(error=_tb(e), msg=f"{type(e).__name__}: {e}"[:500])
    rep["output"] = out.text()
    try:
        data = json.dumps(api.state, default=_jsonable)
        if len(data) <= STATE_MAX:
            rep["state"] = json.loads(data)
        else:
            rep["state_error"] = f"api.state is {len(data)} bytes of JSON, over {STATE_MAX}"
    except (TypeError, ValueError) as e:
        rep["state_error"] = str(e)
    rep["done"] = True
    try:
        _send(w, rep)
    finally:
        os._exit(0)


if __name__ == "__main__" and sys.argv[1:2] == ["--child"]:
    if sys.path and sys.path[0] == os.path.dirname(os.path.abspath(__file__)):
        del sys.path[0]  # python 3.10 -I still puts the script's directory first
    _child_main(sys.argv[2:])
