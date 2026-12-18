"""The end-to-end test pipeline (image → 4K → upload → videos → files).

  POST /api/pipeline/run      {imagePrompt, videoPrompt?, projectId?, imageModel?, aspectRatio?,
                               imageQuality?, videoModel?, videoCount?, seconds?, allowPaid?} -> {jobId, job}
  GET  /api/pipeline/{jobId}  -> {job}   (status, step, steps[], result, error)
  GET  /api/pipeline          -> {jobs}
  GET  /api/download-file?name=  -> a file from dataDir/downloads (the 4K image, ...)
"""
from pathlib import Path

from fastapi import APIRouter, Body
from fastapi.responses import FileResponse

from app.api.helpers import fail, ok
from app.config import CFG
from app.services.pipeline import pipeline_manager

router = APIRouter()


@router.post("/api/pipeline/run")
async def pipeline_run_route(payload: dict = Body(default={})):
    job, err = pipeline_manager.submit(payload)
    if err:
        return fail(err, status=400)
    return ok(jobId=job.jobId, job=job.public())


@router.get("/api/pipeline")
async def pipeline_list_route():
    return ok(jobs=pipeline_manager.all_public())


@router.get("/api/pipeline/{job_id}")
async def pipeline_get_route(job_id: str):
    job = pipeline_manager.get(job_id)
    if not job:
        return fail("unknown pipeline job", status=404)
    return ok(job=job.public())


@router.get("/api/download-file")
async def download_file_route(name: str = ""):
    """Serve one file from dataDir/downloads by its file name (no paths)."""
    safe = Path(name or "").name
    if not safe:
        return fail("name is required", status=400)
    p = CFG.downloads_dir / safe
    if not p.is_file():
        return fail(f"Not found in downloads: {safe}", status=404)
    return FileResponse(str(p), filename=safe)
