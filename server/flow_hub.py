"""In-memory FlowHub: WebSocket State Push (replay=1) & Event Push (no replay)."""
from __future__ import annotations

import asyncio, json
from typing import Any, Protocol


class WsClient(Protocol):
    @property
    def closed(self) -> bool: ...
    async def send_str(self, data: str) -> None: ...
    async def close(self) -> None: ...


def _decode(raw: Any) -> Any:
    if isinstance(raw, str):
        try: return json.loads(raw)
        except json.JSONDecodeError: return raw
    return raw


class FlowHub:
    def __init__(self, *, sendTimeout: float = 2.0, progressInterval: float = 0.2) -> None:
        self._stateCache: dict[str, Any] = {}
        self._stateFrames: dict[str, str] = {}
        self._clients: set[WsClient] = set()
        self._sendTimeout, self._progressInterval = sendTimeout, progressInterval
        self._pendingProgress: bool = False
        self._progressTimer: asyncio.TimerHandle | None = None
        self._bgTasks: set[asyncio.Task] = set()

    @property
    def clientCount(self) -> int: return len(self._clients)
    def snapshot(self) -> dict[str, Any]: return dict(self._stateCache)
    def getState(self, key: str) -> Any: return self._stateCache.get(key)

    def _frameFor(self, key: str) -> str | None:
        if key not in self._stateCache:
            return None
        frame = self._stateFrames.get(key)
        if frame is None:
            frame = json.dumps({"type": "state", "key": key, "data": self._stateCache[key]}, ensure_ascii=False)
            self._stateFrames[key] = frame
        return frame

    def setState(self, key: str, value: Any) -> None:
        data = _decode(value)
        self._stateCache[key] = data
        self._stateFrames.pop(key, None)
        if not self._clients:
            return
        if key == "taskProgress" and self._progressInterval > 0:
            self._pendingProgress = True
            if self._progressTimer is None:
                try: self._progressTimer = asyncio.get_running_loop().call_later(self._progressInterval, self._flushProgress)
                except RuntimeError: self._pendingProgress = False
            return
        if (frame := self._frameFor(key)) is not None:
            self._broadcast(frame)

    def sendEvent(self, key: str, value: Any) -> None:
        if not self._clients:
            return
        self._broadcast(json.dumps({"type": "event", "key": key, "data": _decode(value)}, ensure_ascii=False))

    async def register(self, ws: WsClient, replay: bool = True) -> None:
        self._clients.add(ws)
        if replay: await self.replayTo(ws)

    def unregister(self, ws: WsClient) -> None: self._clients.discard(ws)

    async def replayTo(self, ws: WsClient, keys: list[str] | None = None) -> None:
        for key in (keys if keys is not None else list(self._stateCache)):
            if (frame := self._frameFor(key)) is not None and not await self._sendOne(ws, frame):
                return

    async def closeAll(self) -> None:
        if self._progressTimer: self._progressTimer.cancel(); self._progressTimer = None
        self._pendingProgress = False
        for task in list(self._bgTasks): task.cancel()
        self._bgTasks.clear()
        clients, self._clients = list(self._clients), set()
        for ws in clients:
            if not ws.closed:
                try: await ws.close()
                except Exception: pass

    def _flushProgress(self) -> None:
        self._progressTimer = None
        if not self._pendingProgress:
            return
        self._pendingProgress = False
        if not self._clients:
            return
        if (frame := self._frameFor("taskProgress")) is not None:
            self._broadcast(frame)

    def _broadcast(self, frame: str) -> None:
        if not self._clients: return
        try: task = asyncio.get_running_loop().create_task(self._broadcastAsync(frame))
        except RuntimeError: return
        self._bgTasks.add(task); task.add_done_callback(self._bgTasks.discard)

    async def _broadcastAsync(self, frame: str) -> None:
        if self._clients: await asyncio.gather(*(self._sendOne(ws, frame) for ws in list(self._clients)), return_exceptions=True)

    async def _sendOne(self, ws: WsClient, frame: str) -> bool:
        if ws.closed: self._clients.discard(ws); return False
        try:
            await asyncio.wait_for(ws.send_str(frame), timeout=self._sendTimeout)
            return True
        except Exception:
            self._clients.discard(ws)
            try:
                if not ws.closed: await ws.close()
            except Exception: pass
            return False
