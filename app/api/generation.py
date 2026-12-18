"""Settings and generation control.

POST /api/generate            {prompt, settings?, projectId?, references?, keepReferences?} -> queued job (GET /api/status?jobId=)
POST /api/set-settings        {mode, subMode, modelName, aspectRatio, seconds, quantity} -> verified state
POST /api/inject-prompt       {prompt, projectId?, clear?} -> types the prompt (with @[name](mediaId) mentions) into Flow's prompt box
POST /api/submit-generation   presses Generate as Flow is set up now -> Flow's verdict + generationId
GET  /api/status              browser / page / queue status (or one job with ?jobId=)
"""
import json

from fastapi import APIRouter, Body

from app.api.helpers import fail, ok
from app.engine.browser import refresh_active_page
from app.engine.prompt import generate_prompt, set_prompt
from app.engine.settings import set_settings
from app.logger import LOG
from app.services.app_state import marked_regen_keys
from app.services.job_queue import job_queue
from app.services.locks import engine_lock
from app.ws import fire_status, manager

router = APIRouter()


@router.post("/api/generate")
async def generate(payload: dict = Body(default={})):
    prompt = payload.get("prompt")
    settings = payload.get("settings")
    if not prompt or (isinstance(prompt, str) and prompt.strip() == ""):
        return fail("Prompt string is required in request body", status=400)

    job = job_queue.create_job(prompt, settings, payload.get("projectId"),
                               references=payload.get("references"),
                               keep_references=payload.get("keepReferences"))
    return ok(
        message="Generation successfully enqueued",
        jobId=job.id,
        status=job.status,
    )


@router.post("/api/set-settings")
async def set_settings_route(payload: dict = Body(default={})):
    settings = payload
    LOG.info(f"Direct set-settings request received: {json.dumps(settings, separators=(',', ':'))}")
    try:
        async with engine_lock:
            await refresh_active_page(LOG)
            result = await set_settings(settings, LOG)
        fire_status()
        if result["ok"]:
            return ok(state=result.get("state"), changed=result.get("changed", True))
        return fail(result["error"])
    except Exception as e:
        LOG.error(f"Unhandled settings route exception: {e}")
        return fail(f"Could not change Flow's settings: {e}")


@router.post("/api/inject-prompt")
async def inject_prompt(payload: dict = Body(default={})):
    """Type a prompt into Flow's prompt box without generating. Body: {prompt,
    projectId?, clear?: bool}. @[name](mediaId) mentions are picked through
    Flow's own "@" menu (Flow attaches those images). clear: true empties the
    prompt box and its frames / ingredients first (Flow's "Clear prompt")."""
    from app.engine.mentions import clear_prompt_box
    prompt = payload.get("prompt")
    LOG.info("Direct prompt-injection request received.")
    if not prompt:
        return fail("Missing prompt string", status=400)
    project_id = payload.get("projectId")
    try:
        async with engine_lock:
            page = await refresh_active_page(LOG)
            if not page:
                return fail("Browser not active - launch it first (POST /api/launch).", status=400)
            if project_id:
                from app.engine.location import classify_location
                if classify_location(page.url).get("projectId") != project_id:
                    from app.engine.navigate import open_project_page
                    nav = await open_project_page(project_id, LOG, page=page)
                    if not nav.get("ok"):
                        return fail(nav.get("error") or f"Could not open project {project_id}.", status=502)
            if "/project/" not in (page.url or ""):
                return fail("Flow's prompt box is only inside a project - pass projectId or open one first "
                            "(POST /api/open-project).", status=409)
            if payload.get("clear"):
                c = await clear_prompt_box(page, LOG)
                if not c.get("ok"):
                    return fail(c.get("error") or "Could not clear Flow's prompt box.", status=422)
            result = await set_prompt(prompt, LOG)
        fire_status()
        if result["ok"]:
            return ok(verifiedText=result["verifiedText"], mentions=result.get("mentions") or [],
                      promptState=result.get("state"))
        return fail(result["error"], status=422)
    except Exception as e:
        LOG.error(f"Unhandled prompt-inject route exception: {e}")
        return fail(str(e))


@router.post("/api/submit-generation")
async def submit_generation():
    """Press Generate with whatever settings and prompt Flow shows now.
    Returns Flow's verdict: the new media ids and a generationId that tracks
    them, or Flow's error (message in `error`, code/name in `flowError`)."""
    LOG.info("Direct click-generate request received.")
    from app.engine.location import classify_location
    from app.services.generation_tracker import generation_tracker
    from app.services.locks import submit_lock
    try:
        async with submit_lock:
            async with engine_lock:
                page = await refresh_active_page(LOG)
                project_id = classify_location(page.url if page else None).get("projectId")
                state = (manager.last_browser_status or {}).get("flowState") or {}
                prompt_text = state.get("promptText") or ""
                result = await generate_prompt(LOG)
            if not result["ok"]:
                fire_status()
                return fail(result["error"], status=502, flowError=result.get("flowError"))
            settings = {k: state.get(k) for k in ("mode", "subMode", "aspectRatio", "seconds", "quantity") if state.get(k)}
            if state.get("activeModel"):
                settings["modelName"] = state["activeModel"]
            session = generation_tracker.create_session(result.get("prompt") or prompt_text,
                                                        state.get("mode") or "video", settings,
                                                        project_id, submit=result)
        fire_status()
        return ok(details=result.get("details"), generationId=session.generationId, mediaIds=result.get("mediaIds"),
                  credits=result.get("credits"))
    except Exception as e:
        LOG.error(f"Unhandled click-generate route exception: {e}")
        return fail(str(e))


@router.get("/api/status")
async def status(jobId: str | None = None):
    if jobId:
        job = job_queue.jobs.get(jobId)
        if not job:
            return fail(f"Job with ID '{jobId}' not found.", status=404)
        return ok(job=job.model_dump())

    # General page status read — same shape as the WS status frame, so the
    # dashboard's WS-outage fallback poll loses nothing.
    from app.engine.location import classify_location

    data = await manager.browser_status_data()
    return ok(
        browserRunning=data["browserRunning"],
        activeUrl=data.get("activeUrl"),
        flowState=data["flowState"],
        location=classify_location(data.get("activeUrl")),
        queueSize=job_queue.pending_count(),
        activeJob=(
            {"id": job_queue.active_job.id, "progress": job_queue.active_job.progress}
            if job_queue.active_job
            else None
        ),
        markedRegen=list(marked_regen_keys),
    )
