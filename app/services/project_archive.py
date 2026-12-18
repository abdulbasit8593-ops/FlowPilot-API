"""Download an entire project to the PC — every generation's video/image, its
thumbnail, and all metadata — so it can be viewed locally and, on later runs,
only NEW generations are fetched.

Runs as a background task with live progress (WS `{type:"archive"}` frames + a
status dict). Incremental: any clip already on disk is skipped, so re-archiving
a project only downloads what's new. Storage layout (per the chosen design):

    dataDir/projects/<projectId>/
        manifest.json              project meta + every generation + local paths
        media/<mediaName>.<ext>    full videos (mp4) and images
        thumbs/<mediaName>.jpg     thumbnails
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import threading
import time
import uuid
from pathlib import Path

from app.config import CFG
from app.logger import LOG, SILENT, iso_now_z
from app.services.locks import engine_lock
from app.services.registry import registry
from app.ws import manager

# Signed-URL fetches (app/engine/media_source.py) run this many wide, no
# browser involved. Media that needs the hover/menu fallback instead is
# fetched one clip at a time on the scan tab (scan_lock is not shareable), so
# this number does not bound how fast THOSE clips come back - only how many
# signed-URL fetches can be in flight at once.
ARCHIVE_CONCURRENCY = 4

# _download_many's circuit breaker: after this many CONSECUTIVE media fetches
# fail on the browser rungs (hover/menu), Flow is clearly refusing right now -
# every remaining item in that batch is fetched with allow_browser=False so a
# bad run doesn't hammer the scan tab once per clip for no benefit.
BROWSER_FAILURE_LIMIT = 3

NOT_ARCHIVED_MSG = (
    "This project has not been archived yet - POST /api/project-scan writes its "
    "manifest.json; POST /api/download-project also saves every clip and thumbnail."
)


def manifest_hash(path: Path) -> str | None:
    """SHA-1 of the manifest bytes, or None when there is no manifest. Cheap
    enough to compute per request; lets the dashboard poll without re-reading
    450 KB when nothing changed."""
    try:
        return hashlib.sha1(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def _usable_file(p: Path | None) -> Path | None:
    """A recorded file only counts when it exists and is not empty; a zero-byte
    file is a failed download and must be treated as missing."""
    try:
        return p if p is not None and p.is_file() and p.stat().st_size > 0 else None
    except OSError:
        return None


# manifest.json has three read-modify-write callers (rebuild_manifest,
# verify_project and local_status's verify branch) that run on the event loop
# AND on worker threads (verify_all_on_startup, asyncio.to_thread). Without a
# per-project lock two of them interleave and one update is lost; without a
# unique temp file they also fight over the same manifest.tmp and can publish a
# torn file. One lock per project id, one temp name per write.
_locks_guard = threading.Lock()
_manifest_locks: dict[str, threading.RLock] = {}
_restore_locks: dict[str, asyncio.Lock] = {}

RESTORE_BUSY = "restore already running"


def _manifest_lock(project_id: str) -> threading.RLock:
    """The re-entrant lock guarding one project's manifest.json."""
    with _locks_guard:
        lock = _manifest_locks.get(project_id)
        if lock is None:
            lock = threading.RLock()
            _manifest_locks[project_id] = lock
        return lock


def _restore_lock(project_id: str) -> asyncio.Lock:
    """The single-flight lock for one project's restore run (event loop only)."""
    with _locks_guard:
        lock = _restore_locks.get(project_id)
        if lock is None:
            lock = asyncio.Lock()
            _restore_locks[project_id] = lock
        return lock


def _write_manifest_atomic(path: Path, manifest: dict) -> None:
    """Publish a manifest through a temp file nobody else can be writing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"manifest.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        tmp.replace(path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def STATE_CONTEXT():
    """True while the automated Chrome is up (the batch download needs the scan tab)."""
    from app.engine.state import STATE
    return STATE.context is not None


class ArchiveJob:
    def __init__(self, project_id: str, liked_only: bool, kind: str = "archive") -> None:
        self.projectId = project_id
        self.likedOnly = liked_only
        self.kind = kind                # "archive" | "gallery-sync"
        self.progress = None
        self.status = "starting"       # starting|scanning|downloading|complete|failed
        self.phase = ""
        self.total = 0
        self.done = 0
        self.skipped = 0
        self.failed = 0
        self.restored = 0            # files that were missing on disk and came back
        self.savedBytes = 0
        self.error = None
        self.startedAt = iso_now_z()
        self.completedAt = None
        self.projectUid = None
        self.generationCount = 0
        self.errors: list[dict] = []     # per-clip failures, with Flow's reason
        self.sources: dict = {}          # where the bytes came from: batch / signed-url / hover / menu / ...

    def public(self) -> dict:
        return {
            "projectId": self.projectId,
            "projectUid": self.projectUid,
            "likedOnly": self.likedOnly,
            "kind": self.kind,
            "status": self.status,
            "phase": self.phase,
            "total": self.total,
            "done": self.done,
            "skipped": self.skipped,
            "failed": self.failed,
            "restored": self.restored,
            "savedBytes": self.savedBytes,
            "remaining": max(0, self.total - self.done),
            "sources": self.sources,
            "generationCount": self.generationCount,
            "error": self.error,
            "errors": self.errors[-50:],
            "startedAt": self.startedAt,
            "completedAt": self.completedAt,
        }

    def broadcast(self) -> None:
        try:
            asyncio.get_running_loop().create_task(
                manager.send_all({"type": "archive", "data": self.public()})
            )
        except RuntimeError:
            pass


class ArchiveManager:
    def __init__(self) -> None:
        self.jobs: dict[str, ArchiveJob] = {}

    def get(self, project_id: str) -> ArchiveJob | None:
        return self.jobs.get(project_id)

    def start(self, project_id: str, liked_only: bool, kind: str = "archive") -> ArchiveJob:
        existing = self.jobs.get(project_id)
        if existing and existing.status in ("scanning", "downloading", "starting"):
            return existing  # already running
        job = ArchiveJob(project_id, liked_only, kind)
        self.jobs[project_id] = job
        asyncio.get_running_loop().create_task(self._run(job))
        return job

    async def _download_many(self, project_id: str, media_names: list[str], *, want_media: bool = True,
                             want_thumb: bool = True, progress=None, on_progress=None,
                             media_browser: bool = True, batch_first: bool = True, browser: bool = True) -> dict:
        """THE download loop: media and/or thumbnails for `media_names`,
        skipping what is on disk. Signed-URL fetches (app/engine/media_source.py)
        run ARCHIVE_CONCURRENCY-wide with no browser involved; media that needs
        the hover/menu fallback instead is fetched ONE CLIP AT A TIME on the
        scan tab (scan_lock is not shareable), so this number does not bound
        how fast those clips come back - only how many signed-URL fetches can
        be in flight at once. Behind the archive job, /api/project-refresh,
        restore and the post-scan thumbnail pass.

        Circuit breaker: once BROWSER_FAILURE_LIMIT consecutive items are
        refused on the browser rungs (their media OR thumbnail error text
        contains "hover:", "menu:" or "browser:") — whether this call fetches
        media, thumbnails, or both — Flow is clearly refusing right now: every
        remaining item in this batch is fetched with allow_browser=False
        instead of hammering the scan tab once per clip for no benefit, and a
        media failure that follows is recorded with a "skipped browser rungs
        after ..." prefix. `out["breakerTripped"]` says whether that happened.

        `browser=False` uses signed URLs only: no batch button, hover or menu, so
        the scan tab's grid is never scrolled (the automatic refreshes; what is
        not fetched stays missing for a later restore or flow_download).

        Returns {saved, skipped, failed, bytes, errors:[{mediaName, error}],
        sources:{<media source>: count}, breakerTripped}. `progress` gets a
        "download" step every 5 items and at the end (plus one when the
        breaker trips); `on_progress(counts, done, total)` fires at the same
        per-5/at-the-end moments."""
        from app.engine.media_tracker import archive_media, archive_thumb, local_media_file, media_is_video

        out = {"saved": 0, "skipped": 0, "failed": 0, "bytes": 0, "errors": [], "sources": {},
               "breakerTripped": False}
        total = len(media_names)
        if not total:
            return out
        sem = asyncio.Semaphore(ARCHIVE_CONCURRENCY)
        lock = asyncio.Lock()
        breaker = {"tripped": False, "consecutive": 0}

        # Which generation each clip belongs to, and whether it is a video.
        kind: dict[str, bool | None] = {}
        row_of: dict[str, str] = {}
        rows: dict[str, list[str]] = {}
        try:
            from app.services.registry import registry
            for g in registry.project_generations(project_id, ordered=True):
                for t in g.get("tiles", []):
                    mn = t.get("mediaName")
                    if mn:
                        # isVideo is null for a tile read while it was still generating: not known
                        kind[mn] = t["isVideo"] if isinstance(t.get("isVideo"), bool) else None
                        row_of[mn] = g.get("uid") or ""
        except Exception:
            pass
        for mn in media_names:
            kind[mn] = media_is_video(project_id, mn, kind.get(mn))   # Flow's own record wins

        # BATCH FIRST: every row that still needs a VIDEO is fetched with ONE
        # click on Flow's "Download batch" button (all its clips at once, a zip
        # for several) - seconds per row instead of a hover per clip. Anything
        # the batch did not deliver falls through to the per-clip ladder below.
        batch_saved: dict[str, dict] = {}
        if want_media and media_browser and batch_first and browser and STATE_CONTEXT():
            need_video_rows: dict[str, list[str]] = {}
            for mn in media_names:
                if kind.get(mn) and not local_media_file(project_id, mn):
                    need_video_rows.setdefault(row_of.get(mn) or mn, []).append(mn)
            if need_video_rows:
                from app.engine.batch_download import download_batch
                if progress is not None:
                    progress.step("batch", f"{len(need_video_rows)} row(s) with videos to fetch - one 'Download batch' click each",
                                  source="scan tab", batchRows=len(need_video_rows))
                for i, (uid, names) in enumerate(need_video_rows.items(), 1):
                    # every clip of the row, so the zip maps cleanly onto the tiles
                    full_row = [t for t, u in row_of.items() if u == uid] or names
                    try:
                        r = await download_batch(project_id, full_row, SILENT)
                    except Exception as e:
                        r = {"ok": False, "error": str(e)}
                    if r.get("ok"):
                        for s in r.get("saved", []):
                            batch_saved[s["mediaName"]] = s
                        if progress is not None and (i % 3 == 0 or i == len(need_video_rows)):
                            progress.step("batch", f"row {i}/{len(need_video_rows)} · {len(batch_saved)} clip(s) saved by batch download",
                                          source="scan tab", batchRows=len(need_video_rows), batchSaved=len(batch_saved))
                    else:
                        LOG.warn(f"Batch download for row {uid} failed ({r.get('error')}); its clips take the per-clip ladder.")
                for mn, s in batch_saved.items():
                    if mn in media_names:
                        out["saved"] += 1
                        out["bytes"] += s.get("bytes", 0)
                        out["sources"]["batch"] = out["sources"].get("batch", 0) + 1
                if on_progress is not None and batch_saved:
                    on_progress(dict(out), out["saved"], total)

        def tick() -> None:
            done = out["saved"] + out["skipped"] + out["failed"]
            if done % 5 == 0 or done == total:
                if progress is not None:
                    progress.step("download",
                                  f"{done}/{total} · {out['skipped']} already on disk · {out['failed']} failed · "
                                  f"{out['bytes'] // 1048576} MB",
                                  source="Flow", done=done, total=total, saved=out["saved"],
                                  skipped=out["skipped"], failed=out["failed"], bytes=out["bytes"])
                if on_progress is not None:
                    on_progress(dict(out), done, total)

        def note_breaker(allow_browser: bool, attempts: list[tuple[bool, str]]) -> None:
            """Caller holds `lock`. `attempts` is [(ok, rawErrorText), ...] for
            every browser-capable rung this item tried this call (media and/or
            thumbnail) — a refusal on EITHER counts toward the breaker, and a
            clean success on either resets it. An already-forced item
            (allow_browser False) never moves the tally: its outcome only
            proves the ladder still works without the browser."""
            if not allow_browser or not attempts:
                return
            refused = any(not ok and any(tok in (raw or "") for tok in ("hover:", "menu:", "browser:"))
                          for ok, raw in attempts)
            if refused:
                breaker["consecutive"] += 1
                if breaker["consecutive"] >= BROWSER_FAILURE_LIMIT and not breaker["tripped"]:
                    breaker["tripped"] = True
                    out["breakerTripped"] = True
                    if progress is not None:
                        progress.step(
                            "download",
                            f"browser rungs disabled for the rest of this batch after "
                            f"{BROWSER_FAILURE_LIMIT} consecutive refusals",
                            source="Flow", breaker=True)
                    LOG.warn(
                        f"Project {project_id[:8]}: {BROWSER_FAILURE_LIMIT} consecutive Flow "
                        f"refusals fetching media - browser rungs disabled for the rest of "
                        f"this download batch."
                    )
            elif any(ok for ok, _ in attempts):
                breaker["consecutive"] = 0
            # else: every attempt failed but none for a browser-rung reason —
            # leave the tally untouched (it's not evidence either way).

        async def one(mn: str) -> None:
            async with sem:
                # Read once at the top: everything this item does uses the
                # breaker state as it stood when the item STARTED.
                forced_no_browser = breaker["tripped"]
                allow_browser = browser and not forced_no_browser
                if want_media and mn in batch_saved:
                    # already counted as saved by the batch phase; only the thumbnail is left
                    thumb = None
                    if want_thumb:
                        try:
                            thumb = await archive_thumb(project_id, mn, allow_browser=allow_browser)
                        except Exception as e:
                            thumb = {"ok": False, "error": str(e)}
                    async with lock:
                        if thumb is not None and not thumb.get("ok"):
                            out["errors"].append({"mediaName": mn, "error": f"thumbnail: {thumb.get('error')}"})
                        tick()
                    return
                if want_media and local_media_file(project_id, mn):
                    # Media already on disk: still keep the thumbnail attempt's
                    # result instead of swallowing it, so a failed thumbnail
                    # for an otherwise-skipped clip is visible and counts
                    # toward the breaker like any other browser-rung refusal.
                    thumb = None
                    if want_thumb:
                        try:
                            thumb = await archive_thumb(project_id, mn, allow_browser=allow_browser)
                        except Exception as e:
                            thumb = {"ok": False, "error": str(e)}
                    async with lock:
                        out["skipped"] += 1
                        if thumb is not None and not thumb.get("ok"):
                            out["errors"].append({"mediaName": mn, "error": f"thumbnail: {thumb.get('error')}"})
                        if thumb is not None:
                            note_breaker(allow_browser, [(bool(thumb.get("ok")), thumb.get("error") or "")])
                        tick()
                    return
                err = None
                res = None
                thumb = None
                if want_thumb:
                    try:
                        thumb = await archive_thumb(project_id, mn, allow_browser=allow_browser)
                        if not thumb.get("ok"):
                            err = f"thumbnail: {thumb.get('error')}"
                    except Exception as e:
                        thumb = {"ok": False, "error": str(e)}
                        err = f"thumbnail: {e}"
                if want_media:
                    try:
                        res = await archive_media(project_id, mn, SILENT, allow_browser=allow_browser and media_browser,
                                                  is_video=kind.get(mn))
                        if not res.get("ok"):
                            reason = res.get("error") or "download failed"
                            err = (f"skipped browser rungs after {BROWSER_FAILURE_LIMIT} consecutive "
                                   f"Flow refusals: {reason}" if forced_no_browser else reason)
                    except Exception as e:
                        res = None
                        reason = f"media: {e}"
                        err = (f"skipped browser rungs after {BROWSER_FAILURE_LIMIT} consecutive "
                               f"Flow refusals: {reason}" if forced_no_browser else reason)
                async with lock:
                    attempts: list[tuple[bool, str]] = []
                    if want_media:
                        if res and res.get("ok"):
                            out["saved"] += 1
                            out["bytes"] += res.get("bytes", 0)
                            src = res.get("source") or "disk"
                            out["sources"][src] = out["sources"].get(src, 0) + 1
                            if err:   # media saved but its thumbnail failed: recorded, not a failed clip
                                out["errors"].append({"mediaName": mn, "error": err})
                        else:
                            out["failed"] += 1
                            out["errors"].append({"mediaName": mn, "error": err})
                        attempts.append((bool(res and res.get("ok")), (res.get("error") if res else None) or ""))
                        if want_thumb and thumb is not None:
                            attempts.append((bool(thumb.get("ok")), thumb.get("error") or ""))
                    else:
                        if thumb and thumb.get("ok") and thumb.get("skipped"):
                            out["skipped"] += 1
                        elif thumb and thumb.get("ok"):
                            out["saved"] += 1
                            out["bytes"] += thumb.get("bytes", 0)
                        else:
                            out["failed"] += 1
                            out["errors"].append({"mediaName": mn, "error": err})
                        if thumb is not None:
                            attempts.append((bool(thumb.get("ok")), thumb.get("error") or ""))
                    note_breaker(allow_browser, attempts)
                    tick()

        await asyncio.gather(*(one(m) for m in media_names))
        return out

    async def download_thumbnails(self, project_id: str, gens: list[dict], progress=None) -> dict:
        """Save the thumbnail of every complete clip in `gens` (skipping those on
        disk) so the local-first dashboard has previews without asking Flow
        again, then rebuild the manifest so thumbFile is recorded. Signed-URL
        fetches run ARCHIVE_CONCURRENCY-wide without the browser and the API
        stays fully usable meanwhile; media that needs the hover/menu fallback
        instead is fetched one clip at a time on the scan tab."""
        from app.services.progress import NOOP
        p = progress or NOOP
        targets: list[str] = []
        seen: set[str] = set()
        for g in gens:
            for t in g.get("tiles", []):
                mn = t.get("mediaName")
                if mn and t.get("state") == "complete" and mn not in seen:
                    seen.add(mn)
                    targets.append(mn)
        p.step("thumbnails", f"saving thumbnails for {len(targets)} clip(s)", source="Flow", thumbTargets=len(targets))
        res = await self._download_many(project_id, targets, want_media=False, want_thumb=True, progress=p)
        # Images are free to keep at full size: Flow's image server hands the
        # stored original for the thumbnail token (=s0), no browser needed - so
        # every image is LOCAL right after a scan. Videos stay FLOW until fetched.
        images = []
        for g in gens:
            for t in g.get("tiles", []):
                mn = t.get("mediaName")
                if mn and t.get("state") == "complete" and not t.get("isVideo") and mn not in images:
                    images.append(mn)
        if images:
            p.step("images", f"saving {len(images)} image(s) at full size from Flow's image server", source="Flow", imageTargets=len(images))
            ri = await self._download_many(project_id, images, want_media=True, want_thumb=False, progress=p,
                                           media_browser=False, batch_first=False)
            p.step("images", f"{ri['saved']} image(s) saved at full size · {ri['skipped']} already on disk · {ri['failed']} not available yet",
                   source="disk", imagesSaved=ri["saved"], imagesFailed=ri["failed"])
        await asyncio.to_thread(self.rebuild_manifest, project_id)
        p.step("thumbnails",
               f"{res['saved']} thumbnails saved · {res['skipped']} already on disk · {res['failed']} failed",
               source="disk", thumbsSaved=res["saved"], thumbsFailed=res["failed"])
        if res["failed"]:
            LOG.warn(f"{res['failed']} thumbnail(s) for {project_id[:8]} could not be saved - see the progress frames.")
        return res

    async def _run(self, job: ArchiveJob) -> None:
        from app.engine.project_scan import scan_project
        from app.services.progress import start_progress

        p = start_progress(job.kind, job.projectId, likedOnly=job.likedOnly)
        job.progress = p
        try:
            # Files deleted while the app was closed must be re-downloaded, not skipped.
            await asyncio.to_thread(self.verify_project, job.projectId)
            p.step("verify", "checked every recorded file on disk", source="disk")
            job.status = "scanning"
            job.phase = "Scanning project"
            job.broadcast()
            # The archive sweep runs on the dedicated SCAN tab: a 60-second
            # sweep no longer delays a generation, and can never navigate the
            # user's generation tab.
            from app.engine.projects import ensure_in_project
            from app.services.scanner import scan_scope
            async with scan_scope(LOG):
                nav = await ensure_in_project(job.projectId, LOG)
                if not nav.get("ok"):
                    raise RuntimeError(nav["error"])
                scan = await scan_project(LOG, inject=False, progress=p)
            if not scan.get("ok"):
                raise RuntimeError(scan.get("error", "scan failed"))

            gens = scan["generations"]
            job.projectUid = scan["project"]["uid"]
            job.generationCount = len(gens)

            # 2. Build the download list (all clips, or liked only).
            targets: list[str] = []
            for g in gens:
                for t in g.get("tiles", []):
                    mn = t.get("mediaName")
                    if not mn or (job.likedOnly and not t.get("liked")):
                        continue
                    targets.append(mn)
            seen: set[str] = set()
            targets = [m for m in targets if not (m in seen or seen.add(m))]
            job.total = len(targets)
            job.status = "downloading"
            job.phase = f"Downloading {job.total} clip(s)"
            job.broadcast()

            def on_progress(counts: dict, done: int, total: int) -> None:
                job.done = done
                job.skipped = counts["skipped"]
                job.failed = counts["failed"]
                job.savedBytes = counts["bytes"]
                job.sources = dict(counts.get("sources") or {})
                job.phase = f"Downloading {done}/{total} · {max(0, total - done)} remaining"
                job.broadcast()

            # 3. Download media + thumbnail for each (skipping what's on disk).
            res = await self._download_many(job.projectId, targets, progress=p, on_progress=on_progress)
            job.done = job.total
            job.skipped, job.failed, job.savedBytes = res["skipped"], res["failed"], res["bytes"]
            job.sources = dict(res.get("sources") or {})
            job.errors.extend(res["errors"])

            # 4. Restore anything the manifest still flags as missing on disk
            #    (files deleted while the app was closed are not in `targets`
            #    when their clip is already recorded).
            job.phase = "Restoring missing files"
            job.broadcast()
            restored = await self.download_missing(job.projectId, progress=p)
            job.restored = restored["restored"]
            if restored["errors"]:
                job.errors.extend(restored["errors"])

            # 5. Write the manifest (metadata + local paths + Flow order) from the
            #    registry, so it matches what an incremental refresh produces.
            manifest = await asyncio.to_thread(self.rebuild_manifest, job.projectId)
            p.step("manifest",
                   f"rebuilt · {manifest['generationCount']} rows · "
                   f"{manifest['downloadedClipCount']} clips downloaded",
                   source="disk", rows=manifest["generationCount"])

            job.status = "complete"
            job.phase = "Complete"
            job.completedAt = iso_now_z()
            job.broadcast()
            p.finish(True, f"complete · {job.done - job.failed}/{job.total} clip(s) on disk · "
                           f"{job.failed} failed · {job.restored} restored")
            LOG.success(
                f"Archived project {job.projectUid} ({job.projectId[:8]}): "
                f"{job.done - job.failed}/{job.total} clip(s) on disk "
                f"({job.skipped} already had, {job.failed} failed), "
                f"{job.savedBytes // (1024*1024)} MB new."
            )
        except Exception as err:
            job.status = "failed"
            job.error = str(err)
            job.completedAt = iso_now_z()
            job.broadcast()
            p.finish(False, str(err))
            LOG.error(f"Project archive failed for {job.projectId[:8]}: {err}")

    def rebuild_manifest(self, project_id: str) -> dict:
        """Rewrite manifest.json from the registry (ordered) + local files. Used
        after incremental downloads so the JSON always reflects everything on
        disk, in Flow order, with maximum per-generation info."""
        from app.engine.media_tracker import local_media_file, local_thumb_file

        proj = registry.touch_project(project_id)
        gens = registry.project_generations(project_id, ordered=True)
        path = CFG.project_manifest_path(project_id)
        now = iso_now_z()
        # Read-modify-write: the read of the previous manifest and the write of
        # the new one must not interleave with verify_project on another thread.
        with _manifest_lock(project_id):
            # A file that is still gone must stay MISSING across rebuilds: remember
            # the previous manifest's flags by media name.
            prev_tiles: dict[str, dict] = {}
            prev_archived = now
            if path.exists():
                try:
                    prev_manifest = json.loads(path.read_text(encoding="utf-8"))
                    prev_archived = prev_manifest.get("archivedAt") or now
                    for pg in prev_manifest.get("generations", []):
                        for pt in pg.get("tiles", []):
                            if pt.get("mediaName"):
                                prev_tiles[pt["mediaName"]] = pt
                except Exception:
                    prev_tiles = {}
            out_gens = []
            for idx, g in enumerate(gens):
                tiles = []
                for t in g.get("tiles", []):
                    mn = t.get("mediaName")
                    mfile = _usable_file(local_media_file(project_id, mn)) if mn else None
                    tfile = _usable_file(local_thumb_file(project_id, mn)) if mn else None
                    prev = prev_tiles.get(mn or "", {})
                    # A file the previous manifest recorded but that is no longer
                    # usable is missing — whether or not a verify pass had already
                    # flagged it. Keeping the recorded name is what lets
                    # download_missing know which file to fetch back.
                    still_missing = bool(
                        (prev.get("mediaFile") and not mfile) or (prev.get("thumbFile") and not tfile)
                    )
                    tiles.append(
                        {
                            **{k: t.get(k) for k in
                               ("tileId", "editId", "mediaName", "isVideo", "liked",
                                "title", "state", "errorMessage")},
                            "mediaFile": mfile.name if mfile else (prev.get("mediaFile") if still_missing else None),
                            "thumbFile": tfile.name if tfile else (prev.get("thumbFile") if still_missing else None),
                            **({"missing": True,
                                "missingSince": prev.get("missingSince") or now} if still_missing else {}),
                        }
                    )
                out_gens.append(
                    {
                        **{k: g.get(k) for k in
                           ("uid", "prompt", "model", "aspectRatio", "duration", "resolution",
                            "mode", "references", "tileCount", "likedCount", "failedCount",
                            "created", "firstSeenAt", "lastSeenAt")},
                        "flowOrder": idx,
                        "tiles": tiles,
                    }
                )
            manifest = {
                "projectId": project_id,
                "projectUid": proj["uid"],
                "name": proj.get("name"),
                "archivedAt": prev_archived,
                "updatedAt": now,
                "generationCount": len(out_gens),
                "clipCount": sum(g["tileCount"] or 0 for g in out_gens),
                "downloadedClipCount": len(registry.downloaded_media(project_id)),
                # The previous integrity block described the previous file list;
                # carrying it over would claim a check that never ran. None makes
                # the next local_status treat it as stale and re-verify.
                "integrity": None,
                "generations": out_gens,
            }
            _write_manifest_atomic(path, manifest)
        return manifest

    def local_status(self, project_id: str, verify_if_stale: bool = True,
                     force_verify: bool = False) -> dict:
        """What the PC holds for a project - no browser, disk + registry only.
        The dashboard asks this FIRST so a never-archived project gets a real
        'nothing on disk yet' state instead of two 404s.

        `force_verify` runs verify_project regardless of how fresh the last
        check is, then reads the manifest once — so a caller that wants a fresh
        check never has to verify twice. Blocking disk work: call it through
        asyncio.to_thread from a route."""
        path = CFG.project_manifest_path(project_id)
        rec = registry.project_record(project_id) or {}
        base = {
            "projectId": project_id,
            "directory": str(CFG.project_dir(project_id)),
            "registryUid": rec.get("uid"),
            "lastScanAt": rec.get("lastScanAt"),
            "generationCountKnown": rec.get("generationCount"),
        }
        if not path.exists():
            return {**base, "archived": False}
        # One lock for the read, the (optional) verify and the re-read, so the
        # numbers reported always describe a single consistent manifest.
        with _manifest_lock(project_id):
            try:
                m = json.loads(path.read_text(encoding="utf-8"))
            except Exception as err:
                return {**base, "archived": True, "manifestPath": str(path),
                        "hash": manifest_hash(path),
                        "generationCount": 0, "clipCount": 0, "mediaOnDisk": 0, "missingCount": 0,
                        "lastArchiveAt": None, "archivedAt": None, "integrity": None,
                        "manifestError": f"manifest unreadable: {err}"}
            if force_verify or verify_if_stale:
                stale = True
                last = (m.get("integrity") or {}).get("checkedAt")
                if last and not force_verify:
                    try:
                        from datetime import datetime, timezone
                        dt = datetime.fromisoformat(last.replace("Z", "+00:00"))
                        stale = (datetime.now(timezone.utc) - dt).total_seconds() > 60
                    except Exception:
                        stale = True
                if stale:
                    self.verify_project(project_id)
                    m = json.loads(path.read_text(encoding="utf-8"))
            current_hash = manifest_hash(path)
        tiles = [t for g in m.get("generations", []) for t in g.get("tiles", [])]
        return {
            **base,
            "archived": True,
            "manifestPath": str(path),
            "hash": current_hash,
            "generationCount": len(m.get("generations", [])),
            "clipCount": len(tiles),
            "mediaOnDisk": sum(1 for t in tiles if t.get("mediaFile") and not t.get("missing")),
            "missingCount": sum(1 for t in tiles if t.get("missing")),
            "lastArchiveAt": m.get("updatedAt"),
            "archivedAt": m.get("archivedAt"),
            "integrity": m.get("integrity"),
        }

    def verify_project(self, project_id: str) -> dict:
        """Check every recorded file on disk. Files that are gone (or zero
        bytes) are flagged missing:true on their manifest tile and dropped from
        the registry's downloaded set; files that came back lose the flag. The
        manifest gets an `integrity` block. Pure disk work - no browser."""
        path = CFG.project_manifest_path(project_id)
        if not path.exists():
            return {"ok": False, "error": "not archived", "checked": 0, "present": 0, "missing": [], "changed": False}
        media_dir = CFG.project_media_dir(project_id)
        thumbs_dir = CFG.project_thumbs_dir(project_id)
        now = iso_now_z()
        checked = present = 0
        missing: list[dict] = []
        changed = False

        def _present(d: Path, name: str | None) -> bool:
            return True if not name else _usable_file(d / name) is not None

        # Read-modify-write: a rebuild_manifest on another thread must not land
        # between the read and the write, or its update would be lost.
        with _manifest_lock(project_id):
            m = json.loads(path.read_text(encoding="utf-8"))
            for g in m.get("generations", []):
                for t in g.get("tiles", []):
                    mfile, tfile = t.get("mediaFile"), t.get("thumbFile")
                    if not mfile and not tfile:
                        continue
                    checked += 1
                    m_ok, t_ok = _present(media_dir, mfile), _present(thumbs_dir, tfile)
                    if m_ok and t_ok:
                        present += 1
                        if t.get("missing"):
                            t.pop("missing", None)
                            t.pop("missingSince", None)
                            changed = True
                        continue
                    if not t.get("missing"):
                        t["missing"] = True
                        t["missingSince"] = now
                        changed = True
                    missing.append({
                        "mediaName": t.get("mediaName"),
                        "mediaFile": mfile if not m_ok else None,
                        "thumbFile": tfile if not t_ok else None,
                        "genUid": g.get("uid"),
                    })
                    if not m_ok and t.get("mediaName"):
                        registry.forget_clip_download(project_id, t["mediaName"])

            m["integrity"] = {"checkedAt": now, "checked": checked, "present": present, "missing": len(missing)}
            _write_manifest_atomic(path, m)
        return {"ok": True, "checked": checked, "present": present, "missing": missing, "changed": changed}

    async def verify_all_on_startup(self) -> None:
        """Every archived project, once, at boot: catches files deleted while
        the app was closed. stat() calls only; logs one line per project with
        something missing."""
        root = CFG.projects_archive_dir
        if not root.is_dir():
            return
        pids = [d.name for d in root.iterdir() if (d / "manifest.json").is_file()]
        flagged = 0
        for pid in pids:
            try:
                res = await asyncio.to_thread(self.verify_project, pid)
            except Exception as err:
                LOG.warn(f"Archive check failed for {pid[:8]}: {err}")
                continue
            if res.get("missing"):
                flagged += 1
                LOG.warn(f"Archive check: project {pid[:8]} has {len(res['missing'])} file(s) missing on disk "
                         f"- they will be restored on its next scan.")
        LOG.info(f"Archive check complete: {len(pids)} project(s), {flagged} with missing files.")

    async def download_missing(self, project_id: str, progress=None, browser: bool = True) -> dict:
        """Re-download every clip the manifest flags missing:true, through the
        media-source ladder. Signed-URL fetches run ARCHIVE_CONCURRENCY-wide
        without the browser and the API stays fully usable meanwhile; media
        that needs the hover/menu fallback instead is fetched one clip at a
        time on the scan tab, so a project whose missing clips have no fresh
        signed URL restores slower than one that is all fast-path.

        Single-flight per project: a scan, the archive job, a refresh and the
        Restore button can all ask at once, and a second concurrent call returns
        `skipped:"restore already running"` with zero counts instead of fetching
        the same files twice."""
        restore_lock = _restore_lock(project_id)
        if restore_lock.locked():
            return {"attempted": 0, "restored": 0, "failed": 0, "errors": [],
                    "breakerTripped": False, "skipped": RESTORE_BUSY}
        async with restore_lock:
            return await self._download_missing_locked(project_id, progress, browser)

    async def _download_missing_locked(self, project_id: str, progress=None, browser: bool = True) -> dict:
        from app.services.progress import NOOP
        p = progress or NOOP
        out = {"attempted": 0, "restored": 0, "failed": 0, "errors": [], "breakerTripped": False}
        res = await asyncio.to_thread(self.verify_project, project_id)
        if not res.get("ok") or not res.get("missing"):
            p.step("restore", "nothing missing on disk", source="disk", attempted=0, restored=0)
            return out
        # A zero-byte file is a failed download; the archive helpers would see
        # it as "already on disk", so clear it first.
        for m in res["missing"]:
            for d, name in ((CFG.project_media_dir(project_id), m.get("mediaFile")),
                            (CFG.project_thumbs_dir(project_id), m.get("thumbFile"))):
                if name:
                    f = d / name
                    try:
                        if f.is_file() and f.stat().st_size == 0:
                            f.unlink()
                    except OSError:
                        pass
        need_media = [m["mediaName"] for m in res["missing"] if m.get("mediaName") and m.get("mediaFile")]
        thumb_only = [m["mediaName"] for m in res["missing"]
                      if m.get("mediaName") and not m.get("mediaFile") and m.get("thumbFile")]
        out["attempted"] = len(need_media) + len(thumb_only)
        p.step("restore", f"{out['attempted']} file(s) missing on disk - fetching them back", source="Flow",
               attempted=out["attempted"])
        a = await self._download_many(project_id, need_media, want_media=True, want_thumb=True, browser=browser)
        b = await self._download_many(project_id, thumb_only, want_media=False, want_thumb=True, browser=browser)
        out["restored"] = a["saved"] + b["saved"]
        out["failed"] = a["failed"] + b["failed"]
        out["errors"] = a["errors"] + b["errors"]
        out["breakerTripped"] = a["breakerTripped"] or b["breakerTripped"]
        await asyncio.to_thread(self.rebuild_manifest, project_id)
        await asyncio.to_thread(self.verify_project, project_id)
        p.step("restore", f"{out['attempted']} attempted · {out['restored']} restored · {out['failed']} failed",
               source="Flow", attempted=out["attempted"], restored=out["restored"], failed=out["failed"])
        if out["restored"]:
            LOG.success(f"Restored {out['restored']} missing file(s) for project {project_id[:8]}.")
        if out["failed"]:
            LOG.warn(f"{out['failed']} missing file(s) for {project_id[:8]} could not be restored - see errors.")
        return out

    async def download_new_generations(self, project_id: str, gens: list[dict], progress=None,
                                       browser: bool = True) -> dict:
        """Download media+thumbnail for the given (new) generations' complete
        clips, skipping anything already on disk. Signed-URL fetches run
        ARCHIVE_CONCURRENCY-wide without the browser and the API stays fully
        usable meanwhile; media that needs the hover/menu fallback instead is
        fetched one clip at a time on the scan tab. Used by
        /api/project-refresh and the post-batch refresh."""
        targets: list[str] = []
        seen: set[str] = set()
        for g in gens:
            for t in g.get("tiles", []):
                mn = t.get("mediaName")
                if mn and t.get("state") == "complete" and mn not in seen:
                    seen.add(mn)
                    targets.append(mn)
        res = await self._download_many(project_id, targets, progress=progress, browser=browser)
        # Rebuild whenever NEW generations were registered - even an all-failed
        # one must reach the manifest, or its error record would be invisible.
        if gens:
            await asyncio.to_thread(self.rebuild_manifest, project_id)
        return res

    def list_archives(self) -> list[dict]:
        """Every project with a manifest on disk, summarised for the Projects
        workspace: row counts, files on disk, missing files, archive and scan
        times. Disk only."""
        base = CFG.projects_archive_dir
        out: list[dict] = []
        if not base.is_dir():
            return out
        for d in base.iterdir():
            mp = d / "manifest.json"
            if not mp.exists():
                continue
            try:
                m = json.loads(mp.read_text(encoding="utf-8"))
            except Exception:
                out.append({"projectId": d.name, "manifestError": "manifest unreadable"})
                continue
            pid = m.get("projectId") or d.name
            tiles = [t for g in m.get("generations", []) for t in g.get("tiles", [])]
            media_dir = d / "media"
            rec = registry.project_record(pid) or {}
            out.append({
                "projectId": pid,
                "projectUid": m.get("projectUid") or rec.get("uid"),
                "name": m.get("name") or rec.get("name"),
                "archivedAt": m.get("archivedAt"),
                "updatedAt": m.get("updatedAt"),
                "lastScanAt": rec.get("lastScanAt"),
                "generationCount": m.get("generationCount"),
                "clipCount": m.get("clipCount"),
                "mediaOnDisk": sum(1 for t in tiles if t.get("mediaFile") and not t.get("missing")),
                "filesInMediaDir": len(list(media_dir.glob("*.*"))) if media_dir.is_dir() else 0,
                "missingCount": sum(1 for t in tiles if t.get("missing")),
                "downloadedClipCount": m.get("downloadedClipCount"),
                "integrity": m.get("integrity"),
            })
        out.sort(key=lambda x: x.get("updatedAt") or x.get("archivedAt") or "", reverse=True)
        return out


archive_manager = ArchiveManager()
