"""The Google account signed in to Flow, the accounts seen before, and the
warm-up that brings the cached data up to date.

  GET  /api/account           -> {account}: who is signed in, credits, tier, links
  POST /api/account/refresh   {panel?: bool} -> credits straight from Flow; with
                                 panel=true also opens Flow's account panel for
                                 the plan links and watermark setting (~2 s)
  GET  /api/accounts          -> every Google account seen in Flow, with its project count
  GET  /api/warmup            -> the warm-up state (steps, summary)
  POST /api/warmup/run        -> run the warm-up again (account, credits, projects, archives)
"""
from fastapi import APIRouter, Body

from app.api.helpers import fail, ok
from app.logger import LOG
from app.services.locks import engine_lock

router = APIRouter()


@router.get("/api/account")
async def account_route():
    from app.engine.account import public
    return ok(account=public())


@router.post("/api/account/refresh")
async def account_refresh_route(payload: dict = Body(default={})):
    from app.engine.account import public, read_panel, refresh_credits
    from app.engine.browser import refresh_active_page
    from app.engine.state import STATE
    from app.ws import fire_status
    if not STATE.context:
        return fail("Browser not active - launch it first.", status=400)
    r = await refresh_credits()
    panel = None
    if payload.get("panel"):
        async with engine_lock:
            await refresh_active_page(LOG)
            panel = await read_panel(LOG)
    fire_status()
    if not r.get("ok") and not (panel and panel.get("ok")):
        return fail(r.get("error") or (panel or {}).get("error") or "could not read the account", account=public())
    return ok(account=public(), panel=(panel or {}).get("ok") if panel is not None else None)


@router.get("/api/accounts")
async def accounts_route():
    from app.services.accounts import accounts
    from app.services.registry import registry
    counts = registry.owner_counts()
    rows = []
    for a in accounts.all():
        rows.append({**{k: a.get(k) for k in ("gaiaId", "email", "name", "avatar", "credits", "creditsAt",
                                               "tierCode", "firstSeenAt", "lastSeenAt", "projectsSyncedAt",
                                               "projectsFullSyncAt", "projectCount")},
                     "current": a.get("current"), "projectsKnown": counts.get(a.get("gaiaId"), 0)})
    return ok(accounts=rows, current=accounts.current_id(), confirmed=accounts.confirmed,
              unownedProjects=counts.get(None, 0))


@router.get("/api/warmup")
async def warmup_route():
    from app.services.warmup import warmup
    return ok(warmup=warmup.public())


@router.post("/api/warmup/run")
async def warmup_run_route():
    from app.services.warmup import warmup
    LOG.info("Client requested a warm-up run.")
    return ok(warmup=warmup.trigger("request"))
