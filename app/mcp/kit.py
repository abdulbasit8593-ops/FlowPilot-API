"""Ad-production kits for the MCP (docs/FLOW_SKILL_PLAN.md).

A kit is one ad: the script, the cast, the style blocks and one record per shot,
written once by the agent as Python data in ``<kit>/kit.py`` (schema: the
flow-animation-skill, assets/kit_template/kit.py). The server does everything
mechanical around that file so prompts never travel through the agent's
context twice:

* ``validate``  - the VO slices rebuild the script word for word, references
                  and style keys exist, prompts are unique and within limits,
                  filter-trigger words are flagged;
* ``render``    - placeholders ({MB}, {#MB}, {F_B05}) become numbered image
                  references, style DNA and the no-text clause are appended;
* ``items``     - flow_generate(kit=..., stage=...) builds the generation items
                  from the kit (model, ratio, seconds, references) by stage:
                  sheets -> frames -> end frames -> videos;
* ``plan``      - which ids are ready for the next stage (their sheets / frames
                  are approved) and which wait for review;
* ``status``    - one compact table joining the kit with the ledger (attempts,
                  outputs) and the review marks;
* marks         - approve / redo / notes, set from the review page
                  (GET /kits/<slug>) or from chat, stored in ``state.json``;
* ``collect``   - approved outputs copied into ``<kit>/deliver`` under clip
                  names plus the prompt sheet and the edit spec.

Tags in the Flow project: sheets and frames use the id itself (``C1``, ``B07``),
end frames ``B07_end``, videos ``B07_v``. One Flow project per kit.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import time
import traceback
from pathlib import Path

from app.config import CFG
from app.engine.settings import (IMAGE_MODELS, IMAGE_RATIOS, OMNI_SECONDS as _OMNI_SECONDS, VIDEO_MODELS, VIDEO_RATIOS, canonical_model,
                                 image_ratio_problem, lengths_text)
from app.logger import iso_now_z
from app.mcp.ledger import ledger, normalize_prompt

STAGES = ("sheet", "frame", "end", "video")
# ledger attempt statuses that mean "still working" (the kit never binds a redo to one of these and never re-queues it)
IN_FLIGHT = ("queued", "preparing", "submitting", "blocked", "submitted", "generating", "queued_flow", "reconciling")
MARKS = ("approve", "redo", "")
PH = re.compile(r"\{(#?)([A-Z][A-Za-z0-9_]*)\}")      # {MB}, {#MB}, {F_B03}, {F_E1a}
LEFTOVER_RE = re.compile(r"\{[^{}\s]+\}")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")
WPS = 2.8                      # spoken words per second (cut-length estimate)
PROMPT_WARN = 2000
PROMPT_MAX = 3900
VIDEO_SECONDS = ("4", "6", "8")
OMNI_SECONDS = tuple(str(s) for s in _OMNI_SECONDS)     # Omni 1.2 Flash: 3 to 15 s (Omni 1.1 made 4, 6, 8, 10 until 2026-12-05)
# Words that tripped Flow's / Higgsfield's filters in past kits (warnings, not errors). Single words match whole
# words ("blood" but not "bloodstream"); a trailing '*' matches a prefix ("erect*" -> erection).
TRIGGER_WORDS = ["shirtless", "naked", "nude", "bare belly", "bare chest", "bare-chested", "topless", "lingerie", "underwear",
                 "in bed together", "on top of", "straddl*", "kissing", "neck kiss", "handcuff*", "blood", "gun", "crotch",
                 "pelvis close-up", "see-through torso", "erect*", "bulge", "thong", "bikini"]
TRIGGER_RES = [(w, re.compile((r"\b" + re.escape(w.rstrip("*")) + ("" if w.endswith("*") else r"\b")) if " " not in w else re.escape(w), re.I))
               for w in TRIGGER_WORDS]
NO_TEXT_HINT = ("no captions", "no text", "no subtitles", "no labels", "no words", "no other text")


class KitError(ValueError):
    pass


# ---------------------------------------------------------------- folders
def kits_root() -> Path:
    d = CFG.kits_dir
    d.mkdir(parents=True, exist_ok=True)
    return d


def kit_dir(slug: str) -> Path:
    return kits_root() / slug


def list_kits() -> list[dict]:
    out = []
    for d in sorted(kits_root().iterdir()) if kits_root().is_dir() else []:
        if not d.is_dir() or not (d / "kit.py").exists():
            continue
        st = _load_json(d / "state.json", {})
        out.append({"slug": d.name, "title": st.get("title"), "project8": (st.get("project") or "")[:8] or None,
                    "updated": st.get("updatedAt"), "path": str(d)})
    return out


def _load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _atomic_write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------- review history (every mark write, any route)
REVIEW_LOG = "review_log.jsonl"


def kept_approval(prev: dict | None, rec: dict | None) -> dict | None:
    """The approval a mark write replaces, kept on the new record as `was` (2026-10-29: a redo click on the page erased
    which take the user had approved). A later write that is still not an approval carries the earlier `was` along."""
    prev, rec = prev or {}, rec or {}
    if prev.get("mark") == "approve" and prev.get("mediaId") and \
            (rec.get("mark") != "approve" or rec.get("mediaId") != prev.get("mediaId")):
        return {k: prev[k] for k in ("mark", "mediaId", "attempt", "at") if prev.get(k)}
    if rec.get("mark") != "approve" and isinstance(prev.get("was"), dict):
        return prev["was"]
    return None


def log_review(kit_path: Path, part: str, old: dict | None, new: dict | None, by: str = "agent") -> None:
    """One line per mark write in <kit>/review_log.jsonl - append-only, never rewritten: the marks files keep only the
    latest record, this keeps every one (time, part, old and new, media, note)."""
    def brief(r):
        return {k: r.get(k) for k in ("mark", "mediaId", "note", "attempt") if r and r.get(k) not in (None, "")} if r else None
    new_b, old_b = brief(new), brief(old)
    line = {"at": iso_now_z(), "part": part, "old": old_b, "new": new_b, "media": (new or {}).get("mediaId") or (old or {}).get("mediaId"),
            "note": (new or {}).get("note"), "by": by}
    if (new or {}).get("was"):
        line["was"] = new["was"]
    try:
        kit_path.mkdir(parents=True, exist_ok=True)
        with open(kit_path / REVIEW_LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError:
        pass


def words(s: str) -> int:
    """Spoken words: runs of letters / digits in any script; an apostrophe inside a word (straight or curly: "wasn't",
    "wasn’t") does not split it, so the clip length never flips on a pasted quote mark or an accent."""
    return len(re.findall(r"[^\W_]+(?:['’‘ʼ][^\W_]+)*", s or ""))


def _check_text_fields(where: str, rec: dict, fields: tuple[str, ...]) -> None:
    """Every text field a kit record carries must be a string: a stray comma after a parenthesised multi-line string
    turns it into a tuple, which would surface as a raw TypeError deep inside render / validate."""
    for f in fields:
        v = rec.get(f)
        if v is not None and not isinstance(v, str):
            hint = " (a stray comma inside the parentheses makes a tuple of strings)" if isinstance(v, tuple) else ""
            raise KitError(f"{where}: {f} must be a string, not {type(v).__name__}{hint}")


def _check_list_fields(where: str, rec: dict, fields: tuple[str, ...]) -> None:
    for f in fields:
        v = rec.get(f)
        if v is None:
            continue
        if not isinstance(v, (list, tuple)) or not all(isinstance(x, str) for x in v):
            raise KitError(f"{where}: {f} must be a list of strings, not {type(v).__name__}")


def _cycle(graph: dict[str, list[str]]) -> list[str] | None:
    """The first cycle in a small directed graph (ids -> the ids they depend on), or None."""
    state: dict[str, int] = {}
    path: list[str] = []

    def visit(n: str) -> list[str] | None:
        if state.get(n) == 1:
            return path[path.index(n):] + [n]
        if state.get(n) == 2:
            return None
        state[n] = 1
        path.append(n)
        for m in graph.get(n, []):
            found = visit(m)
            if found:
                return found
        path.pop()
        state[n] = 2
        return None

    for node in graph:
        found = visit(node)
        if found:
            return found
    return None


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def cut_len(vo: str) -> float | None:
    if not vo or vo.strip().startswith("("):
        return None
    return round(max(1.2, words(vo) / WPS + 0.2), 1)


def cap_sentences(t: str) -> str:
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), t)


def auto_seconds(vo: str, allowed: tuple[str, ...], minimum: int = 4) -> int:
    """The shortest allowed clip length that covers the spoken slice (plus a little air)."""
    need = (cut_len(vo) or 1.2) + 0.3
    for s in allowed:
        if int(s) >= minimum and int(s) >= need:
            return int(s)
    return int(allowed[-1])


def prompt_hash(p: str) -> str:
    return hashlib.sha1(normalize_prompt(p).encode()).hexdigest()[:12]


# ---------------------------------------------------------------- the kit
class Kit:
    stages = STAGES                 # a category's kit (app/mcp/ugc.py) has its own
    category = "animation"

    def __init__(self, slug: str, path: Path | None = None) -> None:
        if not SLUG_RE.match(slug or ""):
            raise KitError(f"kit slug '{slug}' must match {SLUG_RE.pattern}")
        self.slug = slug
        self.path = Path(path) if path else kit_dir(slug)
        self.file = self.path / "kit.py"
        self.state_file = self.path / "state.json"
        self.state: dict = _load_json(self.state_file, {})
        self.state.setdefault("slug", slug)
        self.state.setdefault("marks", {})          # "stage:id" -> {mark, note, at, attempt, mediaId}
        self.state.setdefault("project", None)
        self.state.setdefault("created", iso_now_z())
        self.state.setdefault("events", [])
        self.kd = None
        self.clips: dict[str, dict] = {}
        self.clip_ids: list[str] = []
        self.sheets: dict[str, dict] = {}
        self.sheet_ids: list[str] = []
        self.cast: dict[str, dict] = {}
        self.cont: dict[str, str] = {}
        self.format: dict = {}
        self.load_error: str | None = None

    # ------------------------------------------------------------ persistence
    def save(self) -> None:
        self.state["updatedAt"] = iso_now_z()
        _atomic_write(self.state_file, self.state)

    def event(self, text: str) -> None:
        self.state["events"].append({"at": iso_now_z(), "text": text})
        del self.state["events"][:-60]
        self.save()

    @property
    def project(self) -> str | None:
        return self.state.get("project")

    def exists(self) -> bool:
        return self.file.exists()

    def has_attempts(self) -> bool:
        """Any ledger attempt under this kit's current tags in its project?"""
        if not self.project or self.kd is None:
            return False
        return any(self._latest(st, cid) for st in self.stages for cid in self.ids_of(st))

    # ------------------------------------------------------------ loading
    def load(self) -> "Kit":
        if not self.file.exists():
            raise KitError(f"{self.file} does not exist - create the kit first (flow_kit action='new') and write kit.py.")
        name = f"fp_kit_{self.slug}_{int(time.time() * 1000)}"
        spec = importlib.util.spec_from_file_location(name, self.file)
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
        except Exception as err:
            tb = traceback.format_exc().strip().splitlines()
            raise KitError(f"kit.py failed to import: {type(err).__name__}: {err} ({tb[-3].strip() if len(tb) >= 3 else ''})") from err
        finally:
            sys.modules.pop(name, None)
        self.kd = mod
        if str(getattr(mod, "CATEGORY", "") or "").lower() == "ugc" and type(self) is Kit:
            from app.mcp.ugc import UgcKit      # AI UGC + B-Rolls: avatar frames and spoken lines (studio phase 2)
            self.__class__ = UgcKit
        try:
            self._read(mod)
        except KitError:
            raise
        except Exception as err:  # noqa: BLE001 - a block of the wrong shape is the agent's input error, never a traceback
            raise KitError(f"kit.py cannot be read: {type(err).__name__}: {str(err)[:200]} (compare the block with the example kit)") from err
        return self

    def _read(self, mod) -> None:
        """Every block of kit.py into the Kit, each checked for its shape (a stray comma, a list where a dict belongs)."""
        raw_clips = getattr(mod, "CLIPS", []) or []
        if not isinstance(raw_clips, (list, tuple)):
            raise KitError(f"CLIPS must be the list of clip(...) records (CLIPS = C), not {type(raw_clips).__name__}")
        clips = list(raw_clips)
        self.clips, self.clip_ids, self.dup_clip_ids = {}, [], []
        for c in clips:
            if not isinstance(c, dict) or not c.get("id") or not isinstance(c.get("id"), str):
                raise KitError("every clip needs a string id (use clip(id=..., ...))")
            cid = c["id"]
            _check_text_fields(f"clip {cid}", c, ("vo", "start", "video", "end", "sound", "reg", "note", "model", "image_model", "vdna", "aspect", "section", "resolution"))
            _check_list_fields(f"clip {cid}", c, ("refs", "dna"))
            if cid in self.clips:
                self.dup_clip_ids.append(cid)          # the later definition wins; validate() reports it
            else:
                self.clip_ids.append(cid)
            self.clips[cid] = c
        self.sheets, self.sheet_ids, self.dup_sheet_ids = {}, [], []
        raw_sheets = getattr(mod, "SHEETS", []) or []
        if not isinstance(raw_sheets, (list, tuple)):
            raise KitError(f"SHEETS must be a list of dict(id=..., ...) records, not {type(raw_sheets).__name__}")
        for s in list(raw_sheets):
            if not isinstance(s, dict) or not s.get("id") or not isinstance(s.get("id"), str):
                raise KitError("every sheet needs a string id")
            sid = s["id"]
            _check_text_fields(f"sheet {sid}", s, ("name", "kind", "prompt", "body", "pose", "expr", "card_name", "head", "aspect"))
            _check_list_fields(f"sheet {sid}", s, ("attach", "dna"))
            if s.get("source") is not None and not isinstance(s["source"], str) and not (isinstance(s["source"], (list, tuple)) and all(isinstance(x, str) for x in s["source"])):
                raise KitError(f"sheet {sid}: source must be an absolute path or a list of paths")
            if s.get("card") is not None and not (isinstance(s["card"], (list, tuple)) and all(isinstance(x, (list, tuple)) and len(x) == 2 for x in s["card"])):
                raise KitError(f"sheet {sid}: card must be a list of (label, value) pairs")
            if sid in self.sheets:
                self.dup_sheet_ids.append(sid)
            else:
                self.sheet_ids.append(sid)
            self.sheets[sid] = s
        cast = getattr(mod, "CAST", {}) or {}
        if not isinstance(cast, dict) or not all(isinstance(v, dict) for v in cast.values()):
            raise KitError("CAST must be a dict of key -> dict(name=..., sheet=..., long=...)")
        for key, v in cast.items():
            _check_text_fields(f"CAST {key}", v, ("name", "sheet", "long", "short"))
        self.cast = dict(cast)
        cont = getattr(mod, "CONT", {}) or {}
        if not isinstance(cont, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in cont.items()):
            raise KitError("CONT must be a dict of 'F_<id>' -> '<clip id>'")
        self.cont = dict(cont)
        for name in ("DNA", "VDNA"):
            d = getattr(mod, name, {}) or {}
            if not isinstance(d, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in d.items()):
                raise KitError(f"{name} must be a dict of KEY -> text")
        hooks = getattr(mod, "HOOKS", []) or []
        if not isinstance(hooks, (list, tuple)) or not all(isinstance(h, (list, tuple)) and len(h) == 2 and isinstance(h[0], str) and isinstance(h[1], (list, tuple))
                                                            and all(isinstance(x, (list, tuple)) and len(x) == 2 and isinstance(x[0], str) and isinstance(x[1], str) for x in h[1]) for h in hooks):
            raise KitError("HOOKS must be a list of (hook id, [(clip id, vo slice), ...])")
        body = getattr(mod, "BODY", []) or []
        if not isinstance(body, (list, tuple)) or not all(isinstance(x, str) for x in body):
            raise KitError("BODY must be a list of strings (one per line)")
        body_map = getattr(mod, "BODY_MAP", []) or []
        if not isinstance(body_map, (list, tuple)) or not all(isinstance(m, (list, tuple)) and len(m) == 2 and isinstance(m[0], int) and isinstance(m[1], (list, tuple)) for m in body_map):
            raise KitError("BODY_MAP must be a list of (line index, [clip ids])")
        sections = getattr(mod, "SECTIONS", []) or []
        if not isinstance(sections, (list, tuple)) or not all(isinstance(s, (list, tuple)) and len(s) == 4 for s in sections):
            raise KitError("SECTIONS must be a list of (title, first clip id, last clip id, blurb)")
        fmt = getattr(mod, "FORMAT", {}) or {}
        if not isinstance(fmt, dict):
            raise KitError("FORMAT must be a dict")
        self.format = {"aspect": "9:16", "seconds": 4, "sheet_model": CFG.kitSheetModel, "frame_model": CFG.kitFrameModel,
                       "video_model": CFG.kitVideoModel, "realistic_model": CFG.kitRealisticModel, "frame_quantity": 1,
                       "safe_45": False} | dict(fmt)
        self.state["title"] = getattr(mod, "TITLE", None) or self.state.get("title") or self.slug
        self.state["brand"] = getattr(mod, "BRAND", None)
        if getattr(mod, "PROJECT", None) and not self.state.get("project"):
            self.state["project"] = getattr(mod, "PROJECT")

    def g(self, name: str, default=None):
        return getattr(self.kd, name, default) if self.kd is not None else default

    # ------------------------------------------------------------ tags
    def tag(self, stage: str, cid: str) -> str:
        """Ledger tag of a stage/id. A kit that shares its Flow project with others carries a 'slug.' prefix
        (state['tag_prefix'], set by flow_kit(action='new', project=...)) so tags never collide."""
        base = {"sheet": cid, "frame": cid, "end": f"{cid}_end", "video": f"{cid}_v"}[stage]
        return (self.state.get("tag_prefix") or "") + base

    def ids_of(self, stage: str) -> list[str]:
        if stage == "sheet":
            return list(self.sheet_ids)
        if stage == "end":
            return [c for c in self.clip_ids if self.clips[c].get("end")]
        return list(self.clip_ids)

    def _is_realistic(self, c: dict) -> bool:
        return bool(c.get("realistic")) or "omni" in str(c.get("model") or "").lower()

    def clip_seconds(self, c: dict) -> int:
        """Explicit seconds, else the shortest allowed length that covers the VO slice (FORMAT seconds = minimum)."""
        allowed = OMNI_SECONDS if self._is_realistic(c) else VIDEO_SECONDS
        if c.get("seconds"):
            return int(str(c["seconds"]).replace("s", ""))
        return auto_seconds(c.get("vo", ""), allowed, int(str(self.format.get("seconds") or 4).replace("s", "")))

    # ------------------------------------------------------------ rendering
    def _cast_refs(self, refs: list[str]) -> list[str]:
        return [r for r in refs if not r.startswith("F_") and r != "@FRAME"]

    def fill(self, text: str, refs: list[str], mode: str) -> str:
        """mode 'image': first mention -> long tag with Image n, later -> name; {#X} -> Image n; F_ -> Image n.
        mode 'video': names only (the start frame carries identity; no numbered images in frames mode)."""
        seen: set[str] = set()

        def idx(key: str) -> int:
            if key not in refs:
                raise KitError(f"placeholder {{{key}}} is not in this clip's refs {refs}")
            return refs.index(key) + 1

        def rep(m: re.Match) -> str:
            hashed, key = m.group(1), m.group(2)
            if key == "FRAME":
                return f"Image {idx('@FRAME')}" if mode == "image" else "the start frame"
            if key.startswith("F_"):
                if key not in self.cont:
                    raise KitError(f"unknown continuity placeholder {{{key}}} (not in CONT)")
                if mode != "image":
                    raise KitError(f"{{{key}}} cannot be used in video text: frames mode attaches only the start frame - describe the set in words")
                return f"Image {idx(key)}"
            cast = self.cast.get(key)
            if cast is None:
                raise KitError(f"unknown placeholder {{{key}}} (not in CAST or CONT)")
            if mode != "image":
                return cast.get("name") or key
            if hashed:
                return f"Image {idx(key)}"
            if key in seen:
                return cast.get("name") or key
            seen.add(key)
            long = cast.get("long") or cast.get("name") or key
            return long.replace("{n}", str(idx(key)))

        return PH.sub(rep, text or "")

    def _dna(self, keys: list[str] | None) -> str:
        dna = self.g("DNA", {}) or {}
        out = []
        for k in keys or []:
            if k not in dna:
                raise KitError(f"unknown DNA key '{k}'")
            out.append(dna[k].strip())
        return " ".join(out)

    def sheet_prompt(self, sid: str) -> tuple[str, list[str]]:
        """-> (prompt, refs) where refs are sheet ids (tags) or absolute file paths, in Image order."""
        s = self.sheets[sid]
        refs: list[str] = []
        for a in s.get("attach") or []:
            refs.append(a)
        for src in ([s["source"]] if isinstance(s.get("source"), str) else list(s.get("source") or [])):
            refs.append(src)
        dna = self.g("DNA", {}) or {}
        if (s.get("kind") or "character") == "product" or s.get("prompt"):
            prompt = s.get("prompt") or ""
            if s.get("dna"):
                prompt += " " + self._dna(s["dna"])
            return cap_sentences(norm(prompt)), refs
        head_t = s.get("head") or self.g("SHEET_HEAD", "") or ""
        if not head_t:
            raise KitError(f"sheet {sid}: SHEET_HEAD is missing (or give the sheet its own prompt)")
        card = ", ".join(f"'{str(a).upper()}: {str(b).upper()}'" for a, b in (s.get("card") or []))
        head = head_t.format(pose=s.get("pose", "smiling at the viewer"), expr=s.get("expr", "warm, friendly"),
                             name=(s.get("card_name") or s.get("name") or sid).upper(), card=card or "no card")
        body = s.get("body") or ""
        sheet_dna = dna.get("SHEET", "")
        if s.get("dna"):
            sheet_dna = self._dna(s["dna"])
        return cap_sentences(norm(f"{head} {body} {sheet_dna}")), refs

    def frame_prompt(self, cid: str) -> tuple[str, list[str]]:
        c = self.clips[cid]
        refs = list(c.get("refs") or [])
        cast_refs = self._cast_refs(refs)
        pre = "Use the attached reference images for exact character and product design. " if cast_refs else ""
        for r in refs:
            if r.startswith("F_"):
                src = self.cont.get(r)
                if not src:
                    raise KitError(f"{cid}: continuity ref {r} is not in CONT")
                pre += f"Image {refs.index(r) + 1} is my approved {src} frame: keep the same set, design and camera angle. "
        dna = self._dna(c.get("dna"))
        safe = ""
        if self.format.get("safe_45") and (self.g("DNA", {}) or {}).get("SAFE"):
            safe = " " + (self.g("DNA", {}) or {})["SAFE"].strip()
        return cap_sentences(norm(f"{pre}{self.fill(c.get('start', ''), refs, 'image')} {dna}{safe}")), refs

    def end_prompt(self, cid: str) -> tuple[str, list[str]]:
        """Image 1 = the approved start frame, then the cast sheets, then the clip's continuity frames (so {F_B03} works in
        end text as the template promises); the framing names the clip's own aspect."""
        c = self.clips[cid]
        all_refs = list(c.get("refs") or [])
        refs = ["@FRAME"] + self._cast_refs(all_refs) + [r for r in all_refs if r.startswith("F_")]
        aspect = c.get("aspect") or self.format["aspect"]
        pre = ("Image 1 is the start frame of this exact shot: keep the same set, camera position, angle and lens, lighting, "
               f"colors and characters, and the same {aspect} framing. Change only what follows, and nothing else: ")
        for r in refs:
            if r.startswith("F_"):
                src = self.cont.get(r)
                if not src:
                    raise KitError(f"{cid}: continuity ref {r} is not in CONT")
                pre += f"Image {refs.index(r) + 1} is my approved {src} frame: keep its set and design. "
        dna = self._dna(c.get("dna"))
        return cap_sentences(norm(f"{pre}{self.fill(c.get('end', ''), refs, 'image')} {dna}")), refs

    def video_prompt(self, cid: str) -> str:
        c = self.clips[cid]
        vdna = self.g("VDNA", {}) or {}
        key = c.get("vdna") or ("CHAR" if "CHAR" in vdna else None)
        tail = vdna.get(key, "") if key else ""
        if key and key not in vdna:
            raise KitError(f"{cid}: unknown VDNA key '{key}'")
        sound = c.get("sound") or "quiet natural room tone"
        text = self.fill(c.get("video", ""), list(c.get("refs") or []), "video")
        # a talking clip (talk=True, or a VDNA key starting with TALK): Veo speaks the quoted line and lip-syncs it,
        # so the usual "no speech" clause would contradict the prompt
        if c.get("talk") or str(key or "").upper().startswith("TALK"):
            voice = "No music. Only the character saying the quoted line speaks, lips in sync with the words; everyone else stays silent."
        else:
            voice = "No speech, no music, nobody lip-syncs."
        return cap_sentences(norm(f"{text} Sound: {sound.rstrip('.')}. {voice} {tail}"))

    def rendered(self, stage: str, cid: str) -> tuple[str, list[str]]:
        if stage == "sheet":
            return self.sheet_prompt(cid)
        if stage == "frame":
            return self.frame_prompt(cid)
        if stage == "end":
            return self.end_prompt(cid)
        return self.video_prompt(cid), []

    # ------------------------------------------------------------ ledger joins
    def _shot(self, stage: str, cid: str) -> dict | None:
        if not self.project:
            return None
        return ledger.shot(self.project, self.tag(stage, cid))

    def _latest(self, stage: str, cid: str) -> dict | None:
        s = self._shot(stage, cid)
        return s["attempts"][-1] if s and s.get("attempts") else None

    def _latest_finished(self, stage: str, cid: str) -> dict | None:
        """The newest attempt that is no longer working - the one the user can have seen."""
        s = self._shot(stage, cid)
        for a in reversed((s or {}).get("attempts") or []):
            if a.get("status") not in IN_FLIGHT:
                return a
        return None

    def mark(self, stage: str, cid: str) -> dict | None:
        return self.state["marks"].get(f"{stage}:{cid}")

    def chosen_media(self, stage: str, cid: str) -> str | None:
        """The approved output, else the LAST complete output of the latest attempt (the one the review page shows large,
        so a quantity-2 frame approved without a pick is the picture the user looked at)."""
        m = self.mark(stage, cid)
        if m and m.get("mark") == "approve" and m.get("mediaId"):
            if any(o["mediaId"] == m["mediaId"] for o in self._outputs_full(stage, cid)):
                return m["mediaId"]
        a = self._latest(stage, cid)
        if a:
            for o in reversed(a.get("outputs") or []):
                if o.get("state") == "complete" and o.get("mediaId"):
                    return o["mediaId"]
        return None

    def stage_state(self, stage: str, cid: str) -> dict:
        """{state, attempt, outputs, media8, mark, note, progress, error}
        state: missing | queued | generating | failed | generated | approved | redo
        An approval is explicit and sticks to its output: a newer or failed attempt does not undo it
        (`new_take` / `last_attempt_failed` say so); it only lapses when the approved media is gone."""
        a = self._latest(stage, cid)
        m = self.mark(stage, cid) or {}
        out: dict = {"state": "missing"}
        if not a:
            if m.get("mark") == "redo":
                out |= {"state": "redo", "note": m.get("note")}
            return out
        outs = [o for o in (a.get("outputs") or []) if o.get("state") == "complete" and o.get("mediaId")]
        out["attempt"] = a.get("n")
        st = a.get("status")
        if st in ("queued", "preparing", "submitting", "blocked"):
            out["state"] = "queued"
        elif st in ("submitted", "generating", "queued_flow", "reconciling"):
            out["state"] = "generating"
            if a.get("progress") is not None:
                out["progress"] = a["progress"]
        elif st in ("complete", "partial") and outs:
            out["state"] = "generated"
            out["outputs"] = [o["mediaId"] for o in outs]
            out["media8"] = outs[-1]["mediaId"][:8]          # the last output: what the page shows and chosen_media picks
        else:
            out["state"] = "failed"
            if a.get("error"):
                e = a["error"]
                out["error"] = {k: e.get(k) for k in ("code", "kind", "next", "msg") if e.get(k)}
        if m.get("mark") == "approve":
            all_out = {o["mediaId"]: o.get("attempt") for o in self._outputs_full(stage, cid)}
            mid = m.get("mediaId")
            if mid and mid in all_out:
                base = out["state"]
                out["state"] = "approved"
                out["approved8"] = mid[:8]
                out["approved_attempt"] = all_out[mid]
                if base == "generated" and all_out[mid] != a.get("n"):
                    out["new_take"] = a.get("n")            # a newer take exists, unreviewed; the approval stands
                elif base == "failed":
                    out["last_attempt_failed"] = True
                elif base in ("queued", "generating"):
                    out["in_flight"] = base
            # else: the approved media is gone from every attempt -> the mark lapses, state stays as computed
        elif m.get("mark") == "redo":
            # a redo is bound to the newest attempt the user had SEEN (set_mark); a take that landed after the mark, or one
            # still working, is a fresh take awaiting review - never silently re-queued, never hidden behind 'redo'
            if (m.get("attempt") or 0) >= (a.get("n") or 0) and out["state"] not in ("queued", "generating"):
                out["state"] = "redo"
            out["note"] = m.get("note")
            if (m.get("was") or {}).get("mediaId"):
                out["approved_before"] = m["was"]["mediaId"][:8]   # the take the user had approved before this redo
        if m.get("note") and "note" not in out:
            out["note"] = m["note"]
        return out

    # ------------------------------------------------------------ validation
    def validate(self) -> dict:
        errors: list[str] = []
        warnings: list[str] = []
        kd = self.kd
        for req in ("SLUG", "TITLE", "BODY", "CLIPS"):
            if getattr(kd, req, None) in (None, [], ""):
                errors.append(f"{req} is missing")
        if getattr(kd, "SLUG", None) and kd.SLUG != self.slug:
            warnings.append(f"SLUG in kit.py is '{kd.SLUG}' but the folder is '{self.slug}'")
        if self.dup_clip_ids:
            errors.append(f"duplicate clip ids {sorted(set(self.dup_clip_ids))} (the later definition is used)")
        if self.dup_sheet_ids:
            errors.append(f"duplicate sheet ids {sorted(set(self.dup_sheet_ids))} (the later definition is used)")
        for sid in self.sheet_ids:
            if sid in self.clips:
                errors.append(f"id {sid} is both a sheet and a clip")
        # models and ratios (the server would refuse them at generate time; say so now)
        for what, name, kinds in (("FORMAT sheet_model", self.format.get("sheet_model"), IMAGE_MODELS), ("FORMAT frame_model", self.format.get("frame_model"), IMAGE_MODELS),
                                  ("FORMAT video_model", self.format.get("video_model"), VIDEO_MODELS), ("FORMAT realistic_model", self.format.get("realistic_model"), VIDEO_MODELS)):
            if name and canonical_model(name) not in kinds:
                errors.append(f"{what} '{name}' is not a Flow model ({' | '.join(kinds)})")
        if self.format.get("aspect") not in VIDEO_RATIOS:
            errors.append(f"FORMAT aspect '{self.format.get('aspect')}' must be one of {VIDEO_RATIOS} (a clip's frame and its video share it)")
        # cast and sheets
        refs_used: set[str] = {r for c in self.clips.values() for r in (c.get("refs") or [])}
        for key, cast in self.cast.items():
            if not re.match(r"^[A-Z][A-Z0-9_]*$", key):
                errors.append(f"CAST key '{key}' must be UPPERCASE letters/digits")
            if cast.get("sheet") and cast["sheet"] not in self.sheets:
                errors.append(f"CAST {key}: sheet '{cast['sheet']}' does not exist")
            if not cast.get("sheet") and key in refs_used:
                errors.append(f"CAST {key} is attached by a clip (refs) but has no sheet= to attach")
        attach_graph: dict[str, list[str]] = {}
        for sid, s in self.sheets.items():
            if s.get("aspect") and s["aspect"] not in IMAGE_RATIOS:
                errors.append(f"sheet {sid}: aspect '{s['aspect']}' must be one of {IMAGE_RATIOS}")
            elif s.get("aspect") and image_ratio_problem(self.format.get("sheet_model"), s["aspect"]):
                errors.append(f"sheet {sid} (FORMAT sheet_model): {image_ratio_problem(self.format.get('sheet_model'), s['aspect'])}")
            for a in s.get("attach") or []:
                if a not in self.sheets and not Path(str(a)).is_absolute():
                    errors.append(f"sheet {sid}: attach '{a}' is neither a sheet id nor an absolute file path")
                elif a in self.sheets and a == sid:
                    errors.append(f"sheet {sid} attaches itself")
                elif a in self.sheets:
                    attach_graph.setdefault(sid, []).append(a)
            for src in ([s["source"]] if isinstance(s.get("source"), str) else list(s.get("source") or [])):
                if not Path(src).is_absolute():
                    errors.append(f"sheet {sid}: source '{src}' must be an absolute path")
                elif not Path(src).exists():
                    errors.append(f"sheet {sid}: source file not found: {src}")
        cyc = _cycle(attach_graph)
        if cyc:
            errors.append(f"sheets attach each other in a cycle ({' -> '.join(cyc)}): none of them could ever be generated")
        for fk, target in self.cont.items():
            if not fk.startswith("F_"):
                errors.append(f"CONT key '{fk}' must start with F_")
            if target not in self.clips:
                errors.append(f"CONT {fk} -> '{target}' is not a clip")
        cont_graph: dict[str, list[str]] = {}
        for cid, c in self.clips.items():
            for r in c.get("refs") or []:
                if r.startswith("F_") and self.cont.get(r) in self.clips:
                    cont_graph.setdefault(cid, []).append(self.cont[r])
        cyc = _cycle(cont_graph)
        if cyc:
            errors.append(f"continuity references form a cycle ({' -> '.join(cyc)}): each waits for the other's approved frame")
        for title, first, last, _blurb in list(getattr(kd, "SECTIONS", []) or []):
            if first not in self.clips or last not in self.clips:
                errors.append(f"SECTIONS '{title}': '{first}' / '{last}' must be clip ids (the page would drop the section silently)")
            elif self.clip_ids.index(first) > self.clip_ids.index(last):
                errors.append(f"SECTIONS '{title}': '{first}' comes after '{last}'")
        # script rebuild
        hooks = getattr(kd, "HOOKS", []) or []
        hook_lines = getattr(kd, "HOOK_LINES", {}) or {}
        used_by: dict[str, list[str]] = {}
        for hid, shots in hooks:
            if hid not in hook_lines:
                errors.append(f"hook {hid} has no HOOK_LINES entry")
                continue
            text = norm(" ".join(vo for _cid, vo in shots))
            if text != norm(hook_lines[hid]):
                errors.append(f"hook {hid}: the slices do not rebuild the line. slices='{text[:80]}...' line='{norm(hook_lines[hid])[:80]}...'")
            for cid, vo in shots:
                if cid not in self.clips:
                    errors.append(f"hook {hid} uses unknown clip {cid}")
                else:
                    own = norm(self.clips[cid].get("vo", ""))
                    # the clip's own vo drives its seconds, the page text and the edit spec: it must be the slice (a shared
                    # clip may carry a parenthesised placeholder instead)
                    if own != norm(vo) and not own.startswith("("):
                        errors.append(f"hook {hid}: clip {cid} vo='{own[:60]}' differs from its slice '{norm(vo)[:60]}'")
                used_by.setdefault(cid, []).append(hid)
            est = sum(cut_len(vo) or 1.2 for _c, vo in shots)
            if est > 9.5 or est < 3.5:
                warnings.append(f"hook {hid} runs about {est:.1f} s (aim for 4-9 s)")
        body = list(getattr(kd, "BODY", []) or [])
        body_map = list(getattr(kd, "BODY_MAP", []) or [])
        mapped: list[str] = []
        for li, ids in body_map:
            if not (0 <= li < len(body)):
                errors.append(f"BODY_MAP line index {li} is out of range")
                continue
            missing = [i for i in ids if i not in self.clips]
            if missing:
                errors.append(f"BODY_MAP line {li}: unknown clips {missing}")
                continue
            text = norm(" ".join(self.clips[i].get("vo", "") for i in ids))
            if text != norm(body[li]):
                errors.append(f"BODY_MAP line {li} ({', '.join(ids)}): slices='{text[:90]}' vs BODY='{norm(body[li])[:90]}'")
            mapped += ids
        if body:
            lines_mapped = {li for li, _ in body_map}
            unmapped_lines = [i for i in range(len(body)) if i not in lines_mapped]
            if unmapped_lines:
                errors.append(f"BODY lines without BODY_MAP entry: {unmapped_lines}")
        body_clips = [c for c in self.clip_ids if self.clips[c].get("section", "body") == "body" and c not in used_by]
        for c in body_clips:
            vo = self.clips[c].get("vo", "")
            if c not in mapped and not vo.strip().startswith("("):
                errors.append(f"clip {c} is in no hook and not in BODY_MAP (parenthesise the vo, e.g. '(end card)', if it has no words)")
        # clips
        dna = getattr(kd, "DNA", {}) or {}
        vdna = getattr(kd, "VDNA", {}) or {}
        image_prompts: dict[str, str] = {}
        video_prompts: dict[str, str] = {}
        realistic = 0
        for cid in self.clip_ids:
            c = self.clips[cid]
            refs = list(c.get("refs") or [])
            for r in refs:
                if r.startswith("F_"):
                    if r not in self.cont:
                        errors.append(f"{cid}: ref {r} is not in CONT")
                    elif self.cont[r] == cid:
                        errors.append(f"{cid}: continuity ref to itself")
                elif r not in self.cast:
                    errors.append(f"{cid}: ref '{r}' is not a CAST key")
            for k in c.get("dna") or []:
                if k not in dna:
                    errors.append(f"{cid}: DNA key '{k}' does not exist")
            if c.get("vdna") and c["vdna"] not in vdna:
                errors.append(f"{cid}: VDNA key '{c['vdna']}' does not exist")
            if not c.get("start"):
                errors.append(f"{cid}: start (the start-frame description) is empty")
            if not c.get("video"):
                errors.append(f"{cid}: video (the motion description) is empty")
            aspect = c.get("aspect") or self.format["aspect"]
            if aspect not in VIDEO_RATIOS:
                errors.append(f"{cid}: aspect '{aspect}' is not a video ratio {VIDEO_RATIOS} (the frame and the video share it)")
            for what, name, kinds in (("image_model", c.get("image_model"), IMAGE_MODELS), ("model", c.get("model"), VIDEO_MODELS)):
                if name and canonical_model(name) not in kinds:
                    errors.append(f"{cid}: {what} '{name}' is not a Flow model ({' | '.join(kinds)})")
            allowed = OMNI_SECONDS if self._is_realistic(c) else VIDEO_SECONDS
            secs = str(self.clip_seconds(c))
            if secs not in allowed:
                errors.append(f"{cid}: seconds {secs} not in {lengths_text(allowed)} s")
            if self._is_realistic(c):
                realistic += 1
            cl = cut_len(c.get("vo", ""))
            if cl and c.get("seconds") and cl + 0.3 > float(secs):      # the same air the automatic rule keeps
                warnings.append(f"{cid}: the VO slice needs about {cl} s (+0.3 s air) but seconds={secs} (drop seconds= to pick it automatically)")
            try:
                fp, _ = self.frame_prompt(cid)
                vp = self.video_prompt(cid)
                image_prompts[cid] = fp
                video_prompts[cid] = vp
                if c.get("end"):
                    ep, _ = self.end_prompt(cid)
                    image_prompts[f"{cid}_end"] = ep
            except KitError as err:
                errors.append(f"{cid}: {err}")
        for sid in self.sheet_ids:
            try:
                sp, _ = self.sheet_prompt(sid)
                image_prompts[sid] = sp
            except (KitError, KeyError, IndexError, ValueError) as err:
                errors.append(f"sheet {sid}: {err}")
        # prompt hygiene
        for group in (image_prompts, video_prompts):
            seen: dict[str, str] = {}
            for cid, p in group.items():
                h = prompt_hash(p)
                if h in seen:
                    errors.append(f"{cid} and {seen[h]} render to identical prompts (make the wording differ)")
                seen[h] = cid
                if len(p) > PROMPT_MAX:
                    errors.append(f"{cid}: prompt is {len(p)} chars (limit {PROMPT_MAX})")
                elif len(p) > PROMPT_WARN:
                    warnings.append(f"{cid}: long prompt ({len(p)} chars)")
                left = LEFTOVER_RE.findall(p)
                if left:
                    errors.append(f"{cid}: unresolved placeholder(s) {left[:4]} (CAST keys are UPPERCASE; F_ keys must match a CONT key exactly)")
                low = p.lower()
                hits = [w for w, rx in TRIGGER_RES if rx.search(low)]
                if hits:
                    warnings.append(f"{cid}: filter-risk words {hits}")
                base_id = cid[:-4] if cid.endswith("_end") else cid
                if group is image_prompts and base_id not in self.sheets and not any(h in low for h in NO_TEXT_HINT):
                    warnings.append(f"{cid}: no 'no captions / no text' clause in the image prompt")
        if realistic:
            warnings.append(f"{realistic} clip(s) marked realistic use {self.format['realistic_model']} (credits): flow_generate needs allow_paid=true")
        body_secs = sum(self.clip_seconds(self.clips[c]) for c in self.clip_ids if c not in used_by)
        counts = {"hooks": len(hooks), "hook_clips": len(used_by), "body_clips": len([c for c in self.clip_ids if c not in used_by]),
                  "sheets": len(self.sheet_ids), "clips": len(self.clip_ids), "end_frames": len(self.ids_of("end")),
                  "body_seconds_generated": round(body_secs, 1), "body_seconds_spoken": round(sum(cut_len(self.clips[c].get("vo", "")) or 0 for c in self.clip_ids if c not in used_by), 1)}
        return {"ok": not errors, "errors": errors, "warnings": warnings, "counts": counts}

    # ------------------------------------------------------------ items for flow_generate
    def media_of(self, stage: str, cid: str, *, need_approved: bool = False) -> str | None:
        st = self.stage_state(stage, cid)
        if need_approved and st["state"] != "approved":
            return None
        return self.chosen_media(stage, cid)

    def _ref_media(self, ref: str) -> str:
        """A ref key -> something flow_generate accepts (media id, tag or file path)."""
        if Path(str(ref)).is_absolute():
            return ref
        if ref.startswith("F_"):
            src = self.cont[ref]
            return self.media_of("frame", src) or self.tag("frame", src)
        if ref == "@FRAME":
            raise KitError("@FRAME is resolved per clip")
        if ref in self.sheets:
            return self.media_of("sheet", ref) or self.tag("sheet", ref)
        cast = self.cast.get(ref) or {}
        sid = cast.get("sheet")
        if not sid:
            raise KitError(f"CAST {ref} has no sheet to attach")
        return self.media_of("sheet", sid) or self.tag("sheet", sid)

    def item(self, stage: str, cid: str) -> dict:
        """One flow_generate item for this stage/id."""
        if stage == "sheet":
            prompt, refs = self.sheet_prompt(cid)
            return {"tag": self.tag(stage, cid), "prompt": prompt, "mode": "image", "model": self.format["sheet_model"],
                    "aspect_ratio": self.sheets[cid].get("aspect", "16:9"), "quantity": int(self.sheets[cid].get("quantity") or self.format.get("sheet_quantity") or 1),
                    "ingredients": [self._ref_media(r) for r in refs] or None}
        c = self.clips[cid]
        if stage == "frame":
            prompt, refs = self.frame_prompt(cid)
            return {"tag": self.tag(stage, cid), "prompt": prompt, "mode": "image", "model": c.get("image_model") or self.format["frame_model"],
                    "aspect_ratio": c.get("aspect") or self.format["aspect"], "quantity": int(c.get("quantity") or self.format.get("frame_quantity") or 1),
                    "ingredients": [self._ref_media(r) for r in refs] or None}
        if stage == "end":
            prompt, refs = self.end_prompt(cid)
            frame = self.media_of("frame", cid)
            if not frame:
                raise KitError(f"{cid}: the start frame has no output yet")
            return {"tag": self.tag(stage, cid), "prompt": prompt, "mode": "image", "model": c.get("image_model") or self.format["frame_model"],
                    "aspect_ratio": c.get("aspect") or self.format["aspect"], "quantity": int(c.get("quantity") or self.format.get("frame_quantity") or 1),
                    "ingredients": [frame] + [self._ref_media(r) for r in refs[1:]]}
        prompt = self.video_prompt(cid)
        frame = self.media_of("frame", cid)
        if not frame:
            raise KitError(f"{cid}: the start frame has no output yet")
        realistic = self._is_realistic(c)
        model = c.get("model") or (self.format["realistic_model"] if realistic else self.format["video_model"])
        item = {"tag": self.tag(stage, cid), "prompt": prompt, "mode": "video", "model": model,
                "aspect_ratio": c.get("aspect") or self.format["aspect"], "seconds": self.clip_seconds(c),
                "quantity": 1, "start": frame}
        if c.get("end"):
            end = self.media_of("end", cid)
            if end:
                item["end"] = end
        if c.get("resolution"):
            item["resolution"] = c["resolution"]
        return item

    # ------------------------------------------------------------ planning
    def deps_ok(self, stage: str, cid: str) -> tuple[bool, str | None]:
        """Are this item's dependencies approved (sheets for frames, frames for end frames and videos)?"""
        return self._deps_ok(stage, cid)

    def _deps_ok(self, stage: str, cid: str) -> tuple[bool, str | None]:
        if stage == "sheet":
            for a in self.sheets[cid].get("attach") or []:
                if a in self.sheets and self.stage_state("sheet", a)["state"] != "approved":
                    return False, f"sheet {a} not approved"
            return True, None
        c = self.clips[cid]
        if stage in ("end", "video") and self.stage_state("frame", cid)["state"] != "approved":
            return False, "frame not approved"
        if stage in ("frame", "end"):
            # the sheets and continuity frames the prompt attaches must be approved (an end frame attaches them too)
            for r in c.get("refs") or []:
                if r.startswith("F_"):
                    src = self.cont.get(r)
                    if src and self.stage_state("frame", src)["state"] != "approved":
                        return False, f"frame {src} not approved"
                elif r in self.sheets:                       # a sheet id written straight into refs waits for that sheet too
                    if self.stage_state("sheet", r)["state"] != "approved":
                        return False, f"sheet {r} not approved"
                else:
                    sid = (self.cast.get(r) or {}).get("sheet")
                    if sid and self.stage_state("sheet", sid)["state"] != "approved":
                        return False, f"sheet {sid} not approved"
            return True, None
        if c.get("end") and self.stage_state("end", cid)["state"] != "approved":
            return False, "end frame not approved"
        return True, None

    def plan(self, stage: str | None = None) -> dict:
        out: dict = {"ready": {}, "review": {}, "in_flight": {}, "blocked": {}, "done": {}}
        for st in ([stage] if stage else self.stages):
            ready, review, flight, blocked, done = [], [], [], {}, []
            for cid in self.ids_of(st):
                s = self.stage_state(st, cid)
                if s["state"] == "approved":
                    done.append(cid)
                elif s["state"] in ("queued", "generating"):
                    flight.append(cid)
                elif s["state"] == "generated":
                    review.append(cid)
                else:  # missing, failed, redo, stale
                    ok, why = self._deps_ok(st, cid)
                    if ok:
                        ready.append(cid)
                    else:
                        blocked[cid] = why
            for k, v in (("ready", ready), ("review", review), ("in_flight", flight), ("blocked", blocked), ("done", done)):
                if v:
                    out[k][st] = v
        nxt = None
        for st in self.stages:
            if out["ready"].get(st):
                nxt = f"flow_generate(kit='{self.slug}', stage='{st}')  # {len(out['ready'][st])} item(s)"
                break
        if not nxt:
            for st in self.stages:
                if out["review"].get(st):
                    nxt = f"review {st}s on the kit page, then flow_kit(action='status')"
                    break
        if not nxt and any(out["in_flight"].values()):
            nxt = "flow_wait(all=true) - items are still generating"
        if not nxt:
            blocked = [(st, cid, why) for st in self.stages for cid, why in (out["blocked"].get(st) or {}).items()]
            if blocked:
                st0, cid0, why0 = blocked[0]
                nxt = (f"{len(blocked)} item(s) blocked, e.g. {st0} {cid0}: {why0} - approve the dependencies on the kit page "
                       f"(or flow_kit(action='mark', ...)); nothing is ready to generate")
            elif stage and not self.ids_of(stage):
                nxt = f"this kit has no {stage} items" + (" (end frames come from clips with end=...)" if stage == "end" else "")
            elif stage:
                nxt = f"every {stage} is approved: flow_kit(action='plan') for the next stage, or flow_kit(action='collect') when every video is"
            elif not any(self.ids_of(st) for st in self.stages):
                nxt = "the kit has no sheets or clips yet: write kit.py, then flow_kit(action='validate')"
            else:
                nxt = "every stage is approved: flow_kit(action='collect')"
        out["next"] = nxt
        return {k: v for k, v in out.items() if v}

    # ------------------------------------------------------------ marks
    def set_mark(self, stage: str, cid: str, mark: str, note: str | None = None, media_id: str | None = None) -> dict:
        """approve (binds to an output), redo (binds to the newest FINISHED attempt - a take still generating is never
        the one being sent back), or '' = clear the mark (a note alone is kept as a comment without a mark)."""
        if stage not in self.stages:
            raise KitError(f"stage must be one of {self.stages}")
        mark = "" if mark in (None, "", "clear") else mark
        if mark not in MARKS:
            raise KitError(f"mark must be 'approve', 'redo' or 'clear', not '{mark}'")
        ids = self.ids_of(stage)
        if cid not in ids:
            raise KitError(f"{cid} is not a {stage} id of this kit")
        prev = self.state["marks"].get(f"{stage}:{cid}") or {}
        a = self._latest(stage, cid)
        seen = self._latest_finished(stage, cid) if mark == "redo" else a
        # note=None keeps the comment already there (approve_unmarked, a chat approve); "" clears it
        note_val = prev.get("note") if note is None else ((note or "").strip() or None)
        rec = {"mark": mark, "note": note_val, "at": iso_now_z(), "attempt": (seen or {}).get("n")}
        if mark != "approve" and prev.get("mark") == "approve" and self.project:
            # the user took the approval back: the ledger no longer calls a take of this item approved, and `best`
            # falls back to the newest take (what the page shows) - but the approved ids are KEPT as approved_before,
            # so the page and the tools can still say "you approved X" (2026-10-29: a redo erased them)
            shot = ledger.shot(self.project, self.tag(stage, cid))
            if shot is not None:
                shot["approved_before"] = list(dict.fromkeys((shot.get("approved_before") or []) + (shot.get("approved") or [])))
                shot["approved"] = []
                latest_out = next((o["mediaId"] for o in reversed((a or {}).get("outputs") or []) if o.get("state") == "complete" and o.get("mediaId")), None)
                shot["best"] = latest_out
                ledger.save_project(self.project)
        if mark == "approve":
            full = self._outputs_full(stage, cid)                     # every finished output of every attempt
            owner = {o["mediaId"]: o.get("attempt") for o in full}
            latest_outs = [o["mediaId"] for o in full if o.get("attempt") == (a or {}).get("n")]
            if media_id:
                wanted = media_id.lower()
                if wanted not in owner:
                    cand = [mid for mid in owner if mid.startswith(wanted)]
                    if len(cand) != 1:
                        raise KitError(f"'{media_id[:12]}' is not a finished output of {stage} {cid}")
                    wanted = cand[0]
                media_id = wanted
            else:
                if prev.get("mark") == "approve" and prev.get("mediaId") in owner:
                    media_id = prev["mediaId"]                        # a note added later keeps the user's choice
                else:
                    # the LAST output of the latest attempt: the picture the review page shows large (quantity 2+)
                    media_id = latest_outs[-1] if latest_outs else (full[-1]["mediaId"] if full else None)
            if not media_id:
                raise KitError(f"{stage} {cid} has no finished output to approve")
            rec["mediaId"] = media_id
            rec["attempt"] = owner.get(media_id, rec["attempt"])
            if self.project:
                shot = ledger.shot(self.project, self.tag(stage, cid))
                if shot is not None:
                    if media_id not in shot["approved"]:
                        shot["approved"].append(media_id)
                    shot["best"] = media_id
                    ledger.save_project(self.project)
        was = kept_approval(prev, rec)
        if was:
            rec["was"] = was                                          # the approval this write replaced
        if not mark and not rec["note"]:
            # a plain clear removes the record; the old approval stays in the review log and the ledger's approved_before
            self.state["marks"].pop(f"{stage}:{cid}", None)
        else:
            self.state["marks"][f"{stage}:{cid}"] = rec
        self.event(f"{mark or ('note' if rec['note'] else 'unmark')} {stage} {cid}" + (f": {note}" if note else ""))
        log_review(self.path, f"{stage}:{cid}", prev or None, rec, by=getattr(self, "mark_by", "agent"))
        return rec

    def approve_unmarked(self, stage: str) -> list[str]:
        done = []
        for cid in self.ids_of(stage):
            s = self.stage_state(stage, cid)
            if s["state"] == "generated":
                self.set_mark(stage, cid, "approve")
                done.append(cid)
        return done

    def redo_list(self) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for key, m in self.state["marks"].items():
            if m.get("mark") == "redo":
                st, cid = key.split(":", 1)
                s = self.stage_state(st, cid)
                if s["state"] == "redo":
                    out.setdefault(st, []).append({"id": cid, "note": m.get("note")})
        return out

    # ------------------------------------------------------------ status views
    def hook_use(self) -> dict[str, list[str]]:
        used: dict[str, list[str]] = {}
        for hid, shots in self.g("HOOKS", []) or []:
            for cid, _vo in shots:
                used.setdefault(cid, []).append(hid)
        return used

    def line_of(self) -> dict[str, int]:
        return {cid: li for li, ids in (self.g("BODY_MAP", []) or []) for cid in ids}

    @staticmethod
    def _short(s: dict) -> str:
        st = s["state"]
        if st == "generated":
            return f"generated@{s.get('attempt')}"
        if st == "approved":
            extra = ""
            if s.get("new_take"):
                extra = f" (take {s['new_take']} unreviewed)"
            elif s.get("last_attempt_failed"):
                extra = f" (retry failed {((s.get('error') or {}).get('code') or '')})".replace(" )", ")")
            elif s.get("in_flight"):
                extra = f" ({s['in_flight']})"
            return f"approved@{s.get('approved_attempt') or s.get('attempt')}{extra}"
        if st == "generating":
            return f"generating{(' ' + str(s['progress']) + '%') if s.get('progress') is not None else ''}"
        if st == "failed":
            e = s.get("error") or {}
            return f"failed {e.get('code', '')} -> {e.get('next', '')}".strip()
        if st == "redo":
            return "redo" + (f": {s['note'][:50]}" if s.get("note") else "")
        return st

    def status(self, detail: str = "brief") -> dict:
        used = self.hook_use()
        rows = []
        for sid in self.sheet_ids:
            s = self.stage_state("sheet", sid)
            rows.append({"id": sid, "kind": "sheet", "name": self.sheets[sid].get("name"), "sheet": self._short(s)} | ({"note": s.get("note")} if s.get("note") else {}))
        for cid in self.clip_ids:
            c = self.clips[cid]
            f = self.stage_state("frame", cid)
            v = self.stage_state("video", cid)
            row = {"id": cid, "vo": (c.get("vo") or "")[:40], "frame": self._short(f), "video": self._short(v)}
            if c.get("end"):
                row["end"] = self._short(self.stage_state("end", cid))
            if cid in used:
                row["hooks"] = used[cid]
            notes = [x for x in (f.get("note"), v.get("note")) if x]
            if notes:
                row["note"] = " | ".join(notes)[:120]
            if detail == "full":
                row["frame_media8"] = f.get("media8")
                row["video_media8"] = v.get("media8")
            rows.append(row)
        counts: dict[str, dict[str, int]] = {}
        for st in self.stages:
            c: dict[str, int] = {}
            for cid in self.ids_of(st):
                s = self.stage_state(st, cid)["state"]
                c[s] = c.get(s, 0) + 1
            if c:
                counts[st] = c
        return {"kit": self.slug, "title": self.state.get("title"), "project8": (self.project or "")[:8] or None,
                "page": f"http://127.0.0.1:{CFG.port}/kits/{self.slug}", "counts": counts, "rows": rows, "redo": self.redo_list() or None,
                "plan": self.plan().get("next")}

    def page_state(self) -> dict:
        """Everything the review page needs (prompts included)."""
        used = self.hook_use()
        line_of = self.line_of()
        body = list(self.g("BODY", []) or [])
        sheets = []
        for sid in self.sheet_ids:
            s = self.sheets[sid]
            st = self.stage_state("sheet", sid)
            try:
                prompt, refs = self.sheet_prompt(sid)
            except Exception as err:  # noqa: BLE001
                prompt, refs = f"(render error: {err})", []
            sheets.append({"id": sid, "name": s.get("name"), "kind": s.get("kind", "character"), "stage": st, "about": s.get("about"),
                           "outputs": self._outputs_full("sheet", sid), "prompt": prompt, "refs": refs})
        clips = []
        for cid in self.clip_ids:
            c = self.clips[cid]
            row = {"id": cid, "vo": c.get("vo"), "reg": c.get("reg"), "seconds": self.clip_seconds(c),
                   "hooks": used.get(cid), "line": line_of.get(cid), "line_text": body[line_of[cid]] if cid in line_of and line_of[cid] < len(body) else None,
                   "note": c.get("note"), "refs": c.get("refs"), "realistic": bool(c.get("realistic")) or None,
                   "scene": c.get("scene"), "plan": c.get("plan"),
                   "frame": self.stage_state("frame", cid), "video": self.stage_state("video", cid),
                   "frame_outputs": self._outputs_full("frame", cid), "video_outputs": self._outputs_full("video", cid)}
            if c.get("end"):
                row["end"] = self.stage_state("end", cid)
                row["end_outputs"] = self._outputs_full("end", cid)
            try:
                row["prompts"] = {"frame": self.frame_prompt(cid)[0], "video": self.video_prompt(cid)}
                if c.get("end"):
                    row["prompts"]["end"] = self.end_prompt(cid)[0]
            except Exception as err:  # noqa: BLE001
                row["prompts"] = {"error": str(err)}
            clips.append(row)
        hooks = [{"id": hid, "line": (self.g("HOOK_LINES", {}) or {}).get(hid), "clips": [cid for cid, _ in shots]} for hid, shots in (self.g("HOOKS", []) or [])]
        sections = [{"title": t, "first": a, "last": b, "blurb": d} for t, a, b, d in (self.g("SECTIONS", []) or [])]
        return {"slug": self.slug, "title": self.state.get("title"), "brand": self.state.get("brand"), "project": self.project,
                "format": self.format, "hooks": hooks, "sections": sections, "body": body, "sheets": sheets, "clips": clips,
                "edit_spec": self.g("EDIT_SPEC", []) or [], "compliance": self.g("COMPLIANCE", []) or [],
                "improvements": self.g("IMPROVEMENTS", []) or [], "teardown": self.g("TEARDOWN", {}) or {},
                "style": self.g("ART_STYLE", None),
                "marks": self.state["marks"], "redo": self.redo_list(), "updatedAt": self.state.get("updatedAt")}

    def _outputs_full(self, stage: str, cid: str) -> list[dict]:
        s = self._shot(stage, cid)
        out = []
        for a in (s or {}).get("attempts") or []:
            for o in a.get("outputs") or []:
                if o.get("state") == "complete" and o.get("mediaId"):
                    out.append({"attempt": a.get("n"), "mediaId": o["mediaId"], "at": a.get("completedAt") or a.get("submittedAt")})
        return out

    # ------------------------------------------------------------ deliverables
    def prompts_text(self) -> str:
        bar = "=" * 78
        lines = [bar, f"{self.state.get('title')}  -  prompts ({self.slug})", bar, ""]
        for sid in self.sheet_ids:
            try:
                p, refs = self.sheet_prompt(sid)
            except Exception as err:  # noqa: BLE001
                p, refs = f"(render error: {err})", []
            lines += [f"[{sid}] {self.sheets[sid].get('name')}  (sheet, 16:9)", f"  Attach: {', '.join(f'Image {i + 1} = {r}' for i, r in enumerate(refs)) or 'nothing'}", f"  {p}", ""]
        used = self.hook_use()
        for cid in self.clip_ids:
            c = self.clips[cid]
            try:
                fp, refs = self.frame_prompt(cid)
                vp = self.video_prompt(cid)
            except Exception as err:  # noqa: BLE001
                fp, refs, vp = f"(render error: {err})", [], ""
            head = f"[{cid}] {'hooks ' + ', '.join(used[cid]) if cid in used else 'body'} | {c.get('reg', '')} | {self.clip_seconds(c)} s | VO: {c.get('vo')}"
            lines += [head, f"  START FRAME ({self.format['aspect']})  attach: {', '.join(f'Image {i + 1} = {r}' for i, r in enumerate(refs)) or 'nothing'}", f"  {fp}"]
            if c.get("end"):
                try:
                    lines += ["  END FRAME (Image 1 = the start frame)", f"  {self.end_prompt(cid)[0]}"]
                except Exception as err:  # noqa: BLE001
                    lines += [f"  END FRAME render error: {err}"]
            lines += ["  VIDEO (frames mode, start = the approved frame)", f"  {vp}", ""]
        return "\n".join(lines)

    def edit_spec_text(self) -> str:
        out = [f"# {self.state.get('title')} - edit spec", ""]
        for a, b in self.g("EDIT_SPEC", []) or []:
            out.append(f"- **{a}.** {b}")
        if self.g("COMPLIANCE"):
            out += ["", "## Compliance flags"] + [f"- {x}" for x in self.g("COMPLIANCE")]
        if self.g("IMPROVEMENTS"):
            out += ["", "## What is more accurate than the reference"] + [f"- **{a}.** {b}" for a, b in self.g("IMPROVEMENTS")]
        out += ["", "## Shot list", "", "| id | hooks | VO | seconds | frame | video |", "|---|---|---|---|---|---|"]
        used = self.hook_use()
        for cid in self.clip_ids:
            c = self.clips[cid]
            out.append(f"| {cid} | {', '.join(used.get(cid, []))} | {(c.get('vo') or '').replace('|', '/')} | {self.clip_seconds(c)} | "
                       f"{self._short(self.stage_state('frame', cid))} | {self._short(self.stage_state('video', cid))} |")
        return "\n".join(out) + "\n"

    def write_texts(self) -> list[str]:
        d = self.path / "deliver"
        d.mkdir(parents=True, exist_ok=True)
        (d / "prompts.txt").write_text(self.prompts_text(), encoding="utf-8")
        (d / "edit_spec.md").write_text(self.edit_spec_text(), encoding="utf-8")
        return [str(d / "prompts.txt"), str(d / "edit_spec.md")]

    def new_from_template(self, template: Path, title: str | None = None) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        for sub in ("reference", "deliver", "assets"):
            (self.path / sub).mkdir(exist_ok=True)
        if not self.file.exists() and template and template.exists():
            text = template.read_text(encoding="utf-8")
            text = re.sub(r'^SLUG\s*=\s*".*?"', f'SLUG = "{self.slug}"', text, count=1, flags=re.M)
            if title:
                text = re.sub(r'^TITLE\s*=\s*".*?"', f'TITLE = "{title}"', text, count=1, flags=re.M)
            self.file.write_text(text, encoding="utf-8")
        self.state["title"] = title or self.state.get("title") or self.slug
        self.save()


def example_kit_path() -> Path:
    """The example kit shipped with the skill (also used by the unit tests)."""
    root = Path(__file__).resolve().parents[2]
    return root / "flow-animation-skill" / "assets" / "kit_template" / "kit.py"


def seeds_root() -> Path:
    """kits_seed/<name>/kit.py (+ files): kits that ship with FlowPilot (the blank UGC kit, ads to start from)."""
    return Path(__file__).resolve().parents[2] / "kits_seed"


def list_seeds() -> list[str]:
    r = seeds_root()
    return sorted(p.name for p in r.iterdir() if (p / "kit.py").is_file()) if r.is_dir() else []


def seed_dir(name: str) -> Path | None:
    if not SLUG_RE.match(name or ""):
        return None
    p = seeds_root() / name
    return p if (p / "kit.py").is_file() else None


def retitle_kit_file(file: Path, title: str) -> None:
    """A freshly seeded kit.py takes the title it was created with: TITLE, and FORMAT's file_prefix (DCT #1400 -> DCT1400)."""
    text = file.read_text(encoding="utf-8")
    safe = title.replace("\\", "").replace('"', "'")
    text = re.sub(r'^TITLE\s*=\s*".*?"', lambda m: f'TITLE = "{safe}"', text, count=1, flags=re.M)
    code = re.search(r"([A-Za-z]+)\s*#?\s*(\d+)", title)            # "DCT #1400 hooks" -> DCT1400
    prefix = (code.group(1) + code.group(2)) if code else re.sub(r"[^A-Za-z0-9]", "", "".join(title.split()[:2]))
    if prefix:
        text = re.sub(r'("file_prefix"\s*:\s*)"[^"]*"', lambda m: f'{m.group(1)}"{prefix}"', text, count=1)
    file.write_text(text, encoding="utf-8")


def copy_seed(src: Path, dst: Path, replace: bool = False) -> list[str]:
    """A seed's kit.py and files into a kit folder. Files already there are kept: a second run never overwrites your edits.
    replace=True (a newer seed of the same ad): files that differ are replaced, the old ones moved to <kit>/_replaced/<time>/.
    Returns the files replaced."""
    replaced: list[str] = []
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for f in src.rglob("*"):
        if f.is_file() and "__pycache__" not in f.parts:
            rel = f.relative_to(src)
            t = dst / rel
            if not t.exists():
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, t)
            elif replace and t.read_bytes() != f.read_bytes():
                keep = dst / "_replaced" / stamp / rel
                keep.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(t), str(keep))
                shutil.copy2(f, t)
                replaced.append(rel.as_posix())
    return replaced


def copy_tree(src: Path, dst: Path) -> None:
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
