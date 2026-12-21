"""Background calls: the MCP tasks extension (bgtasks.py), on the wire and around the call lock."""
import asyncio
import json
import os
import subprocess
import sys
import textwrap
import threading
import time
from types import SimpleNamespace

import pytest
from mcp.shared.exceptions import MCPError
from mcp_types import CallToolResult, TextContent

from deskpilot import bgtasks, server

ID = bgtasks.ID


def ctx(tasks=True, version="2026-07-28"):
    caps = SimpleNamespace(extensions={ID: {}} if tasks else None)
    return SimpleNamespace(protocol_version=version, session=SimpleNamespace(client_capabilities=caps))


def params(name):
    return SimpleNamespace(name=name)


def text_result(s):
    return CallToolResult(content=[TextContent(type="text", text=s)])


def slow(seconds, out="done", exc=None):
    async def call_next(_ctx):
        await asyncio.sleep(seconds)
        if exc:
            raise exc
        return text_result(out)
    return call_next


async def poll(ext, task_id, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        st = await ext._get(None, bgtasks.TaskIdParams(task_id=task_id))
        if st["status"] != "working":
            return st
        await asyncio.sleep(0.02)
    raise AssertionError("task never ended")


def test_grace_per_tool(monkeypatch):
    monkeypatch.delenv("DESKPILOT_TASK_GRACE_S", raising=False)
    assert bgtasks.grace("play") == 0 and bgtasks.grace("record") == 0
    assert bgtasks.grace("act") == bgtasks.GRACE_S == bgtasks.grace("sequence")
    monkeypatch.setenv("DESKPILOT_TASK_GRACE_S", "0.5")
    assert bgtasks.grace("act") == 0.5 and bgtasks.grace("play") == 0.5


def test_no_extension_or_legacy_wire_runs_plain(monkeypatch):
    monkeypatch.setenv("DESKPILOT_TASK_GRACE_S", "0")
    ext = bgtasks.Tasks()
    for c in (ctx(tasks=False), ctx(version="2025-11-25")):
        r = asyncio.run(ext.intercept_tool_call(params("play"), c, slow(0.05)))
        assert isinstance(r, CallToolResult) and r.content[0].text == "done"
    assert not ext.tasks


def test_short_call_inside_grace_is_plain(monkeypatch):
    monkeypatch.setenv("DESKPILOT_TASK_GRACE_S", "2")
    ext = bgtasks.Tasks()
    t = time.monotonic()
    r = asyncio.run(ext.intercept_tool_call(params("act"), ctx(), slow(0.05)))
    assert isinstance(r, CallToolResult) and r.content[0].text == "done"
    assert time.monotonic() - t < 1 and not ext.tasks  # no wait for the grace, no task


def test_long_call_becomes_task_then_completes(monkeypatch):
    monkeypatch.setenv("DESKPILOT_TASK_GRACE_S", "0.1")
    ext = bgtasks.Tasks()

    async def go():
        t = time.monotonic()
        h = await ext.intercept_tool_call(params("wait"), ctx(), slow(0.5, "found it"))
        answered = time.monotonic() - t
        st = await poll(ext, h["taskId"])
        return h, answered, st
    h, answered, st = asyncio.run(go())
    assert h["resultType"] == "task" and h["status"] == "working" and 0.1 <= answered < 0.4
    assert h["taskId"].startswith("deskpilot-wait-") and h["ttlMs"] is None and h["pollIntervalMs"] == 1000
    assert {"createdAt", "lastUpdatedAt", "statusMessage"} <= set(h)
    assert st["resultType"] == "complete" and st["status"] == "completed"
    assert st["result"]["content"] == [{"type": "text", "text": "found it"}]
    assert st["ttlMs"] >= bgtasks.KEEP_S * 1000


def test_failed_and_cancelled_tasks(monkeypatch):
    monkeypatch.setenv("DESKPILOT_TASK_GRACE_S", "0")
    ext = bgtasks.Tasks()

    async def go():
        h1 = await ext.intercept_tool_call(params("run"), ctx(), slow(0.1, exc=MCPError(code=-32602, message="bad")))
        h2 = await ext.intercept_tool_call(params("run"), ctx(), slow(0.1, exc=ValueError("boom")))
        h3 = await ext.intercept_tool_call(params("play"), ctx(), slow(0.2, "late"))
        assert await ext._cancel(None, bgtasks.TaskIdParams(task_id=h3["taskId"])) == {}
        return [await poll(ext, h["taskId"]) for h in (h1, h2)], h3
    (f1, f2), h3 = asyncio.run(go())
    assert f1["status"] == "failed" and f1["error"] == {"code": -32602, "message": "bad"}
    assert f2["status"] == "failed" and f2["error"]["message"] == "ValueError: boom"
    c = ext.tasks[h3["taskId"]].state()
    assert c["status"] == "cancelled" and "result" not in c  # the late result is dropped


def test_unknown_task_id_is_invalid_params():
    ext = bgtasks.Tasks()
    with pytest.raises(MCPError) as e:
        asyncio.run(ext._get(None, bgtasks.TaskIdParams(task_id="nope")))
    assert e.value.code == -32602


def test_server_advertises_tasks_extension():
    assert ID in server.mcp._lowlevel_server.extensions
    assert {"tasks/get", "tasks/update", "tasks/cancel"} <= set(server.mcp._lowlevel_server._request_handlers)


def test_background_input_call_keeps_call_lock_and_keylock_until_it_ends(monkeypatch):
    """A locked tool answered with a task still holds _CALL_LOCK and the keyboard lock until it ends."""
    monkeypatch.setenv("DESKPILOT_TASK_GRACE_S", "0.1")
    held = []

    class Held:
        def __init__(self, active=True):
            pass

        def __enter__(self):
            held.append(("on", time.monotonic()))

        def __exit__(self, *a):
            held.append(("off", time.monotonic()))
    monkeypatch.setattr(server.keylock, "held", Held)
    ext = bgtasks.Tasks()

    def tool_body():
        with server._control():
            time.sleep(0.6)
        return text_result("typed")

    def lock_free():
        box = []

        def probe():  # an RLock: released by the thread that took it
            box.append(server._CALL_LOCK.acquire(timeout=0.05))
            if box[0]:
                server._CALL_LOCK.release()
        t = threading.Thread(target=probe)
        t.start()
        t.join()
        return box[0]

    async def go():
        async def call_next(_ctx):
            return await asyncio.to_thread(tool_body)
        h = await ext.intercept_tool_call(params("input"), ctx(), call_next)
        answered = time.monotonic()
        during = lock_free()
        st = await poll(ext, h["taskId"])
        return h, answered, during, st, lock_free()
    h, answered, during, st, after = asyncio.run(go())
    assert h["resultType"] == "task" and st["status"] == "completed"
    assert during is False and after is True
    assert [k for k, _ in held] == ["on", "off"] and held[1][1] > answered + 0.3


def test_tasks_cancel_stops_the_running_tool_and_frees_the_lock(monkeypatch):
    """TaskStop -> tasks/cancel: the tool stops at its next keylock check, _CALL_LOCK is free at once
    after, the next call runs normally (keylock off here: DESKPILOT_NO_KEYLOCK=1)."""
    monkeypatch.setenv("DESKPILOT_TASK_GRACE_S", "0.1")
    ext = bgtasks.Tasks()
    steps = []

    def tool_body():
        with server._control():
            for i in range(100):  # a 10 s sequence of steps, each one checked
                steps.append(i)
                server.keylock.sleep(0.1)
        return text_result("finished")

    async def call_next(_ctx):
        return await asyncio.to_thread(tool_body)

    async def go():
        h = await ext.intercept_tool_call(params("sequence"), ctx(), call_next)
        assert await ext._cancel(None, bgtasks.TaskIdParams(task_id=h["taskId"])) == {}
        t = ext.tasks[h["taskId"]]
        t0 = time.monotonic()
        while not t.job.done() and time.monotonic() - t0 < 2:
            await asyncio.sleep(0.01)
        stopped_in = time.monotonic() - t0
        return t, stopped_in, isinstance(t.job.exception(), server.keylock.StoppedByUser)
    t, stopped_in, stopped = asyncio.run(go())
    assert stopped and stopped_in < 0.3 and len(steps) < 5
    st = t.state()
    assert st["status"] == "cancelled" and st["statusMessage"] == "cancelled: the call stopped"
    assert server._CALL_LOCK.acquire(timeout=0.1)
    server._CALL_LOCK.release()
    r = asyncio.run(ext.intercept_tool_call(params("act"), ctx(), slow(0.01, "next call ok")))
    assert r.content[0].text == "next call ok"


SLOW_SERVER = textwrap.dedent("""
    import time
    from mcp.server.mcpserver import MCPServer
    from deskpilot import bgtasks, keylock
    mcp = MCPServer("t", extensions=[bgtasks.Tasks()])

    @mcp.tool()
    def nap(seconds: float) -> str:
        keylock.sleep(seconds)  # checked: tasks/cancel stops it
        return f"slept {seconds}"
    mcp.run()
""")


def test_wire_2026_07_28_task_round_trip():
    """Claude Code's wire shapes (code.claude.com/docs/en/mcp, 'MCP tasks for server authors') over stdio."""
    env = {**os.environ, "DESKPILOT_TASK_GRACE_S": "0.3"}
    p = subprocess.Popen([sys.executable, "-c", SLOW_SERVER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, env=env)
    n = [0]

    def req(method, prm, tasks=True):
        n[0] += 1
        caps = {"extensions": {ID: {}}} if tasks else {}
        meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "0"},
                "io.modelcontextprotocol/clientCapabilities": caps}
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n[0], "method": method,
                                  "params": {**prm, "_meta": meta}}) + "\n")
        p.stdin.flush()
        while True:
            m = json.loads(p.stdout.readline())
            if m.get("id") == n[0]:
                return m
    try:
        d = req("server/discover", {})
        assert ID in d["result"]["capabilities"]["extensions"]
        quick = req("tools/call", {"name": "nap", "arguments": {"seconds": 0}})["result"]
        assert quick["resultType"] == "complete" and quick["content"][0]["text"] == "slept 0.0"
        plain = req("tools/call", {"name": "nap", "arguments": {"seconds": 0.5}}, tasks=False)["result"]
        assert plain["resultType"] == "complete"
        h = req("tools/call", {"name": "nap", "arguments": {"seconds": 0.8}})["result"]
        assert h["resultType"] == "task" and h["status"] == "working" and "content" not in h
        while True:
            g = req("tasks/get", {"taskId": h["taskId"]})["result"]
            if g["status"] != "working":
                break
            time.sleep(0.05)
        assert g["resultType"] == "complete" and g["status"] == "completed"
        assert g["result"]["content"][0]["text"] == "slept 0.8"
        assert req("tasks/cancel", {"taskId": h["taskId"]})["result"]["resultType"] == "complete"
        long = req("tools/call", {"name": "nap", "arguments": {"seconds": 30}})["result"]
        t0 = time.monotonic()
        assert req("tasks/cancel", {"taskId": long["taskId"]})["result"]["resultType"] == "complete"
        while req("tasks/get", {"taskId": long["taskId"]})["result"]["statusMessage"] != "cancelled: the call stopped":
            assert time.monotonic() - t0 < 2  # stopped through the real worker thread, not after 30 s
            time.sleep(0.05)
        assert req("tasks/get", {"taskId": "nope"})["error"]["code"] == -32602
    finally:
        p.stdin.close()
        p.wait(10)
