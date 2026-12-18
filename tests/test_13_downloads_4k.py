"""TEST 13 — Several 4K downloads at once, each followed to the end.

Generates fresh images (Nano Banana 2.1, free) so Flow really has to upscale
them, then downloads 6 of them at 4K in ONE batch (POST /api/download-jobs,
6 at a time) and follows every item: queued -> requesting -> upscaling ->
saving -> done. Proves that:
  * the upscales overlap on Flow (several "upscaling" at the same moment),
  * every image ends "done" with its own file, a 4K-sized picture,
  * no duplicate copies land in the downloads folder (Flow also hands every
    upscale to the browser as a download - those copies are dropped),
  * the per-item status reached the WebSocket (type "download").
"""
from __future__ import annotations

import asyncio
import struct
import time
from pathlib import Path

from harness import (Reporter, aapi, api, ensure_browser_and_project, project_id_of, project_images,
                     wait_for_generations, ws_collect)

NAME = "Test 13 — Parallel 4K downloads with per-item status"
DESCRIPTION = "Generate fresh images, download 6 at 4K in parallel, follow each one to its file."


def jpeg_size(data: bytes) -> tuple[int, int] | None:
    """(width, height) from a JPEG's SOF marker."""
    i = 2
    while i < len(data) - 9:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return w, h
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return None


async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)
    if not ensure_browser_and_project(rep, project_url):
        return rep.summary()
    pid = project_id_of(project_url)
    n = int(options.get("count", 6))

    # fresh images: Flow has to really upscale them
    fresh: list[str] = []
    for round_ in range(2):
        r = await aapi("/api/submit-generation-tracked", "POST", {
            "prompt": f"Minimal flat illustration of a lighthouse at dawn, variation set {int(time.time())}-{round_}",
            "settings": {"mode": "image", "modelName": "Nano Banana 2.1", "aspectRatio": "9:16", "quantity": "x4"},
            "projectId": pid}, timeout=900)
        if not rep.check(r.get("success") is True, f"Generated 4 fresh images (round {round_ + 1})", r.get("error") or ""):
            return rep.summary()
        rows = await wait_for_generations([r["generationId"]], timeout_s=600, poll_s=3)
        g = rows.get(r["generationId"]) or {}
        fresh += [t["mediaId"] for t in g.get("tiles") or [] if t.get("state") == "complete" and t.get("mediaId")]
    if not rep.check(len(fresh) >= n, f"At least {n} fresh images to upscale", f"{len(fresh)}"):
        return rep.summary()
    pick = fresh[:n]

    downloads = Path(api("/api/paths").get("paths", {}).get("downloads", ""))
    before = set(p.name for p in downloads.iterdir()) if downloads.is_dir() else set()

    stop = asyncio.Event()
    ws_task = asyncio.create_task(ws_collect(("download",), stop))
    await asyncio.sleep(0.5)
    t0 = time.time()
    r = await aapi("/api/download-jobs", "POST", {"projectId": pid, "mediaIds": pick, "quality": "4k", "concurrency": 6}, timeout=60)
    if not rep.check(r.get("success") is True and len(r.get("items") or []) == n, f"Batch of {n} 4K downloads started", r.get("error") or r.get("batchId")):
        stop.set(); await ws_task
        return rep.summary()
    bid = r["batchId"]
    max_upscaling, seen = 0, {}
    batch = r
    while time.time() - t0 < 900:
        batch = api(f"/api/download-jobs?batchId={bid}")
        up = sum(1 for i in batch.get("items", []) if i["status"] == "upscaling")
        max_upscaling = max(max_upscaling, up)
        for i in batch.get("items", []):
            seen.setdefault(i["mediaId"], []).append(i["status"])
        if batch.get("status") == "done":
            break
        await asyncio.sleep(0.5)
    took = time.time() - t0
    stop.set()
    frames = (await ws_task).get("download", [])

    items = batch.get("items", [])
    done = [i for i in items if i["status"] == "done"]
    rep.check(len(done) == n, f"Every image downloaded ({len(done)}/{n}) in {took:.0f}s",
              "; ".join(f"{i['mediaId'][:8]}: {i['status']} {i.get('error') or ''}" for i in items if i["status"] != "done"))
    rep.check(max_upscaling >= 2, "Upscales overlapped on Flow (several 'upscaling' at once)", f"max {max_upscaling} at the same time")
    paths = [Path(i["path"]) for i in done if i.get("path")]
    rep.check(len(set(paths)) == len(done) and all(p.is_file() for p in paths), "Each image has its own file on disk", f"{len(set(paths))} files")
    sizes = [jpeg_size(p.read_bytes()) for p in paths if p.is_file()]
    big = [s for s in sizes if s and max(s) >= 3000]
    rep.check(len(big) == len(sizes) and sizes, "Every file is a 4K picture (long side >= 3000 px)", f"{sizes}")
    rep.check(all("upscaling" in st or "requesting" in st for st in seen.values()), "Each item's status was followed through its steps",
              "; ".join(f"{k[:6]}: {'>'.join(dict.fromkeys(v))}" for k, v in list(seen.items())[:3]))
    await asyncio.sleep(3)          # Flow's own browser copies arrive after the answers
    after = set(p.name for p in downloads.iterdir()) if downloads.is_dir() else set()
    new = after - before
    rep.check(len(new) == len(done), "No duplicate copies in the downloads folder", f"{len(new)} new file(s): {sorted(new)[:3]}")
    rep.check(len(frames) > 0 and frames[-1].get("status") == "done", "Per-item status reached the WebSocket", f"{len(frames)} 'download' frame(s)")
    return rep.summary()


if __name__ == "__main__":
    import sys
    asyncio.run(run(sys.argv[1] if len(sys.argv) > 1 else "auto", {}))
