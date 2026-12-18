"""In-memory background queue behind POST /api/generate.

A job runs the shared submission path (app/services/submit.py): settings ->
prompt -> Generate. When Flow accepts it, the job is `completed` and carries
the `generationId` that tracks the outputs (GET /api/generation-status) and
Flow's media ids. When Flow refuses, the job is `failed` with Flow's message
and `flowError` (code, name, category).

Job ids look like `job_<ms>_<0-999>`; progress strings are queued ->
configuring_settings -> submitting_generation -> completed | failed. The
browser is launched automatically when it is closed.
"""
import asyncio
import random
import time

from pydantic import BaseModel

from app.config import CFG
from app.logger import LOG, SILENT, iso_now_z
from app.services.locks import engine_lock
from app.ws import fire_status, manager


class Job(BaseModel):
    id: str
    prompt: str
    settings: dict | None = None
    projectId: str | None = None
    status: str = "pending"
    progress: str = "queued"
    error: str | None = None
    flowError: dict | None = None
    generationId: str | None = None
    mediaIds: list[str] = []
    references: list | dict | None = None
    keepReferences: bool | None = None
    screenshot: dict | None = None       # the page when the job failed
    createdAt: str
    startedAt: str | None = None
    completedAt: str | None = None


class JobQueue:
    def __init__(self) -> None:
        self.queue: asyncio.Queue[Job] = asyncio.Queue()
        self.jobs: dict[str, Job] = {}
        self.active_job: Job | None = None

    def pending_count(self) -> int:
        return self.queue.qsize()

    def create_job(self, prompt: str, settings: dict | None = None, project_id: str | None = None,
                   references=None, keep_references: bool | None = None) -> Job:
        job_id = f"job_{int(time.time() * 1000)}_{random.randint(0, 999)}"
        job = Job(id=job_id, prompt=prompt, settings=settings, projectId=project_id, references=references,
                  keepReferences=keep_references, createdAt=iso_now_z())
        self.jobs[job_id] = job
        while len(self.jobs) > 300:
            victim = next((k for k, j in self.jobs.items() if j.status in ("completed", "failed")), None)
            if victim is None:
                break
            del self.jobs[victim]
        self.queue.put_nowait(job)
        LOG.info(f"Enqueued Job {job_id} in background process.")
        fire_status()
        return job

    async def worker(self) -> None:
        from app.engine.browser import launch_browser
        from app.engine.human import capture_failure, collect_failure_shots
        from app.engine.state import STATE
        from app.services.submit import SubmitError, submit_generation

        while True:
            job = await self.queue.get()
            shots = collect_failure_shots()
            self.active_job = job
            job.status = "processing"
            job.startedAt = iso_now_z()
            await manager.broadcast_status()
            LOG.info(f"Background consumer activated for Job {job.id}.")

            def phase(text: str) -> None:
                job.progress = "configuring_settings" if "settings" in text.lower() else (
                    "submitting_generation" if "submit" in text.lower() else job.progress)
                fire_status()

            try:
                if not STATE.context:
                    LOG.info("Browser is closed - launching Chrome for the queued job...")
                    async with engine_lock:
                        launched = await launch_browser(CFG, LOG)
                    if not launched.get("ok"):
                        raise SubmitError(f"Could not launch Chrome: {launched.get('error')}")
                    await asyncio.sleep(3)
                session, res = await submit_generation(job.prompt, job.settings or {}, project_id=job.projectId,
                                                       log=LOG, on_phase=phase, references=job.references,
                                                       keep_references=job.keepReferences)
                job.generationId = session.generationId
                job.mediaIds = list(session.mediaIds)
                job.status = "completed"
                job.progress = "completed"
                job.completedAt = iso_now_z()
                LOG.success(f"Job {job.id} submitted to Google Flow - tracking it as {session.generationId}.")
            except SubmitError as err:
                job.status, job.progress = "failed", "failed"
                job.error, job.flowError = str(err), err.flow_error
                job.completedAt = iso_now_z()
                LOG.error(f"Job {job.id} failed: {err}")
            except Exception as err:
                job.status, job.progress = "failed", "failed"
                job.error = str(err)
                job.completedAt = iso_now_z()
                LOG.error(f"Job {job.id} aborted due to error: {err}")
            finally:
                if job.status == "failed" and STATE.active_page is not None:
                    job.screenshot = shots[-1] if shots else await capture_failure(STATE.active_page, f"job_{job.id}", LOG)
                self.active_job = None
                await manager.broadcast_status()


job_queue = JobQueue()
