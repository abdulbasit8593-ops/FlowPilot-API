"""The kit page's Video tab (the user, 2026-12-12): "create me the complete video panel inside the kit page ... put the
entire timeline there clip by clip very well presented and easy to understand and put the entire video there", "the
entire page which will from now on contain the entire timeline clips by clips even before all the clips are made. we
need this page to understand the actual script."

Renamed "Final edit" (2026-12-13, the user), with a note per clip and the user's own edit decisions:
  "add a note button if there are some revision ... so i can come to claude code and easily tell it", "change the
  starting and the ending time of the clip ... increase or decrease the speed of the clip ... i want some clip to go over
  the next clip duration as well and i dont want to use the next clip at all".

Sources (Claude's files are read-only here):
  broll/broll_page.json   every b-roll kit has it (broll-studio's page.py): the shots in script order with their words,
                          idea, section, and the frame / end frame / video takes picked
  video/edit.json         Claude's voice-over cut (the kit's video/tools/vo_cut.py): every word and every shot on the
                          tight voice-over, the script lines, the waveform peaks, the voice used, the rendered cut and
                          each picked clip's length ("durations": {media8: seconds})
  brief/script.txt        the script, for the lines when there is no edit.json yet
The page writes (POST /video/notes, POST /video/edits):
  video/notes.json        [{id, clip, t, tc, text, at, status: new|done, by, answer?}] - revision notes for Claude
  video/edit_user.json    {clips: {id: {src_in?, speed?}}, starts: {id: t0}, removed: [id]} - the user's edit decisions:
                          where each clip starts in its file, its speed, a moved cut point, clips covered by a neighbour
Without edit.json the shots run back to back on their planned seconds (timing "plan"); a shot whose video is not made
shows its start frame, and a shot with neither shows its words.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import quote

PAGE = "broll/broll_page.json"
EDIT = "video/edit.json"
SCRIPT = "brief/script.txt"
NOTES = "video/notes.json"
USER_EDIT = "video/edit_user.json"
SPEED_MIN, SPEED_MAX = 0.94, 3.0          # the user's floor (2026-10-31): never slower than 0.94x
VIDEO_TYPES = {".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime", ".m4a": "audio/mp4",
               ".mp3": "audio/mpeg", ".wav": "audio/wav", ".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
FULL_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def _read(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _mt(p: Path) -> int:
    try:
        return p.stat().st_mtime_ns
    except OSError:
        return 0


def exists(kit: Path) -> bool:
    return (kit / PAGE).is_file() or (kit / EDIT).is_file()


def rev(kit: Path) -> str:
    return f"{_mt(kit / PAGE)}-{_mt(kit / EDIT)}-{_mt(kit / SCRIPT)}-{_mt(kit / NOTES)}-{_mt(kit / USER_EDIT)}"


def _write(p: Path, data) -> None:
    import os
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def _full(mid: str | None, takes: list) -> str | None:
    """A picked id (often its first 8 characters) -> the full media id from the part's takes."""
    if not mid:
        return None
    mid = str(mid).lower()
    if FULL_ID.match(mid):
        return mid
    for t in takes or []:
        if isinstance(t, str) and t.lower().startswith(mid):
            return t.lower()
    return None


def _part(p: dict | None) -> dict | None:
    if not isinstance(p, dict):
        return None
    takes = [t for t in (p.get("takes") or []) if isinstance(t, str)]
    mid = _full(p.get("picked"), takes) or (takes[-1].lower() if takes else None)
    return {"mid": mid, "picked": bool(p.get("picked")), "takes": len(takes), "status": p.get("status"),
            "prompt": p.get("prompt") or ""} if (mid or p.get("prompt")) else None


def _source(s: dict, by_id: dict) -> dict:
    """the shot whose takes this one shows: a reuse slot (broll_page `kind: reuse`, `reuse: <id>`) shows another shot's
    clip again (DCT 1631's worst-nights montage, 2026-12-14), every other shot its own"""
    ref = s.get("reuse") if s.get("kind") == "reuse" else None
    src = by_id.get(ref) if ref else None
    return src if isinstance(src, dict) and src is not s else s


def _parts(tm: dict, sid: str, by_id: dict, durations: dict, s_: str) -> list:
    """Claude's cut can show one clip in several pieces (a long stretch = the action, then its end; or an earlier shot
    reused for the same words): edit.json shots[].parts = [{t0, t1, src_in, speed?, scale?, mid? | shot?}], times on the
    cut. Each piece -> {t0, t1, srcIn, speed, scale, mid, src, len, from}; pieces that cannot be played are dropped."""
    out = []
    for p in tm.get("parts") or []:
        if not isinstance(p, dict):
            continue
        try:
            t0, t1 = float(p["t0"]), float(p["t1"])
        except (KeyError, TypeError, ValueError):
            continue
        if t1 <= t0:
            continue
        if p.get("blank"):                     # nothing there on purpose (DCT 1631 rev1: "just keep it blank")
            out.append({"t0": round(t0, 3), "t1": round(t1, 3), "blank": True, "srcIn": 0.0, "speed": None, "scale": 1.0,
                        "mid": None, "src": None, "len": None, "from": None})
            continue
        ref = str(p.get("shot") or sid)
        mid = str(p.get("mid") or "").lower()
        if not FULL_ID.match(mid):
            src = by_id.get(ref)
            v = _part(_source(src, by_id).get("video")) if isinstance(src, dict) else None
            mid = (v or {}).get("mid") or ""
        if not mid:
            continue
        try:
            sp = float(p["speed"]) if p.get("speed") not in (None, "") else None
            sc = float(p.get("scale") or 1.0)
            src_in = max(0.0, float(p.get("src_in") or 0.0))
        except (TypeError, ValueError):
            continue
        out.append({"t0": round(t0, 3), "t1": round(t1, 3), "srcIn": round(src_in, 3),
                    "speed": round(min(SPEED_MAX, max(SPEED_MIN, sp)), 4) if sp else None,
                    "scale": round(min(3.0, max(1.0, sc)), 3), "mid": mid,
                    "src": f"/api/kits/{s_}/media/{mid}", "len": durations.get(mid[:8]), "from": ref if ref != sid else None})
    out.sort(key=lambda x: x["t0"])
    return out


def _use_file(rec: dict, tm: dict, s_: str, edit: dict) -> None:
    """A clip that is not a Flow media (B2255, 2026-12-14: the Revana clips, the reference ad's own parts, the b-rolls
    made on Revana): a file of the kit's video/ folder, named in edit.json shots[].file (+ poster, src_in, speed, len).
    The user: "put them all in the flowpilot kit page arranged ... so its like a final version of the edit"."""
    rel = str(tm["file"])
    poster = tm.get("poster")
    mid = hashlib.sha1(rel.encode("utf-8")).hexdigest()[:8] + "-file"
    url = f"/api/kits/{s_}/video/f/{quote(rel)}"
    thumb = f"/api/kits/{s_}/video/f/{quote(str(poster))}" if poster else url
    rec["video"] = {"mid": mid, "thumb": thumb, "src": url, "takes": 1,
                    "all": [{"mid": mid, "thumb": thumb, "src": url, "picked": True}]}
    rec["state"] = "video"
    rec["inCut"] = "file"
    rec["srcIn"] = float(tm.get("src_in") or 0)
    if isinstance(tm.get("len"), (int, float)):
        rec["srcLen"] = float(tm["len"])
    sp = float(tm.get("speed") or edit.get("speed") or 1.04)
    rec["parts"] = [{"t0": rec["t0"], "t1": rec["t1"], "srcIn": rec["srcIn"], "speed": round(min(SPEED_MAX, max(SPEED_MIN, sp)), 4),
                     "scale": 1.0, "mid": mid, "src": url, "len": rec.get("srcLen"), "from": None}]


def _script_lines(kit: Path) -> list[str]:
    try:
        return [ln.strip() for ln in (kit / SCRIPT).read_text(encoding="utf-8").splitlines() if ln.strip()]
    except OSError:
        return []


def _completion_status(edit: dict, has_cut: bool, has_vo: bool) -> tuple[str, bool, str, str | None]:
    """(status, not_completed_here, status_note, external_cut) from video/edit.json."""
    if not isinstance(edit, dict):
        edit = {}
    ext = edit.get("external_cut")
    ext_s = str(ext).strip() if isinstance(ext, str) and ext.strip() else None
    raw_flag = edit.get("not_completed_here")
    if isinstance(raw_flag, bool):
        not_done = raw_flag
    else:
        not_done = not has_cut and not has_vo
    status = str(edit.get("status") or ("complete" if has_cut and not not_done else "not_completed_here" if not_done else "in_progress"))
    note = str(edit.get("status_note") or "").strip()
    if not_done and not note and not has_cut:
        note = "Final edit was not completed here (no rendered cut saved in this FlowPilot kit)."
    return status, not_done, note, ext_s


def section(kit: Path) -> dict:
    """The Final edit tab, right after Document (and Timeline), shown on every kit."""
    page = _read(kit / PAGE, {}) if (kit / PAGE).is_file() else {}
    edit = _read(kit / EDIT, {}) if (kit / EDIT).is_file() else {}
    if not isinstance(page, dict):
        page = {}
    if not isinstance(edit, dict):
        edit = {}
    shots = [s for s in (page.get("shots") or []) if isinstance(s, dict)]
    by_id = {s["id"]: s for s in shots if s.get("id")}
    edit_shots = [s for s in (edit.get("shots") or []) if isinstance(s, dict) and s.get("id")]
    extra_count = sum(1 for s in edit_shots if s["id"] not in by_id)
    total = len(shots) + extra_count
    made = sum(1 for s in shots if ((_source(s, by_id).get("video") or {}).get("picked") or (_source(s, by_id).get("video") or {}).get("takes")))
    made += sum(1 for s in edit_shots if s["id"] not in by_id and (s.get("file") or s.get("mid")))
    cut = edit.get("cut") if isinstance(edit.get("cut"), dict) else {}
    cut_file = cut.get("file")
    has_cut = bool(cut_file and (kit / str(cut_file)).is_file())
    has_vo = bool(edit_shots and (edit.get("voice") or has_cut or not edit.get("not_completed_here")))
    status, not_done, note, _ = _completion_status(edit, has_cut, has_vo)
    return {"id": "video", "label": "Final edit", "view": "video", "icon": "film-strip",
            "sub": note or "The whole ad on its voice-over, clip by clip, in script order.",
            "groups": [], "items": [], "count": total, "made": made,
            "timing": "vo" if has_vo else "plan", "duration": edit.get("duration"),
            "hasCut": has_cut, "status": status, "notCompletedHere": not_done, "statusNote": note}


def build(kit: Path, slug: str) -> dict:
    page = _read(kit / PAGE, {})
    edit = _read(kit / EDIT, {}) if (kit / EDIT).is_file() else {}
    s_ = quote(slug)
    shots_in = [s for s in (page.get("shots") or []) if isinstance(s, dict) and s.get("id")]
    by_id = {s["id"]: s for s in shots_in}
    timed = {s["id"]: s for s in (edit.get("shots") or []) if isinstance(s, dict) and s.get("id")}
    splits = edit.get("splits") or {}
    partner = {**{a: b for a, b in splits.items()}, **{b: a for a, b in splits.items()}}
    use_vo = bool(timed)
    secs = {s["id"]: s for s in page.get("sections") or [] if isinstance(s, dict) and s.get("id")}
    cut = edit.get("cut") or {}
    clips_in_cut = cut.get("clips") or {}
    durations = {str(k)[:8].lower(): float(v) for k, v in (edit.get("durations") or {}).items() if isinstance(v, (int, float))}
    shots, t = [], 0.0
    for n, s in enumerate(shots_in):
        sid = s["id"]
        src_s = _source(s, by_id)                      # a reuse slot shows the takes of the shot it reuses
        frame, end, video = _part(src_s.get("frame")), _part(src_s.get("end")), _part(src_s.get("video"))
        tm = timed.get(sid)
        if use_vo and tm:
            t0, t1 = float(tm["t0"]), float(tm["t1"])
        elif use_vo:
            continue                                   # a shot the voice-over cut does not use (should not happen)
        else:
            d = float(s.get("seconds") or max(0.6, len(str(s.get("words") or "").split()) / 2.9))
            t0, t1 = t, t + d
            t = t1
        state = "video" if video and video["mid"] and (video["status"] in (None, "complete") or video["picked"]) else \
            "frame" if frame and frame["mid"] else "planned"
        in_cut = clips_in_cut.get(sid) or {}
        rec = {"id": sid, "n": n + 1, "section": s.get("section"), "words": (tm or {}).get("words") or str(s.get("words") or "").replace("�", "'"),
               "idea": s.get("idea") or "", "family": s.get("family") or "", "t0": round(t0, 3), "t1": round(t1, 3),
               "seconds": round(t1 - t0, 3), "state": state, "w0": (tm or {}).get("w0"), "w1": (tm or {}).get("w1"),
               "change": bool(end and end["mid"]), "split": None, "partner": partner.get(sid),
               "inCut": in_cut.get("src"), "srcIn": in_cut.get("src_in")}
        if src_s is not s:
            rec["reuse"] = src_s["id"]
        if tm and tm.get("parts"):
            parts = _parts(tm, sid, by_id, durations, s_)
            if parts:
                rec["parts"] = parts
            if parts and all(x.get("blank") for x in parts):   # a slot left blank: nothing of the reused shot shows
                frame = end = video = None
                rec["state"] = "planned"
                rec["blank"] = True
                rec.pop("reuse", None)
        if sid in splits:
            rec["split"] = "left"
        elif sid in partner:
            rec["split"] = "right"
        for k, p in (("frame", frame), ("end", end), ("video", video)):
            if p and p["mid"]:
                takes = [t.lower() for t in ((src_s.get(k) or {}).get("takes") or []) if isinstance(t, str)]
                rec[k] = {"mid": p["mid"], "thumb": f"/api/kits/{s_}/thumb/{p['mid']}.webp",
                          "src": f"/api/kits/{s_}/media/{p['mid']}", "takes": p["takes"],
                          "all": [{"mid": t, "thumb": f"/api/kits/{s_}/thumb/{t}.webp", "src": f"/api/kits/{s_}/media/{t}",
                                   "picked": t == p["mid"]} for t in takes]}
            if p and p.get("prompt") and k in ("frame", "video"):
                rec.setdefault("prompts", {})[k] = p["prompt"]
        if video and video["mid"]:
            rec["srcLen"] = durations.get(video["mid"][:8])
        if tm and tm.get("file") and not (video and video["mid"]):
            _use_file(rec, tm, s_, edit)
        rec["track"] = "broll" if (tm or {}).get("track") == "broll" else "main"
        shots.append(rec)
    # shots that only edit.json has (B2255 file clips, or kits without broll_page.json whose shots carry Flow media ids or are planned)
    extra = [tm for sid, tm in timed.items() if sid not in by_id and (tm.get("file") or tm.get("mid") or tm.get("frame_mid") or tm.get("words") is not None or tm.get("idea") is not None)] if use_vo else []
    for tm in extra:
        t0, t1 = float(tm.get("t0") or 0.0), float(tm.get("t1") or 0.0)
        if t1 <= t0:
            t1 = t0 + max(0.5, float(tm.get("seconds") or 4.0))
        rec = {"id": tm["id"], "n": 0, "section": tm.get("section") or "", "words": tm.get("words") or "", "idea": tm.get("idea") or "",
               "family": tm.get("family") or "", "t0": round(t0, 3), "t1": round(t1, 3), "seconds": round(t1 - t0, 3),
               "state": "planned", "w0": tm.get("w0"), "w1": tm.get("w1"), "change": False, "split": None, "partner": None,
               "inCut": None, "srcIn": tm.get("src_in"), "track": "broll" if tm.get("track") == "broll" else "main"}
        if tm.get("file"):
            _use_file(rec, tm, s_, edit)
        elif isinstance(tm.get("mid"), str) and tm["mid"].strip():
            mid = tm["mid"].strip().lower()
            rec["video"] = {"mid": mid, "thumb": f"/api/kits/{s_}/thumb/{mid}.webp", "src": f"/api/kits/{s_}/media/{mid}",
                            "takes": 1, "all": [{"mid": mid, "thumb": f"/api/kits/{s_}/thumb/{mid}.webp", "src": f"/api/kits/{s_}/media/{mid}", "picked": True}]}
            rec["state"] = "video"
            rec["srcLen"] = durations.get(mid[:8])
        if isinstance(tm.get("frame_mid"), str) and tm["frame_mid"].strip():
            fmid = tm["frame_mid"].strip().lower()
            rec["frame"] = {"mid": fmid, "thumb": f"/api/kits/{s_}/thumb/{fmid}.webp", "src": f"/api/kits/{s_}/media/{fmid}",
                            "takes": 1, "all": [{"mid": fmid, "thumb": f"/api/kits/{s_}/thumb/{fmid}.webp", "src": f"/api/kits/{s_}/media/{fmid}", "picked": True}]}
            if rec["state"] == "planned":
                rec["state"] = "frame"
        shots.append(rec)
    if extra:
        shots.sort(key=lambda r: r["t0"])
        for i, r in enumerate(shots):
            r["n"] = i + 1
    duration = float(edit.get("duration") or (shots[-1]["t1"] if shots else 0))
    # the script sections, with their span on the timeline
    sections = []
    for rec in shots:
        if sections and sections[-1]["id"] == rec["section"]:
            sections[-1]["t1"] = rec["t1"]
            sections[-1]["shots"].append(rec["id"])
            continue
        meta = secs.get(rec["section"]) or {}
        sections.append({"id": rec["section"], "label": meta.get("name") or rec["section"] or "", "read": meta.get("read") or "",
                         "t0": rec["t0"], "t1": rec["t1"], "shots": [rec["id"]]})
    # the script lines: from the cut (timed), else the script file (each line placed by the words of its shots)
    lines = [dict(ln) for ln in edit.get("lines") or [] if isinstance(ln, dict)]
    if not lines:
        lines = [{"n": i + 1, "text": txt} for i, txt in enumerate(_script_lines(kit))]
    if lines and use_vo:
        for ln in lines:
            ln["shots"] = [r["id"] for r in shots if r.get("w0") is not None and ln.get("w0") is not None
                           and r["w0"] <= ln["w1"] and r["w1"] >= ln["w0"]]
    words = [w for w in edit.get("words") or [] if isinstance(w, dict)] if use_vo else []
    cut_file = cut.get("file")
    cut_rec = None
    if cut_file and (kit / cut_file).is_file():
        made_ns = _mt(kit / cut_file)
        newer = [r["id"] for r in shots if r["state"] == "video" and clips_in_cut.get(r["id"], {}).get("mid")
                 and r.get("video") and not str(r["video"]["mid"]).startswith(str(clips_in_cut[r["id"]]["mid"])[:8])]
        cut_rec = {"url": f"/api/kits/{s_}/video/f/{quote(cut_file)}?v={made_ns}", "file": cut_file,
                   "duration": cut.get("duration"), "made": cut.get("made"), "size": cut.get("size"),
                   "newer": newer, "missing": [sid for sid, u in clips_in_cut.items() if u.get("src") not in ("video", "file")]}
    counts = {"shots": len(shots), "video": sum(r["state"] == "video" for r in shots),
              "frame": sum(r["state"] == "frame" for r in shots), "planned": sum(r["state"] == "planned" for r in shots),
              "change": sum(bool(r["change"]) for r in shots)}
    has_vo = bool(use_vo and (edit.get("voice") or cut_rec or not edit.get("not_completed_here")))
    status, not_done, status_note, ext_cut = _completion_status(edit, bool(cut_rec), has_vo)
    return {"rev": rev(kit), "title": slug, "timing": str(edit.get("timing") or ("vo" if has_vo else "plan")),
            "duration": round(duration, 3), "status": status, "notCompletedHere": not_done,
            "statusNote": status_note, "externalCut": ext_cut,
            "notes": notes(kit), "edits": user_edits(kit), "speedRange": [SPEED_MIN, SPEED_MAX],
            "speed": edit.get("speed") or 1.04, "voice": edit.get("voice") or None, "pauses": edit.get("pauses") or None,
            "cut": cut_rec, "sections": sections, "lines": lines, "shots": shots, "words": words,
            "peaks": edit.get("peaks") if has_vo else None, "counts": counts,
            "files": {"plan": str(kit / PAGE), "edit": str(kit / EDIT)}}


def file_path(kit: Path, rel: str) -> Path | None:
    """A file of the kit's video/ folder (the cut, the voice-over): never another folder, never another kind."""
    if not rel or ".." in rel.replace("\\", "/").split("/") or ":" in rel or rel.startswith(("/", "\\")):
        return None
    root = (kit / "video").resolve()
    target = (kit / rel).resolve()
    if root not in target.parents or not target.is_file() or target.suffix.lower() not in VIDEO_TYPES:
        return None
    return target


# ---------------------------------------------------------------- the user's notes and edit decisions
def notes(kit: Path) -> list:
    d = _read(kit / NOTES, [])
    return [n for n in d if isinstance(n, dict) and n.get("id")] if isinstance(d, list) else []


def note_action(kit: Path, body: dict) -> list:
    """add {clip, text, t?, tc?} | edit {id, text} | done {id, done?} | remove {id}: the list after the change"""
    import time
    from datetime import datetime
    action = str(body.get("action") or "add")
    items = notes(kit)
    if action == "add":
        text = str(body.get("text") or "").strip()
        clip = str(body.get("clip") or "").strip()
        if not text:
            raise ValueError("write the revision first")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,24}", clip):
            raise ValueError("which clip is the note for?")
        rec = {"id": f"n{int(time.time() * 1000)}", "clip": clip, "text": text[:2000],
               "t": round(float(body["t"]), 3) if body.get("t") not in (None, "") else None,
               "tc": round(float(body["tc"]), 3) if body.get("tc") not in (None, "") else None,
               "at": datetime.now().isoformat(timespec="seconds"), "status": "new", "by": "you"}
        items.append(rec)
    else:
        nid = str(body.get("id") or "")
        hit = next((n for n in items if n.get("id") == nid), None)
        if hit is None:
            raise LookupError(f"no note '{nid}'")
        if action == "edit":
            text = str(body.get("text") or "").strip()
            if not text:
                raise ValueError("a note cannot be empty: remove it instead")
            hit["text"], hit["status"] = text[:2000], "new"
        elif action == "done":
            hit["status"] = "done" if body.get("done", True) else "new"
        elif action == "remove":
            items = [n for n in items if n.get("id") != nid]
        else:
            raise ValueError("action must be add, edit, done or remove")
    _write(kit / NOTES, items)
    return items


def user_edits(kit: Path) -> dict:
    d = _read(kit / USER_EDIT, {})
    return d if isinstance(d, dict) else {}


def save_edits(kit: Path, edits: dict) -> dict:
    """The page's whole edit state, checked: speeds inside the user's range, times and in points >= 0, clip ids only."""
    from datetime import datetime
    if not isinstance(edits, dict):
        raise ValueError("edits must be an object")
    ok_id = lambda x: isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,24}", x)
    clips = {}
    for cid, c in (edits.get("clips") or {}).items():
        if not ok_id(cid) or not isinstance(c, dict):
            continue
        rec = {}
        if c.get("src_in") is not None:
            rec["src_in"] = round(max(0.0, float(c["src_in"])), 3)
        if c.get("speed") is not None:
            rec["speed"] = round(min(SPEED_MAX, max(SPEED_MIN, float(c["speed"]))), 3)
        if rec:
            clips[cid] = rec
    starts = {cid: round(max(0.0, float(t)), 3) for cid, t in (edits.get("starts") or {}).items() if ok_id(cid) and t is not None}
    removed = sorted({cid for cid in (edits.get("removed") or []) if ok_id(cid)})
    out = {"version": 1, "updated": datetime.now().isoformat(timespec="seconds"), "clips": clips, "starts": starts, "removed": removed}
    _write(kit / USER_EDIT, out)
    return out
