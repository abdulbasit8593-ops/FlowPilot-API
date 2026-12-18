"""Bulk project archive endpoints — download an entire project (or only its
liked clips) to the PC and view it offline.

POST /api/download-project {projectId?, likedOnly?}  -> start a background
        archive of the currently-open project (or the given projectId). Returns
        immediately; progress streams over WS `{type:"archive"}` frames.
GET  /api/archive-status?projectId=  -> current/last archive progress
GET  /api/archives                   -> every project archived on disk
GET  /api/archive-manifest?projectId= -> a project's manifest (offline view)
GET  /api/project-local-status?projectId=[&verify] -> what this PC holds for a
        project (disk + registry only, no browser); `verify` re-checks every
        recorded file on disk now instead of only when the last check is stale.
POST /api/restore-missing {projectId} -> re-download the files the manifest
        flags missing:true (deleted from disk while the app was closed).
"""
import asyncio
import json

from fastapi import APIRouter, Body

from app.api.helpers import fail, ok
from app.config import CFG
from app.engine.location import classify_location
from app.engine.state import STATE
from app.logger import LOG
from app.services.progress import start_progress
from app.services.project_archive import archive_manager, manifest_hash, NOT_ARCHIVED_MSG

router = APIRouter()


@router.post("/api/download-project")
async def download_project_route(payload: dict = Body(default={})):
    project_id = payload.get("projectId")
    liked_only = bool(payload.get("likedOnly"))
    if not project_id:
        # default to whatever project is open
        page = STATE.active_page
        loc = classify_location(page.url if page else None)
        project_id = loc.get("projectId")
    if not project_id:
        return fail("projectId is required (or open a project first).", status=400)

    LOG.info(f"Client requested full archive of project {project_id[:8]} (likedOnly={liked_only}).")
    try:
        job = archive_manager.start(project_id, liked_only)
        return ok(started=True, projectId=project_id, status=job.public())
    except Exception as e:
        LOG.error(f"Unhandled download-project exception: {e}")
        return fail(str(e))


@router.get("/api/archive-status")
async def archive_status_route(projectId: str = ""):
    if not projectId:
        return fail("projectId query parameter is required", status=400)
    job = archive_manager.get(projectId)
    if job is None:
        return ok(status=None, note="No archive run for this project yet.")
    return ok(status=job.public())


@router.get("/api/archives")
async def archives_route():
    return ok(archives=archive_manager.list_archives())


@router.get("/api/archive-manifest")
async def archive_manifest_route(projectId: str = "", ifHash: str = ""):
    """The project's manifest.json. Pass ifHash=<hash from a previous call> to
    get {unchanged:true} with no body when nothing changed."""
    if not projectId:
        return fail("projectId query parameter is required", status=400)
    path = CFG.project_manifest_path(projectId)
    if not path.exists():
        return fail(NOT_ARCHIVED_MSG, status=404)
    current = manifest_hash(path)
    if ifHash and current == ifHash:
        return ok(unchanged=True, hash=current)
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        return fail(str(e))
    return ok(manifest=manifest, hash=current, mtime=path.stat().st_mtime)


@router.get("/api/project-local-status")
async def project_local_status_route(projectId: str = "", verify: bool = False):
    """Disk + registry facts about a project, without the browser. Ask this
    before archive-manifest / project-gallery: archived:false means neither
    exists yet."""
    if not projectId:
        return fail("projectId query parameter is required", status=400)
    # Off the event loop: local_status stats every archived file. `verify`
    # forces the check inside that single call, so it never runs twice.
    st = await asyncio.to_thread(archive_manager.local_status, projectId, True, bool(verify))
    return ok(**st)


@router.post("/api/restore-missing")
async def restore_missing_route(payload: dict = Body(default={})):
    """Re-download the files a project's manifest flags as missing on disk."""
    project_id = payload.get("projectId")
    if not project_id:
        return fail("projectId is required", status=400)
    if not CFG.project_manifest_path(project_id).exists():
        return fail(NOT_ARCHIVED_MSG, status=404)
    if not STATE.context:
        return fail("Browser not active - launch it first (downloads use the logged-in session).", status=400)
    LOG.info(f"Client requested restore of missing files for {project_id[:8]}.")
    p = start_progress("restore", project_id)
    try:
        result = await archive_manager.download_missing(project_id, progress=p)
        p.finish(not result.get("failed"), f"{result.get('restored', 0)} restored · {result.get('failed', 0)} failed"
                 + (" · skipped: another restore was running" if result.get("skipped") else ""))
        return ok(projectId=project_id, jobId=p.jobId, **result)
    except Exception as e:
        p.finish(False, str(e))
        LOG.error(f"Unhandled restore-missing exception: {e}")
        return fail(str(e))
