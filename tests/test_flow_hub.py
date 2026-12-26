"""Unit tests for FlowHub State Push replay, Event Push, throttling, and slow-client isolation."""
from __future__ import annotations

import asyncio
import json

import pytest

from server.flow_hub import FlowHub


class FakeWs:
    def __init__(self, *, delay: float = 0.0, fail: bool = False) -> None:
        self.messages: list[dict] = []
        self.closed = False
        self._delay = delay
        self._fail = fail

    async def send_str(self, data: str) -> None:
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._fail:
            raise ConnectionResetError("broken pipe")
        self.messages.append(json.loads(data))

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_state_replay_and_event_no_replay() -> None:
    hub = FlowHub(progressInterval=0.0)

    # Set state and send event before client connects
    hub.setState("tasks", json.dumps([{"id": "t1"}]))
    hub.setState("settings", {"maxTaskNum": 5})
    hub.sendEvent("notice", {"kind": "taskCompleted", "taskId": "t1"})

    late_ws = FakeWs()
    await hub.register(late_ws, replay=True)

    # Late subscriber gets cached states only, never past events
    keys = [(m["type"], m["key"]) for m in late_ws.messages]
    assert ("state", "tasks") in keys
    assert ("state", "settings") in keys
    assert all(m["type"] == "state" for m in late_ws.messages)
    assert hub.getState("tasks") == [{"id": "t1"}]

    # Live event reaches connected client
    hub.sendEvent("notice", {"kind": "diskSpace", "free": 10, "needed": 100})
    await asyncio.sleep(0.02)
    events = [m for m in late_ws.messages if m["type"] == "event"]
    assert len(events) == 1
    assert events[0]["key"] == "notice"
    assert events[0]["data"]["kind"] == "diskSpace"


@pytest.mark.asyncio
async def test_slow_client_is_evicted_without_blocking_healthy_client() -> None:
    hub = FlowHub(sendTimeout=0.05, progressInterval=0.0)
    healthy = FakeWs()
    slow = FakeWs(delay=0.3)

    await hub.register(healthy, replay=False)
    await hub.register(slow, replay=False)
    assert hub.clientCount == 2

    hub.setState("keepAlive", {"reason": "downloading"})
    await asyncio.sleep(0.1)

    assert len(healthy.messages) == 1
    assert healthy.messages[0]["data"] == {"reason": "downloading"}
    assert slow.closed is True
    assert hub.clientCount == 1


@pytest.mark.asyncio
async def test_task_progress_coalescing() -> None:
    hub = FlowHub(progressInterval=0.05)
    ws = FakeWs()
    await hub.register(ws, replay=False)

    for pct in (10, 20, 30, 40, 50):
        hub.setState("taskProgress", {"t1": {"progress": pct}})

    await asyncio.sleep(0.1)
    assert len(ws.messages) == 1
    assert ws.messages[0]["data"] == {"t1": {"progress": 50}}
