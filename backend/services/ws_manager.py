"""
WebSocket Connection Manager
Manages real-time bidirectional WebSocket connections for CrowdAlert telemetry fan-out.
Supports per-camera subscriptions, binary video frames, and anomaly alert broadcasting.
"""
import asyncio
import json
import time
from typing import Dict, Set, Optional
from fastapi import WebSocket


class ConnectionManager:
    """Enterprise WebSocket connection manager with per-camera subscriptions"""

    def __init__(self):
        # All active WebSocket connections
        self.active_connections: Set[WebSocket] = set()
        # Per-camera subscriptions: camera_id -> set of websockets
        self.camera_subscriptions: Dict[str, Set[WebSocket]] = {}
        # Last broadcast timestamps for rate limiting
        self._last_broadcast: float = 0
        self._min_interval: float = 0.033  # ~30 FPS max broadcast rate

    async def connect(self, websocket: WebSocket):
        """Accept and register a new WebSocket connection"""
        await websocket.accept()
        self.active_connections.add(websocket)

    def disconnect(self, websocket: WebSocket):
        """Remove a WebSocket connection and all its subscriptions"""
        self.active_connections.discard(websocket)
        for cam_id in list(self.camera_subscriptions.keys()):
            self.camera_subscriptions[cam_id].discard(websocket)
            if not self.camera_subscriptions[cam_id]:
                del self.camera_subscriptions[cam_id]

    def subscribe_camera(self, websocket: WebSocket, camera_id: str):
        """Subscribe a WebSocket to a specific camera's feed"""
        if camera_id not in self.camera_subscriptions:
            self.camera_subscriptions[camera_id] = set()
        self.camera_subscriptions[camera_id].add(websocket)

    def unsubscribe_camera(self, websocket: WebSocket, camera_id: str):
        """Unsubscribe a WebSocket from a camera feed"""
        if camera_id in self.camera_subscriptions:
            self.camera_subscriptions[camera_id].discard(websocket)

    async def broadcast_telemetry(self, payload: dict):
        """Broadcast telemetry JSON to ALL connected clients"""
        now = time.time()
        if now - self._last_broadcast < self._min_interval:
            return
        self._last_broadcast = now

        message = json.dumps(payload)
        disconnected = set()
        for ws in self.active_connections:
            try:
                await ws.send_text(message)
            except Exception:
                disconnected.add(ws)

        for ws in disconnected:
            self.disconnect(ws)

    async def broadcast_alert(self, alert: dict):
        """Broadcast anomaly/threshold alert to all connected clients"""
        payload = {
            "type": "alert",
            "data": alert,
            "timestamp": time.time()
        }
        message = json.dumps(payload)
        disconnected = set()
        for ws in self.active_connections:
            try:
                await ws.send_text(message)
            except Exception:
                disconnected.add(ws)

        for ws in disconnected:
            self.disconnect(ws)

    async def send_camera_frame(self, camera_id: str, frame_bytes: bytes):
        """Send binary JPEG frame to clients subscribed to a specific camera"""
        subscribers = self.camera_subscriptions.get(camera_id, set())
        if not subscribers:
            return

        disconnected = set()
        for ws in subscribers:
            try:
                await ws.send_bytes(frame_bytes)
            except Exception:
                disconnected.add(ws)

        for ws in disconnected:
            self.disconnect(ws)

    @property
    def connection_count(self) -> int:
        return len(self.active_connections)

    def get_stats(self) -> dict:
        """Get connection statistics for monitoring"""
        return {
            "total_connections": self.connection_count,
            "camera_subscriptions": {
                cam_id: len(subs) for cam_id, subs in self.camera_subscriptions.items()
            }
        }


# Singleton instance
manager = ConnectionManager()
