"""TEST 08 — Same-prompt burst (the "lost generation" regression).

Several generate-and-return requests fired within a second, all with the
SAME prompt and settings. Each submission gets its own media ids from Flow's
answer to Generate, so identical prompts can never be confused: every job must
reach 'complete' with its own, distinct clip. FREE: Veo 3.1 - Lite [Lower
Priority], frames mode with a start frame.

    python tests\run.py 08
    python tests\run.py 08 --opt count=3
"""
from __future__ import annotations

import asyncio
import time

from harness import Reporter, aapi, avatar_files, data_url_for, ensure_browser_and_project, fetch_media_size

NAME = "Test 08 — Same-prompt burst (concurrent identical generate-and-return)"
DESCRIPTION = "N identical jobs fired at once must ALL complete with distinct clips (free Veo Lite)."

VEO = "Veo 3.1 - Lite [Lower Priority]"
PROMPT = "A calm person slowly nods at the camera, soft light, static shot."
IMAGE_PROMPT = "an Apple in Studio Quality."


async def wait_job(job_id: str, timeout_s: int) -> dict | None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        r = await aapi(f"/api/generation-job?jobId={job_id}", timeout=60)
        if not r.get("success"):
            return None
        if r["job"]["status"] in ("complete", "failed"):
            return r["job"]
        await asyncio.sleep(6)
    return None


async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)
    n = int(options.get("count", 3))
    timeout = int(options.get("timeout", 1500))
    if not ensure_browser_and_project(rep, project_url):
        return rep.summary()
    project_id = project_url.rstrip("/").split("/project/")[-1]

    mode = str(options.get("mode", "video")).lower()
    if mode == "image":
        # Reproduces the reported failure EXACTLY: N identical image requests.
        payload = {
            "projectId": project_id, "prompt": IMAGE_PROMPT,
            "settings": {"mode": "image", "modelName": "Nano Banana 2.1",
                         "aspectRatio": "9:16", "quantity": "1x"},
        }
        rep.info("Mode: image (Nano Banana 2.1) — the exact shape that produced 'lost'.")
    else:
        files = avatar_files()
        if not files:
            # Fallback: any image the API itself uploaded earlier (dataDir/uploads).
            from pathlib import Path
            from harness import api
            paths = api("/api/paths", timeout=30)
            up = Path((paths.get("paths") or {}).get("uploads", "")) if paths.get("success") else None
            if up and up.is_dir():
                files = sorted(p for p in up.iterdir() if p.suffix.lower() in (".jpeg", ".jpg", ".png"))
        if not rep.check(bool(files), "Have a start-frame image", files[0].name if files else "none"):
            return rep.summary()
        ref = {"filename": files[0].name, "fileData": data_url_for(files[0]), "role": "start"}
        payload = {
            "projectId": project_id, "prompt": PROMPT,
            "settings": {"mode": "video", "subMode": "frames", "modelName": VEO,
                         "aspectRatio": "9:16", "seconds": "4s", "quantity": "1x"},
            "references": [ref],
        }

    # Fire all N within the same instant — identical prompt + settings.
    results = await asyncio.gather(*(aapi("/api/generate-and-return", "POST",
                                          {**payload, "clientRequestId": f"burst-{int(time.time())}-{i}"},
                                          timeout=120) for i in range(n)))
    job_ids = [r.get("jobId") for r in results if r.get("accepted")]
    rep.check(len(job_ids) == n, f"All {n} identical jobs accepted", f"{len(job_ids)}/{n}")

    # Idempotency: re-sending the FIRST job's clientRequestId must return that
    # same job — no new generation.
    first_crid = None
    j0 = await aapi(f"/api/generation-job?jobId={job_ids[0]}", timeout=60) if job_ids else {}
    if j0.get("success"):
        first_crid = j0["job"].get("clientRequestId")
    if first_crid:
        dup = await aapi("/api/generate-and-return", "POST", {**payload, "clientRequestId": first_crid}, timeout=60)
        rep.check(dup.get("jobId") == job_ids[0], "Duplicate clientRequestId returns the original job",
                  f"{dup.get('jobId')} == {job_ids[0]}")

    rep.info(f"Waiting for {len(job_ids)} job(s) …")
    jobs = await asyncio.gather(*(wait_job(j, timeout) for j in job_ids))
    statuses = [(j or {}).get("status") for j in jobs]
    # Google Flow's own filters may refuse an output (e.g. its audio filter):
    # such a job is failed WITH Flow's code and message - that is accounted
    # for. What must never happen is a job that is lost, timed out or failed
    # without Flow saying why.
    def accounted(j: dict | None) -> bool:
        if not j:
            return False
        if j.get("status") == "complete":
            return True
        fe = j.get("flowError") or {}
        return j.get("status") == "failed" and bool(fe.get("message")) and fe.get("code") is not None
    rep.check(all(accounted(j) for j in jobs),
              f"All {n} same-prompt jobs finished: completed, or failed with Flow's own error (none lost)",
              ", ".join(str(s) for s in statuses))
    for j in jobs:
        if j and j.get("status") == "failed":
            fe = j.get("flowError") or {}
            rep.info(f"  {j['jobId']} failed on Flow: {fe.get('name')} (code {fe.get('code')}): {fe.get('message')} "
                     f"{fe.get('reasons') or ''}")

    done = sum(1 for s in statuses if s == "complete")
    clips = [c["mediaName"] for j in jobs if j and j.get("result") for c in j["result"].get("clips", [])]
    rep.check(len(set(clips)) == len(clips) == done and done > 0, "Each completed job got its OWN distinct clip",
              f"{len(set(clips))} unique / {len(clips)} total / {done} completed")
    if clips:
        sizes = await asyncio.gather(*(asyncio.to_thread(fetch_media_size, m) for m in clips))
        rep.check(all(s > 0 for s in sizes), "Every clip is fetchable", f"{sum(1 for s in sizes if s > 0)}/{len(sizes)}")
    return rep.summary()
