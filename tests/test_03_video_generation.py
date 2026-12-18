"""TEST 03 — Video generation across every parameter rule.

Credit policy (per project owner):
  * "Veo 3.1 - Lite [Lower Priority]" costs NOTHING -> used for everything it can
  * "Omni Flash" costs credits -> exercised ONCE, at 4s, purely to prove the
    10s-capable rule path is reachable

Cases (each a real generation):
  1. frames      + Veo 3.1  @ 4s/6s/8s (random)  9:16 or 16:9, random quantity
  2. ingredients + Veo 3.1  @ 8s (the ONLY duration this combo allows)
  3. frames      + Omni Flash @ 4s (the single paid run)

Checks:
  * illegal durations are REJECTED by the API before touching the browser
    (e.g. ingredients + Veo @ 4s, frames + Veo @ 10s)
  * every legal case is accepted, submitted and tracked to complete
  * Flow's 6-in-flight cap is never exceeded
  * Flow reports back the model/aspect/duration that was asked for
  * every produced video has a unique, fetchable media id
"""
from __future__ import annotations

import asyncio
import random

from harness import (
    Reporter,
    aapi,
    avatar_files,
    data_url_for,
    ensure_browser_and_project,
    fetch_media_size,
    is_avatar_named,
    wait_for_generations,
)

NAME = "Test 03 — Video generation (all parameter rules)"
DESCRIPTION = "Frames + ingredients, Veo 3.1 (free) everywhere, one 4s Omni Flash run."

PROMPT = (
    'Camera remains static. Strong American English accent. Calm expressions. '
    'He Says: "It is a sign that parasites have burrowed into your intestinal '
    'walls and built a protective shield called biofilm."'
)
VEO = "Veo 3.1 - Lite [Lower Priority]"
OMNI = "Omni Flash"
MAX_IN_FLIGHT = 6

# Combos the API must REFUSE (rules encoded in app/engine/settings.py)
ILLEGAL = [
    ({"mode": "video", "subMode": "ingredients", "modelName": VEO, "seconds": "4s"},
     "ingredients + Veo 3.1 @ 4s"),
    ({"mode": "video", "subMode": "frames", "modelName": VEO, "seconds": "10s"},
     "frames + Veo 3.1 @ 10s"),
    ({"mode": "video", "aspectRatio": "1:1"},
     "video @ 1:1 aspect"),
]


async def ensure_avatar_in_project(rep: Reporter, gender: str) -> str | None:
    # Anchored match — 'men' is a substring of 'wo-men', and generated images
    # ("Women close up scene") would otherwise be picked up as avatars.
    # Every media item of the project, from Flow's own project contents; an
    # upload's title is its file name.
    res = await aapi("/api/media-gallery", timeout=120)
    media = res.get("media", []) if res.get("success") else []
    hit = next((m for m in media if m.get("source") == "upload" and m.get("state") == "complete"
                and is_avatar_named(m.get("title") or "", gender)), None)
    if hit:
        return hit["mediaId"]
    files = avatar_files(gender=gender)
    if not files:
        return None
    path = files[0]
    rep.info(f"Uploading {path.name} to use as a frame/ingredient...")
    up = await aapi("/api/upload-media", "POST",
                    {"filename": path.name, "fileData": data_url_for(path)}, timeout=300)
    if not up.get("success"):
        return None
    from harness import wait_for_uploads

    rows = await wait_for_uploads([up["uploadId"]], timeout_s=600)
    row = rows.get(up["uploadId"], {})
    return (row.get("mediaName") or path.name) if row.get("status") == "complete" else None


async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)
    rng = random.Random(options.get("seed", 20260717))

    if not ensure_browser_and_project(rep, project_url):
        return rep.summary()

    # ---- 1. illegal combos must be refused (no credits, no browser work) ----
    for settings, label in ILLEGAL:
        res = await aapi("/api/set-settings", "POST", settings, timeout=120)
        rep.check(
            res.get("success") is False,
            f"Rejected illegal combo: {label}",
            (res.get("error") or "")[:90] if res.get("success") is False else "WAS ACCEPTED",
        )

    avatar = await ensure_avatar_in_project(rep, options.get("gender", "men"))
    if not rep.check(bool(avatar), "Have an avatar for frames/ingredients", avatar or "none"):
        return rep.summary()

    include_omni = options.get("omni", True)
    cases = [
        {
            "label": "frames + Veo 3.1 (free)",
            "attach": "start",
            "settings": {
                "mode": "video", "subMode": "frames", "modelName": VEO,
                "aspectRatio": rng.choice(["9:16", "16:9"]),
                "seconds": rng.choice(["4s", "6s", "8s"]),
                "quantity": rng.choice(["1x", "x2"]),
            },
        },
        {
            "label": "ingredients + Veo 3.1 @ 8s only (free)",
            "attach": "add",
            "settings": {
                "mode": "video", "subMode": "ingredients", "modelName": VEO,
                "aspectRatio": rng.choice(["9:16", "16:9"]),
                "seconds": "8s",
                "quantity": "1x",
            },
        },
    ]
    if include_omni:
        cases.append(
            {
                "label": "frames + Omni Flash @ 4s (single paid run)",
                "attach": "start",
                "settings": {
                    "mode": "video", "subMode": "frames", "modelName": OMNI,
                    "aspectRatio": "9:16", "seconds": "4s", "quantity": "1x",
                },
            }
        )

    # ---- 2. submit each legal case ----
    peak_in_flight = 0
    submitted: dict[str, dict] = {}
    for i, case in enumerate(cases, 1):
        slots = await aapi("/api/generation-slots", timeout=60)
        peak_in_flight = max(peak_in_flight, slots.get("inFlight", 0))

        # clean slate: references persist between generations
        await aapi("/api/clear-references", "POST", timeout=120)

        # settings first — sub-mode decides which attach control exists
        res = await aapi("/api/set-settings", "POST", case["settings"], timeout=180)
        if not rep.check(res.get("success") is True, f"Apply settings: {case['label']}",
                         (res.get("error") or "")[:120]):
            continue

        att = await aapi("/api/select-media", "POST",
                         {"name": avatar, "targetMode": case["attach"], "src": ""}, timeout=180)
        rep.check(att.get("success") is True, f"Attach image ({case['attach']}): {case['label']}",
                  (att.get("error") or "")[:120])

        res = await aapi(
            "/api/submit-generation-tracked", "POST",
            {"prompt": PROMPT, "settings": case["settings"], "waitForSlot": True},
            timeout=900,
        )
        if not rep.check(res.get("success") is True, f"Submit: {case['label']}",
                         (res.get("error") or "")[:120]):
            continue
        submitted[res["generationId"]] = case
        rep.info(f"#{i} {case['label']} -> {res['generationId']}")

    if not submitted:
        return rep.summary()

    rep.check(
        peak_in_flight <= MAX_IN_FLIGHT,
        f"Never exceeded Flow's {MAX_IN_FLIGHT}-generation cap",
        f"peak in flight: {peak_in_flight}",
    )

    # ---- 3. wait & verify ----
    rep.info("Waiting for videos (this is slow)...")

    def _progress(rows, pending):
        if pending:
            rep.info("pending: " + ", ".join(f"{g['status']}({g['progress']}%)" for g in pending))

    rows = await wait_for_generations(
        list(submitted), timeout_s=int(options.get("timeout", 2400)), poll_s=20, on_poll=_progress
    )

    complete = [g for g in rows.values() if g["status"] == "complete"]
    rep.check(
        len(complete) == len(submitted),
        "Every video generation reached 'complete'",
        ", ".join(f"{submitted[k]['label']}={v['status']}"
                  for k, v in rows.items() if v["status"] != "complete") or "all complete",
    )

    # Flow echoes the parameters back on the row
    for gid, case in submitted.items():
        g = rows.get(gid)
        if not g or g["status"] != "complete":
            continue
        want = case["settings"]
        if g.get("aspectRatio"):
            rep.check(g["aspectRatio"] == want["aspectRatio"],
                      f"Aspect honoured ({case['label']})",
                      f"asked {want['aspectRatio']}, Flow says {g['aspectRatio']}")
        if g.get("duration"):
            rep.check(g["duration"] == want["seconds"],
                      f"Duration honoured ({case['label']})",
                      f"asked {want['seconds']}, Flow says {g['duration']}")

    media = [t["mediaName"] for g in complete for t in g["tiles"] if t.get("mediaName")]
    rep.check(len(set(media)) == len(media) and bool(media),
              "Every generated video has a unique media id",
              f"{len(set(media))} unique / {len(media)} total")
    sizes = await asyncio.gather(*(asyncio.to_thread(fetch_media_size, m) for m in media))
    rep.check(all(s > 0 for s in sizes) and bool(sizes),
              "Every generated video is fetchable",
              f"{sum(1 for s in sizes if s > 0)}/{len(sizes)} returned bytes")

    return rep.summary()
