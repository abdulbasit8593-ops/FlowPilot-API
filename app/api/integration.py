"""External-integration endpoints: validate settings, generate-and-return jobs,
the unified project gallery, the account's project list (sync, list, check)
and the "what is running" snapshot.
"""
import json

from fastapi import APIRouter, Body
from fastapi.responses import FileResponse

from app.api.helpers import fail, ok
from app.config import CFG
from app.engine.browser import refresh_active_page
from app.engine.location import classify_location
from app.engine.settings import validate_settings
from app.engine.state import STATE
from app.logger import LOG
from app.services.integration import integration_manager
from app.services.locks import engine_lock
from app.services.project_archive import archive_manager
from app.services.registry import registry
from app.ws import fire_status

router = APIRouter()


# ---------------------------------------------------------------- settings


@router.post("/api/validate-settings")
async def validate_settings_route(payload: dict = Body(default={})):
    """Pure pre-flight check of a generation settings request (no browser).
    Returns {valid, errors:{field:msg}, normalized}."""
    result = validate_settings(payload if "mode" in payload else payload.get("settings", payload))
    return ok(**result)


# ---------------------------------------------------------------- generate & return


@router.post("/api/generate-and-return")
async def generate_and_return_route(payload: dict = Body(default={})):
    """Validate → (dedupe+upload+attach references) → set settings → submit →
    track → download → deliver. Returns a jobId immediately; poll
    /api/generation-job?jobId= (and/or pass a callbackUrl webhook)."""
    LOG.info("Client requested generate-and-return.")
    try:
        job, verr = integration_manager.submit(payload)
        if job is None:
            # Settings/prompt invalid — tell the app exactly which field is wrong.
            return ok(accepted=False, valid=False, errors=verr.get("errors", {}))
        fire_status()
        return ok(accepted=True, jobId=job.jobId, status=job.status)
    except Exception as e:
        LOG.error(f"Unhandled generate-and-return exception: {e}")
        return fail(str(e))


@router.get("/api/generation-job")
async def generation_job_route(jobId: str = ""):
    if not jobId:
        return fail("jobId query parameter is required", status=400)
    job = integration_manager.get(jobId)
    if job is None:
        return fail(f"Job with ID '{jobId}' not found.", status=404)
    return ok(job=job.public())


# ---------------------------------------------------------------- unified gallery


@router.post("/api/gallery-sync")
async def gallery_sync_route(payload: dict = Body(default={})):
    """Full scan + download + hash of the open project's gallery (all media:
    uploaded + generated, images + videos). Populates the image-hash dedup index
    and rebuilds the manifest. Runs the same background archive job."""
    project_id = payload.get("projectId")
    if not project_id:
        page = STATE.active_page
        project_id = classify_location(page.url if page else None).get("projectId")
    if not project_id:
        return fail("projectId is required (or open a project first).", status=400)
    LOG.info(f"Client requested gallery sync for {project_id[:8]}.")
    try:
        job = archive_manager.start(project_id, liked_only=False, kind="gallery-sync")
        return ok(started=True, projectId=project_id, status=job.public())
    except Exception as e:
        LOG.error(f"Unhandled gallery-sync exception: {e}")
        return fail(str(e))


@router.get("/api/project-gallery")
async def project_gallery_route(projectId: str = ""):
    """The unified gallery for the app to mirror: every media item (uploaded +
    generated, image + video) with its downloaded file, media id, type,
    generation id, prompt, liked flag, and content hash (images). Built from the
    archived manifest + registry."""
    if not projectId:
        page = STATE.active_page
        projectId = classify_location(page.url if page else None).get("projectId") or ""
    if not projectId:
        return fail("projectId is required", status=400)

    path = CFG.project_manifest_path(projectId)
    if not path.exists():
        return fail("Project not archived yet — run /api/gallery-sync or /api/download-project first.", status=404)
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        return fail(str(e))

    hashes = {v: k for k, v in registry.image_hashes(projectId).items()}  # mediaName -> sha
    items = []
    seen = set()
    for row_index, g in enumerate(manifest.get("generations", [])):   # Flow order: 0 = top / newest
        for t in g.get("tiles", []):
            mn = t.get("mediaName")
            if not mn or mn in seen:
                continue
            seen.add(mn)
            items.append({
                "mediaName": mn,
                "type": "video" if t.get("isVideo") else "image",
                "source": g.get("mode"),  # 'upload' | 'image' | 'video'
                "generationUid": g.get("uid"),
                "rowIndex": row_index,
                "aspectRatio": g.get("aspectRatio"),
                "model": g.get("model"),
                "created": g.get("created"),
                "duration": g.get("duration"),
                "state": t.get("state"),
                "prompt": g.get("prompt"),
                "label": t.get("title"),
                "liked": t.get("liked"),
                "sha256": hashes.get(mn),
                "localFile": t.get("mediaFile"),
                "clipUrl": f"/api/clip?name={mn}&projectId={projectId}",
                "thumbUrl": f"/api/media-image?name={mn}&thumbnail=true&projectId={projectId}",
            })
    return ok(
        projectId=projectId,
        projectUid=manifest.get("projectUid"),
        count=len(items),
        imageCount=sum(1 for i in items if i["type"] == "image"),
        videoCount=sum(1 for i in items if i["type"] == "video"),
        gallery=items,
    )


# ---------------------------------------------------------------- project list sync


@router.post("/api/sync-projects")
async def sync_projects_route(payload: dict = Body(default={})):
    """Bring the cached project list in step with the signed-in account's
    project list on Google Flow (read from Flow's own project-list endpoint,
    no scrolling).

    mode="incremental" (default): read until the first project that has not
        changed since the last sync. mode="full": read the whole list and mark
        this account's projects that are gone as deleted. An account's first
        sync is always full. Thumbnails of new/changed projects are saved.
    """
    mode = (payload.get("mode") or "incremental").lower()
    download_thumbs = payload.get("downloadThumbnails", True) is not False
    LOG.info(f"Client requested project-list sync (mode={mode}).")
    try:
        from app.services.project_sync import sync_projects
        res = await sync_projects(mode, LOG, download_thumbnails=download_thumbs)
        if not res.get("ok"):
            return fail(res.get("error", "sync failed"), status=409)
        fire_status()
        from app.services.accounts import accounts
        return ok(**{k: v for k, v in res.items() if k != "ok"},
                  addedCount=len(res["added"]),
                  projects=registry.project_list(owner=accounts.current_id()))
    except Exception as e:
        LOG.error(f"Unhandled sync-projects exception: {e}")
        return fail(str(e))


@router.get("/api/project-list")
async def project_list_route(account: str = "current"):
    """The cached project list (fast, no browser).

    account=current (default): the projects of the Google account signed in
    to Flow now. account=all: every project ever seen, with its `owner`.
    account=<gaiaId>: one account's projects. Each row says whether Flow
    changed it after our last read (`stale`) and when (`updatedAt`)."""
    from app.services.accounts import accounts
    cur = accounts.current_id()
    if account == "all":
        rows = registry.project_list()
    elif account == "current":
        rows = registry.project_list(owner=cur) if cur else registry.project_list()
    else:
        rows = registry.project_list(owner=account)
    archived = {a["projectId"] for a in archive_manager.list_archives()}
    for r in rows:
        r["archived"] = r["projectId"] in archived
        r["ownerEmail"] = accounts.email_of(r.get("owner"))
    counts = registry.owner_counts()
    other = sum(n for o, n in counts.items() if o != cur)
    return ok(projects=rows, account=accounts.current(), accountConfirmed=accounts.confirmed,
              otherAccountsProjects=other if account == "current" else None)


@router.post("/api/project-check")
async def project_check_route(payload: dict = Body(default={})):
    """Is this project up to date? Reads the project's media list from Flow
    (one request, no page load) and compares it with our last read; when Flow
    has newer media, the top of the grid is refreshed (new rows only) unless
    refresh=false.

    Returns {stale, newOnFlow, flowMediaCount, newest, syncedAt, refreshed,
    newCount, ownedByOtherAccount}."""
    project_id = (payload.get("projectId") or "").strip()
    if not project_id:
        return fail("projectId is required", status=400)
    do_refresh = payload.get("refresh", True) is not False
    from app.services.accounts import accounts
    from app.services.project_sync import check_project
    rec = registry.project_record(project_id) or {}
    cur = accounts.current_id()
    if rec.get("owner") and cur and rec.get("owner") != cur:
        email = accounts.email_of(rec.get("owner"))
        return ok(projectId=project_id, ownedByOtherAccount=True, ownerEmail=email, stale=False, refreshed=False,
                  note=f"This project belongs to {email or 'another Google account'}, not the account signed in "
                       f"to Flow now - Flow will not open it.")
    chk = await check_project(project_id)
    if not chk.get("ok"):
        return fail(chk.get("error") or "content check failed", status=502)
    out = {**{k: v for k, v in chk.items() if k != "ok"}, "ownedByOtherAccount": False,
           "refreshed": False, "newCount": 0}
    never_read = not chk.get("everRead")
    large = (chk.get("newOnFlow") or 0) > 60
    out["fullRescanSuggested"] = large
    if do_refresh and not large and (chk.get("stale") or (never_read and archive_manager_has(project_id))):
        from app.services.project_refresh import refresh_project
        r = await refresh_project(project_id, LOG, bool(payload.get("autoDownload", False)), reason="project opened")
        out["refreshed"] = bool(r.get("ok"))
        out["newCount"] = r.get("newCount", 0)
        out["refreshError"] = None if r.get("ok") else r.get("error")
        out["busy"] = bool(r.get("busy"))
        if r.get("ok"):
            out["stale"] = False
    return ok(**out)


def archive_manager_has(project_id: str) -> bool:
    return CFG.project_manifest_path(project_id).exists()


@router.get("/api/processes")
async def processes_route():
    """Everything the API is doing RIGHT NOW - the data behind the Running panel.
    One snapshot: in-flight browser requests, tracked generations (including
    ones started by hand in Chrome), uploads, archive jobs, integration jobs and
    download batches and a running warm-up. Live updates arrive over the WS
    frames (activity-start/activity, generation, upload, archive, job,
    download, warmup)."""
    from app.services.activity import activity_log
    from app.services.generation_tracker import TERMINAL as GEN_TERMINAL_SET
    from app.services.generation_tracker import generation_tracker
    from app.services.upload_tracker import TERMINAL as UP_TERMINAL_SET
    from app.services.upload_tracker import upload_tracker

    gens = [
        generation_tracker.public(s)
        for s in generation_tracker.sessions.values()
        if s.status not in GEN_TERMINAL_SET
    ]
    uploads = [
        upload_tracker.public(s)
        for s in upload_tracker.sessions.values()
        if s.status not in UP_TERMINAL_SET
    ]
    jobs = [
        j.public() for j in integration_manager.jobs.values()
        if j.status not in ("complete", "failed")
    ]
    archives = [
        a.public() for a in archive_manager.jobs.values()
        if a.status in ("starting", "scanning", "downloading")
    ]
    from app.services.download_jobs import download_jobs
    from app.services.warmup import warmup
    return ok(
        requests=activity_log.running_public(),
        generations=gens,
        uploads=uploads,
        integrationJobs=jobs,
        archives=archives,
        downloads=[b.public() for b in download_jobs.batches.values() if b.status != "done"],
        warmup=warmup.public() if warmup.running() else None,
    )


@router.get("/api/activity")
async def activity_route(limit: int = 200):
    """Recent activity events (the data the Terminal tab shows). The live stream
    arrives over WebSocket as {type:"activity"}; this is the history for an app
    that connects late or polls."""
    from app.services.activity import SOURCE_NOTE, activity_log

    events = activity_log.history()
    if limit and limit > 0:
        events = events[-limit:]
    return ok(events=events, sourceNotes=SOURCE_NOTE)


@router.get("/api/project-thumbnail")
async def project_thumbnail_route(projectId: str = ""):
    """Serve a project's locally-downloaded thumbnail image (fast, no browser).
    Downloaded by /api/sync-projects or /api/download-project-thumbnails."""
    if not projectId:
        return fail("projectId query parameter is required", status=400)
    for f in CFG.project_thumbnails_dir.glob(f"{projectId}.*"):
        return FileResponse(str(f))
    return fail("No local thumbnail for this project — run /api/sync-projects first.", status=404)
