"""Background tool calls: the MCP tasks extension (io.modelcontextprotocol/tasks, SEP-2663).

Claude Code (v2.1.304+, protocol revision 2026-07-28) marks each tools/call it can run as a background
task with `_meta["io.modelcontextprotocol/clientCapabilities"].extensions["io.modelcontextprotocol/tasks"]`.
For such a call the tool starts as usual; if it ends within its grace time the plain result goes back
(a short act() is unchanged: no extra model turn); otherwise the call is answered with a task handle,
the tool keeps running in its worker thread (it keeps _CALL_LOCK and the keyboard lock until it ends),
and the client polls tasks/get until the result is there: Claude keeps working meanwhile and gets a
notification with the result. Claude Code uses tasks/get, tasks/update and tasks/cancel only (not
tasks/result, tasks/list or notifications/tasks), and not the 2025-11-25 `execution.taskSupport`.
tasks/cancel (TaskStop) stops the tool through keylock.cancel(): its next keylock.check() raises.
"""
from __future__ import annotations

import asyncio
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from mcp.server.extension import Extension, MethodBinding
from mcp.shared.exceptions import MCPError
from mcp_types import INTERNAL_ERROR, INVALID_PARAMS, RequestParams
from mcp_types.version import MODERN_PROTOCOL_VERSIONS

from . import keylock

ID = "io.modelcontextprotocol/tasks"
# Measured (2026-12-21, 9 recent sessions, wall s per call): act p90 1.6 max 1.8, input p50 0.5 p90 3.3,
# wait p90 6.8, sequence p50 1.1 p90 5.1; a call answered with a task costs the model an extra turn (3 chained
# 1.5 s waits: 4 turns and ~1.8x input tokens at grace 0, 1 turn at 5 s), so only calls past GRACE_S go
# to the background, and play()/record(), which run for their whole duration by design, go at once.
GRACE_S = 5.0
LONG = {"play", "record"}
POLL_MS = 1000    # Claude Code polls tasks/get this often (it clamps to 250..30000 ms)
KEEP_S = 3600     # a finished task's result is kept this long


def grace(tool: str) -> float:
    """Seconds a call may run before it is answered with a task (DESKPILOT_TASK_GRACE_S overrides)."""
    env = os.environ.get("DESKPILOT_TASK_GRACE_S")
    if env:
        return max(0.0, float(env))
    return 0.0 if tool in LONG else GRACE_S


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _wire(result: Any) -> dict:
    return result.model_dump(by_alias=True, mode="json", exclude_none=True) if hasattr(result, "model_dump") \
        else dict(result or {})


class TaskIdParams(RequestParams):
    task_id: str


class UpdateParams(RequestParams):
    task_id: str
    input_responses: dict[str, Any] | None = None


class _Task:
    def __init__(self, tool: str, job: asyncio.Future, call: keylock.Call):
        self.id = f"deskpilot-{tool}-{uuid.uuid4().hex[:12]}"
        self.tool, self.job, self.call = tool, job, call
        self.created = self.updated = time.time()
        self.status, self.result, self.error = "working", None, None
        job.add_done_callback(self._done)

    def _done(self, job: asyncio.Future) -> None:
        if self.status == "cancelled":
            return  # cancelled: the late outcome is dropped
        if job.cancelled():
            self.status, self.error = "failed", {"code": INTERNAL_ERROR, "message": f"{self.tool}() was interrupted"}
        elif isinstance(job.exception(), MCPError):
            e = job.exception().error
            self.status, self.error = "failed", {"code": e.code, "message": e.message}
        elif job.exception() is not None:
            e = job.exception()
            self.status, self.error = "failed", {"code": INTERNAL_ERROR, "message": f"{type(e).__name__}: {e}"}
        else:
            self.status, self.result = "completed", _wire(job.result())
        self.updated = time.time()

    def state(self) -> dict:
        d = {"taskId": self.id, "status": self.status, "createdAt": _iso(self.created),
             "lastUpdatedAt": _iso(self.updated), "pollIntervalMs": POLL_MS,
             # kept KEEP_S after it ends; while it runs the end is unknown
             "ttlMs": None if self.status == "working" else int((self.updated - self.created + KEEP_S) * 1000)}
        if self.status == "working":
            d["statusMessage"] = f"{self.tool}() running for {time.time() - self.created:.0f} s"
        elif self.status == "completed":
            d["result"] = self.result
        elif self.status == "failed":
            d["error"] = self.error
        else:
            d["statusMessage"] = "cancelled: the call stopped" if self.job.done() else "cancelled: stopping the call"
        return d


class Tasks(Extension):
    identifier = ID

    def __init__(self) -> None:
        self.tasks: dict[str, _Task] = {}
        self._lock = threading.Lock()

    def methods(self):
        return [MethodBinding("tasks/get", TaskIdParams, self._get),
                MethodBinding("tasks/update", UpdateParams, self._update),
                MethodBinding("tasks/cancel", TaskIdParams, self._cancel)]

    @staticmethod
    def offered(ctx) -> bool:
        """This request declared the tasks extension (only 2026-07-28 requests carry it)."""
        if getattr(ctx, "protocol_version", None) not in MODERN_PROTOCOL_VERSIONS:
            return False
        caps = ctx.session.client_capabilities
        return bool(caps is not None and caps.extensions and ID in caps.extensions)

    async def intercept_tool_call(self, params, ctx, call_next):
        if not self.offered(ctx):
            return await call_next(ctx)
        call = keylock.Call()  # tasks/cancel stops the tool through it (keylock.check in its loops)

        async def run():
            keylock.bind(call)  # this task's context, copied into the tool's worker thread
            return await call_next(ctx)
        job = asyncio.ensure_future(run())  # runs on after the task answer goes out
        g = grace(params.name)
        if g > 0:
            try:
                await asyncio.wait({job}, timeout=g)
            except asyncio.CancelledError:  # the client gave up on the call: its thread still ends on its own
                job.add_done_callback(lambda j: j.cancelled() or j.exception())
                raise
        if job.done():
            return job.result()
        t = _Task(params.name, job, call)
        with self._lock:
            self._prune()
            self.tasks[t.id] = t
        return {"resultType": "task", **t.state()}

    def _prune(self) -> None:
        now = time.time()
        for k in [k for k, t in self.tasks.items() if t.status != "working" and now - t.updated > KEEP_S]:
            del self.tasks[k]

    def _find(self, task_id: str) -> _Task:
        t = self.tasks.get(task_id)
        if t is None:
            raise MCPError(code=INVALID_PARAMS, message=f"unknown task {task_id!r}")
        return t

    async def _get(self, ctx, params: TaskIdParams) -> dict:
        return {"resultType": "complete", **self._find(params.task_id).state()}

    async def _update(self, ctx, params: UpdateParams) -> dict:
        self._find(params.task_id)  # deskpilot tasks never ask for input: nothing to apply
        return {}

    async def _cancel(self, ctx, params: TaskIdParams) -> dict:
        t = self._find(params.task_id)
        if t.status == "working":
            t.status, t.updated = "cancelled", time.time()
            await asyncio.to_thread(keylock.cancel, t.call)  # xinput enable may take a moment
        return {}
