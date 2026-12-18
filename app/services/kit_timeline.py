"""The kit page's Timeline tab (the user, 2026-12-01): "show the timeline along with all the revisions and what was
previously there and what we replaced it with and what was all the revisions mentioned on the timeline and also which
revision is done and which is remaining and we can add notes".

Two files in the kit (docs/TIMELINE_TAB.md):
  revisions.json       Claude writes it: the cut (its versions, each with a review video and its clips), the rounds of
                       notes, and every revision (its time on the cut, the note word for word, what was there before,
                       what replaced it, what Claude did, its status).
  revisions_user.json  the page writes it: the user's status changes, the user's notes on a revision, and the user's own
                       new notes put on the timeline. Claude never overwrites it; Claude answers in revisions.json.

A status is todo / doing / done / wont. When both files set one, the later one wins ("at", seconds since 1970)."""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

FILE = "revisions.json"
USER = "revisions_user.json"
# tools/timeline_compare.py (2026-12-07, the side-by-side review): the version the client reviewed, the version the
# revision times are on, and per version the anchors that keep two videos on the same moment. Its own file, so a kit's
# builder can rewrite revisions.json without losing them.
COMPARE = "timeline_compare.json"
STATUSES = ("todo", "doing", "done", "wont")
STATUS_LABELS = {"todo": "To do", "doing": "In progress", "done": "Done", "wont": "Not doing"}


def _read(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(p: Path, data) -> None:
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def _mt(p: Path) -> int:
    try:
        return p.stat().st_mtime_ns
    except OSError:
        return 0


def exists(kit: Path) -> bool:
    return (kit / FILE).is_file()


def rev(kit: Path) -> str:
    return f"{_mt(kit / FILE)}-{_mt(kit / USER)}-{_mt(kit / COMPARE)}"


def _with_compare(kit: Path, data: dict) -> list[dict]:
    """versions with the comparison merged in: the reviewed version (added, or an existing one marked), the anchors"""
    vs = [dict(v) for v in (data.get("versions") or []) if isinstance(v, dict)]
    c = _read(kit / COMPARE, {})
    if not isinstance(c, dict) or not c:
        return vs
    rv = c.get("reviewed")
    if isinstance(rv, dict) and rv.get("id"):
        vs = [v for v in vs if v.get("id") != rv["id"]]
        for v in vs:
            v.pop("role", None)
        vs.insert(0, dict(rv, role="reviewed"))
    elif c.get("reviewed_version"):
        for v in vs:
            v.pop("role", None)
            if v.get("id") == c["reviewed_version"]:
                v["role"] = "reviewed"
    sync = c.get("sync") or {}
    for v in vs:
        if isinstance(sync.get(v.get("id")), dict):
            v["sync"] = sync[v["id"]]
    return vs


def _user(kit: Path) -> dict:
    u = _read(kit / USER, {})
    if not isinstance(u, dict):
        u = {}
    u.setdefault("status", {})
    u.setdefault("notes", {})
    u.setdefault("added", [])
    return u


def _merged(kit: Path) -> tuple[dict, list[dict]]:
    data = _read(kit / FILE, {})
    if not isinstance(data, dict):
        data = {}
    u = _user(kit)
    revs = []
    for r in data.get("revisions") or []:
        if isinstance(r, dict) and r.get("id"):
            revs.append(dict(r, by=r.get("by") or "client"))
    for r in u["added"]:
        if isinstance(r, dict) and r.get("id") and not r.get("withdrawn"):
            revs.append(dict(r, by="you", round=r.get("round") or "yours", mine=True))
    for r in revs:
        st, at = r.get("status") or "todo", float(r.get("status_at") or 0)
        o = u["status"].get(r["id"])
        if isinstance(o, dict) and o.get("status") in STATUSES and float(o.get("at") or 0) >= at:
            st, at = o["status"], float(o.get("at") or 0)
            r["status_by"] = "you"
        r["status"] = st if st in STATUSES else "todo"
        r["status_at"] = at
        notes = [dict(n, by=n.get("by") or "claude") for n in (r.get("notes") or []) if isinstance(n, dict)]
        notes += [dict(n, by="you", mine=True) for n in u["notes"].get(r["id"], []) if isinstance(n, dict) and not n.get("removed")]
        r["notes"] = sorted(notes, key=lambda n: float(n.get("at") or 0))
    revs.sort(key=lambda r: (float(r.get("t") or 0), str(r.get("round") or ""), str(r["id"])))
    return data, revs


def counts(revs: list[dict]) -> dict:
    c = {s: 0 for s in STATUSES}
    for r in revs:
        c[r["status"]] = c.get(r["status"], 0) + 1
    c["all"] = len(revs)
    c["open"] = c["todo"] + c["doing"]
    return c


def section(kit: Path) -> dict:
    """The Timeline (revisions) tab, right after Document, shown on every kit."""
    data, revs = _merged(kit)
    vs = _with_compare(kit, data)
    c = counts(revs)
    has_data = bool(vs or revs)
    raw_flag = data.get("not_completed_here")
    not_done = raw_flag if isinstance(raw_flag, bool) else not has_data
    note = str(data.get("status_note") or "").strip()
    if not_done and not note and not has_data:
        note = "No revision comparison was completed here for this project."
    return {"id": "timeline", "label": "Timeline", "view": "timeline", "icon": "film-strip",
            "sub": str(data.get("sub") or note or "The cut with every revision on it: what was there, what replaced it, what is done."),
            "groups": [], "items": [], "count": c["all"], "open": c["open"],
            "hasRevisions": has_data, "notCompletedHere": not_done, "statusNote": note}


def build(kit: Path, slug: str) -> dict:
    data, revs = _merged(kit)
    c = _read(kit / COMPARE, {})
    times_on = data.get("times_on") or (c.get("times_on") if isinstance(c, dict) else None)
    vs = _with_compare(kit, data)
    has_data = bool(vs or revs)
    raw_flag = data.get("not_completed_here")
    not_done = raw_flag if isinstance(raw_flag, bool) else not has_data
    note = str(data.get("status_note") or "").strip()
    if not_done and not note and not has_data:
        note = "No revision comparison was completed here for this project."
    return {"rev": rev(kit), "title": data.get("title") or slug, "sub": data.get("sub") or "", "times_on": times_on,
            "hasRevisions": has_data, "notCompletedHere": not_done, "statusNote": note,
            "cut": data.get("cut") or {}, "versions": vs, "rounds": data.get("rounds") or [],
            "revisions": revs, "counts": counts(revs), "statuses": [{"id": s, "label": STATUS_LABELS[s]} for s in STATUSES],
            "files": {"claude": str(kit / FILE), "user": str(kit / USER)}}


def _known(kit: Path, rid: str) -> bool:
    _, revs = _merged(kit)
    return any(r["id"] == rid for r in revs)


def set_status(kit: Path, rid: str, status: str) -> dict:
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    if not _known(kit, rid):
        raise LookupError(f"no revision '{rid}'")
    u = _user(kit)
    u["status"][rid] = {"status": status, "at": time.time()}
    _write(kit / USER, u)
    return u["status"][rid]


def add_note(kit: Path, rid: str, text: str) -> dict:
    text = (text or "").strip()
    if not text:
        raise ValueError("write the note first")
    if not _known(kit, rid):
        raise LookupError(f"no revision '{rid}'")
    u = _user(kit)
    n = {"id": "n-" + uuid.uuid4().hex[:8], "text": text[:4000], "at": time.time()}
    u["notes"].setdefault(rid, []).append(n)
    _write(kit / USER, u)
    return n


def remove_note(kit: Path, rid: str, nid: str) -> dict:
    u = _user(kit)
    for n in u["notes"].get(rid, []):
        if n.get("id") == nid:
            n["removed"] = time.time()
            _write(kit / USER, u)
            return n
    raise LookupError("only your own notes can be removed")


def add_revision(kit: Path, t: float, text: str, end: float | None = None, version: str | None = None) -> dict:
    """The user's own new note at a moment of the cut (status to do, for Claude)."""
    text = (text or "").strip()
    if not text:
        raise ValueError("write what should change")
    t = max(0.0, float(t))
    u = _user(kit)
    r = {"id": "u-" + uuid.uuid4().hex[:8], "t": round(t, 2), "text": text[:4000], "at": time.time(), "status": "todo",
         "status_at": time.time(), "version": version}
    if end is not None and float(end) > t:
        r["end"] = round(float(end), 2)
    u["added"].append(r)
    _write(kit / USER, u)
    return r


def withdraw(kit: Path, rid: str) -> dict:
    u = _user(kit)
    for r in u["added"]:
        if r.get("id") == rid:
            r["withdrawn"] = time.time()
            _write(kit / USER, u)
            return r
    raise LookupError("only your own notes can be withdrawn")
