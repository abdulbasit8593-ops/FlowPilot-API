"""Downloads through Flow's own buttons (scan tab):

  GET  /api/download-options?projectId=&mediaName=   what the tile's Download
        submenu offers right now (text + whether it costs credits)
  POST /api/download-media {projectId, mediaName, quality, allowPaid, filename}
        one clip at a chosen quality -> dataDir/downloads (original also lands
        in the project archive)
  POST /api/download-batch {projectId, uid | mediaNames}
        the row's "Download batch" button: every clip of one generation in
        one go (zip unpacked, files matched to clips, tiles become LOCAL)
  POST /api/download-jobs {projectId, mediaIds, quality, concurrency, allowPaid}
        several downloads at once with a status per item; images at 2K / 4K
        are upscaled by Flow in parallel (app/services/download_jobs.py)
  GET  /api/download-jobs[?batchId=]   those batches and their items
  GET  /api/auto-downloads   takes saved as they finished that are still on their way or failed (with the reason)
"""
from fastapi import APIRouter, Body

from app.api.helpers import fail, ok
from app.logger import LOG
from app.services.scanner import current_project_id

router = APIRouter()


@router.get("/api/download-options")
async def download_options_route(projectId: str = "", mediaName: str = ""):
    from app.engine.batch_download import list_download_options
    pid = projectId or current_project_id()
    if not pid or not mediaName:
        return fail("projectId and mediaName are required", status=400)
    r = await list_download_options(pid, mediaName, LOG)
    return ok(**{k: v for k, v in r.items() if k != "ok"}) if r.get("ok") else fail(r.get("error", "failed"))


@router.post("/api/download-media")
async def download_media_route(payload: dict = Body(default={})):
    from app.engine.batch_download import download_with_quality
    pid = payload.get("projectId") or current_project_id()
    name = payload.get("mediaName")
    if not pid or not name:
        return fail("projectId and mediaName are required", status=400)
    quality = str(payload.get("quality") or "original")
    LOG.info(f"Client requested {quality} download of {name[:8]} (project {pid[:8]}).")
    r = await download_with_quality(pid, name, quality, allow_paid=bool(payload.get("allowPaid")), log=LOG,
                                    filename=payload.get("filename"))
    if not r.get("ok"):
        return fail(r.get("error", "download failed"), options=r.get("options"), chosen=r.get("chosen"))
    return ok(**{k: v for k, v in r.items() if k != "ok"})


@router.post("/api/download-batch")
async def download_batch_route(payload: dict = Body(default={})):
    from app.engine.batch_download import download_batch
    from app.services.registry import registry
    pid = payload.get("projectId") or current_project_id()
    if not pid:
        return fail("projectId is required", status=400)
    names = list(payload.get("mediaNames") or [])
    uid = payload.get("uid")
    if uid and not names:
        for g in registry.project_generations(pid, ordered=True):
            if g.get("uid") == uid:
                names = [t.get("mediaName") for t in g.get("tiles", []) if t.get("mediaName") and t.get("state") != "failed"]
                break
    if not names:
        return fail("uid (a generation of this project) or mediaNames is required", status=400)
    LOG.info(f"Client requested a batch download of {len(names)} clip(s) (project {pid[:8]}, {uid or 'by media'}).")
    r = await download_batch(pid, names, LOG)
    if not r.get("ok"):
        return fail(r.get("error", "batch download failed"))
    return ok(uid=uid, requested=len(names), **{k: v for k, v in r.items() if k != "ok"})


@router.post("/api/download-jobs")
async def download_jobs_route(payload: dict = Body(default={})):
    from app.services.download_jobs import MAX_CONCURRENCY, download_jobs
    pid = payload.get("projectId") or current_project_id()
    ids = [str(m) for m in (payload.get("mediaIds") or payload.get("mediaNames") or []) if m]
    quality = str(payload.get("quality") or "4k").lower()
    if not pid or not ids:
        return fail("projectId and mediaIds are required", status=400)
    if quality not in ("original", "1k", "2k", "4k", "720p", "1080p", "gif"):
        return fail("quality must be one of original, 2k, 4k (images) or 720p, 1080p, 4k, gif (videos).", status=400)
    try:
        concurrency = int(payload.get("concurrency") or 6)
    except (TypeError, ValueError):
        return fail(f"concurrency must be a number from 1 to {MAX_CONCURRENCY}.", status=400)
    batch = download_jobs.create(pid, ids, "original" if quality == "1k" else quality, concurrency,
                                 allow_paid=bool(payload.get("allowPaid")))
    LOG.info(f"Client started download batch {batch.batchId}: {len(batch.items)} item(s) at {quality}.")
    return ok(**batch.public())


@router.get("/api/download-jobs")
async def download_jobs_list_route(batchId: str = ""):
    from app.services.download_jobs import download_jobs
    if batchId:
        b = download_jobs.get(batchId)
        if not b:
            return fail(f"No download batch '{batchId}'.", status=404)
        return ok(**b.public())
    return ok(batches=download_jobs.all_public())


@router.get("/api/auto-downloads")
async def auto_downloads_route():
    """The takes saved the moment they were made (app/services/auto_download.py) that are still on their way, or that
    Flow did not hand over (with the reason). Read-only."""
    from app.services import auto_download as AD
    return ok(enabled=AD.enabled(), takes=AD.public())
