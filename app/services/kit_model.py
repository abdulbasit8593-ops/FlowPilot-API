"""The kit page's data model: kit -> sections -> items -> parts -> takes, plus marks (docs/UI_ARCHITECTURE.md).

The page knows no category: it draws whatever sections this module declares. Adapters turn the sources we have into the
model; a future category writes <kit>/sections.json in the model shape itself and needs no code here.

  UGC kit (kit.py CATEGORY ugc)     -> frames (Characters / Faces), lines (Avatar track)        marks: state.json
  broll/broll_page.json (any kit)   -> brolls (B-rolls / Scenes)                                  marks: broll/broll_marks.json
  animation kit (kit.py, no CATEGORY) -> sheets, clips                                            marks: state.json
  <kit>/sections.json               -> its own sections                                           marks: review_marks.json
  <kit>/reference/ (videos.json or *_scenescope) -> Scenes: the reference videos as SceneScope shows them (kit_scenes.py)
  a folder with only analysis.md    -> no sections, the analysis alone
  every kit                         -> Document (first tab): the script, document.json, the b-roll requests (kit_document.py)
  <kit>/revisions.json              -> Timeline (second tab): the cut, its revisions, the user's notes (kit_timeline.py)
  broll/broll_page.json (+ video/edit.json) -> Video (after Document / Timeline): the whole ad on its voice-over, clip by
                                       clip in script order, the rendered cut (kit_video.py)

The model is rebuilt only when a source file changes (a stat of ~10 files) and the page asks for the items whose
signature changed since the revision it has.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

from app.config import CFG
from app.mcp import ugc as UGC
from app.services import kit_thumbs as T

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
CATEGORY_LABELS = {"ugc": "AI Avatar + B-rolls", "broll-ad": "B-rolls only", "song": "AI Song Animation",
                   "cinematic-story": "Cinematic Story", "animation": "Animation"}
PART_SHORT = {"frame": "Frame", "end": "End frame", "video": "Video"}
PART_LABELS = {"frame": "Start frame", "end": "End frame", "video": "Video", "line": "Take", "image": "Picture", "sheet": "Sheet"}
VSTATE = {"complete": ("Ready", "ok"), "queued": ("Queued", "accent"), "preparing": ("Queued", "accent"),
          "submitting": ("Generating", "accent"), "submitted": ("Generating", "accent"), "generating": ("Generating", "accent"),
          "reconciling": ("Generating", "accent"), "blocked": ("Waiting", "warn"), "failed": ("Failed", "bad"),
          "canceled": ("Not made", "off"), "": ("Not made", "off"), "missing": ("Not made", "off")}
BUSY = ("queued", "preparing", "submitting", "submitted", "generating", "reconciling", "blocked")


def kits_root() -> Path:
    return CFG.kits_dir


def kit_folder(slug: str) -> Path | None:
    if not SLUG_RE.match(slug or ""):
        return None
    d = kits_root() / slug
    if d.is_dir() and any((d / f).exists() for f in ("kit.py", "analysis.md", "sections.json", "broll/broll_page.json",
                                                      "reference/videos.json", "document.json", "revisions.json", "video/edit.json")):
        return d
    return None


def library_dir(slug: str | None = None) -> Path:
    d = Path(CFG.dataDir) / "library"
    return d / slug if slug else d


def _json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def _mt(p: Path) -> int:
    try:
        return p.stat().st_mtime_ns
    except OSError:
        return 0


def _kit_py_meta(path: Path) -> dict:
    """CATEGORY, TITLE, the PAGE badge and SCENES_ONLY read from kit.py's text (no exec): for the kit list."""
    try:
        t = (path / "kit.py").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    out = {}
    for key, rx in (("category", r"^CATEGORY\s*=\s*[\"']([^\"']+)"), ("title", r"^TITLE\s*=\s*[\"']([^\"']+)"),
                    ("badge", r"[\"']badge[\"']\s*:\s*[\"']([^\"']+)")):
        m = re.search(rx, t, re.M)
        if m:
            out[key] = m.group(1)
    out["scenes_only"] = bool(re.search(r"^SCENES_ONLY\s*=\s*True", t, re.M))
    return out


def _md_title(path: Path) -> str | None:
    try:
        for line in (path / "analysis.md").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("# "):
                return line[2:].strip()
    except OSError:
        pass
    return None


def category_of(path: Path) -> tuple[str, str]:
    meta = _kit_py_meta(path) if (path / "kit.py").exists() else {}
    an = _json(path / "analysis.json", {}) if (path / "analysis.json").exists() else {}
    cat = (an.get("category") or meta.get("category") or ("animation" if meta else "")).lower()
    label = meta.get("badge") or CATEGORY_LABELS.get(cat) or (cat.replace("-", " ").title() if cat else "Analysis")
    return cat, label


def list_index() -> list[dict]:
    """Every kit folder: those with kit.py and those holding only analysis.md (no Flow project yet)."""
    out = []
    root = kits_root()
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        if not d.is_dir() or not SLUG_RE.match(d.name) or kit_folder(d.name) is None:
            continue
        st = _json(d / "state.json", {}) if (d / "state.json").exists() else {}
        an = _json(d / "analysis.json", {}) if (d / "analysis.json").exists() else {}
        meta = _kit_py_meta(d) if (d / "kit.py").exists() else {}
        cat, label = category_of(d)
        updated = max([_mt(d / f) for f in ("state.json", "analysis.md", "kit.py", "broll/broll_page.json", "broll/broll_marks.json",
                                            "reference/videos.json", "document.json", "video/edit.json", "revisions.json")] or [0])
        doc = _json(d / "document.json", {}) if (d / "document.json").is_file() else {}
        if not isinstance(doc, dict):
            doc = {}
        ved = _json(d / "video" / "edit.json", {}) if (d / "video" / "edit.json").is_file() else {}
        if not isinstance(ved, dict):
            ved = {}
        cut = ved.get("cut") if isinstance(ved.get("cut"), dict) else {}
        has_cut = bool(cut.get("file") and (d / str(cut["file"])).is_file())
        rv = _json(d / "revisions.json", {}) if (d / "revisions.json").is_file() else {}
        if not isinstance(rv, dict):
            rv = {}
        rev_count = len([x for x in (rv.get("revisions") or []) if isinstance(x, dict)])
        has_revs = bool(rev_count or (rv.get("versions") or []))
        vj = _json(d / "reference" / "videos.json", None) if (d / "reference" / "videos.json").is_file() else None
        if isinstance(vj, dict):
            vj = vj.get("videos")
        scene_vids = len(vj) if isinstance(vj, list) else 0
        if scene_vids == 0 and (d / "reference").is_dir():
            scene_vids = sum(1 for x in (d / "reference").iterdir() if x.is_dir() and x.name.endswith("_scenescope"))
        out.append({"slug": d.name, "title": st.get("title") or meta.get("title") or an.get("title") or _md_title(d) or d.name,
                    "category": cat, "categoryLabel": label, "project": st.get("project"),
                    "hasAnalysis": (d / "analysis.md").exists(), "hasFlow": bool(st.get("project")),
                    "hasDocument": (d / "document.json").is_file(),
                    "spanCount": len(doc.get("spans") or []) if isinstance(doc.get("spans"), list) else 0,
                    "hasFinalEdit": has_cut and not bool(ved.get("not_completed_here")),
                    "finalEditNotHere": bool(ved.get("not_completed_here")) if "not_completed_here" in ved else not has_cut,
                    "hasRevisions": has_revs, "revisionCount": rev_count,
                    "hasScenes": scene_vids > 0 or (d / "reference" / "broll_refs.json").is_file(),
                    "sceneVideos": scene_vids, "isPractice": d.name.startswith(("prac", "t15-")),
                    "hasRolloutExport": (d / "rollout_kit.json").is_file(),
                    "status": an.get("status"), "updated": int(updated / 1e9) if updated else None,
                    "brolls": (d / "broll" / "broll_page.json").exists()})
    out.sort(key=lambda k: -(k["updated"] or 0))
    return out


# ---------------------------------------------------------------- shared pieces
def _library(slug: str) -> dict:
    return _json(library_dir(slug) / "index.json", {})


def _take(mid: str | None, n: int, *, picked=None, approved=None, new=None, saved: dict | None = None, **extra) -> dict:
    t = {"mid": mid, "n": n}
    if mid and mid == picked:
        t["picked"] = True
    if mid and mid == approved:
        t["approved"] = True
    if mid and mid == new:
        t["isNew"] = True
    if mid and saved and mid in saved:
        t["saved"] = True
    t.update({k: v for k, v in extra.items() if v is not None})
    return t


def _approved_before(part: dict, m: dict | None) -> dict:
    """A part sent back for a redo keeps the take the user had approved (the mark's `was`, 2026-10-29) as
    `approvedBefore`; the page ignores fields it does not know."""
    was = (m or {}).get("was") or {}
    if (m or {}).get("mark") != "approve" and was.get("mediaId"):
        part["approvedBefore"] = was["mediaId"]
    return part


def _finish(item: dict) -> dict:
    parts = item["parts"]
    status, label, tone = "none", "", "off"
    redo_parts = [p for p in parts if p.get("state") == "redo"]
    if item.get("kindNote"):
        status, label, tone = "none", item["kindNote"], "off"
    elif redo_parts:
        plain = all(not (p.get("note") or "").strip() for p in redo_parts)
        status, label, tone = "redo", "Redo, same prompt" if plain else "Redo with note", "bad"
        item["redo"] = "plain" if plain else "note"
    elif item.get("redonePending"):
        status, label, tone = "redo", "Redone", "accent"
    elif parts and parts[-1].get("state") == "approved":
        status, label, tone = "approved", "Approved", "ok"
    elif any(p.get("state") == "review" for p in parts):
        status, label, tone = "review", "To review", "warn"
    elif parts:
        status = "progress"
        p = next((p for p in parts if p.get("state") != "approved"), parts[-1])
        label = p.get("statusText") or "In progress"
        if len(parts) > 1 and p.get("statusText") and p["kind"] in ("frame", "end", "video"):
            label = f"{PART_SHORT[p['kind']]} {p['statusText'][0].lower()}{p['statusText'][1:]}"
        tone = p.get("tone") or "accent"
    item["status"], item["statusLabel"], item["tone"] = status, label, tone
    # the Redo filter's Images / Videos choice: which kinds of media of a redo item went back, or were redone
    kinds = sorted({"video" if p.get("media") == "video" else "image" for p in parts if p.get("state") == "redo" or p.get("redonePending")})
    if status == "redo" and kinds:
        item["redoKinds"] = kinds
    else:
        item.pop("redoKinds", None)
    item["saved"] = any(t.get("saved") for p in parts for t in p.get("takes") or [])
    for p in parts:
        tk = p.get("takes") or []
        if not p.get("shown") and tk:
            ap = next((t["mid"] for t in tk if t.get("approved")), None)
            pk = next((t["mid"] for t in tk if t.get("picked")), None)
            p["shown"] = ap or pk or tk[-1].get("mid") or tk[-1].get("file")
    raw = json.dumps(item, sort_keys=True, ensure_ascii=False, default=str)
    item["sig"] = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
    return item


def _ugc_state(stg: dict) -> tuple[str, str, str]:
    """A kit stage_state -> (part state, status text, tone)."""
    s = stg.get("state") or "missing"
    if s == "approved":
        return "approved", "Approved", "ok"
    if s in ("generated", "stale"):
        return "review", "Old frame" if s == "stale" else "To review", "warn"
    if s == "redo":
        return "redo", "Redo", "bad"
    if s in ("generating", "queued"):
        p = stg.get("progress")
        return "progress", ("Generating" + (f" {p}%" if p is not None else "")) if s == "generating" else "Queued", "accent"
    if s == "failed":
        e = stg.get("error") or {}
        return "progress", "Failed" + (f": {e.get('msg') or e.get('code')}" if (e.get("msg") or e.get("code")) else ""), "bad"
    return "missing", "Not made yet", "off"


def _worst(flags) -> str | None:
    if flags is None:
        return None
    if any(f.get("level") == "bad" for f in flags):
        return "bad"
    if any(f.get("level") == "warn" for f in flags):
        return "warn"
    return "ok"


# ---------------------------------------------------------------- UGC kits (avatar frames + spoken lines)
def _ugc_sections(slug: str, st: dict, saved: dict) -> tuple[list[dict], dict]:
    labels = st.get("page") or {}
    scenes_only = bool(st.get("scenes_only"))
    marks = st.get("marks") or {}
    sections, items = [], {}
    avatars = st.get("avatars") or []
    if avatars:
        keys = []
        for a in avatars:
            key = f"frames/{a['id']}"
            m = marks.get(f"avatar:{a['id']}") or {}
            stg = a.get("stage") or {}
            state, text, tone = _ugc_state(stg)
            if a.get("file"):
                takes = [{"mid": None, "n": 1, "file": f"frame:{a['id']}", "approved": True}]
                part = {"kind": "image", "label": "Your frame", "media": "image", "mark": None, "takes": takes,
                        "state": "approved", "statusText": "Your frame", "tone": "ok", "shown": f"frame:{a['id']}"}
            else:
                outs = a.get("outputs") or []
                ap = m.get("mediaId") if m.get("mark") == "approve" else None
                takes = [_take(o["mediaId"], i + 1, approved=ap, saved=saved, attempt=o.get("attempt")) for i, o in enumerate(outs)]
                part = _approved_before({"kind": "image", "label": "Takes", "media": "image", "mark": {"api": "kit", "stage": "avatar", "id": a["id"]},
                                         "takes": takes, "state": state, "statusText": text, "tone": tone, "note": m.get("note") or stg.get("note"),
                                         "prompt": a.get("prompt"), "refs": a.get("refs")}, m)
            notes = []
            if a.get("note"):
                notes.append({"icon": "info", "text": a["note"]})
            if a.get("thinking") and (a["thinking"] or {}).get("text"):
                notes.append({"icon": "claude", "text": a["thinking"]["text"], "at": a["thinking"].get("at")})
            sub = f"In Flow as {a.get('flow_name')}" + ("" if a.get("in_flow") else " (once approved)")
            items[key] = _finish({"key": key, "id": a["id"], "section": "frames", "group": "", "title": a.get("name") or a["id"],
                                  "words": "", "sub": sub, "notes": notes, "parts": [part]})
            keys.append(key)
        refs = [{"key": r["key"], "name": r.get("flow_name"), "inFlow": bool(r.get("in_flow")), "file": r.get("file")}
                for r in st.get("references") or []]
        sections.append({"id": "frames", "label": (labels.get("tab_avatar") or "Faces") if scenes_only else "Characters",
                         "sub": labels.get("frames_sub") or "Lines start from these frames and wait until theirs is approved.",
                         "groups": [{"id": "", "label": ""}], "items": keys, "rowKind": "frame", "icon": "user-circle",
                         "intro": {"title": labels.get("direction_title", "How she performs"), "text": st.get("direction"),
                                   "refsTitle": labels.get("refs_title", "Product pictures"), "refs": refs}})
    lines = st.get("lines") or []
    if lines:
        band = st.get("pace_band") or [3.3, 4.4]
        keys = []
        for ln in lines:
            key = f"lines/{ln['id']}"
            m = marks.get(f"line:{ln['id']}") or {}
            stg = ln.get("stage") or {}
            state, text, tone = _ugc_state(stg)
            outs = ln.get("outputs") or []
            ap = m.get("mediaId") if m.get("mark") == "approve" else None
            takes = []
            for i, o in enumerate(outs):
                c = o.get("checks")
                takes.append(_take(o["mediaId"], i + 1, approved=ap, saved=saved, attempt=o.get("attempt"),
                                   check=_worst((c or {}).get("flags")) if c else None,
                                   flags=(c or {}).get("flags") if c else None,
                                   meta={k: c.get(k) for k in ("trim_in", "after_overlap", "engine") if c.get(k) is not None} if c else None,
                                   checking=(o["mediaId"] in ((st.get("checking") or {}).get("media") or [])) or None))
            part = _approved_before({"kind": "line", "label": "Takes", "media": "video", "mark": {"api": "kit", "stage": "line", "id": ln["id"]},
                                     "takes": takes, "state": state, "statusText": text, "tone": tone, "note": m.get("note") or stg.get("note"),
                                     "prompt": ln.get("prompt")}, m)
            notes = []
            if ln.get("move"):
                notes.append({"icon": "move", "text": f"From frame {ln.get('frame')} to {ln.get('end')}: {ln['move']}"})
            for k, label in (("note", "Plan note: "), ("extra", "Added to the prompt: ")):
                if ln.get(k):
                    notes.append({"icon": "info", "text": label + ln[k]})
            if ln.get("waits"):
                notes.append({"icon": "wait", "text": f"Waits: {ln['waits']}"})
            if stg.get("old_frame") or stg.get("state") == "stale":
                notes.append({"icon": "warn", "text": "Made from an earlier picture of its frame."})
            if ln.get("thinking") and (ln["thinking"] or {}).get("text"):
                notes.append({"icon": "claude", "text": ln["thinking"]["text"], "at": ln["thinking"].get("at")})
            pace = ln.get("pace")
            pace_bad = pace is None or pace > band[1] or (pace < band[0] and not ln.get("end"))
            frames = f"frames {ln.get('frame')} → {ln.get('end')}" if ln.get("end") else f"frame {ln.get('frame')}"
            sub = " · ".join(x for x in (ln.get("model"), f"{ln.get('seconds') or '?'} s", frames,
                                         ("length?" if pace is None else f"{pace} syl/s") + (" (off pace)" if pace_bad else "")) if x)
            allowed = list(UGC.seconds_allowed(ln.get("model")))
            ov = ln.get("override") or {}
            items[key] = _finish({"key": key, "id": ln["id"], "section": "lines", "group": ln.get("section") or "",
                                  "title": ln["id"], "lead": ln.get("lead") or "", "words": ln.get("text") or "",
                                  "overlap": ln.get("overlap"), "sub": sub, "notes": notes, "parts": [part],
                                  # the Audio track's controls (line_overrides.json)
                                  "seconds": ln.get("seconds"), "secondsOk": ln.get("seconds") in allowed, "secondsAllowed": allowed,
                                  "model": ln.get("model"), "modelKey": "omni" if "omni" in (ln.get("model") or "").lower() else "veo",
                                  "modelFixed": bool(ln.get("line_model_set")),
                                  "wordCount": ln.get("words_n"), "wps": ln.get("wps"), "pace": pace, "paceOff": bool(pace_bad),
                                  "kitSeconds": ln.get("kit_seconds"), "kitLead": ln.get("kit_lead"),
                                  "changed": bool(ov.get("seconds") is not None or ov.get("lead") is not None) or None,
                                  "snappedFrom": ov.get("was"),
                                  "tags": [t for t in ("Moves" if ln.get("end") else None, "Overlap" if ln.get("overlap") else None) if t]})
            keys.append(key)
        groups = [{"id": s["id"], "label": s.get("name") or s["id"]} for s in st.get("sections") or []]
        known = {g["id"] for g in groups}
        for k in keys:
            g = items[k]["group"]
            if g not in known:
                groups.append({"id": g, "label": g})
                known.add(g)
        lm = (st.get("format") or {}).get("line_model") or ""
        lm = UGC.canonical_model(lm) or lm          # Flow's current name: a kit.py saying "Omni 1.1 Flash" runs on Omni 1.2
        sections.append({"id": "lines", "label": labels.get("tab_lines") or "Audio track",
                         "sub": "Every spoken line in script order: its length, its lead-in and the words she says. Approve a take or send it back.",
                         "groups": groups, "items": _order_by_groups(keys, items, groups), "rowKind": "line", "icon": "waveform",
                         "lineModel": "omni" if "omni" in lm.lower() else "veo", "lineModelName": lm,
                         "models": [{"key": k, "label": {"omni": "Omni 1.2", "veo": "Veo 3.1"}[k], "flow": v} for k, v in UGC.LINE_MODEL_KEYS.items()],
                         "leads": [r["text"] for r in UGC.lead_ins()], "paceBand": band,
                         "totalSeconds": sum(int(items[k].get("seconds") or 0) for k in keys),
                         "totalWords": sum(int(items[k].get("wordCount") or 0) for k in keys)})
    return sections, items


def _order_by_groups(keys: list[str], items: dict, groups: list[dict]) -> list[str]:
    pos = {g["id"]: i for i, g in enumerate(groups)}
    order = {k: i for i, k in enumerate(keys)}
    return sorted(keys, key=lambda k: (pos.get(items[k]["group"], 999), order[k]))


# ---------------------------------------------------------------- b-rolls (broll/broll_page.json + broll_marks.json)
def _when(s) -> float | None:
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp() if s else None
    except ValueError:
        return None


def _settled(m: dict, new: str, rd: dict) -> bool:
    """A redone part is settled once the user approves a take of it: the new one, or any other take approved after the
    redo (2026-10-29: approving another take than Claude's new one left the item "Redone" for good)."""
    if m.get("mark") != "approve":
        return False
    if m.get("mediaId") == new:
        return True
    a, r = _when(m.get("at")), _when(rd.get("at"))
    return a is None or r is None or a >= r


def _broll_section(path: Path, saved: dict, labels: dict) -> tuple[dict | None, dict]:
    data = _json(path / "broll" / "broll_page.json", None)
    if not data:
        return None, {}
    marks = _json(path / "broll" / "broll_marks.json", {})
    items, keys = {}, []
    for s in data.get("shots") or []:
        sid = s.get("id")
        if not sid:
            continue
        key = f"brolls/{sid}"
        notes, parts = [], []
        kind = s.get("kind")
        kind_note = None
        if kind == "reuse":
            kind_note = f"Reuses {s.get('reuse')}"
            notes.append({"icon": "copy", "text": f"Uses the clip of {s.get('reuse')} again, as the plan says."})
        elif kind == "user_clip":
            kind_note = "Your clip"
            notes.append({"icon": "film", "text": "Your own clip goes here: nothing is generated for this line."})
        elif kind == "avatar":
            kind_note = "Avatar speaks"
            notes.append({"icon": "voice", "text": "No b-roll: she speaks to camera on these words."})
        rd = s.get("redone") or {}
        rd_kind = rd.get("kind") or "video"
        redone_pending = False
        if kind == "made":
            for pk in ("frame", "end", "video"):
                p = s.get(pk)
                if not p:
                    continue
                m = marks.get(f"{pk}:{sid}") or {}
                tk = list(dict.fromkeys(p.get("takes") or []))
                ap = m.get("mediaId") if m.get("mark") == "approve" else None
                new = rd.get("take") if rd_kind == pk else None
                takes = [_take(mid, i + 1, picked=p.get("picked"), approved=ap, new=new, saved=saved) for i, mid in enumerate(tk)]
                vs = VSTATE.get(p.get("status") or "", VSTATE[""])
                if m.get("mark") == "redo":
                    state, text, tone = "redo", "Redo", "bad"
                elif m.get("mark") == "approve":
                    state, text, tone = "approved", "Approved", "ok"
                elif tk:
                    state, text, tone = "review", "To review", "warn"
                elif (p.get("status") or "") in BUSY:
                    state, text, tone = "progress", vs[0], vs[1]
                elif (p.get("status") or "") == "failed":
                    state, text, tone = "progress", "Failed", "bad"
                else:
                    state, text, tone = "missing", "Not made", "off"
                part = {"kind": pk, "label": PART_LABELS[pk], "media": "video" if pk == "video" else "image",
                        "mark": {"api": "broll", "kind": pk, "id": sid}, "takes": takes, "state": state, "statusText": text,
                        "tone": tone, "prompt": p.get("prompt") or "", "partNote": p.get("note")}
                if m.get("note"):
                    part["note"] = m["note"]
                if m.get("answered"):
                    part["answer"] = m["answered"]
                _approved_before(part, m)
                if new and not _settled(m, new, rd):
                    part["redonePending"] = True
                    redone_pending = True
                parts.append(part)
        if s.get("note"):
            notes.append({"icon": "info", "text": s["note"]})
        if redone_pending:
            notes.append({"icon": "redo", "text": "Redone" + (f": {rd.get('note')}" if rd.get("note") else "") +
                          " The new take has the new badge: approve it, or send another redo.", "at": rd.get("at")})
        item = {"key": key, "id": sid, "section": "brolls", "group": s.get("section") or "", "title": sid,
                "words": s.get("words") or "", "idea": s.get("idea") or "",
                "sub": " · ".join(x for x in (s.get("line"), s.get("time_label"), f"{float(s['seconds']):.1f} s" if s.get("seconds") else None) if x),
                "notes": notes, "parts": parts, "redonePending": redone_pending or None, "kindNote": kind_note}
        items[key] = _finish({k: v for k, v in item.items() if v is not None})
        keys.append(key)
    groups = [{"id": g.get("id"), "label": g.get("name") or g.get("id"), "note": g.get("read") or ""} for g in data.get("sections") or []]
    known = {g["id"] for g in groups}
    for k in keys:
        if items[k]["group"] not in known:
            groups.append({"id": items[k]["group"], "label": items[k]["group"] or "Other"})
            known.add(items[k]["group"])
    sec = {"id": "brolls", "label": labels.get("tab_brolls") or "B-rolls",
           "sub": labels.get("brolls_sub") or "Every b-roll in script order: the words it plays under, the start frame, then the video.",
           "groups": groups, "items": _order_by_groups(keys, items, groups), "rowKind": "broll", "updated": data.get("updated"),
           "icon": "film-slate" if (labels.get("tab_brolls") or "").lower().startswith("scene") else "film-strip"}
    return sec, items


# ---------------------------------------------------------------- animation kits (sheets + clips)
def _animation_sections(st: dict, saved: dict) -> tuple[list[dict], dict]:
    marks = st.get("marks") or {}
    sections, items = [], {}

    def part_of(stage, cid, stg, outs, prompt, media):
        m = marks.get(f"{stage}:{cid}") or {}
        ap = m.get("mediaId") if m.get("mark") == "approve" else None
        state, text, tone = _ugc_state(stg or {})
        return _approved_before({"kind": "image" if stage == "sheet" else stage, "label": PART_LABELS.get(stage, stage), "media": media,
                                 "mark": {"api": "kit", "stage": stage, "id": cid},
                                 "takes": [_take(o["mediaId"], i + 1, approved=ap, saved=saved, attempt=o.get("attempt")) for i, o in enumerate(outs or [])],
                                 "state": state, "statusText": text, "tone": tone, "note": m.get("note"), "prompt": prompt}, m)
    sheets = st.get("sheets") or []
    if sheets:
        keys = []
        for s in sheets:
            key = f"sheets/{s['id']}"
            items[key] = _finish({"key": key, "id": s["id"], "section": "sheets", "group": "", "title": s.get("name") or s["id"],
                                  "words": s.get("about") or "", "sub": s.get("kind") or "", "notes": [],
                                  "parts": [part_of("sheet", s["id"], s.get("stage"), s.get("outputs"), s.get("prompt"), "image")]})
            keys.append(key)
        sections.append({"id": "sheets", "label": "Sheets", "sub": "Characters, close-ups and the style samples.",
                         "groups": [{"id": "", "label": ""}], "items": keys, "rowKind": "frame", "icon": "images"})
    clips = st.get("clips") or []
    if clips:
        keys = []
        ids = [c["id"] for c in clips]
        group_of = {}
        groups = []
        for sec in st.get("sections") or []:
            try:
                a, b = ids.index(sec["first"]), ids.index(sec["last"])
            except ValueError:
                continue
            gid = f"g{len(groups) + 1}"
            groups.append({"id": gid, "label": sec.get("title") or gid, "note": sec.get("blurb") or ""})
            for cid in ids[a:b + 1]:
                group_of.setdefault(cid, gid)
        for c in clips:
            key = f"clips/{c['id']}"
            pr = c.get("prompts") or {}
            parts = [part_of("frame", c["id"], c.get("frame"), c.get("frame_outputs"), pr.get("frame"), "image")]
            if c.get("end"):
                parts.append(part_of("end", c["id"], c.get("end"), c.get("end_outputs"), pr.get("end"), "image"))
            parts.append(part_of("video", c["id"], c.get("video"), c.get("video_outputs"), pr.get("video"), "video"))
            items[key] = _finish({"key": key, "id": c["id"], "section": "clips", "group": group_of.get(c["id"], ""),
                                  "title": c["id"], "words": c.get("vo") or "", "idea": c.get("note") or "",
                                  "sub": " · ".join(x for x in (c.get("reg"), f"{c.get('seconds')} s" if c.get("seconds") else None) if x),
                                  "notes": [], "parts": parts})
            keys.append(key)
        if any(not items[k]["group"] for k in keys):
            groups.append({"id": "", "label": "Clips"})
        sections.append({"id": "clips", "label": "Clips", "sub": "Start frame, end frame and video of every clip.",
                         "groups": groups, "items": _order_by_groups(keys, items, groups), "rowKind": "broll", "icon": "film-slate"})
    return sections, items


# ---------------------------------------------------------------- generic sections (future categories)
def _generic_sections(path: Path, saved: dict) -> tuple[list[dict], dict]:
    data = _json(path / "sections.json", None)
    if not isinstance(data, dict):
        return [], {}
    marks = _json(path / "review_marks.json", {})
    sections, items = [], {}
    for sec in data.get("sections") or []:
        sid = str(sec.get("id") or "")
        if not SLUG_RE.match(sid):
            continue
        keys = []
        for it in sec.get("items") or []:
            iid = str(it.get("id") or "")
            if not iid:
                continue
            key = f"{sid}/{iid}"
            parts = []
            for p in it.get("parts") or []:
                pk = str(p.get("kind") or "image")
                m = marks.get(f"{sid}:{iid}:{pk}") or {}
                ap = m.get("mediaId") if m.get("mark") == "approve" else None
                takes = []
                for i, t in enumerate(p.get("takes") or []):
                    if isinstance(t, str):
                        t = {"mid": t}
                    takes.append(_take(t.get("mid"), i + 1, picked=p.get("picked"), approved=ap, saved=saved,
                                       file=t.get("file")))
                state = "redo" if m.get("mark") == "redo" else "approved" if m.get("mark") == "approve" else "review" if takes else "missing"
                parts.append(_approved_before({"kind": pk, "label": p.get("label") or PART_LABELS.get(pk, pk), "media": p.get("media") or "image",
                                               "mark": {"api": "generic", "section": sid, "id": iid, "part": pk}, "takes": takes, "state": state,
                                               "statusText": {"redo": "Redo", "approved": "Approved", "review": "To review"}.get(state, "Not made"),
                                               "tone": {"redo": "bad", "approved": "ok", "review": "warn"}.get(state, "off"),
                                               "note": m.get("note"), "prompt": p.get("prompt")}, m))
            items[key] = _finish({"key": key, "id": iid, "section": sid, "group": str(it.get("group") or ""),
                                  "title": it.get("title") or iid, "words": it.get("words") or "", "idea": it.get("idea") or "",
                                  "sub": it.get("sub") or "", "notes": it.get("notes") or [], "parts": parts})
            keys.append(key)
        groups = sec.get("groups") or [{"id": "", "label": ""}]
        sections.append({"id": sid, "label": sec.get("label") or sid, "sub": sec.get("sub") or "", "groups": groups,
                         "items": _order_by_groups(keys, items, groups), "rowKind": sec.get("rowKind") or "broll",
                         "icon": str(sec.get("icon") or "squares-four")})
    return sections, items


# ---------------------------------------------------------------- the whole kit
def _fingerprint(path: Path, projects: list[str], slug: str) -> tuple:
    files = [path / f for f in ("kit.py", "state.json", "checks.json", "sections.json", "review_marks.json", "analysis.md",
                                "analysis.json", "broll/broll_page.json", "broll/broll_marks.json", "broll/broll_config.json",
                                "prompt_notes.json", "document.json", "requests/broll_requests.json", "line_overrides.json",
                                "revisions.json", "revisions_user.json", "video/edit.json", "video/notes.json", "video/edit_user.json")]
    files.append(CFG.kits_dir / "lead_ins.json")
    files += [Path(CFG.mcp_dir) / "projects" / f"{p}.json" for p in projects[:1]]
    files.append(library_dir(slug) / "index.json")
    sig = tuple(_mt(f) for f in files)
    running = None
    try:
        from app.mcp import ugc
        run = ugc._RUNNING.get(slug)
        running = tuple(run["media"]) if run else None
    except Exception:  # noqa: BLE001
        pass
    try:
        from app.services import kit_scenes as KS
        scenes = KS.fingerprint(path)
    except Exception:  # noqa: BLE001
        scenes = ()
    return sig + (running, _mt(path / "requests"), scenes)


def build(slug: str, *, kick: bool = True) -> dict:
    """{kit, sections, items} for one kit folder."""
    path = kit_folder(slug)
    if path is None:
        raise LookupError(f"no kit '{slug}'")
    saved = _library(slug)
    cat, cat_label = category_of(path)
    st_json = _json(path / "state.json", {}) if (path / "state.json").exists() else {}
    an_json = _json(path / "analysis.json", {}) if (path / "analysis.json").exists() else {}
    kit = {"slug": slug, "title": st_json.get("title") or (an_json.get("title") if isinstance(an_json, dict) else None) or _md_title(path) or slug, "category": cat, "categoryLabel": cat_label,
           "project": st_json.get("project"), "hasAnalysis": (path / "analysis.md").exists(), "hasFlow": bool(st_json.get("project")),
           "aspect": "9:16", "error": None}
    sections, items = [], {}
    labels = {}
    if (path / "kit.py").exists():
        try:
            from app.mcp.kit import Kit
            k = Kit(slug).load()
            st = k.page_state()
            kit["title"] = st.get("title") or kit["title"]
            kit["brand"] = st.get("brand")
            kit["project"] = st.get("project") or kit["project"]
            kit["hasFlow"] = bool(kit["project"])
            kit["aspect"] = (st.get("format") or {}).get("aspect") or "9:16"
            kit["classicUrl"] = f"/kits/{slug}/classic"
            if getattr(k, "category", "") == "ugc":
                labels = st.get("page") or {}
                s2, i2 = _ugc_sections(slug, st, saved)
                if kick:
                    try:
                        from app.mcp.ugc import kick_checks
                        kick_checks(k)              # new takes get their word checks while the page is open (as before)
                    except Exception:  # noqa: BLE001
                        pass
            else:
                s2, i2 = _animation_sections(st, saved)
            sections += s2
            items.update(i2)
        except Exception as err:  # noqa: BLE001 - a broken kit.py still shows the b-rolls and the analysis
            kit["error"] = f"{type(err).__name__}: {err}"[:400]
    bsec, bitems = _broll_section(path, saved, labels)
    if bsec:
        sections.append(bsec)
        items.update(bitems)
    s3, i3 = _generic_sections(path, saved)
    sections += s3
    items.update(i3)
    try:                                   # the reference videos, as SceneScope shows them (the last tab)
        from app.services import kit_scenes as KS
        ssec = KS.section(path, {s.get("label") for s in sections})
        if ssec:
            sections.append(ssec)
    except Exception:  # noqa: BLE001 - a broken link never breaks the kit page
        pass
    notes = _json(path / "prompt_notes.json", {}) if (path / "prompt_notes.json").exists() else {}
    if isinstance(notes, dict) and notes:
        for key, it in items.items():
            touched = False
            for p in it.get("parts") or []:
                n = notes.get(f"{it['section']}:{it['id']}:{p['kind']}")
                if isinstance(n, dict) and (n.get("edited_prompt") or n.get("comment")):
                    p["pnote"] = {k: n.get(k) for k in ("edited_prompt", "comment", "at", "status")}
                    touched = True
            if touched:
                it.pop("sig", None)
                _finish(it)
    try:                                   # the Document tab: the script, Claude's b-roll plan, the user's requests (first tab)
        from app.services import kit_document as KD
        sections.insert(0, KD.section(path))
    except Exception:  # noqa: BLE001
        pass
    try:                                   # the Timeline tab: the cut with every revision on it (right after Document)
        from app.services import kit_timeline as KT
        tsec = KT.section(path)
        if tsec:
            sections.insert(1, tsec)
    except Exception:  # noqa: BLE001 - a broken revisions.json never breaks the kit page
        pass
    try:                                   # the Video tab: the whole ad on its voice-over, clip by clip (after Document / Timeline)
        from app.services import kit_video as KV
        vsec = KV.section(path)
        if vsec:
            sections.insert(2 if len(sections) > 1 and sections[1].get("view") == "timeline" else 1, vsec)
    except Exception:  # noqa: BLE001 - a broken edit.json never breaks the kit page
        pass
    req = path / "requests"
    pending = 0
    if req.is_dir():
        for f in req.glob("*.json"):
            r = _json(f, {})
            if isinstance(r, list):        # requests/broll_requests.json: one entry per b-roll request
                pending += sum(1 for q in r if isinstance(q, dict) and (q.get("status") or "new") == "new")
            elif isinstance(r, dict) and r.get("status", "new") == "new":
                pending += 1
    kit["requestsPending"] = pending
    return {"kit": kit, "sections": sections, "items": items}


class _Cache:
    def __init__(self) -> None:
        self.fp = None
        self.rev = 0
        self.model: dict = {}
        self.sigs: dict[str, str] = {}
        self.hist: "OrderedDict[int, dict[str, str]]" = OrderedDict()
        self.built_ms = 0.0


_cache: dict[str, _Cache] = {}
_REV0 = int(time.time()) % 100000 * 1000          # revisions of an earlier server process never match


def model(slug: str, since: int | None = None, force: bool = False) -> dict:
    """The kit's model, or only what changed since revision `since` ({same: true} when nothing did)."""
    path = kit_folder(slug)
    if path is None:
        raise LookupError(f"no kit '{slug}'")
    projects = T.kit_projects(path)
    fp = _fingerprint(path, projects, slug)
    c = _cache.get(slug)
    if c is None:
        c = _cache[slug] = _Cache()
        c.rev = _REV0
    if force or c.fp != fp:
        t0 = time.perf_counter()
        m = build(slug)
        c.built_ms = round((time.perf_counter() - t0) * 1000, 1)
        sigs = {k: v["sig"] for k, v in m["items"].items()}
        shape = json.dumps([m["kit"], m["sections"]], sort_keys=True, default=str)
        if sigs != c.sigs or shape != c.model.get("_shape"):
            c.rev += 1
            c.hist[c.rev] = sigs
            while len(c.hist) > 30:
                c.hist.popitem(last=False)
        m["_shape"] = shape
        c.model, c.sigs, c.fp = m, sigs, fp
        try:
            mids = [t["mid"] for it in m["items"].values() for p in it["parts"] for t in p.get("takes") or [] if t.get("mid")]
            T.sweep(projects, mids)                    # new takes get their thumbnails in the background
        except Exception:  # noqa: BLE001
            pass
    m = c.model
    base = {"rev": c.rev, "kit": m["kit"], "sections": m["sections"], "builtMs": c.built_ms, "thumbV": T.THUMB_VERSION,
            "analysisRev": _mt(path / "analysis.md") + _mt(path / "analysis.json")}
    if since is not None and since == c.rev:
        return {"rev": c.rev, "same": True}
    if since is not None and since in c.hist:
        old = c.hist[since]
        changed = {k: v for k, v in m["items"].items() if old.get(k) != c.sigs[k]}
        removed = [k for k in old if k not in m["items"]]
        return {**base, "full": False, "items": changed, "removed": removed}
    return {**base, "full": True, "items": m["items"]}


def item_of(slug: str, key: str) -> dict | None:
    c = _cache.get(slug)
    if c is None or not c.model:
        model(slug)
        c = _cache.get(slug)
    return (c.model.get("items") or {}).get(key) if c else None


def invalidate(slug: str) -> None:
    c = _cache.get(slug)
    if c:
        c.fp = None


# ---------------------------------------------------------------- "How I read this video" (analysis.md + analysis.json)
_analysis_cache: dict[str, tuple[tuple, dict]] = {}


def analysis(slug: str) -> dict:
    path = kit_folder(slug)
    if path is None:
        raise LookupError(f"no kit '{slug}'")
    md, js = path / "analysis.md", path / "analysis.json"
    sig = (_mt(md), _mt(js))
    hit = _analysis_cache.get(slug)
    if hit and hit[0] == sig:
        return hit[1]
    out: dict = {"exists": md.exists() or js.exists(), "title": None, "takeaway": None, "sections": [], "tiles": [], "status": None}
    meta = _json(js, {}) if js.exists() else {}
    if isinstance(meta, dict):
        out["tiles"] = [t for t in meta.get("tiles") or [] if isinstance(t, dict)][:12]
        out["status"] = meta.get("status")
        out["title"] = meta.get("title")
    if md.exists():
        from markdown_it import MarkdownIt
        mdi = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False}).enable("table")
        text = md.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        title, body = None, []
        for ln in lines:
            if title is None and ln.startswith("# "):
                title = ln[2:].strip()
                continue
            body.append(ln)
        out["title"] = title or out["title"]
        chunks: list[tuple[str | None, list[str]]] = [(None, [])]
        for ln in body:
            if ln.startswith("## "):
                chunks.append((ln[3:].strip(), []))
            else:
                chunks[-1][1].append(ln)
        intro = "\n".join(chunks[0][1]).strip()
        m = re.match(r"\*\*Takeaway\.?\*\*\s*(.+?)(?:\n\s*\n|$)", intro, re.S)
        if m:
            out["takeaway"] = mdi.renderInline(m.group(1).strip())
            intro = intro[m.end():].strip()
        elif intro and not intro.startswith(("|", "-", "*", "#")):
            para, _, rest = intro.partition("\n\n")
            out["takeaway"] = mdi.renderInline(para.strip())
            intro = rest.strip()
        if intro:
            out["sections"].append({"title": None, "html": mdi.render(intro)})
        for t, ls in chunks[1:]:
            out["sections"].append({"title": t, "html": mdi.render("\n".join(ls).strip())})
    _analysis_cache[slug] = (sig, out)
    return out
