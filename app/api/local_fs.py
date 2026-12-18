"""Localhost-only helpers that act on the developer's own files: open a folder
in Explorer, or reveal a file. Restricted to the data directory so the API can
never be used to open arbitrary paths.

  POST /api/open-path {path} -> {success, opened, kind:"dir"|"file"}
  POST /api/reset-local-data {confirm:true} -> delete everything this API saved
        under dataDir (a fresh start; the Chrome profile is kept)
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, Body

from app.api.helpers import fail, ok
from app.config import CFG
from app.logger import LOG

router = APIRouter()


def inside_data_dir(raw: str) -> bool:
    """True when `raw` resolves inside CFG.dataDir - the same test /api/open-path
    enforces, minus the existence check, so callers can say up front whether a
    path is openable at all (the Paths card offers "open" only for those)."""
    try:
        p = Path(raw).expanduser().resolve()
        root = Path(CFG.dataDir).resolve()
    except (OSError, ValueError):
        return False
    return p == root or root in p.parents


def resolve_openable(raw: str) -> Path:
    """The absolute path if it exists inside CFG.dataDir; raises otherwise."""
    if not raw:
        raise ValueError("path is required")
    p = Path(raw).expanduser().resolve()
    if not inside_data_dir(raw):
        raise ValueError(f"Refused: {p} is outside the data directory {Path(CFG.dataDir).resolve()}")
    if not p.exists():
        raise FileNotFoundError(f"Not found: {p}")
    return p


def open_in_explorer(p: Path) -> str:
    if p.is_dir():
        os.startfile(str(p))  # noqa: S606 - deliberate, localhost tool
        return "dir"
    subprocess.Popen(["explorer", f"/select,{p}"])
    return "file"


@router.post("/api/open-path")
async def open_path_route(payload: dict = Body(default={})):
    try:
        p = resolve_openable(str(payload.get("path") or ""))
    except FileNotFoundError as e:
        return fail(str(e), status=404)
    except ValueError as e:
        return fail(str(e), status=400)
    if sys.platform != "win32":
        return fail("Opening paths is only supported on Windows.", status=501)
    try:
        kind = open_in_explorer(p)
    except Exception as e:
        return fail(f"Could not open {p}: {e}")
    LOG.info(f"Opened {kind} in Explorer: {p}")
    return ok(opened=str(p), kind=kind)


# Everything the API writes under dataDir. The Chrome profile is NOT here on
# purpose: resetting data must never log the user out.
RESET_DIRS = ("projects", "registry", "project_thumbnails", "clips", "downloads", "uploads", "screenshots", "mcp")


@router.post("/api/reset-local-data")
async def reset_local_data_route(payload: dict = Body(default={})):
    """Delete every archive, manifest, registry record, thumbnail, clip,
    download, upload and screenshot under dataDir — a fresh start. In-memory
    state (registry caches, accounts, archive jobs) is cleared too. Requires
    {"confirm": true}."""
    if payload.get("confirm") is not True:
        return fail('Refusing to delete without confirmation. Pass {"confirm": true} - every archive, '
                    'manifest and registry record under the data directory is removed (the Chrome '
                    'profile is kept).', status=400)
    from app.services.project_archive import archive_manager
    from app.services.registry import registry

    root = Path(CFG.dataDir)
    removed: dict[str, int] = {}
    for name in RESET_DIRS:
        d = root / name
        n = 0
        if d.is_dir():
            for p in d.iterdir():
                try:
                    if p.is_dir():
                        shutil.rmtree(p)
                    else:
                        p.unlink()
                    n += 1
                except OSError as e:
                    LOG.warn(f"Reset: could not remove {p}: {e}")
        d.mkdir(parents=True, exist_ok=True)
        removed[name] = n
    sb = root / "scanned_batches.json"
    if sb.exists():
        sb.unlink()
        removed["scanned_batches.json"] = 1
    registry.reset()
    from app.services.accounts import accounts
    accounts.reset()
    archive_manager.jobs.clear()
    LOG.warn(f"Local data reset by the client - removed: {removed}")
    return ok(removed=removed, dataDir=str(root), kept=["chromeProfile"])
