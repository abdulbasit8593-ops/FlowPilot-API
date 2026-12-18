"""Developer endpoints: read-only views of everything the system holds.

GET /api/inspect/generation?projectId=&uid=  -> manifest row, registry record,
        Flow records, last scan row, files on disk, references (one call)
GET /api/inspect/project?projectId=          -> registry record, local status,
        manifest summary, last scan summary, data-feed stats, files, job
GET /api/ws-history?limit=&type=             -> the last frames pushed over the
        WebSocket (every type except status/log, which have their own history)
"""
import asyncio

from fastapi import APIRouter

from app.api.helpers import fail, ok
from app.logger import LOG
from app.services.inspect import inspect_generation, inspect_project

router = APIRouter()


@router.get("/api/inspect/generation")
async def inspect_generation_route(projectId: str = "", uid: str = ""):
    if not projectId or not uid:
        return fail("projectId and uid query parameters are required", status=400)
    try:
        data = await asyncio.to_thread(inspect_generation, projectId, uid)
        if data is None:
            return fail(f"Generation {uid} is not known for project {projectId} (not in the registry or the manifest).",
                        status=404)
        return ok(**data)
    except Exception as e:
        LOG.error(f"Unhandled inspect/generation exception: {e}")
        return fail(str(e))


@router.get("/api/inspect/project")
async def inspect_project_route(projectId: str = ""):
    if not projectId:
        return fail("projectId query parameter is required", status=400)
    try:
        data = await asyncio.to_thread(inspect_project, projectId)
        return ok(**data)
    except Exception as e:
        LOG.error(f"Unhandled inspect/project exception: {e}")
        return fail(str(e))


@router.get("/api/ws-history")
async def ws_history_route(limit: int = 200, type: str = ""):
    """The last frames the server pushed over the WebSocket - every type except
    `status` and `log`, which have their own history - for a dashboard that
    connects late or reloads."""
    try:
        from app.ws import manager
        return ok(frames=manager.frame_history_list(limit, type or None), total=len(manager.frame_history))
    except Exception as e:
        LOG.error(f"Unhandled ws-history exception: {e}")
        return fail(str(e))


@router.get("/api/flow-traffic")
async def flow_traffic_route(limit: int = 30, path: str = "", since: int = 0):
    """Flow's generation-API traffic (aisandbox-pa): method, path, HTTP status,
    request body, response body and the errors found in it - exactly what Flow
    said, for debugging a refused or failed generation."""
    from app.services.flow_rpc import NET
    rows = NET.since(since, path or None) if (since or path) else NET.recent(max(1, min(limit, 400)))
    return ok(entries=rows[-max(1, min(limit, 400)):], lastSeq=NET.seq)


@router.get("/api/flow-errors")
async def flow_errors_route(limit: int = 50, table: bool = False):
    """Errors Google Flow reported recently (newest last), each with Flow's own
    code, name and message. `table=true` returns Flow's whole error-code table."""
    from app.services.flow_errors import table as error_table
    from app.services.flow_rpc import NET
    if table:
        return ok(codes=error_table())
    return ok(errors=NET.recent_errors(max(1, min(limit, 200))))



@router.get("/api/tabs")
async def tabs_route():
    """The Flow tabs FlowPilot drives (2026-10-24 rebuild): the generation tab, the scan tab and one lane tab per
    project, each with the project it shows."""
    from app.engine.location import classify_location
    from app.engine.state import STATE
    lanes = {id(pg): pid for pid, pg in STATE.project_pages.items()}
    rows = []
    for pg in (STATE.context.pages if STATE.context else []):
        try:
            url = pg.url or ""
        except Exception:
            url = ""
        role = "generation" if pg is STATE.active_page else "scan" if pg is STATE.scan_page else "lane" if id(pg) in lanes else "other"
        rows.append({"role": role, "project": classify_location(url).get("projectId"), "laneFor": lanes.get(id(pg)),
                     "url": url[:120]})
    return ok(tabs=rows)



@router.post("/api/tabs/open")
async def tabs_open_route(body: dict):
    """Open (or find) the Flow tab of each project in {"projects": [...]} - e.g. a kit's frames project and its videos
    project, both open at once before a run (2026-10-24 rebuild)."""
    from app.mcp import backend
    out = {}
    for pid in body.get("projects") or []:
        page = await backend.lane_page(pid)
        out[pid[:8]] = (page.url[:100] if page is not None else None)
    await backend.arrange_windows()
    return ok(opened=out)



@router.post("/api/debug/flow-error")
async def simulate_flow_error_route(body: dict):
    """Test what FlowPilot does when Flow answers an error code on OUR submission: {"code": 49} / {"code": 50} do what
    the user chose in the dashboard (GET /api/flow-safety: wait for the user, pause N min, or refresh and go on; a 49
    also gets one refresh; never a restart since 2026-10-29). {"restart": true} asks the supervisor for a restart."""
    from app.mcp.dispatcher import dispatcher
    from app.restart import on_flow_error, request_restart, supervised
    if body.get("restart"):
        return ok(restart=request_restart("the debug simulator asked for a restart"), supervised=supervised())
    code = body.get("code")
    on_flow_error(code)
    try:
        did = dispatcher.simulate_flow_code(int(code), body.get("project"))
    except (TypeError, ValueError):
        did = None
    return ok(code=code, supervised=supervised(), queue=did)
