"""TEST 15 — Ad-production kit end to end over the MCP (free models only).

The flow-animation-skill's loop on the example kit: flow_kit(new, bound to the
test project) -> validate -> flow_generate(kit, stage='sheet') -> wait ->
review page + marks API -> approve -> frames (two) -> approve -> one video
(Veo 3.1 Lite [Lower Priority], 4 s) -> status/plan -> collect -> flow_analyze
on the produced clip -> flow_captions on a synthetic voice track (Windows TTS).
Proves that prompts never pass through the agent, that review marks live
server-side, and that the stage plan gates frames on sheets and videos on
frames.
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from harness import Reporter, ensure_browser_and_project, project_id_of


class _Resp:
    def __init__(self, status: int, body: bytes, headers: dict):
        self.status_code, self._body, self.headers = status, body, headers

    @property
    def text(self) -> str:
        return self._body.decode("utf-8", errors="replace")

    def json(self) -> dict:
        try:
            return json.loads(self._body or b"{}")
        except Exception:
            return {}


def http(url: str, body: dict | None = None, timeout: int = 60) -> _Resp:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {}, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return _Resp(r.status, r.read(), {k.lower(): v for k, v in r.headers.items()})
    except urllib.error.HTTPError as e:
        return _Resp(e.code, e.read(), {k.lower(): v for k, v in e.headers.items()})
    except Exception as e:  # noqa: BLE001
        return _Resp(0, str(e).encode(), {})

NAME = "Test 15 — Ad-production kit (flow_kit + flow_generate kit mode)"
DESCRIPTION = "new kit, validate, sheets -> frames -> video through the plan, review marks, collect, analyze, captions."
URL = "http://127.0.0.1:8001/mcp/"
API = "http://127.0.0.1:8001"
SCRIPT = "Every day at three my brain just switched off. Coffee gave me a spike and then a harder crash."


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


def _tts(path: Path, text: str) -> bool:
    ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          f"$s.SetOutputToWaveFile('{path}'); $s.Speak('{text}'); $s.Dispose()")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=120)
        return r.returncode == 0 and path.exists() and path.stat().st_size > 10000
    except Exception:
        return False


async def run(project_url: str, options: dict) -> dict:
    from mcp import Client
    rep = Reporter(NAME)
    if not ensure_browser_and_project(rep, project_url):
        return rep.summary()
    pid = project_id_of(project_url)
    stamp = int(time.time())
    slug = f"t15-{stamp}"

    async def wait_done(client, batch: str, budget_s: int, label: str):
        t0 = time.time()
        while time.time() - t0 < budget_s:
            w = await client.call_tool("flow_wait", {"batch": batch, "timeout_seconds": 90, "view": "none"}, read_timeout_seconds=600)
            d = _json(w)
            if w.is_error:
                rep.check(False, f"flow_wait answered ({label})", json.dumps(d)[:200])
                return None
            rep.info(f"{label}: done={d.get('done')} counts={d.get('counts')}")
            if d.get("done"):
                return _json(await client.call_tool("flow_wait", {"batch": batch, "timeout_seconds": 0, "changes_only": False, "view": "none"}, read_timeout_seconds=120))
        return None

    async with Client(URL) as client:
        async def call(tool, args, timeout=600):
            return await client.call_tool(tool, args, read_timeout_seconds=timeout)

        tools = await client.list_tools()
        rep.check({"flow_kit", "flow_analyze", "flow_captions"} <= {t.name for t in tools.tools}, "MCP lists the kit tools")
        st = _json(await call("flow_status", {}))
        rep.check(st.get("ready") is True, "flow_status: ready", json.dumps(st.get("blockers"))[:120])

        # ---- new kit bound to the test project (shared project -> prefixed tags)
        nk = _json(await call("flow_kit", {"action": "new", "kit": slug, "title": f"Test kit {stamp}", "project": pid}))
        kit_path = Path(nk.get("path") or "")
        rep.check(nk.get("ok") and kit_path.exists() and (kit_path / "kit.py").exists(), "flow_kit(new) creates the folder with the example kit.py", nk.get("next", ""))
        st_json = json.loads((kit_path / "state.json").read_text(encoding="utf-8")) if (kit_path / "state.json").exists() else {}
        rep.check(st_json.get("tag_prefix") == f"{slug}.", "tags are prefixed for a shared project", st_json.get("tag_prefix", ""))
        v = _json(await call("flow_kit", {"action": "validate", "kit": slug}))
        rep.check(v.get("ok") is True and v.get("counts", {}).get("clips") == 12, "flow_kit(validate) accepts the example kit", json.dumps(v.get("errors"))[:160])
        pl = _json(await call("flow_kit", {"action": "plan", "kit": slug}))
        rep.check((pl.get("ready") or {}).get("sheet") == ["S0", "C1"] and "C2" in ((pl.get("blocked") or {}).get("sheet") or {}),
                  "plan: product sheet and first character sheet ready, dependent sheet blocked", json.dumps(pl.get("ready"))[:120])
        rr = _json(await call("flow_kit", {"action": "render", "kit": slug, "ids": ["B03"], "stage": "frame"}))
        rendered = (rr.get("rendered") or [{}])[0]
        rep.check("Maya from Image 1" in (rendered.get("prompt") or "") and rendered.get("refs") == ["MAYA", "LEO", "JAR"],
                  "render: placeholders become numbered references in refs order", json.dumps(rendered.get("refs")))

        # ---- sheets
        g = _json(await call("flow_generate", {"kit": slug, "stage": "sheet"}))
        rep.check(g.get("queued") == 2 and (g.get("kit") or {}).get("stage") == "sheet", "flow_generate(kit, stage='sheet') queues S0 and C1 without prompts in the call",
                  f"queued {g.get('queued')} tags {(g.get('kit') or {}).get('ids')}")
        final = await wait_done(client, g["batch"], 900, "sheets")
        ok_sheets = final is not None and all(it.get("status") == "complete" for it in final.get("items") or [])
        rep.check(ok_sheets, "both sheets complete", json.dumps([(it.get("tag"), it.get("status")) for it in (final or {}).get("items") or []])[:160])
        if not ok_sheets:
            return rep.summary()

        # ---- review page + marks API
        page = http(f"{API}/kits/{slug}", timeout=30)
        rep.check(page.status_code == 200 and "Approve all unmarked" in page.text, "the review page is served")
        state = http(f"{API}/api/kits/{slug}/state", timeout=60).json()
        sheet_states = {s["id"]: s["stage"]["state"] for s in state.get("sheets") or []}
        rep.check(sheet_states.get("S0") == "generated" and sheet_states.get("C1") == "generated", "state JSON shows the sheets as generated (awaiting review)", json.dumps(sheet_states))
        mid = ((state.get("sheets") or [{}])[0].get("outputs") or [{}])[0].get("mediaId")
        th = http(f"{API}/api/kits/{slug}/media/{mid}?thumb=1", timeout=120) if mid else None
        rep.check(th is not None and th.status_code == 200 and th.headers.get("content-type", "").startswith("image/"), "the page's media route serves a thumbnail")
        m = http(f"{API}/api/kits/{slug}/marks", {"approve_unmarked": "sheet"}, timeout=30).json()
        rep.check(m.get("success") and sorted(m.get("approved") or []) == ["C1", "S0"], "marks API: approve all unmarked sheets", json.dumps(m.get("approved")))
        pl2 = _json(await call("flow_kit", {"action": "plan", "kit": slug}))
        rep.check("C2" in ((pl2.get("ready") or {}).get("sheet") or []) and "K01" in ((pl2.get("ready") or {}).get("frame") or []),
                  "plan after approval: C2 and the frames that only need C1/S0 are ready", json.dumps(pl2.get("ready"))[:160])

        # ---- two frames (K01 needs C1, B02 needs nothing)
        g2 = _json(await call("flow_generate", {"kit": slug, "stage": "frame", "ids": ["K01", "B02"]}))
        rep.check(g2.get("queued") == 2, "two start frames queued from the kit", json.dumps(g2.get("rejected"))[:160])
        f2 = await wait_done(client, g2["batch"], 900, "frames")
        ok_frames = f2 is not None and all(it.get("status") == "complete" for it in f2.get("items") or [])
        rep.check(ok_frames, "both frames complete", json.dumps([(it.get("tag"), it.get("status")) for it in (f2 or {}).get("items") or []])[:160])
        if not ok_frames:
            return rep.summary()
        v2 = await call("flow_view", {"targets": [f"{slug}.K01"], "crop": "4:5"})
        rep.check(_images(v2) >= 1, "flow_view shows the frame with the 4:5 centre crop", json.dumps(_json(v2))[:120])
        mk = _json(await call("flow_kit", {"action": "mark", "kit": slug, "stage": "frame", "ids": ["K01", "B02"], "mark": "approve"}))
        rep.check(all("mediaId" in r for r in (mk.get("marks") or {}).values()), "flow_kit(mark) approves the frames from chat")
        stt = _json(await call("flow_kit", {"action": "status", "kit": slug}))
        row = next((r for r in stt.get("rows") or [] if r.get("id") == "K01"), {})
        rep.check(row.get("frame", "").startswith("approved") and row.get("video") == "missing", "status row: frame approved, video missing", json.dumps(row)[:160])
        pl3 = _json(await call("flow_kit", {"action": "plan", "kit": slug, "stage": "video"}))
        rep.check(sorted((pl3.get("ready") or {}).get("video") or []) == ["B02", "K01"], "plan: videos ready only for approved frames", json.dumps(pl3.get("ready")))

        # ---- one video from the approved frame
        g3 = _json(await call("flow_generate", {"kit": slug, "stage": "video", "ids": ["K01"]}))
        it3 = (g3.get("items") or [{}])[0]
        rep.check(g3.get("queued") == 1 and it3.get("mode") == "video" and it3.get("secs") == "4s" and "Veo-Lite" in str(it3.get("model")),
                  "video queued: Veo Lite LP, 4 s, start = the approved frame", json.dumps(it3)[:200])
        f3 = await wait_done(client, g3["batch"], 1800, "video")
        vid_ok = f3 is not None and (f3.get("items") or [{}])[0].get("status") == "complete"
        rep.check(vid_ok, "the video completes", json.dumps((f3 or {}).get("items"))[:200])
        if vid_ok:
            mk2 = _json(await call("flow_kit", {"action": "mark", "kit": slug, "stage": "video", "ids": ["K01"], "mark": "approve"}))
            rep.check("mediaId" in (mk2.get("marks") or {}).get("K01", {}), "video approved")

        # ---- collect + texts
        col = _json(await call("flow_kit", {"action": "collect", "kit": slug}, timeout=300))
        files = col.get("copied") or []
        rep.check(any(f.startswith("K01") and f.endswith(".mp4") for f in files) if vid_ok else bool(files), "collect copies approved outputs under clip names", json.dumps(files))
        rep.check(all(Path(p).exists() for p in col.get("texts") or []) and len(col.get("texts") or []) == 2, "prompts.txt and edit_spec.md written")

        # ---- analyze the produced clip + captions from a synthetic voice track
        clip = next((kit_path / "deliver" / f for f in files if f.endswith(".mp4")), None)
        if clip:
            an = await call("flow_analyze", {"video": str(clip), "kit": slug}, timeout=900)
            ad = _json(an)
            rep.check((ad.get("stats") or {}).get("shots", 0) >= 1 and _images(an) >= 1 and (kit_path / "reference" / "analysis.json").exists(),
                      "flow_analyze: shots, a labelled sheet and analysis.json in <kit>/reference", json.dumps(ad.get("stats"))[:160])
        wav = kit_path / "reference" / "vo_test.wav"
        if _tts(wav, SCRIPT):
            cap = await call("flow_captions", {"audio": str(wav), "script": SCRIPT, "kit": slug}, timeout=900)
            cd = _json(cap)
            srt = Path(cd.get("path") or "")
            rep.check(not cap.is_error and srt.exists() and cd.get("captions", 0) >= 4 and cd.get("source") == "script aligned to ASR",
                      "flow_captions writes an SRT aligned to the script", json.dumps({k: cd.get(k) for k in ("captions", "sizes", "first")})[:200])
            if srt.exists():
                text = srt.read_text(encoding="utf-8")
                lines = [l for l in text.splitlines() if l and not l[0].isdigit() and "-->" not in l]
                rep.check("switched off." in text and all(int(k) <= 4 for k in (cd.get("sizes") or {"9": 1}))
                          and not any(l.split()[-1].lower() in ("my", "a", "the", "and", "to", "of") for l in lines if not l.endswith(".")),
                          "captions keep the script's words, 4 units max, no caption ends on 'my'/'a'/'the'", " | ".join(lines)[:200])
        else:
            rep.info("Windows TTS unavailable - captions test skipped")
        ex = await call("flow_generate", {"kit": slug, "stage": "video", "ids": ["B07"]})
        exd = _json(ex)
        rep.check(ex.is_error or exd.get("queued") == 0, "a video whose frame is not approved is refused with a reason", json.dumps(exd)[:160])
    return rep.summary()


if __name__ == "__main__":
    import sys
    sys.path.insert(0, ".")
    from harness import DEFAULT_PROJECT, _resolve_default_project
    # run directly (not through tests/run.py): resolve "auto" to the "FlowPilot API tests" project as the runner does
    project = _resolve_default_project() if DEFAULT_PROJECT == "auto" else DEFAULT_PROJECT
    print(f"Project: {project}")
    asyncio.run(run(project, {}))
