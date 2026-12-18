"""The last raw project scan, kept on disk so a developer can see exactly what
the scanner produced for a project: dataDir/projects/<id>/last_scan.json.

The registry keeps the trimmed, identity-bearing record and manifest.json the
archive view; this file keeps the untrimmed rows (tile src, progress, state,
downloaded flags, the rpc summary) of the most recent /api/project-scan.
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from app.config import CFG
from app.logger import iso_now_z


def last_scan_path(project_id: str) -> Path:
    return CFG.project_dir(project_id) / "last_scan.json"


def save_last_scan(project_id: str, result: dict) -> Path:
    """Write the scan result atomically (unique temp name, then replace)."""
    path = last_scan_path(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    gens = result.get("generations") or []
    payload = {
        "savedAt": iso_now_z(),
        "projectId": project_id,
        "complete": bool(result.get("complete")),
        "note": result.get("note"),
        "rpc": result.get("rpc") or {},
        "generationCount": len(gens),
        "generations": gens,
    }
    tmp = path.with_name(f"last_scan.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return path


def load_last_scan(project_id: str) -> dict | None:
    path = last_scan_path(project_id)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def last_scan_row(project_id: str, uid: str) -> dict | None:
    scan = load_last_scan(project_id)
    if not scan:
        return None
    return next((g for g in scan.get("generations", []) if g.get("uid") == uid), None)
