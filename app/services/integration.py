"""External-integration layer: one call to generate and get the result back.

`POST /api/generate-and-return` accepts a prompt + settings + optional reference
images and runs the whole pipeline in the background:

    validate settings -> open the project -> upload new references -> set
    settings -> prompt (its @ mentions attach images) -> attach the references
    -> Generate (Flow's answer gives the output ids) -> track those ids to the
    end -> download the finished outputs -> deliver (poll GET
    /api/generation-job and/or a webhook callback).

A refusal or failure carries Flow's own message; `flowError` / `result.errors`
carry its code, name, category and the filter reasons Flow named.

Reference dedup: each image is content-hashed (sha256); if that hash is already
in the project's gallery-hash index (populated by archiving / gallery-sync and
by our own uploads), the existing media is reused instead of re-uploading.

Lock discipline: browser steps take the engine lock in short sections and
RELEASE it while waiting on the upload/generation trackers (which need the lock
themselves) — otherwise the job would deadlock its own trackers.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import random
import time
import urllib.request

from app.config import CFG
from app.engine.location import classify_location
from app.engine.settings import validate_settings
from app.logger import LOG, SILENT, iso_now_z
from app.services.locks import engine_lock
from app.services.registry import registry
from app.ws import manager

GEN_WAIT_TIMEOUT_S = 1200      # video can be slow
UPLOAD_WAIT_TIMEOUT_S = 420
GEN_TERMINAL = {"complete", "partial", "failed", "lost", "timeout"}
UPLOAD_TERMINAL = {"complete", "failed", "lost", "timeout"}


class IntegrationJob:
    def __init__(self, payload: dict) -> None:
        now = int(time.time() * 1000)
        self.jobId = f"job_{now}_{random.randint(0, 999)}"
        self.projectId = payload.get("projectId")
        self.prompt = payload.get("prompt")
        self.mode = (payload.get("settings") or {}).get("mode", "image")
        self.settings = payload.get("settings") or {}
        self.references = payload.get("references") or []
        self.callbackUrl = payload.get("callbackUrl")
        self.clientRequestId = None
        self.waitForSlot = payload.get("waitForSlot", True)
        self.status = "queued"      # queued|preparing|generating|downloading|complete|failed
        self.phase = ""
        self.error = None
        self.flowError = None
        self.screenshot = None       # the page when the job failed
        self.result = None
        self.generationId = None
        self.mediaIds: list[str] = []
        self.references_resolved = []
        self.createdAt = iso_now_z()
        self.completedAt = None

    def public(self) -> dict:
        return {
            "jobId": self.jobId,
            "clientRequestId": self.clientRequestId,
            "status": self.status,
            "phase": self.phase,
            "projectId": self.projectId,
            "mode": self.mode,
            "generationId": self.generationId,
            "mediaIds": self.mediaIds,
            "references": self.references_resolved,
            "error": self.error,
            "flowError": self.flowError,
            "screenshot": self.screenshot,
            "result": self.result,
            "createdAt": self.createdAt,
            "completedAt": self.completedAt,
        }

    def set(self, status: str, phase: str = "") -> None:
        self.status = status
        if phase:
            self.phase = phase
        self._broadcast()

    def _broadcast(self) -> None:
        try:
            asyncio.get_running_loop().create_task(
                manager.send_all({"type": "job", "data": self.public()})
            )
        except RuntimeError:
            pass


class IntegrationManager:
    def __init__(self) -> None:
        self.jobs: dict[str, IntegrationJob] = {}
        # The prepare->submit part of a job runs under the shared submit_lock
        # (app/services/submit.py); waiting and downloading overlap freely.

    def get(self, job_id: str) -> IntegrationJob | None:
        return self.jobs.get(job_id)

    def submit(self, payload: dict) -> tuple[IntegrationJob | None, dict | None]:
        """Validate + create the job. Returns (job, validation_error)."""
        v = validate_settings(payload.get("settings") or {})
        if not v["valid"]:
            return None, v
        if not payload.get("prompt") or not str(payload["prompt"]).strip():
            return None, {"valid": False, "errors": {"prompt": "prompt is required."}}
        # Idempotency: a client that retries with the same clientRequestId gets
        # its ORIGINAL job back instead of a duplicate generation.
        crid = (payload.get("clientRequestId") or "").strip()
        if crid:
            for j in self.jobs.values():
                if j.clientRequestId == crid:
                    return j, None
        job = IntegrationJob(payload)
        job.clientRequestId = crid or None
        self.jobs[job.jobId] = job
        # Cap memory: drop the oldest FINISHED jobs beyond the retention window.
        while len(self.jobs) > 200:
            victim = next(
                (jid for jid, j in self.jobs.items() if j.status in ("complete", "failed")),
                None,
            )
            if victim is None:
                break
            del self.jobs[victim]
        asyncio.get_running_loop().create_task(self._run(job))
        return job, None

    # ---------- the pipeline ----------

    async def _run(self, job: IntegrationJob) -> None:
        from app.engine.human import capture_failure, collect_failure_shots
        from app.engine.state import STATE
        from app.services.submit import SubmitError, submit_generation
        shots = collect_failure_shots()
        try:
            async def resolve_refs(project_id: str) -> None:
                # Uploads first: every reference needs a Flow media id.
                job.projectId = project_id
                if job.references:
                    job.set("preparing", f"Preparing {len(job.references)} reference(s)")
                    await self._resolve_all_references(job, project_id)

            def wanted():
                # The final references, by role; submit_generation clears what
                # an earlier generation left and attaches exactly these.
                return [{"mediaId": r.get("mediaName"), "role": (ref.get("role") or "ingredient")}
                        for ref, r in zip(job.references, job.references_resolved) if r.get("mediaName")]

            def phase(text: str) -> None:
                job.set("generating" if text.startswith("Submitting") else "preparing", text)

            job.set("preparing", "Opening project")
            try:
                session, _res = await submit_generation(
                    job.prompt, job.settings, project_id=job.projectId, log=LOG,
                    wait_for_slot=bool(job.waitForSlot), before_settings=resolve_refs,
                    references=wanted, keep_references=False, on_phase=phase)
            except SubmitError as e:
                job.flowError = e.flow_error
                raise RuntimeError(str(e))
            job.generationId = session.generationId
            job.projectId = session.projectId
            job.mediaIds = list(session.mediaIds)
            project_id = session.projectId
            job.set("generating", "Generating on Google Flow")

            gen = await self._wait_generation(session.generationId)
            if gen is None:
                raise RuntimeError("Generation tracking timed out.")
            if gen["status"] in ("lost", "timeout"):
                raise RuntimeError(f"Generation tracking ended as '{gen['status']}'"
                                   + (f": {gen.get('error')}" if gen.get("error") else "."))
            if gen["status"] == "failed":
                errs = gen.get("errors") or []
                job.flowError = errs[0] if errs else None
                job.result = self._result_summary(gen, [])
                raise RuntimeError("Google Flow reported the generation as failed: "
                                   + (errs[0].get("message") if errs else (gen.get("error") or "no message")))

            job.set("downloading", "Downloading result")
            result = await self._download_result(project_id, gen)
            job.result = result
            job.set("complete", "Complete")
            job.completedAt = iso_now_z()
            LOG.success(f"Integration job {job.jobId} complete: {len(result['clips'])} clip(s).")
            await self._deliver(job)
        except Exception as err:
            job.error = str(err)
            if shots:
                job.screenshot = shots[-1]
            elif job.generationId:
                from app.services.generation_tracker import generation_tracker
                g = generation_tracker.get(job.generationId)
                job.screenshot = g.screenshot if g else None
            if job.screenshot is None and STATE.active_page is not None:
                job.screenshot = await capture_failure(STATE.active_page, f"job_{job.jobId}", LOG)
            job.set("failed", "Failed")
            job.completedAt = iso_now_z()
            LOG.error(f"Integration job {job.jobId} failed: {err}")
            await self._deliver(job)

    async def _resolve_all_references(self, job: IntegrationJob, project_id: str) -> None:
        """Turn every requested reference into a Flow media id, uploading the
        ones we do not already have. Runs BEFORE the settings are applied so the
        upload menu is reachable (frames mode hides it)."""
        job.references_resolved = []
        for ref in job.references:
            resolved = await self._resolve_reference(project_id, ref)
            job.references_resolved.append(resolved)
            if not resolved.get("mediaName"):
                raise RuntimeError(
                    f"Could not resolve reference {ref.get('filename')}: {resolved.get('error')}"
                )

    async def _resolve_reference(self, project_id: str, ref: dict, force_upload: bool = False) -> dict:
        """Return {mediaName, deduped, uploaded, filename} for one reference,
        uploading it only if its content hash isn't already in the gallery."""
        # A caller may pass an existing media id directly.
        if ref.get("mediaName") and not force_upload:
            return {"mediaName": ref["mediaName"], "deduped": True, "uploaded": False,
                    "filename": ref.get("filename")}

        data = self._ref_bytes(ref)
        if data is None:
            return {"error": "reference needs fileData (base64) or mediaName"}
        sha = hashlib.sha256(data).hexdigest()

        existing = None if force_upload else registry.find_by_hash(project_id, sha)
        if existing and not await self._exists_on_flow(project_id, existing):
            # The index points at media Flow no longer has (deleted, or an id
            # from before Flow's rewrite): forget it and upload again.
            registry.forget_image_hash(project_id, existing)
            existing = None
        if existing:
            return {"mediaName": existing, "deduped": True, "uploaded": False,
                    "filename": ref.get("filename"), "sha256": sha}

        # New image → save + upload + wait for its media id.
        filename = ref.get("filename") or f"ref_{sha[:12]}.png"
        media_name = await self._upload_and_wait(project_id, filename, data)
        if not media_name:
            return {"error": "upload did not complete", "filename": filename}
        registry.mark_image_hash(project_id, media_name, sha)
        return {"mediaName": media_name, "deduped": False, "uploaded": True,
                "filename": filename, "sha256": sha}

    @staticmethod
    async def _exists_on_flow(project_id: str, media_id: str) -> bool:
        from app.services.flow_rpc import STORE as RPC
        if RPC.record(project_id, media_id):
            return True
        from app.services.project_sync import project_contents
        c = await project_contents(project_id)
        return bool(c.get("ok")) and any(m["mediaId"] == media_id.lower() for m in c["media"])

    @staticmethod
    def _ref_bytes(ref: dict) -> bytes | None:
        fd = ref.get("fileData")
        if fd:
            b64 = fd.split(",", 1)[1] if "," in fd else fd
            try:
                return base64.b64decode(b64)
            except Exception:
                return None
        fp = ref.get("filePath")
        if fp:
            try:
                from pathlib import Path
                return Path(fp).read_bytes()
            except Exception:
                return None
        return None

    async def _upload_and_wait(self, project_id: str, filename: str, data: bytes) -> str | None:
        from app.engine.browser import refresh_active_page
        from app.engine.media import upload_media
        from app.engine.media_tracker import scan_media_tiles
        from pathlib import Path
        from app.services.upload_tracker import upload_tracker

        CFG.uploads_dir.mkdir(parents=True, exist_ok=True)
        path = CFG.uploads_dir / Path(filename).name
        path.write_bytes(data)

        from app.services.flow_rpc import NET
        async with engine_lock:
            await refresh_active_page(LOG)
            scan = await scan_media_tiles(SILENT)
            preexisting = [i["tileId"] for i in scan.get("items", []) if i.get("tileId")] \
                if scan.get("ok") else []
            seq0 = NET.seq
            r = await upload_media(str(path), LOG)
        if not r.get("ok"):
            return None
        session = upload_tracker.create_session(Path(filename).name, path, preexisting, net_seq=seq0,
                                                project_id=project_id)

        deadline = time.monotonic() + UPLOAD_WAIT_TIMEOUT_S
        while time.monotonic() < deadline:
            s = upload_tracker.get(session.uploadId)
            if s and s.status == "complete":
                return s.mediaName
            if s and s.status in ("failed", "lost", "timeout"):
                return None
            await asyncio.sleep(2)
        return None

    async def _wait_generation(self, generation_id: str) -> dict | None:
        from app.services.generation_tracker import generation_tracker

        deadline = time.monotonic() + GEN_WAIT_TIMEOUT_S
        while time.monotonic() < deadline:
            s = generation_tracker.get(generation_id)
            if s and s.status in GEN_TERMINAL:
                return generation_tracker.public(s)
            await asyncio.sleep(3)
        return None

    async def _download_result(self, project_id: str, gen: dict) -> dict:
        from app.engine.media_tracker import archive_media, archive_thumb

        # Each output is fetched by its signed URL (Flow's GetMedia hands out a
        # fresh one); the browser rungs are only the fallback.
        clips = []
        for t in gen.get("tiles", []):
            mn = t.get("mediaName")
            if not mn or t.get("state") != "complete":
                continue
            await archive_thumb(project_id, mn, allow_browser=False)      # a thumbnail is never worth a grid scroll
            res = await archive_media(project_id, mn, SILENT, is_video=t.get("isVideo"))
            clips.append({
                "mediaName": mn,
                "mediaId": mn,
                "isVideo": t.get("isVideo"),
                "localFile": res.get("path") if res.get("ok") else None,
                "downloadError": None if res.get("ok") else res.get("error"),
                "clipUrl": f"/api/clip?name={mn}&projectId={project_id}",
                "thumbUrl": f"/api/media-image?name={mn}&thumbnail=true&projectId={project_id}",
            })
        # rebuild the manifest so the archive stays consistent
        try:
            from app.services.project_archive import archive_manager
            await asyncio.to_thread(archive_manager.rebuild_manifest, project_id)
        except Exception:
            pass
        return self._result_summary(gen, clips)

    @staticmethod
    def _result_summary(gen: dict, clips: list[dict]) -> dict:
        return {
            "generationId": gen.get("generationId"),
            "prompt": gen.get("prompt"),
            "model": gen.get("modelText") or gen.get("modelKey"),
            "modelKey": gen.get("modelKey"),
            "aspectRatio": gen.get("aspectRatio"),
            "duration": gen.get("duration"),
            "status": gen.get("status"),
            "mediaIds": gen.get("mediaIds", []),
            # Batch accounting: did every requested output finish?
            "expectedCount": gen.get("expectedCount"),
            "completedCount": gen.get("completedCount"),
            "failedCount": gen.get("failedCount"),
            "missingCount": gen.get("missingCount"),
            # Flow's own error for every output that failed (code, name, message, reasons).
            "errors": gen.get("errors", []),
            "clipCount": len(clips),
            "clips": clips,
        }

    async def _deliver(self, job: IntegrationJob) -> None:
        if not job.callbackUrl:
            return
        payload = json.dumps(job.public()).encode()

        def _post():
            try:
                req = urllib.request.Request(
                    job.callbackUrl, data=payload,
                    headers={"Content-Type": "application/json"}, method="POST",
                )
                urllib.request.urlopen(req, timeout=30).read()
                return True
            except Exception as err:
                LOG.warn(f"Webhook callback to {job.callbackUrl} failed: {err}")
                return False

        ok = await asyncio.to_thread(_post)
        if ok:
            LOG.info(f"Delivered job {job.jobId} result to {job.callbackUrl}.")


integration_manager = IntegrationManager()
