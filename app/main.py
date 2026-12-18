"""FlowPilot Python API — FastAPI app factory.

Mount ORDER is critical:
  1. /api/* routers
  2. WebSocket route at ROOT "/" (dashboard connects with no path;
     WebSocketRoute only matches websocket scopes so HTTP GET / still
     falls through to the static mount)
  3. /debug/screenshots static mount
  4. "/" static mount LAST (catches all remaining HTTP)
"""
import json
import re
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.config import CFG, STATIC_DIR
from app.engine.human import capture_failure, collect_failure_shots
from app.logger import LOG, SILENT
from app.services.activity import activity_log, describe, sanitize, summarize_response
from app.ws import manager

CFG.ensure_dirs()  # StaticFiles raises on missing dirs — create before mounting


@asynccontextmanager
async def lifespan(app: FastAPI):
    import asyncio

    from app.services.generation_tracker import generation_tracker
    from app.services.job_queue import job_queue

    worker_task = asyncio.create_task(job_queue.worker())
    status_task = asyncio.create_task(manager.status_loop())
    # Flow's own traffic drives the account, credits and generation status.
    from app.services import accounts as accounts_service
    accounts_service.wire()
    generation_tracker.wire()
    from app.services import auto_download
    auto_download.wire()            # every finished output is saved by its signed URL at once
    from app.services.project_archive import archive_manager
    integrity_task = asyncio.create_task(archive_manager.verify_all_on_startup())

    async def _auto_launch() -> None:
        from app.services.warmup import warmup
        if CFG.autoLaunchBrowser:
            await asyncio.sleep(1.0)
            try:
                from app.engine.browser import launch_browser
                r = await launch_browser(CFG, LOG)
                if r.get("ok"):
                    LOG.success("Chrome launched automatically (config autoLaunchBrowser).")
                else:
                    LOG.warn(f"Automatic Chrome launch failed: {r.get('error')} - use POST /api/launch.")
            except Exception as err:
                LOG.warn(f"Automatic Chrome launch failed: {err} - use POST /api/launch.")
            from app.ws import fire_status
            fire_status()
        # The warm-up waits for Chrome and the signed-in account by itself.
        warmup.trigger("startup")

    launch_task = asyncio.create_task(_auto_launch())
    from app import datalock
    watchdog_task = asyncio.create_task(datalock.watchdog(CFG))
    try:
        from app.engine.human import prune_screenshots
        pruned = prune_screenshots()
        if pruned:
            LOG.info(f"Pruned {pruned} old failure screenshot(s).")
    except Exception as err:
        LOG.warn(f"Screenshot pruning skipped: {err}")
    loop_cls = type(asyncio.get_running_loop()).__name__
    LOG.success(
        f"""
  ╔══════════════════════════════════════════════════════════╗
  ║  FlowPilot-Extension Control Center Active               ║
  ║  Listening at: http://127.0.0.1:{CFG.port}                   ║
  ║  Data: {datalock.MODE.mode.upper():<6} {datalock.MODE.data_dir[-42:]:<42}  ║
  ║                                                          ║
  ║  Open your web browser and navigate to the link above.   ║
  ╚══════════════════════════════════════════════════════════╝
  (event loop: {loop_cls})"""
    )
    # The MCP server (app/mcp) shares this process: its session manager must run
    # inside the host lifespan (a mounted sub-app's own lifespan never runs), and
    # its dispatcher is one more background task.
    dispatcher_task = None
    try:
        if CFG.mcpEnabled:
            from app.mcp.dispatcher import dispatcher as mcp_dispatcher
            from app.mcp.server import mcp as mcp_server
            async with mcp_server.session_manager.run():
                dispatcher_task = asyncio.create_task(mcp_dispatcher.run())
                LOG.success(f"MCP server ready at " + ", ".join(f"http://127.0.0.1:{p}/mcp/" for p in (datalock.MODE.ports or [CFG.port])))
                yield
        else:
            yield
    finally:
        if dispatcher_task:
            dispatcher_task.cancel()
        worker_task.cancel()
        status_task.cancel()
        integrity_task.cancel()
        launch_task.cancel()
        watchdog_task.cancel()
        try:
            from app.engine.browser import close_browser
            from app.engine.state import STATE

            await close_browser(SILENT)
            if STATE.playwright:
                await STATE.playwright.stop()
        except Exception:
            pass


app = FastAPI(title="FlowPilot Python API", version="0.1.0", lifespan=lifespan)

# FlowPilot-Extension (2026-10-28): this copy drives the user's own signed-in Chrome, so only pages of this machine
# (the dashboard, the kit pages) and the FlowPilot extension may call the API from a browser - never another website.
LOCAL_ORIGIN_RE = r"^(https?://(127\.0\.0\.1|localhost)(:\d+)?|chrome-extension://[a-p]{32})$"
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=LOCAL_ORIGIN_RE,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def foreign_origin_guard(request: Request, call_next):
    """A web page from elsewhere can still SEND a simple POST to localhost (CORS only hides the answer). Refuse every
    request that a browser marked with a foreign Origin; tools without an Origin (Claude's MCP client, scripts) pass."""
    origin = request.headers.get("origin")
    if origin and request.method not in ("GET", "HEAD", "OPTIONS") and not re.match(LOCAL_ORIGIN_RE, origin):
        return JSONResponse(status_code=403, content={"success": False, "error": f"Requests from {origin} are not allowed."})
    return await call_next(request)


_ACTIVITY_BODY_MAX = 64 * 1024  # don't buffer huge upload bodies just to summarize


# Read-only endpoints the dashboard polls every few seconds. Recording them
# would fill the Terminal, the Processes footer and the Activity graph with
# "Where am I" / "Status" noise that says nothing about what the API is doing.
QUIET_PATHS = frozenset({
    "/api/flow-location", "/api/status", "/api/processes", "/api/ws-history",
    "/api/activity", "/api/thumbnails-status", "/api/account", "/api/warmup",
    "/api/generations", "/api/generation-status", "/api/generation-slots", "/api/upload-status",
    "/api/download-jobs", "/api/prompt-state", "/api/generation-job", "/api/archive-status",
    "/api/ext/status", "/api/ext/whoami", "/api/flow-safety",
})
# the kit review pages poll their state every few seconds and load takes and frames: not activity either
# (2026-10-27: also the Document tab's poll, the b-roll refs, the 4K status, kit pictures and screenshots)
QUIET_KIT_RE = re.compile(r"^/api/kits/[^/]+/(state|file|media/[^/]+|frame/[^/]+|ref/[^/]+|model|analysis|requests|prompt_notes|instructions|thumb/[^/]+|thumbf/[^/]+/[^/]+|brolls|scenes(/[^/]+(/source|/f/.+|/shot/[^/]+)?)?|document|video(/f/.+)?|brollrefs|upscales|kfile/.+|4k/[^/]+)$|^/api/kits/(index|thumbs/status)$")


async def _failure_screenshot(shots: list, status: int) -> dict | None:
    """The screenshot for a failed API answer: the one the engine took at the
    failure point, or - for a failed action (409/422/5xx, not bad input or an
    unknown id) - a fresh one of the generation tab."""
    if shots:
        return shots[-1]
    if status in (400, 401, 403, 404, 405) or status < 400:
        return None
    from app.engine.state import STATE
    page = STATE.active_page
    if page is None or STATE.context is None:
        return None
    try:
        if page.is_closed():
            return None
    except Exception:
        return None
    return await capture_failure(page, "api_error", LOG, reuse_s=1.5)


@app.middleware("http")
async def activity_middleware(request: Request, call_next):
    """Turn every /api/* request into one structured activity event for the
    Terminal tab: what was asked, what came back, how long it took, and whether
    the answer came from our LOCAL cache or fresh from GOOGLE FLOW."""
    path = request.url.path
    if not path.startswith("/api/") or request.method == "OPTIONS" or ((path in QUIET_PATHS or QUIET_KIT_RE.match(path)) and request.method == "GET"):
        return await call_next(request)  # CORS preflights and the dashboard's own pollers are not activity

    started = time.monotonic()
    info = describe(path)
    params: dict = {}
    if request.query_params:
        params["query"] = sanitize(dict(request.query_params))

    # Browser-bound calls are the slow ones — announce them as running
    # processes so the Jobs panel can show live "what is the API doing" boxes.
    act_id = None
    if info.get("source") == "flow":
        act_id = activity_log.start({
            "method": request.method, "path": path,
            "title": info["title"], "what": info.get("what", ""),
        })

    # Capture a small JSON body without stealing it from the handler.
    try:
        clen = int(request.headers.get("content-length") or 0)
    except ValueError:
        clen = 0
    if request.method in ("POST", "PUT", "PATCH") and 0 < clen <= _ACTIVITY_BODY_MAX:
        try:
            raw = await request.body()

            async def _receive():
                return {"type": "http.request", "body": raw, "more_body": False}

            request._receive = _receive  # let the handler re-read the buffered body
            try:
                params["body"] = sanitize(json.loads(raw or b"{}"))
            except Exception:
                pass
        except Exception:
            # Client vanished mid-upload — clear the in-flight marker and bail
            # (never leave a phantom "running" entry in the Processes panel).
            if act_id:
                activity_log.record({
                    "method": request.method, "path": path, "title": info["title"],
                    "what": info.get("what", ""), "params": params, "status": 499,
                    "ok": False, "durationMs": round((time.monotonic() - started) * 1000),
                    "source": info.get("source"), "summary": "Client disconnected during upload.",
                    "error": "client disconnected",
                }, act_id)
            raise

    status = 500
    ok = False
    source = info.get("source")
    summary = ""
    error = None
    shots = collect_failure_shots()   # filled by capture_failure() while the route runs
    try:
        response = await call_next(request)
    except Exception as exc:  # handled again by the global handler; record it here too
        activity_log.record({
            "method": request.method, "path": path, "title": info["title"],
            "what": info.get("what", ""), "params": params, "status": 500,
            "ok": False, "durationMs": round((time.monotonic() - started) * 1000),
            "source": source, "summary": str(exc)[:200], "error": str(exc),
        }, act_id)
        raise

    status = response.status_code
    ok = status < 400
    hdr_source = response.headers.get("x-source")
    if hdr_source:
        source = hdr_source

    ctype = response.headers.get("content-type", "")
    if ctype.startswith("application/json"):
        # Buffer the small JSON body, parse for summary/source, then re-serve it.
        chunks = [chunk async for chunk in response.body_iterator]
        body = b"".join(chunks)
        try:
            data = json.loads(body or b"{}")
            ok = bool(data.get("success", ok))
            summary = summarize_response(path, ok, data)
            if not ok:
                error = data.get("error")
            # A route may say where its answer came from; only the activity
            # vocabulary counts (other "source" fields describe something else).
            if isinstance(data, dict) and data.get("source") in ("local", "flow", "mixed", "none"):
                source = data["source"]
            if not ok and isinstance(data, dict) and "screenshot" not in data:
                shot = await _failure_screenshot(shots, status)
                if shot:
                    data["screenshot"] = shot
                    if len(shots) > 1:
                        data["screenshots"] = shots
                    body = json.dumps(data).encode("utf-8")
        except Exception:
            summary = "OK" if ok else "Error"
        headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
        response = Response(
            content=body, status_code=status,
            headers=headers, media_type=response.media_type,
        )
    else:
        size = response.headers.get("content-length")
        summary = f"{ctype or 'binary'}" + (f", {size} bytes" if size else "")

    activity_log.record({
        "method": request.method, "path": path, "title": info["title"],
        "what": info.get("what", ""), "params": params, "status": status,
        "ok": ok, "durationMs": round((time.monotonic() - started) * 1000),
        "source": source, "summary": summary, "error": error,
    }, act_id)
    return response


@app.middleware("http")
async def static_no_cache_middleware(request: Request, call_next):
    """The dashboard's HTML/JS/CSS must never be served stale — a cached
    static/js/*.js against a newer backend silently breaks features (this really happened).
    Browsers revalidate on every load; unchanged files still 304 cheaply."""
    response = await call_next(request)
    p = request.url.path
    if p == "/" or p.endswith((".html", ".js", ".css")):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"success": False, "error": str(exc)})


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    LOG.error(f"Global Server Error: {exc}")
    return JSONResponse(status_code=500, content={"success": False, "error": str(exc) or "Internal Server Error"})


# 1. REST routers
from app.api import all_routers  # noqa: E402

for router in all_routers:
    app.include_router(router)


# 1b. The FlowPilot extension bridge (FlowPilot-Extension): /ext/ws, /ext/cdp, /api/ext/*
from app.bridge.routes import router as bridge_router  # noqa: E402

app.include_router(bridge_router)


# 2. WebSocket at ROOT path — must be registered before the "/" static mount
@app.websocket("/")
async def ws_root(ws: WebSocket):
    await manager.handle(ws)


# 3. Failure screenshots
app.mount(
    "/debug/screenshots",
    StaticFiles(directory=str(CFG.debug_screenshots_path)),
    name="shots",
)

# 4. MCP server for AI agents (Streamable HTTP) - the URL is /mcp/ with the slash
if CFG.mcpEnabled:
    from app.mcp.server import mcp_app
    app.mount("/mcp", mcp_app, name="mcp")

# 5. Dashboard — LAST
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
