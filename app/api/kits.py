"""Ad-production kits: the review page and its JSON (app/mcp/kit.py).

GET  /kits/                         list of kits (HTML)
GET  /kits/{slug}                   the review page: every sheet / start frame / video of the kit with
                                    Approve / Redo / notes; marks are stored server-side (state.json) so the
                                    agent reads them with flow_kit(action='status') - nothing to paste.
GET  /api/kits                      {kits:[{slug,title,project8,updated,path}]}
GET  /api/kits/{slug}/state         everything the page shows (prompts, outputs, marks)
POST /api/kits/{slug}/marks         {stage, id, mark:'approve'|'redo'|'', note?, mediaId?} or {approve_unmarked: stage}
GET  /api/kits/{slug}/media/{id}    the local file of a media (thumb=1 -> a 512-px JPEG / poster frame)
GET  /api/kits/{slug}/file?path=... a picture or video inside the kit folder (a UGC kit's product photos)
GET  /api/kits/{slug}/frame/{id}    a UGC kit's frame given as a file in kit.py
GET  /api/kits/{slug}/ref/{key}     a UGC kit's reference picture (REFS '@key')
GET  /api/kits/{slug}/brolls         the b-roll track (broll/broll_page.json) + its marks, for the B-rolls tab
POST /api/kits/{slug}/brolls/marks   {kind: frame or video, id, mark, note?, mediaId?} -> broll/broll_marks.json
A UGC kit (kit.py CATEGORY='ugc') gets its own review page: static/ugc_review.html.
2026-10-26 UI rebuild: /kits/ and /kits/{slug} serve the one kit app (static/kit/, app/api/kit_ui.py); the pages above
stay at /kits/{slug}/classic. /api/kits/{slug}/media/<full id> is served from the folder index and the thumbnail cache.
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

from fastapi import APIRouter, Body
from fastapi.responses import FileResponse, HTMLResponse, Response

from app.api.helpers import fail, ok
from app.config import CFG
from app.mcp import backend, media as M
from app.mcp.kit import Kit, KitError, kit_dir, list_kits

router = APIRouter()


def _kit(slug: str) -> Kit:
    k = Kit(slug)
    if not k.exists():
        raise KitError(f"no kit '{slug}'")
    return k.load()


@router.get("/api/kits")
async def kits_list():
    return ok(kits=list_kits())


@router.get("/api/kits/{slug}/state")
async def kit_state(slug: str):
    try:
        k = _kit(slug)
        st = k.page_state()
    except KitError as err:
        return fail(str(err), status=404)
    if getattr(k, "category", "") == "ugc":
        from app.mcp.ugc import kick_checks
        try:
            kick_checks(k)          # new takes get their word checks while the page is open
        except Exception:  # noqa: BLE001 - the page never fails over a background check
            pass
    return ok(**st)


@router.post("/api/kits/{slug}/marks")
async def kit_marks(slug: str, body: dict = Body(...)):
    try:
        k = _kit(slug)
        if body.get("approve_unmarked"):
            stage = body["approve_unmarked"]
            if stage not in k.stages:
                return fail(f"stage must be one of {k.stages}", status=400)
            ids = k.approve_unmarked(stage)
            return ok(approved=ids, counts=k.status()["counts"])
        stage, cid = body.get("stage"), body.get("id")
        if stage not in k.stages or not cid:
            return fail("stage and id are required", status=400)
        rec = k.set_mark(stage, cid, body.get("mark") or "", body.get("note"), body.get("mediaId"))
        return ok(mark=rec, state=k.stage_state(stage, cid), counts=k.status()["counts"])
    except KitError as err:
        return fail(str(err), status=400)


MEDIA_ID_RE = re.compile(r"^(?:[0-9a-fA-F-]{6,36}|ANqv[A-Za-z0-9_-]{8,400})$")   # a Flow media id or a prefix of one - never a path
# newer Flow videos have long base64url names ("ANqvLO...", EL WK 41, 2026-10-28): the page showed them as "not on disk yet"
BROLL_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,23}$")


def _broll_marks_file(k: Kit) -> Path:
    return k.path / "broll" / "broll_marks.json"


def _broll_marks(k: Kit) -> dict:
    f = _broll_marks_file(k)
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    except (OSError, ValueError):
        return {}


@router.get("/api/kits/{slug}/brolls")
async def kit_brolls(slug: str):
    """The kit's b-roll track for the page's B-rolls tab: <kit>/broll/broll_page.json (written by the agent's b-roll
    tooling: every slot with its words, frame / video prompts and takes) plus the marks left on the page."""
    try:
        k = _kit(slug)
    except KitError as err:
        return fail(str(err), status=404)
    f = k.path / "broll" / "broll_page.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {"sections": [], "shots": []}
    except (OSError, ValueError) as err:
        return fail(f"broll_page.json unreadable: {err}", status=500)
    return ok(**data, marks=_broll_marks(k))


@router.post("/api/kits/{slug}/brolls/marks")
async def kit_broll_marks(slug: str, body: dict = Body(...)):
    """{kind: 'frame'|'video', id: 'B001', mark: 'approve'|'redo'|'', note?, mediaId?} -> <kit>/broll/broll_marks.json."""
    try:
        k = _kit(slug)
    except KitError as err:
        return fail(str(err), status=404)
    kind, bid, mark = body.get("kind"), str(body.get("id") or ""), body.get("mark") or ""
    if kind not in ("frame", "end", "video") or not BROLL_ID_RE.match(bid) or mark not in ("approve", "redo", ""):
        return fail("kind must be frame, end or video, id like B001 or H1-2, mark approve / redo / ''", status=400)
    mid = body.get("mediaId")
    if mid is not None and not MEDIA_ID_RE.match(str(mid)):
        return fail("mediaId must be a Flow media id", status=400)
    from app.logger import iso_now_z
    marks = _broll_marks(k)
    key, note = f"{kind}:{bid}", str(body.get("note") or "")[:4000]
    before = dict(marks.get(key) or {}) or None          # for <kit>/review_log.jsonl, the log every mark route writes
    if not mark and not note:
        marks.pop(key, None)
        rec = None
    else:
        rec = {"mark": mark, "note": note, "mediaId": mid, "at": iso_now_z(), "by": "page"}
        # a redo on a frame the user had approved erased which take they approved (EL WK 41 P1-B6, 2026-10-28: "redo this
        # one using the frame that i have slected"): keep the earlier approval with the new mark
        old = marks.get(key) or {}
        if not mid and old.get("mediaId"):
            rec["was"] = {k2: old[k2] for k2 in ("mark", "mediaId", "at") if old.get(k2)}
        marks[key] = rec
    f = _broll_marks_file(k)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(marks, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)
    try:                                       # every mark ever made, oldest first (the file above keeps only the latest)
        with open(f.with_name("broll_marks_log.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"key": key, **(rec or {"mark": "", "cleared": True, "at": iso_now_z()})}, ensure_ascii=False) + "\n")
    except OSError:
        pass
    from app.mcp.kit import log_review
    log_review(k.path, f"broll {key}", before, rec, by="page (old route)")
    return ok(mark=rec, marks=marks)


@router.get("/api/kits/{slug}/media/{media_id}")
async def kit_media(slug: str, media_id: str, thumb: int = 0):
    if not MEDIA_ID_RE.match(media_id or ""):
        return fail("media id must be a Flow media id (hex and dashes)", status=400)
    # fast path (2026-10-26 UI rebuild): a full media id is looked up in the folder index - no kit.py, no glob, no
    # ffprobe - and its thumbnail comes from the cache made once on disk (app/services/kit_thumbs.py)
    from app.services import kit_model as KM, kit_thumbs as T
    folder = KM.kit_folder(slug)
    if folder is not None and (len(media_id) == 36 or media_id.startswith("ANqv")):
        projects = T.kit_projects(folder)
        mid = media_id.lower()
        if thumb:
            p = await T.thumb_for(projects, mid)
            if p is not None:
                return Response(content=p.read_bytes(), media_type="image/webp", headers={"Cache-Control": "public, max-age=31536000, immutable"})
        else:
            loc = T.find(projects, mid)
            if loc is not None and loc.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
                from app.engine.media_tracker import media_is_video
                if any(media_is_video(pid, mid) for pid in projects[:1]):
                    loc = None                      # a picture saved for a video is its poster, not the clip
            if loc is not None:
                media_type = {".mp4": "video/mp4", ".webm": "video/webm", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                              ".webp": "image/webp"}.get(loc.suffix.lower(), "application/octet-stream")
                return FileResponse(str(loc), media_type=media_type, headers={"Cache-Control": "private, max-age=86400"})
    try:
        k = _kit(slug)
    except KitError as err:
        return fail(str(err), status=404)
    if not k.project:
        return fail("the kit has no Flow project yet", status=404)
    # the kit's videos may live in their own Flow project (broll_config "video_project", 2026-10-24 rebuild), and
    # earlier video projects still count ("extra_projects", a Google account change, 2026-10-25): looked up on disk
    r = None
    try:
        cfg = json.loads((Path(k.path) / "broll" / "broll_config.json").read_text(encoding="utf-8"))
        vp = cfg.get("video_project")
        xp = [p for p in cfg.get("extra_projects") or [] if isinstance(p, str)]
    except Exception:
        vp, xp = None, []
    for pid in [p for p in (k.project, vp, *xp) if p]:
        loc = backend.local_media(pid, media_id)
        if loc:
            r = {"ok": True, "path": str(loc)}
            break
    if r is None:
        r = await backend.ensure_local_media(vp or k.project, media_id, allow_browser=False)
        if not r.get("ok") and vp:
            r = await backend.ensure_local_media(k.project, media_id, allow_browser=False)
    if not r.get("ok"):
        from app.services import auto_download as AD
        st = AD.status_of(media_id)                # what the fetch made when the take finished said (2026-10-29)
        return fail(str(r.get("error") or AD.describe(st)), status=404, download=st)
    path = Path(r["path"])
    if thumb:
        try:
            if path.suffix.lower() in (".mp4", ".webm", ".mov"):
                fr = await M.frames(path, [0.3], 512, label=False)
                return Response(content=fr[0]["bytes"], media_type="image/jpeg")
            img = await M.image_jpeg(path, 512)
            return Response(content=img["bytes"], media_type="image/jpeg")
        except M.MediaToolError as err:
            return fail(str(err), status=500)
    media_type = {".mp4": "video/mp4", ".webm": "video/webm", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(str(path), media_type=media_type)


MEDIA_TYPES = {".mp4": "video/mp4", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}


def _plain_relative(path: str) -> bool:
    """A plain relative path: no drive, root, UNC prefix, ':' or '..' - checked before the file system is touched (on Windows
    resolving a UNC path would already reach out to that server)."""
    if not path or len(path) > 300 or "\x00" in path or ":" in path or path.startswith(("/", "\\")):
        return False
    return all(part not in ("", ".", "..") for part in re.split(r"[\\/]+", path))


@router.get("/api/kits/{slug}/file")
async def kit_file(slug: str, path: str):
    """A picture or video inside the kit folder (a UGC kit's product photos) - never another kind of file, never one outside."""
    if not _plain_relative(path) or Path(path).suffix.lower() not in MEDIA_TYPES:
        return fail("not a picture or video of this kit", status=404)
    try:
        k = _kit(slug)
    except KitError as err:
        return fail(str(err), status=404)
    root = k.path.resolve()
    target = (root / path).resolve()
    if root not in target.parents or not target.is_file():
        return fail("not a picture or video of this kit", status=404)
    return FileResponse(str(target), media_type=MEDIA_TYPES[target.suffix.lower()])


@router.get("/api/kits/{slug}/frame/{fid}")
async def kit_frame(slug: str, fid: str):
    """A frame given as a file in kit.py (AVATAR file=...), wherever kit.py says it is: the path comes from kit.py, never
    from the request."""
    try:
        k = _kit(slug)
    except KitError as err:
        return fail(str(err), status=404)
    a = (getattr(k, "avatars", None) or {}).get(fid) or {}
    if not a.get("file"):
        return fail("no frame file", status=404)
    target = k.file_path(a["file"])
    if target.suffix.lower() not in MEDIA_TYPES or not target.is_file():
        return fail("the frame file is missing", status=404)
    return FileResponse(str(target), media_type=MEDIA_TYPES[target.suffix.lower()])


@router.get("/api/kits/{slug}/ref/{key}")
async def kit_ref(slug: str, key: str):
    """A UGC kit's reference picture (REFS '@key' in kit.py): the path comes from kit.py, never from the request."""
    try:
        k = _kit(slug)
    except KitError as err:
        return fail(str(err), status=404)
    rel = (getattr(k, "refs", None) or {}).get("@" + key.lstrip("@"))
    if not rel:
        return fail("no such reference", status=404)
    target = k.file_path(rel)
    if target.suffix.lower() not in MEDIA_TYPES or not target.is_file():
        return fail("the reference file is missing", status=404)
    return FileResponse(str(target), media_type=MEDIA_TYPES[target.suffix.lower()])


# ---------------------------------------------------------------- pages
# 2026-10-26: /kits/ and /kits/<slug> are one app (static/kit/, docs/UI_ARCHITECTURE.md) for every category, including a
# kit folder that holds only analysis.md. The previous pages stay at /kits/<slug>/classic for a while.
KIT_APP = Path(__file__).resolve().parents[2] / "static" / "kit" / "index.html"


def _app_page() -> HTMLResponse:
    return HTMLResponse(KIT_APP.read_text(encoding="utf-8"), headers={"Cache-Control": "no-cache, must-revalidate"})


@router.get("/kits", response_class=HTMLResponse)
@router.get("/kits/", response_class=HTMLResponse)
async def kits_page():
    return _app_page()


@router.get("/kits/{slug}", response_class=HTMLResponse)
async def kit_page(slug: str):
    from app.services.kit_model import kit_folder
    if kit_folder(slug) is None:
        return HTMLResponse(PAGE_SHELL.replace("{{TITLE}}", "Kit").replace("{{BODY}}", f"<h1>Kit</h1><p class='muted'>no kit '{html.escape(slug)}'. <a href='/kits/'>All kits</a></p>").replace("{{SCRIPT}}", ""), status_code=404)
    return _app_page()


@router.get("/kits/{slug}/classic", response_class=HTMLResponse)
async def kit_page_classic(slug: str):
    try:
        k = _kit(slug)
    except KitError as err:
        return HTMLResponse(PAGE_SHELL.replace("{{TITLE}}", "Kit").replace("{{BODY}}", f"<h1>Kit</h1><p class='muted'>{html.escape(str(err))}</p>").replace("{{SCRIPT}}", ""), status_code=404)
    if getattr(k, "category", "") == "ugc":
        page = (Path(__file__).resolve().parents[2] / "static" / "ugc_review.html").read_text(encoding="utf-8")
        return HTMLResponse(page.replace("{{SLUG}}", html.escape(slug)).replace("{{TITLE}}", html.escape(k.state.get("title") or slug)))
    body = f"<div id='app' data-slug='{html.escape(slug)}'><h1>{html.escape(k.state.get('title') or slug)}</h1><p class='muted'>loading…</p></div>"
    return HTMLResponse(PAGE_SHELL.replace("{{TITLE}}", html.escape(k.state.get("title") or slug)).replace("{{BODY}}", body).replace("{{SCRIPT}}", PAGE_JS))


PAGE_SHELL = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{TITLE}} · FlowPilot kit</title>
<style>
:root{--bg:#f4f2ee;--surface:#fff;--line:#d9d4cb;--fg:#1b1a18;--muted:#6b645b;--accent:#b24e17;--ok:#2f7d4f;--redo:#b23a1a;--chip:#eee9e0}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#141311;--surface:#1d1b18;--line:#3a362f;--fg:#ece7e0;--muted:#a39b90;--accent:#f08a3c;--ok:#5fbf85;--redo:#f07a5a;--chip:#2a2723}}
:root[data-theme="dark"]{--bg:#141311;--surface:#1d1b18;--line:#3a362f;--fg:#ece7e0;--muted:#a39b90;--accent:#f08a3c;--ok:#5fbf85;--redo:#f07a5a;--chip:#2a2723}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,Segoe UI,Roboto,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:20px 16px 80px}h1{font-size:clamp(26px,4vw,40px);margin:8px 0 4px}h2{font-size:22px;margin:34px 0 10px}
.muted{color:var(--muted)}.bar{position:sticky;top:0;z-index:5;display:flex;gap:10px;flex-wrap:wrap;align-items:center;background:var(--bg);padding:10px 0;border-bottom:1px solid var(--line)}
.chip{background:var(--chip);border-radius:999px;padding:3px 10px;font-size:13px}button{font:inherit;border:1px solid var(--line);background:var(--surface);color:var(--fg);border-radius:8px;padding:6px 12px;cursor:pointer}
button.on-ok{background:var(--ok);color:#fff;border-color:var(--ok)}button.on-redo{background:var(--redo);color:#fff;border-color:var(--redo)}
.grid{display:grid;grid-template-columns:1fr;gap:16px}.stages{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px}.plan{background:var(--chip);border-radius:8px;padding:8px 12px;font-size:14px}.plan ol{margin:4px 0 0;padding-left:20px}.plan li{margin:3px 0}.plan b{color:var(--accent)}.styleblock{background:var(--surface);border:1px solid var(--line);border-left:4px solid var(--accent);border-radius:12px;padding:16px;margin-top:16px}.styleblock .refs{display:flex;gap:8px;overflow-x:auto;padding:6px 0}.styleblock .refs img{height:200px;border-radius:6px;cursor:zoom-in}.samples{display:grid;grid-template-columns:1fr;gap:16px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:12px;display:flex;flex-direction:column;gap:8px}
.card.sheet{grid-column:auto}.head{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}.id{font-weight:700;font-family:ui-monospace,Consolas,monospace}
.vo{font-style:italic}.media{position:relative;background:#000;border-radius:8px;overflow:hidden;display:flex;align-items:center;justify-content:center;min-height:120px}
.media img,.media video{max-width:100%;max-height:520px;display:block}.state{font-size:12px;color:var(--muted)}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}textarea{width:100%;font:inherit;font-size:13px;border:1px solid var(--line);border-radius:8px;padding:6px;background:var(--surface);color:var(--fg);min-height:34px}
details{font-size:13px}pre{white-space:pre-wrap;font:12px/1.5 ui-monospace,Consolas,monospace;background:var(--chip);padding:8px;border-radius:8px}
.alts{display:flex;gap:6px;flex-wrap:wrap}.alts img{height:64px;border-radius:6px;border:2px solid transparent;cursor:pointer}.alts img.chosen{border-color:var(--ok)}
.st-approved{outline:2px solid var(--ok)}.st-redo{outline:2px solid var(--redo)}ul.kits li{margin:6px 0}.note{font-size:13px;color:var(--redo)}
.lb{position:fixed;inset:0;background:rgba(0,0,0,.88);display:flex;align-items:center;justify-content:center;z-index:50;padding:16px}.lb img,.lb video{max-width:100%;max-height:100%}
</style></head><body><div class="wrap">{{BODY}}</div><script>{{SCRIPT}}</script></body></html>"""

PAGE_JS = r"""
(function(){
const app=document.getElementById('app'),slug=app.dataset.slug;let S=null,auto=null;
const h=(t,a,...k)=>{const e=document.createElement(t);for(const [key,v] of Object.entries(a||{})){if(key==='text')e.textContent=v;else if(key==='html')e.innerHTML=v;else if(key.startsWith('on'))e.addEventListener(key.slice(2),v);else if(v!=null)e.setAttribute(key,v)}for(const c of k.flat())if(c!=null)e.append(c);return e};
const api=(p,o)=>fetch(p,o).then(r=>r.json());
const mediaUrl=(id,thumb)=>`/api/kits/${slug}/media/${id}${thumb?'?thumb=1':''}`;
function lightbox(id,isVideo){const lb=h('div',{class:'lb',onclick:()=>lb.remove()});lb.append(isVideo?h('video',{src:mediaUrl(id),controls:'',autoplay:''}):h('img',{src:mediaUrl(id)}));document.body.append(lb)}
async function mark(stage,id,m,note,mediaId){const r=await api(`/api/kits/${slug}/marks`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({stage,id,mark:m,note,mediaId})});if(!r.success){alert(r.error);return}await load(false)}
function stageBlock(stage,id,st,outs,prompt,isVideo){
  const chosen=(S.marks[stage+':'+id]||{}).mediaId||(outs.length?outs[outs.length-1].mediaId:null);
  const box=h('div',{class:'media'});
  if(chosen){box.append(isVideo?h('video',{src:mediaUrl(chosen),controls:'',preload:'metadata',poster:mediaUrl(chosen,1)}):h('img',{src:mediaUrl(chosen,1),loading:'lazy',onclick:()=>lightbox(chosen,false)}))}
  else box.append(h('div',{class:'muted',text:st.state==='generating'?('generating '+(st.progress!=null?st.progress+'%':'')):st.state==='queued'?'queued':st.state==='failed'?('failed: '+((st.error||{}).code||'')+' → '+((st.error||{}).next||'')):'not generated yet'}));
  const alts=h('div',{class:'alts'});
  if(outs.length>1)for(const o of outs)alts.append(h('img',{src:mediaUrl(o.mediaId,1),title:'attempt '+o.attempt,class:o.mediaId===chosen?'chosen':'',onclick:()=>mark(stage,id,'approve',null,o.mediaId)}));
  const m=S.marks[stage+':'+id]||{};const can=outs.length>0;
  // a note alone is a comment: it keeps the mark the page SHOWS (approve, redo or none - a lapsed redo whose new take landed shows
  // none) and never turns into a redo by itself
  const shown=st.state==='approved'?'approve':st.state==='redo'?'redo':'';
  const ta=h('textarea',{placeholder:'note (what to change for a redo, or a comment)',onchange:e=>{mark(stage,id,shown,e.target.value,shown==='approve'?m.mediaId:undefined)}});ta.value=m.note||'';
  const take=st.state==='approved'?(st.approved_attempt||st.attempt):st.attempt;
  const label=stage+' · '+st.state+(take?' · take '+take:'')+(st.new_take?' · take '+st.new_take+' unreviewed':'')+(st.in_flight?' · take '+st.attempt+' '+st.in_flight:'')+(st.last_attempt_failed?' · retry failed':'');
  const row=h('div',{class:'row'},
    h('button',{class:st.state==='approved'?'on-ok':'',disabled:can?null:'',onclick:()=>mark(stage,id,st.state==='approved'?'':'approve',ta.value)},st.state==='approved'?'Approved':'Approve'),
    h('button',{class:st.state==='redo'?'on-redo':'',title:(st.state==='queued'||st.state==='generating')?'A take is still generating: the note is kept and the new take waits for your review':'',onclick:()=>mark(stage,id,st.state==='redo'?'':'redo',ta.value)},st.state==='redo'?'Redo requested':'Redo'),
    h('span',{class:'state',text:label}));
  const wrap=h('div',{class:'stage '+(st.state==='approved'?'st-approved':st.state==='redo'?'st-redo':'')},box,alts,row,ta);
  if(prompt)wrap.append(h('details',{},h('summary',{text:stage+' prompt'}),h('pre',{text:prompt})));
  if(m.note&&st.state!=='redo')wrap.append(h('div',{class:'note',text:'note: '+m.note}));
  return wrap}
function render(){
  const counts=[];for(const [stage,c] of Object.entries(S.counts||{}))counts.push(h('span',{class:'chip',text:stage+': '+Object.entries(c).map(([k,v])=>v+' '+k).join(', ')}));
  const redo=Object.entries(S.redo||{}).flatMap(([st,xs])=>xs.map(x=>st+' '+x.id+(x.note?' ('+x.note+')':'')));
  app.innerHTML='';
  app.append(h('h1',{text:S.title||slug}),h('p',{class:'muted',text:(S.brand||'')+' · kit '+slug+(S.project?' · Flow project '+S.project.slice(0,8):'')+' · '+(S.updatedAt||'')}));
  app.append(h('div',{class:'bar'},...counts,h('span',{style:'flex:1'}),
    h('button',{onclick:()=>load(true)},'Refresh'),
    h('button',{onclick:async()=>{await api(`/api/kits/${slug}/marks`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({approve_unmarked:'frame'})});load(false)}},'Approve all unmarked frames'),
    h('button',{onclick:async()=>{await api(`/api/kits/${slug}/marks`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({approve_unmarked:'video'})});load(false)}},'Approve all unmarked videos'),
    h('button',{onclick:e=>{navigator.clipboard.writeText(redo.length?'Redo: '+redo.join('; '):'All approved');e.target.textContent='Copied';setTimeout(()=>e.target.textContent='Copy redo list',1200)}},'Copy redo list')));
  if(redo.length)app.append(h('p',{class:'note',text:'Redo requested: '+redo.join('; ')}));
  const sheetCard=s=>h('div',{class:'card sheet'},h('div',{class:'head'},h('span',{class:'id',text:s.id}),h('span',{text:s.name||''}),h('span',{class:'muted',text:s.kind})),s.about?h('div',{class:'muted',text:s.about}):null,stageBlock('sheet',s.id,s.stage,s.outputs,s.prompt,false));
  const st=S.style;
  if(st){const b=h('div',{class:'styleblock'},h('div',{class:'muted',text:'ART STYLE'}),h('h2',{text:st.name||'',style:'margin:2px 0 8px'}));
    for(const para of [].concat(st.description||[]))b.append(h('p',{text:para}));
    if((st.traits||[]).length)b.append(h('div',{class:'row'},...st.traits.map(x=>h('span',{class:'chip',text:x}))));
    if((st.lighting||[]).length){const ul=h('ul');for(const [a,c] of st.lighting)ul.append(h('li',{html:'<b>'+esc(a)+'.</b> '+esc(c)}));b.append(h('h3',{text:'Light and colour by moment'}),ul)}
    if((st.references||[]).length){b.append(h('h3',{text:st.references_title||'Reference frames'}));const r=h('div',{class:'refs'});for(const f of st.references){const u=`/api/kits/${slug}/file?path=${encodeURIComponent(f)}`;r.append(h('img',{src:u,loading:'lazy',onclick:()=>{const lb=h('div',{class:'lb',onclick:()=>lb.remove()});lb.append(h('img',{src:u}));document.body.append(lb)}}))}b.append(r)}
    if(st.dna)b.append(h('details',{},h('summary',{text:'The style block sent to Google Flow with every picture'}),h('pre',{text:st.dna})));
    const samples=S.sheets.filter(s=>s.kind==='style');if(samples.length){b.append(h('h3',{text:'Style samples (generated)'}));const g=h('div',{class:'samples'});for(const s of samples)g.append(sheetCard(s));b.append(g)}
    app.append(b)}
  const chars=S.sheets.filter(s=>s.kind!=='style');
  if(chars.length){app.append(h('h2',{text:'Characters, close-ups and sheets'}));const g=h('div',{class:'grid'});for(const s of chars)g.append(sheetCard(s));app.append(g)}
  const hookIds=new Set(S.hooks.flatMap(x=>x.clips));
  const section=(title,clips,blurb)=>{if(!clips.length)return;app.append(h('h2',{text:title}));if(blurb)app.append(h('p',{class:'muted',text:blurb}));const g=h('div',{class:'grid'});for(const c of clips)g.append(clipCard(c));app.append(g)};
  for(const hk of S.hooks){section('Hook '+hk.id+' · '+(hk.line||''),hk.clips.map(id=>S.clips.find(c=>c.id===id)).filter(Boolean))}
  const body=S.clips.filter(c=>!hookIds.has(c.id));
  if(S.sections&&S.sections.length){for(const sec of S.sections){const ids=S.clips.map(c=>c.id);const a=ids.indexOf(sec.first),b=ids.indexOf(sec.last);section(sec.title,S.clips.slice(a,b+1).filter(c=>!hookIds.has(c.id)),sec.blurb)}
    const covered=new Set(S.sections.flatMap(sec=>{const ids=S.clips.map(c=>c.id);return ids.slice(ids.indexOf(sec.first),ids.indexOf(sec.last)+1)}));section('Other body clips',body.filter(c=>!covered.has(c.id)))}
  else section('Body',body);
  if(S.edit_spec.length){app.append(h('h2',{text:'Edit spec'}));const ul=h('ul');for(const [a,b] of S.edit_spec)ul.append(h('li',{html:'<b>'+esc(a)+'.</b> '+esc(b)}));app.append(ul)}
  if(S.compliance.length){app.append(h('h2',{text:'Compliance flags'}));const ul=h('ul');for(const x of S.compliance)ul.append(h('li',{text:x}));app.append(ul)}
  if((S.improvements||[]).length){app.append(h('h2',{text:'More accurate than the reference'}));const ul=h('ul');for(const [a,b] of S.improvements)ul.append(h('li',{html:'<b>'+esc(a)+'.</b> '+esc(b)}));app.append(ul)}
  const td=S.teardown||{};
  if((td.stats||[]).length||(td.rules||[]).length||(td.beats||[]).length){
    app.append(h('h2',{text:'Reference teardown'}));
    if((td.stats||[]).length)app.append(h('div',{class:'row'},...td.stats.map(([n,c])=>h('span',{class:'chip',text:n+' · '+c}))));
    if((td.rules||[]).length){const ul=h('ul');for(const [a,b] of td.rules)ul.append(h('li',{html:'<b>'+esc(a)+'.</b> '+esc(b)}));app.append(ul)}
    if((td.beats||[]).length){const t=h('table',{style:'border-collapse:collapse;font-size:13px;width:100%'});t.append(h('tr',{},...['Time','VO','On screen','Register'].map(x=>h('th',{text:x,style:'text-align:left;border-bottom:1px solid var(--line);padding:4px'}))));
      for(const b of td.beats)t.append(h('tr',{},...b.slice(0,4).map(x=>h('td',{text:x,style:'vertical-align:top;border-bottom:1px solid var(--line);padding:4px'}))));app.append(t)}
  }
}
const esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
function clipCard(c){
  const head=h('div',{class:'head'},h('span',{class:'id',text:c.id}),h('span',{class:'chip',text:(c.reg||'')+' · '+(c.seconds||'')+' s'+(c.realistic?' · realistic (credits)':'')}),c.hooks?h('span',{class:'muted',text:'hooks '+c.hooks.join(', ')}):null);
  const card=h('div',{class:'card'},head,h('div',{class:'vo',text:c.vo||''}),c.line_text?h('div',{class:'muted',text:'Line '+(c.line+1)+': '+c.line_text}):null,c.note?h('div',{class:'muted',text:c.note}):null);
  if(c.scene||(c.plan||[]).length){const p=h('div',{class:'plan'},h('div',{html:'<b>'+esc(c.scene||'How I will make this scene')+'</b>'}));if((c.plan||[]).length){const ol=h('ol');for(const x of c.plan)ol.append(Array.isArray(x)?h('li',{html:'<b>'+esc(x[0])+':</b> '+esc(x[1])}):h('li',{text:x}));p.append(ol)}card.append(p)}
  const stages=h('div',{class:'stages'});
  stages.append(stageBlock('frame',c.id,c.frame,c.frame_outputs,(c.prompts||{}).frame,false));
  if(c.end)stages.append(stageBlock('end',c.id,c.end,c.end_outputs||[],(c.prompts||{}).end,false));
  stages.append(stageBlock('video',c.id,c.video,c.video_outputs,(c.prompts||{}).video,true));
  card.append(stages);
  return card}
async function load(manual){
  const ae=document.activeElement;
  if(!manual&&ae&&ae.tagName==='TEXTAREA'&&app.contains(ae)){clearTimeout(auto);auto=setTimeout(()=>load(false),20000);return}   // never wipe a note being typed
  const r=await api(`/api/kits/${slug}/state`);if(!r.success){app.innerHTML='<p class="muted">'+esc(r.error)+'</p>';return}S=r;
  S.counts={};for(const st of ['sheet','frame','end','video']){const c={};const items=st==='sheet'?S.sheets.map(s=>s.stage):st==='end'?S.clips.filter(x=>x.end).map(x=>x.end):S.clips.map(x=>x[st]);for(const s of items)c[s.state]=(c[s.state]||0)+1;if(items.length)S.counts[st]=c}
  const y=window.scrollY;render();if(!manual)window.scrollTo(0,y);
  const busy=JSON.stringify(S.counts).match(/generating|queued/);clearTimeout(auto);if(busy)auto=setTimeout(()=>load(false),20000)}
load(true);
})();
"""
