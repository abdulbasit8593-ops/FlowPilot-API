"""Project management routes.

GET  /api/projects          -> every project of the signed-in account, live from Flow
POST /api/create-project    -> new empty project, returns its id/url
POST /api/rename-project     {projectId, name}
POST /api/delete-project     {projectId, confirm:true}   (confirm guards against
                             accidental deletes — projects and their media are
                             permanently removed)
"""
import asyncio

from fastapi import APIRouter, Body

from app.api.helpers import fail, ok
from app.engine.projects import (
    create_project,
    delete_project,
    list_projects,
    rename_project,
)
from app.logger import LOG
from app.services.locks import engine_lock
from app.services.registry import registry
from app.services.scanner import scan_scope
from app.ws import fire_status

router = APIRouter()

# Single-flight guard: two "create" clicks (or a client retry) while one is in
# progress must not create two projects.
_create_lock = asyncio.Lock()


@router.post("/api/download-project-thumbnails")
async def download_project_thumbnails_route(payload: dict = Body(default={})):
    """Start the thumbnail job (returns at once; progress over WS 'thumbnails')."""
    from app.services.project_thumbnails import thumbnail_manager
    LOG.info("Client requested project thumbnail download.")
    job = thumbnail_manager.start(refresh=bool(payload.get("refresh")), force=bool(payload.get("force")))
    return ok(jobId=job.jobId, status=job.public())


@router.get("/api/thumbnails-status")
async def thumbnails_status_route():
    from app.services.project_thumbnails import thumbnail_manager
    job = thumbnail_manager.last()
    return ok(status=job.public() if job else None)


@router.get("/api/projects")
async def projects_route():
    """The signed-in account's whole project list, read live from Google Flow
    (newest-modified first, with Flow's last-modified time and cover). Use the
    cached GET /api/project-list for the fast local copy."""
    LOG.info("Client requested the live project list.")
    try:
        from app.services.project_sync import fetch_project_pages
        r = await fetch_project_pages(log=LOG)
        if r.get("ok") and r.get("complete"):
            rows = []
            for p in r["projects"]:
                rec = registry.project_record(p["projectId"]) or {}
                rows.append({**p, "uid": rec.get("uid"), "isNamed": rec.get("isNamed"),
                             "url": f"https://flow.google.com/project/{p['projectId']}",
                             "thumbnailUrl": f"/api/project-thumbnail?projectId={p['projectId']}"})
            return ok(projects=rows, source="flow-endpoint")
        LOG.warn(f"Flow's project-list endpoint failed ({r.get('error')}); sweeping the home page instead.")
        async with scan_scope(LOG):
            result = await list_projects(LOG)
        if result.get("ok"):
            return ok(projects=result["projects"], source="home-page sweep")
        return fail(result.get("error", "list failed"))
    except Exception as e:
        LOG.error(f"Unhandled projects exception: {e}")
        return fail(str(e))


@router.post("/api/create-project")
async def create_project_route():
    """Create ONE new project and leave the generation tab inside it.
    Single-flight: a second request while one is in progress gets 409 instead
    of silently creating a duplicate."""
    if _create_lock.locked():
        return fail(
            "A project is already being created — wait for it to finish "
            "(this guard prevents accidental duplicate projects).",
            status=409,
        )
    LOG.info("Client requested new project.")
    try:
        async with _create_lock:
            async with engine_lock:
                result = await create_project(LOG)
        fire_status()
        if result.get("ok"):
            # Register it locally right away so /api/project-list shows it
            # without a sync (a sync would run on the scan tab anyway).
            from app.services.accounts import accounts
            registry.reconcile_projects(
                [{"projectId": result["projectId"], "name": None, "isNamed": False, "thumbnail": None}],
                detect_deletions=False, owner=accounts.current_id() if accounts.confirmed else None,
            )
            return ok(projectId=result["projectId"], url=result["url"], stayedInProject=True)
        return fail(result.get("error", "create failed"))
    except Exception as e:
        LOG.error(f"Unhandled create-project exception: {e}")
        return fail(str(e))


@router.post("/api/rename-project")
async def rename_project_route(payload: dict = Body(default={})):
    project_id = payload.get("projectId")
    name = payload.get("name")
    if not project_id:
        return fail("projectId is required", status=400)
    if not name or not str(name).strip():
        return fail("name is required", status=400)
    LOG.info(f"Client requested rename of project {project_id} to '{name}'.")
    try:
        async with scan_scope(LOG):   # home-page op: never navigates the generation tab
            result = await rename_project(project_id, str(name), LOG)
        fire_status()
        if result.get("ok"):
            registry.set_project_fields(result["projectId"], name=result.get("name") or str(name), isNamed=True)
            return ok(projectId=result["projectId"], name=result.get("name"), verified=result.get("verified"))
        return fail(result.get("error", "rename failed"))
    except Exception as e:
        LOG.error(f"Unhandled rename-project exception: {e}")
        return fail(str(e))


@router.post("/api/delete-project")
async def delete_project_route(payload: dict = Body(default={})):
    project_id = payload.get("projectId")
    if not project_id:
        return fail("projectId is required", status=400)
    if payload.get("confirm") is not True:
        return fail(
            "Refusing to delete without confirmation. Pass {\"confirm\": true} — "
            "the project and all its media are permanently removed.",
            status=400,
        )
    LOG.info(f"Client requested deletion of project {project_id}.")
    try:
        async with scan_scope(LOG):   # home-page op: never navigates the generation tab
            result = await delete_project(project_id, LOG)
        fire_status()
        if result.get("ok"):
            from app.logger import iso_now_z
            registry.set_project_fields(result["projectId"], deleted=True, exists=False, deletedAt=iso_now_z())
            return ok(projectId=result["projectId"], verified=result.get("verified"))
        return fail(result.get("error", "delete failed"))
    except Exception as e:
        LOG.error(f"Unhandled delete-project exception: {e}")
        return fail(str(e))
