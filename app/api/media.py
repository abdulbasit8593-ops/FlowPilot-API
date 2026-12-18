"""Media upload routes.

POST /api/upload-media        {filename, fileData (base64), projectId?} -> uploadId (GET /api/upload-status?uploadId=)
POST /api/upload-media-local  {filePath, projectId?}                    -> uploadId
Works in every prompt-box mode (image, video ingredients, video frames) without
changing Flow's settings or the attached references.
The upload completes when Google Flow's answer names the file and its media id.
"""
import base64
import shutil
from pathlib import Path

from fastapi import APIRouter, Body

from app.api.helpers import fail, ok
from app.config import CFG
from app.engine.browser import refresh_active_page
from app.engine.media import upload_media
from app.engine.media_tracker import scan_media_tiles
from app.engine.state import STATE
from app.logger import LOG, SILENT
from app.services.flow_rpc import NET
from app.services.locks import engine_lock
from app.services.upload_tracker import upload_tracker
from app.ws import fire_status

router = APIRouter()


def _in_project() -> bool:
    page = STATE.active_page
    return bool(page and "/project/" in (page.url or ""))


async def _snapshot_tile_ids() -> tuple[list[str], bool]:
    """Tile ids at the top of the grid BEFORE an upload, for the fallback
    grid matcher (Flow's own answer names the upload's media id, which is what
    normally completes it). Returns (ids, grid_ok)."""
    try:
        scan = await scan_media_tiles(SILENT)
        if scan.get("gridMissing"):
            return [], False
        if scan.get("ok"):
            ids = [i["tileId"] for i in scan.get("items", []) if i.get("tileId")]
            upload_tracker.seen_tile_ids.update(i for i in ids if not str(i).startswith("pos:"))
            return ids, True
    except Exception as err:
        LOG.warn(f"Could not read the project grid before upload: {err}")
    return [], True


def _project_of(page) -> str | None:
    from app.engine.location import classify_location
    try:
        return classify_location(page.url if page else None).get("projectId")
    except Exception:
        return None


async def _upload(file_path: Path, project_id: str | None):
    """Upload one saved file into a project (the open one, or `project_id`,
    opened first) and start following it. Works in every mode of the prompt
    box - image, video ingredients and video frames."""
    filename = file_path.name
    async with engine_lock:
        page = await refresh_active_page(LOG)
        if not page:
            return fail("Browser not active - launch it first (POST /api/launch).", status=400)
        if project_id and _project_of(page) != project_id:
            from app.engine.navigate import open_project_page
            nav = await open_project_page(project_id, LOG, page=page)
            if not nav.get("ok"):
                return fail(nav.get("error") or f"Could not open project {project_id}.", status=502)
        if not _in_project():
            return fail("Open a Flow project first (POST /api/open-project) or pass projectId - "
                        "an upload goes into the open project.", status=400)
        preexisting, _grid_ok = await _snapshot_tile_ids()
        seq0 = NET.seq
        result = await upload_media(str(file_path), LOG)
    fire_status()
    if not result.get("ok"):
        return fail(result.get("error") or "upload failed", screenshot=result.get("screenshot"))
    session = upload_tracker.create_session(filename, file_path, preexisting, net_seq=seq0,
                                            project_id=_project_of(page))
    return ok(filePath=str(file_path), filename=filename, uploadId=session.uploadId,
              projectId=session.projectId, via=result.get("via"), started=result.get("started"))


@router.post("/api/upload-media")
async def upload_media_route(payload: dict = Body(default={})):
    """Body: {filename, fileData (base64 or data: URL), projectId?}."""
    filename = Path(str(payload.get("filename") or "")).name   # strip path parts (traversal guard)
    file_data = payload.get("fileData")
    LOG.info(f"Client requested media file upload: {filename}")
    if not filename or not file_data:
        return fail("filename and fileData (base64) are required", status=400)
    try:
        raw = base64.b64decode(file_data.split(",", 1)[1] if "," in file_data else file_data)
    except Exception:
        return fail("fileData is not valid base64.", status=400)
    try:
        file_path = CFG.uploads_dir / filename
        file_path.write_bytes(raw)
        return await _upload(file_path, payload.get("projectId"))
    except Exception as e:
        LOG.error(f"Unhandled upload-media exception: {e}")
        return fail(str(e))


@router.post("/api/upload-media-local")
async def upload_media_local(payload: dict = Body(default={})):
    """Body: {filePath, projectId?} - a file on this machine."""
    src = payload.get("filePath")
    LOG.info(f"Client requested local media file upload: {src}")
    if not src:
        return fail("filePath is required", status=400)
    if not Path(src).is_file():
        return fail(f"No such file: {src}", status=400)
    try:
        dest = CFG.uploads_dir / Path(src).name
        if Path(src).resolve() != dest.resolve():
            shutil.copyfile(src, dest)
        return await _upload(dest, payload.get("projectId"))
    except Exception as e:
        LOG.error(f"Unhandled upload-media-local exception: {e}")
        return fail(str(e))
