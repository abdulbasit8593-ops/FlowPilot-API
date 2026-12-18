"""4K versions of a kit's image takes, asked from the kit page (the user, 2026-10-27: "4k means we just go to that image
we are requesting the 4k version and click on download button and then select 4k and then wait for it to complete").

The 4K button does exactly that in FlowPilot's browser, the way a person does: the image's tile in the Flow project ->
Download -> "4K Upscaled" -> wait until Flow has finished the upscale -> the file (app/engine/batch_download.upscale_image,
the tile menu on the scan tab; never the direct upscale call). One at a time. The file is kept in the kit:
    <kit>/4k/<item>_<part>_t<n>_<media8>.<ext>   and   <kit>/4k/index.json  {mediaId: {file, item, part, take, size, ...}}
A 4K file of the same picture FlowPilot saved before (flow_download 4k, an @4k reference, save4k.py) is copied instead.
When Flow answers with an error, the take keeps Flow's own words (and the screenshot FlowPilot took) for the page; the
button can always be clicked again. Nothing here generates anything.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import struct
import time
from pathlib import Path

from app.logger import LOG, iso_now_z

MID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_jobs: dict[tuple[str, str], dict] = {}        # (slug, mid) -> {state: running|failed, batchId, project, phase, error, at}
_lock = asyncio.Lock()                          # one index.json writer at a time


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(s or ""))[:48].strip("_") or "take"


def image_size(p: Path) -> list[int] | None:
    """Width and height of a JPEG, PNG or WebP without an image library."""
    try:
        with open(p, "rb") as f:
            head = f.read(32)
            if head[:8] == b"\x89PNG\r\n\x1a\n":
                return list(struct.unpack(">II", head[16:24]))
            if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                if head[12:16] == b"VP8X":
                    return [1 + int.from_bytes(head[24:27], "little"), 1 + int.from_bytes(head[27:30], "little")]
                if head[12:16] == b"VP8 ":
                    f.seek(26)
                    w, h = struct.unpack("<HH", f.read(4))
                    return [w & 0x3FFF, h & 0x3FFF]
                if head[12:16] == b"VP8L":
                    b = head[21:25]
                    bits = int.from_bytes(b, "little")
                    return [(bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1]
                return None
            if head[:2] == b"\xff\xd8":
                f.seek(2)
                while True:
                    m = f.read(2)
                    if len(m) < 2 or m[0] != 0xFF:
                        return None
                    if m[1] in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                        f.read(3)
                        h, w = struct.unpack(">HH", f.read(4))
                        return [w, h]
                    ln = struct.unpack(">H", f.read(2))[0]
                    f.seek(ln - 2, 1)
    except (OSError, struct.error):
        return None
    return None


def _dir(kit: Path) -> Path:
    return kit / "4k"


def index(kit: Path) -> dict:
    try:
        d = json.loads((_dir(kit) / "index.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _write_index(kit: Path, idx: dict) -> None:
    f = _dir(kit) / "index.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def file_of(kit: Path, mid: str) -> Path | None:
    rec = index(kit).get(mid.lower())
    if not rec or not rec.get("file"):
        return None
    p = _dir(kit) / Path(rec["file"]).name
    return p if p.is_file() else None


def _public_error(item: dict | None, fallback: str) -> dict:
    """The page's error: Flow's own words when Flow answered (`flowText`), the code, and FlowPilot's screenshot."""
    from app.mcp import errors as E
    item = item or {}
    text = str(item.get("error") or fallback)
    fe = item.get("flowError") or {}
    e = E.from_text(text, context="download", flow_error=fe)
    said = fe.get("message") or (re.sub(r"^Google Flow refused the upscale:\s*", "", text) if text.startswith("Google Flow refused") else None)
    flow = e.get("flow") or {}
    return {"code": e.get("code"), "kind": e.get("kind"), "msg": e.get("msg"), "meaning": e.get("meaning"), "text": text[:400],
            "flowText": (said or "")[:400] or None, "shot": (item.get("screenshot") or {}).get("url"),
            "flow49": flow.get("code") == 49 or e.get("kind") == "unusual_activity"}


def status(kit: Path, slug: str) -> dict:
    """{mediaId: {state: done|running|failed, ...}} for the page."""
    out: dict = {}
    for mid, rec in index(kit).items():
        p = _dir(kit) / Path(str(rec.get("file") or "")).name
        if p.is_file():
            out[mid] = {"state": "done", "src": f"/api/kits/{slug}/4k/{mid}", "size": rec.get("size"), "bytes": rec.get("bytes"),
                        "at": rec.get("at"), "file": f"4k/{p.name}", "reused": rec.get("reused") or None}
    for (s, mid), j in list(_jobs.items()):
        if s != slug or mid in out:
            continue
        out[mid] = {k: j.get(k) for k in ("state", "phase", "error", "at", "since")}
    return out


def _project_of(kit: Path, mid: str) -> str | None:
    from app.config import CFG
    from app.services import kit_thumbs as T
    projects = T.kit_projects(kit)
    for pid in projects:
        if mid in T._listing(Path(CFG.dataDir) / "projects" / pid / "media"):
            return pid
    return projects[0] if projects else None


def _known_4k(kit: Path, pid: str | None, mid: str) -> Path | None:
    """A 4K file of this media FlowPilot already has: flow_download / @4k (the ledger), save4k.py (broll/frames4k),
    a download job of this server run."""
    try:
        from app.mcp.ledger import ledger
        for p in [pid] if pid else []:
            for a in list(ledger.project(p)["assets"].values()):
                if a.get("kind") == "4k" and (a.get("sourceMediaId") or "").lower() == mid and a.get("path") and Path(a["path"]).is_file():
                    return Path(a["path"])
    except Exception:  # noqa: BLE001
        pass
    try:
        f4 = kit / "broll" / "frames4k" / "frames4k.json"
        if f4.is_file():
            for rec in json.loads(f4.read_text(encoding="utf-8")).values():
                if (rec.get("media") or "").lower() == mid and rec.get("file") and Path(rec["file"]).is_file():
                    return Path(rec["file"])
    except Exception:  # noqa: BLE001
        pass
    try:
        from app.mcp import backend
        found = backend.find_download_item(pid, mid, "4k") if pid else None
        if found and found[1].get("status") == "done" and found[1].get("path") and Path(found[1]["path"]).is_file():
            return Path(found[1]["path"])
    except Exception:  # noqa: BLE001
        pass
    return None


async def _store(kit: Path, mid: str, src: Path, meta: dict, *, reused: bool, upscaled: str | None = None) -> dict:
    name = f"{_safe(meta.get('item'))}_{_safe(meta.get('part') or 'image')}_t{_safe(meta.get('take') or '')}_{mid[:8]}{src.suffix.lower() or '.jpg'}"
    dst = _dir(kit) / name
    async with _lock:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.resolve() != dst.resolve():
            await asyncio.to_thread(shutil.copy2, src, dst)
        idx = index(kit)
        rec = {"file": name, "item": meta.get("item"), "part": meta.get("part"), "take": meta.get("take"),
               "size": image_size(dst), "bytes": dst.stat().st_size, "at": iso_now_z(), "source": str(src), "by": "page",
               "reused": reused or None, "upscaledMediaId": upscaled}
        idx[mid] = {k: v for k, v in rec.items() if v is not None}
        _write_index(kit, idx)
    return idx[mid]


async def request(kit: Path, slug: str, mid: str, meta: dict) -> dict:
    """Start (or reuse) the 4K of one image take. -> its status record."""
    mid = mid.lower()
    if not MID_RE.match(mid):
        raise ValueError("not a media id")
    if file_of(kit, mid):
        return status(kit, slug)[mid]
    j = _jobs.get((slug, mid))
    if j and j.get("state") == "running":
        return {k: j.get(k) for k in ("state", "phase", "at", "since")}
    pid = _project_of(kit, mid)
    known = _known_4k(kit, pid, mid)
    if known is not None:
        await _store(kit, mid, known, meta, reused=True)
        _jobs.pop((slug, mid), None)
        return status(kit, slug)[mid]
    if not pid:
        raise ValueError("this kit has no Flow project")
    _jobs[(slug, mid)] = {"state": "running", "phase": "Waiting for the upscale before it (one at a time)", "project": pid,
                          "at": iso_now_z(), "since": time.time()}
    asyncio.get_running_loop().create_task(_run(kit, slug, mid, pid, meta))
    return {k: _jobs[(slug, mid)].get(k) for k in ("state", "phase", "at", "since")}


_sem: asyncio.Semaphore | None = None


async def _run(kit: Path, slug: str, mid: str, pid: str, meta: dict) -> None:
    """One upscale at a time, as a person asks it: the tile in Flow -> Download -> 4K Upscaled -> wait -> the file."""
    global _sem
    if _sem is None:
        _sem = asyncio.Semaphore(1)
    key = (slug, mid)
    async with _sem:
        if key in _jobs:
            _jobs[key]["phase"] = "In Flow: Download, then 4K Upscaled; waiting for Flow to finish the upscale"
        LOG.info(f"Kit {slug}: 4K of {mid[:8]} from the page: the tile's Download -> 4K Upscaled in Flow.")
        try:
            from app.engine.batch_download import upscale_image
            r = await upscale_image(pid, mid, "4k", LOG, f"{_safe(meta.get('item'))}_t{_safe(meta.get('take'))}")
        except Exception as exc:  # noqa: BLE001
            r = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        try:
            if r.get("ok") and r.get("path") and Path(r["path"]).is_file():
                try:
                    from app.mcp.ledger import ledger
                    ledger.remember_asset(pid, r.get("upscaledMediaId") or f"file:{r['path']}", sha256=None, title=r.get("filename"),
                                          path=r["path"], kind="4k", sourceMediaId=mid)
                except Exception:  # noqa: BLE001
                    pass
                await _store(kit, mid, Path(r["path"]), meta, reused=False, upscaled=r.get("upscaledMediaId"))
                _jobs.pop(key, None)
                LOG.success(f"Kit {slug}: 4K of {mid[:8]} saved in the kit's 4k folder ({r.get('chosen')}).")
                return
            err = _public_error(r, "Google Flow did not deliver the 4K picture.")
            err["chosen"] = r.get("chosen")
            _jobs[key] = {"state": "failed", "phase": "Flow answered with an error" if err.get("flowText") else "Failed", "error": err,
                          "at": iso_now_z()}
            LOG.warn(f"Kit {slug}: 4K of {mid[:8]} failed: {err.get('text')}")
            from app.services.auto_download import log_failure      # the page's failure lives in memory only
            log_failure("4k-kit", pid, mid, err.get("text"), kit=slug, code=err.get("code"))
        except Exception as exc:  # noqa: BLE001
            _jobs[key] = {"state": "failed", "phase": "Failed", "at": iso_now_z(),
                          "error": {"code": "SERVER_ERROR", "text": str(exc)[:300], "msg": str(exc)[:300]}}
