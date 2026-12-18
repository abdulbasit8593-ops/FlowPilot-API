"""TEST 11 — Uploads and image selection in every prompt-box mode.

Uploading must work whatever Flow's prompt box is set to, without changing
the settings or the attached references:
  * image mode and video ingredients mode open Flow's "+" menu,
  * video frames mode with an empty slot opens that slot's picker (and picks
    nothing),
  * video frames mode with BOTH slots filled opens the prompt's "@" menu and
    puts the prompt text back exactly as it was,
  * a brand-new, empty project (its picker has no images at all).
Then the uploaded images are selected as references in each mode
(POST /api/apply-references): start / end frames, ingredients, image references.
"""
from __future__ import annotations

import asyncio
import time

from harness import (MODES, Reporter, aapi, api, ensure_browser_and_project, project_id_of, upload_png)

NAME = "Test 11 — Uploads and image selection in every mode"
DESCRIPTION = "Upload in image / ingredients / frames (empty and full slots) and an empty project; attach the uploads in every mode."


async def _mode(rep: Reporter, key: str) -> bool:
    r = await aapi("/api/set-settings", "POST", MODES[key], timeout=180)
    return rep.check(r.get("success") is True, f"Flow set to {key} mode", r.get("error") or "")


def _settings_now() -> dict:
    st = api("/api/scan-flow-settings", "POST", timeout=120).get("flowState") or {}
    return {k: st.get(k) for k in ("mode", "subMode", "activeModel")}


async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)
    if not ensure_browser_and_project(rep, project_url):
        return rep.summary()
    pid = project_id_of(project_url)
    stamp = int(time.time())
    uploaded: dict[str, str] = {}          # label -> media id

    async def upload_in(label: str, expect_via: str) -> None:
        before = _settings_now()
        refs_before = api("/api/prompt-state")
        res, sess = await upload_png(f"fp_t11_{label}_{stamp}.png", pid)
        rep.check(res.get("success") is True, f"[{label}] upload accepted", res.get("error") or f"via {res.get('via')}")
        rep.check(res.get("via") == expect_via, f"[{label}] opened Flow's {expect_via}", str(res.get("via")))
        ok = bool(sess) and sess.get("status") == "complete" and bool(sess.get("mediaName"))
        rep.check(ok, f"[{label}] Flow answered with the new media id", f"{(sess or {}).get('status')} {(sess or {}).get('mediaName')}")
        if ok:
            uploaded[label] = sess["mediaName"]
        after = _settings_now()
        rep.check(after == before, f"[{label}] settings unchanged by the upload", f"{before} -> {after}")
        refs_after = api("/api/prompt-state")
        same = (refs_after.get("frames") == refs_before.get("frames")
                and [i.get("mediaId") for i in refs_after.get("ingredients") or []] == [i.get("mediaId") for i in refs_before.get("ingredients") or []]
                and refs_after.get("text") == refs_before.get("text"))
        rep.check(same, f"[{label}] references and prompt text unchanged", f"{refs_before.get('text')!r} -> {refs_after.get('text')!r}")

    # 1. image mode / ingredients mode: the "+" menu
    if await _mode(rep, "image"):
        await aapi("/api/clear-prompt", "POST", {})
        await upload_in("image", "add menu")
    if await _mode(rep, "ingredients"):
        await aapi("/api/clear-prompt", "POST", {})
        await upload_in("ingredients", "add menu")
    # 2. frames mode, slots empty: the Start slot's picker (nothing gets picked)
    if await _mode(rep, "frames"):
        await aapi("/api/clear-prompt", "POST", {})
        await upload_in("frames_empty", "start slot")
        # 3. frames mode, both slots filled + some text: the "@" menu
        if len(uploaded) >= 2:
            a, b = list(uploaded.values())[:2]
            r = await aapi("/api/apply-references", "POST", {"references": {"start": a, "end": b}}, timeout=180)
            rep.check(r.get("success") is True, "Both frame slots filled for the next upload", r.get("error") or "")
            await aapi("/api/inject-prompt", "POST", {"prompt": "keep this text."}, timeout=180)
            await upload_in("frames_full", "@ menu")

    # 4. selecting the uploads, in every mode
    ids = list(uploaded.values())
    if len(ids) >= 3:
        if await _mode(rep, "frames"):
            await aapi("/api/clear-prompt", "POST", {})
            r = await aapi("/api/apply-references", "POST", {"references": [{"mediaId": ids[0], "role": "start"}, {"mediaId": ids[1], "role": "end"}]}, timeout=240)
            fr = (r.get("promptState") or {}).get("frames") or {}
            rep.check(r.get("success") and fr.get("start") == ids[0] and fr.get("end") == ids[1],
                      "Frames: start and end frames are the chosen uploads", f"{fr} {r.get('error') or ''}")
            r = await aapi("/api/apply-references", "POST", {"references": {"start": ids[2]}}, timeout=240)
            fr = (r.get("promptState") or {}).get("frames") or {}
            rep.check(r.get("success") and fr.get("start") == ids[2] and fr.get("end") == ids[1],
                      "Frames: the start frame is replaced, the end frame kept", f"{fr} {r.get('error') or ''}")
        if await _mode(rep, "ingredients"):
            await aapi("/api/clear-prompt", "POST", {})
            r = await aapi("/api/apply-references", "POST", {"references": {"ingredients": ids[:3]}}, timeout=300)
            ing = (r.get("promptState") or {}).get("ingredients") or []
            rep.check(r.get("success") and [i["mediaId"] for i in ing] == ids[:3] and not any(i.get("disabled") for i in ing),
                      "Video ingredients: three uploads attached and usable (8 s chosen automatically)", f"{ing} {r.get('error') or ''}")
        if await _mode(rep, "image"):
            await aapi("/api/clear-prompt", "POST", {})
            r = await aapi("/api/apply-references", "POST", {"references": {"ingredients": ids[:2]}}, timeout=240)
            ing = (r.get("promptState") or {}).get("ingredients") or []
            rep.check(r.get("success") and [i["mediaId"] for i in ing] == ids[:2], "Image mode: two uploads attached as references", f"{ing}")
            r = await aapi("/api/apply-references", "POST", {"references": {"start": ids[0]}}, timeout=60)
            rep.check(r.get("success") is False and "frames mode" in (r.get("error") or "") and bool((r.get("screenshot") or {}).get("url")),
                      "Frames asked for in image mode: refused, with a screenshot", r.get("error") or "")
        await aapi("/api/clear-prompt", "POST", {})

    # 5. a brand-new empty project (its picker lists nothing, only "Upload media")
    if options.get("emptyProject", True):
        made = await aapi("/api/create-project", "POST", timeout=300)
        new_pid = made.get("projectId")
        if rep.check(made.get("success") is True and bool(new_pid), "Created an empty project", made.get("error") or new_pid):
            await _mode(rep, "frames")
            res, sess = await upload_png(f"fp_t11_empty_{stamp}.png", new_pid)
            rep.check(res.get("success") is True and (sess or {}).get("status") == "complete",
                      "Upload into an empty project (frames mode) completes", f"via {res.get('via')} · {(sess or {}).get('status')} {res.get('error') or ''}")
            d = await aapi("/api/delete-project", "POST", {"projectId": new_pid, "confirm": True}, timeout=300)
            rep.info(f"deleted the empty test project: {d.get('success')} {d.get('error') or ''}")
            await aapi("/api/open-project", "POST", {"projectUrl": project_url}, timeout=120)
    return rep.summary()


if __name__ == "__main__":
    import sys
    url = sys.argv[1] if len(sys.argv) > 1 else "auto"
    asyncio.run(run(url, {}))
