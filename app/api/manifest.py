"""ClipPilot-compatible routes: an in-memory clip list and regeneration marks.

POST /api/sync-active-manifest {clips}   GET /api/active-manifest
POST /api/mark-regen {key}               POST /api/clear-regen {key}
"""
from fastapi import APIRouter, Body

from app.api.helpers import ok
from app.engine.state import get_active_manifest_clips, set_active_manifest_clips
from app.logger import LOG
from app.services.app_state import marked_regen_keys

router = APIRouter()


@router.post("/api/sync-active-manifest")
async def sync_active_manifest(payload: dict = Body(default={})):
    clips = payload.get("clips")
    if isinstance(clips, list):
        set_active_manifest_clips(clips)
    return ok()


@router.get("/api/active-manifest")
async def active_manifest():
    return ok(clips=get_active_manifest_clips())


@router.post("/api/mark-regen")
async def mark_regen(payload: dict = Body(default={})):
    key = payload.get("key")
    if key:
        marked_regen_keys.add(key)
        LOG.info(f"Line {key} marked for regeneration.")
    return ok()


@router.post("/api/clear-regen")
async def clear_regen(payload: dict = Body(default={})):
    key = payload.get("key")
    if key:
        marked_regen_keys.discard(key)
        LOG.info(f"Line {key} cleared from regeneration.")
    return ok()
