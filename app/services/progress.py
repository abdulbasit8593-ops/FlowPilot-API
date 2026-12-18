"""Structured progress for long jobs - the dashboard's data-flow timeline.

WS frame: {"type": "progress", "data": {jobId, kind, projectId, phase, message,
           source, counts, seq, elapsedMs, done, ok, startedAt, ts, context}}

  kind     "scan" | "refresh" | "archive" | "gallery-sync" | "restore"
  phase    short machine word: batch-view, records, sweep, identity, registry,
           manifest, restore, download, thumbnails, verify, boundary, done, failed
  message  one human line ("step 37 · 132 rows · 348 tiles")
  source   where that step's data came from: "scan tab" | "Flow data feed" |
           "registry" | "disk" | "Flow"
  counts   cumulative numbers for the job (rows, tiles, saved, failed, ...)

A Progress is created by the ROUTE or JOB that owns the work (start_progress)
and handed down to the engine functions, which call .step(). Engine functions
take `progress=None` and fall back to NOOP, so callers that do not narrate are
unchanged. Frames are fire-and-forget like every other frame in this app.
"""
from __future__ import annotations

import asyncio
import time
import uuid

from app.logger import iso_now_z
from app.ws import manager


class Progress:
    def __init__(self, kind: str, project_id: str | None, context: dict | None = None) -> None:
        self.jobId = f"{kind}-{uuid.uuid4().hex[:8]}"
        self.kind = kind
        self.projectId = project_id
        self.context = context or {}
        self.startedAt = iso_now_z()
        self._t0 = time.monotonic()
        self.seq = 0
        self.phase = "start"
        self.message = "started"
        self.source: str | None = None
        self.counts: dict = {}
        self.done = False
        self.ok: bool | None = None

    def payload(self) -> dict:
        return {
            "jobId": self.jobId, "kind": self.kind, "projectId": self.projectId,
            "phase": self.phase, "message": self.message, "source": self.source,
            "counts": dict(self.counts), "seq": self.seq,
            "elapsedMs": int((time.monotonic() - self._t0) * 1000),
            "done": self.done, "ok": self.ok,
            "startedAt": self.startedAt, "ts": iso_now_z(), "context": dict(self.context),
        }

    def _emit(self) -> None:
        try:
            asyncio.get_running_loop().create_task(
                manager.send_all({"type": "progress", "data": self.payload()}))
        except RuntimeError:
            pass   # no running loop (unit tests, early startup)

    def step(self, phase: str, message: str, source: str | None = None, **counts) -> "Progress":
        self.seq += 1
        self.phase = phase
        self.message = message
        self.source = source
        if counts:
            self.counts.update(counts)
        self._emit()
        return self

    def finish(self, ok: bool = True, message: str | None = None) -> "Progress":
        self.seq += 1
        self.done = True
        self.ok = ok
        self.phase = "done" if ok else "failed"
        if message:
            self.message = message
        self._emit()
        return self


class _Noop:
    """Stands in when a caller does not narrate."""

    def step(self, *args, **kwargs):
        return self

    def finish(self, *args, **kwargs):
        return self


NOOP = _Noop()


def start_progress(kind: str, project_id: str | None, **context) -> Progress:
    p = Progress(kind, project_id, context)
    p._emit()
    return p
