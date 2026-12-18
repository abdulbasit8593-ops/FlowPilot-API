"""Activity log — the data behind the live "Terminal" tab.

Every HTTP request to /api/* is captured by a middleware (see app/main.py) and
turned into ONE structured activity event: what was asked, what came back, how
long it took, and — importantly for a beginner reading along — whether the answer
came from our LOCAL disk cache or was fetched fresh from GOOGLE FLOW.

This is deliberately separate from the plain `log` stream (app/logger.py): logs
are free-text breadcrumbs from deep in the engine; activity events are one clean
request→result record per API call, easy to render as a table.
"""
from __future__ import annotations

import asyncio
from collections import deque

from app.logger import iso_now_z

# path -> {title, what, source}. `source` is the DEFAULT data origin for the
# endpoint ("local" = served from our disk cache, "flow" = a live Google Flow
# hit, "none" = neither / pure computation). A route can override per-request by
# setting an "X-Source" response header (e.g. /api/media-image is local-first).
ENDPOINT_INFO: dict[str, dict] = {
    "/api/launch": {"title": "Launch browser", "what": "Start the automated Chrome and open Google Flow.", "source": "flow"},
    "/api/close": {"title": "Close browser", "what": "Shut the automated Chrome down.", "source": "none"},
    "/api/status": {"title": "Status", "what": "Current browser + queue snapshot.", "source": "none"},
    "/api/flow-location": {"title": "Where am I", "what": "Which Flow page the browser is on (home / project / other).", "source": "flow"},
    "/api/open-project": {"title": "Open project", "what": "Navigate the browser into a Flow project.", "source": "flow"},
    # projects
    "/api/project-list": {"title": "Project list (cached)", "what": "The saved project list read straight from disk — no browser, instant.", "source": "local"},
    "/api/project-thumbnail": {"title": "Project thumbnail", "what": "A project's thumbnail image from the local library.", "source": "local"},
    "/api/sync-projects": {"title": "Sync projects", "what": "Read the signed-in account's project list from Google Flow (new, changed, deleted) and update the local list.", "source": "flow"},
    "/api/project-check": {"title": "Check project", "what": "Ask Flow for the project's media and read the new rows if Flow has newer media than our copy.", "source": "flow"},
    "/api/projects": {"title": "List projects (full sweep)", "what": "Scroll the whole Flow home and return every project.", "source": "flow"},
    "/api/create-project": {"title": "Create project", "what": "Make a new empty Flow project.", "source": "flow"},
    "/api/rename-project": {"title": "Rename project", "what": "Rename a Flow project.", "source": "flow"},
    "/api/delete-project": {"title": "Delete project", "what": "Permanently delete a Flow project.", "source": "flow"},
    "/api/download-project-thumbnails": {"title": "Download thumbnails", "what": "Save each project's thumbnail to the local library.", "source": "flow"},
    # scanning
    "/api/project-scan": {"title": "Scan project", "what": "Sweep the open project and list every generation with a stable id.", "source": "flow"},
    "/api/project-refresh": {"title": "Refresh project", "what": "Scan ONLY the new generations at the top of the project.", "source": "flow"},
    "/api/ensure-batch-view": {"title": "Ensure batch view", "what": "Force Flow into batch view (the scanner needs it).", "source": "flow"},
    # gallery
    "/api/gallery": {"title": "Scan batches", "what": "Read the active project's batch rows.", "source": "flow"},
    "/api/media-gallery": {"title": "Project media (Flow)", "what": "Every media item of a project, read from Flow's own project contents.", "source": "flow"},
    "/api/gallery-sync": {"title": "Gallery sync", "what": "Download + hash the whole project gallery so we can mirror it and de-dupe uploads.", "source": "flow"},
    "/api/project-gallery": {"title": "Project gallery (cached)", "what": "The unified gallery replica read from the saved manifest — no browser.", "source": "local"},
    # media bytes
    "/api/media-image": {"title": "Image bytes", "what": "An image/thumbnail — served from disk if we have it, else fetched from Flow.", "source": "local"},
    "/api/clip": {"title": "Clip bytes", "what": "A video clip — served from disk if downloaded, else fetched from Flow.", "source": "local"},
    "/api/download-image": {"title": "Download image", "what": "Fetch an image's bytes from Flow and save them.", "source": "flow"},
    "/api/download-clip": {"title": "Download clip", "what": "Fetch a clip's bytes from Flow and save them.", "source": "flow"},
    # uploads / references
    "/api/upload-media": {"title": "Upload image", "what": "Upload an image into the project (with live tracking).", "source": "flow"},
    "/api/select-media": {"title": "Attach media", "what": "Attach a media item as a reference / ingredient.", "source": "flow"},
    "/api/clear-references": {"title": "Clear references", "what": "Remove all attached references.", "source": "flow"},
    # settings / generation
    "/api/set-settings": {"title": "Set settings", "what": "Enter mode / model / ratio / duration / quantity into Flow.", "source": "flow"},
    "/api/validate-settings": {"title": "Validate settings", "what": "Pure check of a settings request — names the exact bad field. No browser.", "source": "none"},
    "/api/inject-prompt": {"title": "Inject prompt", "what": "Type the prompt into Flow's editor.", "source": "flow"},
    "/api/submit-generation": {"title": "Submit generation", "what": "Press Generate as Flow is set up now; Flow's answer gives the output ids.", "source": "flow"},
    "/api/generate": {"title": "Queue full job", "what": "Queue a settings→prompt→submit job.", "source": "flow"},
    # integration
    "/api/generate-and-return": {"title": "Generate & return", "what": "One call: validate → refs → settings → submit → track → download → deliver.", "source": "flow"},
    "/api/generation-job": {"title": "Job status", "what": "Poll a generate-and-return job; done when status = complete.", "source": "local"},
    # archive
    "/api/download-project": {"title": "Archive project", "what": "Background download of every clip + thumbnail + manifest.", "source": "flow"},
    "/api/archive-status": {"title": "Archive status", "what": "Progress of a running archive/gallery-sync.", "source": "local"},
    "/api/activity": {"title": "Activity history", "what": "Recent activity events (what this terminal shows).", "source": "local"},
    "/api/inspect/generation": {"title": "Inspect generation", "what": "Every record the system holds for one generation: manifest row, registry record, Flow records, last scan row, files on disk.", "source": "local"},
    "/api/inspect/project": {"title": "Inspect project", "what": "Registry record, local status, manifest summary, last scan, data-feed stats and files for one project.", "source": "local"},
    # sub-project 1 + 2 endpoints
    "/api/project-local-status": {"title": "Local status", "what": "What this PC holds for a project: manifest, files on disk, missing files. No browser.", "source": "local"},
    "/api/restore-missing": {"title": "Restore missing", "what": "Re-download the files the manifest flags missing on disk.", "source": "flow"},
    "/api/archive-manifest": {"title": "Manifest", "what": "A project's manifest.json from disk.", "source": "local"},
    "/api/archives": {"title": "Archived projects", "what": "Every project with a manifest on disk.", "source": "local"},
    "/api/open-path": {"title": "Open in Explorer", "what": "Open a folder or reveal a file inside the data directory.", "source": "none"},
    "/api/paths": {"title": "Data paths", "what": "Where this API reads and writes.", "source": "none"},
    "/api/account": {"title": "Account", "what": "The Google account signed in to Flow (cached).", "source": "local"},
    "/api/account/refresh": {"title": "Refresh credits", "what": "Ask Flow for the credit balance (and, with panel:true, read the account panel).", "source": "flow"},
    "/api/accounts": {"title": "Accounts", "what": "Every Google account seen in Flow and its project count.", "source": "local"},
    "/api/warmup": {"title": "Warm-up state", "what": "Progress of the start-up check of account, projects and archives.", "source": "local"},
    "/api/warmup/run": {"title": "Run warm-up", "what": "Check the account, its project list and the archived projects against Flow again.", "source": "flow"},
    "/api/flow-traffic": {"title": "Flow traffic", "what": "Flow's own generation requests and answers, as seen by the browser.", "source": "local"},
    "/api/flow-errors": {"title": "Flow errors", "what": "Errors Google Flow reported, with its code, name and message.", "source": "local"},
    "/api/reset-local-data": {"title": "Reset local data", "what": "Delete every archive, manifest, registry record, thumbnail, clip, download and upload under dataDir (fresh start).", "source": "none"},
    "/api/thumbnails-status": {"title": "Thumbnails status", "what": "Progress of the thumbnail job.", "source": "local"},
    "/api/inject-ids": {"title": "Stamp ids", "what": "Stamp GEN ids onto the Flow page.", "source": "flow"},
    "/api/project-registry": {"title": "Project registry", "what": "Every project the API has seen.", "source": "local"},
    "/api/generation-registry": {"title": "Generation registry", "what": "Stored generations for a project.", "source": "local"},
    "/api/ws-history": {"title": "WebSocket history", "what": "The last frames the server pushed (all types except status/log).", "source": "local"},
    "/api/media-items": {"title": "Media tiles", "what": "Scroll-sweep the open project's media grid.", "source": "flow"},
    "/api/references": {"title": "References", "what": "Reference images attached to the prompt box.", "source": "flow"},
    "/api/screenshot": {"title": "Screenshot", "what": "PNG of the generation tab.", "source": "flow"},
    "/api/scan-flow-settings": {"title": "Scan settings", "what": "Read Flow's current mode/model/ratio/duration/quantity.", "source": "flow"},
    "/api/scan-ui-structure": {"title": "Scan UI", "what": "Dump the Flow page structure.", "source": "flow"},
    "/api/view-settings": {"title": "View settings", "what": "Switch the project grid between batch and grid view.", "source": "flow"},
    "/api/generations": {"title": "Generations", "what": "Tracked generation sessions.", "source": "local"},
    "/api/generation-status": {"title": "Generation status", "what": "One tracked generation.", "source": "local"},
    "/api/generation-slots": {"title": "Generation slots", "what": "How many generations run on Flow now, and how many more may start.", "source": "local"},
    "/api/submit-generation-tracked": {"title": "Submit (tracked)", "what": "Submit a generation and track it to the end.", "source": "flow"},
    "/api/upload-status": {"title": "Upload status", "what": "One upload session.", "source": "local"},
    "/api/download-liked-video": {"title": "Download liked video", "what": "Download one clip by media id.", "source": "flow"},
    "/api/download-all-liked-videos": {"title": "Download liked videos", "what": "Sweep the project on the scan tab and download every liked clip.", "source": "flow"},
    "/api/remove-reference": {"title": "Remove reference", "what": "Detach one reference image.", "source": "flow"},
    "/api/upload-media-local": {"title": "Upload local file", "what": "Upload a file already on this PC.", "source": "flow"},
    "/api/debug-eval": {"title": "Debug eval", "what": "Dev-only: evaluate JS on a tab.", "source": "flow"},
    "/api/debug-dom": {"title": "Debug DOM", "what": "Dev-only: outerHTML of matching nodes.", "source": "flow"},
    "/api/debug-capture": {"title": "Debug capture", "what": "Dev-only: record Flow's RPC traffic.", "source": "flow"},
    "/api/debug-media-probe": {"title": "Debug media probe", "what": "Dev-only: how Flow delivers one media item.", "source": "flow"},
}

SOURCE_NOTE = {
    "local": "Answered from the local disk library — no Google Flow call was needed.",
    "flow": "Fetched live from Google Flow through the logged-in browser.",
    "mixed": "Part local, part fresh from Google Flow.",
    "none": "No data source — pure validation / computation.",
}


def describe(path: str) -> dict:
    info = ENDPOINT_INFO.get(path)
    if info:
        return info
    # Unknown path → a readable fallback from the last segment.
    tail = path.rstrip("/").split("/")[-1].replace("-", " ").strip() or path
    return {"title": tail.title(), "what": "", "source": None}


def sanitize(obj, _depth: int = 0):
    """Shrink a request/response object for display: truncate long strings,
    redact base64 blobs, cap list/dict sizes. Keeps the terminal readable and
    never dumps a megabyte of image data."""
    if _depth > 4:
        return "…"
    if isinstance(obj, str):
        if len(obj) > 180:
            return obj[:160] + f"… (+{len(obj) - 160} chars)"
        return obj
    if isinstance(obj, dict):
        out = {}
        for k, v in list(obj.items())[:40]:
            if k in ("fileData", "data", "bytes") and isinstance(v, str) and len(v) > 64:
                out[k] = f"<{len(v)} chars of data, hidden>"
            else:
                out[k] = sanitize(v, _depth + 1)
        return out
    if isinstance(obj, (list, tuple)):
        head = [sanitize(v, _depth + 1) for v in obj[:20]]
        if len(obj) > 20:
            head.append(f"… (+{len(obj) - 20} more)")
        return head
    return obj


def summarize_response(path: str, ok: bool, data: dict) -> str:
    """A one-line, human-readable result from a JSON response body."""
    if not isinstance(data, dict):
        return "OK" if ok else "Error"
    if not ok:
        return str(data.get("error") or "Error")[:200]
    # Pick the most meaningful field(s) per response shape. A handful of
    # shapes now carry `jobId` alongside something more specific (scan,
    # refresh, restore, ws-history) - those must win over the generic
    # "Accepted job ..." text below, so they are checked first.
    if "generations" in data and isinstance(data["generations"], list):
        return f"{len(data['generations'])} generation(s)"
    if "newGenerations" in data and isinstance(data["newGenerations"], list):
        return f"{data.get('newCount', len(data['newGenerations']))} new generation(s)"
    if "attempted" in data and "restored" in data:
        return f"{data['restored']} restored, {data['failed']} failed of {data['attempted']}"
    if "frames" in data and isinstance(data["frames"], list):
        return f"{len(data['frames'])} frame(s)"
    # Only a genuinely QUEUED/background job (one that also reports a
    # `status`) gets the generic "Accepted job ..." text - /api/generate and
    # /api/generate-and-return, plus /api/download-project-thumbnails (whose
    # `status` is the thumbnail job's own public() dict - interpolated as-is,
    # which is ugly but harmless; nothing else currently matches this shape).
    if "jobId" in data and "status" in data:
        return f"Accepted job {data['jobId']} ({data.get('status', 'queued')})"
    if "job" in data and isinstance(data["job"], dict):
        j = data["job"]
        return f"Job {j.get('status')} — {j.get('phase') or ''}".strip(" —")
    if data.get("valid") is False or (isinstance(data.get("errors"), dict) and data.get("errors")):
        bad = ", ".join((data.get("errors") or {}).keys())
        return f"Invalid settings: {bad}"
    if "valid" in data:
        return "Settings valid"
    if "projects" in data and isinstance(data["projects"], list):
        extra = ""
        if "addedCount" in data:
            extra = f" (+{data['addedCount']} new)"
        return f"{len(data['projects'])} project(s){extra}"
    if "gallery" in data and isinstance(data["gallery"], list):
        return f"{data.get('count', len(data['gallery']))} gallery item(s)"
    if "uid" in data and isinstance(data.get("files"), list):
        on_disk = sum(1 for f in data["files"] if (f.get("media") or {}).get("exists"))
        return f"{data['uid']} · {len(data['files'])} clip(s), {on_disk} media file(s) on disk"
    if "localStatus" in data and "manifest" in data:
        st = data.get("localStatus") or {}
        return ("archived · %s local · %s missing" % (st.get("mediaOnDisk", 0), st.get("missingCount", 0))
                if st.get("archived") else "not archived")
    if "archived" in data and "localStatus" not in data:
        return (f"archived · {data.get('mediaOnDisk', 0)} local · {data.get('missingCount', 0)} missing"
                if data.get("archived") else "not archived")
    if "started" in data:
        return "Background job started"
    if "message" in data:
        return str(data["message"])[:200]
    if "watch" in data:
        return "Watcher updated"
    return "OK"


class ActivityLog:
    def __init__(self, maxlen: int = 400) -> None:
        self.events: deque[dict] = deque(maxlen=maxlen)
        self.running: dict[str, dict] = {}   # id -> start event (in-flight requests)
        self._seq = 0

    def _next_id(self) -> str:
        self._seq += 1
        return f"act_{self._seq}"

    def start(self, event: dict) -> str:
        """Announce an in-flight request — powers the live Jobs panel. Returns
        the id that the eventual `record()` must reuse so clients can pair
        start/end frames."""
        from app.ws import manager

        act_id = self._next_id()
        event = {**event, "id": act_id, "ts": iso_now_z(), "running": True}
        self.running[act_id] = event
        try:
            asyncio.get_running_loop().create_task(
                manager.send_all({"type": "activity-start", "data": event})
            )
        except RuntimeError:
            pass
        return act_id

    def record(self, event: dict, act_id: str | None = None) -> dict:
        from app.ws import manager

        event.setdefault("ts", iso_now_z())
        event["id"] = act_id or self._next_id()
        if act_id:
            self.running.pop(act_id, None)
        self.events.append(event)
        try:
            asyncio.get_running_loop().create_task(
                manager.send_all({"type": "activity", "data": event})
            )
        except RuntimeError:
            pass
        return event

    def history(self) -> list[dict]:
        return list(self.events)

    def running_public(self) -> list[dict]:
        return list(self.running.values())


activity_log = ActivityLog()
