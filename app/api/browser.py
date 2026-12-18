"""Browser routes: POST /api/launch, POST /api/close, POST /api/open-project
(navigate the generation tab into a project; uploads and generations only work
inside a project).
"""
import re

from fastapi import APIRouter, Body

from app.api.helpers import fail, ok
from app.config import CFG
from app.engine.browser import close_browser, launch_browser, refresh_active_page
from app.engine.state import STATE
from app.logger import LOG
from app.services.locks import engine_lock
from app.ws import fire_status

router = APIRouter()

FLOW_BASE = "https://flow.google.com"
_PROJECT_ID_RE = re.compile(r"^[a-zA-Z0-9-]+$")


@router.post("/api/open-project")
async def open_project(payload: dict = Body(default={})):
    """Navigate the active tab to a Flow project. Accepts a full project URL or
    a bare project id. Uploads and media scanning require being inside a project
    — the projects home (…/fx/tools/flow) has no media grid."""
    project = (payload.get("projectUrl") or payload.get("projectId") or "").strip()
    if not project:
        return fail("projectUrl or projectId is required", status=400)

    if project.startswith("http"):
        url = project
    elif "/project/" in project:
        url = f"https://{project.lstrip('/')}"
    elif _PROJECT_ID_RE.match(project):
        url = f"{FLOW_BASE}/project/{project}"
    else:
        return fail(f"Could not interpret '{project}' as a project URL or id.", status=400)

    LOG.info(f"Client requested navigation to project: {url}")
    project_id = url.rstrip("/").split("/project/")[-1]
    try:
        from app.engine.navigate import open_project_page

        bv = {"ok": None}
        async with engine_lock:
            page = await refresh_active_page(LOG)
            if not page:
                return fail("Browser not active.")
            res = await open_project_page(project_id, LOG, page=page)
            if res.get("ok"):
                # The scanner needs batch view — set it as soon as we're in.
                from app.engine.settings import ensure_batch_view
                bv = await ensure_batch_view(LOG)
                if not bv.get("ok"):
                    LOG.warn(f"Opened the project but could not switch it to batch view: {bv.get('error')}")
        fire_status()
        if not res.get("ok"):
            return fail(res.get("error", "could not open the project"), status=502)
        return ok(
            message="Opened project",
            url=STATE.active_page.url if STATE.active_page else url,
            projectId=res.get("projectId"),
            method=res.get("method"),
            health=res.get("health"),
            batchView={"ok": bv.get("ok"), "mode": bv.get("mode"), "switched": bv.get("switched", False),
                       "error": bv.get("error")},
        )
    except Exception as e:
        LOG.error(f"Unhandled open-project exception: {e}")
        return fail(str(e))


@router.post("/api/launch")
async def launch():
    LOG.info("Client requested browser launch.")
    try:
        async with engine_lock:
            result = await launch_browser(CFG, LOG)
        fire_status()
        if result["ok"]:
            return ok(message="Browser successfully launched")
        return fail(result["error"])
    except Exception as e:
        LOG.error(f"Unhandled launch exception: {e}")
        return fail(str(e))


@router.post("/api/close")
async def close():
    LOG.info("Client requested browser termination.")
    try:
        async with engine_lock:
            result = await close_browser(LOG)
        fire_status()
        if result["ok"]:
            return ok(message="Browser successfully closed")
        return fail(result["error"])
    except Exception as e:
        LOG.error(f"Unhandled close exception: {e}")
        return fail(str(e))
