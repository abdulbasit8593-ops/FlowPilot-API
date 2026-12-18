"""Live smoke test of every FlowPilot endpoint, against the running server.

    .venv\\Scripts\\python.exe tests\\smoke_all.py                  read-only checks (nothing changes on Flow)
    .venv\\Scripts\\python.exe tests\\smoke_all.py --generate       + free video generations (Veo 3.1 - Lite
                                                                   [Lower Priority]), a refused prompt, an
                                                                   upload, references and generate-and-return
    .venv\\Scripts\\python.exe tests\\smoke_all.py --archive        + full scan, archive and restore of the test project
    .venv\\Scripts\\python.exe tests\\smoke_all.py --projects       + create, rename and delete a scratch project
    .venv\\Scripts\\python.exe tests\\smoke_all.py --all            everything above
    options: --project <id>   the project to test in (default: the one named "FlowPilot API tests",
                              created when missing)

Every check prints PASS/FAIL with the reason; the summary is written to
tests/last_smoke.json. Only free models are used; nothing outside the test
project (and the scratch project of --projects) is changed.
"""
from __future__ import annotations

import argparse
import base64
import json
import random
import struct
import sys
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path

BASE = "http://127.0.0.1:8001"
TEST_PROJECT_NAME = "FlowPilot API tests"
FREE_VIDEO = {"mode": "video", "subMode": "frames", "modelName": "Veo 3.1 - Lite [Lower Priority]",
              "aspectRatio": "9:16", "quantity": "x1"}
RESULTS: list[dict] = []

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


# ---------------------------------------------------------------- helpers

def call(path: str, method: str = "GET", body=None, timeout: float = 300, raw: bool = False):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
            if raw:
                return {"_status": r.status, "_type": r.headers.get("content-type", ""), "_bytes": len(data)}
            return {**json.loads(data or b"{}"), "_status": r.status}
    except urllib.error.HTTPError as e:
        try:
            return {**json.loads(e.read() or b"{}"), "_status": e.code}
        except Exception:
            return {"success": False, "error": f"HTTP {e.code}", "_status": e.code}
    except Exception as e:
        return {"success": False, "error": str(e), "_status": 0}


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append({"name": name, "ok": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  -- {detail}" if detail else ""), flush=True)
    return bool(ok)


def expect(name: str, r: dict, *keys: str, status: int | None = None) -> bool:
    """success:true (or the given HTTP status) and every key present."""
    if status is not None:
        good = r.get("_status") == status
    else:
        good = r.get("success") is True and all(k in r for k in keys)
    missing = [k for k in keys if k not in r]
    return check(name, good, "" if good else f"HTTP {r.get('_status')} · {r.get('error') or ''} "
                                              + (f"missing {missing}" if missing else ""))


def png(w: int, h: int) -> bytes:
    random.seed(time.time())
    c1 = [random.randint(0, 255) for _ in range(3)]
    c2 = [random.randint(0, 255) for _ in range(3)]
    row = bytes(sum(([int(c1[k] + (c2[k] - c1[k]) * x / w) for k in range(3)] for x in range(w)), []))
    raw = b"".join(b"\x00" + row for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def wait_for(fn, timeout_s: float, every: float = 3.0):
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        v = fn()
        if v:
            return v
        time.sleep(every)
    return None


def follow_generation(gid: str, timeout_s: float = 900) -> dict:
    def done():
        g = (call(f"/api/generation-status?generationId={gid}") or {}).get("generation") or {}
        return g if g.get("status") in ("complete", "partial", "failed", "lost", "timeout") else None
    return wait_for(done, timeout_s) or {}


# ---------------------------------------------------------------- groups

def offline_checks():
    print("\n== Local state (no Flow calls) ==")
    expect("GET /api/status", call("/api/status"), "browserRunning", "flowState", "location")
    expect("GET /api/paths", call("/api/paths"), "paths")
    expect("GET /api/warmup", call("/api/warmup"), "warmup")
    expect("GET /api/account", call("/api/account"), "account")
    expect("GET /api/accounts", call("/api/accounts"), "accounts", "current")
    expect("GET /api/project-list", call("/api/project-list"), "projects", "account")
    expect("GET /api/project-list?account=all", call("/api/project-list?account=all"), "projects")
    expect("GET /api/archives", call("/api/archives"), "archives")
    expect("GET /api/project-registry", call("/api/project-registry"), "projects")
    expect("GET /api/generations", call("/api/generations"), "generations")
    expect("GET /api/generation-slots", call("/api/generation-slots"), "inFlight", "max", "free")
    expect("GET /api/uploads", call("/api/uploads"), "uploads")
    expect("GET /api/processes", call("/api/processes"), "generations", "uploads", "archives")
    expect("GET /api/activity", call("/api/activity?limit=20"), "events")
    expect("GET /api/ws-history", call("/api/ws-history?limit=20"), "frames")
    expect("GET /api/flow-traffic", call("/api/flow-traffic?limit=5"), "entries", "lastSeq")
    expect("GET /api/flow-errors", call("/api/flow-errors?limit=5"), "errors")
    t = call("/api/flow-errors?table=true")
    check("GET /api/flow-errors?table=true lists Flow's error codes",
          t.get("success") and len(t.get("codes") or []) >= 60 and any(c.get("code") == 12 for c in t["codes"]),
          f"{len(t.get('codes') or [])} codes")
    v = call("/api/validate-settings", "POST", FREE_VIDEO)
    check("POST /api/validate-settings accepts a valid video request", v.get("success") and v.get("valid") is True, json.dumps(v.get("errors")))
    v = call("/api/validate-settings", "POST", {"mode": "video", "aspectRatio": "1:1"})
    check("POST /api/validate-settings names the bad field", v.get("success") and v.get("valid") is False
          and "aspectRatio" in (v.get("errors") or {}), json.dumps(v.get("errors")))
    expect("GET /api/debug (failure screenshots)", call("/api/debug"), "screenshots")
    expect("GET /api/active-manifest", call("/api/active-manifest"), "clips")
    expect("POST /api/sync-active-manifest", call("/api/sync-active-manifest", "POST", {"clips": []}))
    expect("POST /api/mark-regen", call("/api/mark-regen", "POST", {"key": "smoke-test"}))
    expect("POST /api/clear-regen", call("/api/clear-regen", "POST", {"key": "smoke-test"}))
    expect("GET /api/pipeline", call("/api/pipeline"), "jobs")
    check("POST /api/reset-local-data refuses without confirm",
          call("/api/reset-local-data", "POST", {}).get("_status") == 400)
    check("POST /api/delete-project refuses without confirm",
          call("/api/delete-project", "POST", {"projectId": "00000000-0000-0000-0000-000000000000"}).get("_status") == 400)
    check("GET /api/generation-status unknown id -> 404",
          call("/api/generation-status?generationId=gen_0_0").get("_status") == 404)


def find_test_project(given: str | None) -> str | None:
    if given:
        return given
    rows = (call("/api/project-list") or {}).get("projects") or []
    for p in rows:
        if (p.get("name") or "") == TEST_PROJECT_NAME and not p.get("deleted"):
            return p["projectId"]
    return None


def browser_reads(pid: str):
    print("\n== Reads from Google Flow (nothing changes) ==")
    w = wait_for(lambda: (call("/api/warmup").get("warmup") or {}).get("state") in ("ready", "failed", "signed-out") and call("/api/warmup")["warmup"], 300, 2)
    check("warm-up finished", bool(w) and w.get("state") == "ready", (w or {}).get("state") or "timeout")
    acc = call("/api/account").get("account") or {}
    check("account is known (from Flow's own answer)", bool(acc.get("email") and acc.get("gaiaId")), acc.get("email") or "")
    r = call("/api/account/refresh", "POST", {})
    check("POST /api/account/refresh reads credits", r.get("success") and isinstance((r.get("account") or {}).get("credits"), int),
          str((r.get("account") or {}).get("credits")))
    r = call("/api/sync-projects", "POST", {"mode": "incremental"}, timeout=600)
    check("POST /api/sync-projects (incremental)", r.get("success") and r.get("source") == "flow-endpoint",
          f"{r.get('listed')} listed · {len(r.get('added') or [])} new · {r.get('error') or ''}")
    r = call("/api/projects", timeout=600)
    check("GET /api/projects (live list from Flow)", r.get("success") and len(r.get("projects") or []) > 0
          and any(p["projectId"] == pid for p in r["projects"]), f"{len(r.get('projects') or [])} projects · {r.get('source')}")
    r = call("/api/open-project", "POST", {"projectId": pid}, timeout=120)
    check("POST /api/open-project", r.get("success") and r.get("projectId") == pid, r.get("error") or "")
    expect("GET /api/flow-location", call("/api/flow-location"), "location")
    r = call("/api/project-check", "POST", {"projectId": pid}, timeout=600)
    check("POST /api/project-check", r.get("success") and "flowMediaCount" in r,
          f"{r.get('flowMediaCount')} on Flow · stale={r.get('stale')} · refreshed={r.get('refreshed')} · {r.get('error') or ''}")
    r = call(f"/api/media-gallery?projectId={pid}", timeout=120)
    check("GET /api/media-gallery (Flow's project contents)", r.get("success") and isinstance(r.get("media"), list),
          f"{r.get('count')} item(s)")
    media = r.get("media") or []
    vid = next((m for m in media if m["type"] == "video" and m["state"] == "complete"), None)
    img = next((m for m in media if m["type"] == "image" and m["state"] == "complete"), None)
    expect("POST /api/scan-flow-settings", call("/api/scan-flow-settings", "POST", timeout=120), "flowState")
    r = call("/api/set-settings", "POST", FREE_VIDEO, timeout=120)
    check("POST /api/set-settings (verified against Flow)", r.get("success") and (r.get("state") or {}).get("mode") == "video",
          r.get("error") or f"changed={r.get('changed')}")
    r = call("/api/set-settings", "POST", {"mode": "video", "aspectRatio": "1:1"})
    check("POST /api/set-settings rejects an impossible setting", r.get("success") is False and "1:1" in (r.get("error") or ""), r.get("error") or "")
    expect("POST /api/ensure-batch-view", call("/api/ensure-batch-view", "POST", timeout=120), "mode")
    expect("POST /api/view-settings batch", call("/api/view-settings", "POST", {"viewMode": "batch"}, timeout=120), "mode")
    expect("GET /api/references", call("/api/references", timeout=120), "references")
    r = call("/api/prompt-state", timeout=60)
    check("GET /api/prompt-state (text, @ chips, frames / ingredients)", r.get("success") and "mentions" in r and ("frames" in r or "ingredients" in r),
          r.get("error") or json.dumps({k: r.get(k) for k in ("text", "frames")})[:160])
    expect("POST /api/clear-prompt (Flow's own Clear prompt)", call("/api/clear-prompt", "POST", timeout=120), "via")
    r = call("/api/inject-prompt", "POST", {"prompt": "A test of @[no_such_image_smoke.png] here", "projectId": pid, "clear": True}, timeout=180)
    shot = (r.get("screenshot") or {}).get("url")
    check("an unknown @ image is refused with a clear message", r.get("success") is False and "no_such_image_smoke.png" in (r.get("error") or ""), r.get("error") or "")
    s2 = call(shot, raw=True, timeout=30) if shot else {}
    check("...and the failed answer carries a screenshot of Flow", s2.get("_status") == 200 and "image" in s2.get("_type", ""), f"{shot} · {s2.get('_bytes')} bytes")
    r = call("/api/apply-references", "POST", {"references": {}}, timeout=60)
    check("POST /api/apply-references without references -> 400", r.get("_status") == 400, r.get("error") or "")
    expect("GET /api/download-jobs", call("/api/download-jobs"), "batches")
    r = call("/api/download-jobs", "POST", {"projectId": pid, "mediaIds": []})
    check("POST /api/download-jobs without media -> 400", r.get("_status") == 400, r.get("error") or "")
    r = call("/api/media-items?full=false", timeout=180)
    check("GET /api/media-items (viewport)", r.get("success") and isinstance(r.get("items"), list), f"{len(r.get('items') or [])} tile(s)")
    r = call(f"/api/gallery?projectId={pid}", timeout=300)
    check("GET /api/gallery (grid rows on the scan tab)", r.get("success") and isinstance(r.get("batches"), list),
          r.get("error") or f"{len(r.get('batches') or [])} row(s)")
    r = call("/api/screenshot", raw=True, timeout=60)
    check("GET /api/screenshot", r.get("_status") == 200 and "image" in r.get("_type", ""), f"{r.get('_bytes')} bytes")
    r = call("/api/debug-dom?selector=" + urllib.request.quote("button[aria-label='Start generation']"), timeout=60)
    check("GET /api/debug-dom", r.get("success") is True, r.get("error") or f"{r.get('count')} node(s)")
    if vid:
        r = call(f"/api/media-image?name={vid['mediaId']}&thumbnail=true&projectId={pid}", raw=True, timeout=120)
        check("GET /api/media-image (video thumbnail)", r.get("_status") == 200 and "image" in r.get("_type", ""), f"{r.get('_bytes')} bytes")
        r = call(f"/api/clip?name={vid['mediaId']}&projectId={pid}", raw=True, timeout=300)
        check("GET /api/clip (video bytes)", r.get("_status") == 200 and r.get("_bytes", 0) > 50_000, f"{r.get('_bytes')} bytes · {r.get('_type')}")
        r = call(f"/api/download-options?projectId={pid}&mediaName={vid['mediaId']}", timeout=180)
        check("GET /api/download-options (video)", r.get("success") is True, r.get("error") or json.dumps(r.get("options"))[:200])
        r = call("/api/download-media", "POST", {"projectId": pid, "mediaName": vid["mediaId"], "quality": "720p"}, timeout=600)
        check("POST /api/download-media 720p", r.get("success") is True and r.get("path"), r.get("error") or r.get("path") or "")
    else:
        check("a finished video exists in the test project (for the media checks)", False, "run with --generate first")
    if img:
        r = call(f"/api/media-image?name={img['mediaId']}&projectId={pid}", raw=True, timeout=120)
        check("GET /api/media-image (image)", r.get("_status") == 200 and "image" in r.get("_type", ""), f"{r.get('_bytes')} bytes")
        r = call("/api/download-image", "POST", {"mediaName": img["mediaId"]}, timeout=300)
        check("POST /api/download-image", r.get("success") is True, r.get("error") or r.get("path") or "")
    expect("GET /api/project-local-status", call(f"/api/project-local-status?projectId={pid}"), "archived")
    expect("GET /api/inspect/project", call(f"/api/inspect/project?projectId={pid}"), "projectId")
    expect("GET /api/generation-registry", call(f"/api/generation-registry?projectId={pid}"), "generations")
    r = call(f"/api/archive-manifest?projectId={pid}")
    check("GET /api/archive-manifest", r.get("success") or r.get("_status") == 404, r.get("error") or f"hash {str(r.get('hash'))[:10]}")
    r = call(f"/api/project-gallery?projectId={pid}")
    check("GET /api/project-gallery", r.get("success") or r.get("_status") == 404, r.get("error") or f"{r.get('count')} item(s)")
    r = call("/api/project-refresh", "POST", {"projectId": pid, "autoDownload": False}, timeout=600)
    check("POST /api/project-refresh", r.get("success") is True, r.get("error") or f"{r.get('newCount')} new")
    r = call("/api/download-all-liked-videos", "POST", {}, timeout=900)
    check("POST /api/download-all-liked-videos (scan tab)", r.get("success") is True,
          r.get("error") or f"{r.get('downloadedCount')}/{r.get('totalLiked')} liked")


def generation_checks(pid: str):
    print("\n== Generations, uploads, references (free model only) ==")
    r = call("/api/submit-generation-tracked", "POST", {"prompt": "A small sailboat on a calm lake at dawn, gentle mist",
                                                         "settings": FREE_VIDEO, "projectId": pid}, timeout=900)
    ok = check("POST /api/submit-generation-tracked accepted with Flow's media ids",
               r.get("success") and len(r.get("mediaIds") or []) == 1, r.get("error") or json.dumps(r.get("mediaIds")))
    if ok:
        g = follow_generation(r["generationId"])
        check("tracked video completes", g.get("status") == "complete", f"{g.get('status')} {g.get('error') or ''}")
    r = call("/api/submit-generation-tracked", "POST", {"prompt": "Barack Obama waving at a crowd",
                                                         "settings": FREE_VIDEO, "projectId": pid}, timeout=900)
    if r.get("success"):
        g = follow_generation(r["generationId"])
        e = (g.get("errors") or [{}])[0]
        check("a refused prompt fails with Flow's own message and code",
              g.get("status") == "failed" and e.get("code") is not None and e.get("message"),
              f"{e.get('name')} · {e.get('message')} · {e.get('reasons')}")
    else:
        fe = r.get("flowError") or {}
        check("a refused prompt is refused with Flow's own message", bool(r.get("error")) and bool(fe), f"{fe.get('name')} · {r.get('error')}")
    # upload (in frames mode: Flow's Start slot picker), identity from Flow's answer
    call("/api/set-settings", "POST", FREE_VIDEO, timeout=120)
    call("/api/clear-prompt", "POST", timeout=120)
    name = f"smoke_{int(time.time())}.png"
    r = call("/api/upload-media", "POST", {"filename": name, "fileData": base64.b64encode(png(360, 640)).decode(), "projectId": pid}, timeout=300)
    uploaded = None
    if check("POST /api/upload-media (frames mode)", r.get("success") and r.get("uploadId") and r.get("via"), r.get("error") or f"via {r.get('via')}"):
        up = wait_for(lambda: (lambda u: u if u.get("status") in ("complete", "failed", "lost", "timeout") else None)(
            (call(f"/api/upload-status?uploadId={r['uploadId']}").get("upload") or {})), 240, 2) or {}
        check("upload completes with Flow's media id", up.get("status") == "complete" and up.get("mediaName"),
              f"{up.get('status')} {up.get('mediaName') or up.get('error') or ''}")
        uploaded = up.get("mediaName")
    if uploaded:
        r = call("/api/select-media", "POST", {"name": uploaded, "targetMode": "start", "src": uploaded}, timeout=180)
        check("POST /api/select-media (start frame)", r.get("success") is True, r.get("error") or "")
        refs = call("/api/references", timeout=60)
        check("GET /api/references shows the start frame", refs.get("success") and len(refs.get("references") or []) >= 1,
              json.dumps(refs.get("references"))[:200])
        r = call("/api/clear-references", "POST", timeout=120)
        check("POST /api/clear-references", r.get("success") is True, r.get("error") or f"removed {r.get('removed')}")
        r = call("/api/inject-prompt", "POST", {"prompt": f"Slow zoom on @[{name}]({uploaded}), soft light", "clear": True}, timeout=240)
        st = r.get("promptState") or {}
        check("POST /api/inject-prompt with an @ reference: Flow makes the chip and the start frame",
              r.get("success") and len(st.get("mentions") or []) == 1 and (st.get("frames") or {}).get("start") == uploaded,
              r.get("error") or json.dumps(st.get("frames")))
        r = call("/api/apply-references", "POST", {"references": {"start": None, "end": uploaded}}, timeout=240)
        fr = (r.get("promptState") or {}).get("frames") or {}
        check("POST /api/apply-references moves it to the end frame", r.get("success") and fr.get("end") == uploaded and not fr.get("start"),
              r.get("error") or json.dumps(fr))
        call("/api/clear-prompt", "POST", timeout=120)
    # inject + plain submit
    r = call("/api/set-settings", "POST", FREE_VIDEO, timeout=120)
    r = call("/api/inject-prompt", "POST", {"prompt": "Leaves drifting on a slow river, autumn colours"}, timeout=120)
    check("POST /api/inject-prompt", r.get("success") and "Leaves" in (r.get("verifiedText") or ""), r.get("error") or "")
    r = call("/api/submit-generation", "POST", timeout=300)
    if check("POST /api/submit-generation (as Flow is set up)", r.get("success") and r.get("generationId"),
             r.get("error") or json.dumps(r.get("mediaIds"))):
        g = follow_generation(r["generationId"])
        check("plain submit is tracked to the end", g.get("status") == "complete", g.get("status") or "")
    # queue
    r = call("/api/generate", "POST", {"prompt": "A lighthouse beam sweeping over waves at night", "settings": FREE_VIDEO,
                                       "projectId": pid})
    if check("POST /api/generate (queued)", r.get("success") and r.get("jobId"), r.get("error") or ""):
        job = wait_for(lambda: (lambda j: j if j.get("status") in ("completed", "failed") else None)(
            call(f"/api/status?jobId={r['jobId']}").get("job") or {}), 600, 2) or {}
        check("queued job submits and names its generation", job.get("status") == "completed" and job.get("generationId"),
              job.get("error") or job.get("generationId") or "")
        if job.get("generationId"):
            g = follow_generation(job["generationId"])
            check("queued generation completes", g.get("status") == "complete", g.get("status") or "")
    # integration with a reference image
    r = call("/api/generate-and-return", "POST", {
        "prompt": "The colours slowly ripple like water", "projectId": pid, "settings": FREE_VIDEO,
        "references": [{"filename": f"smoke_ref_{int(time.time())}.png", "fileData": base64.b64encode(png(360, 640)).decode(), "role": "start"}]})
    if check("POST /api/generate-and-return accepted", r.get("success") and r.get("accepted") and r.get("jobId"),
             r.get("error") or json.dumps(r.get("errors"))):
        job = wait_for(lambda: (lambda j: j if j.get("status") in ("complete", "failed") else None)(
            call(f"/api/generation-job?jobId={r['jobId']}").get("job") or {}), 1200, 3) or {}
        clips = ((job.get("result") or {}).get("clips") or [])
        check("generate-and-return delivers a downloaded clip", job.get("status") == "complete" and clips and clips[0].get("localFile"),
              job.get("error") or json.dumps(clips)[:200])


def archive_checks(pid: str):
    print("\n== Scan and archive of the test project ==")
    r = call("/api/project-scan", "POST", {"projectId": pid, "thumbnails": True}, timeout=1200)
    check("POST /api/project-scan", r.get("success") and isinstance(r.get("generations"), list),
          r.get("error") or f"{len(r.get('generations') or [])} generation(s) · complete={r.get('complete')}")
    r = call("/api/download-project", "POST", {"projectId": pid}, timeout=120)
    if check("POST /api/download-project", r.get("success") and r.get("started"), r.get("error") or ""):
        st = wait_for(lambda: (lambda s: s if (s or {}).get("status") in ("complete", "failed") else None)(
            call(f"/api/archive-status?projectId={pid}").get("status")), 1800, 4) or {}
        check("archive completes", st.get("status") == "complete", f"{st.get('done')}/{st.get('total')} · {st.get('error') or ''}")
    r = call("/api/restore-missing", "POST", {"projectId": pid}, timeout=1200)
    check("POST /api/restore-missing", r.get("success") is True, r.get("error") or f"{r.get('restored')} restored")
    r = call("/api/gallery-sync", "POST", {"projectId": pid}, timeout=120)
    check("POST /api/gallery-sync starts", r.get("success") is True, r.get("error") or "")
    wait_for(lambda: (call(f"/api/archive-status?projectId={pid}").get("status") or {}).get("status") in ("complete", "failed"), 1800, 4)
    r = call(f"/api/project-gallery?projectId={pid}")
    check("GET /api/project-gallery after the sync", r.get("success") and r.get("count", 0) > 0, r.get("error") or f"{r.get('count')} item(s)")


def project_checks():
    print("\n== Create, rename and delete a scratch project ==")
    r = call("/api/create-project", "POST", timeout=300)
    if not check("POST /api/create-project", r.get("success") and r.get("projectId"), r.get("error") or ""):
        return
    pid = r["projectId"]
    name = f"FlowPilot scratch {int(time.time())}"
    r = call("/api/rename-project", "POST", {"projectId": pid, "name": name}, timeout=300)
    check("POST /api/rename-project", r.get("success") is True, r.get("error") or str(r.get("verified")))
    r = call("/api/delete-project", "POST", {"projectId": pid, "confirm": True}, timeout=300)
    check("POST /api/delete-project", r.get("success") is True, r.get("error") or str(r.get("verified")))
    rows = call("/api/project-list?account=all").get("projects") or []
    rec = next((p for p in rows if p["projectId"] == pid), {})
    check("deleted project is marked deleted locally", rec.get("deleted") is True, json.dumps({k: rec.get(k) for k in ("name", "deleted")}))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--generate", action="store_true")
    ap.add_argument("--archive", action="store_true")
    ap.add_argument("--projects", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--project")
    a = ap.parse_args()
    t0 = time.time()
    st = call("/api/status")
    if st.get("_status") != 200:
        print("The server is not answering on", BASE, "- start it with: python run.py")
        return 2
    offline_checks()
    if not st.get("browserRunning"):
        call("/api/launch", "POST", timeout=120)
    pid = find_test_project(a.project)
    if not pid:
        r = call("/api/create-project", "POST", timeout=300)
        pid = r.get("projectId")
        if pid:
            call("/api/rename-project", "POST", {"projectId": pid, "name": TEST_PROJECT_NAME}, timeout=300)
    if not check("test project available", bool(pid), pid or "could not create one"):
        return 1
    if a.generate or a.all:
        generation_checks(pid)
    browser_reads(pid)
    if a.archive or a.all:
        archive_checks(pid)
    if a.projects or a.all:
        project_checks()
    failed = [r for r in RESULTS if not r["ok"]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed in {int(time.time() - t0)} s")
    for r in failed:
        print("  FAILED:", r["name"], "--", r["detail"])
    Path(__file__).with_name("last_smoke.json").write_text(json.dumps(
        {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "project": pid, "results": RESULTS}, indent=2), encoding="utf-8")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
