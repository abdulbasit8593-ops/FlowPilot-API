"""The kit page's Scenes section: the kit's reference videos as SceneScope shows them (one row per scene: the clip, the
timed captions, the AI frames and the description), inside the kit (the user, 2026-10-27).

How a kit links its videos: <kit>/reference/videos.json, a list in page order

    [{"id": "ref", "title": "Reference ad", "role": "reference", "package": "C:\\...\\Reference ad_scenescope"},
     {"id": "ex1", "title": "Example ad", "role": "example", "package": "C:\\...\\Example ad_scenescope"}]

`package` is the SceneScope folder (absolute, or relative to <kit>/reference/); an optional `video` overrides the source
video path written in its scenes.json (a moved video). The packages stay where SceneScope wrote them: nothing is copied,
the server serves their clips, frames and data under the kit's URL. Without videos.json every <kit>/reference/*_scenescope
folder counts (KIT_STANDARD section 1 puts the reference package there). A package is ready once its AGENT_BRIEF.md exists
(SceneScope writes it last); descriptions written with `scenescope describe --batch` land in scenes.json and show live.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

SECTION_ID = "scenescope"
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
FILE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".mp4": "video/mp4",
              ".m4a": "audio/mp4", ".wav": "audio/wav", ".mp3": "audio/mpeg"}
VIDEO_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".mkv": "video/x-matroska"}
SCENE_KEYS = ("n", "start", "end", "duration", "kind", "label", "confidence", "found_by", "words", "text", "poster", "poster_thumb",
              "clip", "description", "register")

_entries_cache: dict[str, tuple[tuple, list[dict]]] = {}
_meta_cache: dict[str, tuple[tuple, dict | None]] = {}
_pkg_cache: dict[str, tuple[tuple, dict]] = {}


def _mt(p: Path) -> int:
    try:
        return p.stat().st_mtime_ns
    except OSError:
        return 0


def _read(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - missing, or SceneScope is writing it right now
        return None


def _slug(s: str) -> str:
    return (re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "video")[:32]


# ---------------------------------------------------------------- the kit's videos
def _entries(kit: Path) -> list[dict]:
    """[{id, title, role, label, package: Path, video: Path|None}] from videos.json, else the *_scenescope folders."""
    ref = kit / "reference"
    vj = ref / "videos.json"
    sig = (_mt(vj), _mt(ref))
    hit = _entries_cache.get(str(kit))
    if hit and hit[0] == sig:
        return hit[1]
    raw: list[dict] = []
    data = _read(vj) if sig[0] else None
    if isinstance(data, dict):
        data = data.get("videos")
    if isinstance(data, list):
        for i, v in enumerate(data):
            if not isinstance(v, dict) or not v.get("package"):
                continue
            pkg = Path(str(v["package"]))
            if not pkg.is_absolute():
                pkg = ref / pkg
            vid = str(v.get("id") or "")
            raw.append({"id": vid if ID_RE.match(vid) else _slug(vid or pkg.name.replace("_scenescope", "")) or f"v{i + 1}",
                        "title": str(v.get("title") or pkg.name.replace("_scenescope", "")),
                        "role": str(v.get("role") or "reference").lower(), "package": pkg,
                        "video": Path(str(v["video"])) if v.get("video") else None})
    elif ref.is_dir():
        for d in sorted(ref.iterdir()):
            if d.is_dir() and d.name.endswith("_scenescope"):
                raw.append({"id": _slug(d.name[:-len("_scenescope")]), "title": d.name[:-len("_scenescope")],
                            "role": "reference", "package": d, "video": None})
    seen: set[str] = set()
    for v in raw:                                   # ids are unique: they name the video in URLs
        base, n = v["id"], 2
        while v["id"] in seen:
            v["id"] = f"{base[:28]}-{n}"
            n += 1
        seen.add(v["id"])
    roles: dict[str, int] = {}
    for v in raw:
        roles[v["role"]] = roles.get(v["role"], 0) + 1
    count: dict[str, int] = {}
    for v in raw:
        r = v["role"]
        count[r] = count.get(r, 0) + 1
        name = r.replace("-", " ").replace("_", " ").capitalize() or "Video"
        # "Reference" alone, "Example 1" / "Example 2" (the examples are numbered even when there is one)
        v["label"] = name if (roles[r] == 1 and r == "reference") else f"{name} {count[r]}"
    _entries_cache[str(kit)] = (sig, raw)
    return raw


def _meta(pkg: Path) -> dict | None:
    """What the tab and the selector need from scenes.json (cached until it changes)."""
    sj = pkg / "scenes.json"
    sig = (_mt(sj),)
    hit = _meta_cache.get(str(pkg))
    if hit and hit[0] == sig:
        return hit[1]
    d = _read(sj) if sig[0] else None
    out = None
    if isinstance(d, dict) and isinstance(d.get("scenes"), list):
        src = d.get("source") or {}
        out = {"scenes": len(d["scenes"]), "duration": src.get("duration"), "width": src.get("width"), "height": src.get("height"),
               "described": sum(1 for s in d["scenes"] if isinstance(s, dict) and (s.get("description") or "").strip()),
               "status": d.get("status")}
    _meta_cache[str(pkg)] = (sig, out)
    return out


def _status(pkg: Path) -> str:
    if not pkg.is_dir():
        return "missing"
    return "ready" if (pkg / "AGENT_BRIEF.md").exists() and (pkg / "scenes.json").exists() else "analysing"


def fingerprint(kit: Path) -> tuple:
    """Part of the kit model's fingerprint: the links and each package's brief (written last, and again by describe)."""
    try:
        ents = _entries(kit)
    except Exception:  # noqa: BLE001
        return ()
    return (_mt(kit / "reference" / "videos.json"), _mt(kit / "reference")) + tuple(_mt(v["package"] / "AGENT_BRIEF.md") for v in ents)


def videos(kit: Path) -> list[dict]:
    out = []
    for v in _entries(kit):
        st = _status(v["package"])
        m = _meta(v["package"]) if st != "missing" else None
        out.append({"id": v["id"], "title": v["title"], "role": v["role"], "label": v["label"], "status": st,
                    "package": str(v["package"]), **({k: m[k] for k in ("scenes", "duration", "width", "height", "described")} if m else {})})
    return out


def videos_error(kit: Path) -> str | None:
    vj = kit / "reference" / "videos.json"
    if not vj.is_file():
        return None
    try:
        json.loads(vj.read_text(encoding="utf-8"))
        return None
    except Exception as err:  # noqa: BLE001
        return f"reference/videos.json could not be parsed: {err}"


def section(kit: Path, taken_labels: set[str] | None = None) -> dict:
    """The Scenes section of the page model, shown on every kit (even when no reference video is linked yet)."""
    err = None
    try:
        vids = videos(kit)
        err = videos_error(kit)
    except Exception as exc:  # noqa: BLE001 - a broken videos.json never breaks the kit page
        vids = []
        err = str(exc)
    label = "Reference scenes" if "Scenes" in (taken_labels or set()) else "Scenes"
    n = sum(v.get("scenes") or 0 for v in vids if v["status"] == "ready")
    out = {"id": SECTION_ID, "label": label, "view": "scenes", "icon": "rows",
           "sub": "Every scene of the reference video, as SceneScope sees it.", "groups": [], "items": [], "videos": vids,
           "count": n, "hasVideos": bool(vids), "hasRefs": (kit / "reference" / "broll_refs.json").is_file()}
    if err:
        out["error"] = err
    return out


# ---------------------------------------------------------------- one video's package
def _entry(kit: Path, vid: str) -> dict | None:
    return next((v for v in _entries(kit) if v["id"] == vid), None)


def package(kit: Path, vid: str) -> dict:
    """The slim scenes.json the page draws (scenes, words, source) and the user's screenshots of this video, with `rev`
    (changes when scenes.json or the screenshots do)."""
    e = _entry(kit, vid)
    if e is None:
        raise LookupError(f"no video '{vid}' in this kit")
    pkg = e["package"]
    st = _status(pkg)
    sj = pkg / "scenes.json"
    sig = (_mt(sj), st, str(e["video"] or ""))
    head = {"vid": vid, "title": e["title"], "label": e["label"], "role": e["role"], "status": st, "folder": str(pkg),
            "shots": shots(kit, vid), "shotsFolder": str(shots_dir(kit, vid))}
    if st != "ready":
        return {**head, "rev": rev(kit, vid), "scenes": [], "words": []}
    hit = _pkg_cache.get(str(pkg))
    if hit and hit[0] == sig:
        return {**hit[1], **head, "rev": rev(kit, vid)}
    d = _read(sj)
    if not isinstance(d, dict) or not isinstance(d.get("scenes"), list):
        return {**head, "status": "analysing", "rev": f"bad-{sig[0]}", "scenes": [], "words": []}
    scenes = []
    for s in d["scenes"]:
        if not isinstance(s, dict) or "n" not in s:
            continue
        x = {k: s.get(k) for k in SCENE_KEYS}
        x["description"] = (x.get("description") or "").strip()
        x["frames"] = [{k: f.get(k) for k in ("id", "t", "file", "thumb", "sheet")} for f in s.get("frames") or [] if isinstance(f, dict)]
        scenes.append(x)
    words = [{"w": w.get("w", ""), "start": w.get("start", 0), "end": w.get("end", 0)} for w in d.get("words") or [] if isinstance(w, dict)]
    src = d.get("source") or {}
    video = source_path(kit, vid, d)
    out = {"rev": str(sig[0]), "frev": str(sig[0]), "scenes": scenes, "words": words,   # frev: the files' cache key
           "source": {k: src.get(k) for k in ("name", "width", "height", "fps", "duration", "has_audio")},
           "sourceExists": video is not None, "stats": d.get("stats") or {},
           "transcription": {k: (d.get("transcription") or {}).get(k) for k in ("model", "aligned", "aligner", "error")},
           "clips": bool((d.get("clips") or {}).get("count")), "updated": d.get("updated")}
    _pkg_cache[str(pkg)] = (sig, out)
    return {**out, **head, "rev": rev(kit, vid)}


def rev(kit: Path, vid: str) -> str | None:
    """The package's current revision without reading it (for ?since=): scenes.json and the screenshots' index."""
    e = _entry(kit, vid)
    if e is None:
        return None
    st = _status(e["package"])
    m = _mt(e["package"] / "scenes.json")
    s = _mt(shots_dir(kit, vid) / "shots.json")
    return f"{m}.{s}" if st == "ready" else f"{st}-{m}.{s}"


# ---------------------------------------------------------------- the user's screenshots (the Scenes inspector, 2026-10-27)
# The user: "add ... a button for taking the screenshot in the inspector and that screenshot will appear along the frames".
# A screenshot is cut from the SOURCE video at full resolution by ffmpeg, at the exact frame the inspector shows, into
# <kit>/reference/screenshots/<video id>/ with an index shots.json [{id, t, frame, scene, file, size, at}].
def shots_dir(kit: Path, vid: str) -> Path:
    return kit / "reference" / "screenshots" / vid


def shots(kit: Path, vid: str) -> list[dict]:
    d = _read(shots_dir(kit, vid) / "shots.json")
    out = [s for s in d if isinstance(s, dict) and s.get("file")] if isinstance(d, list) else []
    return sorted(out, key=lambda s: s.get("t") or 0)


def shot_file(kit: Path, vid: str, name: str) -> Path | None:
    if not re.match(r"^[A-Za-z0-9_.-]{1,120}\.(jpg|png)$", name or ""):
        return None
    p = shots_dir(kit, vid) / name
    return p if p.is_file() else None


def _write(p: Path, data) -> None:
    import os
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def take_shot(kit: Path, vid: str, t: float) -> dict:
    """Cut the frame shown at time t (seconds) from the source video at full resolution. Blocking (ffmpeg): run it in a
    thread. The same frame twice gives the same screenshot."""
    import subprocess
    from app.mcp.media import _tool
    from app.services.kit_4k import image_size
    e = _entry(kit, vid)
    if e is None:
        raise LookupError(f"no video '{vid}' in this kit")
    d = _read(e["package"] / "scenes.json") or {}
    src = source_path(kit, vid, d if isinstance(d, dict) else None)
    if src is None:
        raise LookupError("the source video is not on disk, so there is nothing to cut the screenshot from")
    info = (d.get("source") or {}) if isinstance(d, dict) else {}
    fps = float(info.get("fps") or 30) or 30.0
    dur = float(info.get("duration") or 0) or None
    t = max(0.0, float(t))
    if dur:
        t = min(t, max(0.0, dur - 0.5 / fps))
    k = int(t * fps + 1e-6)                                   # the frame on screen at t (the browser shows frame k until k + 1)
    ss = max(0.0, k / fps - 0.001)
    folder = shots_dir(kit, vid)
    folder.mkdir(parents=True, exist_ok=True)
    m, s = divmod(k / fps, 60)
    name = f"{vid}_{int(m)}m{s:06.3f}s_f{k}.jpg"
    out = folder / name
    if not out.is_file():
        tmp = folder / f"_{name}"
        cmd = [_tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-ss", f"{ss:.3f}", "-i", str(src), "-frames:v", "1",
               "-q:v", "1", "-y", str(tmp)]
        flags = 0x08000000 if hasattr(subprocess, "STARTUPINFO") else 0          # no console window on Windows
        r = subprocess.run(cmd, capture_output=True, timeout=60, creationflags=flags)
        if r.returncode != 0 or not tmp.is_file():
            raise RuntimeError(f"ffmpeg could not cut the frame: {(r.stderr or b'').decode('utf-8', 'replace')[-300:]}")
        tmp.replace(out)
    scenes = d.get("scenes") if isinstance(d, dict) else None
    scene = None
    for sc in scenes or []:
        if isinstance(sc, dict) and (sc.get("start") or 0) <= k / fps + 1e-6:
            scene = sc.get("n")
    lst = shots(kit, vid)
    rec = next((x for x in lst if x.get("file") == name), None)
    if rec is None:
        from app.logger import iso_now_z
        rec = {"id": f"f{k}", "t": round(k / fps, 3), "frame": k, "scene": scene, "file": name, "size": image_size(out),
               "at": iso_now_z(), "by": "page"}
        lst.append(rec)
        _write(folder / "shots.json", sorted(lst, key=lambda x: x.get("t") or 0))
        return {**rec, "new": True}
    return rec


def remove_shot(kit: Path, vid: str, sid: str) -> bool:
    """Take a screenshot off the page: the file moves to screenshots/<video>/_removed/ (nothing is deleted)."""
    import shutil
    folder = shots_dir(kit, vid)
    lst = shots(kit, vid)
    rec = next((x for x in lst if x.get("id") == sid), None)
    if rec is None:
        return False
    p = folder / str(rec["file"])
    if p.is_file():
        (folder / "_removed").mkdir(exist_ok=True)
        shutil.move(str(p), str(folder / "_removed" / p.name))
    _write(folder / "shots.json", [x for x in lst if x.get("id") != sid])
    return True


# ---------------------------------------------------------------- the b-roll reference frames Claude collected
# reference/broll_refs.json: [{id, video, scene, frame, time, words, shows, dog, people, for_our_line, caption_box, why,
# family, hook_idea, file}] (the sheet broll_refs_sheet.jpg). The page shows them as a gallery in the Scenes tab, with the
# clean copy (captions removed on Flow, shot tag CLEAN-<id>) next to each, and marks the scenes they came from.
_refs_cache: dict[str, tuple[tuple, dict]] = {}


def _vid_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _clean_outputs(kit: Path) -> dict[str, list[str]]:
    """{ref id: [media ids]} of the finished CLEAN-<id> shots in the kit's Flow projects (the clean copies)."""
    out: dict[str, list[str]] = {}
    try:
        from app.mcp.ledger import ledger
        from app.services import kit_thumbs as T
        for pid in T.kit_projects(kit):
            shots_ = (ledger.project(pid) or {}).get("shots") or {}
            for tag, s in shots_.items():
                if not str(tag).upper().startswith("CLEAN-"):
                    continue
                rid = str(tag)[6:]
                best = s.get("best")
                approved = [m for m in s.get("approved") or []]
                mids = [o.get("mediaId") for a in s.get("attempts") or [] for o in a.get("outputs") or []
                        if o.get("state") == "complete" and o.get("mediaId")]
                order = [m for m in [best, *approved] if m in mids] + [m for m in mids if m != best and m not in approved]
                if order:
                    out.setdefault(rid, [])
                    out[rid] += [m for m in order if m not in out[rid]]
    except Exception:  # noqa: BLE001 - the gallery works without the clean copies
        pass
    return out


def broll_refs(kit: Path, slug: str) -> dict:
    from urllib.parse import quote
    f = kit / "reference" / "broll_refs.json"
    clean = _clean_outputs(kit)
    csig = ";".join(f"{k}:{','.join(v)}" for k, v in sorted(clean.items()))
    import hashlib
    rev_ = f"{_mt(f)}.{hashlib.md5(csig.encode()).hexdigest()[:10]}"
    hit = _refs_cache.get(str(kit))
    if hit and hit[0] == (rev_,):
        return hit[1]
    raw = _read(f)
    if isinstance(raw, dict):
        raw = raw.get("refs") or []
    ents = {_vid_key(v["id"]): v for v in _entries(kit)}
    s = quote(slug)
    refs, fams = [], []
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict) or not r.get("id"):
            continue
        rid = str(r["id"])
        x = {k: r.get(k) for k in ("id", "video", "scene", "frame", "time", "words", "shows", "dog", "people", "for_our_line",
                                   "caption_box", "why", "family", "hook_idea")}
        ent = ents.get(_vid_key(str(r.get("video") or "")))
        x["vid"] = ent["id"] if ent else None
        x["vlabel"] = ent["label"] if ent else str(r.get("video") or "")
        pic = None
        for rel in (f"refs/shots/RefShot_{rid}.jpg", f"refs/RefShot_{rid}.jpg"):
            if (kit / rel).is_file():
                pic = rel
                break
        if pic:
            x["src"] = f"/api/kits/{s}/kfile/{quote(pic)}"
            x["thumb"] = f"/api/kits/{s}/kfile/{quote(pic)}?thumb=1"
            x["path"] = pic
        elif ent and r.get("file"):
            try:
                rel = Path(str(r["file"])).resolve().relative_to(ent["package"].resolve()).as_posix()
                x["src"] = x["thumb"] = f"/api/kits/{s}/scenes/{quote(ent['id'])}/f/{quote(rel)}"
            except ValueError:
                pass
        cl = []
        own = r.get("clean")
        if isinstance(own, str) and own:
            own = {"path": own} if not re.match(r"^[0-9a-fA-F-]{8,36}$", own) else {"media": own}
        if isinstance(own, dict):
            from app.services.kit_document import picture
            p = picture(kit, slug, own)
            if p and not p.get("missing"):
                cl.append(p)
        for mid in clean.get(rid, []):
            cl.append({"kind": "media", "media": mid, "src": f"/api/kits/{s}/media/{mid}", "thumb": f"/api/kits/{s}/thumb/{mid}.webp"})
        x["clean"] = cl[:4]
        fam = str(r.get("family") or "other")
        if fam not in fams:
            fams.append(fam)
        refs.append(x)
    out = {"rev": rev_, "exists": f.is_file(), "refs": refs, "families": fams,
           "sheet": f"/api/kits/{s}/kfile/reference/broll_refs_sheet.jpg" if (kit / "reference" / "broll_refs_sheet.jpg").is_file() else None}
    _refs_cache[str(kit)] = ((rev_,), out)
    return out


def _plain_relative(rel: str) -> bool:
    if not rel or len(rel) > 300 or "\x00" in rel or ":" in rel or rel.startswith(("/", "\\")):
        return False
    return all(part not in ("", ".", "..") for part in re.split(r"[\\/]+", rel))


def file_path(kit: Path, vid: str, rel: str) -> Path | None:
    """A clip, frame, thumbnail or sheet inside the package: never another kind of file, never one outside."""
    e = _entry(kit, vid)
    if e is None or not _plain_relative(rel) or Path(rel).suffix.lower() not in FILE_TYPES:
        return None
    root = e["package"].resolve()
    target = (root / rel).resolve()
    if root not in target.parents or not target.is_file():
        return None
    return target


def source_path(kit: Path, vid: str, data: dict | None = None) -> Path | None:
    """The source video (scenes whose package has no preview clips play from it)."""
    e = _entry(kit, vid)
    if e is None:
        return None
    p = e["video"]
    if p is None:
        d = data if data is not None else _read(e["package"] / "scenes.json")
        src = ((d or {}).get("source") or {}).get("path") if isinstance(d, dict) else None
        p = Path(src) if src else None
    if p is None or p.suffix.lower() not in VIDEO_TYPES or not p.is_file():
        return None
    return p
