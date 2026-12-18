"""TEST 12 — Referencing images with "@" in the prompt, in every mode.

The prompt may carry @[Name](mediaId) mentions. The API types each one through
Flow's own "@" menu, so Flow makes the chip and attaches the image itself:
  * video frames: 1st -> start frame, 2nd -> end frame, 3rd and later REPLACE
    the start frame; the replaced image's chip stays, marked invalid
  * video ingredients (Veo): each one an ingredient, only 3 are used
  * image mode: each one a reference image
Plain text keeps an "@" inside a word (a@b.com); a name Flow does not know is
refused with Flow's picker contents and a screenshot. Finally one generation
per mode (all free: Nano Banana 2 / Veo 3.1 Lite Lower Priority) proves the
references reach Flow's generation request.
"""
from __future__ import annotations

import asyncio
import time

from harness import (MODES, VEO_LITE, Reporter, aapi, api, ensure_browser_and_project, fetch_status,
                     project_id_of, project_images, wait_for_generations)

NAME = "Test 12 — @ references in every mode"
DESCRIPTION = "Frames start/end/replace rules, ingredients cap, image references, errors, and one generation per mode."


def tok(m: dict) -> str:
    return f"@[{m['title']}]({m['mediaId']})"


async def inject(prompt: str) -> dict:
    return await aapi("/api/inject-prompt", "POST", {"prompt": prompt, "clear": True}, timeout=300)


async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)
    if not ensure_browser_and_project(rep, project_url):
        return rep.summary()
    pid = project_id_of(project_url)
    imgs = [m for m in project_images(pid) if m.get("title")]
    # distinct titles, so the expectations are unambiguous
    seen, pick = set(), []
    for m in imgs:
        if m["title"] not in seen:
            seen.add(m["title"]); pick.append(m)
    if not rep.check(len(pick) >= 4, "The project has at least 4 differently named images", f"{len(pick)}"):
        return rep.summary()
    a, b, c, d = pick[:4]

    # --- frames: start, end, then the start is replaced (twice)
    await aapi("/api/set-settings", "POST", MODES["frames"], timeout=180)
    r = await inject(f"From {tok(a)} to {tok(b)}, then {tok(c)}, finally {tok(d)}.")
    st = r.get("promptState") or {}
    fr = st.get("frames") or {}
    rep.check(r.get("success") is True, "Frames: prompt with 4 mentions typed", r.get("error") or "")
    rep.check(fr.get("start") == d["mediaId"] and fr.get("end") == b["mediaId"],
              "Frames: start = the last mention, end = the 2nd (1st and 3rd were replaced)", f"{fr}")
    valid = [m.get("valid") for m in st.get("mentions") or []]
    rep.check(valid == [False, True, False, True], "Frames: replaced images' chips are marked invalid by Flow", f"{valid}")
    rep.check(st.get("text") == f"From {a['title']} to {b['title']}, then {c['title']}, finally {d['title']}.",
              "Frames: Flow's text reads like the prompt (no stray spaces or @)", repr(st.get("text")))

    # --- ingredients: Veo uses 3
    await aapi("/api/set-settings", "POST", MODES["ingredients"], timeout=180)
    r = await inject(f"{tok(a)} meets {tok(b)} near {tok(c)} and {tok(d)}")
    st = r.get("promptState") or {}
    ing = st.get("ingredients") or []
    rep.check([i["mediaId"] for i in ing] == [a["mediaId"], b["mediaId"], c["mediaId"], d["mediaId"]],
              "Ingredients: every mention attached in order", f"{[i['mediaId'][:8] for i in ing]}")
    rep.check([i.get("disabled") for i in ing] == [False, False, False, True] and [m.get("valid") for m in st.get("mentions") or []] == [True, True, True, False],
              "Ingredients: Flow uses the first 3 (the 4th disabled, its chip invalid)", f"{[i.get('disabled') for i in ing]}")

    # --- image mode
    await aapi("/api/set-settings", "POST", MODES["image"], timeout=180)
    r = await inject(f"A poster of {tok(a)} in the colours of {tok(b)} with {tok(c)}")
    st = r.get("promptState") or {}
    rep.check([i["mediaId"] for i in st.get("ingredients") or []] == [a["mediaId"], b["mediaId"], c["mediaId"]]
              and all(m.get("valid") for m in st.get("mentions") or []), "Image mode: every mention is a reference image", "")

    # --- by name only, plain @ in a word, unknown name
    r = await inject(f"Plain @[{a['title']}] and mail me at test@example.com please")
    st = r.get("promptState") or {}
    rep.check(r.get("success") and len(st.get("mentions") or []) == 1 and "test@example.com" in (st.get("text") or ""),
              "A mention by name only works; '@' inside a word stays text", repr(st.get("text")))
    r = await inject("This one is missing @[no_such_image_zz_0.png] ok")
    shot = (r.get("screenshot") or {}).get("url")
    code, ctype, size = fetch_status(shot) if shot else (0, "", 0)
    rep.check(r.get("success") is False and "no_such_image_zz_0.png" in (r.get("error") or ""),
              "An unknown image name is refused with a clear message", r.get("error") or "")
    rep.check(code == 200 and ctype.startswith("image/") and size > 1000, "...and the refusal carries a screenshot of Flow", f"{shot} HTTP {code} {size} bytes")
    await aapi("/api/clear-prompt", "POST", {})

    # --- one generation per mode, with mentions (free models)
    if options.get("generate", True):
        jobs = [
            ("image", f"A minimal poster that combines {tok(a)} and {tok(b)}, flat colours",
             {**MODES["image"], "aspectRatio": "9:16", "quantity": "x1"}, None),
            ("frames", f"Smooth camera move from {tok(a)} into {tok(b)}, soft light",
             {**MODES["frames"], "aspectRatio": "9:16", "seconds": "4s", "quantity": "x1"}, {1: a["mediaId"], 2: b["mediaId"]}),
            ("ingredients", f"A calm scene with {tok(a)} and {tok(c)}, gentle motion",
             {**MODES["ingredients"], "aspectRatio": "9:16", "quantity": "x1"}, None),
        ]
        for label, prompt, settings, slots in jobs:
            t0 = time.time()
            r = await aapi("/api/submit-generation-tracked", "POST", {"prompt": prompt, "settings": settings, "projectId": pid}, timeout=900)
            if not rep.check(r.get("success") is True and bool(r.get("mediaIds")), f"[{label}] generation with @ references accepted by Flow",
                             r.get("error") or f"{len(r.get('mediaIds') or [])} output(s) in {time.time() - t0:.0f}s"):
                continue
            rows = await wait_for_generations([r["generationId"]], timeout_s=900, poll_s=4)
            g = rows.get(r["generationId"]) or {}
            rep.check(g.get("status") == "complete", f"[{label}] generation complete", f"{g.get('status')} {(g.get('errors') or [{}])[0].get('message') or ''}")
            rec = next((m for m in api(f"/api/media-gallery?projectId={pid}").get("media", []) if m["mediaId"] in (r.get("mediaIds") or [])), {})
            ref_list = rec.get("referenceMediaIds") or []
            refs = {x["slot"]: x["mediaId"] for x in ref_list if x["slot"] in (1, 2)}
            used = {x["mediaId"] for x in ref_list}
            if slots:
                rep.check(all(refs.get(k) == v for k, v in slots.items()), f"[{label}] Flow's record names the start / end frames", f"{refs}")
            else:
                want = {a["mediaId"], b["mediaId"]} if label == "image" else {a["mediaId"], c["mediaId"]}
                rep.check(want <= used, f"[{label}] Flow's record names the referenced images", f"{sorted(x[:8] for x in used)}")
    return rep.summary()


if __name__ == "__main__":
    import sys
    asyncio.run(run(sys.argv[1] if len(sys.argv) > 1 else "auto", {}))
