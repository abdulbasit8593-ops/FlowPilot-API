"""TEST 04 — Project management (list, create, rename, delete).

Exercises the whole project lifecycle against the real Flow account. Uses NO
generation credits, and cleans up after itself (the project it creates is the
project it deletes).

Checks:
  * the account's projects can be listed (each with an id, name and URL)
  * a new project can be created and Flow opens it
  * the new project can be renamed, and the new name shows up in the listing
  * delete refuses without an explicit confirm
  * delete with confirm removes the project, and the listing proves it is gone
  * the listing is stable/complete (a second list still contains everything the
    first did, minus what we deleted — guards the lazy-load sweep)
"""
from __future__ import annotations

import asyncio
import time

from harness import Reporter, aapi, api, ensure_browser_and_project

NAME = "Test 04 — Project management (list/create/rename/delete)"
DESCRIPTION = "Full project lifecycle on the real account. No credits; self-cleaning."


async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)

    # We only need the browser up; project ops navigate to the Flow home
    # themselves. (Still fine if a project is open.)
    status = api("/api/status", timeout=30)
    if not status.get("browserRunning"):
        rep.info("Launching browser...")
        if not api("/api/launch", "POST", timeout=120).get("success"):
            rep.check(False, "Launch browser")
            return rep.summary()
        time.sleep(5)

    # --- list ---
    r = await aapi("/api/projects", timeout=180)
    projects = r.get("projects", [])
    rep.check(r.get("success") is True and len(projects) > 0,
              "List account projects", f"{len(projects)} project(s)")
    if not projects:
        return rep.summary()
    shape_ok = all(p.get("projectId") and p.get("url") for p in projects)
    rep.check(shape_ok, "Every listed project has an id and URL")
    before = {p["projectId"] for p in projects}

    # --- create ---
    r = await aapi("/api/create-project", "POST", timeout=120)
    new_id = r.get("projectId")
    rep.check(r.get("success") is True and bool(new_id),
              "Create a new project", r.get("url") or r.get("error", ""))
    if not new_id:
        return rep.summary()
    rep.check(new_id not in before, "Created project is genuinely new")

    try:
        # --- rename ---
        new_name = f"FlowPilot Test {int(time.time())}"
        r = await aapi("/api/rename-project", "POST",
                       {"projectId": new_id, "name": new_name}, timeout=120)
        rep.check(r.get("success") is True, "Rename the project", r.get("error", ""))
        rep.check(r.get("verified") is True, "Rename verified on the card",
                  f"card shows {r.get('name')!r}")

        # --- rename shows up in a fresh listing ---
        r = await aapi("/api/projects", timeout=180)
        listed = {p["projectId"]: p for p in r.get("projects", [])}
        hit = listed.get(new_id)
        rep.check(hit is not None and new_name in (hit.get("name") or ""),
                  "Renamed project appears in the listing",
                  hit.get("name") if hit else "not found")
        rep.check(hit is not None and hit.get("isNamed") is True,
                  "Renamed project is reported as named (not a default date)")

        # --- listing completeness: everything from the first list still there ---
        now_ids = set(listed)
        missing = (before - now_ids)
        rep.check(not missing,
                  "Second listing still contains all originally-listed projects",
                  f"{len(missing)} missing" if missing else "complete")

        # --- delete requires confirm ---
        r = await aapi("/api/delete-project", "POST", {"projectId": new_id}, timeout=60)
        rep.check(r.get("success") is False, "Delete refused without confirm",
                  (r.get("error") or "")[:60])

    finally:
        # --- delete (cleanup) ---
        r = await aapi("/api/delete-project", "POST",
                       {"projectId": new_id, "confirm": True}, timeout=120)
        rep.check(r.get("success") is True, "Delete the project (with confirm)", r.get("error", ""))
        rep.check(r.get("verified") is True, "Delete verified (gone from the card view)")

    # --- gone from listing ---
    r = await aapi("/api/projects", timeout=180)
    still = any(p["projectId"] == new_id for p in r.get("projects", []))
    rep.check(not still, "Deleted project no longer in the listing")

    # ---- thumbnail job (background, lock-free) ----
    r = await aapi("/api/download-project-thumbnails", "POST", {}, timeout=60)
    job_id = r.get("jobId")
    rep.check(r.get("success") is True and bool(job_id), "Thumbnail job accepted", str(job_id))
    status = None
    for _ in range(90):
        s = await aapi("/api/thumbnails-status", timeout=30)
        status = (s.get("status") or {})
        if status.get("status") in ("complete", "failed"):
            break
        await asyncio.sleep(2)
    rep.check(status.get("status") == "complete", "Thumbnail job completed", f"{status.get('status')} {status.get('error') or ''}")
    rep.check(status.get("done") == status.get("total") and
              status.get("saved", 0) + status.get("skipped", 0) + status.get("failed", 0) == status.get("total"),
              "Every project accounted for", f"{status.get('saved')} saved / {status.get('skipped')} skipped / {status.get('failed')} failed of {status.get('total')}")
    from pathlib import Path as _P
    files = list(_P(status.get("directory") or ".").glob("*.*")) if status.get("directory") else []
    rep.check(len(files) >= status.get("saved", 0), "Saved thumbnails exist on disk", f"{len(files)} file(s) in {status.get('directory')}")

    return rep.summary()
