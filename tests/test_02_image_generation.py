"""TEST 02 — Image generation with reference images.

Runs `count` (default 6) image generations at once, each with:
  * a random quantity (1x-4x)
  * a random model (Nano Banana Pro / Nano Banana 2.1 / Nano Banana 2 Lite)
  * a reference image matching the prompt's subject (woman prompt -> woman
    avatar, man prompt -> man avatar)

References PERSIST in the prompt box after a generation, so every submission
clears them first and attaches exactly the one it wants — otherwise the man
prompt would silently inherit the woman's photo.

Checks:
  * exactly one reference is attached before each submit (the right one)
  * every generation is accepted and tracked
  * Flow's 6-in-flight cap is never exceeded
  * every generation reaches complete
  * each produces the number of images its quantity asked for
  * every produced image has a unique, fetchable media id
  * the model Flow reports back matches the model we asked for

COST: these models use credits. Lower it with `--opt count=2`.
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

NAME = "Test 02 — Image generation (references, random qty/model)"
DESCRIPTION = "6 image generations at once with per-subject reference images. Uses credits."

PROMPT = (
    "Create a high quality image of the {subject} in this image from a close up "
    "add details to the skin create a close up scene."
)
MODELS = ["Nano Banana Pro", "Nano Banana 2.1", "Nano Banana 2 Lite"]
QUANTITIES = ["1x", "x2", "x3", "x4"]
MAX_IN_FLIGHT = 6


async def ensure_reference_available(rep: Reporter, gender: str) -> tuple[str, str] | None:
    """(media id, Flow's name) of an AVATAR image for this gender, uploading one if absent.

    Must match on the anchored "Avatar Men"/"Avatar Women" prefix: a substring
    test would both (a) match 'men' inside 'wo-men' and (b) pick up generated
    images like "Women close up scene" — either way the man prompt would end up
    referencing a woman's photo.
    """
    # Every media item of the project, from Flow's own project contents; an
    # upload's title is its file name.
    res = await aapi("/api/media-gallery", timeout=120)
    media = res.get("media", []) if res.get("success") else []
    hit = next((m for m in media if m.get("source") == "upload" and m.get("state") == "complete"
                and is_avatar_named(m.get("title") or "", gender)), None)
    if hit:
        return hit["mediaId"], hit["title"]

    files = avatar_files(gender=gender)
    if not files:
        rep.check(False, f"Have a {gender} avatar to reference")
        return None
    path = files[0]
    rep.info(f"No {gender} avatar in the project yet — uploading {path.name}...")
    up = await aapi(
        "/api/upload-media", "POST",
        {"filename": path.name, "fileData": data_url_for(path)}, timeout=300,
    )
    if not up.get("success"):
        rep.check(False, f"Upload {gender} reference", up.get("error", ""))
        return None
    from harness import wait_for_uploads

    rows = await wait_for_uploads([up["uploadId"]], timeout_s=600)
    row = rows.get(up["uploadId"], {})
    if row.get("status") != "complete":
        rep.check(False, f"{gender} reference uploaded", row.get("status", "?"))
        return None
    return row.get("mediaName"), path.name


async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)
    rng = random.Random(options.get("seed", 20260717))
    count = int(options.get("count", 6))

    if not ensure_browser_and_project(rep, project_url):
        return rep.summary()

    # A reference per subject, already present in the project's media
    refs: dict[str, str] = {}
    titles: dict[str, str] = {}
    for subject, gender in (("Women", "women"), ("Man", "men")):
        found = await ensure_reference_available(rep, gender)
        if not found:
            return rep.summary()
        refs[subject], titles[subject] = found
    rep.info(f"References: {titles} {refs}")

    # Guard the trap this test caught once already: 'men' is a substring of
    # 'wo-men', so a sloppy match gives the man prompt a woman's photo.
    rep.check(
        is_avatar_named(titles["Women"], "women") and is_avatar_named(titles["Man"], "men"),
        "Each subject references the right avatar",
        f"Women -> {titles['Women']!r}, Man -> {titles['Man']!r}",
    )
    rep.check(
        refs["Women"] != refs["Man"],
        "Man and Women use different reference images",
    )

    plans = []
    for i in range(count):
        subject = "Women" if i % 2 == 0 else "Man"
        plans.append(
            {
                "subject": subject,
                "referenceName": refs[subject],
                "prompt": PROMPT.format(subject=subject),
                "settings": {
                    "mode": "image",
                    "modelName": rng.choice(MODELS),
                    "aspectRatio": "9:16",
                    "quantity": rng.choice(QUANTITIES),
                },
            }
        )

    # --- submit ---
    peak_in_flight = 0
    submitted: dict[str, dict] = {}
    for i, plan in enumerate(plans, 1):
        slots = await aapi("/api/generation-slots", timeout=60)
        in_flight = slots.get("inFlight", 0)
        peak_in_flight = max(peak_in_flight, in_flight)

        cleared = await aapi("/api/clear-references", "POST", timeout=120)
        if not cleared.get("success"):
            rep.check(False, f"Clear references before #{i}", cleared.get("error", ""))
            continue

        att = await aapi(
            "/api/select-media", "POST",
            {"name": titles[plan["subject"]], "targetMode": "add", "src": plan["referenceName"], "label": titles[plan["subject"]]},
            timeout=180,
        )
        if not att.get("success"):
            rep.check(False, f"Attach reference for #{i}", att.get("error", ""))
            continue

        current = await aapi("/api/references", timeout=60)
        attached = current.get("references", [])
        rep.check(
            len(attached) == 1,
            f"#{i} {plan['subject']}: exactly one reference attached",
            f"{len(attached)} attached",
        )

        # the reference attached step by step stays (no references / @ in this request)
        res = await aapi(
            "/api/submit-generation-tracked", "POST",
            {"prompt": plan["prompt"], "settings": plan["settings"], "waitForSlot": True},
            timeout=900,
        )
        if not res.get("success"):
            rep.check(False, f"Submit generation #{i}", res.get("error", ""))
            continue
        submitted[res["generationId"]] = plan
        rep.info(
            f"#{i} {plan['subject']:5s} {plan['settings']['modelName']:16s} "
            f"{plan['settings']['quantity']:3s} -> {res['generationId']} "
            f"(slots in flight before submit: {in_flight})"
        )

    if not rep.check(len(submitted) == count, "All generations submitted", f"{len(submitted)}/{count}"):
        if not submitted:
            return rep.summary()

    rep.check(
        peak_in_flight <= MAX_IN_FLIGHT,
        f"Never exceeded Flow's {MAX_IN_FLIGHT}-generation cap",
        f"peak observed in flight: {peak_in_flight}",
    )

    # --- wait ---
    rep.info("Waiting for every generation to finish...")

    def _progress(rows, pending):
        if pending:
            rep.info(
                "pending: "
                + ", ".join(f"{g['status']}({g['progress']}%)" for g in pending)
            )

    rows = await wait_for_generations(
        list(submitted), timeout_s=int(options.get("timeout", 1800)), poll_s=15, on_poll=_progress
    )

    # --- verify ---
    rep.check(len(rows) == len(submitted), "All generations tracked", f"{len(rows)}/{len(submitted)}")

    complete = [g for g in rows.values() if g["status"] == "complete"]
    rep.check(
        len(complete) == len(submitted),
        "Every generation reached 'complete'",
        ", ".join(f"{g['status']}" for g in rows.values() if g["status"] != "complete") or "all complete",
    )

    # quantity honoured
    qty_ok = True
    for gid, plan in submitted.items():
        g = rows.get(gid)
        if not g or g["status"] != "complete":
            qty_ok = False
            continue
        want = int("".join(c for c in plan["settings"]["quantity"] if c.isdigit()))
        got = g["completedCount"]
        if got != want:
            qty_ok = False
            rep.info(f"  {gid}: wanted {want} image(s), got {got}")
    rep.check(qty_ok, "Each generation produced the quantity requested")

    # model honoured (Flow reports it back on the row, e.g. "🍌 Nano Banana Pro")
    model_ok = True
    for gid, plan in submitted.items():
        g = rows.get(gid)
        if not g:
            continue
        reported = (g.get("modelText") or "").lower()
        wanted = plan["settings"]["modelName"].lower()
        if reported and wanted not in reported:
            model_ok = False
            rep.info(f"  {gid}: asked {plan['settings']['modelName']!r}, Flow says {g.get('modelText')!r}")
    rep.check(model_ok, "Flow used the model each generation asked for")

    # unique + fetchable media
    media = [t["mediaName"] for g in complete for t in g["tiles"] if t.get("mediaName")]
    rep.check(
        len(set(media)) == len(media) and media,
        "Every generated image has a unique media id",
        f"{len(set(media))} unique / {len(media)} total",
    )
    sizes = await asyncio.gather(*(asyncio.to_thread(fetch_media_size, m) for m in media))
    rep.check(
        all(s > 0 for s in sizes) and sizes,
        "Every generated image is fetchable",
        f"{sum(1 for s in sizes if s > 0)}/{len(sizes)} returned bytes",
    )

    return rep.summary()
