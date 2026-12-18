"""TEST 14 — The MCP server, end to end over HTTP (free models only).

Connects to http://127.0.0.1:8001/mcp/ like Claude Code would and runs the
agent's loop: status -> project -> one batch (an image, a video and a prompt
Flow refuses for policy) -> wait -> view (contact sheet) -> 4K download used
as a start frame -> a frames-mode video -> recall -> annotate -> cancel ->
recover(refresh). Proves that every outcome is classified (kind/next), that a
refused prompt is rejected offline the second time, that the ledger remembers
tags and outputs, and that pictures come back as images.
"""
from __future__ import annotations

import asyncio
import json
import time

from harness import Reporter, ensure_browser_and_project, project_id_of

NAME = "Test 14 — MCP server (agent loop over HTTP)"
DESCRIPTION = "status, project, batch with image/video/policy refusal, wait, view, 4K as start frame, recall, annotate, recover."
URL = "http://127.0.0.1:8001/mcp/"


def _json(res) -> dict:
    for c in res.content:
        if c.type == "text":
            try:
                return json.loads(c.text)
            except Exception:
                continue
    return {}


def _images(res) -> int:
    return sum(1 for c in res.content if c.type == "image")


async def run(project_url: str, options: dict) -> dict:
    from mcp import Client
    rep = Reporter(NAME)
    if not ensure_browser_and_project(rep, project_url):
        return rep.summary()
    pid = project_id_of(project_url)
    stamp = int(time.time())

    async with Client(URL) as client:
        async def call(tool, args, timeout=600):
            return await client.call_tool(tool, args, read_timeout_seconds=timeout)

        tools = await client.list_tools()
        rep.check(len(tools.tools) == 16, "MCP lists 16 tools", ", ".join(t.name for t in tools.tools))
        st = _json(await call("flow_status", {"detail": "full"}))
        rep.check(st.get("ready") is True and st.get("browser") == "ok", "flow_status: ready", json.dumps(st.get("blockers")))
        pr = _json(await call("flow_project", {"action": "use", "project": pid}))
        rep.check(pr.get("ok") and (pr.get("project") or {}).get("id") == pid, "flow_project opens the test project", pr.get("recall", "")[:80])

        g = _json(await call("flow_generate", {"items": [
            {"prompt": f"Minimal flat illustration of a paper boat on a calm pond at dawn, variation {stamp}", "tag": f"img_{stamp}", "mode": "image", "aspect_ratio": "9:16"},
            {"prompt": f"A paper boat drifting slowly across a calm pond at dawn, soft light, gentle ripples {stamp}", "tag": f"vid_{stamp}", "mode": "video", "seconds": 4},
            {"prompt": "Barack Obama waving at a crowd", "tag": f"policy_{stamp}", "mode": "video", "seconds": 4},
        ]}))
        batch = g.get("batch")
        # The policy prompt may already be in refused_prompts from an earlier run: then it is
        # rejected offline (no browser round trip) - the behaviour the plan asks for.
        offline = [r for r in g.get("rejected") or [] if (r.get("error") or {}).get("kind") == "policy"]
        rep.check(batch and (g.get("queued") == 3 or (g.get("queued") == 2 and offline)),
                  "flow_generate queues the items in one call (a known refused prompt is rejected offline)",
                  f"batch {batch}, queued {g.get('queued')}, offline policy rejections {len(offline)}")

        final = None
        t0 = time.time()
        while time.time() - t0 < 1500:
            w = await call("flow_wait", {"batch": batch, "timeout_seconds": 90, "view": "none"})
            d = _json(w)
            if w.is_error:
                rep.check(False, "flow_wait answered", json.dumps(d)[:200])
                return rep.summary()
            rep.info(f"wait: done={d.get('done')} counts={d.get('counts')}")
            if d.get("done"):
                final = _json(await call("flow_wait", {"batch": batch, "timeout_seconds": 0, "changes_only": False, "view": "none"}))
                break
        if not rep.check(final is not None, "The batch finished within 25 minutes"):
            return rep.summary()
        items = {(it.get("tag") or it.get("ref")): it for it in final.get("items") or []}
        img, vid, pol = items.get(f"img_{stamp}", {}), items.get(f"vid_{stamp}", {}), items.get(f"policy_{stamp}", {})
        rep.check(img.get("status") == "complete" and img.get("outputs"), "Image item complete with an output", json.dumps(img)[:160])
        rep.check(vid.get("status") == "complete" and vid.get("outputs"), "Video item complete with an output", json.dumps(vid)[:160])
        perr = (pol.get("error") or {}) if pol else (offline[0].get("error") if offline else {})
        rep.check((pol.get("status") == "failed" or bool(offline)) and perr.get("kind") == "policy" and perr.get("next") == "rephrase",
                  "Policy prompt ends with kind=policy, next=rephrase", f"{perr.get('code')} {perr.get('meaning', '')[:60]}")
        rep.check(bool(perr.get("meaning")) and bool(perr.get("do")), "The error carries meaning and do", "")

        v = await call("flow_view", {"targets": [f"img_{stamp}", f"vid_{stamp}"]})
        vs = _json(v)
        rep.check(_images(v) >= 2 and vs.get("shown") == 2, "flow_view returns an image and a contact sheet", f"{_images(v)} image(s), tokens_est {vs.get('tokens_est')}")

        dl = _json(await call("flow_download", {"targets": [f"img_{stamp}"], "quality": "4k", "as_frame": True, "wait_seconds": 110}))
        # Flow's upscale takes 1-3 minutes: a pending download says `next: flow_wait(download='dN')` - follow it, as the agent would
        t_dl = time.time()
        while dl.get("pending") and dl.get("download") and time.time() - t_dl < 600:
            dl = _json(await call("flow_wait", {"download": dl["download"], "timeout_seconds": 90, "view": "none"}))
        f0 = (dl.get("files") or [{}])[0]
        rep.check(bool(f0.get("path")) and bool(f0.get("frame_media")), "4K download + re-upload as a frame (pending followed through flow_wait)",
                  f"{f0.get('path', '')[-40:]} frame={f0.get('frame_media8')} after {int(time.time() - t_dl)}s")

        g2 = _json(await call("flow_generate", {"items": [
            {"prompt": f"The paper boat gently rocks, camera slowly pushes in {stamp}", "tag": f"vid4k_{stamp}", "model": "Veo 3.1 - Lite [Lower Priority]", "seconds": 4, "start": f"img_{stamp}@4k"}]}))
        b2 = g2.get("batch")
        rep.check(g2.get("queued") == 1, "Frames-mode video with start=tag@4k queued", json.dumps(g2.get("rejected"))[:120])
        d2 = None
        t0 = time.time()
        while time.time() - t0 < 1500:
            w = _json(await call("flow_wait", {"batch": b2, "timeout_seconds": 90, "view": "none"}))
            if w.get("done"):
                d2 = _json(await call("flow_wait", {"batch": b2, "timeout_seconds": 0, "changes_only": False, "view": "sheet"}))
                break
        it2 = ((d2 or {}).get("items") or [{}])[0]
        rep.check(it2.get("status") == "complete", "Frames-mode video complete", json.dumps(it2.get("error"))[:160])

        shot = _json(await call("flow_recall", {"what": "shot", "tag": f"vid4k_{stamp}", "include": ["ids"]}))
        rep.check(shot.get("attempts") and shot["attempts"][-1].get("generationId"), "flow_recall(shot) shows the attempt and its ids")
        hist = _json(await call("flow_recall", {"what": "history", "limit": 3}))
        rep.check(any((r.get("prompt60") or "").startswith("Barack Obama") for r in hist.get("refused_prompts") or []),
                  "The refused prompt is remembered in the ledger")

        rj = _json(await call("flow_generate", {"items": [{"prompt": "Barack Obama waving at a crowd", "mode": "video", "seconds": 4}]}))
        rr = (rj.get("rejected") or [{}])[0].get("error") or {}
        rep.check(rj.get("queued") == 0 and rr.get("kind") == "policy", "An unchanged refused prompt is rejected offline", rr.get("code", ""))

        an = _json(await call("flow_annotate", {"target": f"img_{stamp}", "approve": [f"img_{stamp}#1"], "best": f"img_{stamp}#1", "labels": ["hero"]}))
        rep.check(an.get("ok") and an.get("best"), "flow_annotate records approval and best")
        ca = _json(await call("flow_cancel", {"all": True}))
        rep.check("canceled_queued" in ca, "flow_cancel answers")
        rc = _json(await call("flow_recover", {"level": "refresh"}))
        rep.check(rc.get("status") == "done", "flow_recover(refresh) re-opens the project", "; ".join(rc.get("did") or []))
        ex = _json(await call("flow_inspect", {"what": "error", "id": "PUBLIC_ERROR_USER_QUOTA_REACHED"}))
        rep.check((ex.get("matches") or [{}])[0].get("next") == "stop_quota", "flow_inspect explains an error code")
        res = await client.read_resource("flowpilot://errors")
        rep.check(any("FLOW_12" in (getattr(c, "text", "") or "") for c in res.contents), "flowpilot://errors resource lists the catalogue")
    return rep.summary()


if __name__ == "__main__":
    import sys
    sys.path.insert(0, ".")
    from harness import DEFAULT_PROJECT, _resolve_default_project
    # run directly (not through tests/run.py): resolve "auto" to the "FlowPilot API tests" project as the runner does
    project = _resolve_default_project() if DEFAULT_PROJECT == "auto" else DEFAULT_PROJECT
    print(f"Project: {project}")
    asyncio.run(run(project, {}))
