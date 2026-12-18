"""The kit review app's API (docs/UI_ARCHITECTURE.md). The old routes in kits.py stay for the agent's tools.

GET  /api/kits/index                          every kit folder (kit.py or only analysis.md)
GET  /api/kits/{slug}/model?since=<rev>       the page model, or the items changed since <rev> ({same: true} if none)
GET  /api/kits/{slug}/analysis                "How I read this video": analysis.md rendered + analysis.json tiles
GET  /api/kits/{slug}/thumb/{mediaId}.webp    the cached thumbnail (made now if missing); immutable
GET  /api/kits/{slug}/thumbf/{frame|ref}/{key}  thumbnail of a kit file (a UGC frame given as a file, a reference picture)
POST /api/kits/{slug}/review/batch            {ops: [{ref, mark, note?, mediaId?, restore?}]} -> results with each previous mark
POST /api/kits/{slug}/requests                {type: 'videos_from_frames', items: [...], skipped: [...]} -> <kit>/requests/*.json
GET  /api/kits/{slug}/requests                the requests not done yet
POST /api/kits/{slug}/library                 {action: save|unsave, takes: [{key, part, mid}]} -> <dataDir>/library/<slug>/
GET  /api/kits/thumbs/status                  the thumbnail workers (queued, made, failed)
GET  /api/kits/{slug}/prompt_notes            <kit>/prompt_notes.json
POST /api/kits/{slug}/prompt_notes            {key: "<section>:<item>:<part>", edited_prompt?, comment?, prompt_was?} (both empty: removed)
GET  /api/kits/{slug}/instructions            <kit>/claude_instructions.md: the user's standing instructions to Claude
POST /api/kits/{slug}/instructions            {text} (the page autosaves)
GET  /api/kits/{slug}/scenes                  the kit's reference videos (<kit>/reference/videos.json, app/services/kit_scenes.py)
GET  /api/kits/{slug}/scenes/{vid}?since=rev  one video's SceneScope package, slimmed: scenes, timed words, source ({same: true})
GET  /api/kits/{slug}/scenes/{vid}/f/{path}   a clip, frame, thumbnail or sheet of that package (range requests)
GET  /api/kits/{slug}/scenes/{vid}/source     the source video (scenes of a package without preview clips play from it)
POST /api/kits/{slug}/scenes/{vid}/shots      {t} a screenshot of the source video at t (full resolution, ffmpeg) | {action: remove, id}
GET  /api/kits/{slug}/scenes/{vid}/shot/{name}  one screenshot (<kit>/reference/screenshots/<vid>/)
GET  /api/kits/{slug}/brollrefs?since=rev     reference/broll_refs.json with each ref's picture and clean copies
GET  /api/kits/{slug}/document?since=rev      the Document tab: the script, Claude's spans (document.json), the user's
                                              b-roll requests and the instructions (app/services/kit_document.py)
POST /api/kits/{slug}/document/requests       {action: add, s16, e16, quote, note} | {action: note|withdraw, id, note?}
                                              -> <kit>/requests/broll_requests.json
GET  /api/kits/{slug}/video?since=rev         the Video tab: every shot in script order on the voice-over (or its planned
                                              seconds), the script lines, the timed words, the waveform, the rendered cut
                                              (app/services/kit_video.py: broll/broll_page.json + video/edit.json)
GET  /api/kits/{slug}/video/f/{path}          the rendered cut / the voice-over (the kit's video/ folder; range requests)
POST /api/kits/{slug}/video/notes             a revision note on a clip -> <kit>/video/notes.json (add / edit / done / remove)
POST /api/kits/{slug}/video/edits             the user's edit decisions -> <kit>/video/edit_user.json (in points, speeds,
                                              moved cuts, covered clips)
GET  /api/kits/{slug}/kfile/{path}?thumb=1    a picture inside the kit folder (refs, frames named in document.json)
GET  /api/kits/{slug}/upscales                the 4K versions of image takes: done, running, refused (app/services/kit_4k.py)
POST /api/kits/{slug}/upscale                 {mid, item, part, take}: ask Flow for the 4K of one image take (free)
GET  /api/kits/{slug}/4k/{mid}                the 4K file (kept in <kit>/4k/)
POST /api/kits/{slug}/lines/override          the Audio track: {id, seconds?, lead?} for one line | {model: omni|veo} for the
                                              kit -> <kit>/line_overrides.json (app/mcp/ugc.py applies it over kit.py)
GET  /api/kit-settings/lead-ins               the lead-in choices of every kit ({leads: [{text, offset}]})
POST /api/kit-settings/lead-ins               {leads: [{text, offset?}] | ["text", ...]} -> <kits>/lead_ins.json
Prompt notes and instructions are for Claude to read and act on; the plan files are never touched from the page.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Body
from fastapi.responses import FileResponse, Response

from app.api.helpers import fail, ok
from app.logger import iso_now_z
from app.services import kit_4k as K4
from app.services import kit_document as KD
from app.services import kit_model as KM
from app.services import kit_scenes as KS
from app.services import kit_thumbs as T

router = APIRouter()


class _QuietMedia(logging.Filter):
    """No console line per thumbnail / media request: a page opening a kit asks for dozens of them at once, and every
    console print costs time on Windows (and blocks the server while the console is in QuickEdit selection)."""
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            path = str(record.args[2]) if isinstance(record.args, tuple) and len(record.args) > 2 else ""
        except Exception:  # noqa: BLE001
            return True
        return not (path.startswith("/api/kits/") and ("/thumb/" in path or "/media/" in path or "/model" in path or "/thumbf/" in path
                                                      or "/scenes" in path or "/document" in path or "/video" in path
                                                      or "/brollrefs" in path or "/upscales" in path or "/kfile/" in path or "/4k/" in path)
                    or path.startswith("/kit/"))


logging.getLogger("uvicorn.access").addFilter(_QuietMedia())

IMMUTABLE = {"Cache-Control": "public, max-age=31536000, immutable"}
# a Flow media id, or the long name Flow's grid shows some videos under ("ANqvLO...", its thumbnail token, 2026-10-28);
# case-insensitive: several routes lower-case the id first, like the folder index
MID_RE = re.compile(r"^(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|anqv[a-z0-9_-]{8,400})$", re.I)
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$")
BROLL_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,23}$")
STAGES_OK = ("avatar", "line", "sheet", "frame", "end", "video")
MARKS = ("approve", "redo", "")


def _folder(slug: str) -> Path | None:
    return KM.kit_folder(slug)


_warm_task = None


async def _warm_all() -> None:
    """Once per server start: build every kit's model in the background, so the thumbnail workers make every take's
    thumbnail before anyone opens that kit (a kit never opened before still shows its posters at once)."""
    import asyncio
    await asyncio.sleep(5)
    for k in KM.list_index():
        try:
            KM.model(k["slug"])
        except Exception:  # noqa: BLE001 - one broken kit never stops the others
            pass
        await asyncio.sleep(0.3)


def _warm() -> None:
    global _warm_task
    if _warm_task is None:
        import asyncio
        _warm_task = asyncio.get_running_loop().create_task(_warm_all())


@router.get("/api/kits/index")
async def kits_index():
    _warm()
    return ok(kits=KM.list_index())


@router.get("/api/kits/thumbs/status")
async def thumbs_status():
    return ok(**T.status())


@router.get("/api/kits/{slug}/model")
async def kit_model(slug: str, since: int | None = None):
    _warm()
    try:
        return ok(**KM.model(slug, since))
    except LookupError as err:
        return fail(str(err), status=404)


@router.get("/api/kits/{slug}/export")
async def kit_export(slug: str, save: int = 0):
    """Export a kit as a lightweight rollout-kit/1 JSON manifest with resolved disk paths (no media copied)."""
    from app.services import kit_export as KE
    try:
        data = KE.export_kit(slug, write_file=bool(save))
        return ok(**data)
    except LookupError as err:
        return fail(str(err), status=404)


@router.get("/api/kits/{slug}/analysis")
async def kit_analysis(slug: str):
    try:
        return ok(**KM.analysis(slug))
    except LookupError as err:
        return fail(str(err), status=404)


@router.get("/api/kits/{slug}/thumb/{name}")
async def kit_thumb(slug: str, name: str):
    mid = name[:-5] if name.endswith(".webp") else name
    if not MID_RE.match(mid):
        return fail("not a media id", status=400)
    mid = mid.lower()
    p = T.thumb_path(mid)
    if not p.exists():
        path = _folder(slug)
        if path is None:
            return fail(f"no kit '{slug}'", status=404)
        projects = T.kit_projects(path)
        p = await T.thumb_for(projects, mid)
        if p is None:
            # a take is saved the moment it is made (services/auto_download.py): wait a moment for that fetch, or start
            # one, and say why when the take still is not here (2026-10-29: a bare "not on disk yet" stayed forever)
            from app.services import auto_download as AD
            st = await AD.wait_for(projects, mid, wait_s=6.0)
            if st.get("state") == "done":
                p = await T.thumb_for(projects, mid)
            if p is None:
                return fail(AD.describe(st), status=404, download=st or None)
    try:
        data = p.read_bytes()                  # ~10-30 KB: one read beats a streamed file response (no thread hop)
    except OSError:
        return fail("thumbnail unreadable", status=500)
    return Response(content=data, media_type="image/webp", headers=IMMUTABLE)


@router.get("/api/kits/{slug}/thumbf/{kind}/{key}")
async def kit_file_thumb(slug: str, kind: str, key: str):
    """A kit file's thumbnail: the path comes from kit.py (AVATAR file=..., REFS), never from the request."""
    if kind not in ("frame", "ref") or not ID_RE.match(key or ""):
        return fail("unknown picture", status=404)
    from app.mcp.kit import Kit, KitError
    try:
        k = Kit(slug).load()
    except KitError as err:
        return fail(str(err), status=404)
    if kind == "frame":
        rel = ((getattr(k, "avatars", None) or {}).get(key) or {}).get("file")
    else:
        rel = (getattr(k, "refs", None) or {}).get("@" + key.lstrip("@"))
    if not rel:
        return fail("no such picture", status=404)
    target = k.file_path(rel)
    if not target.is_file() or target.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        return fail("the picture is missing", status=404)
    p = await T.file_thumb(target)
    if p is None:
        return FileResponse(str(target))
    return FileResponse(str(p), media_type="image/webp", headers={"Cache-Control": "private, max-age=300"})


# ---------------------------------------------------------------- Scenes: the reference videos' SceneScope packages
@router.get("/api/kits/{slug}/scenes")
async def kit_scenes(slug: str):
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    return ok(videos=KS.videos(path))


@router.get("/api/kits/{slug}/scenes/{vid}")
async def kit_scenes_package(slug: str, vid: str, since: str | None = None):
    path = _folder(slug)
    if path is None or not KS.ID_RE.match(vid or ""):
        return fail("no such video", status=404)
    if since is not None and KS.rev(path, vid) == since:
        return ok(same=True, rev=since)
    try:
        return ok(**KS.package(path, vid))
    except LookupError as err:
        return fail(str(err), status=404)


@router.get("/api/kits/{slug}/scenes/{vid}/source")
async def kit_scenes_source(slug: str, vid: str):
    path = _folder(slug)
    target = KS.source_path(path, vid) if path is not None and KS.ID_RE.match(vid or "") else None
    if target is None:
        return fail("the source video is not on disk", status=404)
    return FileResponse(str(target), media_type=KS.VIDEO_TYPES.get(target.suffix.lower(), "video/mp4"),
                        headers={"Cache-Control": "private, max-age=86400"})


@router.get("/api/kits/{slug}/scenes/{vid}/f/{rel:path}")
async def kit_scenes_file(slug: str, vid: str, rel: str, v: str | None = None):
    path = _folder(slug)
    target = KS.file_path(path, vid, rel) if path is not None and KS.ID_RE.match(vid or "") else None
    if target is None:
        return fail("not a file of this package", status=404)
    # ?v=<rev>: the package's revision, so a picture made again gets a new URL
    return FileResponse(str(target), media_type=KS.FILE_TYPES[target.suffix.lower()],
                        headers=IMMUTABLE if v else {"Cache-Control": "no-cache"})


@router.post("/api/kits/{slug}/scenes/{vid}/shots")
async def kit_scenes_shot(slug: str, vid: str, body: dict = Body(...)):
    """{t: seconds} -> a full-resolution screenshot of the source video at that frame; {action: 'remove', id} takes one
    off the page (the file moves to _removed/)."""
    import asyncio
    path = _folder(slug)
    if path is None or not KS.ID_RE.match(vid or ""):
        return fail("no such video", status=404)
    if body.get("action") == "remove":
        done = KS.remove_shot(path, vid, str(body.get("id") or ""))
        return ok(removed=done, shots=KS.shots(path, vid)) if done else fail("no such screenshot", status=404)
    try:
        t = float(body.get("t"))
    except (TypeError, ValueError):
        return fail("t (seconds) is required", status=400)
    try:
        rec = await asyncio.to_thread(KS.take_shot, path, vid, t)
    except LookupError as err:
        return fail(str(err), status=404)
    except Exception as err:  # noqa: BLE001 - 400, not 500: a 5xx makes the API middleware photograph Flow's tab
        return fail(str(err)[:400], status=400)
    return ok(shot=rec, shots=KS.shots(path, vid), folder=str(KS.shots_dir(path, vid)))


@router.get("/api/kits/{slug}/scenes/{vid}/shot/{name}")
async def kit_scenes_shot_file(slug: str, vid: str, name: str):
    path = _folder(slug)
    target = KS.shot_file(path, vid, name) if path is not None and KS.ID_RE.match(vid or "") else None
    if target is None:
        return fail("no such screenshot", status=404)
    return FileResponse(str(target), media_type="image/jpeg", headers=IMMUTABLE)   # a name is one frame: it never changes


@router.get("/api/kits/{slug}/brollrefs")
async def kit_broll_refs(slug: str, since: str | None = None):
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    d = KS.broll_refs(path, slug)
    if since is not None and since == d["rev"]:
        return ok(same=True, rev=since)
    return ok(**d)


# ---------------------------------------------------------------- the Timeline tab (2026-12-01, docs/TIMELINE_TAB.md)
@router.get("/api/kits/{slug}/timeline")
async def kit_timeline(slug: str, since: str | None = None):
    from app.services import kit_timeline as KT
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    if since is not None and KT.rev(path) == since:
        return ok(same=True, rev=since)
    return ok(**KT.build(path, slug))


@router.post("/api/kits/{slug}/timeline")
async def kit_timeline_change(slug: str, body: dict = Body(...)):
    """The user on the Timeline tab: a revision's status, a note on a revision, a new note at a moment of the cut."""
    from app.services import kit_timeline as KT
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    action = body.get("action")
    try:
        if action == "status":
            rec = KT.set_status(path, str(body.get("id") or ""), str(body.get("status") or ""))
        elif action == "note":
            rec = KT.add_note(path, str(body.get("id") or ""), str(body.get("text") or ""))
        elif action == "unnote":
            rec = KT.remove_note(path, str(body.get("id") or ""), str(body.get("note") or ""))
        elif action == "add":
            end = body.get("end")
            rec = KT.add_revision(path, float(body.get("t") or 0), str(body.get("text") or ""),
                                  float(end) if end not in (None, "") else None, body.get("version"))
        elif action == "withdraw":
            rec = KT.withdraw(path, str(body.get("id") or ""))
        else:
            return fail("action must be status, note, unnote, add or withdraw", status=400)
    except (TypeError, ValueError) as err:
        return fail(str(err), status=400)
    except LookupError as err:
        return fail(str(err), status=404)
    KM.invalidate(slug)
    return ok(record=rec, rev=KT.rev(path))


# ---------------------------------------------------------------- the Video tab (2026-12-12, docs/VIDEO_TAB.md)
@router.get("/api/kits/{slug}/video")
async def kit_video(slug: str, since: str | None = None):
    """The whole ad on its voice-over, clip by clip: broll/broll_page.json + video/edit.json (app/services/kit_video.py)."""
    from app.services import kit_video as KV
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    if since is not None and KV.rev(path) == since:
        return ok(same=True, rev=since)
    return ok(**KV.build(path, slug))


@router.post("/api/kits/{slug}/video/notes")
async def kit_video_notes(slug: str, body: dict = Body(...)):
    """A revision note on a clip of the Final edit: {action: add, clip, text, t?, tc?} | {action: edit|done|remove, id, ...}
    -> <kit>/video/notes.json, for Claude to read and act on."""
    from app.services import kit_video as KV
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    try:
        items = KV.note_action(path, body)
    except (TypeError, ValueError) as err:
        return fail(str(err), status=400)
    except LookupError as err:
        return fail(str(err), status=404)
    return ok(notes=items, rev=KV.rev(path), file=str(path / KV.NOTES))


@router.post("/api/kits/{slug}/video/edits")
async def kit_video_edits(slug: str, body: dict = Body(...)):
    """The user's edit decisions on the Final edit (in points, speeds, moved cuts, covered clips): {edits: {...}} ->
    <kit>/video/edit_user.json. Claude's files are never touched; the next render uses them."""
    from app.services import kit_video as KV
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    try:
        saved = KV.save_edits(path, body.get("edits") if isinstance(body, dict) else None)
    except (TypeError, ValueError) as err:
        return fail(str(err), status=400)
    return ok(edits=saved, rev=KV.rev(path), file=str(path / KV.USER_EDIT))


@router.get("/api/kits/{slug}/video/f/{rel:path}")
async def kit_video_file(slug: str, rel: str, v: str | None = None):
    """The rendered cut or the voice-over (the kit's video/ folder only; range requests)."""
    from app.services import kit_video as KV
    path = _folder(slug)
    target = KV.file_path(path, rel) if path is not None else None
    if target is None:
        return fail("not a file of this kit's video folder", status=404)
    return FileResponse(str(target), media_type=KV.VIDEO_TYPES[target.suffix.lower()],
                        headers=IMMUTABLE if v else {"Cache-Control": "no-cache"})


# ---------------------------------------------------------------- the Document tab (2026-10-27, docs/DOCUMENT_TAB.md)
@router.get("/api/kits/{slug}/document")
async def kit_document(slug: str, since: str | None = None):
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    if since is not None and KD.rev(path) == since:
        return ok(same=True, rev=since)
    return ok(**KD.build(path, slug))


@router.post("/api/kits/{slug}/document/requests")
async def kit_document_request(slug: str, body: dict = Body(...)):
    """The user's own b-roll requests on the script: add one (a selection and a note), change its note, withdraw it."""
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    action = body.get("action") or "add"
    try:
        if action == "add":
            note = str(body.get("note") or "").strip()
            if not note:
                return fail("write what the b-roll should show", status=400)
            rec = KD.add_request(path, int(body.get("s16")), int(body.get("e16")), str(body.get("quote") or ""), note)
        elif action in ("note", "withdraw"):
            rec = KD.change_request(path, str(body.get("id") or ""), note=str(body["note"]) if action == "note" else None,
                                    withdraw=action == "withdraw")
        else:
            return fail("action must be add, note or withdraw", status=400)
    except (TypeError, ValueError) as err:
        return fail(str(err), status=400)
    except LookupError as err:
        return fail(str(err), status=404)
    KM.invalidate(slug)
    return ok(request=rec, file=str(path / "requests" / "broll_requests.json"), rev=KD.rev(path))


@router.get("/api/kits/{slug}/kfile/{rel:path}")
async def kit_file(slug: str, rel: str, thumb: int = 0):
    """A picture inside the kit folder (a ref, a frame named in document.json): never another kind of file, never one
    outside the kit."""
    path = _folder(slug)
    target = KD.inside(path, rel) if path is not None else None
    if target is None or not target.is_file() or target.suffix.lower() not in KD.IMAGE_EXT:
        return fail("no such picture in this kit", status=404)
    if thumb:
        p = await T.file_thumb(target)
        if p is not None:
            return FileResponse(str(p), media_type="image/webp", headers={"Cache-Control": "private, max-age=300"})
    return FileResponse(str(target), headers={"Cache-Control": "private, max-age=60"})


# ---------------------------------------------------------------- 4K versions of image takes (2026-10-27)
@router.get("/api/kits/{slug}/upscales")
async def kit_upscales(slug: str):
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    return ok(upscales=K4.status(path, slug))


@router.post("/api/kits/{slug}/upscale")
async def kit_upscale(slug: str, body: dict = Body(...)):
    """Ask Google Flow for the 4K version of one image take (or reuse one FlowPilot already has). Free on this plan;
    nothing is generated. The answer comes back through GET /upscales."""
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    mid = str(body.get("mid") or "").lower()
    if not MID_RE.match(mid):
        return fail("mid must be a media id", status=400)
    meta = {k: str(body.get(k) or "")[:60] for k in ("item", "part", "take")}
    try:
        rec = await K4.request(path, slug, mid, meta)
    except ValueError as err:
        return fail(str(err), status=400)
    return ok(mid=mid, upscale=rec)


@router.get("/api/kits/{slug}/4k/{mid}")
async def kit_4k_file(slug: str, mid: str):
    path = _folder(slug)
    if path is None or not MID_RE.match(mid or ""):
        return fail("not a media id", status=400)
    p = K4.file_of(path, mid.lower())
    if p is None:
        return fail("no 4K version of this take yet", status=404)
    return FileResponse(str(p), headers={"Cache-Control": "private, max-age=86400"})


# ---------------------------------------------------------------- marks, several at once
def _clean_broll_rec(rec) -> dict | None:
    if not isinstance(rec, dict):
        return None
    out = {}
    if rec.get("mark") in MARKS:
        out["mark"] = rec["mark"]
    for k in ("note", "at", "by", "answered"):
        if isinstance(rec.get(k), str):
            out[k] = rec[k][:4000]
    mid = rec.get("mediaId")
    out["mediaId"] = mid if isinstance(mid, str) and MID_RE.match(mid) else None
    return out if (out.get("mark") or out.get("note") or out.get("answered")) else None


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


@router.post("/api/kits/{slug}/review/batch")
async def review_batch(slug: str, body: dict = Body(...)):
    """Marks for several parts in one call (the page's multi-select, its undo). Each op:
    {ref: {api: broll, kind, id} | {api: kit, stage, id} | {api: generic, section, id, part},
     mark: approve|redo|'', note?: str (absent = keep the note), mediaId?, restore?: <previous record or null>}.
    Each result carries the record it replaced (`prev`), so the page can undo."""
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    ops = body.get("ops")
    if not isinstance(ops, list) or not ops or len(ops) > 500:
        return fail("ops must be a list of 1-500 mark operations", status=400)
    results: list[dict] = []
    bfile = path / "broll" / "broll_marks.json"
    gfile = path / "review_marks.json"
    bmarks = gmarks = None
    kit = None
    # every write keeps the approval it replaces (`was`) and is appended to <kit>/review_log.jsonl (2026-10-29: a redo
    # click replaced the record and the approved take was gone, with no history)
    from app.mcp.kit import kept_approval, log_review
    for op in ops:
        ref = op.get("ref") or {}
        api = ref.get("api")
        mark = op.get("mark") or ""
        restoring = "restore" in op
        mid = op.get("mediaId")
        if mark not in MARKS or (mid is not None and not (isinstance(mid, str) and MID_RE.match(mid))):
            results.append({"ok": False, "error": "mark must be approve, redo or '', mediaId a media id"})
            continue
        note = op.get("note")
        if note is not None:
            note = str(note)[:4000]
        try:
            if api == "broll":
                kind, bid = ref.get("kind"), str(ref.get("id") or "")
                if kind not in ("frame", "end", "video") or not BROLL_ID_RE.match(bid):
                    raise ValueError("b-roll kind must be frame, end or video, id like B001 or H1-2")
                if bmarks is None:
                    bmarks = json.loads(bfile.read_text(encoding="utf-8")) if bfile.is_file() else {}
                key = f"{kind}:{bid}"
                prev = bmarks.get(key)
                if restoring:
                    rec = _clean_broll_rec(op.get("restore"))
                else:
                    keep_note = (prev or {}).get("note", "") if note is None else note
                    if mark == "approve" and note is None:
                        keep_note = ""                       # an approval answers the note, as on the old page
                    rec = {"mark": mark, "note": keep_note, "mediaId": mid, "at": iso_now_z(), "by": "page"}
                    if not mark and not keep_note:
                        rec = None
                    elif kept_approval(prev, rec):
                        rec["was"] = kept_approval(prev, rec)
                if rec is None:
                    bmarks.pop(key, None)
                else:
                    bmarks[key] = rec
                log_review(path, f"broll {key}", prev, rec, by="page" if not restoring else "page undo")
                results.append({"ok": True, "prev": prev, "rec": rec})
            elif api == "kit":
                stage, cid = ref.get("stage"), str(ref.get("id") or "")
                if stage not in STAGES_OK or not cid:
                    raise ValueError("stage and id are required")
                if kit is None:
                    from app.mcp.kit import Kit
                    kit = Kit(slug).load()
                    kit.mark_by = "page"                          # set_mark keeps `was` and writes the review log
                prev = (kit.state.get("marks") or {}).get(f"{stage}:{cid}")
                prev = dict(prev) if prev else None
                if restoring:
                    r = op.get("restore") or {}
                    rec = kit.set_mark(stage, cid, r.get("mark") or "", r.get("note") or "", r.get("mediaId"))
                else:
                    rec = kit.set_mark(stage, cid, mark, note, mid)
                results.append({"ok": True, "prev": prev, "rec": rec})
            elif api == "generic":
                sec, iid, part = str(ref.get("section") or ""), str(ref.get("id") or ""), str(ref.get("part") or "")
                if not (ID_RE.match(sec) and ID_RE.match(iid) and ID_RE.match(part)):
                    raise ValueError("section, id and part are required")
                if gmarks is None:
                    gmarks = json.loads(gfile.read_text(encoding="utf-8")) if gfile.is_file() else {}
                key = f"{sec}:{iid}:{part}"
                prev = gmarks.get(key)
                rec = _clean_broll_rec(op.get("restore")) if restoring else (
                    {"mark": mark, "note": (prev or {}).get("note", "") if note is None else note, "mediaId": mid, "at": iso_now_z(), "by": "page"})
                if rec is None or (not rec.get("mark") and not rec.get("note")):
                    gmarks.pop(key, None)
                    rec = None
                else:
                    if not restoring and kept_approval(prev, rec):
                        rec["was"] = kept_approval(prev, rec)
                    gmarks[key] = rec
                log_review(path, f"{sec}:{iid}:{part}", prev, rec, by="page" if not restoring else "page undo")
                results.append({"ok": True, "prev": prev, "rec": rec})
            else:
                raise ValueError("ref.api must be broll, kit or generic")
        except Exception as err:  # noqa: BLE001 - one bad op never drops the others
            results.append({"ok": False, "error": str(err)[:300]})
    if bmarks is not None:
        _write_json(bfile, bmarks)
    if gmarks is not None:
        _write_json(gfile, gmarks)
    KM.invalidate(slug)
    return ok(results=results, done=sum(1 for r in results if r.get("ok")))


# ---------------------------------------------------------------- requests the agent picks up
REQUEST_TYPES = ("videos_from_frames",)


@router.post("/api/kits/{slug}/requests")
async def kit_request(slug: str, body: dict = Body(...)):
    """'Make videos from both frames': the page writes what was asked; the agent makes it (the page never calls Flow)."""
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    typ = body.get("type")
    items = body.get("items")
    if typ not in REQUEST_TYPES or not isinstance(items, list) or not items or len(items) > 500:
        return fail(f"type must be one of {REQUEST_TYPES} with 1-500 items", status=400)
    clean = []
    for it in items:
        key = str(it.get("key") or "")
        if not isinstance(it, dict) or "/" not in key:
            return fail("every item needs its key (section/id)", status=400)
        model_item = KM.item_of(slug, key) or {}
        frames = []
        for f in it.get("frames") or []:
            mid = str(f.get("mid") or "")
            if not MID_RE.match(mid) or f.get("part") not in ("frame", "end", "image"):
                return fail("frames must be {part: frame|end, mid: <media id>}", status=400)
            part = next((p for p in model_item.get("parts") or [] if p.get("kind") == f["part"]), {})
            take = next((t for t in part.get("takes") or [] if t.get("mid") == mid), {})
            frames.append({"part": f["part"], "mediaId": mid, "take": take.get("n")})
        starts = [f for f in frames if f["part"] in ("frame", "image")]
        ends = [f for f in frames if f["part"] == "end"]
        video = next((p for p in model_item.get("parts") or [] if p.get("kind") == "video"), {})
        clean.append({"key": key, "id": model_item.get("id") or key.split("/", 1)[1], "section": key.split("/", 1)[0],
                      "words": model_item.get("words"), "starts": starts, "ends": ends,
                      "mode": "start_end" if starts and ends else "per_take",
                      "videos": len(starts) * (len(ends) or 1) if ends else len(starts),
                      "video_prompt": video.get("prompt") or ""})
    now = datetime.now()
    rec = {"type": typ, "status": "new", "kit": slug, "created": iso_now_z(), "by": "page",
           "how": ("per_take: one video from each start frame listed; start_end: one video from each start frame "
                   "with its end frame. Use the item's video prompt. Set status to 'done' (or 'refused' + why) when handled."),
           "items": clean, "skipped": [s for s in body.get("skipped") or [] if isinstance(s, dict)][:500]}
    out = path / "requests" / f"{now:%Y%m%d-%H%M%S}-{typ.replace('_', '-')}.json"
    _write_json(out, rec)
    KM.invalidate(slug)
    return ok(file=str(out), items=len(clean), videos=sum(c["videos"] for c in clean))


@router.get("/api/kits/{slug}/requests")
async def kit_requests(slug: str):
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    out = []
    for f in sorted((path / "requests").glob("*.json")) if (path / "requests").is_dir() else []:
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(r, list):                      # requests/broll_requests.json: the Document tab's b-roll requests
            new = [q for q in r if isinstance(q, dict) and (q.get("status") or "new") == "new"]
            out.append({"file": f.name, "type": "broll_requests", "status": "new" if new else "done", "created": None,
                        "items": len(new)})
            continue
        if not isinstance(r, dict):
            continue
        out.append({"file": f.name, "type": r.get("type"), "status": r.get("status", "new"), "created": r.get("created"),
                    "items": len(r.get("items") or [])})
    return ok(requests=out)


# ---------------------------------------------------------------- the library (takes saved for later ads)
def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", s)[:60]


@router.post("/api/kits/{slug}/library")
async def kit_library(slug: str, body: dict = Body(...)):
    """save: copy each take + a JSON note (kit, item, part, prompt, words) into <dataDir>/library/<slug>/;
    unsave: move them to <dataDir>/library/<slug>/_removed/ (nothing is deleted)."""
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    action, takes = body.get("action"), body.get("takes")
    if action not in ("save", "unsave") or not isinstance(takes, list) or not takes or len(takes) > 500:
        return fail("action must be save or unsave, takes a list of {key, part, mid}", status=400)
    lib = KM.library_dir(slug)
    lib.mkdir(parents=True, exist_ok=True)
    idx_file = lib / "index.json"
    try:
        idx = json.loads(idx_file.read_text(encoding="utf-8")) if idx_file.is_file() else {}
    except (OSError, ValueError):
        idx = {}
    projects = T.kit_projects(path)
    kit_title = (KM.model(slug).get("kit") or {}).get("title")
    results = []
    for t in takes:
        mid = str((t or {}).get("mid") or "").lower()
        key = str((t or {}).get("key") or "")
        if not MID_RE.match(mid):
            results.append({"mid": mid, "ok": False, "error": "not a media id"})
            continue
        if action == "unsave":
            rec = idx.pop(mid, None)
            if rec:
                gone = lib / "_removed"
                gone.mkdir(exist_ok=True)
                for name in (rec.get("file"), rec.get("note")):
                    if name and (lib / name).exists():
                        shutil.move(str(lib / name), str(gone / name))
            results.append({"mid": mid, "ok": True})
            continue
        if mid in idx:
            results.append({"mid": mid, "ok": True, "already": True})
            continue
        item = KM.item_of(slug, key) or {}
        part = next((p for p in item.get("parts") or [] if p.get("kind") == t.get("part")), None) \
            or next((p for p in item.get("parts") or [] if any(x.get("mid") == mid for x in p.get("takes") or [])), {})
        take = next((x for x in part.get("takes") or [] if x.get("mid") == mid), {})
        src = T.find(projects, mid, video_first=part.get("media") != "image")
        if src is None:
            from app.services import auto_download as AD
            st = await AD.wait_for(projects, mid, wait_s=20.0)      # fetched by its signed URL now, if Flow still has it
            src = T.find(projects, mid, video_first=part.get("media") != "image") if st.get("state") == "done" else None
        if src is None:
            results.append({"mid": mid, "ok": False, "error": f"{AD.describe(st)} - save it again in a minute"})
            continue
        stem = _safe(f"{item.get('id') or 'take'}_{part.get('kind') or 'take'}_{take.get('n') or ''}_{mid[:8]}")
        shutil.copy2(src, lib / f"{stem}{src.suffix.lower()}")
        note = {"source_kit": slug, "kit_title": kit_title, "item": item.get("id"), "section": item.get("section"),
                "part": part.get("kind"), "part_label": part.get("label"), "take": take.get("n"), "mediaId": mid,
                "prompt": part.get("prompt"), "words": item.get("words"), "idea": item.get("idea"),
                "file": f"{stem}{src.suffix.lower()}", "source_file": str(src), "saved_at": iso_now_z(), "by": "page"}
        (lib / f"{stem}.json").write_text(json.dumps(note, ensure_ascii=False, indent=1), encoding="utf-8")
        idx[mid] = {"file": note["file"], "note": f"{stem}.json", "item": item.get("id"), "part": part.get("kind"), "at": note["saved_at"]}
        results.append({"mid": mid, "ok": True})
    _write_json(idx_file, idx)
    KM.invalidate(slug)
    return ok(results=results, done=sum(1 for r in results if r["ok"]), folder=str(lib))


# ---------------------------------------------------------------- prompt notes and standing instructions (2026-10-26)
PNOTE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}:[A-Za-z0-9][A-Za-z0-9_.-]{0,60}:[a-z]{1,12}$")


@router.get("/api/kits/{slug}/prompt_notes")
async def prompt_notes_get(slug: str):
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    f = path / "prompt_notes.json"
    try:
        return ok(notes=json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {})
    except (OSError, ValueError) as err:
        return fail(f"prompt_notes.json unreadable: {err}", status=500)


@router.post("/api/kits/{slug}/prompt_notes")
async def prompt_notes_set(slug: str, body: dict = Body(...)):
    """An edited prompt and/or a comment on one part's prompt (a prompt not used yet counts: the planned video prompt).
    -> <kit>/prompt_notes.json {key: {edited_prompt, comment, at, status: "new", by, prompt_was}}. Claude reads it and acts;
    the plan files are never changed from the page."""
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    key = str(body.get("key") or "")
    if not PNOTE_KEY_RE.match(key):
        return fail("key must be <section>:<item>:<part>", status=400)
    edited = str(body.get("edited_prompt") or "").strip()[:8000]
    comment = str(body.get("comment") or "").strip()[:8000]
    f = path / "prompt_notes.json"
    try:
        notes = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    except (OSError, ValueError):
        notes = {}
    prev = notes.get(key)
    if not edited and not comment:
        notes.pop(key, None)
        rec = None
    else:
        rec = {"edited_prompt": edited or None, "comment": comment or None, "at": iso_now_z(), "status": "new", "by": "page",
               "prompt_was": str(body.get("prompt_was") or "")[:8000] or None}
        notes[key] = rec
    _write_json(f, notes)
    KM.invalidate(slug)
    return ok(note=rec, prev=prev)


@router.get("/api/kits/{slug}/instructions")
async def instructions_get(slug: str):
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    f = path / "claude_instructions.md"
    if not f.is_file():
        return ok(text="", at=None)
    return ok(text=f.read_text(encoding="utf-8", errors="replace"), at=int(f.stat().st_mtime))


@router.post("/api/kits/{slug}/instructions")
async def instructions_set(slug: str, body: dict = Body(...)):
    """The user's standing instructions to Claude for this kit's next generations (autosaved by the page)."""
    path = _folder(slug)
    if path is None:
        return fail(f"no kit '{slug}'", status=404)
    text = str(body.get("text") or "")
    if len(text) > 50000:
        return fail("instructions are limited to 50,000 characters", status=400)
    f = path / "claude_instructions.md"
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(f)
    return ok(at=int(f.stat().st_mtime), chars=len(text))



# ---------------------------------------------------------------- the Audio track (2026-10-28)
_override_locks: dict[str, asyncio.Lock] = {}


def _line_numbers(k, lid: str) -> dict:
    from app.mcp import ugc
    ln = k.lines[lid]
    sec = k._secs(lid)
    model = k.model_of(lid)
    ov = (k.overrides.get("lines") or {}).get(lid) or {}
    return {"id": lid, "seconds": sec, "lead": ln.get("lead") or "", "model": model,
            "modelKey": "omni" if "omni" in model.lower() else "veo", "secondsAllowed": list(ugc.seconds_allowed(model)),
            "secondsOk": sec in ugc.seconds_allowed(model),
            "wordCount": ugc.script_words(ln.get("lead")) + ugc.script_words(ln.get("text")),
            "wps": ugc.wps(ln.get("lead"), ln.get("text"), sec) if sec else None, "pace": ugc.pace(k.said(lid), sec) if sec else None,
            "changed": bool(ov.get("seconds") is not None or ov.get("lead") is not None) or None, "snappedFrom": ov.get("was")}


@router.post("/api/kits/{slug}/lines/override")
async def lines_override(slug: str, body: dict = Body(...)):
    """The Audio track's switches. {id, seconds?, lead?}: one line's length or lead-in. {model: 'omni' | 'veo'}: the line
    model of the whole kit (a line that sets model= in kit.py keeps its own). Saved in <kit>/line_overrides.json - kit.py
    is never rewritten - and used by every later render, validate, plan and flow_generate of the kit. A line set back to
    what kit.py says loses its override. Switching to Veo snaps lines over 8 s to 8 s (Veo makes 4, 6 or 8 s) and remembers
    {was: 12}; switching back to Omni (Omni 1.2 Flash, 3 to 15 s since 2026-12-11) restores them."""
    from app.mcp import ugc
    from app.mcp.kit import Kit, KitError
    path = _folder(slug)
    if path is None or not (path / "kit.py").exists():
        return fail(f"no kit '{slug}'", status=404)
    lock = _override_locks.setdefault(slug, asyncio.Lock())
    async with lock:
        try:
            k = Kit(slug).load()
        except KitError as err:
            return fail(f"kit.py: {err}", status=409)
        if getattr(k, "category", "") != "ugc" or not getattr(k, "line_ids", None):
            return fail("this kit has no avatar lines", status=400)
        d = ugc.read_overrides(path)
        lines = d.setdefault("lines", {})
        if "model" in body:
            key = str(body.get("model") or "").lower()
            if key not in ugc.LINE_MODEL_KEYS:
                return fail("model must be 'omni' or 'veo'", status=400)
            d["line_model"] = ugc.LINE_MODEL_KEYS[key]
            snapped, restored = [], []
            for lid in k.line_ids:
                if k.kit_lines[lid].get("model"):          # kit.py names this line's model: it keeps it
                    continue
                o = dict(lines.get(lid) or {})
                if key == "veo":
                    try:
                        cur = int(o.get("seconds") or k.kit_lines[lid].get("seconds"))
                    except (TypeError, ValueError):
                        continue
                    if cur not in ugc.VEO_SECONDS:
                        o.update(seconds=max(x for x in ugc.VEO_SECONDS if x <= cur) if cur > min(ugc.VEO_SECONDS) else min(ugc.VEO_SECONDS), was=cur)
                        snapped.append(lid)
                elif o.get("was") is not None:
                    o["seconds"] = o.pop("was")
                    restored.append(lid)
                if o.get("seconds") is not None and str(o["seconds"]) == str(k.kit_lines[lid].get("seconds")) and not o.get("was"):
                    o.pop("seconds")
                if o:
                    lines[lid] = o
                else:
                    lines.pop(lid, None)
            ugc.write_overrides(path, d)
            KM.invalidate(slug)
            k = Kit(slug).load()
            return ok(lineModel=key, lineModelName=d["line_model"], snapped=snapped, restored=restored,
                      lines=[_line_numbers(k, lid) for lid in k.line_ids])
        lid = str(body.get("id") or "")
        if lid not in k.lines:
            return fail(f"no line '{lid}' in this kit", status=404)
        o = dict(lines.get(lid) or {})
        kit_ln = k.kit_lines[lid]
        if "seconds" in body:
            try:
                sec = int(body["seconds"])
            except (TypeError, ValueError):
                return fail("seconds must be a number", status=400)
            allowed = ugc.seconds_allowed(k.model_of(lid))
            if sec not in allowed:
                from app.engine.settings import lengths_text
                return fail(f"{k.model_of(lid)} makes {lengths_text(allowed)} s clips", status=400)
            o.pop("was", None)
            if str(sec) == str(kit_ln.get("seconds")):
                o.pop("seconds", None)
            else:
                o["seconds"] = sec
        if "lead" in body:
            lead = str(body.get("lead") or "").strip()
            known = [r["text"] for r in ugc.lead_ins()]
            if lead and lead not in known and lead != (kit_ln.get("lead") or ""):
                return fail(f"'{lead}' is not one of the lead-ins ({', '.join(known)}); add it in Settings first", status=400)
            if lead == (kit_ln.get("lead") or ""):
                o.pop("lead", None)
            else:
                o["lead"] = lead
        if o:
            lines[lid] = o
        else:
            lines.pop(lid, None)
        ugc.write_overrides(path, d)
        KM.invalidate(slug)
        k = Kit(slug).load()
        return ok(line=_line_numbers(k, lid))


@router.get("/api/kit-settings/lead-ins")
async def lead_ins_get():
    from app.mcp import ugc
    return ok(leads=ugc.lead_ins(), custom=ugc.lead_ins_file().exists())


@router.post("/api/kit-settings/lead-ins")
async def lead_ins_set(body: dict = Body(...)):
    """The lead-in words a line can start with (every kit): clicking a line's lead-in on the Audio track cycles through
    them. offset (seconds) is only the fallback cut when a take's words cannot be read."""
    from app.mcp import ugc
    from app.mcp.kit import _atomic_write
    rows = body.get("leads")
    if not isinstance(rows, list):
        return fail("leads must be a list", status=400)
    out, seen = [], set()
    for r in rows:
        text = (r.get("text") if isinstance(r, dict) else r)
        text = str(text or "").strip()
        if not text:
            continue
        if len(text) > 60:
            return fail(f"'{text[:30]}...' is longer than 60 characters", status=400)
        if text.lower() in seen:
            continue
        seen.add(text.lower())
        off = r.get("offset") if isinstance(r, dict) else None
        if off is not None:
            try:
                off = round(float(off), 2)
            except (TypeError, ValueError):
                return fail(f"offset of '{text}' must be a number of seconds", status=400)
        out.append({"text": text, "offset": off if off is not None else ugc.lead_offset(text) if text in ugc.LEAD_OFFSET else None})
    if not out:
        return fail("keep at least one lead-in", status=400)
    if len(out) > 12:
        return fail("12 lead-ins at most", status=400)
    _atomic_write(ugc.lead_ins_file(), {"leads": out, "updatedAt": iso_now_z()})
    return ok(leads=ugc.lead_ins())
