"""Liked-video download routes.

POST /api/download-liked-video       one clip by media id
POST /api/download-all-liked-videos  sweep the open project on the SCAN tab for
                                     liked clips and download them

Neither holds the generation tab: the sweep and the downloads run on the scan
tab (scan_lock).
"""
from fastapi import APIRouter, Body

from app.api.helpers import fail, ok
from app.engine.downloads import download_all_liked_videos, download_liked_video
from app.logger import LOG
from app.ws import fire_status

router = APIRouter()


@router.post("/api/download-liked-video")
async def download_liked_video_route(payload: dict = Body(default={})):
    tileId = payload.get("tileId")
    batchIndex = payload.get("batchIndex")
    resolution = payload.get("resolution")
    LOG.info(f"Client requested liked video download for tile {tileId} at index {batchIndex}")
    if not tileId:
        return fail("tileId is required in request body (the clip's media id)", status=400)
    # batchIndex is accepted for backwards compatibility but no longer used:
    # clips are located by media identity, which survives the grid's scrolling.
    batchIndex = 0 if batchIndex is None else batchIndex

    try:
        result = await download_liked_video(tileId, batchIndex, resolution or "720p", LOG)
        fire_status()
        if result["ok"]:
            return ok(path=result["path"], filename=result["filename"],
                      mediaId=result.get("mediaId"), quality=result.get("quality"),
                      bytes=result.get("bytes"), source=result.get("source"))
        return fail(result["error"])
    except Exception as e:
        LOG.error(f"Unhandled download-liked-video exception: {e}")
        return fail(str(e))


@router.post("/api/download-all-liked-videos")
async def download_all_liked_videos_route(payload: dict = Body(default={})):
    resolution = payload.get("resolution")
    downloadDir = payload.get("downloadDir")
    LOG.info(
        f"Client requested all liked videos download at resolution: {resolution or '720p'} to directory: {downloadDir or 'default'}"
    )

    try:
        result = await download_all_liked_videos(resolution or "720p", LOG, downloadDir)
        fire_status()
        if result["ok"]:
            return ok(
                downloadedCount=result["downloadedCount"],
                totalLiked=result["totalLiked"],
                complete=result.get("complete", True),
                sweepSteps=result.get("sweepSteps"),
                downloads=result["downloads"],
                failures=result.get("failures", []),
                failedCount=result.get("failedCount", 0),
            )
        return fail(result["error"])
    except Exception as e:
        LOG.error(f"Unhandled download-all-liked-videos exception: {e}")
        return fail(str(e))
