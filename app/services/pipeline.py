"""The end-to-end test pipeline — what this API exists for, as one job:

    image prompt ──► generate 1 image (image model) ──► download it at 4K
    (Flow's own "Download → 4K Upscaled") ──► upload that 4K file back into the
    SAME project ──► use it as the START FRAME of a batch of videos
    (Veo 3.1 - Lite [Lower Priority], frames mode) ──► download the videos
    (one "Download batch" click) ──► hand everything back with local files
    and URLs.

POST /api/pipeline/run        starts it, returns {jobId}; GET /api/pipeline/<id>
polls it. Every step is recorded with its timing, its outcome and, when it
fails, the exact reason (Google's own message where there is one). Progress
also streams as WS `pipeline` frames (the job) and `progress` frames
(kind "pipeline"). Nothing is hidden: a failed step fails the job and the
client sees which step, why, and what already succeeded.
"""
from __future__ import annotations

import asyncio
import random
import time
from pathlib import Path

from app.config import CFG
from app.logger import LOG, iso_now_z
from app.ws import manager

DEFAULTS = {
    "imageModel": "Nano Banana 3",
    "aspectRatio": "9:16",
    "imageQuality": "4k",
    "videoModel": "Veo 3.1 - Lite [Lower Priority]",
    "videoCount": "x2",
    "seconds": "8s",
}
STEP_NAMES = ["project", "image", "image-4k", "upload", "videos", "deliver"]


class PipelineJob:
    def __init__(self, payload: dict) -> None:
        now = int(time.time() * 1000)
        self.jobId = f"pipe_{now}_{random.randint(0, 999)}"
        self.params = {**DEFAULTS, **{k: v for k, v in payload.items() if v not in (None, "")}}
        self.params["videoPrompt"] = self.params.get("videoPrompt") or self.params.get("imagePrompt")
        self.projectId = payload.get("projectId")
        self.status = "queued"          # queued | running | complete | failed
        self.step = None
        self.steps = [{"name": n, "status": "pending", "startedAt": None, "endedAt": None, "detail": None, "error": None} for n in STEP_NAMES]
        self.error = None
        self.result: dict = {"image": None, "image4k": None, "upload": None, "videos": [], "errors": []}
        self.imageJobId = None
        self.videoJobId = None
        self.createdAt = iso_now_z()
        self.completedAt = None
        self.progress = None

    def public(self) -> dict:
        return {"jobId": self.jobId, "status": self.status, "step": self.step, "steps": self.steps, "params": self.params,
                "projectId": self.projectId, "imageJobId": self.imageJobId, "videoJobId": self.videoJobId,
                "error": self.error, "result": self.result, "createdAt": self.createdAt, "completedAt": self.completedAt}

    def _s(self, name: str) -> dict:
        return next(s for s in self.steps if s["name"] == name)

    def begin(self, name: str, detail: str = "") -> None:
        self.step = name
        s = self._s(name)
        s["status"], s["startedAt"], s["detail"] = "running", iso_now_z(), detail
        if self.progress:
            self.progress.step(name, detail or name, source="Flow")
        self.broadcast()

    def done(self, name: str, detail: str = "") -> None:
        s = self._s(name)
        s["status"], s["endedAt"], s["detail"] = "done", iso_now_z(), detail or s["detail"]
        if self.progress:
            self.progress.step(name, "done · " + (detail or name), source="Flow")
        self.broadcast()

    def fail(self, name: str, error: str) -> None:
        s = self._s(name)
        s["status"], s["endedAt"], s["error"] = "failed", iso_now_z(), error
        for other in self.steps:
            if other["status"] == "pending":
                other["status"] = "skipped"
        self.status, self.error, self.completedAt = "failed", f"{name}: {error}", iso_now_z()
        self.result["errors"].append({"step": name, "error": error})
        if self.progress:
            self.progress.finish(False, f"{name} failed: {error}")
        self.broadcast()

    def broadcast(self) -> None:
        try:
            asyncio.get_running_loop().create_task(manager.send_all({"type": "pipeline", "data": self.public()}))
        except RuntimeError:
            pass


class PipelineManager:
    def __init__(self) -> None:
        self.jobs: dict[str, PipelineJob] = {}
        self._lock = asyncio.Lock()   # one pipeline at a time: it owns the generation tab's prompt box

    def get(self, job_id: str) -> PipelineJob | None:
        return self.jobs.get(job_id)

    def all_public(self) -> list[dict]:
        return [j.public() for j in reversed(list(self.jobs.values()))]

    def submit(self, payload: dict) -> tuple[PipelineJob | None, str | None]:
        if not (payload.get("imagePrompt") or "").strip():
            return None, "imagePrompt is required."
        from app.engine.settings import validate_settings
        v = validate_settings({"mode": "video", "subMode": "frames", "modelName": payload.get("videoModel") or DEFAULTS["videoModel"],
                               "aspectRatio": payload.get("aspectRatio") or DEFAULTS["aspectRatio"],
                               "seconds": payload.get("seconds") or DEFAULTS["seconds"], "quantity": payload.get("videoCount") or DEFAULTS["videoCount"]})
        if not v.get("valid"):
            return None, "video settings: " + "; ".join(f"{k}: {m}" for k, m in (v.get("errors") or {}).items())
        job = PipelineJob(payload)
        self.jobs[job.jobId] = job
        while len(self.jobs) > 50:
            victim = next((k for k, j in self.jobs.items() if j.status in ("complete", "failed")), None)
            if victim is None:
                break
            del self.jobs[victim]
        asyncio.get_running_loop().create_task(self._run(job))
        return job, None

    async def _wait_job(self, job_id: str, timeout_s: float = 1800) -> dict:
        from app.services.integration import integration_manager
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            j = integration_manager.get(job_id)
            if j and j.status in ("complete", "failed"):
                return j.public()
            await asyncio.sleep(3)
        return {"status": "failed", "error": f"timed out after {int(timeout_s)} s"}

    async def _run(self, job: PipelineJob) -> None:
        from app.services.progress import start_progress
        from app.services.integration import integration_manager
        from app.services.scanner import current_project_id
        p = job.params
        async with self._lock:
            job.status = "running"
            job.progress = start_progress("pipeline", job.projectId, imagePrompt=p["imagePrompt"][:80])
            job.broadcast()
            try:
                # 1. project
                job.begin("project", "checking the open project")
                pid = job.projectId or current_project_id()
                if not pid:
                    raise RuntimeError("No project: pass projectId or open a project on the generation tab first.")
                job.projectId = pid
                job.progress.projectId = pid
                job.done("project", f"project {pid[:8]}…")

                # 2. image
                job.begin("image", f"generating 1 image with {p['imageModel']} ({p['aspectRatio']})")
                ij, verr = integration_manager.submit({
                    "prompt": p["imagePrompt"], "projectId": pid, "waitForSlot": True,
                    "settings": {"mode": "image", "modelName": p["imageModel"], "aspectRatio": p["aspectRatio"], "quantity": "x1"},
                })
                if verr or ij is None:
                    raise RuntimeError("image settings rejected: " + str((verr or {}).get("errors") or verr))
                job.imageJobId = ij.jobId
                job.broadcast()
                res = await self._wait_job(ij.jobId)
                if res.get("status") != "complete":
                    raise RuntimeError(res.get("error") or "image generation failed")
                clips = [c for c in (res.get("result") or {}).get("clips", []) if c.get("mediaName")]
                if not clips:
                    raise RuntimeError("the image generation finished but produced no image" +
                                       (": " + "; ".join(e.get("message", "") for e in (res.get("result") or {}).get("errors", []) if e.get("message")) or ""))
                image = clips[0]
                job.result["image"] = {"mediaName": image["mediaName"], "localFile": image.get("localFile"),
                                       "clipUrl": image.get("clipUrl"), "thumbUrl": image.get("thumbUrl"), "uid": (res.get("result") or {}).get("uid")}
                job.done("image", f"image {image['mediaName'][:8]}… ready")

                # 3. 4K download
                q = str(p.get("imageQuality") or "4k")
                job.begin("image-4k", f"downloading the image at {q} through Flow's Download menu")
                from app.engine.batch_download import download_with_quality
                dl = await download_with_quality(pid, image["mediaName"], q, allow_paid=bool(p.get("allowPaid")), log=LOG,
                                                 filename=f"pipeline_{job.jobId}_image")
                if not dl.get("ok"):
                    raise RuntimeError(dl.get("error") or f"{q} download failed")
                job.result["image4k"] = {"path": dl["path"], "filename": dl["filename"], "bytes": dl["bytes"], "chosen": dl.get("chosen"),
                                         "url": f"/api/download-file?name={dl['filename']}"}
                job.done("image-4k", f"{dl.get('chosen')} · {dl['bytes'] // 1024} KB")

                # 4. upload back
                job.begin("upload", f"uploading {dl['filename']} back into the project")
                data = Path(dl["path"]).read_bytes()
                media_name = await integration_manager._upload_and_wait(pid, dl["filename"], data)
                if not media_name:
                    from app.services.upload_tracker import upload_tracker
                    last = next(iter(upload_tracker.all_public()), {})
                    raise RuntimeError("the upload did not complete on Flow" + (f" (tracker: {last.get('status')} {last.get('error') or ''})" if last else ""))
                job.result["upload"] = {"mediaName": media_name, "filename": dl["filename"]}
                job.done("upload", f"upload {media_name[:8]}… is on Flow")

                # 5. videos from the 4K image (start frame)
                job.begin("videos", f"generating {p['videoCount']} video(s) with {p['videoModel']} · {p['seconds']} · start frame = the 4K image")
                vj, verr = integration_manager.submit({
                    "prompt": p["videoPrompt"], "projectId": pid, "waitForSlot": True,
                    "settings": {"mode": "video", "subMode": "frames", "modelName": p["videoModel"], "aspectRatio": p["aspectRatio"],
                                 "seconds": p["seconds"], "quantity": p["videoCount"]},
                    "references": [{"mediaName": media_name, "role": "start", "filename": dl["filename"]}],
                })
                if verr or vj is None:
                    raise RuntimeError("video settings rejected: " + str((verr or {}).get("errors") or verr))
                job.videoJobId = vj.jobId
                job.broadcast()
                res = await self._wait_job(vj.jobId, timeout_s=3600)
                vr = res.get("result") or {}
                if res.get("status") != "complete":
                    raise RuntimeError(res.get("error") or "video generation failed")
                videos = [c for c in vr.get("clips", []) if c.get("mediaName")]
                job.result["videos"] = videos
                job.result["videoGeneration"] = {k: vr.get(k) for k in ("uid", "expectedCount", "completedCount", "failedCount", "errors", "model", "duration")}
                for e in vr.get("errors", []) or []:
                    job.result["errors"].append({"step": "videos", "error": e.get("message") or str(e)})
                if not videos:
                    raise RuntimeError("the video generation finished but no video came back" +
                                       (": " + "; ".join(e.get("message", "") for e in vr.get("errors", []) if e.get("message")) or ""))
                job.done("videos", f"{len(videos)} video(s) on disk" + (f" · {vr.get('failedCount')} failed on Flow" if vr.get("failedCount") else ""))

                # 6. deliver
                job.begin("deliver", "packaging the result")
                job.status, job.completedAt = "complete", iso_now_z()
                job.done("deliver", f"1 image · 1 {q} file · {len(videos)} video(s)")
                job.progress.finish(True, f"complete · {len(videos)} video(s) from the {q} image")
                LOG.success(f"Pipeline {job.jobId} complete: {len(videos)} video(s) from image {image['mediaName'][:8]}.")
            except Exception as err:
                LOG.error(f"Pipeline {job.jobId} failed at step '{job.step}': {err}")
                job.fail(job.step or "project", str(err))


pipeline_manager = PipelineManager()
