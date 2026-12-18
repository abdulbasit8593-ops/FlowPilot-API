"""Project media and the prompt box's references.

GET  /api/media-gallery?projectId=  every media item of a project, read from Flow's
                                    own project contents (one request, no page scan)
GET  /api/gallery?projectId=        the project's grid rows as Flow shows them (scan tab)
POST /api/select-media              attach a media item to the prompt box (start/end frame or ingredient)
POST /api/view-settings             switch the project grid between batch and grid view
"""
from fastapi import APIRouter, Body

from app.api.helpers import fail, ok
from app.engine.batches import scan_batch_items
from app.engine.browser import refresh_active_page
from app.engine.media import select_media_by_name
from app.engine.projects import ensure_in_project
from app.engine.settings import apply_view_settings
from app.logger import LOG
from app.services.locks import engine_lock
from app.services.scanner import current_project_id, scan_scope
from app.ws import fire_status

router = APIRouter()


def _js_display(value):
    """A request value for the log line (missing values read as 'ignore')."""
    if value is True:
        return "true"
    return value if value else "ignore"


@router.get("/api/gallery")
async def gallery(projectId: str = ""):
    LOG.info("Client requested the project's grid rows.")
    try:
        pid = projectId or current_project_id()
        if not pid:
            return fail("Not inside a project. Pass projectId, or open a project first.", status=400)
        async with scan_scope(LOG):
            nav = await ensure_in_project(pid, LOG)
            if not nav.get("ok"):
                return fail(nav["error"], status=400)
            result = await scan_batch_items(LOG)
        if result["ok"]:
            return ok(batches=result["data"])
        return fail(result["error"])
    except Exception as e:
        LOG.error(f"Unhandled gallery exception: {e}")
        return fail(str(e))


@router.get("/api/media-gallery")
async def media_gallery(projectId: str = ""):
    """Every media item of a project as Flow knows it: generated images and
    videos, uploads, failed outputs - with ids, prompt, model, creation time,
    state and Flow's error for failed ones. Read from Flow's own project
    contents, so nothing is scrolled and nothing is missed."""
    from app.services.flow_errors import describe
    from app.services.flow_rpc import STORE
    from app.services.project_sync import project_contents
    pid = (projectId or current_project_id() or "").strip()
    if not pid:
        return fail("projectId is required (or open a project first).", status=400)
    try:
        c = await project_contents(pid)
        if not c["ok"]:
            return fail(c["error"], status=502)
        items = []
        for m in sorted(c["media"], key=lambda m: m.get("createdSec") or 0, reverse=True):
            kind = "video" if m.get("isVideo") else "image"
            signed = STORE.signed_url(m["mediaId"], kind="video" if m.get("isVideo") else None)   # never a video's poster
            err = describe(m["errorName"], kind) if m.get("errorName") else None
            items.append({
                "mediaId": m["mediaId"], "name": m["mediaId"], "title": m.get("title"), "type": kind,
                "source": "upload" if m.get("isUpload") else "upscale" if m.get("upscaleOf") else "generated",
                "upscaleOf": m.get("upscaleOf"),
                "state": m.get("state") or "complete", "prompt": m.get("prompt"),
                "modelKey": m.get("modelKey"), "createdAt": m.get("createdAt"),
                "workflowId": m.get("editId"), "referenceMediaIds": m.get("referenceMediaIds") or [],
                "error": err and {**err, "reasons": m.get("errorReasons") or []},
                "url": signed["url"] if signed else None,
                "thumbUrl": f"/api/media-image?name={m['mediaId']}&thumbnail=true&projectId={pid}",
            })
        return ok(projectId=pid, count=len(items), media=items)
    except Exception as e:
        LOG.error(f"Unhandled media-gallery exception: {e}")
        return fail(str(e))


@router.post("/api/select-media")
async def select_media(payload: dict = Body(default={})):
    name = payload.get("name")
    targetMode = payload.get("targetMode")
    src = payload.get("src")
    title = payload.get("label") or payload.get("title")
    LOG.info(f"Client triggered media selection: {name} on {targetMode}")
    try:
        async with engine_lock:
            await refresh_active_page(LOG)
            result = await select_media_by_name(name, targetMode, src, LOG, title=title)
        fire_status()
        if result["ok"]:
            return ok()
        return fail(result["error"])
    except Exception as e:
        LOG.error(f"Unhandled select-media exception: {e}")
        return fail(str(e))


@router.post("/api/view-settings")
async def view_settings(payload: dict = Body(default={})):
    viewMode = payload.get("viewMode")
    clearPrompt = payload.get("clearPrompt")
    LOG.info(
        f"Client requested UI view settings change: viewMode={_js_display(viewMode)}, clearPrompt={_js_display(clearPrompt)}"
    )
    # clearPrompt was a pre-Angular setting; Flow's current UI has no such
    # control. Asking for it alone is an error, not a silent no-op.
    if viewMode is None and clearPrompt is not None:
        return fail("clearPrompt is not supported on the current Flow UI; only viewMode "
                    "('batch'|'grid') is.", status=400)
    want = str(viewMode or "").strip().lower()
    if want not in ("batch", "grid"):
        return fail("viewMode must be 'batch' or 'grid'.", status=400)
    try:
        async with engine_lock:
            await refresh_active_page(LOG)
            result = await apply_view_settings({"viewMode": want}, LOG)
        fire_status()
        if result["ok"]:
            extras = {"ignored": ["clearPrompt"]} if clearPrompt is not None else {}
            return ok(mode=result.get("mode"), switched=result.get("switched", False), **extras)
        return fail(result["error"])
    except Exception as e:
        LOG.error(f"Unhandled view-settings exception: {e}")
        return fail(str(e))
