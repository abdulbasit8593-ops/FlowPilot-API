"""Uploads, references, grid tiles and media bytes.

GET  /api/prompt-state            -> Flow's prompt box: text, @ mentions, frames / ingredients
POST /api/clear-prompt            -> Flow's "Clear prompt": empty text, no references
POST /api/apply-references        -> attach exactly these frames / ingredients
GET  /api/uploads                 -> all upload tracking sessions, newest first
GET  /api/upload-status?uploadId= -> one session
GET  /api/media-items             -> live scan of every visible grid tile
POST /api/download-image          -> save an image to disk by mediaName/tileId
GET  /api/media-image?name=       -> raw image bytes proxied through the
                                     logged-in browser (dashboard thumbnails)
"""
import asyncio
from collections import OrderedDict

from pathlib import Path

from fastapi import APIRouter, Body, Request
from fastapi.responses import FileResponse, Response

from app.api.helpers import fail, ok
from app.config import CFG
from app.engine.browser import refresh_active_page
from app.engine.media import clear_references, get_references, remove_reference
from app.engine.location import classify_location
from app.engine.media_tracker import (
    download_clip,
    download_image,
    local_media_file,
    local_thumb_file,
    looks_like_video,
    scan_media_tiles,
    sniff_image_mime,
    sweep_media_tiles,
)
from app.services.project_archive import archive_manager
from app.engine.state import STATE
from app.logger import LOG, SILENT
from app.services.locks import engine_lock
from app.services.registry import registry
from app.services.upload_tracker import upload_tracker
from app.ws import fire_status

router = APIRouter()


@router.get("/api/references")
async def references_route():
    """Reference/ingredient images attached to the prompt box right now."""
    try:
        async with engine_lock:
            await refresh_active_page(SILENT)
            result = await get_references(LOG)
        if result.get("ok"):
            return ok(references=result["data"])
        return fail(result.get("error", "scan failed"))
    except Exception as e:
        LOG.error(f"Unhandled references exception: {e}")
        return fail(str(e))


@router.get("/api/prompt-state")
async def prompt_state_route():
    """What Flow's prompt box holds right now: the text, the @ mention chips
    (with Flow's valid / invalid marking), the start / end frames (frames mode)
    or the ingredients (image / ingredients mode, with Flow's disabled flag)."""
    from app.engine.mentions import prompt_state
    try:
        async with engine_lock:
            page = await refresh_active_page(SILENT)
            if not page:
                return fail("Browser not active - launch it first (POST /api/launch).", status=400)
            st = await prompt_state(page)
        if not st.get("ok"):
            return fail(st.get("error") or "could not read the prompt box", status=409)
        st.pop("ok", None)
        return ok(**st)
    except Exception as e:
        LOG.error(f"Unhandled prompt-state exception: {e}")
        return fail(str(e))


@router.post("/api/apply-references")
async def apply_references_route(payload: dict = Body(default={})):
    """Bring the references attached to Flow's prompt box to exactly this
    state, through Flow's own pickers. Body: {references: [{mediaId, role:
    start | end | ingredient}] or {start, end, ingredients: [...]}}. Only the
    roles given are touched; the prompt text is left alone."""
    from app.engine.media import apply_references
    from app.services.submit import wanted_references
    wanted = wanted_references(payload.get("references"))
    if not wanted:
        return fail("references is required: [{mediaId, role}] or {start, end, ingredients}", status=400)
    try:
        async with engine_lock:
            page = await refresh_active_page(LOG)
            if not page:
                return fail("Browser not active - launch it first (POST /api/launch).", status=400)
            result = await apply_references(wanted, LOG)
        fire_status()
        if result.get("ok"):
            st = dict(result.get("state") or {})
            st.pop("ok", None)
            return ok(changed=result.get("changed") or [], promptState=st)
        return fail(result.get("error", "could not attach the references"), status=422)
    except Exception as e:
        LOG.error(f"Unhandled apply-references exception: {e}")
        return fail(str(e))


@router.post("/api/clear-prompt")
async def clear_prompt_route():
    """Flow's own "Clear prompt": empties the prompt text and takes off every
    frame / ingredient (a clean prompt box)."""
    from app.engine.mentions import clear_prompt_box
    try:
        async with engine_lock:
            page = await refresh_active_page(LOG)
            if not page:
                return fail("Browser not active - launch it first (POST /api/launch).", status=400)
            result = await clear_prompt_box(page, LOG)
        fire_status()
        if result.get("ok"):
            return ok(via=result.get("via"))
        return fail(result.get("error", "clear failed"), status=409)
    except Exception as e:
        LOG.error(f"Unhandled clear-prompt exception: {e}")
        return fail(str(e))


@router.post("/api/clear-references")
async def clear_references_route():
    """Detach every reference image. References PERSIST after a generation, so
    call this before attaching the ones for the next generation."""
    LOG.info("Client requested prompt-box reference clear.")
    try:
        async with engine_lock:
            await refresh_active_page(LOG)
            result = await clear_references(LOG)
        fire_status()
        if result.get("ok"):
            return ok(removed=result.get("removed", 0))
        return fail(result.get("error", "clear failed"))
    except Exception as e:
        LOG.error(f"Unhandled clear-references exception: {e}")
        return fail(str(e))


@router.post("/api/remove-reference")
async def remove_reference_route(payload: dict = Body(default={})):
    """Detach one reference image by mediaName or index."""
    media_name = payload.get("mediaName")
    index = payload.get("index", 0)
    LOG.info(f"Client requested reference removal (mediaName={media_name}, index={index})")
    try:
        async with engine_lock:
            await refresh_active_page(LOG)
            result = await remove_reference(LOG, index=int(index or 0), media_name=media_name)
        fire_status()
        if result.get("ok"):
            return ok()
        return fail(result.get("error", "remove failed"))
    except Exception as e:
        LOG.error(f"Unhandled remove-reference exception: {e}")
        return fail(str(e))


async def _ensure_clip_local(name: str, project_id: str) -> dict:
    """The on-disk path for a clip, fetching it through the media-source ladder
    on first access. Prefers the archived file, then the registry record."""
    archived = local_media_file(project_id, name)
    if archived:
        return {"ok": True, "path": str(archived), "fresh": False}
    rec = registry.clip_download(project_id, name)
    if rec and Path(rec["path"]).is_file() and Path(rec["path"]).stat().st_size > 0:
        return {"ok": True, "path": rec["path"], "fresh": False}
    result = await download_clip(name, LOG, project_id, hover_fallback=True)
    if not result.get("ok"):
        return {"ok": False, "error": result.get("error", "download failed")}
    # The manifest must say LOCAL now, or the dashboard keeps calling this clip
    # a Flow-only item after it has been played once.
    try:
        await asyncio.to_thread(archive_manager.rebuild_manifest, project_id)
    except Exception as err:
        LOG.warn(f"Manifest rebuild after clip download failed for {project_id[:8]}: {err}")
    fire_status()
    return {"ok": True, "path": result["path"], "fresh": True, "source": result.get("source")}


@router.get("/api/clip")
async def clip_route(name: str = "", projectId: str = ""):
    """Play a generation's video/image from the PC. Fetches it on first access
    through the media-source ladder (signed URL → hover → Flow's Download menu),
    rebuilds the manifest, then serves the local file with HTTP range support."""
    if not name or not projectId:
        return fail("name and projectId query parameters are required", status=400)
    local = await _ensure_clip_local(name, projectId)
    if not local.get("ok"):
        return fail(local.get("error", "clip unavailable"), status=502)
    path = Path(local["path"])
    media_type = "video/mp4" if path.suffix.lower() == ".mp4" else None
    return FileResponse(
        str(path), media_type=media_type, filename=path.name,
        headers={"X-Source": "flow" if local.get("fresh") else "local",
                 "X-Media-Source": local.get("source") or "disk"},
    )


@router.post("/api/download-clip")
async def download_clip_route(payload: dict = Body(default={})):
    """Explicitly copy a clip to the PC and mark it downloaded."""
    name = payload.get("mediaName")
    project_id = payload.get("projectId")
    if not name or not project_id:
        return fail("mediaName and projectId are required", status=400)
    LOG.info(f"Client requested clip download {name} (project {project_id[:8]}).")
    try:
        result = await download_clip(name, LOG, project_id, hover_fallback=True)
        fire_status()
        if result.get("ok"):
            try:
                await asyncio.to_thread(archive_manager.rebuild_manifest, project_id)
            except Exception as err:
                LOG.warn(f"Manifest rebuild after clip download failed for {project_id[:8]}: {err}")
            return ok(path=result["path"], mediaName=name, bytes=result["bytes"], source=result.get("source"),
                      attempt=result.get("attempt"), clipUrl=f"/api/clip?name={name}&projectId={project_id}")
        return fail(result.get("error", "download failed"))
    except Exception as e:
        LOG.error(f"Unhandled download-clip exception: {e}")
        return fail(str(e))


@router.get("/api/flow-location")
async def flow_location_route():
    """Where the automation is on the Flow UI right now (home vs a project)."""
    page = STATE.active_page
    url = page.url if page else None
    scan = STATE.scan_page
    scan_url = None
    try:
        scan_url = scan.url if (scan is not None and not scan.is_closed()) else None
    except Exception:
        scan_url = None
    from app.engine.health import page_health
    gen_health = await page_health(page) if page else {"state": "closed"}
    scan_health = await page_health(scan) if scan_url else None
    return ok(
        location=classify_location(url),
        health=gen_health,
        scanTab=(
            {"open": True, "location": classify_location(scan_url), "health": scan_health}
            if scan_url else {"open": False}
        ),
    )


@router.get("/api/screenshot")
async def screenshot_route(fullPage: bool = False):
    """PNG of the current page — for eyeballing what the automation is seeing."""
    try:
        async with engine_lock:
            page = await refresh_active_page(SILENT)
            if not page:
                return fail("Browser not active.")
            data = await page.screenshot(full_page=bool(fullPage))
        return Response(content=data, media_type="image/png")
    except Exception as e:
        return fail(str(e))


@router.get("/api/paths")
async def paths_route():
    """Where the service reads and writes files (shown in the dashboard).
    `openable` says which of them /api/open-path will accept - only paths
    inside dataDir - so the dashboard never offers an "open" button that is
    guaranteed to 400 (chromeProfile lives outside it)."""
    from app.api.local_fs import inside_data_dir

    paths = {
        "dataDir": str(CFG.dataDir),
        "uploads": str(CFG.uploads_dir),
        "downloads": str(CFG.downloads_dir),
        "screenshots": str(CFG.screenshots_dir),
        "debugScreenshots": str(CFG.debug_screenshots_path),
        "chromeProfile": str(CFG.chromeProfilePath),
    }
    return ok(paths=paths, openable={k: inside_data_dir(v) for k, v in paths.items()})

_image_cache: "OrderedDict[str, bytes]" = OrderedDict()
_IMAGE_CACHE_MAX = 60


@router.get("/api/uploads")
async def uploads_route():
    return ok(uploads=upload_tracker.all_public())


@router.get("/api/upload-status")
async def upload_status_route(uploadId: str = ""):
    if not uploadId:
        return fail("uploadId query parameter is required", status=400)
    session = upload_tracker.get(uploadId)
    if session is None:
        return fail(f"Upload with ID '{uploadId}' not found.", status=404)
    return ok(upload=upload_tracker.public(session))


@router.get("/api/media-items")
async def media_items_route(full: bool = True):
    """Media tiles in the open project. full=True (default) scroll-sweeps the
    whole grid so off-screen tiles are included; full=false is a quick viewport
    read."""
    LOG.info(f"Client requested project media tiles scan (full={full}).")
    try:
        async with engine_lock:
            await refresh_active_page(LOG)
            from app.engine.settings import ensure_batch_view
            bv = await ensure_batch_view(LOG)
            if not bv.get("ok"):
                return fail(bv.get("error"))
            if full:
                # A client asking for the WHOLE grid gets a budget sized for
                # big projects; the tracker's poll-time sweeps keep the short one.
                result = await sweep_media_tiles(LOG, max_steps=600, deadline_s=240.0)
                if result.get("ok") and not result.get("complete"):
                    LOG.warn("Media sweep stopped before the bottom; some tiles may be missing.")
            else:
                result = await scan_media_tiles(LOG)
        if result.get("ok"):
            complete = bool(result.get("complete", True)) if full else False
            note = None
            if full and not complete:
                note = "The sweep stopped before the end of the grid: this list is PARTIAL."
            return ok(items=result.get("items", []), complete=complete,
                      steps=result.get("steps"), note=note)
        if result.get("gridMissing"):
            # Empty/new project, or not on a project page — no media, not an error.
            return ok(items=[], note="No media grid on screen (empty project or not in a project).")
        return fail(result.get("error", "scan failed"))
    except Exception as e:
        LOG.error(f"Unhandled media-items exception: {e}")
        return fail(str(e))


@router.post("/api/download-image")
async def download_image_route(payload: dict = Body(default={})):
    media_name = payload.get("mediaName")
    tile_id = payload.get("tileId")
    filename = payload.get("filename")
    download_dir = payload.get("downloadDir")
    LOG.info(f"Client requested image download (mediaName={media_name}, tileId={tile_id})")
    if not media_name and not tile_id:
        return fail("mediaName or tileId is required in request body", status=400)

    try:
        # No engine_lock here: download_image only takes it internally, and
        # only around the tileId->mediaName grid read - the actual bytes come
        # from the media-source ladder, which locks the scan tab itself.
        result = await download_image(
            media_name=media_name,
            tile_id=tile_id,
            log=LOG,
            download_dir=download_dir,
            custom_filename=filename,
        )
        fire_status()
        if result.get("ok"):
            return ok(path=result["path"], filename=result["filename"], mediaName=result["mediaName"])
        return fail(result.get("error", "download failed"))
    except Exception as e:
        LOG.error(f"Unhandled download-image exception: {e}")
        return fail(str(e))


@router.get("/api/media-image")
async def media_image_route(name: str = "", thumbnail: bool = False, projectId: str = "", size: str = ""):
    if not name:
        return fail("name query parameter is required", status=400)

    # Prefer the archived thumbnail on disk (instant, never rate-limited).
    if thumbnail and projectId and not size:
        local = local_thumb_file(projectId, name)
        if local:
            return FileResponse(str(local), headers={"X-Source": "local"})

    source = "local"  # in-memory cache hit counts as local (no Flow call)
    cache_key = f"{name}|thumb|{size}" if thumbnail else name
    cached = _image_cache.get(cache_key)
    if cached is not None:
        _image_cache.move_to_end(cache_key)  # LRU: keep hot thumbnails resident
    else:
        source = "flow"  # a cache miss means we go to Google Flow for the bytes
        from app.engine.media_source import fetch_media
        # Request-time thumbnails must stay cheap: URLs the data feed already
        # knows only, never the scan tab.
        fetched = await fetch_media(projectId or None, name, SILENT, thumbnail=thumbnail, allow_browser=False,
                                    thumb_size=(size or None))
        if not fetched.get("ok"):
            msg = fetched.get("error", "fetch failed")
            known_gap = "no thumbnail token known" in msg or "no fresh signed URL" in msg
            return fail(msg, status=404 if known_gap else 502)
        cached = fetched["data"]
        _image_cache[cache_key] = cached
        while len(_image_cache) > _IMAGE_CACHE_MAX:
            _image_cache.popitem(last=False)

    # A video's name brings the clip itself (Flow's media record), not its poster: say so, or a caller takes
    # the mp4 for a PNG (2026-10-28)
    if looks_like_video(cached):
        mime = "video/webm" if cached[:4] == b"\x1aE\xdf\xa3" else "video/mp4"
    else:
        mime = sniff_image_mime(cached)
    return Response(content=cached, media_type=mime, headers={"X-Source": source})
