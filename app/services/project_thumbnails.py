"""Project thumbnails: save each project's cover image (from Flow's project
list) to <dataDir>/project_thumbnails/<projectId>.<ext>, as a background job
with live progress. The project-list sync already saves the covers of new and
changed projects; this job re-saves all of them (force) or fills the gaps.

  POST /api/download-project-thumbnails {refresh?, force?} -> {jobId, status}
  GET  /api/thumbnails-status                               -> {status}
  WS   {"type":"thumbnails","data":{...ThumbnailJob.public()}}
"""
from __future__ import annotations

import asyncio
import time

from app.config import CFG
from app.logger import LOG, SILENT
from app.services.registry import registry
from app.ws import manager

CONCURRENCY = 4
BROADCAST_EVERY = 5


def _existing_thumbnail(project_id: str):
    d = CFG.project_thumbnails_dir
    if not d.is_dir():
        return None
    for f in d.glob(f"{project_id}.*"):
        return f
    return None


def cover_src(url: str | None) -> str | None:
    """Flow's project cover URL at a thumbnail size."""
    if not url:
        return None
    return url if "=" in url.rsplit("/", 1)[-1] else url + "=s640-rw"


async def save_project_thumbnail(p: dict, force: bool = False) -> tuple[str, str]:
    """('saved'|'skipped'|'failed', detail) for one project card."""
    from app.engine.media_tracker import fetch_url_via_context, sniff_image_ext

    pid = p.get("projectId")
    if not pid:
        return "failed", "no projectId"
    if not force and _existing_thumbnail(pid):
        return "skipped", "already on disk"
    src = p.get("thumbnailSrc") or cover_src(p.get("coverUrl"))
    if not src and p.get("thumbnail"):
        src = f"https://flow.google.com/asb/{p['thumbnail']}=s512-rw"
    if not src:
        return "skipped", "project has no thumbnail"
    res = await fetch_url_via_context(src)
    if not res.get("ok"):
        return "failed", res.get("error") or "fetch failed"
    data = res["data"]
    target = CFG.project_thumbnails_dir
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"{pid}{sniff_image_ext(data)}"
    try:
        path.write_bytes(data)
    except Exception as err:
        return "failed", str(err)
    return "saved", str(path)


class ThumbnailJob:
    def __init__(self, refresh: bool, force: bool) -> None:
        self.jobId = f"thumbs_{int(time.time() * 1000)}"
        self.refresh, self.force = refresh, force
        self.status = "starting"          # starting|listing|downloading|complete|failed
        self.total = self.done = self.saved = self.skipped = self.failed = 0
        self.errors: list[dict] = []
        self.error: str | None = None
        self.directory = str(CFG.project_thumbnails_dir)
        self.startedAt = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.completedAt: str | None = None

    def public(self) -> dict:
        return {k: getattr(self, k) for k in
                ("jobId", "refresh", "force", "status", "total", "done", "saved", "skipped",
                 "failed", "errors", "error", "directory", "startedAt", "completedAt")}

    def broadcast(self) -> None:
        try:
            asyncio.get_running_loop().create_task(manager.send_all({"type": "thumbnails", "data": self.public()}))
        except RuntimeError:
            pass


class ThumbnailManager:
    def __init__(self) -> None:
        self._job: ThumbnailJob | None = None

    def last(self) -> ThumbnailJob | None:
        return self._job

    def start(self, refresh: bool = False, force: bool = False) -> ThumbnailJob:
        if self._job and self._job.status in ("starting", "listing", "downloading"):
            return self._job  # one at a time; a second click returns the running job
        job = ThumbnailJob(refresh, force)
        self._job = job
        asyncio.get_running_loop().create_task(self._run(job))
        return job

    async def _run(self, job: ThumbnailJob) -> None:
        try:
            from app.services.accounts import accounts
            if job.refresh:
                # Re-read the account's project list (and its cover images) from Flow first.
                from app.services.project_sync import sync_projects
                job.status = "listing"
                job.broadcast()
                r = await sync_projects("full", SILENT, download_thumbnails=False)
                if not r.get("ok"):
                    raise RuntimeError(r.get("error") or "project list failed")
            owner = accounts.current_id() if accounts.confirmed else None
            projects = []
            for row in registry.project_list(owner=owner):
                if row.get("deleted"):
                    continue
                rec = registry.project_record(row["projectId"]) or {}
                projects.append({**row, "coverUrl": rec.get("coverUrl"), "thumbnailSrc": rec.get("thumbnailSrc")
                                 if not rec.get("coverUrl") else None})
            job.total = len(projects)
            job.status = "downloading"
            job.broadcast()
            sem = asyncio.Semaphore(CONCURRENCY)
            lock = asyncio.Lock()

            async def one(p: dict):
                async with sem:
                    kind, detail = await save_project_thumbnail(p, job.force)
                async with lock:
                    job.done += 1
                    if kind == "saved":
                        job.saved += 1
                    elif kind == "skipped":
                        job.skipped += 1
                    else:
                        job.failed += 1
                        job.errors.append({"projectId": p.get("projectId"), "name": p.get("name"), "error": detail})
                    if job.done % BROADCAST_EVERY == 0 or job.done == job.total:
                        job.broadcast()

            await asyncio.gather(*(one(p) for p in projects))
            job.status = "complete"
            job.completedAt = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            job.broadcast()
            LOG.success(f"Thumbnails: {job.saved} saved, {job.skipped} skipped, {job.failed} failed "
                        f"of {job.total} project(s) -> {job.directory}")
        except Exception as err:
            job.status = "failed"
            job.error = str(err)
            job.completedAt = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            job.broadcast()
            LOG.error(f"Thumbnail job failed: {err}")


thumbnail_manager = ThumbnailManager()
