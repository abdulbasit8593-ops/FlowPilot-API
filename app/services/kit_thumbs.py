"""Kit page media: a {mediaId: file} index of the Flow project folders and a thumbnail cache made once on disk.

Why (2026-10-26): every thumbnail of the old kit page ran kit.py, globbed the project folder and spawned ffprobe (plus
ffmpeg on a miss): 55 ms each alone, 23-29 s for a 213-slot kit, and every other API call slowed 20x meanwhile.

- index:  find(project_ids, mid) -> the archived file, from a per-folder dict rebuilt only when the folder changes.
- thumbs: <dataDir>/thumbs/<mediaId>.webp (at most 360 px wide). A media id never changes its picture, so a thumbnail is
          made once and served with an immutable cache header. Made by 2 worker threads, 12 per ffmpeg process, at
          below-normal priority, so a request never waits behind them and Flow's automation keeps the CPU.
          The page's misses jump the queue (priority 0); background sweeps (a kit's model built, a take stored) wait.
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from app.config import CFG

THUMB_W = 360
THUMB_VERSION = 1                       # bump when the recipe changes: the page's URLs carry ?v=, so browsers refetch
BATCH = 12
WORKERS = 2
VIDEO_EXTS = (".mp4", ".webm", ".mov")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")
# a media id, or the long name Flow's grid shows some videos under ("ANqvLO...", 2026-10-28); matched lower-cased
MID_RE = re.compile(r"^(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|anqv[a-z0-9_-]{8,400})$")
FAIL_RETRY_S = 600

_lock = threading.Lock()


def thumbs_dir() -> Path:
    d = Path(CFG.dataDir) / "thumbs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def thumb_path(mid: str) -> Path:
    return thumbs_dir() / f"{mid}.webp"


def file_thumb_name(path: Path) -> str:
    """A kit file's thumbnail name: changes when the file changes."""
    st = path.stat()
    return "f_" + hashlib.sha1(f"{path.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:24]


# ---------------------------------------------------------------- folder index (rebuilt only when the folder changes)
class _Dir:
    __slots__ = ("mtime", "files")

    def __init__(self) -> None:
        self.mtime = -1
        self.files: dict[str, list[str]] = {}


_dirs: dict[str, _Dir] = {}


def _listing(d: Path) -> dict[str, list[str]]:
    """{stem lowercased: [file names]} of a folder, non-empty files only, cached until the folder's mtime changes."""
    key = str(d)
    try:
        mt = d.stat().st_mtime_ns
    except OSError:
        return {}
    with _lock:
        e = _dirs.get(key)
        if e is not None and e.mtime == mt:
            return e.files
    files: dict[str, list[str]] = {}
    try:
        with os.scandir(d) as it:
            for de in it:
                try:
                    if not de.is_file() or de.stat().st_size <= 0:     # DirEntry.stat is free on Windows (from the listing)
                        continue
                except OSError:
                    continue
                stem, _, ext = de.name.rpartition(".")
                if stem:
                    files.setdefault(stem.lower(), []).append(de.name)
    except OSError:
        return {}
    e = _Dir()
    e.mtime, e.files = mt, files
    with _lock:
        _dirs[key] = e
    return files


def _project_dir(pid: str) -> Path:
    return Path(CFG.dataDir) / "projects" / pid


def find(project_ids: list[str], mid: str, *, video_first: bool = True) -> Path | None:
    """The archived full file of a media in any of the projects (a video before a picture of the same id: a picture saved
    for a video is its poster, not the clip)."""
    mid = mid.lower()
    for pid in project_ids:
        d = _project_dir(pid) / "media"
        names = _listing(d).get(mid)
        if not names:
            continue
        vids = [n for n in names if n.lower().endswith(VIDEO_EXTS)]
        pics = [n for n in names if n.lower().endswith(IMAGE_EXTS)]
        pick = (vids or pics) if video_first else (pics or vids)
        if pick:
            return d / pick[0]
    return None


def find_poster(project_ids: list[str], mid: str) -> Path | None:
    """Flow's own picture of a media in the project archive (thumbs/): the poster of a video, the picture of an image."""
    mid = mid.lower()
    for pid in project_ids:
        d = _project_dir(pid) / "thumbs"
        names = [n for n in (_listing(d).get(mid) or []) if n.lower().endswith(IMAGE_EXTS)]
        if names:
            return d / names[0]
    return None


# ---------------------------------------------------------------- which projects a kit's media live in
_kit_projects: dict[str, tuple[tuple, list[str]]] = {}
PROJECT_RE = re.compile(r"^PROJECT\s*=\s*[\"']([0-9a-fA-F-]{36})[\"']", re.M)


def kit_projects(kit_path: Path) -> list[str]:
    """state.json project, broll_config video_project and extra_projects (a Google account change), without running
    kit.py; cached until those files change."""
    files = [kit_path / "state.json", kit_path / "broll" / "broll_config.json", kit_path / "kit.py"]
    sig = tuple((f.stat().st_mtime_ns if f.exists() else 0) for f in files)
    hit = _kit_projects.get(str(kit_path))
    if hit and hit[0] == sig:
        return hit[1]
    out: list[str] = []
    try:
        st = json.loads(files[0].read_text(encoding="utf-8")) if files[0].exists() else {}
        if st.get("project"):
            out.append(st["project"])
    except (OSError, ValueError):
        pass
    if not out and files[2].exists():
        try:
            m = PROJECT_RE.search(files[2].read_text(encoding="utf-8", errors="replace"))
            if m:
                out.append(m.group(1))
        except OSError:
            pass
    try:
        cfg = json.loads(files[1].read_text(encoding="utf-8")) if files[1].exists() else {}
        for p in [cfg.get("video_project"), *(cfg.get("extra_projects") or [])]:
            if isinstance(p, str) and p and p not in out:
                out.append(p)
    except (OSError, ValueError):
        pass
    _kit_projects[str(kit_path)] = (sig, out)
    return out


# ---------------------------------------------------------------- the thumbnail workers
_q: "queue.PriorityQueue[tuple[int, int, str]]" = queue.PriorityQueue()
_jobs: dict[str, dict] = {}            # name -> {src, video, prio, waiters: [callables]}
_failed: dict[str, float] = {}         # name -> time it failed (not retried for FAIL_RETRY_S)
_seq = 0
_started = False
STATS = {"made": 0, "batches": 0, "failed": 0, "ms": 0.0}


def _ffmpeg() -> str:
    from app.mcp.media import _tool
    return _tool("ffmpeg")


def _start() -> None:
    global _started
    with _lock:
        if _started:
            return
        _started = True
    for i in range(WORKERS):
        threading.Thread(target=_worker, name=f"kit-thumbs-{i}", daemon=True).start()


def ensure(name: str, src: Path, *, prio: int = 1, done: Callable[[bool], None] | None = None, known_missing: bool = False) -> bool:
    """Queue <thumbs>/<name>.webp from src (a picture or a video). Returns True when it already exists (done is not called).
    prio 0 = a page is waiting for it; 1 = background."""
    global _seq
    if not known_missing and (thumbs_dir() / f"{name}.webp").exists():
        return True
    with _lock:
        if name in _failed and time.time() - _failed[name] < FAIL_RETRY_S and prio > 0:
            return False
        job = _jobs.get(name)
        if job is None:
            job = _jobs[name] = {"src": str(src), "prio": prio, "waiters": []}
            _seq += 1
            _q.put((prio, _seq, name))
        elif prio < job["prio"]:
            job["prio"] = prio
            _seq += 1
            _q.put((prio, _seq, name))       # the earlier entry is skipped when it comes up (job already taken)
        if done:
            job["waiters"].append(done)
    _start()
    return False


def _worker() -> None:
    while True:
        prio, _s, name = _q.get()
        batch = []
        with _lock:
            job = _jobs.pop(name, None)
            if job is not None:
                batch.append((name, job))
            while len(batch) < BATCH:
                try:
                    p2, _s2, n2 = _q.get_nowait()
                except queue.Empty:
                    break
                j2 = _jobs.pop(n2, None)
                if j2 is not None:
                    batch.append((n2, j2))
        if batch:
            _make(batch)


def _creationflags() -> int:
    if os.name != "nt":
        return 0
    return getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x4000) | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def _run(names_srcs: list[tuple[str, str]]) -> None:
    args = [_ffmpeg(), "-hide_banner", "-v", "error", "-y"]
    for _n, src in names_srcs:
        if src.lower().endswith(VIDEO_EXTS):
            args += ["-ss", "0.3"]
        args += ["-i", src]
    tmp = []
    for i, (n, _src) in enumerate(names_srcs):
        t = thumbs_dir() / f"{n}.part{os.getpid()}.webp"
        tmp.append(t)
        args += ["-map", f"{i}:v:0", "-frames:v", "1", "-vf", f"scale='min({THUMB_W},iw)':-2:flags=bilinear",
                 "-c:v", "libwebp", "-quality", "65", "-compression_level", "3", str(t)]
    try:
        subprocess.run(args, capture_output=True, timeout=90, creationflags=_creationflags())
    except (OSError, subprocess.SubprocessError):
        pass
    for (n, _src), t in zip(names_srcs, tmp):
        if t.exists() and t.stat().st_size > 0:
            try:
                os.replace(t, thumbs_dir() / f"{n}.webp")
            except OSError:
                pass
        else:
            try:
                t.unlink(missing_ok=True)
            except OSError:
                pass


def _make(batch: list[tuple[str, dict]]) -> None:
    t0 = time.perf_counter()
    pairs = [(n, j["src"]) for n, j in batch if Path(j["src"]).exists()]
    if pairs:
        _run(pairs)
        missing = [(n, s) for n, s in pairs if not (thumbs_dir() / f"{n}.webp").exists()]
        if missing and len(pairs) > 1:          # one bad input fails the whole process: make the rest one by one
            for p in missing:
                _run([p])
    STATS["batches"] += 1
    STATS["ms"] += (time.perf_counter() - t0) * 1000
    for n, j in batch:
        ok = (thumbs_dir() / f"{n}.webp").exists()
        if ok:
            STATS["made"] += 1
            _failed.pop(n, None)
        else:
            STATS["failed"] += 1
            _failed[n] = time.time()
        for w in j["waiters"]:
            try:
                w(ok)
            except Exception:  # noqa: BLE001 - a waiter that went away never stops the worker
                pass


# ---------------------------------------------------------------- what the routes and sweeps call
def source_for(project_ids: list[str], mid: str) -> Path | None:
    """What a media's thumbnail is made from: Flow's archived poster/picture (a small JPEG, fast) if any, else the file."""
    return find_poster(project_ids, mid) or find(project_ids, mid)


async def thumb_for(project_ids: list[str], mid: str, wait_s: float = 20.0) -> Path | None:
    """The thumbnail file of a media, made now (first in the queue) if it is missing."""
    import asyncio
    mid = mid.lower()
    p = thumb_path(mid)
    if p.exists():
        return p
    src = source_for(project_ids, mid)
    if src is None:
        return None
    loop = asyncio.get_running_loop()
    fut = loop.create_future()

    def done(ok: bool) -> None:
        loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(ok))
    if ensure(mid, src, prio=0, done=done):
        return p
    try:
        await asyncio.wait_for(fut, wait_s)
    except asyncio.TimeoutError:
        return None
    return p if p.exists() else None


async def file_thumb(path: Path, wait_s: float = 20.0) -> Path | None:
    """The thumbnail of a picture inside a kit (its own frames, reference pictures)."""
    import asyncio
    name = file_thumb_name(path)
    p = thumbs_dir() / f"{name}.webp"
    if p.exists():
        return p
    loop = asyncio.get_running_loop()
    fut = loop.create_future()

    def done(ok: bool) -> None:
        loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(ok))
    if ensure(name, path, prio=0, done=done):
        return p
    try:
        await asyncio.wait_for(fut, wait_s)
    except asyncio.TimeoutError:
        return None
    return p if p.exists() else None


def sweep(project_ids: list[str], mids) -> int:
    """Queue (background) every listed media that has a file but no thumbnail yet. Returns how many were queued."""
    have = _listing(thumbs_dir())
    n = 0
    for mid in mids:
        mid = (mid or "").lower()
        if not mid or not MID_RE.match(mid) or mid in have:
            continue
        with _lock:
            if mid in _jobs or (mid in _failed and time.time() - _failed[mid] < FAIL_RETRY_S):
                continue
        src = source_for(project_ids, mid)
        if src is not None:
            ensure(mid, src, prio=1, known_missing=True)
            n += 1
    return n


def on_media_stored(project_id: str, media_name: str, path: Path) -> None:
    """Called when FlowPilot archives a take: its thumbnail is made in the background right away."""
    try:
        mid = (media_name or "").lower()
        if MID_RE.match(mid):
            ensure(mid, Path(path), prio=1)
    except Exception:  # noqa: BLE001 - never breaks a download
        pass


def status() -> dict:
    with _lock:
        queued = len(_jobs)
    return {"queued": queued, **{k: (round(v) if isinstance(v, float) else v) for k, v in STATS.items()}}
