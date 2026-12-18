"""Studies: the agent's teardowns of reference animations, one page per video.

<dataDir>/studies/<name>/study.json (written by the agent) holds the art style (with the style tests generated on Flow),
the characters, the rules the video follows and one card per shot: its first / middle / last frame, what happens, how it
was most likely made, and the agent's own plan to make it (frames, end frames, video prompt), plus the practice run.

GET /studies/                      the list of studies
GET /studies/{name}                the study page (static/study.html)
GET /api/studies                   [{name, title, shots, style, practice}]
GET /api/studies/{name}            study.json
GET /api/studies/{name}/file?path= a picture or video inside the study folder
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse

from app.api.helpers import fail, ok
from app.config import CFG

router = APIRouter()
MEDIA_TYPES = {".mp4": "video/mp4", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
STATIC = Path(__file__).resolve().parents[2] / "static"


def studies_root() -> Path:
    d = Path(CFG.dataDir) / "studies"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _name_ok(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name))


def _load(name: str) -> dict | None:
    f = studies_root() / name / "study.json"
    if not f.is_file():
        return None
    return json.loads(f.read_text(encoding="utf-8"))


@router.get("/api/studies")
async def list_studies():
    rows = []
    for d in sorted(studies_root().iterdir()):
        if not d.is_dir() or not (d / "study.json").is_file():
            continue
        try:
            s = _load(d.name) or {}
        except (OSError, ValueError):
            continue
        rows.append({"name": d.name, "title": s.get("title") or d.name, "shots": len(s.get("shots") or []),
                     "style": (s.get("art_style") or {}).get("name", ""), "practice": (s.get("practice") or {}).get("status", "")})
    return ok(studies=rows)


@router.get("/api/studies/{name}")
async def get_study(name: str):
    if not _name_ok(name):
        return fail("no such study", status=404)
    try:
        s = _load(name)
    except (OSError, ValueError) as err:
        return fail(f"study.json unreadable: {err}", status=500)
    if s is None:
        return fail("no such study", status=404)
    return ok(study=s)


@router.get("/api/studies/{name}/file")
async def study_file(name: str, path: str):
    """A picture or video inside the study folder - never another kind of file, never one outside it."""
    if not _name_ok(name) or ".." in path or ":" in path or path.startswith(("/", "\\")) or Path(path).suffix.lower() not in MEDIA_TYPES:
        return fail("not a picture or video of this study", status=404)
    root = (studies_root() / name).resolve()
    target = (root / path).resolve()
    if root not in target.parents or not target.is_file():
        return fail("not a picture or video of this study", status=404)
    return FileResponse(str(target), media_type=MEDIA_TYPES[target.suffix.lower()])


@router.get("/studies/", response_class=HTMLResponse)
@router.get("/studies", response_class=HTMLResponse)
async def studies_page():
    page = (STATIC / "study.html").read_text(encoding="utf-8")
    return HTMLResponse(page.replace("{{NAME}}", "").replace("{{TITLE}}", "Studies"))


@router.get("/studies/{name}", response_class=HTMLResponse)
async def study_page(name: str):
    if not _name_ok(name):
        return HTMLResponse("no such study", status_code=404)
    page = (STATIC / "study.html").read_text(encoding="utf-8")
    title = name
    try:
        title = (_load(name) or {}).get("title") or name
    except (OSError, ValueError):
        pass
    return HTMLResponse(page.replace("{{NAME}}", html.escape(name)).replace("{{TITLE}}", html.escape(title)))
