"""Single-process WebSocket fanout.

Production deployments with multiple API workers should replace this manager
with Redis pub/sub while keeping the same publish() interface.
"""

import asyncio
from collections import defaultdict

from fastapi import WebSocket, WebSocketDisconnect


class NotificationConnections:
    def __init__(self) -> None:
        self._connections: dict[int, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, user_id: int, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections[user_id].add(websocket)

    async def disconnect(self, user_id: int, websocket: WebSocket) -> None:
        async with self._lock:
            connections = self._connections.get(user_id)
            if not connections:
                return
            connections.discard(websocket)
            if not connections:
                self._connections.pop(user_id, None)

    async def publish(self, user_id: int, payload: dict) -> None:
        async with self._lock:
            connections = tuple(self._connections.get(user_id, ()))
        stale: list[WebSocket] = []
        for websocket in connections:
            try:
                await websocket.send_json(payload)
            except (RuntimeError, WebSocketDisconnect):
                stale.append(websocket)
        for websocket in stale:
            await self.disconnect(user_id, websocket)


connections = NotificationConnections()
