"""Everything the system knows about one generation or one project, from every
place it keeps data, in one dict - the data behind the dashboard's inspector.

Sources, and where each lives:
  manifestRow     dataDir/projects/<id>/manifest.json   (archive view: files, missing flags)
  registryRecord  dataDir/registry/generations/<id>.json (identity: uid, stableIds)
  flowRecords     in-memory Flow data feed (app/services/flow_rpc.py), per media
  lastScanRow     dataDir/projects/<id>/last_scan.json  (untrimmed scanner output)
  files           what is actually on disk right now (stat), per media
Read-only, no browser. Blocking disk work: call through asyncio.to_thread.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from app.config import CFG
from app.engine.media_tracker import local_media_file, local_thumb_file
from app.services.flow_rpc import STORE as RPC
from app.services.project_archive import archive_manager, manifest_hash
from app.services.registry import registry
from app.services.scan_history import last_scan_path, last_scan_row, load_last_scan


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _file_info(p: Path | None) -> dict | None:
    if p is None:
        return None
    try:
        st = p.stat()
    except OSError:
        return {"path": str(p), "exists": False, "bytes": 0, "modifiedAt": None}
    return {"path": str(p), "exists": True, "bytes": st.st_size, "modifiedAt": _iso(st.st_mtime)}


def _read_manifest(project_id: str) -> dict | None:
    path = CFG.project_manifest_path(project_id)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _owner_of(project_id: str, media_id: str) -> str | None:
    """The uid of the generation whose tiles include `media_id`, if known."""
    for g in registry.project_generations(project_id, ordered=False):
        for t in g.get("tiles", []):
            if t.get("mediaName") == media_id:
                return g.get("uid")
    return None


def inspect_generation(project_id: str, uid: str) -> dict | None:
    """None when neither the registry nor the manifest knows `uid`."""
    rec = next((g for g in registry.project_generations(project_id, ordered=False) if g.get("uid") == uid), None)
    manifest = _read_manifest(project_id)
    row = next((g for g in (manifest or {}).get("generations", []) if g.get("uid") == uid), None)
    if rec is None and row is None:
        return None
    base = row or rec or {}
    media_ids = [t.get("mediaName") for t in base.get("tiles", []) if t.get("mediaName")]
    files = []
    for mn in media_ids:
        files.append({
            "mediaName": mn,
            "media": _file_info(local_media_file(project_id, mn)),
            "thumb": _file_info(local_thumb_file(project_id, mn)),
            "download": registry.clip_download(project_id, mn),
        })
    flow_records = [r for r in (RPC.record(project_id, mn) for mn in media_ids) if r]
    last = last_scan_row(project_id, uid)
    references = []
    for r in base.get("references") or []:
        references.append({
            "mediaId": r,
            "uid": _owner_of(project_id, r),
            "thumbUrl": f"/api/media-image?name={r}&thumbnail=true&projectId={project_id}",
        })
    return {
        "projectId": project_id,
        "uid": uid,
        "directory": str(CFG.project_dir(project_id)),
        "source": {"manifest": row is not None, "registry": rec is not None,
                   "flowRecords": len(flow_records), "lastScan": last is not None},
        "manifestRow": row,
        "registryRecord": rec,
        "flowRecords": flow_records,
        "lastScanRow": last,
        "signedUrls": {mn: ({"kind": s["kind"], "expires": s["expires"]} if s else None)
                       for mn, s in ((mn, RPC.signed_url(mn)) for mn in media_ids)},
        "files": files,
        "references": references,
    }


def inspect_project(project_id: str) -> dict:
    manifest = _read_manifest(project_id)
    summary = {k: v for k, v in (manifest or {}).items() if k != "generations"} if manifest else None
    scan = load_last_scan(project_id)
    media_dir = CFG.project_media_dir(project_id)
    thumbs_dir = CFG.project_thumbs_dir(project_id)
    media_files = [p for p in media_dir.glob("*.*") if p.is_file()] if media_dir.is_dir() else []
    thumb_files = [p for p in thumbs_dir.glob("*.*") if p.is_file()] if thumbs_dir.is_dir() else []
    mpath = CFG.project_manifest_path(project_id)
    spath = last_scan_path(project_id)
    job = archive_manager.get(project_id)
    proj_records = RPC.media_ids(project_id)
    try:
        media_bytes = sum(p.stat().st_size for p in media_files)
    except OSError:
        media_bytes = None
    return {
        "projectId": project_id,
        "directory": str(CFG.project_dir(project_id)),
        "registryRecord": registry.project_record(project_id),
        "localStatus": archive_manager.local_status(project_id, verify_if_stale=False),
        "manifest": summary,
        "manifestHash": manifest_hash(mpath),
        "lastScan": ({"savedAt": scan.get("savedAt"), "complete": scan.get("complete"),
                      "generationCount": scan.get("generationCount"), "note": scan.get("note"),
                      "rpc": scan.get("rpc")} if scan else None),
        "rpc": {"records": len(proj_records),
                "signedUrls": sum(1 for m in proj_records if RPC.signed_url(m)),
                "stats": dict(RPC.stats)},
        "files": {"mediaCount": len(media_files), "mediaBytes": media_bytes,
                  "thumbCount": len(thumb_files),
                  "manifest": _file_info(mpath if mpath.exists() else None),
                  "lastScan": _file_info(spath if spath.exists() else None)},
        "archiveJob": job.public() if job else None,
    }
