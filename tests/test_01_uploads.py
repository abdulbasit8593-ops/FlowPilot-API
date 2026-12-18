"""TEST 1 — Upload tracking.

Uploads every avatar image and proves each one is tracked to "complete" with
its own distinct media id, so the caller can trust "the image is ready to use".

Checks:
  * every file is accepted and gets an uploadId
  * every upload reaches status=complete (none lost/failed/timeout)
  * each upload keeps its own filename (no cross-binding between files)
  * each upload gets a UNIQUE media id (no stale/duplicate matches, even
    though these filenames may already exist in the project from earlier runs)
  * each media id is really fetchable (bytes come back)
"""
from __future__ import annotations

import asyncio

from harness import (
    Reporter,
    aapi,
    avatar_files,
    data_url_for,
    ensure_browser_and_project,
    fetch_media_size,
    wait_for_uploads,
)

NAME = "Test 01 — Upload tracking"
DESCRIPTION = "Upload the avatar set and verify every image is tracked to 'ready to use'."


async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)

    gender = options.get("gender")
    files = avatar_files(gender=gender, ext=options.get("ext", ".jpeg"))
    if not rep.check(len(files) > 0, "Found avatar files", f"{len(files)} file(s)"):
        return rep.summary()

    if not ensure_browser_and_project(rep, project_url):
        return rep.summary()

    limit = options.get("limit")
    if limit:
        files = files[: int(limit)]
    rep.info(f"Uploading {len(files)} file(s): {', '.join(f.name for f in files)}")

    # --- dispatch ---
    ids: dict[str, str] = {}
    for path in files:
        res = await aapi(
            "/api/upload-media",
            "POST",
            {"filename": path.name, "fileData": data_url_for(path)},
            timeout=300,
        )
        if not res.get("success"):
            rep.check(False, f"Dispatch {path.name}", res.get("error", ""))
            continue
        ids[res["uploadId"]] = path.name
        rep.info(f"dispatched {path.name} -> {res['uploadId']}")

    if not rep.check(len(ids) == len(files), "All files dispatched", f"{len(ids)}/{len(files)}"):
        return rep.summary()

    # --- wait ---
    rep.info("Waiting for every upload to finish...")
    rows = await wait_for_uploads(list(ids), timeout_s=int(options.get("timeout", 900)))

    # --- verify ---
    rep.check(len(rows) == len(ids), "All uploads tracked", f"{len(rows)}/{len(ids)} sessions")

    completed = [u for u in rows.values() if u["status"] == "complete"]
    rep.check(
        len(completed) == len(ids),
        "Every upload reached 'complete'",
        ", ".join(f"{u['filename']}={u['status']}" for u in rows.values() if u["status"] != "complete")
        or "all complete",
    )

    mismatched = [uid for uid, name in ids.items() if rows.get(uid, {}).get("filename") != name]
    rep.check(not mismatched, "Each upload kept its own filename", f"{len(mismatched)} mismatched")

    media = [u.get("mediaName") for u in completed if u.get("mediaName")]
    rep.check(
        len(set(media)) == len(completed) and len(media) == len(completed),
        "Each upload has a unique media id",
        f"{len(set(media))} unique / {len(completed)} complete",
    )

    # --- the media really exists (bytes come back through the live session) ---
    sizes = await asyncio.gather(*(asyncio.to_thread(fetch_media_size, m) for m in media))
    fetched_ok = sum(1 for s in sizes if s > 0)
    rep.check(
        fetched_ok == len(media),
        "Every uploaded image is fetchable",
        f"{fetched_ok}/{len(media)} returned bytes",
    )

    return rep.summary()
