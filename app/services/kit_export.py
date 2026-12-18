"""Export a FlowPilot kit as a lightweight, self-contained JSON manifest (`rollout-kit/1`)
with verified absolute disk paths — zero media files are copied.

Used by:
  - `GET /api/kits/{slug}/export` (optional `?save=1` writes `<kit>/rollout_kit.json`)
  - `tools/export_rollout_kits.py` (batch exports every kit + `kits/rollout_index.json`)
  - RollOut's native kit importer (`src/plugins/production/kit/importFlowPilotKit.ts`)
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from app.config import CFG
from app.logger import iso_now_z
from app.services import kit_document as KD
from app.services import kit_model as KM
from app.services import kit_scenes as KS
from app.services import kit_thumbs as T
from app.services import kit_timeline as KT
from app.services import kit_video as KV

SCHEMA = "rollout-kit/1"
INDEX_SCHEMA = "rollout-index/1"
UNIVERSAL_VIEWS = {"document", "timeline", "video", "scenes"}
VIDEO_EXTS = (".mp4", ".mov", ".webm", ".m4v", ".mkv")
AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def _posix(p: Path | str | None) -> str | None:
    if not p:
        return None
    try:
        return Path(p).resolve().as_posix()
    except OSError:
        return str(p).replace("\\", "/")


def _read_json(p: Path, default: Any):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(p: Path, data: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def _media_kind_from_path(path: str | None, fallback: str = "image") -> str:
    if not path:
        return fallback
    low = path.lower()
    if low.endswith(VIDEO_EXTS):
        return "video"
    if low.endswith(AUDIO_EXTS):
        return "audio"
    if low.endswith(IMAGE_EXTS):
        return "image"
    return fallback


def _guess_ref_role(name: str) -> str:
    low = name.lower()
    if re.search(r"bottle|product|label|pack|jar|box|tin|dropper|kit|device|serum|oil", low):
        return "product"
    if re.search(r"sheet|owner|avatar|cast|dog|person|woman|man|girl|boy|doctor|char|face|speaker|barber", low):
        return "cast"
    if re.search(r"room|kitchen|place|location|set|house|shop|clinic|studio|street|bg|backdrop", low):
        return "place"
    if re.search(r"master|start|hero|anchor", low):
        return "master"
    return "style"


class GlobalMediaIndex:
    """Optional fallback lookup across every `<dataDir>/projects/*/media` folder."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir or CFG.dataDir)
        self._built = False
        self._by_stem: dict[str, list[Path]] = {}

    def _build(self) -> None:
        if self._built:
            return
        self._built = True
        projs = self.data_dir / "projects"
        if not projs.is_dir():
            return
        try:
            with os.scandir(projs) as it:
                for de in it:
                    if not de.is_dir():
                        continue
                    mdir = Path(de.path) / "media"
                    if not mdir.is_dir():
                        continue
                    try:
                        with os.scandir(mdir) as mit:
                            for f in mit:
                                try:
                                    if not f.is_file() or f.stat().st_size <= 0:
                                        continue
                                except OSError:
                                    continue
                                stem, _, _ext = f.name.rpartition(".")
                                if stem:
                                    self._by_stem.setdefault(stem.lower(), []).append(Path(f.path))
                    except OSError:
                        continue
        except OSError:
            pass

    def find(self, mid: str, *, video_first: bool = True) -> Path | None:
        self._build()
        cands = self._by_stem.get(mid.lower())
        if not cands:
            return None
        vids = [p for p in cands if p.name.lower().endswith(VIDEO_EXTS)]
        pics = [p for p in cands if p.name.lower().endswith(IMAGE_EXTS)]
        pick = (vids or pics) if video_first else (pics or vids)
        return pick[0] if pick else cands[0]


def _resolve_mid(
    projects: list[str],
    mid: str | None,
    *,
    video_first: bool = True,
    global_idx: GlobalMediaIndex | None = None,
) -> tuple[str | None, str | None, bool]:
    """Return (absPath, thumbPath, exists) for a Flow media id."""
    if not mid:
        return None, None, False
    m = str(mid).strip().lower()
    p = T.find(projects, m, video_first=video_first)
    if p is None and global_idx is not None:
        p = global_idx.find(m, video_first=video_first)
    tp = T.thumb_path(m)
    thumb = _posix(tp) if tp.is_file() else _posix(T.find_poster(projects, m))
    if p is not None and p.is_file():
        return _posix(p), thumb, True
    return None, thumb, False


def _resolve_kit_path(kit_dir: Path, raw: str | None) -> tuple[str | None, bool]:
    if not raw:
        return None, False
    s = str(raw).strip()
    if not s:
        return None, False
    p = Path(s)
    if not p.is_absolute():
        p = kit_dir / s
    exists = p.is_file()
    return _posix(p), exists


def _load_kit_extras(slug: str, kit_dir: Path) -> tuple[dict[str, Path], list[dict], str | None]:
    """Best-effort read of kit.py avatar local files, REFS, and performance direction."""
    avatar_files: dict[str, Path] = {}
    refs: list[dict] = []
    direction: str | None = None
    if not (kit_dir / "kit.py").is_file():
        return avatar_files, refs, direction
    try:
        from app.mcp.kit import Kit
        k = Kit(slug).load()
        st = k.page_state()
        direction = st.get("direction") if isinstance(st.get("direction"), str) else None
        for a in st.get("avatars") or []:
            if isinstance(a, dict) and a.get("id") and a.get("file"):
                try:
                    fp = k.file_path(a["file"])
                    avatar_files[str(a["id"])] = fp
                except Exception:  # noqa: BLE001
                    pass
        for r in st.get("references") or []:
            if not isinstance(r, dict):
                continue
            key = str(r.get("key") or r.get("flow_name") or "").strip()
            rel = str(r.get("file") or "").strip()
            if not key and not rel:
                continue
            abs_p = None
            exists = False
            if rel:
                try:
                    fp = k.file_path(rel)
                    abs_p = _posix(fp)
                    exists = fp.is_file()
                except Exception:  # noqa: BLE001
                    abs_p, exists = _resolve_kit_path(kit_dir, rel)
            rid = re.sub(r"[^A-Za-z0-9_.-]+", "_", (key or Path(rel).stem).lstrip("@")) or "ref"
            refs.append({
                "id": rid,
                "name": str(r.get("flow_name") or key or rid),
                "role": _guess_ref_role(f"{key} {r.get('flow_name') or ''} {rel}"),
                "relPath": rel or None,
                "absPath": abs_p,
                "exists": exists,
                "inFlow": bool(r.get("in_flow")),
                "source": "kit.py",
            })
    except Exception:  # noqa: BLE001
        pass
    return avatar_files, refs, direction


def export_kit(slug: str, *, write_file: bool = False, global_idx: GlobalMediaIndex | None = None) -> dict[str, Any]:
    """Build (and optionally write) `<kit>/rollout_kit.json`."""
    kit_dir = KM.kit_folder(slug)
    if kit_dir is None:
        raise LookupError(f"no kit '{slug}'")

    model = KM.build(slug, kick=False)
    kmeta = model["kit"]
    projects = T.kit_projects(kit_dir)
    if global_idx is None:
        global_idx = GlobalMediaIndex()
    avatar_files, kit_refs, direction = _load_kit_extras(slug, kit_dir)

    seen_media: dict[str, bool] = {}

    def track(key: str, exists: bool) -> None:
        if key:
            seen_media[key] = seen_media.get(key, False) or exists

    # ── 1. Analysis ──────────────────────────────────────────────────────────
    an_md_path = kit_dir / "analysis.md"
    an_json_path = kit_dir / "analysis.json"
    an_md = an_md_path.read_text(encoding="utf-8", errors="replace") if an_md_path.is_file() else ""
    an_meta = _read_json(an_json_path, {}) if an_json_path.is_file() else {}
    if not isinstance(an_meta, dict):
        an_meta = {}
    takeaway = ""
    if an_md:
        m = re.search(r"\*\*Takeaway\.?\*\*\s*(.+?)(?:\n\s*\n|$)", an_md, re.S)
        if m:
            takeaway = re.sub(r"\s+", " ", m.group(1)).strip()
    analysis = {
        "exists": an_md_path.is_file() or an_json_path.is_file(),
        "title": an_meta.get("title") or kmeta.get("title") or slug,
        "takeaway": takeaway,
        "markdown": an_md,
        "tiles": [t for t in (an_meta.get("tiles") or []) if isinstance(t, dict)][:16],
        "status": an_meta.get("status"),
    }

    # ── 2. Document ──────────────────────────────────────────────────────────
    doc_raw = KD.build(kit_dir, slug)

    def resolve_pic(pic: dict) -> dict:
        out: dict[str, Any] = {k: pic.get(k) for k in ("id", "label", "note", "kind") if pic.get(k) is not None}
        if pic.get("kind") == "file" and pic.get("path"):
            ap, ex = _resolve_kit_path(kit_dir, pic["path"])
            out.update({"relPath": pic["path"], "absPath": ap, "exists": ex})
        elif pic.get("kind") == "media" and pic.get("media"):
            ap, tp, ex = _resolve_mid(projects, pic["media"], video_first=False, global_idx=global_idx)
            out.update({"mediaId": pic["media"], "absPath": ap, "thumbPath": tp, "exists": ex})
        else:
            out["exists"] = False
            if pic.get("path"):
                out["relPath"] = pic["path"]
            if pic.get("media"):
                out["mediaId"] = pic["media"]
        cl = pic.get("clean")
        if isinstance(cl, dict):
            if cl.get("path"):
                cap, cex = _resolve_kit_path(kit_dir, cl["path"])
                if cex:
                    out["cleanAbsPath"] = cap
            elif cl.get("media"):
                cap, _, cex = _resolve_mid(projects, cl["media"], video_first=False, global_idx=global_idx)
                if cex:
                    out["cleanAbsPath"] = cap
        return out

    spans = []
    for sp in doc_raw.get("spans") or []:
        rec = {
            "id": sp.get("id") or "",
            "quote": sp.get("quote") or "",
            "kind": sp.get("kind") or "broll",
            "status": sp.get("status") or "idea",
            "title": sp.get("title") or "",
            "thinking": sp.get("thinking") or "",
            "placed": bool(sp.get("placed")),
            "refs": [resolve_pic(r) for r in (sp.get("refs") or []) if isinstance(r, dict)],
            "frames": [resolve_pic(f) for f in (sp.get("frames") or []) if isinstance(f, dict)],
        }
        for k in ("start", "end", "section", "line", "item", "scene"):
            if sp.get(k) is not None:
                rec[k] = sp[k]
        spans.append(rec)

    sf_rel = doc_raw.get("scriptFile")
    sf_abs, _ = _resolve_kit_path(kit_dir, sf_rel) if sf_rel else (None, False)
    document = {
        "hasDocument": bool(doc_raw.get("hasDocument")),
        "scriptFile": sf_rel,
        "scriptPath": sf_abs,
        "script": doc_raw.get("script") or "",
        "updated": doc_raw.get("updated"),
        "statusNote": doc_raw.get("statusNote") or "",
        "sourceNote": doc_raw.get("sourceNote") or "",
        "instructions": (doc_raw.get("instructions") or {}).get("text") or "",
        "spans": spans,
        "requests": doc_raw.get("requests") or [],
        "problems": doc_raw.get("problems") or [],
    }

    # ── 3. Review sections & takes ───────────────────────────────────────────
    items_map = model.get("items") or {}
    sections = []
    total_items = 0
    for sec in model.get("sections") or []:
        if sec.get("view") in UNIVERSAL_VIEWS:
            continue
        sec_items = []
        for key in sec.get("items") or []:
            it = items_map.get(key)
            if not isinstance(it, dict):
                continue
            total_items += 1
            parts_out = []
            for p in it.get("parts") or []:
                pmedia = str(p.get("media") or "image")
                vf = pmedia == "video"
                takes_out = []
                for tk in p.get("takes") or []:
                    mid = tk.get("mid")
                    fref = tk.get("file")
                    abs_p: str | None = None
                    thumb_p: str | None = None
                    ex = False
                    if mid:
                        abs_p, thumb_p, ex = _resolve_mid(projects, mid, video_first=vf, global_idx=global_idx)
                        track(f"mid:{mid.lower()}", ex)
                    elif isinstance(fref, str) and fref.startswith("frame:"):
                        aid = fref.split(":", 1)[1]
                        fp = avatar_files.get(aid)
                        if fp is not None:
                            abs_p = _posix(fp)
                            ex = fp.is_file()
                            track(f"file:{abs_p}", ex)
                    elif isinstance(fref, str) and fref:
                        abs_p, ex = _resolve_kit_path(kit_dir, fref)
                        track(f"file:{abs_p or fref}", ex)
                    takes_out.append({
                        "mid": mid,
                        "n": int(tk.get("n") or 1),
                        "kind": _media_kind_from_path(abs_p, "video" if vf else "image"),
                        "absPath": abs_p,
                        "thumbPath": thumb_p,
                        "exists": ex,
                        **{k: bool(tk[k]) for k in ("picked", "approved", "isNew", "saved") if tk.get(k)},
                        **({"attempt": tk["attempt"]} if tk.get("attempt") is not None else {}),
                        **({"check": tk["check"]} if tk.get("check") else {}),
                    })
                parts_out.append({
                    "kind": str(p.get("kind") or "image"),
                    "label": str(p.get("label") or p.get("kind") or "Part"),
                    "media": pmedia,
                    "state": str(p.get("state") or "missing"),
                    "statusText": str(p.get("statusText") or ""),
                    "prompt": str(p.get("prompt") or ""),
                    "refs": [str(x) for x in (p.get("refs") or []) if x],
                    **({"note": p["note"]} if p.get("note") else {}),
                    **({"answer": p["answer"]} if p.get("answer") else {}),
                    **({"pnote": p["pnote"]} if isinstance(p.get("pnote"), dict) else {}),
                    **({"shown": p["shown"]} if p.get("shown") else {}),
                    "takes": takes_out,
                })
            sec_items.append({
                "id": str(it.get("id") or ""),
                "group": str(it.get("group") or ""),
                "title": str(it.get("title") or it.get("id") or ""),
                "lead": str(it.get("lead") or ""),
                "words": str(it.get("words") or ""),
                "idea": str(it.get("idea") or ""),
                "sub": str(it.get("sub") or ""),
                **({"seconds": it["seconds"]} if isinstance(it.get("seconds"), (int, float)) else {}),
                **({"model": it["model"]} if it.get("model") else {}),
                "status": str(it.get("status") or "none"),
                "statusLabel": str(it.get("statusLabel") or ""),
                **({"kindNote": it["kindNote"]} if it.get("kindNote") else {}),
                "tags": [str(t) for t in (it.get("tags") or []) if t],
                "notes": [{"icon": str(n.get("icon") or "info"), "text": str(n.get("text") or "")}
                          for n in (it.get("notes") or []) if isinstance(n, dict) and n.get("text")],
                "parts": parts_out,
            })
        sections.append({
            "id": str(sec.get("id") or ""),
            "label": str(sec.get("label") or sec.get("id") or ""),
            "rowKind": str(sec.get("rowKind") or "broll"),
            "sub": str(sec.get("sub") or ""),
            **({"lineModel": sec["lineModelName"]} if sec.get("lineModelName") else {}),
            **({"direction": (sec.get("intro") or {}).get("text")} if (sec.get("intro") or {}).get("text") else {}),
            "groups": [{"id": str(g.get("id") or ""), "label": str(g.get("label") or g.get("id") or ""), "note": str(g.get("note") or "")}
                       for g in (sec.get("groups") or []) if isinstance(g, dict)],
            "items": sec_items,
        })

    # ── 4. Final edit ────────────────────────────────────────────────────────
    vid_raw = KV.build(kit_dir, slug)
    edit_raw = _read_json(kit_dir / KV.EDIT, {}) if (kit_dir / KV.EDIT).is_file() else {}
    if not isinstance(edit_raw, dict):
        edit_raw = {}
    edit_shots_by_id = {str(s["id"]): s for s in (edit_raw.get("shots") or []) if isinstance(s, dict) and s.get("id")}
    fe_shots = []
    for sh in vid_raw.get("shots") or []:
        sid = str(sh.get("id") or "")
        raw_tm = edit_shots_by_id.get(sid) or {}
        v_abs = f_abs = e_abs = thumb_p = None
        if raw_tm.get("file"):
            v_abs, ex = _resolve_kit_path(kit_dir, raw_tm["file"])
            if not ex:
                v_abs = None
            if raw_tm.get("poster"):
                thumb_p, _ = _resolve_kit_path(kit_dir, raw_tm["poster"])
        elif isinstance(sh.get("video"), dict) and sh["video"].get("mid"):
            v_abs, thumb_p, _ = _resolve_mid(projects, sh["video"]["mid"], video_first=True, global_idx=global_idx)
        if isinstance(sh.get("frame"), dict) and sh["frame"].get("mid"):
            f_abs, ftp, _ = _resolve_mid(projects, sh["frame"]["mid"], video_first=False, global_idx=global_idx)
            thumb_p = thumb_p or ftp
        if isinstance(sh.get("end"), dict) and sh["end"].get("mid"):
            e_abs, _, _ = _resolve_mid(projects, sh["end"]["mid"], video_first=False, global_idx=global_idx)
        fe_shots.append({
            "id": sid,
            "section": str(sh.get("section") or ""),
            "words": str(sh.get("words") or ""),
            "idea": str(sh.get("idea") or ""),
            "t0": float(sh.get("t0") or 0.0),
            "t1": float(sh.get("t1") or 0.0),
            "seconds": float(sh.get("seconds") or 0.0),
            "state": str(sh.get("state") or "planned"),
            "track": str(sh.get("track") or "main"),
            **({"change": True} if sh.get("change") else {}),
            **({"blank": True} if sh.get("blank") else {}),
            **({"reuse": sh["reuse"]} if sh.get("reuse") else {}),
            **({"srcIn": sh["srcIn"]} if sh.get("srcIn") is not None else {}),
            **({"videoAbsPath": v_abs} if v_abs else {}),
            **({"frameAbsPath": f_abs} if f_abs else {}),
            **({"endAbsPath": e_abs} if e_abs else {}),
            **({"thumbPath": thumb_p} if thumb_p else {}),
        })
    cut_info = vid_raw.get("cut") if isinstance(vid_raw.get("cut"), dict) else {}
    cut_file = cut_info.get("file") or (edit_raw.get("cut") or {}).get("file") if isinstance(edit_raw.get("cut"), dict) else cut_info.get("file")
    cut_abs, cut_exists = _resolve_kit_path(kit_dir, cut_file) if cut_file else (None, False)
    ext_cut = vid_raw.get("externalCut")
    ext_cut_abs, ext_cut_exists = _resolve_kit_path(kit_dir, ext_cut) if ext_cut else (None, False)
    voice = vid_raw.get("voice") if isinstance(vid_raw.get("voice"), dict) else None
    if voice and voice.get("tight"):
        va, vex = _resolve_kit_path(kit_dir, voice["tight"])
        voice = {**voice, "tightAbsPath": va, "tightExists": vex}
    final_edit = {
        "timing": vid_raw.get("timing") or "plan",
        "status": vid_raw.get("status") or "not_completed_here",
        "notCompletedHere": bool(vid_raw.get("notCompletedHere")),
        "statusNote": vid_raw.get("statusNote") or "",
        "externalCut": ext_cut_abs,
        "externalCutExists": ext_cut_exists,
        "duration": float(vid_raw.get("duration") or 0.0),
        "speed": float(vid_raw.get("speed") or 1.04),
        "voice": voice,
        "cutFile": cut_file,
        "cutAbsPath": cut_abs,
        "cutExists": cut_exists,
        "sections": vid_raw.get("sections") or [],
        "lines": [{"n": l.get("n"), "text": l.get("text") or "", **({"t0": l["t0"]} if l.get("t0") is not None else {}),
                   **({"t1": l["t1"]} if l.get("t1") is not None else {})}
                  for l in (vid_raw.get("lines") or []) if isinstance(l, dict)],
        "shots": fe_shots,
        "notes": vid_raw.get("notes") or [],
        "counts": vid_raw.get("counts") or {},
    }

    # ── 5. Timeline / Revisions ──────────────────────────────────────────────
    tl_raw = KT.build(kit_dir, slug)
    tl_versions = []
    for v in tl_raw.get("versions") or []:
        if not isinstance(v, dict):
            continue
        vp, vex = _resolve_kit_path(kit_dir, v.get("video")) if v.get("video") else (None, False)
        tl_versions.append({
            "id": str(v.get("id") or ""),
            "label": str(v.get("label") or v.get("id") or ""),
            "role": v.get("role"),
            "date": v.get("date"),
            "duration": v.get("duration"),
            "video": v.get("video"),
            "absPath": vp,
            "exists": vex,
        })
    timeline = {
        "title": tl_raw.get("title") or slug,
        "sub": tl_raw.get("sub") or "",
        "hasRevisions": bool(tl_raw.get("hasRevisions")),
        "notCompletedHere": bool(tl_raw.get("notCompletedHere")),
        "statusNote": tl_raw.get("statusNote") or "",
        "timesOn": tl_raw.get("times_on"),
        "rounds": tl_raw.get("rounds") or [],
        "versions": tl_versions,
        "revisions": [{
            "id": str(r.get("id") or ""),
            "n": r.get("n"),
            "round": r.get("round"),
            "scope": r.get("scope"),
            "t": r.get("t"),
            "label": r.get("label"),
            "text": r.get("text") or "",
            "did": r.get("did"),
            "status": r.get("status") or "todo",
            "by": r.get("by") or "client",
            "notes": [{"text": str(n.get("text") or ""), "by": str(n.get("by") or "")}
                      for n in (r.get("notes") or []) if isinstance(n, dict) and n.get("text")],
        } for r in (tl_raw.get("revisions") or []) if isinstance(r, dict)],
        "counts": tl_raw.get("counts") or {},
    }

    # ── 6. Scenes (SceneScope packages + b-roll refs) ────────────────────────
    sc_vids = []
    total_scenes = 0
    for v in KS.videos(kit_dir):
        vid = v["id"]
        pkg_dir = Path(v["package"])
        src_p = KS.source_path(kit_dir, vid) if v.get("status") == "ready" else None
        slim_scenes = []
        if v.get("status") == "ready":
            try:
                pkg = KS.package(kit_dir, vid)
                for s in pkg.get("scenes") or []:
                    poster_rel = s.get("poster_thumb") or s.get("poster")
                    poster_abs = _posix(pkg_dir / poster_rel) if poster_rel and (pkg_dir / poster_rel).is_file() else None
                    slim_scenes.append({
                        "n": s.get("n"),
                        "start": s.get("start"),
                        "end": s.get("end"),
                        "duration": s.get("duration"),
                        "kind": s.get("kind"),
                        "label": s.get("label"),
                        "text": s.get("text") or "",
                        "description": s.get("description") or "",
                        **({"posterAbsPath": poster_abs} if poster_abs else {}),
                    })
                total_scenes += len(slim_scenes)
            except Exception:  # noqa: BLE001
                pass
        sc_vids.append({
            "id": vid,
            "title": v.get("title") or vid,
            "role": v.get("role") or "reference",
            "label": v.get("label") or vid,
            "status": v.get("status") or "missing",
            "packageDir": _posix(pkg_dir),
            "packageExists": pkg_dir.is_dir(),
            "sourceVideo": _posix(src_p) if src_p else None,
            "sourceExists": bool(src_p and src_p.is_file()),
            "duration": v.get("duration"),
            "width": v.get("width"),
            "height": v.get("height"),
            "sceneCount": v.get("scenes") or len(slim_scenes),
            "scenes": slim_scenes,
        })
    brefs_raw = KS.broll_refs(kit_dir, slug)
    brefs_out = []
    for r in brefs_raw.get("refs") or []:
        ap, ex = _resolve_kit_path(kit_dir, r.get("path")) if r.get("path") else (None, False)
        brefs_out.append({
            "id": str(r.get("id") or ""),
            "vid": r.get("vid"),
            "scene": r.get("scene"),
            "family": r.get("family"),
            "shows": r.get("shows"),
            "words": r.get("words"),
            "forOurLine": r.get("for_our_line"),
            "absPath": ap,
            "exists": ex,
        })
    scenes = {
        "hasVideos": bool(sc_vids),
        "error": KS.videos_error(kit_dir),
        "videos": sc_vids,
        "brollRefs": brefs_out,
    }

    # ── 7. References (deduplicated) ─────────────────────────────────────────
    refs_by_id: dict[str, dict] = {}
    for r in kit_refs:
        refs_by_id.setdefault(r["id"], r)
    for aid, fp in avatar_files.items():
        rid = re.sub(r"[^A-Za-z0-9_.-]+", "_", f"avatar_{aid}")
        refs_by_id.setdefault(rid, {
            "id": rid, "name": aid, "role": "cast",
            "absPath": _posix(fp), "exists": fp.is_file(), "inFlow": True, "source": "avatar",
        })
    for br in brefs_out:
        if br.get("absPath"):
            rid = re.sub(r"[^A-Za-z0-9_.-]+", "_", f"ref_{br['id']}")
            refs_by_id.setdefault(rid, {
                "id": rid, "name": br["id"], "role": "style",
                "absPath": br["absPath"], "exists": br["exists"], "inFlow": False, "source": "broll_refs",
            })
    references = list(refs_by_id.values())

    # ── 8. External sources ──────────────────────────────────────────────────
    ext_map: dict[str, dict] = {}
    kit_root_low = (_posix(kit_dir) or "").lower().rstrip("/") + "/"

    def add_ext(kind: str, label: str, raw_path: str | None, note: str = "") -> None:
        if not raw_path:
            return
        p = Path(raw_path)
        ap = _posix(p)
        if not ap:
            return
        key = ap.lower()
        if key in ext_map:
            return
        ext_map[key] = {"kind": kind, "label": label, "path": ap, "exists": p.exists(), "note": note}

    ext_json = _read_json(kit_dir / "external_sources.json", []) if (kit_dir / "external_sources.json").is_file() else []
    if isinstance(ext_json, dict):
        ext_json = ext_json.get("sources") or []
    for item in ext_json if isinstance(ext_json, list) else []:
        if isinstance(item, dict) and item.get("path"):
            add_ext(str(item.get("kind") or "folder"), str(item.get("label") or Path(str(item["path"])).name),
                    str(item["path"]), str(item.get("note") or ""))
    for v in sc_vids:
        pd = v.get("packageDir") or ""
        if pd and not pd.lower().startswith(kit_root_low):
            add_ext("scenescope", v.get("title") or v["id"], pd, f"Reference ({v.get('role')}) SceneScope package")
        sv = v.get("sourceVideo") or ""
        if sv and not sv.lower().startswith(kit_root_low):
            add_ext("reference_video", f"{v.get('title') or v['id']} (video)", sv, "Source reference video")
    if ext_cut_abs and not ext_cut_abs.lower().startswith(kit_root_low):
        add_ext("final_cut", Path(ext_cut_abs).name, ext_cut_abs, "External final edit / delivered cut")
    external_sources = list(ext_map.values())

    # ── 9. Prompt notes ──────────────────────────────────────────────────────
    pnotes = _read_json(kit_dir / "prompt_notes.json", {}) if (kit_dir / "prompt_notes.json").is_file() else {}
    if not isinstance(pnotes, dict):
        pnotes = {}

    resolved_media = sum(1 for v in seen_media.values() if v)
    missing_media = sum(1 for v in seen_media.values() if not v)
    is_practice = slug.startswith(("prac", "t15-"))

    payload: dict[str, Any] = {
        "schema": SCHEMA,
        "exportedAt": iso_now_z(),
        "slug": slug,
        "title": str(kmeta.get("title") or slug),
        "brand": kmeta.get("brand"),
        "category": str(kmeta.get("category") or ""),
        "categoryLabel": str(kmeta.get("categoryLabel") or ""),
        "aspect": str(kmeta.get("aspect") or "9:16"),
        "isPractice": is_practice,
        "kitDir": _posix(kit_dir),
        "dataDir": _posix(CFG.dataDir),
        "flowProjects": projects,
        "direction": direction,
        "kitError": kmeta.get("error"),
        "analysis": analysis,
        "document": document,
        "sections": sections,
        "references": references,
        "finalEdit": final_edit,
        "timeline": timeline,
        "scenes": scenes,
        "externalSources": external_sources,
        "promptNotes": pnotes,
        "stats": {
            "totalMedia": len(seen_media),
            "resolvedMedia": resolved_media,
            "missingMedia": missing_media,
            "sectionCount": len(sections),
            "itemCount": total_items,
            "spanCount": len(spans),
            "revisionCount": len(timeline["revisions"]),
            "sceneVideoCount": len(sc_vids),
            "totalScenes": total_scenes,
            "missingExternal": sum(1 for e in external_sources if not e["exists"]),
        },
    }

    if write_file:
        _write_json(kit_dir / "rollout_kit.json", payload)
    return payload


def export_all(*, slugs: list[str] | None = None, write_index: bool = True) -> dict[str, Any]:
    """Export every kit (or given slugs) to `<kit>/rollout_kit.json` and update `kits/rollout_index.json`."""
    idx_list = KM.list_index()
    if slugs:
        want = set(slugs)
        idx_list = [k for k in idx_list if k["slug"] in want]
    gidx = GlobalMediaIndex()
    entries = []
    errors = []
    for k in idx_list:
        slug = k["slug"]
        try:
            data = export_kit(slug, write_file=True, global_idx=gidx)
            kit_dir = KM.kit_folder(slug)
            st = data["stats"]
            entries.append({
                "slug": slug,
                "title": data["title"],
                "brand": data.get("brand"),
                "category": data["category"],
                "categoryLabel": data["categoryLabel"],
                "isPractice": data["isPractice"],
                "manifestPath": _posix(kit_dir / "rollout_kit.json") if kit_dir else "",
                "hasAnalysis": data["analysis"]["exists"],
                "hasDocument": data["document"]["hasDocument"],
                "hasScript": bool(data["document"]["script"]),
                "spanCount": st["spanCount"],
                "hasFinalEdit": data["finalEdit"]["cutExists"] and not data["finalEdit"]["notCompletedHere"],
                "finalEditNotHere": data["finalEdit"]["notCompletedHere"],
                "hasRevisions": data["timeline"]["hasRevisions"],
                "revisionCount": st["revisionCount"],
                "hasScenes": data["scenes"]["hasVideos"],
                "sceneVideos": st["sceneVideoCount"],
                "itemCount": st["itemCount"],
                "resolvedMedia": st["resolvedMedia"],
                "missingMedia": st["missingMedia"],
                "updated": k.get("updated"),
            })
        except Exception as err:  # noqa: BLE001
            errors.append({"slug": slug, "error": f"{type(err).__name__}: {err}"})
    index_doc = {
        "schema": INDEX_SCHEMA,
        "exportedAt": iso_now_z(),
        "kitsDir": _posix(KM.kits_root()),
        "count": len(entries),
        "kits": entries,
        "errors": errors,
    }
    if write_index:
        _write_json(KM.kits_root() / "rollout_index.json", index_doc)
    return index_doc
