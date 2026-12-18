"""One incremental refresh of a project: scan only the NEW rows at the top of
the grid (stop at the first already-known one), download them, rebuild the
manifest. Shared by POST /api/project-refresh and by the upload tracker - an
upload that just completed on Flow is registered and downloaded right away, so
the dashboard can offer it as a reference without a manual "Check Flow for new".

Runs on the SCAN tab (scan_scope); never touches the generation tab. One
refresh per project at a time - a second caller gets {ok:False, busy:True}.
Progress streams as `progress` frames with kind "refresh".
"""
from __future__ import annotations

import asyncio

from app.engine.project_scan import scan_incremental
from app.engine.pagectx import current_page
from app.engine.projects import ensure_in_project
from app.services.progress import start_progress
from app.services.project_archive import archive_manager
from app.services.scanner import scan_scope
from app.ws import fire_status

_running: set[str] = set()
# Post-completion refreshes are coalesced per project: when many generations of
# one project finish close together (an MCP batch), one refresh every
# REFRESH_MIN_GAP_S covers them all instead of minutes of scan-tab reloads.
REFRESH_MIN_GAP_S = 20.0
_last_refresh_at: dict[str, float] = {}
_pending_refresh: set[str] = set()
# The automatic refreshes wait until nothing is being made in the project: the scan scrolls the grid, and the
# user watches that window (extension mode, 2026-10-28). The tracker gives a generation 40 min at most.
IDLE_POLL_S = 10.0
IDLE_WAIT_MAX_S = 45 * 60


def project_busy(project_id: str) -> bool:
    """A generation of the project is tracked, or an MCP item of it is queued, being prepared or running."""
    from app.services.generation_tracker import generation_tracker
    if any(s.projectId == project_id for s in generation_tracker.active_sessions()):
        return True
    try:
        from app.mcp.dispatcher import dispatcher
    except Exception:
        return False
    return (project_id in dispatcher._lanes                  # queue keys and running entries: (project, tag, attempt n)
            or any(k[0] == project_id for k in dispatcher.queue)
            or any(v[0] == project_id for v in dispatcher.running.values()))


async def refresh_project(project_id: str, log, auto_download: bool = True, reason: str = "request",
                          browser: bool = True, scroll: bool = True) -> dict:
    """`scroll=False`: the first screen of the grid only (the automatic refreshes); new rows past it are left for a
    refresh someone asks for, and the project is not marked up to date."""
    if project_id in _running:
        return {"ok": False, "busy": True, "error": "A refresh of this project is already running."}
    _running.add(project_id)
    p = start_progress("refresh", project_id, autoDownload=bool(auto_download), reason=reason)
    try:
        async with scan_scope(log):
            nav = await ensure_in_project(project_id, log)
            if not nav.get("ok"):
                p.finish(False, nav["error"])
                return {"ok": False, "error": nav["error"], "status": 400, "jobId": p.jobId}
            # The scan tab does not live-update: a row added on the generation
            # tab (an upload, a generation) is invisible here until the page is
            # reloaded. Reload, then let ensure_in_project wait for the grid.
            page = current_page()
            if page:
                try:
                    from app.services.flow_rpc import wait_upscales_done
                    await wait_upscales_done(page, log)
                    await page.reload(wait_until="domcontentloaded")
                    p.step("reload", "scan tab reloaded to see Flow's current rows", source="scan tab")
                except Exception as e:
                    log.warn(f"Scan tab reload failed ({e}); scanning what is rendered.")
                nav = await ensure_in_project(project_id, log)
                if not nav.get("ok"):
                    p.finish(False, nav["error"])
                    return {"ok": False, "error": nav["error"], "status": 400, "jobId": p.jobId}
            result = await scan_incremental(log, progress=p, scroll=scroll)
        if not result.get("ok"):
            err = result.get("error", "refresh failed")
            p.finish(False, err)
            return {"ok": False, "error": err, "jobId": p.jobId}
        new = result["newGenerations"]
        if not result.get("deferred") and (result.get("reachedBoundary") or not new):
            # Everything above the first known row has been read: up to date.
            from app.services.registry import registry
            registry.mark_synced(result["projectId"])
        downloaded = None
        restored = None
        if auto_download and new:
            downloaded = await archive_manager.download_new_generations(result["projectId"], new, progress=p,
                                                                        browser=browser)
        if auto_download:
            restored = await archive_manager.download_missing(result["projectId"], progress=p, browser=browser)
        fire_status()
        p.finish(True, f"complete · {len(new)} new generation(s)"
                       + (f" · {downloaded['saved']} downloaded" if downloaded else "")
                       + (f" · {result['deferred']}+ past the first screen, not scrolled" if result.get("deferred") else ""))
        return {"ok": True, "projectId": result["projectId"], "newGenerations": new, "newCount": len(new),
                "reachedBoundary": result["reachedBoundary"], "downloaded": downloaded, "restored": restored,
                "deferred": result.get("deferred"), "jobId": p.jobId}
    except Exception as e:
        p.finish(False, str(e))
        log.error(f"Unhandled project-refresh exception: {e}")
        return {"ok": False, "error": str(e), "jobId": p.jobId}
    finally:
        _running.discard(project_id)


def refresh_after_upload(project_id: str, log, delay_s: float = 2.0, reason: str = "upload") -> None:
    """Fire-and-forget: a short pause for Flow to settle the new row, then one
    incremental refresh so the new upload or finished batch lands in the
    manifest (and on disk). It waits until nothing is being made in the
    project (one refresh covers the whole batch), downloads by signed URL
    only and reads the first screen of the grid only: it never scrolls
    (2026-10-29; every take is saved when it finishes, services/auto_download.py)."""
    async def _run() -> None:
        import time as _t
        await asyncio.sleep(delay_s)
        # Coalesce: a refresh of this project ran a moment ago (or one is already
        # pending) - wait out the gap and let a single refresh cover every row.
        if project_id in _pending_refresh:
            return
        _pending_refresh.add(project_id)
        try:
            gap = REFRESH_MIN_GAP_S - (_t.monotonic() - _last_refresh_at.get(project_id, 0.0))
            if gap > 0:
                await asyncio.sleep(gap)
            waited = 0.0
            while project_busy(project_id) and waited < IDLE_WAIT_MAX_S:
                await asyncio.sleep(IDLE_POLL_S)
                waited += IDLE_POLL_S
        finally:
            _pending_refresh.discard(project_id)
        _last_refresh_at[project_id] = _t.monotonic()
        r = await refresh_project(project_id, log, True, reason=reason, browser=False, scroll=False)
        if r.get("ok"):
            if not r.get("deferred"):
                log.info(f"After the {reason}: {r.get('newCount', 0)} new row(s) registered in project {project_id[:8]}.")
        elif r.get("busy"):
            # Another refresh is running and may have started before this row
            # existed: look again once it is done.
            await asyncio.sleep(8.0)
            r = await refresh_project(project_id, log, True, reason=reason, browser=False, scroll=False)
            if not r.get("ok") and not r.get("busy"):
                log.warn(f"Refresh after the {reason} failed for {project_id[:8]}: {r.get('error')}")
        else:
            log.warn(f"Refresh after the {reason} failed for {project_id[:8]}: {r.get('error')}")

    try:
        asyncio.get_running_loop().create_task(_run())
    except RuntimeError:
        pass
