"""In-project scanning and identity endpoints.

POST /api/project-refresh {projectId?, autoDownload?} -> read only the new rows at the top
POST /api/project-scan {projectId?, inject?}          -> sweep the whole project (scan tab)
POST /api/ensure-batch-view                           -> force Flow's batch view
POST /api/inject-ids                                  -> stamp GEN ids onto the Flow page
GET  /api/project-registry                            -> every project the API has seen
GET  /api/generation-registry?projectId=              -> stored generations of a project
"""
import asyncio

from fastapi import APIRouter, Body

from app.api.helpers import fail, ok
from app.engine.browser import refresh_active_page
from app.engine.location import classify_location
from app.engine.project_scan import inject_ids, scan_project
from app.engine.projects import ensure_in_project
from app.engine.state import STATE
from app.logger import LOG
from app.services.locks import engine_lock
from app.services.progress import start_progress
from app.services.project_archive import archive_manager
from app.services.project_refresh import refresh_project
from app.services.registry import registry
from app.services.scanner import current_project_id, scan_scope
from app.ws import fire_status

router = APIRouter()


@router.post("/api/project-refresh")
async def project_refresh_route(payload: dict = Body(default={})):
    """Scan ONLY the new generations at the top of the open project (stops at the
    first already-known one), optionally downloading them. Old generations come
    from the cache — nothing old is re-scanned or re-downloaded."""
    auto_download = payload.get("autoDownload", True)
    project_id = payload.get("projectId") or current_project_id()
    if not project_id:
        return fail("projectId is required (or open a project first).", status=400)
    LOG.info("Client requested incremental project refresh.")
    r = await refresh_project(project_id, LOG, bool(auto_download), reason="request")
    if not r.get("ok"):
        return fail(r.get("error", "refresh failed"), status=409 if r.get("busy") else r.get("status", 500))
    return ok(**{k: v for k, v in r.items() if k != "ok"})


@router.post("/api/ensure-batch-view")
async def ensure_batch_view_route():
    """Force the Flow view to 'batch' (the scanner cannot read 'grid' view)."""
    from app.engine.settings import ensure_batch_view

    try:
        async with engine_lock:
            await refresh_active_page(LOG)
            result = await ensure_batch_view(LOG)
        if result.get("ok"):
            return ok(switched=result.get("switched", False), mode=result.get("mode"))
        return fail(result.get("error", "could not set batch view"))
    except Exception as e:
        LOG.error(f"Unhandled ensure-batch-view exception: {e}")
        return fail(str(e))


@router.post("/api/project-scan")
async def project_scan_route(payload: dict = Body(default={})):
    inject = bool(payload.get("inject"))
    want_thumbs = payload.get("thumbnails", True) is not False
    project_id = payload.get("projectId") or current_project_id()
    if not project_id:
        return fail("projectId is required (or open a project first).", status=400)
    LOG.info("Client requested detailed project scan.")
    p = start_progress("scan", project_id, inject=inject, thumbnails=want_thumbs)
    restored = None
    thumbs_state = "skipped"
    try:
        async with scan_scope(LOG):
            nav = await ensure_in_project(project_id, LOG)
            if not nav.get("ok"):
                p.finish(False, nav["error"])
                return fail(nav["error"], status=400)
            # Badges must be stamped on the tab the user LOOKS at, so the
            # scan-tab sweep never injects; that happens below on the gen tab.
            result = await scan_project(LOG, inject=False, progress=p)
        if inject and result.get("ok"):
            async with engine_lock:
                await refresh_active_page(LOG)
                inj = await inject_ids(LOG)
                result["stamped"] = inj.get("stamped", 0) if inj.get("ok") else 0
        fire_status()
        if result.get("ok"):
            try:
                from app.services.scan_history import save_last_scan
                await asyncio.to_thread(save_last_scan, result["projectId"], result)
            except Exception as e:
                LOG.warn(f"Could not save last_scan.json for {result['projectId'][:8]}: {e}")
            # Keep the local mirror in step with the fresh (authoritative) scan —
            # the dashboard's local-first view reads the manifest.
            try:
                manifest = await asyncio.to_thread(archive_manager.rebuild_manifest, result["projectId"])
                tiles = [t for g in manifest["generations"] for t in g["tiles"]]
                p.step("manifest",
                       f"rebuilt · {manifest['generationCount']} rows · "
                       f"{sum(1 for t in tiles if t.get('mediaFile') and not t.get('missing'))} files on disk · "
                       f"{sum(1 for t in tiles if t.get('missing'))} missing",
                       source="disk", rows=manifest["generationCount"])
                restored = await archive_manager.download_missing(result["projectId"], progress=p)
            except Exception as e:
                LOG.warn(f"Post-scan manifest/restore step failed for {result['projectId'][:8]}: {e}")
                restored = {"error": str(e)}
            if want_thumbs and result["generations"]:
                thumbs_state = "started"

                async def _thumbs():
                    try:
                        res = await archive_manager.download_thumbnails(result["projectId"], result["generations"], progress=p)
                        p.finish(not res["failed"],
                                 f"complete · {len(result['generations'])} generations · {res['saved']} thumbnails saved"
                                 + (f" · {res['failed']} thumbnails failed" if res["failed"] else ""))
                    except Exception as e:
                        p.finish(False, f"thumbnails failed: {e}")

                asyncio.get_running_loop().create_task(_thumbs())
            else:
                p.finish(True, f"complete · {len(result['generations'])} generations")
            return ok(
                projectId=result["projectId"],
                project=result["project"],
                generations=result["generations"],
                complete=result.get("complete", False),
                stamped=result.get("stamped", 0),
                note=result.get("note"),
                rpc=result.get("rpc") or {},
                restored=restored,
                thumbnails=thumbs_state,
                jobId=p.jobId,
            )
        p.finish(False, result.get("error", "scan failed"))
        return fail(result.get("error", "scan failed"))
    except Exception as e:
        p.finish(False, str(e))
        LOG.error(f"Unhandled project-scan exception: {e}")
        return fail(str(e))


@router.post("/api/inject-ids")
async def inject_ids_route():
    LOG.info("Client requested generation id injection.")
    try:
        async with engine_lock:
            await refresh_active_page(LOG)
            result = await inject_ids(LOG)
        if result.get("ok"):
            return ok(stamped=result.get("stamped", 0), note=result.get("note"))
        return fail(result.get("error", "inject failed"))
    except Exception as e:
        LOG.error(f"Unhandled inject-ids exception: {e}")
        return fail(str(e))


@router.get("/api/project-registry")
async def project_registry_route():
    return ok(projects=registry.all_projects())


@router.get("/api/generation-registry")
async def generation_registry_route(projectId: str = ""):
    if not projectId:
        return fail("projectId query parameter is required", status=400)
    return ok(projectId=projectId, generations=registry.project_generations(projectId))
