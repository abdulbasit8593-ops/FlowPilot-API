"""The kit page's Document tab (the user, 2026-10-27): our script with Claude's b-roll plan on it, the user's own b-roll
requests and the standing instructions. It is meant to grow into the project's thinking canvas. docs/DOCUMENT_TAB.md.

Files, all in the kit folder:
  document.json                  Claude writes it: {"updated", "script_file", "spans": [...]} (the page never writes it)
  <script_file>                  default brief/script.txt
  requests/broll_requests.json   the page writes it: [{id, quote, start, end, note, at, status}]; Claude reads the "new"
                                 ones, turns them into spans and sets status to "done"
  claude_instructions.md         the Instructions sub-tab (the same file as the box on top of every kit page)

Offsets are Python str indices (code points) into the script text with line ends read as \n (what Path.read_text
gives). The browser counts UTF-16 units (an emoji is two), so the page gets `s16`/`e16` and sends UTF-16 offsets back;
this module converts both ways. A span whose offsets no longer hold its quote is found again by its quote (the nearest
match, then a match that ignores curly quotes, dashes, case and spacing).
"""
from __future__ import annotations

import bisect
import json
import os
import re
from pathlib import Path

from app.logger import iso_now_z

KINDS = ("hook", "broll", "avatar", "product", "graphic")
STATUSES = ("idea", "planned", "frame", "video", "approved")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif")
MID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
PREFIX_RE = re.compile(r"^[0-9a-fA-F]{8}$")
REQ_FILE = ("requests", "broll_requests.json")

_cache: dict[str, tuple[tuple, dict]] = {}
_md = None


def _mt(p: Path) -> int:
    try:
        return p.stat().st_mtime_ns
    except OSError:
        return 0


def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - missing, or being written right now
        return default


def _write_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def _markdown(text: str) -> str:
    global _md
    if _md is None:
        from markdown_it import MarkdownIt
        _md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False}).enable("table")
    return _md.render(text or "")


def inside(kit: Path, rel: str) -> Path | None:
    """A kit-relative path that stays inside the kit folder, else None."""
    if not rel or len(rel) > 400 or "\x00" in rel or ":" in rel or rel.startswith(("/", "\\")):
        return None
    if any(part in ("", ".", "..") for part in re.split(r"[\\/]+", rel.strip("/\\"))):
        return None
    root = kit.resolve()
    target = (root / rel).resolve()
    return target if root in target.parents else None


# ---------------------------------------------------------------- the script and its offsets
def script_file(kit: Path, doc: dict | None = None) -> Path | None:
    rel = (doc or {}).get("script_file") if isinstance(doc, dict) else None
    if isinstance(rel, str) and rel:
        p = inside(kit, rel)
        if p is not None and p.is_file():
            return p
    for rel in ("brief/script.txt", "script.txt", "brief/script.md"):
        p = kit / rel
        if p.is_file():
            return p
    return None


def read_script(p: Path | None) -> str:
    if p is None:
        return ""
    try:
        return p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    except OSError:
        return ""


class U16:
    """Code point offsets <-> UTF-16 offsets of one text."""
    def __init__(self, text: str) -> None:
        self.n = len(text)
        self.astral = [i for i, ch in enumerate(text) if ord(ch) > 0xFFFF]

    def to16(self, i: int) -> int:
        return i + bisect.bisect_left(self.astral, i)

    def from16(self, j: int) -> int:
        # the code point index whose UTF-16 offset is j (a j inside a surrogate pair rounds down)
        lo, hi = 0, self.n
        while lo < hi:
            m = (lo + hi + 1) // 2
            if self.to16(m) <= j:
                lo = m
            else:
                hi = m - 1
        return lo


_TR = {"‘": "'", "’": "'", "‛": "'", "′": "'", "`": "'", "“": '"', "”": '"', "„": '"',
       "″": '"', "–": "-", "—": "-", "‑": "-", "−": "-", " ": " "}


def _norm(text: str) -> tuple[str, list[int]]:
    """Lower case, one kind of quote and dash, spaces collapsed -> (normalised text, original index of each char)."""
    out, idx = [], []
    space = False
    for i, ch in enumerate(text):
        ch = _TR.get(ch, ch)
        if ch == "…":
            for c in "...":
                out.append(c); idx.append(i)
            space = False
            continue
        if ch.isspace():
            if space:
                continue
            space = True
            out.append(" "); idx.append(i)
            continue
        space = False
        out.append(ch.lower()); idx.append(i)
    return "".join(out), idx


def locate(text: str, quote: str, start=None, end=None, norm_cache: dict | None = None) -> tuple[int, int, str] | None:
    """Where the quote is: its own offsets if they still hold it, else the nearest exact match, else a loose match."""
    if not quote:
        if isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(text):
            return start, end, "offsets"
        return None
    if isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(text) and text[start:end] == quote:
        return start, end, "exact"
    want = start if isinstance(start, int) else 0
    hits, i = [], text.find(quote)
    while i >= 0:
        hits.append(i)
        i = text.find(quote, i + 1)
    if hits:
        s = min(hits, key=lambda h: abs(h - want))
        return s, s + len(quote), "moved" if isinstance(start, int) else "found"
    if norm_cache is not None and "t" in norm_cache:
        nt, idx = norm_cache["t"]
    else:
        nt, idx = _norm(text)
        if norm_cache is not None:
            norm_cache["t"] = (nt, idx)
    nq = _norm(quote)[0].strip()
    if not nq:
        return None
    hits, i = [], nt.find(nq)
    while i >= 0:
        hits.append(i)
        i = nt.find(nq, i + 1)
    if not hits:
        return None
    h = min(hits, key=lambda x: abs(idx[x] - want))
    s, e = idx[h], idx[h + len(nq) - 1] + 1
    return s, e, "loose"


# ---------------------------------------------------------------- pictures named in a span (refs and frames)
def _project_dirs(kit: Path) -> list[Path]:
    from app.config import CFG
    from app.services import kit_thumbs as T
    return [Path(CFG.dataDir) / "projects" / p / "media" for p in T.kit_projects(kit)]


def full_mid(kit: Path, mid: str) -> str | None:
    """A Flow media id (or its first 8 characters) -> the full id, from the kit's project folders."""
    mid = (mid or "").strip().lower()
    if MID_RE.match(mid):
        return mid
    if not PREFIX_RE.match(mid):
        return None
    from app.services import kit_thumbs as T
    for d in _project_dirs(kit):
        for stem in T._listing(d):
            if stem.startswith(mid) and MID_RE.match(stem):
                return stem
    return None


def picture(kit: Path, slug: str, pic) -> dict | None:
    """{label, path | media, clean_path?, clean_media?} -> {label, src, thumb, kind: file|media, missing?, clean?}.
    `clean_path` / `clean_media`: the same reference without its captions (made on Flow), shown next to it."""
    out = _picture(kit, slug, pic)
    if out is None or not isinstance(pic, dict):
        return out
    for alt in ({"path": pic.get("clean_path")}, {"media": pic.get("clean_media")}):
        if not any(alt.values()):
            continue
        c = _picture(kit, slug, alt)
        if c and not c.get("missing"):
            out["clean"] = {k: c[k] for k in ("kind", "src", "thumb", "path", "media") if c.get(k)}
            break
    return out


def _picture(kit: Path, slug: str, pic) -> dict | None:
    if not isinstance(pic, dict):
        return None
    from urllib.parse import quote
    s = quote(slug)
    out = {k: pic.get(k) for k in ("id", "label", "note") if pic.get(k)}
    rel = pic.get("path") or pic.get("file")
    media = pic.get("media") or pic.get("mediaId")
    if isinstance(rel, str) and rel:
        rel = rel.replace("\\", "/")
        p = inside(kit, rel)
        if p is None and Path(rel).is_absolute():         # an absolute path inside the kit still works
            try:
                rel = Path(rel).resolve().relative_to(kit.resolve()).as_posix()
                p = inside(kit, rel)
            except ValueError:
                p = None
        if p is None or p.suffix.lower() not in IMAGE_EXT:
            return {**out, "missing": True, "path": str(pic.get("path") or "")}
        q = "/".join(quote(x) for x in rel.split("/"))
        out.update({"kind": "file", "path": rel, "src": f"/api/kits/{s}/kfile/{q}", "thumb": f"/api/kits/{s}/kfile/{q}?thumb=1"})
        if not p.is_file():
            out["missing"] = True
        return out
    if isinstance(media, str) and media:
        mid = full_mid(kit, media)
        if not mid:
            return {**out, "missing": True, "media": media}
        out.update({"kind": "media", "media": mid, "src": f"/api/kits/{s}/media/{mid}", "thumb": f"/api/kits/{s}/thumb/{mid}.webp"})
        return out
    return None


# ---------------------------------------------------------------- the whole document
def _paths(kit: Path) -> dict:
    return {"doc": kit / "document.json", "req": kit.joinpath(*REQ_FILE), "instr": kit / "claude_instructions.md"}


def requests_list(kit: Path) -> list[dict]:
    d = _read_json(_paths(kit)["req"], [])
    if isinstance(d, dict):
        d = d.get("requests") or []
    return [r for r in d if isinstance(r, dict)] if isinstance(d, list) else []


def rev(kit: Path) -> str:
    p = _paths(kit)
    doc = _read_json(p["doc"], {}) if p["doc"].exists() else {}
    sf = script_file(kit, doc if isinstance(doc, dict) else None)
    return "-".join(str(x) for x in (_mt(p["doc"]), _mt(sf) if sf else 0, _mt(p["req"]), _mt(p["instr"])))


def build(kit: Path, slug: str) -> dict:
    p = _paths(kit)
    r = rev(kit)
    hit = _cache.get(str(kit))
    if hit and hit[0][0] == r:
        return hit[1]
    raw = _read_json(p["doc"], None) if p["doc"].exists() else None
    problems: list[str] = []
    if p["doc"].exists() and not isinstance(raw, dict):
        problems.append("document.json could not be read (Claude may be writing it right now).")
    doc = raw if isinstance(raw, dict) else {}
    sf = script_file(kit, doc)
    text = read_script(sf)
    u = U16(text)
    nc: dict = {}
    spans = []
    for i, sp in enumerate(doc.get("spans") or []):
        if not isinstance(sp, dict):
            continue
        sid = str(sp.get("id") or f"S{i + 1}")[:24]
        quote = str(sp.get("quote") or "")
        loc = locate(text, quote, sp.get("start"), sp.get("end"), nc) if text else None
        kind = str(sp.get("kind") or "broll").lower()
        status = str(sp.get("status") or "idea").lower()
        refs = [x for x in (picture(kit, slug, q) for q in sp.get("refs") or []) if x]
        frames = [x for x in (picture(kit, slug, q) for q in sp.get("frames") or []) if x]
        out = {"id": sid, "quote": quote, "kind": kind if kind in KINDS else "broll", "kindRaw": kind,
               "status": status if status in STATUSES else "idea", "statusRaw": status,
               "title": str(sp.get("title") or ""), "thinking": str(sp.get("thinking") or ""),
               "thinkingHtml": _markdown(str(sp.get("thinking") or "")) if sp.get("thinking") else "",
               "refs": refs, "frames": frames, "placed": loc is not None, "order": i}
        for k in ("section", "line", "item", "updated", "scene"):
            if sp.get(k) not in (None, ""):
                out[k] = sp[k]
        if loc:
            s, e, how = loc
            out.update({"start": s, "end": e, "s16": u.to16(s), "e16": u.to16(e), "how": how})
        spans.append(out)
    spans.sort(key=lambda x: (not x["placed"], x.get("start", 0), -x.get("end", 0), x["order"]))
    reqs = []
    for q in requests_list(kit):
        st = str(q.get("status") or "new")
        if st == "withdrawn":
            continue
        loc = locate(text, str(q.get("quote") or ""), q.get("start"), q.get("end"), nc) if text else None
        x = {k: q.get(k) for k in ("id", "quote", "note", "at", "status", "answer", "span")}
        x["status"] = st
        x["placed"] = loc is not None
        if loc:
            x.update({"start": loc[0], "end": loc[1], "s16": u.to16(loc[0]), "e16": u.to16(loc[1])})
        reqs.append(x)
    instr = p["instr"]
    out = {"rev": r, "scriptFile": sf.relative_to(kit).as_posix() if sf else None, "script": text,
           "updated": doc.get("updated"), "hasDocument": p["doc"].exists(), "spans": spans, "requests": reqs,
           "statusNote": str(doc.get("status_note") or "").strip(),
           "sourceNote": str(doc.get("source_note") or "").strip(),
           "instructions": {"text": instr.read_text(encoding="utf-8", errors="replace") if instr.is_file() else "",
                            "at": int(instr.stat().st_mtime) if instr.is_file() else None},
           "problems": problems}
    _cache[str(kit)] = ((r,), out)
    return out


# ---------------------------------------------------------------- the user's b-roll requests
def _next_id(reqs: list[dict]) -> str:
    n = 0
    for q in reqs:
        m = re.match(r"^U(\d+)$", str(q.get("id") or ""))
        if m:
            n = max(n, int(m.group(1)))
    return f"U{n + 1:02d}"


def add_request(kit: Path, s16: int, e16: int, quote: str, note: str) -> dict:
    doc = _read_json(kit / "document.json", {})
    text = read_script(script_file(kit, doc if isinstance(doc, dict) else None))
    if not text:
        raise ValueError("this kit has no script (brief/script.txt)")
    u = U16(text)
    s, e = u.from16(int(s16)), u.from16(int(e16))
    if not (0 <= s < e <= len(text)):
        raise ValueError("the selection is outside the script")
    if quote and text[s:e] != quote:                       # the script changed under the page: find the words again
        loc = locate(text, quote, s, e)
        if not loc:
            raise ValueError("the selected words are no longer in the script")
        s, e = loc[0], loc[1]
    f = kit.joinpath(*REQ_FILE)
    reqs = requests_list(kit)
    rec = {"id": _next_id(reqs), "quote": text[s:e], "start": s, "end": e, "note": note.strip()[:4000], "at": iso_now_z(),
           "status": "new", "by": "page"}
    reqs.append(rec)
    _write_json(f, reqs)
    return rec


def change_request(kit: Path, rid: str, *, note: str | None = None, withdraw: bool = False) -> dict:
    f = kit.joinpath(*REQ_FILE)
    reqs = requests_list(kit)
    rec = next((q for q in reqs if q.get("id") == rid), None)
    if rec is None:
        raise LookupError(f"no request {rid}")
    if withdraw:
        rec["status"] = "withdrawn"                      # kept in the file (nothing is deleted); Claude skips it
        rec["withdrawn_at"] = iso_now_z()
    if note is not None:
        rec["note"] = note.strip()[:4000]
        rec["edited_at"] = iso_now_z()
        if rec.get("status") == "done":
            rec["status"] = "new"                        # a changed request is new again for Claude
    _write_json(f, reqs)
    return rec


def pending(kit: Path) -> int:
    return sum(1 for q in requests_list(kit) if (q.get("status") or "new") == "new")


def section(kit: Path) -> dict:
    doc = _read_json(kit / "document.json", {}) if (kit / "document.json").exists() else {}
    n = len([s for s in (doc.get("spans") or []) if isinstance(s, dict)]) if isinstance(doc, dict) else 0
    return {"id": "document", "label": "Document", "view": "document", "icon": "note-pencil",
            "sub": "Our script with Claude's b-roll plan, your b-roll requests and the instructions.",
            "groups": [], "items": [], "count": n, "hasDocument": (kit / "document.json").exists(),
            "hasScript": script_file(kit, doc if isinstance(doc, dict) else None) is not None}
