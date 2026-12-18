"""TEST 05 — "Generate & get it back" (the external-app integration flow).

Exercises the ONE-CALL pipeline end to end via /api/generate-and-return and
/api/generation-job, across every workflow shape:

  * validation failures are refused up front, naming the exact bad field
    (no credits, no browser touched)
  * video / frames, NO ingredients            (Veo 3.1 - Lite [Lower Priority])
  * video / frames, WITH a reference image     (Veo 3.1 - Lite [Lower Priority])
  * video / ingredients, WITH a reference image, 8s only (the sole legal duration)
  * (optional, opt-in) image generation         (--opt image=true)

Credit policy (per project owner): video uses ONLY "Veo 3.1 - Lite [Lower
Priority]", which is FREE. The image case costs credits, so it is OFF by default
— enable it with `--opt image=true`.

For every accepted job we poll to completion and prove the finished clips came
back DOWNLOADED: each has a localFile and a fetchable clipUrl.

    python tests\run.py 05
    python tests\run.py 05 --opt image=true --opt timeout=2400
"""
from __future__ import annotations

import asyncio
import time

from harness import (
    Reporter,
    aapi,
    avatar_files,
    data_url_for,
    ensure_browser_and_project,
    fetch_media_size,
)

NAME = "Test 05 — Generate & get it back (integration flow)"
DESCRIPTION = "One-call generate-and-return: validation, video frames/ingredients (Veo Lite free), downloaded result."

VEO = "Veo 3.1 - Lite [Lower Priority]"
PROMPT = (
    "Camera remains completely static. A calm person speaks to the camera with a "
    "warm, natural expression and a soft studio background."
)

# Settings the validator MUST refuse before any browser work (each names a field).
INVALID = [
    ({"mode": "video", "subMode": "ingredients", "modelName": VEO, "seconds": "4s"},
     "seconds", "ingredients + Veo @ 4s (only 8s allowed)"),
    ({"mode": "video", "modelName": VEO, "aspectRatio": "1:1"},
     "aspectRatio", "video @ 1:1 (only 16:9 / 9:16)"),
    ({"mode": "image", "modelName": VEO},
     "modelName", "Veo model in image mode"),
]


async def wait_for_job(job_id: str, rep: Reporter, timeout_s: int) -> dict | None:
    """Poll /api/generation-job until the job is complete/failed."""
    deadline = time.monotonic() + timeout_s
    last_phase = ""
    while time.monotonic() < deadline:
        res = await aapi(f"/api/generation-job?jobId={job_id}", timeout=60)
        if not res.get("success"):
            return None
        job = res["job"]
        if job.get("phase") and job["phase"] != last_phase:
            last_phase = job["phase"]
            rep.info(f"[{job_id}] {job['status']} — {last_phase}")
        if job["status"] in ("complete", "failed"):
            return job
        await asyncio.sleep(6)
    return None


async def a_reference_image() -> dict | None:
    """A base64 reference from the local avatars folder, ready for `references`."""
    files = avatar_files()
    if not files:
        # Fallback: an image the API uploaded earlier (dataDir/uploads).
        from pathlib import Path
        from harness import api
        paths = api("/api/paths", timeout=30)
        up = Path((paths.get("paths") or {}).get("uploads", "")) if paths.get("success") else None
        if up and up.is_dir():
            files = sorted(q for q in up.iterdir() if q.suffix.lower() in (".jpeg", ".jpg", ".png"))
    if not files:
        return None
    p = files[0]
    return {"filename": p.name, "fileData": data_url_for(p), "role": "start"}


async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)
    timeout = int(options.get("timeout", 2400))

    if not ensure_browser_and_project(rep, project_url):
        return rep.summary()

    project_id = project_url.rstrip("/").split("/project/")[-1]

    # ---- 1. validation: each invalid request is refused, naming the field ----
    for settings, field, label in INVALID:
        res = await aapi("/api/generate-and-return", "POST",
                         {"projectId": project_id, "prompt": PROMPT, "settings": settings}, timeout=60)
        refused = res.get("success") is True and res.get("accepted") is False
        named = field in (res.get("errors") or {})
        rep.check(refused and named, f"Refused invalid: {label}",
                  f"errors={list((res.get('errors') or {}).keys())}")

    # a missing prompt is refused too
    res = await aapi("/api/generate-and-return", "POST",
                     {"projectId": project_id, "prompt": "  ",
                      "settings": {"mode": "video", "modelName": VEO, "seconds": "6s"}}, timeout=60)
    rep.check(res.get("accepted") is False and "prompt" in (res.get("errors") or {}),
              "Refused empty prompt", str(res.get("errors")))

    # ---- 2. build the legal, FREE workflow cases (all Veo 3.1 Lite Lower Prio) ----
    # NOTE: Flow's Frames mode REQUIRES a starting frame, so there is no valid
    # "frames with no image" video — both video shapes take a reference.
    ref = await a_reference_image()
    have_ref = ref is not None
    if not rep.check(have_ref, "Have a reference image for the video cases",
                     ref["filename"] if have_ref else "no avatars found — cannot run video cases"):
        return rep.summary()

    cases = [
        {
            # "frames" mode is the no-ingredients, image→video path (start frame).
            "label": "video / frames (no ingredients) / start frame",
            "payload": {
                "projectId": project_id, "prompt": PROMPT,
                "settings": {"mode": "video", "subMode": "frames", "modelName": VEO,
                             "aspectRatio": "9:16", "seconds": "6s", "quantity": "1x"},
                "references": [dict(ref, role="start")],
            },
        },
        {
            "label": "video / ingredients / reference @ 8s",
            "payload": {
                "projectId": project_id, "prompt": PROMPT,
                "settings": {"mode": "video", "subMode": "ingredients", "modelName": VEO,
                             "aspectRatio": "16:9", "seconds": "8s", "quantity": "1x"},
                "references": [dict(ref, role="add")],
            },
        },
    ]
    if options.get("image"):  # opt-in — costs credits
        cases.append({
            "label": "image / Nano Banana Pro",
            "payload": {
                "projectId": project_id, "prompt": "A single red apple on a plain white studio background.",
                "settings": {"mode": "image", "modelName": "Nano Banana Pro",
                             "aspectRatio": "1:1", "quantity": "1x"},
            },
        })

    # ---- 3. submit each case, then wait for the DOWNLOADED result ----
    jobs: dict[str, dict] = {}
    for case in cases:
        res = await aapi("/api/generate-and-return", "POST", case["payload"], timeout=120)
        ok = res.get("success") is True and res.get("accepted") is True and res.get("jobId")
        if not rep.check(ok, f"Accepted: {case['label']}", res.get("jobId") or str(res.get("errors") or res.get("error"))):
            continue
        jobs[res["jobId"]] = case
        # serialize submissions a touch so we never trip Flow's in-flight cap
        await asyncio.sleep(2)

    if not jobs:
        return rep.summary()

    rep.info(f"Waiting for {len(jobs)} job(s) to finish (video is slow)...")
    results = await asyncio.gather(*(wait_for_job(jid, rep, timeout) for jid in jobs))

    for (jid, case), job in zip(jobs.items(), results):
        if not rep.check(job is not None and job["status"] == "complete",
                         f"Completed: {case['label']}",
                         (job or {}).get("status") or "timeout / no result"):
            continue
        result = job.get("result") or {}
        clips = result.get("clips") or []
        rep.check(bool(clips), f"Has clips: {case['label']}", f"{len(clips)} clip(s)")
        # every clip came back downloaded (localFile) and is fetchable
        have_files = clips and all(c.get("localFile") for c in clips)
        rep.check(bool(have_files), f"Clips downloaded to disk: {case['label']}",
                  f"{sum(1 for c in clips if c.get('localFile'))}/{len(clips)} have localFile")
        names = [c["mediaName"] for c in clips if c.get("mediaName")]
        sizes = await asyncio.gather(*(asyncio.to_thread(fetch_media_size, m) for m in names))
        rep.check(bool(sizes) and all(s > 0 for s in sizes), f"Clips fetchable: {case['label']}",
                  f"{sum(1 for s in sizes if s > 0)}/{len(sizes)} returned bytes")
        # references were deduped/attached where relevant
        if case["payload"].get("references"):
            refs = job.get("references") or []
            rep.check(bool(refs) and all(r.get("mediaName") for r in refs),
                      f"Reference resolved: {case['label']}",
                      ", ".join(f"{r.get('filename')}={'dedup' if r.get('deduped') else 'uploaded'}" for r in refs))

    return rep.summary()
