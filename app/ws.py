"""WebSocket manager: the connection registry, the log history ring buffer and
the periodic status broadcast.

Frames: {"type": "log"|"history"|"status"|"generation"|"upload"|"warmup"|
"account"|"job"|"pipeline"|"archive"|"progress"|"thumbnails"|"projects"|
"activity"|"activity-start", "data": ...}. See static/docs.html#websocket.
"""
import asyncio
import json
from collections import deque

from fastapi import WebSocket, WebSocketDisconnect

from app.logger import iso_now_z


class WsManager:
    def __init__(self) -> None:
        self.sockets: set[WebSocket] = set()
        self.log_history: deque[dict] = deque(maxlen=300)
        # Cached snapshot of the browser part of the status payload, reused
        # when the engine lock is held so 4 s polls never queue behind a
        # long-running operation.
        self.last_browser_status: dict = {
            "browserRunning": False,
            "activeUrl": None,
            "flowState": None,
        }
        self.frame_history: deque[dict] = deque(maxlen=1000)  # every pushed frame except status/log (the Activity graph history)

    async def handle(self, ws: WebSocket) -> None:
        from app.logger import LOG

        await ws.accept()
        self.sockets.add(ws)
        LOG.info("WebSocket connected - Live logs stream established.")
        try:
            await ws.send_text(json.dumps({"type": "history", "data": list(self.log_history)}))
            from app.services.activity import activity_log
            await ws.send_text(json.dumps({"type": "activity-history", "data": activity_log.history()}))
            await self.broadcast_status(socket=ws)
            while True:
                await ws.receive_text()  # clients never send; loop ends on disconnect
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            self.sockets.discard(ws)

    async def send_all(self, payload: dict) -> None:
        if payload.get("type") not in ("status", "log"):
            self.frame_history.append({"ts": iso_now_z(), "type": payload.get("type"), "data": payload.get("data")})
        text = json.dumps(payload)
        for ws in list(self.sockets):
            try:
                await ws.send_text(text)
            except Exception:
                self.sockets.discard(ws)

    def frame_history_list(self, limit: int = 200, ftype: str | None = None) -> list[dict]:
        """The most recent pushed frames (oldest first), optionally one type."""
        frames = list(self.frame_history)
        if ftype:
            frames = [f for f in frames if f["type"] == ftype]
        return frames[-limit:] if limit and limit > 0 else frames

    async def browser_status_data(self) -> dict:
        """Fresh flow-state scan when the engine is idle, cached snapshot otherwise."""
        from app.engine.flow_state import get_flow_state
        from app.logger import SILENT
        from app.services.locks import engine_lock

        if engine_lock.locked():
            return dict(self.last_browser_status)
        from app.engine.account import public as account_public, read_header
        async with engine_lock:
            current = await get_flow_state(SILENT)
            if current.get("ok"):
                try:
                    await read_header()   # who is signed in (header only - free)
                except Exception:
                    pass
        running = bool(current.get("ok"))
        state = current["state"] if running else None
        if state:
            self.remember_settings(state)
            self.fill_settings(state)
        data = {
            "browserRunning": running,
            "activeUrl": state["url"] if running else None,
            "flowState": state,
            "account": account_public() if running else None,
        }
        self.last_browser_status = dict(data)
        return data

    # Flow's collapsed settings summary names the model and sub-mode only for
    # images ("Nano Banana 2 crop_9_16 x2"); in video mode it reads
    # "Video · 720p · 8s crop_9_16 x2". A full read (the settings panel opened
    # by /api/scan-flow-settings or set-settings) knows both, so we remember
    # them per mode and fill them into later passive reads of the same mode.
    _remembered: dict = {}

    def remember_settings(self, state: dict) -> None:
        mode = state.get("mode")
        if not mode:
            return
        slot = self._remembered.setdefault(mode, {})
        for k in ("subMode", "activeModel"):
            if state.get(k):
                slot[k] = state[k]

    def fill_settings(self, state: dict) -> None:
        slot = self._remembered.get(state.get("mode") or "")
        if not slot:
            return
        for k in ("subMode", "activeModel"):
            if not state.get(k) and slot.get(k):
                state[k] = slot[k]
                state.setdefault("remembered", []).append(k)

    async def broadcast_status(self, socket: WebSocket | None = None) -> None:
        from app.engine.location import classify_location
        from app.services.job_queue import job_queue

        data = await self.browser_status_data()
        data["queueSize"] = job_queue.pending_count()
        data["activeJob"] = (
            {"id": job_queue.active_job.id, "progress": job_queue.active_job.progress}
            if job_queue.active_job
            else None
        )
        # Live "where are we on Flow" signal for the dashboard.
        data["location"] = classify_location(data.get("activeUrl"))
        payload = {"type": "status", "data": data}
        if socket is not None:
            try:
                await socket.send_text(json.dumps(payload))
            except Exception:
                self.sockets.discard(socket)
        else:
            await self.send_all(payload)

    async def status_loop(self) -> None:
        """Periodic browser state polling to keep dashboards synchronized (every 4 seconds)."""
        while True:
            await asyncio.sleep(4)
            if self.sockets:
                try:
                    await self.broadcast_status()
                except Exception:
                    pass


manager = WsManager()


def fire_status() -> None:
    """Fire-and-forget status broadcast."""
    try:
        asyncio.get_running_loop().create_task(manager.broadcast_status())
    except RuntimeError:
        pass
