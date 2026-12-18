"""Generation tracking endpoints (images + videos).

POST /api/submit-generation-tracked  -> settings -> prompt -> Generate; returns
        a generationId plus Flow's media ids for the outputs. Honours Flow's
        limit of generations running at once (waits for a slot by default).
GET  /api/generations                -> every generation session, newest first
GET  /api/generation-status?generationId=
GET  /api/generation-slots           -> {inFlight, max, free}
"""
from fastapi import APIRouter, Body

from app.api.helpers import fail, ok
from app.logger import LOG
from app.services.generation_tracker import MAX_CONCURRENT_GENERATIONS, generation_tracker
from app.ws import fire_status

router = APIRouter()


@router.get("/api/generations")
async def generations_route():
    return ok(generations=generation_tracker.all_public())


@router.get("/api/generation-status")
async def generation_status_route(generationId: str = ""):
    if not generationId:
        return fail("generationId query parameter is required", status=400)
    session = generation_tracker.get(generationId)
    if session is None:
        return fail(f"Generation with ID '{generationId}' not found.", status=404)
    return ok(generation=generation_tracker.public(session))


@router.get("/api/generation-slots")
async def generation_slots_route():
    n = generation_tracker.inflight()
    return ok(inFlight=n, max=MAX_CONCURRENT_GENERATIONS, free=max(0, MAX_CONCURRENT_GENERATIONS - n))


@router.post("/api/submit-generation-tracked")
async def submit_generation_tracked(payload: dict = Body(default={})):
    """One tracked generation.

    Body: {prompt, settings?: {mode, subMode, aspectRatio, seconds, quantity,
    modelName}, projectId?, references?, keepReferences?: bool,
    waitForSlot?: bool (default true), slotTimeoutSeconds?}

    prompt       may reference images inline: @[Name.png] or @[Name.png](mediaId)
                 - typed through Flow's own "@" menu, so Flow attaches them as it
                 does for a person (frames mode: start, then end, then the
                 start is replaced; image / ingredients: one more ingredient each)
    references   the final references wanted: [{mediaId, role: start | end |
                 ingredient}] or {start, end, ingredients: [...]}
    keepReferences  true: keep what Flow's prompt box has attached; false: clear it
                 first; default: cleared when the request carries references or @
                 mentions, otherwise what is attached (select-media) is used

    Success: {generationId, status, mediaIds, expectedCount, credits}.
    Refused by Flow: success:false with Flow's message in `error` and its code,
    name and category in `flowError`."""
    from app.services.submit import SubmitError, submit_generation
    prompt = payload.get("prompt")
    if not prompt or not str(prompt).strip():
        return fail("Prompt string is required in request body", status=400)
    try:
        session, res = await submit_generation(
            str(prompt), payload.get("settings") or {}, project_id=payload.get("projectId"), log=LOG,
            wait_for_slot=payload.get("waitForSlot", True) is not False,
            slot_timeout_s=float(payload.get("slotTimeoutSeconds") or 600),
            references=payload.get("references"), keep_references=payload.get("keepReferences"))
        fire_status()
        return ok(generationId=session.generationId, status=session.status, projectId=session.projectId,
                  mediaIds=session.mediaIds, expectedCount=session.expectedCount, credits=res.get("credits"),
                  submitStatus=res.get("status"))
    except SubmitError as e:
        return fail(str(e), status=e.status, flowError=e.flow_error)
    except Exception as e:
        LOG.error(f"Unhandled submit-generation-tracked exception: {e}")
        return fail(str(e))
