"""The user's rules for Flow's warnings and for speed, and the buttons of the warning banner (2026-10-29).

GET  /api/flow-safety          the settings (<dataDir>/mcp/flow_safety.json, app/mcp/safety.py), their defaults and limits,
                               Flow's last warning (code 49 / 50) with what the setting did and the time left, the
                               Nano Banana Pro -> Nano Banana 3 switch, and the queue's speed now
PUT  /api/flow-safety          change settings: any subset, e.g. {"flow49": {"action": "pause", "minutes": 20}}
POST /api/flow-safety/action   the banner's buttons: {"action": "resume"} | {"action": "pause", "minutes": N} |
                               {"action": "wait"} | {"action": "dismiss"}

The FlowPilot dashboard (Settings page and the banner) uses these; a desktop app can too. Local only, like every route.
"""
from fastapi import APIRouter, Body

from app.api.helpers import fail, ok

router = APIRouter()


def _state() -> dict:
    from app.mcp import backend, refs, safety
    from app.mcp.dispatcher import dispatcher
    from app.mcp.ledger import ledger
    s = safety.load(ledger.root)
    q = dispatcher.queue_view()
    try:
        sl = backend.slots()
    except Exception:  # noqa: BLE001 - the tracker is not up yet
        sl = {}
    return {
        "settings": s,
        "defaults": safety.defaults(),
        "limits": {"max_in_flight": safety.flow_limit(), "uploads_at_once": safety.UPLOADS_MAX, "minutes": safety.MAX_MINUTES,
                   "pacing_seconds": [1, 300]},
        "actions": {"flow49": safety.action_text(s["flow49"], 49), "flow50": safety.action_text(s["flow50"], 50)},
        "event": dispatcher.safety_view(),                     # the banner: None when there is nothing to show
        "last_event": dispatcher.safety_view(full=True),       # the last warning ever, for the Settings page
        "pro_fallback": dispatcher.pro_view(),
        "queue": {"paused": q.get("paused"), "paused_for_s": q.get("paused_for_s"), "queued": q.get("queued"),
                  "running": q.get("running"), "max_in_flight": q.get("max_in_flight"), "slow_for_s": q.get("slow_for_s"),
                  "in_flight": sl.get("in_flight"), "flow_slots": sl.get("max"),
                  "blocked_models": q.get("blocked_models")},
        "uploads": {"in_flight": refs.uploads_in_flight(), "at_once": s["uploads_at_once"]},
    }


@router.get("/api/flow-safety")
async def get_flow_safety():
    return ok(**_state())


@router.put("/api/flow-safety")
async def put_flow_safety(payload: dict = Body(default={})):
    from app.logger import LOG
    from app.mcp import safety
    from app.mcp.ledger import ledger
    try:
        s = safety.save(payload.get("settings", payload) if isinstance(payload, dict) else payload, ledger.root)
    except ValueError as err:
        return fail(str(err), status=400)
    LOG.info("Flow safety settings changed: 49 -> " + safety.action_text(s["flow49"], 49) + "; 50 -> "
             + safety.action_text(s["flow50"], 50) + f"; {s['max_in_flight']} at once, {s['pacing_seconds']} s apart, "
             f"{s['uploads_at_once']} uploads at once, Pro -> Nano Banana 3 {'on' if s['pro_fallback'] else 'off'}.")
    return ok(**_state())


@router.post("/api/flow-safety/action")
async def flow_safety_action(payload: dict = Body(default={})):
    from app.mcp.dispatcher import dispatcher
    r = dispatcher.safety_action(str(payload.get("action") or ""), payload.get("minutes"))
    if not r.get("ok"):
        return fail(r.get("error") or "That did not work.", status=409 if r.get("error", "").startswith("The queue is paused") else 400)
    return ok(did=r.get("did"), **_state())
