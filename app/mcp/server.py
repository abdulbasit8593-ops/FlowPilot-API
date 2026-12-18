"""The FlowPilot MCP server: 13 tools, resources and prompts (docs/MCP_PLAN.md §4-5).

Mounted by app/main.py at /mcp/ (Streamable HTTP, stateful + SSE so progress
notifications work). Every tool is async (Playwright and the service locks are
loop-affine) and returns one compact JSON text block (structured_output=False:
no duplicated structuredContent, and Claude Code drops images otherwise).
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context, Image
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ImageContent, TextContent, ToolAnnotations

from app.config import CFG
from app.logger import LOG, iso_now_z
from app.mcp import analyze as AN, backend, errors as E, kit as K, media as M, recall as RC, refs as R
from app.mcp.dispatcher import dispatcher
from app.mcp.ledger import TAG_RE, ledger, normalize_prompt, refusal_key

INSTRUCTIONS = """FlowPilot drives Google Flow (video/image generation) for you. The server does the mechanics; you decide prompts, references, models and spending.
Loop: flow_status -> flow_project(action='use'|'create') -> flow_generate(items=[...]) -> flow_wait(...) in a loop until done -> flow_view / flow_annotate / flow_download.
Nothing wakes you: while anything is in flight, keep calling flow_wait (default 90 s each; results carry notices[] of what happened since your last call).
Every error is one object with code, kind, meaning and `next` (what you do: rephrase, change_reference, switch_model, stop_quota, wait_retry, retry_once, human_signin, recover_browser, fix_input, set_allow_paid, give_up...). Follow `next`/`do`; never resubmit a policy-refused prompt unchanged (the server rejects it offline).
The server already retries capacity errors with backoff, verifies lost clicks before any resubmit, relaunches Chrome, re-opens the project and pauses on sign-in / unusual activity (flow_status shows the pause reason). A model's daily cap blocks only that model; the others keep running. Nano Banana Pro's daily cap is different: its items go as Nano Banana 3 (same prompt and settings) until Pro is tried again (queue.pro_fallback; items show model_requested / model_switch).
Ids: items are 'b7.3' refs or your own tags; media are 8-char prefixes; references in flow_generate are a tag, 'tag#2', 'tag@4k' (4K upscale as start frame), a media id/prefix or an absolute file path. A tag still in flight is refused: wait for it, then send the same tag again for the next take (or use a new tag such as '<tag>.r2').
Pictures default to Nano Banana 3, made at Image resolution 2k and Thinking level High (an item may ask image_resolution='1k' / thinking_level='Low'|'Medium'). Free on this plan: every image model (Nano Banana Pro / 2.1 / 2 Lite / 3) and 2K/4K image upscales. 'Veo 3.1 - Lite [Lower Priority]' costs a few credits but the user approved it for routine use: no allow_paid needed. Omni 1.2 Flash (Flow's only Omni since 2026-12-05; 'Omni 1.1 Flash' runs as it) makes 3-15 s and is made at 720p unless an item says resolution='360p': 3 credits a second up to 10 s, 6 a second above (15 s = 60). Anything else needs allow_paid=true with the user's intent.
Whole ads (the flow-animation-skill): one kit per ad. flow_kit(action='new') -> write <kit>/kit.py once (script, cast, DNA, one clip per shot) -> flow_kit(action='validate') -> flow_generate(kit=..., stage='sheet'|'frame'|'end'|'video') -> flow_wait -> the user reviews on http://127.0.0.1:8001/kits/<slug> -> flow_kit(action='status') shows approve/redo marks and notes -> redo = edit kit.py, generate those ids again -> flow_kit(action='collect'). flow_analyze tears a reference ad down (cuts, labelled shot sheets, word-timed transcript -> beat table); flow_captions writes the SRT.
UGC ads (the ugc-studio-skill): a kit with CATEGORY='ugc' has the stages avatar -> line, one Omni take per script line (flow_generate(kit=..., stage='line', allow_paid=True); a first small batch with ids=[...] before the rest, as flow_kit(action='plan') says). flow_kit(action='new', seed='dct1356'|'ugc') starts one; flow_kit(action='check') checks every take's words (flags on the review page); flow_kit(action='think') writes your reasoning on a card; flow_kit(action='collect') names the files, cuts the lead-ins and makes the review cut. Read the reference video first (how the person speaks, looks, holds the camera and moves) - it decides the frames and the delivery, the skill says how. Pictures go into Flow under standard names and prompts pick them with @ (flow_generate does it; flow_kit(action='refs') on its own). Never approve for the user.
Sign-in, unlocking the Chrome profile and Flow's 'unusual activity' (code 49) / 'too much traffic' (code 50) are the user's: on a 49 / 50 the server does what the USER chose in the FlowPilot app (wait for them - the default -, pause N minutes, or refresh and go on), shown in queue.flow_safety with the time left. Relay the `needs_human` sentence; never refresh or resume to skip such a pause - flow_recover(level='resume') only when the user says so. Details: read flowpilot://guide; every error: flowpilot://errors."""

mcp = MCPServer("flowpilot", title="FlowPilot (Google Flow)", instructions=INSTRUCTIONS, version="1.0", log_level="WARNING")

RO = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True)
IDEMP = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True)
DANGER = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=True)

FREE_IMAGE_DEFAULT = "Nano Banana 3"     # since 2026-12-10, at 2k / Thinking level High (settings.with_model_defaults)
FREE_VIDEO_DEFAULT = "Veo 3.1 - Lite [Lower Priority]"   # not free since 2026-10-29: an approved routine model (settings.ROUTINE_MODELS)
_wait_sigs: dict[str, str] = {}          # tag -> last delivered signature (changes_only)
_download_refs: dict[str, dict] = {}     # 'd3' -> {batchId, project, as_frame, items}
_dl_seq = [0]


# ------------------------------------------------------------------ helpers
def J(obj: Any) -> str:
    return json.dumps(_strip(obj), separators=(",", ":"), ensure_ascii=False)


_KEEP_FALSY = ("ok", "ready", "done", "deduped")


def _plain(v):
    """numpy scalars/arrays (from the analyzer) -> plain Python, so json and the empty-check never choke."""
    try:
        import numpy as np
        if isinstance(v, np.generic):
            return v.item()
        if isinstance(v, np.ndarray):
            return v.tolist()
    except ImportError:
        pass
    return v


def _empty(v) -> bool:
    return v is None or v is False or (isinstance(v, (str, list, dict, tuple)) and len(v) == 0)


def _strip(o):
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            v = _plain(v)
            if _empty(v) and k not in _KEEP_FALSY:
                continue
            out[k] = _strip(v)
        return out
    if isinstance(o, (list, tuple)):
        return [_strip(_plain(v)) for v in o]
    return _plain(o)


def fail(err: dict) -> ToolError:
    dispatcher.last_error = err
    return ToolError(J(err))


def _with_notices(d: dict) -> dict:
    n = dispatcher.take_notices()
    if n:
        d["notices"] = n
    return d


def _owner() -> str | None:
    from app.services.accounts import accounts
    return accounts.current_id()


def _project_or_fail(project: str | None, *, need: bool = True) -> str:
    pid, cands = RC.find_project(project, _owner())
    if pid:
        return pid
    if not need:
        return ""
    if project:
        raise fail(E.make("project", "PROJECT_NOT_FOUND", f"No project matches '{project}'.",
                          meaning="Not an id, URL, unique prefix or exact name of a known project.", next_action="fix_input",
                          do="Pick one from flow_recall(what='projects') or create one with flow_project(action='create').",
                          ) | ({"candidates": cands} if cands else {}))
    raise fail(E.make("project", "NO_PROJECT", "No project chosen yet.", meaning="This session has no working project.",
                      next_action="fix_input", do="Call flow_project(action='use', project=...) or flow_project(action='create', name=...)."))


def _act(title: str, what: str = ""):
    """Record the tool call in the API's activity log (dashboard Terminal)."""
    from app.services.activity import activity_log
    act_id = activity_log.start({"method": "MCP", "path": f"/mcp/{title}", "title": f"MCP {title}", "what": what})
    t0 = time.monotonic()

    def done(ok: bool, summary: str = "", error: str | None = None) -> None:
        activity_log.record({"method": "MCP", "path": f"/mcp/{title}", "title": f"MCP {title}", "what": what, "params": {},
                             "status": 200 if ok else 500, "ok": ok, "durationMs": round((time.monotonic() - t0) * 1000),
                             "source": "flow", "summary": summary, "error": error}, act_id)
    return done


def _image(data: bytes, fmt: str = "jpeg") -> ImageContent:
    return Image(data=data, format=fmt).to_image_content()


def _text(s: str) -> TextContent:
    return TextContent(type="text", text=s)


def _blockers() -> list[dict]:
    out = []
    if not backend.browser_running():
        out.append({"kind": "browser", "msg": "Chrome is not running.", "next": "recover_browser",
                    "do": "flow_recover(level='relaunch') - or just call flow_generate: the server relaunches by itself."})
    w = backend.warmup_public()
    p = dispatcher.paused()
    if p:
        human = p["reason"] in ("signed_out", "human", "wrong_account", "ui_changed", "flow49_stop")
        b = {"kind": p["reason"], "msg": f"The queue is paused ({p['reason']}" + (f", {p['for_s']} s left" if p.get("for_s") else "") + ").",
             "next": {"quota": "stop_quota", "signed_out": "human_signin", "human": "pause", "wrong_account": "human_switch_account",
                      "ui_changed": "give_up", "unusual_activity": "pause", "browser": "recover_browser", "flow_down": "wait_retry",
                      "flow49_stop": "pause"}.get(p["reason"], "wait_retry"),
             "needs_human": human or None}
        ev = dispatcher.safety_view() if p["reason"] in ("unusual_activity", "flow49_stop", "human") else None
        if p["reason"] in ("unusual_activity", "flow49_stop") and ev:
            # Flow's 49 / 50: the user's setting in the FlowPilot app decides (2026-10-29) - the plain sentence to relay
            b["msg"] = ev.get("text") or b["msg"]
            b["flow_safety"] = ev
            if ev.get("waits_for_you"):
                b["needs_human"] = True
                b["do"] = ("Tell the user: the queue waits for them. They press Resume in the FlowPilot app when Flow looks normal "
                           "(or ask you to: flow_recover(level='resume')). Do not resume or refresh on your own.")
            elif ev.get("left_s") is not None:
                b["do"] = (f"Wait: the queue goes on by itself in {ev['left_s'] // 60} min {ev['left_s'] % 60} s, as the user set in "
                           f"the FlowPilot app. Do not refresh or resume to skip it.")
            else:
                b["do"] = "Wait: FlowPilot is refreshing its Flow tabs and then goes on by itself (the user's setting)."
        elif p["reason"] == "human" and ev and ev.get("paused"):      # the refresh after a 49 did not bring the page back
            b["flow_safety"] = ev
        out.append(b)
    if w.get("state") == "signed-out" and not p:
        out.append({"kind": "signed_out", "msg": "Google asks for a sign-in in the Chrome window.", "next": "human_signin", "needs_human": True})
    if w.get("state") == "failed":
        out.append({"kind": "warmup", "msg": f"Warm-up failed: {w.get('error')}", "next": "wait_retry"})
    return out


def _tags_of_batch(bid: str) -> list[tuple[str, str]]:
    b = ledger.state["batches"].get(bid)
    if not b:
        return []
    return [(b["project"], t) for t in b["items"]]


def _resolve_item_refs(project: str, refs: list[str]) -> list[tuple[str, str]]:
    out = []
    for r in refs:
        if r.startswith("b") and "." in r:        # b7.3 -> look up by ref
            for tag, s in ledger.project(project)["shots"].items():
                if any(a.get("ref") == r for a in s["attempts"]):
                    out.append((project, tag))
                    break
        elif ledger.shot(project, r):
            out.append((project, r))
    return out


# ------------------------------------------------------------------ 4.1 flow_status
@mcp.tool(structured_output=False, annotations=RO, title="Flow status")
async def flow_status(detail: Literal["brief", "full"] = "brief", project: str | None = None) -> str:
    """Can I work now and what is going on: browser/page health, sign-in, account & credits, free Flow slots, queue, unread results, recent errors, session recall. Pure read."""
    pid = _project_or_fail(project, need=False) or ledger.state.get("current_project")
    health = await backend.gen_tab_health()
    w = backend.warmup_public()
    acc = backend.account()
    sl = backend.slots()
    blockers = _blockers()
    active = ledger.active_attempts(None)
    out: dict[str, Any] = {
        "ready": backend.browser_running() and health.get("state") == "ok" and not blockers,
        "blockers": blockers,
        "browser": health.get("state") if backend.browser_running() else "closed",
        "warmup": w.get("state"),
        "account": {"email": acc.get("email"), "tier": acc.get("tier") or acc.get("tierCode"), "credits": acc.get("credits"),
                    "confirmed": acc.get("confirmed")} if acc.get("email") else None,
        "slots": sl,
        "queue": {**dispatcher.queue_view(), "others": backend.others()},
        "work": {"active": len(active), "done_unread": len(ledger.state["done_unread"])},
        "session": {"last_project": (ledger.state.get("current_project") or "")[:8] or None,
                    "unfinished": len(active)},
    }
    if pid:
        loc = backend.gen_tab_location()
        rec = RC.find_project(pid, None)
        out["project"] = {"id8": pid[:8], "on_tab": loc.get("projectId") == pid, "recall": RC.recall_line(pid)}
        hints = RC.resume_hints(pid)
        if hints:
            out["project"]["resume"] = hints
    if dispatcher.last_error:
        le = dispatcher.last_error
        out["last_error"] = {"code": le.get("code"), "next": le.get("next"), "msg60": (le.get("msg") or "")[:60]}
    if detail == "full":
        out["location"] = backend.gen_tab_location()
        out["warmup_steps"] = [{"key": s["key"], "status": s["status"], "detail": (s.get("detail") or "")[:80]} for s in w.get("steps") or []]
        out["processes"] = backend.processes_counts()
        out["locks"] = backend.busy_report()
        out["safe_to_restart"] = not active and not backend.processes_counts()["uploads"] and not backend.processes_counts()["downloads"]
        out["recent_flow_errors"] = [{"code": e.get("code"), "name": e.get("name"), "msg60": (e.get("message") or "")[:60]} for e in backend.recent_flow_errors(5)]
        out["upscales_in_flight"] = backend.upscales_in_flight()
        out["paths"] = {"dataDir": CFG.dataDir, "mcp": str(CFG.mcp_dir), "screenshots": str(CFG.debug_screenshots_path)}
        try:
            import shutil as _sh
            du = _sh.disk_usage(CFG.dataDir)
            out["disk_free_gb"] = round(du.free / 1e9, 1)
        except Exception:
            pass
    return J(_with_notices(out))


# ------------------------------------------------------------------ 4.2 flow_project
@mcp.tool(structured_output=False, annotations=IDEMP, title="Choose or create the project")
async def flow_project(action: Literal["use", "create"] = "use", project: str | None = None, name: str | None = None,
                       brief: str | None = None, defaults: dict | None = None) -> str:
    """Open a project on the generation tab and make it this session's default (use), or create a new one (create, optional name). Returns a recall line and resume hints when the project was worked on before."""
    done = _act("flow_project", f"{action} {project or name or ''}")
    try:
        if action == "create":
            r = await backend.create_project()
            if not r.get("ok"):
                raise fail(E.from_text(r.get("error"), context="project"))
            pid = r["projectId"]
            created = True
            renamed = None
            if name:
                rr = await backend.rename_project(pid, name)
                renamed = bool(rr.get("ok") and rr.get("verified", True))
            op = await backend.open_project(pid)
        else:
            pid = _project_or_fail(project or ledger.state.get("current_project"))
            created = False
            renamed = None
            op = await backend.open_project(pid)
            if not op.get("ok"):
                e = E.from_text(op.get("error"), context="project", shot=(op.get("screenshot") or {}).get("url"))
                if e["kind"] in ("page", "browser"):
                    rec = await dispatcher._recover_environment(pid, e)
                    op = await backend.open_project(pid) if rec.get("ok") else op
                if not op.get("ok"):
                    raise fail(E.from_text(op.get("error"), context="project") | {"server_did": rec.get("did") if e["kind"] in ("page", "browser") else None})
        ledger.set_current_project(pid)
        lp = ledger.project(pid)
        if brief:
            lp["brief"] = brief
        if defaults:
            lp["defaults"] = {k: v for k, v in defaults.items() if v is not None}
        acc = backend.account()
        if acc.get("confirmed") and acc.get("email") and not lp.get("account_email"):
            lp["account_email"] = acc["email"]
        ledger.save_project(pid)
        rec = RC.find_project(pid, None)
        from app.services.registry import registry
        prec = registry.project_record(pid) or {}
        out = {"ok": True, "project": {"id": pid, "id8": pid[:8], "name": prec.get("name"), "url": f"https://flow.google.com/project/{pid}",
                                       "gens": prec.get("generationCount"), "on_tab": True},
               "created": created or None, "renamed": renamed, "health": (op.get("health") or {}).get("state"),
               "recall": RC.recall_line(pid), "resume": RC.resume_hints(pid) or None}
        done(True, f"{action} {pid[:8]}")
        return J(_with_notices(out))
    except ToolError as te:
        done(False, error=str(te)[:200])
        raise
    except backend.BusyError as err:
        done(False, error=str(err))
        raise fail(E.from_text(str(err)))


# ------------------------------------------------------------------ 4.3 flow_recall
@mcp.tool(structured_output=False, annotations=RO, title="Recall what exists")
async def flow_recall(what: Literal["projects", "history", "media", "shot"] = "history", project: str | None = None,
                      tag: str | None = None, query: str | None = None, type: Literal["image", "video"] | None = None,
                      limit: int = 20, include: list[str] | None = None) -> str:
    """What already exists, from disk first: the account's projects (worked_here flags), a project's generation history (prompts, outcomes, refused prompts, tags), its media list (live from Flow when possible), or one shot's attempts."""
    include = include or []
    if what == "projects":
        return J(_with_notices(RC.projects_digest(_owner(), limit=limit, query=query, worked_only="ledger" in include)))
    pid = _project_or_fail(project or ledger.state.get("current_project"))
    if what == "history":
        return J(_with_notices(RC.history_digest(pid, limit=limit, query=query, type_filter=type, include=include)))
    if what == "shot":
        if not tag or not ledger.shot(pid, tag):
            raise fail(E.make("input", "UNKNOWN_TAG", f"No shot '{tag}' in project {pid[:8]}.", meaning="Unknown tag.", next_action="fix_input"))
        s = ledger.shot(pid, tag)
        atts = []
        for a in s["attempts"]:
            v = dispatcher.item_view(pid, tag, a)
            v["n"] = a.get("n")
            if "prompts" in include:
                v["prompt"] = a.get("prompt")
            if "ids" in include:
                v["generationId"] = a.get("generationId")
                v["mediaIds"] = a.get("mediaIds")
            if a.get("server_did"):
                v["server_did"] = a["server_did"]
            atts.append(v)
        return J(_with_notices({"tag": tag, "kind": s.get("kind"), "approved": [m[:8] for m in s.get("approved") or []],
                                "approved_before": [m[:8] for m in s.get("approved_before") or []] or None,
                                "best": (s.get("best") or "")[:8] or None, "labels": s.get("labels"), "note": s.get("note"), "attempts": atts}))
    # media
    c = await backend.project_contents(pid)
    rows: list[dict] = []
    source = "flow"
    if c.get("ok"):
        for m in backend.media_rows(c):
            if type and m["type"] != type:
                continue
            if query and query.lower() not in (m.get("title") or "").lower() and query.lower() not in (m.get("prompt") or "").lower():
                continue
            r = {"id8": m["mediaId"][:8], "type": m["type"], "src": {"generated": "gen", "upload": "upload", "upscale": "upscale"}[m["source"]],
                 "state": m["state"] if m["state"] != "complete" else None,
                 "title": (m.get("title") or (m.get("prompt") or "")[:40]) or None,
                 "age_m": int((time.time() - (m.get("createdSec") or time.time())) / 60) if m.get("createdSec") else None,
                 "local": bool(backend.local_media(pid, m["mediaId"]))}
            if m.get("upscaleOf"):
                r["upscale_of"] = m["upscaleOf"][:8]
            if m.get("error"):
                r["error"] = {"code": m["error"].get("code"), "name": m["error"].get("name")}
            if "ids" in include:
                r["id"] = m["mediaId"]
            rows.append(r)
    else:
        source = "disk"
        titles = backend.registry_media_titles(pid)
        for mid, title in titles.items():
            if query and query.lower() not in (title or "").lower():
                continue
            rows.append({"id8": mid[:8], "title": title, "local": bool(backend.local_media(pid, mid)), **({"id": mid} if "ids" in include else {})})
    return J(_with_notices({"project": pid[:8], "source": source, "stale": source == "disk" or None, "count": len(rows), "media": rows[:limit],
                            "more": max(0, len(rows) - limit) or None}))


# ------------------------------------------------------------------ 4.4 flow_generate
def _infer_settings(item: dict, defaults: dict, lp_defaults: dict) -> tuple[dict, dict, list[str], list[dict]]:
    """-> (settings for submit_generation, refs, warnings, [error]) """
    from app.engine.settings import (IMAGE_MODELS, OMNI_RESOLUTION, VIDEO_MODELS, canonical_model, image_option_problem, is_omni,
                                     validate_settings, with_model_defaults)
    g = lambda k: item.get(k, defaults.get(k, lp_defaults.get(k)))
    warnings: list[str] = []
    model = canonical_model(g("model")) if g("model") else None
    mode = (g("mode") or "").lower() or None
    start, end, ing = item.get("start") or defaults.get("start"), item.get("end") or defaults.get("end"), item.get("ingredients") or defaults.get("ingredients")
    if model and not mode:
        mode = "image" if model in IMAGE_MODELS else "video" if model in VIDEO_MODELS else None
    if (start or end) and not mode:
        mode = "video"
    if not mode:
        return {}, {}, warnings, [E.make("input", "MODE_REQUIRED", "Give mode ('image'|'video') or a model name for this item.",
                                          meaning="Neither mode nor model was given.", next_action="fix_input")]
    if mode not in ("image", "video"):
        return {}, {}, warnings, [E.make("input", "MODE_REQUIRED", f"mode must be 'image' or 'video' (got {mode!r}).", meaning="Bad mode.", next_action="fix_input")]
    if not model:
        model = FREE_IMAGE_DEFAULT if mode == "image" else FREE_VIDEO_DEFAULT
    settings: dict = {"mode": mode, "modelName": model, "aspectRatio": g("aspect_ratio") or "16:9"}
    q = g("quantity") or 1
    settings["quantity"] = f"x{int(str(q).lower().replace('x', ''))}"
    refs: dict = {}
    if mode == "video":
        if end and not start:
            return {}, {}, warnings, [E.make("input", "END_WITHOUT_START", "An end frame needs a start frame.", meaning="Flow disables the end slot alone.", next_action="fix_input")]
        sub = "ingredients" if (ing and not start) else "frames"
        settings["subMode"] = sub
        secs = g("seconds")
        if sub == "ingredients" and "omni" not in model.lower():
            if secs and str(secs).replace("s", "") != "8":
                warnings.append("Veo ingredients only allow 8 s - using 8s")
            secs = 8
        settings["seconds"] = f"{str(secs or 8).replace('s', '')}s"
        if g("resolution"):
            settings["resolution"] = g("resolution")
        elif is_omni(model):
            # Omni 1.2 has 360p / 720p and Flow keeps whichever was used last (the test project was on 360p, 2026-12-11):
            # ask for 720p, the user's video quality, unless the item names one
            settings["resolution"] = OMNI_RESOLUTION
        if start:
            refs["start"] = start
        if end:
            refs["end"] = end
        if ing and sub == "ingredients":
            lst = list(ing)
            if "omni" not in model.lower() and len(lst) > 3:
                warnings.append(f"Veo uses only 3 ingredients; {len(lst) - 3} dropped")
                lst = lst[:3]
            refs["ingredients"] = lst
        elif ing and sub == "frames":
            warnings.append("ingredients ignored in frames mode (start/end given)")
    else:
        if start or end:
            return {}, {}, warnings, [E.make("input", "REF_MODE_MISMATCH", "start/end frames need mode 'video'.", meaning="Frames belong to video generation.", next_action="fix_input")]
        if ing:
            refs["ingredients"] = list(ing)
        # Nano Banana 3's "Image resolution" / "Thinking level": an item may ask for its own; else 2k and High (the user,
        # 2026-12-10: "we will be nano banana 3 from now on and we will be using 2k with thinking level high")
        # (an item's own value is checked against its model; a batch default applies only where the model has the group)
        for key, names in (("imageResolution", ("image_resolution", "imageResolution")), ("thinkingLevel", ("thinking_level", "thinkingLevel"))):
            own = next((item.get(n) for n in names if item.get(n) not in (None, "")), None)
            shared = next((d.get(n) for d in (defaults, lp_defaults) for n in names if (d or {}).get(n) not in (None, "")), None)
            if own is not None:
                settings[key] = own
            elif shared is not None and not image_option_problem(model, key):
                settings[key] = shared
        settings = with_model_defaults(settings)
    if mode == "video" and any(item.get(n) not in (None, "") for n in ("image_resolution", "imageResolution", "thinking_level", "thinkingLevel")):
        warnings.append("image_resolution / thinking_level are Nano Banana 3 picture settings: ignored for a video")
    v = validate_settings(settings)
    if not v["valid"]:
        field, msg = next(iter(v["errors"].items()))
        return {}, {}, warnings, [E.make("input", "INVALID_SETTINGS", f"{field}: {msg}", meaning="The settings break Flow's rules.", next_action="fix_input",
                                          do="See flowpilot://models for the allowed values.")]
    settings = v["normalized"] | {k: settings[k] for k in settings if k not in v["normalized"]}
    return settings, refs, warnings, []


def _lint_prompt(prompt: str) -> tuple[str, list[str], dict | None]:
    p = (prompt or "").strip()
    warns: list[str] = []
    if not p:
        return p, warns, E.make("input", "PROMPT_REQUIRED", "A prompt is required.", meaning="Empty prompt.", next_action="fix_input")
    if len(p) > 4000:
        return p, warns, E.make("input", "PROMPT_TOO_LONG", f"The prompt is {len(p)} characters; Flow's request capture is limited to 4000.",
                                meaning="Very long prompts cannot be verified after Generate.", next_action="fix_input", do="Shorten the prompt below 2000 characters.")
    if len(p) > 2000:
        warns.append("long prompt (>2000 chars): typing takes a while")
    if "\n" in p:
        warns.append("line breaks become spaces")
        p = re.sub(r"\s*\n\s*", " ", p)
    if re.search(r"(^|\s)@(?!\[)", p):
        warns.append("a bare '@' after a space is dropped by Flow; use @[Name](mediaId) or start/end/ingredients")
    letters = [ch for ch in p if ch.isalpha()]
    if letters and sum(1 for ch in letters if ord(ch) > 0x24F) / len(letters) > 0.5:
        warns.append("Flow only accepts English prompts (code 7)")
    return p, warns, None


@mcp.tool(structured_output=False, annotations=WRITE, title="Generate images or videos")
async def flow_generate(items: list[dict] | None = None, defaults: dict | None = None, project: str | None = None, allow_paid: bool = False,
                        on_policy: Literal["skip", "stop_batch"] = "skip", auto_retry: bool = True, max_parallel: int = 25,
                        priority: Literal["normal", "high"] = "normal", wait_seconds: int = 0, kit: str | None = None,
                        stage: Literal["sheet", "frame", "end", "video", "avatar", "line"] | None = None, ids: list[str] | None = None,
                        ctx: Context | None = None) -> Any:
    """Start one or many generations in one call. items: [{prompt, tag?, mode?, model?, aspect_ratio?, seconds?, quantity?, resolution?, image_resolution?, thinking_level?, start?, end?, ingredients?, allow_paid?, force?}] (1-50); defaults apply to every item. Pictures default to Nano Banana 3 at image_resolution '2k' and thinking_level 'High' (Nano Banana 3's own settings: 1k|2k, Low|Medium|High). start/end/ingredients: tag, 'tag#2', 'tag@4k', media id/prefix or absolute file path. Kit mode: kit='<slug>' (+ stage, ids?) builds the items from the kit instead - prompts, references, model and length come from kit.py and the plan (ids default to every ready id of the stage). A UGC kit's stages are avatar -> line; its lines run on Omni, so they need allow_paid=True. Returns at once with a batch ref; the server queues (at most the user's "max generations at once" in flight on the account - Flow's 25 by default, set in the FlowPilot app), submits, tracks, retries and classifies failures. A tag whose take is still unfinished, or given twice in one batch, is refused (TAG_IN_FLIGHT / DUPLICATE_TAG): send the same tag again after it ends for the next take, or a new tag ('<tag>.r2') for a parallel one. wait_seconds>0 waits like flow_wait afterwards."""
    kit_info: dict | None = None
    kit_rejected: list[dict] = []
    if kit or (not items and (stage or ids) and ledger.state.get("current_kit")):
        k = _kit_loaded(kit)
        if not k.project:
            raise fail(E.make("project", "NO_PROJECT", f"Kit '{k.slug}' has no Flow project.", meaning="The kit is not bound to a project.",
                              next_action="fix_input", do=f"flow_kit(action='use', kit='{k.slug}', project='<id or name>') or flow_kit(action='new', ...)."))
        project = k.project
        try:
            plan = k.plan()
        except Exception as err:  # noqa: BLE001 - a kit.py the server cannot read is the agent's input error, never a traceback
            raise fail(_kit_py_error(k, err))
        if not stage and ids:
            # the stage the given ids belong to: a sheet id -> sheet; a clip id -> the clip stage where one of them is READY.
            # Never a guess: when the ids are approved / in review / in flight everywhere, the agent must say stage= (a deliberate redo)
            fits = [s for s in k.stages if all(cid in k.ids_of(s) for cid in ids)]
            ready_in = [s for s in fits if any(cid in (plan.get("ready") or {}).get(s, []) for cid in ids)]
            if fits and not ready_in:
                states = {cid: {s: k.stage_state(s, cid)["state"] for s in fits} for cid in ids}
                raise fail(E.make("input", "KIT_STAGE", f"None of {ids} is ready in any stage - pass stage= to regenerate on purpose.",
                                  meaning="The ids are approved, awaiting review or in flight in every stage they belong to.", next_action="fix_input",
                                  do=f"flow_generate(kit=..., stage={'|'.join(repr(s) for s in k.stages)}, ids=[...]) for a deliberate new take; flow_kit(action='status') shows the states.") | {"states": states})
            stage = ready_in[0] if ready_in else None
        if not stage:
            stage = next((s for s in k.stages if (plan.get("ready") or {}).get(s)), None)
            if not stage:
                raise fail(E.make("input", "KIT_NOTHING_READY", "No stage of this kit has items ready to generate.", meaning="Everything is approved, in flight or waiting for review.",
                                  next_action="fix_input", do=plan.get("next") or "flow_kit(action='status')") | {"plan": plan})
        chosen = list(ids or (plan.get("ready") or {}).get(stage) or [])
        if not chosen:
            raise fail(E.make("input", "KIT_NOTHING_READY", f"No {stage} is ready in kit '{k.slug}'.", meaning="Dependencies are not approved yet, or everything is done.",
                              next_action="fix_input", do=plan.get("next") or "flow_kit(action='plan')") | {"blocked": (plan.get("blocked") or {}).get(stage), "review": (plan.get("review") or {}).get(stage)})
        items = []
        valid_ids = set(k.ids_of(stage))
        deferred: list[str] = []
        name_errors: dict[str, str] = {}
        if getattr(k, "category", "") == "ugc":
            # every image an item shows Flow goes into the project under its standard name first: the prompts reference
            # them with Flow's own @ menu (@[Tavio_Bottle.jpg]), and lines attach their frames by those uploads
            keys = [key for cid in chosen if cid in valid_ids and k.deps_ok(stage, cid)[0] for key in k.named_keys(stage, cid)]
            if keys:
                try:
                    res = await k.ensure_named(keys, budget_s=100)
                    name_errors = {e["key"]: e["error"] for e in res.get("errors") or []}
                except Exception as err:  # noqa: BLE001 - the browser busy or lost: items whose pictures are named still go
                    name_errors = {key.lstrip("@"): f"{type(err).__name__}: {str(err)[:160]}" for key in keys}
        for cid in chosen:
            if cid not in valid_ids:
                kit_rejected.append({"id": cid, "error": E.make("input", "KIT_ID", f"'{cid}' is not a {stage} id of kit '{k.slug}'.", meaning="Unknown id.", next_action="fix_input")})
                continue
            latest = k._latest(stage, cid)
            if latest and latest.get("status") in K.IN_FLIGHT:
                # never a second take of something still working (a flow_wait timeout or a misread status must not double-submit);
                # the RAW attempt status, because an approved item with a newer take running still reads 'approved' in stage_state
                kit_rejected.append({"id": cid, "error": E.make("busy", "KIT_IN_FLIGHT", f"{cid}: its {stage} take {latest.get('n')} is still {latest.get('status')}.",
                                                                 meaning="A take of this item is already generating.", next_action="wait_retry",
                                                                 do="flow_wait(all=true), then review it on the kit page.", started=False, charged=False)})
                continue
            ok_dep, why = k.deps_ok(stage, cid)
            if not ok_dep:
                kit_rejected.append({"id": cid, "error": E.make("input", "KIT_BLOCKED", f"{cid}: {why}.", meaning="A dependency of this item is not approved yet.", next_action="fix_input",
                                                                 do="Approve it on the kit page or with flow_kit(action='mark', ...), then generate again.", started=False, charged=False)})
                continue
            if len(items) >= 50:
                deferred.append(cid)                 # one batch holds 50 items; the rest is the next call (plan.next says so)
                continue
            try:
                items.append(k.item(stage, cid))
            except K.KitError as err:
                why = "; ".join(f"@{key}: {name_errors[key.lstrip('@')]}" for key in (k.named_keys(stage, cid) if hasattr(k, "named_keys") else [])
                                if key.lstrip("@") in name_errors)
                kit_rejected.append({"id": cid, "error": E.make("input", "KIT_ITEM", str(err) + (f" ({why})" if why else ""),
                                                                 meaning="The kit cannot build this item yet.", next_action="fix_input")})
            except Exception as err:  # noqa: BLE001
                kit_rejected.append({"id": cid, "error": _kit_py_error(k, err)})
        kit_info = {"kit": k.slug, "stage": stage, "ids": [it["tag"] for it in items]}
        if deferred:
            kit_info["deferred"] = deferred
            kit_info["next"] = f"flow_generate(kit='{k.slug}', stage='{stage}') again for the remaining {len(deferred)} id(s)"
        defaults = defaults or {}
        if not items:
            raise fail(E.make("input", "KIT_ITEMS", "No item could be built.", meaning="Every requested id failed to render.", next_action="fix_input") | {"rejected": kit_rejected})
    if not items or len(items) > 50:
        raise fail(E.make("input", "ITEMS", "items must hold 1-50 entries (or give kit=...).", meaning="Bad batch size.", next_action="fix_input"))
    pid = _project_or_fail(project or ledger.state.get("current_project"))
    done = _act("flow_generate", f"{len(items)} item(s) in {pid[:8]}" + (f" (kit {kit_info['kit']} {kit_info['stage']})" if kit_info else ""))
    from app.engine.settings import is_free, is_routine
    defaults = defaults or {}
    lp = ledger.project(pid)
    bid = ledger.next_batch_id()
    rejected: list[dict] = []
    accepted: list[dict] = []
    tags_in_batch: list[str] = []
    attempt_n: dict[str, int] = {}
    # per batch: what the caller asked, up to Flow's own limit; the account-wide "max generations at once" (the user's
    # dashboard setting) is applied by the dispatcher on top (2026-10-29: a fixed 6 here)
    from app.mcp.safety import flow_limit
    cap = max(1, min(int(max_parallel or flow_limit()), flow_limit()))
    for i, raw in enumerate(items, start=1):
        if not isinstance(raw, dict):
            rejected.append({"i": i, "error": E.make("input", "ITEM", "each item must be an object with a prompt", meaning="Bad item.", next_action="fix_input")})
            continue
        prompt, warns, perr = _lint_prompt(str(raw.get("prompt") or ""))
        if perr:
            rejected.append({"i": i, "prompt40": prompt[:40], "error": perr})
            continue
        settings, refs, w2, errs = _infer_settings(raw, defaults, lp.get("defaults") or {})
        warns += w2
        if errs:
            rejected.append({"i": i, "prompt40": prompt[:40], "error": errs[0]})
            continue
        item_paid = bool(raw.get("allow_paid", allow_paid))
        if not is_routine(settings["modelName"]) and not item_paid:
            rejected.append({"i": i, "prompt40": prompt[:40], "error": E.make("paid_guard", "PAID_REFUSED", f"'{settings['modelName']}' costs credits on this plan.",
                                                                                  meaning="A paid model without allow_paid.", next_action="set_allow_paid",
                                                                                  do="Pass allow_paid=true with the user's intent, or use a free model.", started=False, charged=False)})
            continue
        tag = str(raw.get("tag") or f"{bid}.{i}")
        if not TAG_RE.match(tag):
            rejected.append({"i": i, "prompt40": prompt[:40], "error": E.make("input", "BAD_TAG", f"tag '{tag}' must match {TAG_RE.pattern}", meaning="Bad tag.", next_action="fix_input")})
            continue
        # one unfinished take per tag (2026-10-29: a tag sent twice left its first take queued for ever or dropped its
        # finish). A second take is the same tag AFTER this one ends; a parallel one needs its own tag.
        if tag in attempt_n:
            rejected.append({"i": i, "tag": tag, "prompt40": prompt[:40], "error": E.make(
                "input", "DUPLICATE_TAG", f"tag '{tag}' appears twice in this batch.", meaning="One batch holds one take per tag.",
                next_action="fix_input", do=f"Give the second one its own tag (e.g. '{tag}.r2'), or ask for quantity x2 on one item.",
                started=False, charged=False)})
            continue
        busy = ledger.unfinished_attempt(pid, tag)
        if busy:
            waiting = busy.get("status") in ("queued", "blocked")      # not sent to Flow yet
            rejected.append({"i": i, "tag": tag, "prompt40": prompt[:40], "error": E.make(
                "busy", "TAG_IN_FLIGHT", f"tag '{tag}' is still {busy.get('status')} (take {busy.get('n')}).",
                meaning="A take of this tag has not finished yet.", next_action="wait_retry",
                do=f"For a second take: flow_wait(tags=['{tag}']) until it ends, then send it again under the same tag (it becomes "
                   f"take {(busy.get('n') or 0) + 1}). For a parallel take now, use a new tag such as '{tag}.r2'."
                   + (f" It was not sent to Flow yet: to send it differently (e.g. another model), flow_cancel(tags=['{tag}']) first." if waiting else ""),
                dont="Do not cancel a running take just to resend it.", started=False, charged=False)})
            continue
        raw_refs = [refs.get("start"), refs.get("end"), *(refs.get("ingredients") or [])]
        rej = ledger.refused(pid, prompt, [r for r in raw_refs if r], settings["mode"])
        if rej and not raw.get("force"):
            rejected.append({"i": i, "tag": tag, "prompt40": prompt[:40],
                             "error": E.make("policy", rej.get("code") or "FLOW_POLICY", f"Flow refused this exact prompt before ({rej.get('at')}, {rej.get('name')}).",
                                             meaning="Already refused by Flow's filters.", next_action="rephrase",
                                             do="Change the prompt (or pass force=true on the item).", dont="Do not resubmit unchanged.", started=False, charged=False)})
            continue
        attempt = ledger.add_attempt(pid, tag, {"ref": f"{bid}.{i}", "batch": bid, "prompt": prompt, "settings": settings, "refs": refs or None,
                                                 "allow_paid": item_paid or None, "force": bool(raw.get("force")) or None, "mode": settings["mode"],
                                                 "auto_retry": auto_retry, "priority": priority,
                                                 "cost": "free" if is_free(settings["modelName"]) else "credits"})
        tags_in_batch.append(tag)
        attempt_n[tag] = attempt["n"]
        row = dispatcher.item_view(pid, tag, attempt, include_error=False)
        if warns:
            row["warnings"] = warns
        if refs:
            row["refs"] = {k: (v if isinstance(v, str) else v) for k, v in refs.items()}
        accepted.append(row)
    ledger.state["batches"][bid] = {"project": pid, "created": iso_now_z(), "items": tags_in_batch,
                                    "params": {"max_parallel": cap, "on_policy": on_policy, "auto_retry": auto_retry, "allow_paid": allow_paid, "priority": priority}}
    ledger.set_current_project(pid)
    ledger.save_state()
    # videos first (they fill slots within seconds), then images; each in the batch's order (priority='high' keeps it too)
    order = sorted(tags_in_batch, key=lambda t: 0 if (ledger.find_attempt(pid, t, attempt_n[t]) or {}).get("mode") == "video" else 1)
    for t in order:
        dispatcher.enqueue(pid, t, priority, n=attempt_n[t])
    ledger.event(pid, "batch", f"{bid}: {len(accepted)} queued, {len(rejected)} rejected", batch=bid)
    done(True, f"{bid}: {len(accepted)} queued")
    out = {"ok": True, "batch": bid, "project": pid[:8], "queued": len(accepted), "rejected": (rejected + kit_rejected) or None, "items": accepted,
           "slots": backend.slots(), "next": f"flow_wait(batch='{bid}')" if accepted else None}
    if kit_info:
        out["kit"] = kit_info
        try:
            kk = K.Kit(kit_info["kit"])
            kk.event(f"{bid}: {kit_info['stage']} x {len(accepted)} queued")
        except K.KitError:
            pass
    if wait_seconds and accepted:
        return await _wait_impl(batch=bid, timeout_seconds=min(int(wait_seconds), 600), ctx=ctx, _prefix=out)
    return J(_with_notices(out))


# ------------------------------------------------------------------ 4.5 flow_wait
def _sig(v: dict) -> str:
    return f"{v.get('status')}|{v.get('progress')}|{(v.get('error') or {}).get('code')}|{len(v.get('outputs') or [])}"


def _is_terminal(a: dict) -> bool:
    return a.get("status") in ("complete", "partial", "failed", "canceled", "lost", "retried")


@mcp.tool(structured_output=False, annotations=RO, title="Wait for results")
async def flow_wait(batch: str | None = None, tags: list[str] | None = None, items: list[str] | None = None, all: bool = False,
                    timeout_seconds: int = 90, return_when: Literal["all", "any", "change"] = "all", changes_only: bool = True,
                    view: Literal["none", "thumb", "sheet"] = "none", download: str | None = None, recovery: str | None = None,
                    project: str | None = None, ctx: Context | None = None) -> Any:
    """Wait (up to timeout_seconds, default 90; 0 = snapshot) for a batch / tags / items / everything, then return each item's status, outputs and classified error, plus notices. Streams progress while waiting. Also waits for download batches (download='d3') and recoveries (recovery='r2'). No pictures by default; view='thumb' attaches small pictures of newly finished outputs, 'sheet' contact sheets."""
    return await _wait_impl(batch=batch, tags=tags, items=items, all=all, timeout_seconds=timeout_seconds, return_when=return_when,
                            changes_only=changes_only, view=view, download=download, recovery=recovery, project=project, ctx=ctx)


async def _wait_impl(batch=None, tags=None, items=None, all=False, timeout_seconds=90, return_when="all", changes_only=True,
                     view="none", download=None, recovery=None, project=None, ctx=None, _prefix=None) -> Any:
    all_items = bool(all)
    import builtins
    all = builtins.all          # the parameter shadows the builtin used below
    t0 = time.monotonic()
    timeout = max(0, min(int(timeout_seconds), 600))
    if timeout > 110:
        LOG.warn("flow_wait longer than 110 s may be backgrounded by Claude Code after 2 minutes.")
    # ---- recoveries / downloads
    if recovery:
        rec = dispatcher.recoveries.get(recovery)
        if not rec:
            raise fail(E.make("input", "UNKNOWN_REF", f"No recovery '{recovery}'.", meaning="Unknown recovery ref.", next_action="fix_input"))
        while rec["status"] == "running" and time.monotonic() - t0 < timeout:
            await asyncio.sleep(1)
        return J(_with_notices({"recovery": recovery, **rec, "pending": rec["status"] == "running" or None}))
    if download:
        return J(_with_notices(await _download_view(download, timeout, ctx)))
    pid = _project_or_fail(project or ledger.state.get("current_project"), need=False)
    targets: list[tuple[str, str]] = []
    if batch:
        targets = _tags_of_batch(batch)
        if not targets:
            raise fail(E.make("input", "UNKNOWN_REF", f"No batch '{batch}'.", meaning="Unknown batch ref.", next_action="fix_input"))
    if tags and pid:
        targets += [(pid, t) for t in tags if ledger.shot(pid, t)]
    if items and pid:
        targets += _resolve_item_refs(pid, items)
    if all_items or not (batch or tags or items):
        acts = {(p, t) for p, t, _ in ledger.active_attempts(pid if (pid and not all_items) else None)}
        unread = {(p, t) for p in ([pid] if pid and not all_items else ledger.known_projects()) for t in ledger.state["done_unread"] if ledger.shot(p, t)}
        targets += sorted(acts | unread)
    targets = list(dict.fromkeys(targets))
    start_version = dispatcher.version
    terminal_at_start = {t for t in targets if _is_terminal(ledger.find_attempt(*t) or {})}
    last_progress = 0.0

    def rows() -> list[dict]:
        out = []
        for p, t in targets:
            a = ledger.find_attempt(p, t)
            if a:
                out.append(dispatcher.item_view(p, t, a))
        return out

    def finished() -> bool:
        cur = [ledger.find_attempt(*t) or {} for t in targets]
        if not cur:
            return True
        if return_when == "all":
            return all(_is_terminal(a) or a.get("status") == "blocked" for a in cur)
        if return_when == "any":
            return any(_is_terminal(ledger.find_attempt(*t) or {}) and t not in terminal_at_start for t in targets) or \
                all(_is_terminal(a) for a in cur)
        return dispatcher.version != start_version

    while timeout and not finished() and time.monotonic() - t0 < timeout:
        async with dispatcher.cond:
            try:
                await asyncio.wait_for(dispatcher.cond.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass
        if ctx:
            elapsed = time.monotonic() - t0
            if elapsed - last_progress >= 5:
                last_progress = elapsed
                counts = _counts(rows())
                sl = backend.slots()
                try:
                    await ctx.report_progress(elapsed, None, f"{batch or 'items'}: {counts.get('complete', 0)}/{len(targets)} done · "
                                                              f"{counts.get('generating', 0)} generating · {counts.get('queued', 0)} queued · slots {sl['in_flight']}/{sl['max']}")
                except Exception:
                    pass
    all_rows = rows()
    delivered = all_rows
    if changes_only:
        delivered = [v for v in all_rows if _wait_sigs.get(f"{v.get('tag') or v.get('ref')}") != _sig(v)]
    for v in all_rows:
        _wait_sigs[f"{v.get('tag') or v.get('ref')}"] = _sig(v)
    ledger.take_done_unread([t for _, t in targets])
    counts = _counts(all_rows)
    out: dict[str, Any] = dict(_prefix or {})
    out.update({"batch": batch, "done": bool(targets) and all(_is_terminal(ledger.find_attempt(*t) or {}) for t in targets),
                "counts": counts, "items": delivered, "unchanged": len(all_rows) - len(delivered) or None,
                "blockers": _blockers() or None, "credits": backend.account().get("credits"), "elapsed_s": int(time.monotonic() - t0),
                "queue": dispatcher.queue_view()})
    if not out["done"] and targets:
        out["next"] = f"flow_wait(batch='{batch}')" if batch else "flow_wait(all=true)"
    elif targets and any(v.get("outputs") for v in all_rows):
        out["next"] = f"flow_view(targets=[...]) / flow_download(targets=[...], quality='4k')"
    out = _with_notices(out)
    content: list = [_text(J(out))]
    if view != "none":
        shown = 0
        for v in delivered:
            if shown >= 8 or not v.get("outputs"):
                continue
            tag = v.get("tag") or v.get("ref")
            for o in v["outputs"]:
                if shown >= 8:
                    break
                for p, t in targets:
                    a = ledger.find_attempt(p, t)
                    if a and (a.get("ref") == v.get("ref")) and tag == (t if t != a.get("ref") else a.get("ref")):
                        full = next((x.get("mediaId") for x in a.get("outputs") or [] if (x.get("mediaId") or "")[:8] == o["id8"]), None)
                        if not full:
                            break
                        try:
                            if view == "sheet" and (a.get("mode") == "video"):
                                r = await backend.ensure_local_media(p, full, allow_browser=False)
                                if r.get("ok"):
                                    sh = await M.contact_sheets(Path(r["path"]), 6)
                                    content.append(_text(f"{tag} · {o['id8']} · sheet {sh['grid']} · frames at {', '.join(f'{x:.1f}' for x in sh['timestamps'])} s"))
                                    content.append(_image(sh["sheets"][0]["bytes"]))
                                    shown += 1
                            else:
                                b = await backend.thumb_bytes(p, full, "s256")
                                if b:
                                    content.append(_text(f"{tag} · {o['id8']} · thumb"))
                                    content.append(_image(b, "jpeg" if b[:3] == b"\xff\xd8\xff" else "png"))
                                    shown += 1
                        except Exception as err:
                            content.append(_text(f"{tag} · {o['id8']} · preview unavailable: {str(err)[:80]}"))
                        break
    return content if len(content) > 1 else J(out)


def _counts(rows: list[dict]) -> dict:
    c: dict[str, int] = {}
    for v in rows:
        c[v.get("status") or "?"] = c.get(v.get("status") or "?", 0) + 1
    return c


async def _download_view(dref: str, timeout: float, ctx) -> dict:
    d = _download_refs.get(dref)
    if not d:
        raise fail(E.make("input", "UNKNOWN_REF", f"No download batch '{dref}'.", meaning="Unknown download ref.", next_action="fix_input"))
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        b = backend.download_batch(d["batchId"])
        if not b or b.get("status") == "done":
            break
        if ctx:
            try:
                await ctx.report_progress(time.monotonic() - t0, None, f"{dref}: {b['counts']}")
            except Exception:
                pass
        await asyncio.sleep(2)
    return await _finish_download(dref)


# ------------------------------------------------------------------ 4.6 flow_view
async def _target_media(pid: str, target: str) -> list[dict]:
    """-> [{mediaId, label, type}]"""
    out = []
    t = target.strip()
    if t.lower().startswith("error:"):
        return [{"error_ref": t[6:]}]
    if t == "screen":
        return [{"screen": True}]
    if Path(t).is_absolute() or (len(t) > 2 and t[1] == ":"):
        return [{"path": t, "label": Path(t).name}]
    # ref b7.3
    for tag, s in ledger.project(pid)["shots"].items():
        if any(a.get("ref") == t for a in s["attempts"]) or tag == t:
            outs = ledger.outputs_of(pid, tag)
            best = ledger.best_output(pid, tag)
            chosen = ([best] if best else []) if t == tag and len(outs) > 4 else outs[:4]
            kind = s.get("kind")
            return [{"mediaId": o["mediaId"], "label": f"{tag}#{o.get('attempt', '')}", "type": kind} for o in chosen if o.get("mediaId")]
    m = R.TAG_REF_RE.match(t)
    if m and m.group(2):
        outs = ledger.outputs_of(pid, m.group(1))
        n = int(m.group(2))
        if 0 < n <= len(outs):
            return [{"mediaId": outs[n - 1]["mediaId"], "label": t, "type": (ledger.shot(pid, m.group(1)) or {}).get("kind")}]
    try:
        mid = await R.resolve_media_prefix(pid, t)
        return [{"mediaId": mid, "label": mid[:8]}]
    except R.RefError as e:
        return [{"bad": str(e)}]


async def _media_type(pid: str, mid: str, hint: str | None) -> str:
    if hint in ("image", "video"):
        return hint
    p = backend.local_media(pid, mid)
    if p:
        return "video" if p.suffix.lower() in (".mp4", ".webm") else "image"
    from app.services.flow_rpc import STORE
    rec = STORE.record(pid, mid)
    if rec:
        return "video" if rec.get("isVideo") else "image"
    c = await backend.project_contents(pid)
    for m in (c.get("media") or []):
        if m["mediaId"] == mid:
            return "video" if m.get("isVideo") else "image"
    return "image"


@mcp.tool(structured_output=False, annotations=RO, title="View results")
async def flow_view(targets: list[str] | None = None, latest: int = 0, layout: Literal["auto", "sheet", "frames", "first_last", "thumb", "image"] = "auto",
                    frames_per_5s: int = 6, max_px: int | None = None, limit: int = 6, audio: bool = True, project: str | None = None,
                    wait_seconds: int = 60, crop: Literal["none", "4:5"] = "none", at: list[float] | None = None) -> list:
    """Look at outputs: images downscaled; videos as ONE contact sheet of evenly spaced frames (6 per 5 s), or frames/first_last, or at=[seconds...] for exact moments. targets: tags, 'tag#n', 'b7.3', media ids/prefixes, file paths, 'screen' (the generation tab), 'error:<tag>' (its failure screenshot). latest=N: the last N finished outputs of the project. crop='4:5' shows images centre-cropped to 4:5 (the safe-area check for feeds)."""
    pid = _project_or_fail(project or ledger.state.get("current_project"))
    t0 = time.monotonic()
    want: list[dict] = []
    for t in targets or []:
        want += await _target_media(pid, t)
    if latest:
        c = await backend.project_contents(pid)
        rows = [m for m in backend.media_rows(c) if m["state"] == "complete" and m["source"] == "generated"] if c.get("ok") else []
        want += [{"mediaId": m["mediaId"], "label": m["mediaId"][:8], "type": m["type"]} for m in rows[:latest]]
    if not want:
        raise fail(E.make("input", "NO_TARGETS", "Give targets=[...] or latest=N.", meaning="Nothing to view.", next_action="fix_input"))
    content: list = []
    shown, skipped, tokens = 0, [], 0
    budget = 12000
    for w in want[:max(1, min(limit, 12))]:
        if tokens > budget:
            skipped.append({"ref": w.get("label") or w.get("mediaId", "")[:8], "why": "token budget reached - call again"})
            continue
        if time.monotonic() - t0 > wait_seconds:
            skipped.append({"ref": w.get("label") or w.get("mediaId", "")[:8], "why": "time box reached - call again"})
            continue
        try:
            if w.get("bad"):
                skipped.append({"ref": w.get("bad")[:60], "why": "not found"})
                continue
            if w.get("screen"):
                png = await backend.screenshot_png()
                if not png:
                    skipped.append({"ref": "screen", "why": "browser not running"})
                    continue
                tmp = CFG.mcp_dir / "previews" / "screen.png"
                tmp.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_bytes(png)
                img = await M.image_jpeg(tmp, max_px or 1024)
                loc = backend.gen_tab_location()
                content += [_text(f"screen · {loc.get('label')} {loc.get('projectId', '')[:8] if loc.get('projectId') else ''} · {img['w']}x{img['h']}"), _image(img["bytes"])]
                tokens += M.tokens_est(img["w"], img["h"]); shown += 1
                continue
            if w.get("error_ref"):
                a = ledger.find_attempt(pid, w["error_ref"]) or {}
                shot = (a.get("error") or {}).get("shot") or a.get("shot")
                if not shot:
                    skipped.append({"ref": w["error_ref"], "why": "no failure screenshot recorded"})
                    continue
                p = CFG.debug_screenshots_path / Path(shot).name
                if not p.exists():
                    skipped.append({"ref": w["error_ref"], "why": "screenshot file missing"})
                    continue
                img = await M.image_jpeg(p, max_px or 1024)
                content += [_text(f"error:{w['error_ref']} · {Path(shot).name} · {img['w']}x{img['h']}"), _image(img["bytes"])]
                tokens += M.tokens_est(img["w"], img["h"]); shown += 1
                continue
            path: Path | None
            kind: str
            label = w.get("label") or (w.get("mediaId") or "")[:8]
            if w.get("path"):
                path, kind = Path(w["path"]), ("video" if Path(w["path"]).suffix.lower() in (".mp4", ".webm", ".mov") else "image")
            else:
                mid = w["mediaId"]
                kind = await _media_type(pid, mid, w.get("type"))
                if layout == "thumb" or (kind == "image" and layout == "auto" and False):
                    b = await backend.thumb_bytes(pid, mid, "s256")
                    if b:
                        content += [_text(f"{label} · {kind} · thumb"), _image(b, "jpeg" if b[:3] == b"\xff\xd8\xff" else "png")]
                        tokens += 100; shown += 1
                        continue
                r = await backend.ensure_local_media(pid, mid, allow_browser=False)
                if not r.get("ok"):
                    skipped.append({"ref": label, "why": "not fetchable yet: " + str(r.get("error"))[:80], "next": "flow_wait(..., view='sheet') or retry in a minute"})
                    continue
                path = Path(r["path"])
            if kind == "video":
                if at:
                    info = await M.probe(path)
                    ts = [max(0.0, min(float(t), max(0.0, info["duration"] - 0.05))) for t in at[:12]]
                    frs = await M.frames(path, ts, max_px or 768)
                    content.append(_text(f"{label} · video {info['duration']:.1f} s · {len(frs)} frame(s) at the given times · {path}"))
                    for f in frs:
                        content += [_text(f"{label} @ {f['t']:.2f} s"), _image(f["bytes"])]
                        tokens += M.tokens_est(f["w"], f["h"])
                    shown += 1
                elif layout in ("auto", "sheet", "thumb"):
                    sh = await M.contact_sheets(path, max(1, min(frames_per_5s, 10)))
                    extra = ""
                    if audio:
                        au = await M.audio_summary(path)
                        extra = f" · audio: {'yes, %.0f dB mean' % au['mean_db'] if au.get('audio') else 'none'}"
                    for si, s in enumerate(sh["sheets"]):
                        content.append(_text(f"{label} · video {sh['info']['duration']:.1f} s {sh['info']['width']}x{sh['info']['height']} · sheet {si + 1}/{len(sh['sheets'])} "
                                             f"{sh['grid']} tiles {sh['tile'][0]}x{sh['tile'][1]} · frames at {', '.join(f'{x:.1f}' for x in s['frames'])} s{extra} · {path}"))
                        content.append(_image(s["bytes"]))
                        tokens += M.tokens_est(s["w"], s["h"])
                    shown += 1
                else:
                    info = await M.probe(path)
                    ts = [0.3, max(0.3, info["duration"] - 0.4)] if layout == "first_last" else M.timestamps(info["duration"], M.frame_count(info["duration"], frames_per_5s))
                    frs = await M.frames(path, ts, max_px or 768)
                    content.append(_text(f"{label} · video {info['duration']:.1f} s · {len(frs)} frame(s) · {path}"))
                    for f in frs:
                        content += [_text(f"{label} @ {f['t']:.1f} s"), _image(f["bytes"])]
                        tokens += M.tokens_est(f["w"], f["h"])
                    shown += 1
            else:
                img = await M.image_jpeg(path, max_px or 768, crop45=(crop == "4:5"))
                content += [_text(f"{label} · image {img['w']}x{img['h']}{' · 4:5 centre crop' if crop == '4:5' else ''} · {path}"), _image(img["bytes"])]
                tokens += M.tokens_est(img["w"], img["h"]); shown += 1
        except M.MediaToolError as err:
            skipped.append({"ref": w.get("label") or "?", "why": f"media tool: {str(err)[:100]}"})
        except Exception as err:
            skipped.append({"ref": w.get("label") or "?", "why": str(err)[:100]})
    content.append(_text(J(_with_notices({"shown": shown, "skipped": skipped or None, "tokens_est": tokens,
                                           "more": max(0, len(want) - max(1, min(limit, 12))) or None}))))
    return content


# ------------------------------------------------------------------ 4.7 flow_download
async def _finish_download(dref: str) -> dict:
    d = _download_refs[dref]
    b = backend.download_batch(d["batchId"])
    files, failed, pending = [], [], 0
    for it in (b or {}).get("items") or []:
        label = d["labels"].get(it["mediaId"], it["mediaId"][:8])
        if it["status"] == "done":
            row = {"ref": label, "id8": it["mediaId"][:8], "quality": it["quality"], "path": it["path"], "bytes": it.get("bytes"),
                   "upscaled_media8": (it.get("upscaledMediaId") or "")[:8] or None}
            if d.get("as_frame") and it["path"]:
                up = await R.upload_once(d["project"], Path(it["path"]))
                if up.get("ok"):
                    row["frame_media8"] = up["mediaId"][:8]
                    row["frame_media"] = up["mediaId"]
                    row["deduped"] = up.get("deduped") or None
                else:
                    row["frame_error"] = up["error"]
            if it.get("upscaledMediaId"):
                ledger.remember_asset(d["project"], it["upscaledMediaId"], sha256=None, title=it.get("filename"), path=it["path"], kind="4k",
                                      sourceMediaId=it["mediaId"])
            if d.get("dest") and it["path"]:
                try:
                    import shutil
                    Path(d["dest"]).mkdir(parents=True, exist_ok=True)
                    shutil.copy2(it["path"], Path(d["dest"]) / Path(it["path"]).name)
                    row["copied_to"] = str(Path(d["dest"]) / Path(it["path"]).name)
                except Exception as err:
                    row["copy_error"] = str(err)[:80]
            files.append(row)
        elif it["status"] == "failed":
            failed.append({"ref": label, "error": E.from_text(it.get("error"), context="download", flow_error=it.get("flowError"),
                                                                shot=(it.get("screenshot") or {}).get("url"))})
        else:
            pending += 1
    out = {"download": dref, "files": files, "failed": failed or None, "pending": pending or None,
           "next": f"flow_wait(download='{dref}')" if pending else None}
    return out


@mcp.tool(structured_output=False, annotations=IDEMP, title="Download files")
async def flow_download(targets: list[str], quality: Literal["original", "2k", "4k", "720p", "1080p"] = "original", as_frame: bool = False,
                        dest: str | None = None, allow_paid: bool = False, wait_seconds: int = 110, project: str | None = None,
                        browser_fallback: bool = False, ctx: Context | None = None) -> str:
    """Files on disk at a quality: 'original' (archive copy), '2k'/'4k' images (Flow's upscale, several in parallel), '720p'/'1080p' videos (Flow's menu). as_frame=true re-uploads a 2K/4K image into the project and returns its media id for use as a start frame. 4K video costs credits (allow_paid)."""
    pid = _project_or_fail(project or ledger.state.get("current_project"))
    done = _act("flow_download", f"{len(targets)} x {quality}")
    want: list[dict] = []
    for t in targets:
        want += [w for w in await _target_media(pid, t) if w.get("mediaId")]
    if not want:
        done(False, error="no media")
        raise fail(E.make("input", "NO_TARGETS", "No media found for these targets.", meaning="Nothing to download.", next_action="fix_input"))
    labels = {w["mediaId"]: w.get("label") or w["mediaId"][:8] for w in want}
    t0 = time.monotonic()
    if quality in ("2k", "4k"):
        ids = []
        reused = []
        c = await backend.project_contents(pid)
        rows = backend.media_rows(c) if c.get("ok") else []
        for w in want:
            kind = await _media_type(pid, w["mediaId"], w.get("type"))
            if kind == "video":
                if not allow_paid:
                    reused.append({"ref": labels[w["mediaId"]], "error": E.make("paid_guard", "PAID_REFUSED", "4K video upscales cost credits on Google Flow (50).",
                                                                               meaning="Paid download without allow_paid.", next_action="set_allow_paid", started=False, charged=False)})
                    continue
            # reuse an existing upscale copy
            ex = next((m for m in rows if (m.get("upscaleOf") or "") == w["mediaId"] and m["state"] == "complete"), None)
            prior = next((a for mid, a in ledger.project(pid)["assets"].items() if a.get("kind") == "4k" and a.get("sourceMediaId") == w["mediaId"] and a.get("path") and Path(a["path"]).exists()), None)
            if prior and quality == "4k":
                row = {"ref": labels[w["mediaId"]], "id8": w["mediaId"][:8], "quality": quality, "path": prior["path"], "reused": True,
                       "upscaled_media8": (ex or {}).get("mediaId", "")[:8] or None}
                if as_frame:
                    up = await R.upload_once(pid, Path(prior["path"]))
                    if up.get("ok"):
                        row["frame_media8"], row["frame_media"], row["deduped"] = up["mediaId"][:8], up["mediaId"], up.get("deduped") or None
                    else:
                        row["frame_error"] = up["error"]
                reused.append(row)
                continue
            ids.append(w["mediaId"])
        _dl_seq[0] += 1
        dref = f"d{_dl_seq[0]}"
        out: dict = {"download": dref, "files": [r for r in reused if "path" in r], "failed": [r for r in reused if "error" in r] or None}
        if ids:
            b = backend.start_download_jobs(pid, ids, quality, 6, allow_paid)
            _download_refs[dref] = {"batchId": b.batchId, "project": pid, "as_frame": as_frame, "dest": dest, "labels": labels}
            res = await _download_view(dref, wait_seconds, ctx)
            out["files"] += res.get("files") or []
            out["failed"] = (out.get("failed") or []) + (res.get("failed") or []) or None
            out["pending"], out["next"] = res.get("pending"), res.get("next")
        done(True, f"{quality} x {len(ids)}")
        return J(_with_notices(out | {"elapsed_s": int(time.monotonic() - t0)}))
    files, failed = [], []
    for w in want:
        if time.monotonic() - t0 > wait_seconds:
            failed.append({"ref": labels[w["mediaId"]], "error": E.make("busy", "TIME_BOX", "time box reached", meaning="Not enough time in this call.", next_action="retry_later")})
            continue
        if quality == "original":
            # Flow's signed URLs only (GetMedia, then one project-wide read): never the grid unless asked -
            # scrolling the scan tab to each tile was slow and brought code 50 (2026-10-24 rebuild)
            r = await backend.ensure_local_media(pid, w["mediaId"], allow_browser=browser_fallback)
            if r.get("ok"):
                row = {"ref": labels[w["mediaId"]], "id8": w["mediaId"][:8], "quality": "original", "path": r["path"], "source": r.get("source")}
                if dest:
                    try:
                        import shutil
                        Path(dest).mkdir(parents=True, exist_ok=True)
                        target = Path(dest) / f"{labels[w['mediaId']].replace('#', '_')}{Path(r['path']).suffix}"
                        shutil.copy2(r["path"], target)
                        row["copied_to"] = str(target)
                    except Exception as err:
                        row["copy_error"] = str(err)[:80]
                files.append(row)
            else:
                failed.append({"ref": labels[w["mediaId"]], "error": E.from_text(r.get("error"), context="download")})
        else:
            r = await backend.download_quality(pid, w["mediaId"], quality, allow_paid)
            if r.get("ok"):
                files.append({"ref": labels[w["mediaId"]], "id8": w["mediaId"][:8], "quality": quality, "path": r.get("path"), "bytes": r.get("bytes"), "chosen": r.get("chosen")})
            else:
                e = E.from_text(r.get("error"), context="download", shot=(r.get("screenshot") or {}).get("url"))
                if r.get("options"):
                    e["offered"] = [o if isinstance(o, str) else o.get("text") for o in r["options"]]
                failed.append({"ref": labels[w["mediaId"]], "error": e})
    done(True, f"{quality} x {len(files)}")
    return J(_with_notices({"files": files, "failed": failed or None, "elapsed_s": int(time.monotonic() - t0)}))


# ------------------------------------------------------------------ 4.8 flow_upload
@mcp.tool(structured_output=False, annotations=IDEMP, title="Upload images")
async def flow_upload(files: list[str], project: str | None = None, tag: str | None = None, wait_seconds: int = 110,
                      names: list[str] | None = None) -> str:
    """Upload local images (absolute paths, 1-10) into the project as media ids, de-duplicated by content hash; a refused image is remembered and never re-sent. tag= registers the upload as a shot so start/end/ingredients can name it. names= one standard file name per file (DCT1376_H1-1_start.jpg): the picture goes into Flow under that name, never as an unnamed ref_<hash> upload."""
    pid = _project_or_fail(project or ledger.state.get("current_project"))
    if not files or len(files) > 10:
        raise fail(E.make("input", "FILES", "files must hold 1-10 absolute paths.", meaning="Bad list.", next_action="fix_input"))
    if names is not None and len(names) != len(files):
        raise fail(E.make("input", "NAMES", "names must hold one file name per file.", meaning="Bad list.", next_action="fix_input"))
    done = _act("flow_upload", f"{len(files)} file(s)")
    t0 = time.monotonic()
    uploaded, failed = [], []
    if names and len(files) > 1:                       # several named files: one pick of Flow's chooser, tracked together
        rs = await R.upload_named_many(pid, [(Path(f), n) for f, n in zip(files, names)], tag=tag,
                                       timeout_s=max(60, wait_seconds - 20))
        for f, r in zip(files, rs):
            if r.get("ok"):
                uploaded.append({"path": f, "media8": r["mediaId"][:8], "media": r["mediaId"], "deduped": r.get("deduped") or None,
                                 "name": r.get("name")})
            else:
                failed.append({"path": f, "error": r["error"]})
        done(bool(uploaded), f"{len(uploaded)} uploaded")
        return J(_with_notices({"uploaded": uploaded, "failed": failed or None, "elapsed_s": int(time.monotonic() - t0)}))
    # every file at once (2026-10-29): the hand-overs to Flow's file chooser still take turns per tab, the waits for
    # Flow's answers overlap (at most the user's "uploads at once", app/mcp/safety.py)
    rs = await asyncio.gather(*(R.upload_once(pid, Path(f), tag=tag, timeout_s=max(10.0, wait_seconds - 5.0),
                                              name=names[i] if names else None) for i, f in enumerate(files)),
                              return_exceptions=True)
    for f, r in zip(files, rs):
        if isinstance(r, BaseException):
            failed.append({"path": f, "error": E.from_text(f"{type(r).__name__}: {str(r)[:160]}", context="upload")})
            continue
        if r.get("ok"):
            row = {"path": f, "media8": r["mediaId"][:8], "media": r["mediaId"], "deduped": r.get("deduped") or None,
                   "name": r.get("name")}
            if tag:
                s = ledger.new_shot(pid, tag, "upload")
                a = ledger.add_attempt(pid, tag, {"ref": tag, "prompt": f"upload {Path(f).name}", "status": "complete", "mode": "upload",
                                                  "outputs": [{"mediaId": r["mediaId"], "state": "complete"}], "settings": {}})
                a["completedAt"] = iso_now_z()
                ledger.save_project(pid)
            uploaded.append(row)
        else:
            failed.append({"path": f, "error": r["error"]})
    done(bool(uploaded), f"{len(uploaded)} uploaded")
    return J(_with_notices({"uploaded": uploaded, "failed": failed or None, "elapsed_s": int(time.monotonic() - t0)}))


# ------------------------------------------------------------------ 4.9 flow_annotate
@mcp.tool(structured_output=False, annotations=IDEMP, title="Annotate results")
async def flow_annotate(target: str | None = None, approve: list[str] | None = None, reject: list[str] | None = None, best: str | None = None,
                        labels: list[str] | None = None, note: str | None = None, adopt: list[str] | None = None, brief: str | None = None,
                        rename_tag: str | None = None, project: str | None = None) -> str:
    """Memory that outlives the session: approve/reject outputs (media prefixes or 'tag#n'), pick the best, label/note a shot, adopt media made outside the MCP, or set the project brief."""
    pid = _project_or_fail(project or ledger.state.get("current_project"))
    lp = ledger.project(pid)
    out: dict = {"ok": True}
    if brief is not None:
        lp["brief"] = brief
        out["brief"] = brief[:80]
    if target:
        tag = target
        for t, s in lp["shots"].items():
            if any(a.get("ref") == target for a in s["attempts"]):
                tag = t
        s = lp["shots"].get(tag)
        if not s and adopt:
            s = ledger.new_shot(pid, tag, "adopted")
            ledger.add_attempt(pid, tag, {"ref": tag, "prompt": note or "adopted media", "status": "complete", "mode": "adopted", "outputs": [], "settings": {}})
        if not s:
            raise fail(E.make("input", "UNKNOWN_TAG", f"No shot '{target}'.", meaning="Unknown tag/ref.", next_action="fix_input"))
        outs = ledger.outputs_of(pid, tag)

        async def ids_for(vals: list[str]) -> list[str]:
            res = []
            for v in vals:
                m = R.TAG_REF_RE.match(v)
                if m and m.group(2) and m.group(1) == tag and int(m.group(2)) <= len(outs):
                    res.append(outs[int(m.group(2)) - 1]["mediaId"])
                else:
                    try:
                        res.append(await R.resolve_media_prefix(pid, v))
                    except R.RefError:
                        pass
            return res
        if adopt:
            mids = await ids_for(adopt)
            a = s["attempts"][-1]
            a.setdefault("outputs", [])
            for mid in mids:
                if not any(o.get("mediaId") == mid for o in a["outputs"]):
                    a["outputs"].append({"mediaId": mid, "state": "complete"})
            a["status"] = "complete"
            out["adopted"] = [m[:8] for m in mids]
        if approve:
            mids = await ids_for(approve)
            s["approved"] = list(dict.fromkeys((s.get("approved") or []) + mids))
            out["approved"] = [m[:8] for m in s["approved"]]
        if reject:
            mids = await ids_for(reject)
            s["rejected"] = list(dict.fromkeys((s.get("rejected") or []) + mids))
            s["approved"] = [m for m in s.get("approved") or [] if m not in mids]
            out["rejected"] = [m[:8] for m in mids]
        if best:
            mids = await ids_for([best])
            if mids:
                s["best"] = mids[0]
                out["best"] = mids[0][:8]
        if labels is not None:
            s["labels"] = labels
            out["labels"] = labels
        if note is not None:
            s["note"] = note
            out["note"] = note[:80]
        if rename_tag:
            if rename_tag in lp["shots"]:
                raise fail(E.make("input", "TAG_EXISTS", f"'{rename_tag}' exists.", meaning="Tag collision.", next_action="fix_input"))
            lp["shots"][rename_tag] = lp["shots"].pop(tag)
            lp["shots"][rename_tag]["tag"] = rename_tag
            out["tag"] = rename_tag
        else:
            out["tag"] = tag
        s["updatedAt"] = iso_now_z()
    ledger.save_project(pid)
    ledger.event(pid, "annotate", f"{target or 'project'}: {', '.join(k for k in out if k != 'ok')}")
    return J(_with_notices(out))


# ------------------------------------------------------------------ 4.10 flow_cancel
@mcp.tool(structured_output=False, annotations=IDEMP, title="Cancel queued work")
async def flow_cancel(batch: str | None = None, tags: list[str] | None = None, all: bool = False, forget_running: bool = False,
                      project: str | None = None) -> str:
    """Drop queued items (not yet submitted). forget_running=true also stops tracking running ones and frees their Flow slots - Flow keeps generating them; the outputs still appear in flow_recall(what='media')."""
    pid = _project_or_fail(project or ledger.state.get("current_project"))
    if not (batch or tags or all):
        raise fail(E.make("input", "NOTHING", "Give batch, tags or all=true.", meaning="Nothing selected.", next_action="fix_input"))
    r = dispatcher.cancel(pid, None if all else tags, batch if not all else None)
    forgotten = dispatcher.forget_running(pid, None if all else tags, batch if not all else None) if forget_running else 0
    return J(_with_notices({**r, "forgotten_running": forgotten or None, "still_running": len(dispatcher.running),
                            "note": "Flow keeps generating forgotten items; they show up in flow_recall(what='media')." if forgotten else None}))


# ------------------------------------------------------------------ 4.11 flow_recover
@mcp.tool(structured_output=False, annotations=IDEMP, title="Recover the environment")
async def flow_recover(level: Literal["auto", "refresh", "hard_refresh", "relaunch", "resume", "forget_stuck"] = "auto", project: str | None = None,
                       force: bool = False, wait_seconds: int = 100, ctx: Context | None = None) -> str:
    """Fix a stuck environment and keep working in the same project: refresh (re-open the project, clear the prompt box), relaunch (close Chrome -> launch -> warm-up -> re-open; refused while uploads/4K run unless force), resume (reconcile the ledger with Flow after a restart and resume the queue), hard_refresh (Flow's "unusual activity": hard refresh, 15 s, hard refresh, back into the project, resume), forget_stuck (free slots held by stalled sessions). auto = refresh, then relaunch."""
    pid = _project_or_fail(project or ledger.state.get("current_project"), need=False) or None
    done = _act("flow_recover", level)
    rid = dispatcher.start_recovery(level, pid, force)
    t0 = time.monotonic()
    rec = dispatcher.recoveries[rid]
    while rec["status"] == "running" and time.monotonic() - t0 < wait_seconds:
        await asyncio.sleep(1)
        if ctx and int(time.monotonic() - t0) % 5 == 0:
            try:
                await ctx.report_progress(time.monotonic() - t0, None, "; ".join(rec["did"][-2:]) or level)
            except Exception:
                pass
    health = await backend.gen_tab_health()
    out = {"recovery": rid, "level": level, "status": rec["status"], "did": rec["did"], "pending": rec["status"] == "running" or None,
           "state": {"browser": health.get("state") if backend.browser_running() else "closed", "warmup": backend.warmup_public().get("state"),
                     "project_on_tab": backend.gen_tab_location().get("projectId") == pid if pid else None, "slots": backend.slots(),
                     "queue": dispatcher.queue_view()},
           "blocker": rec.get("blocker"), "resumed": rec.get("resumed"), "error": rec.get("error"),
           "next": f"flow_wait(recovery='{rid}')" if rec["status"] == "running" else None}
    done(rec["status"] != "failed", level)
    return J(_with_notices(out))


# ------------------------------------------------------------------ 4.12 flow_inspect
@mcp.tool(structured_output=False, annotations=RO, title="Inspect details")
async def flow_inspect(what: Literal["item", "generation", "batch", "upload", "media", "screenshot", "page", "flow_errors", "processes",
                                     "settings", "account", "locks", "error", "selftest", "session"],
                       id: str | None = None, max_px: int = 1024, limit: int = 20, project: str | None = None) -> Any:
    """Raw detail and your eyes: an item/generation/batch/upload record, Flow's media record, a screenshot (now, or a failure shot by its handle), the prompt box + page, Flow's recent errors, running processes, the authoritative settings incl. creditCost, the account, busy locks, explain any error code/text, a UI self-test, or the session memory."""
    pid = _project_or_fail(project or ledger.state.get("current_project"), need=False) or None
    if what == "error":
        if not id:
            raise fail(E.make("input", "ID", "Give the code, name or error text in id.", meaning="Nothing to explain.", next_action="fix_input"))
        return J({"query": id[:120], "matches": E.explain(id)[:5]})
    if what == "screenshot":
        if id and id != "now":
            p = CFG.debug_screenshots_path / Path(id).name
            if not p.exists():
                raise fail(E.make("input", "NO_SCREENSHOT", f"No screenshot {Path(id).name}", meaning="Unknown file.", next_action="fix_input"))
            img = await M.image_jpeg(p, max_px)
            return [_text(f"{p.name} · {img['w']}x{img['h']}"), _image(img["bytes"])]
        png = await backend.screenshot_png()
        if not png:
            raise fail(E.make("browser", "BROWSER_CLOSED", "Browser not active.", meaning="No Chrome.", next_action="recover_browser"))
        tmp = CFG.mcp_dir / "previews" / "screen.png"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(png)
        img = await M.image_jpeg(tmp, max_px)
        loc = backend.gen_tab_location()
        health = await backend.gen_tab_health()
        return [_text(f"generation tab · {loc.get('label')} {(loc.get('projectId') or '')[:8]} · health {health.get('state')} · {img['w']}x{img['h']}"), _image(img["bytes"])]
    if what == "page":
        ps = await backend.prompt_state()
        return J({"location": backend.gen_tab_location(), "health": await backend.gen_tab_health(), "prompt_box": ps})
    if what == "flow_errors":
        return J({"recent": backend.recent_flow_errors(limit)})
    if what == "processes":
        from app.services.activity import activity_log
        return J({"counts": backend.processes_counts(), "requests": activity_log.running_public()[:limit], "queue": dispatcher.queue_view(),
                  "running": [{"gen": g, "tag": v[1], "attempt": v[2] if len(v) > 2 else None} for g, v in dispatcher.running.items()][:limit]})
    if what == "settings":
        r = await backend.scan_settings()
        if not r.get("ok"):
            raise fail(E.from_text(r.get("error"), context="settings"))
        st = r.get("state") or {}
        return J({k: st.get(k) for k in ("mode", "subMode", "activeModel", "aspectRatio", "seconds", "quantity", "resolution", "imageResolution",
                                         "thinkingLevel", "creditCost", "promptText")})
    if what == "account":
        return J(backend.account())
    if what == "locks":
        return J({"locks": backend.busy_report(), "others": backend.others(), "processes": backend.processes_counts()})
    if what == "selftest":
        r = await backend.selftest()
        if not r.get("ok") and r.get("missing"):
            r["error"] = E.make("ui_changed", "UI_CHANGED", f"Flow's page is healthy but these controls are missing: {', '.join(r['missing'])}.",
                                meaning="Flow changed its UI; the automation's selectors need a code change.", next_action="give_up",
                                do="Tell the user; do not keep retrying.", needs_human=True)
        return J(r)
    if what == "session":
        return J({k: v for k, v in ledger.state.items() if k != "batches"} | {"batches": list(ledger.state["batches"])[-10:]})
    if what in ("item", "generation", "batch", "upload", "media"):
        if not id:
            raise fail(E.make("input", "ID", "Give id.", meaning="Missing id.", next_action="fix_input"))
        if what == "batch":
            b = ledger.state["batches"].get(id)
            if not b:
                raise fail(E.make("input", "UNKNOWN_REF", f"No batch {id}", meaning="Unknown batch.", next_action="fix_input"))
            return J({"batch": id, **b, "items": [dispatcher.item_view(b["project"], t, ledger.find_attempt(b["project"], t) or {}) for t in b["items"]]})
        if what == "item":
            if not pid:
                raise fail(E.make("project", "NO_PROJECT", "No project.", meaning="No project.", next_action="fix_input"))
            hits = _resolve_item_refs(pid, [id])
            if not hits:
                raise fail(E.make("input", "UNKNOWN_REF", f"No item {id}", meaning="Unknown item.", next_action="fix_input"))
            p, tag = hits[0]
            a = ledger.find_attempt(p, tag) or {}
            return J(_trim({"tag": tag, "attempt": a, "session": backend.session_public(a.get("generationId")) if a.get("generationId") else None}))
        if what == "generation":
            s = backend.session_public(id)
            if not s and pid:
                hit = ledger.find_by_generation(pid, id)
                return J(_trim({"source": "ledger", "attempt": hit[1] if hit else None}))
            return J(_trim(s or {"error": "unknown generation id (restarted or pruned)"}))
        if what == "upload":
            return J(_trim(backend.upload_public(id) or {"error": "unknown upload id"}))
        if what == "media":
            if not pid:
                raise fail(E.make("project", "NO_PROJECT", "No project.", meaning="No project.", next_action="fix_input"))
            mid = await R.resolve_media_prefix(pid, id)
            from app.services.flow_rpc import STORE
            rec = STORE.record(pid, mid)
            return J(_trim({"mediaId": mid, "record": rec, "local": str(backend.local_media(pid, mid) or ""), "thumb": str(backend.local_thumb(pid, mid) or "")}))
    raise fail(E.make("input", "WHAT", f"unknown what={what}", meaning="Bad argument.", next_action="fix_input"))


def _trim(obj: Any, limit: int = 8000) -> Any:
    s = json.dumps(obj, ensure_ascii=False, default=str)
    if len(s) <= limit:
        return json.loads(s)
    dumps = CFG.mcp_dir / "dumps"
    dumps.mkdir(parents=True, exist_ok=True)
    p = dumps / f"dump_{int(time.time() * 1000)}.json"
    p.write_text(s, encoding="utf-8")
    return {"truncated": True, "chars": len(s), "dump": str(p), "head": s[:limit]}


# ------------------------------------------------------------------ 4.13 flow_api
DANGEROUS = ("/api/reset-local-data", "/api/delete-project", "/api/close", "/api/debug-")


async def _asgi_call(method: str, path: str, body: dict | None, query: dict | None) -> tuple[int, bytes]:
    from urllib.parse import urlencode
    from app.main import app
    qs = urlencode(query or {}).encode()
    payload = json.dumps(body or {}).encode() if method == "POST" else b""
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
             "path": path, "raw_path": path.encode(), "query_string": qs, "root_path": "", "server": ("127.0.0.1", CFG.port),
             "client": ("127.0.0.1", 0), "headers": [(b"host", f"127.0.0.1:{CFG.port}".encode()), (b"content-type", b"application/json"),
                                                   (b"content-length", str(len(payload)).encode())]}
    sent = {"body": payload, "done": False}
    chunks: list[bytes] = []
    status = {"code": 500}

    async def receive():
        if sent["done"]:
            await asyncio.sleep(3600)
        sent["done"] = True
        return {"type": "http.request", "body": sent["body"], "more_body": False}

    async def send(msg):
        if msg["type"] == "http.response.start":
            status["code"] = msg["status"]
        elif msg["type"] == "http.response.body":
            chunks.append(msg.get("body", b""))
    await app(scope, receive, send)
    return status["code"], b"".join(chunks)


@mcp.tool(structured_output=False, annotations=DANGER, title="Raw API call")
async def flow_api(method: Literal["GET", "POST"], path: str, body: dict | None = None, query: dict | None = None,
                   allow_dangerous: bool = False, max_chars: int = 4000) -> str:
    """Escape hatch to any FlowPilot endpoint (step-by-step prompt-box control: /api/set-settings, /api/inject-prompt, /api/apply-references, /api/submit-generation; rename/delete projects; scans; archives; pipeline). Destructive paths need allow_dangerous=true. Answers are truncated to max_chars; failures are mapped to the error catalogue. See flowpilot://api-map."""
    if not path.startswith("/api/"):
        raise fail(E.make("input", "PATH", "path must start with /api/", meaning="Bad path.", next_action="fix_input"))
    if any(path.startswith(d) for d in DANGEROUS) and not allow_dangerous:
        raise fail(E.make("input", "DANGEROUS_PATH", f"{path} is destructive; pass allow_dangerous=true if the user really wants it.",
                          meaning="Refused without explicit consent.", next_action="fix_input"))
    done = _act("flow_api", f"{method} {path}")
    try:
        status, raw = await asyncio.wait_for(_asgi_call(method, path, body, query), timeout=900)
    except Exception as err:
        done(False, error=str(err)[:120])
        raise fail(E.from_text(str(err)))
    ctype_json = raw[:1] in (b"{", b"[")
    out: dict = {"status": status}
    if ctype_json:
        try:
            data = json.loads(raw)
        except Exception:
            data = None
        if isinstance(data, dict):
            shot = data.pop("screenshot", None)
            data.pop("screenshots", None)
            if shot:
                out["screenshot"] = (shot or {}).get("url")
            if data.get("success") is False:
                out["error"] = E.from_text(data.get("error"), flow_error=data.get("flowError"), shot=(shot or {}).get("url"))
            txt = json.dumps(_strip(data), separators=(",", ":"), ensure_ascii=False)
            out["body"] = txt[:max_chars] + ("…" if len(txt) > max_chars else "")
        else:
            out["body"] = raw[:max_chars].decode(errors="replace")
    else:
        out["bytes"] = len(raw)
        out["body"] = f"<{len(raw)} bytes of binary>"
    done(status < 400, f"{status}")
    return J(_with_notices(out))


# ------------------------------------------------------------------ 4.14 kits: flow_kit / flow_analyze / flow_captions
def _kit_or_fail(kit: str | None, *, must_exist: bool = True) -> K.Kit:
    slug = kit or ledger.state.get("current_kit")
    if not slug:
        raise fail(E.make("input", "NO_KIT", "No kit chosen.", meaning="This session has no current kit.", next_action="fix_input",
                          do="flow_kit(action='new', kit='<slug>', title='...') or flow_kit(action='use', kit='<slug>')."))
    try:
        k = K.Kit(slug)
    except K.KitError as err:
        raise fail(E.make("input", "BAD_KIT", str(err), meaning="Bad kit slug.", next_action="fix_input"))
    if must_exist and not k.exists():
        raise fail(E.make("input", "KIT_NOT_FOUND", f"No kit '{slug}' under {K.kits_root()}.", meaning="Unknown kit.", next_action="fix_input",
                          do="flow_kit(action='list') shows the kits; flow_kit(action='new', kit=..., title=...) creates one."))
    return k


def _kit_loaded(kit: str | None) -> K.Kit:
    k = _kit_or_fail(kit)
    try:
        return k.load()
    except K.KitError as err:
        raise fail(E.make("input", "KIT_INVALID", str(err), meaning="kit.py does not load.", next_action="fix_input",
                          do=f"Fix {k.file} and call flow_kit(action='validate')."))
    except Exception as err:  # noqa: BLE001 - whatever shape kit.py has, the agent gets the error object, never a withheld traceback
        raise fail(_kit_py_error(k, err))


def _set_current_kit(slug: str) -> None:
    ledger.state["current_kit"] = slug
    ledger.save_state()


@mcp.tool(structured_output=False, annotations=IDEMP, title="Ad-production kit")
async def flow_kit(action: Literal["new", "use", "list", "validate", "render", "plan", "status", "mark", "approve_unmarked", "collect", "texts", "page",
                                   "think", "check", "refs"] = "status",
                   kit: str | None = None, title: str | None = None, project: str | None = None,
                   stage: Literal["sheet", "frame", "end", "video", "avatar", "line"] | None = None, ids: list[str] | None = None,
                   mark: Literal["approve", "redo", "clear"] | None = None, note: str | None = None, detail: Literal["brief", "full"] = "brief",
                   quality: Literal["original", "720p", "1080p"] = "original", which: Literal["approved", "all"] = "approved",
                   wait_seconds: int = 100, text: str | None = None, force: bool = False, seed: str | None = None) -> str:
    """One ad = one kit: <kits>/<slug>/kit.py (script, cast, style DNA, one clip per shot; schema in the example the server copies) written ONCE by you; the server renders prompts, plans the stages (sheet -> frame -> end -> video), keeps the review marks and delivers. new: folder + example kit.py + a Flow project (or project=...). validate: the VO slices rebuild the script word for word, refs/DNA keys exist, prompts unique and under limits, filter-risk words. plan: ready / awaiting review / in flight / blocked per stage. status: one row per clip with frame/video states and the user's redo notes (page: http://127.0.0.1:8001/kits/<slug>). mark: approve|redo|clear ids of a stage with a note (the page does the same). collect: approved outputs -> <kit>/deliver/<ID>.jpg|.mp4 (the archive's own format; <ID>_end.jpg for end frames; + prompts.txt, edit_spec.md). render: show rendered prompts (ids). UGC kits (kit.py CATEGORY='ugc', AI UGC + B-Rolls): stages avatar -> line, one Omni take per line at 1x with its frame as the start frame; think: ids=[one id] + text = your reasoning shown live on that card of the review page; check: transcript checks of every finished take (words against the script, lead-in end, cut-off, product name) shown as flags (force=True re-checks); collect: approved lines named <PREFIX>_<id>.mp4 with the lead-in cut, a review cut of Hook 1 + the body, edit_list.csv; refs: every reference and approved frame into the Flow project under its standard name (Tavio_Bottle.jpg, DCT1356_A1.png) so prompts reference them with Flow's @ menu (flow_generate does it by itself; force=True uploads again); a line with end='<frame>' moves from its frame to that one (start + end frame). new with seed='<name>' copies kits_seed/<name> (kit.py + refs) instead of the example: seed='ugc' is the blank UGC kit, seed='dct1356' the DCT #1356 avatar track; force=True replaces the kit's kit.py and seed files with the seed's (the old ones are kept in <kit>/_replaced/). new / use / validate make the kit the current one; status / plan / render of another kit do not. Generate with flow_generate(kit=..., stage=...)."""
    done = _act("flow_kit", f"{action} {kit or ledger.state.get('current_kit') or ''}")
    try:
        if action == "list":
            out = {"kits": K.list_kits(), "current": ledger.state.get("current_kit"), "root": str(K.kits_root())}
            done(True, f"{len(out['kits'])} kit(s)")
            return J(out)
        if action == "new":
            if not kit:
                raise fail(E.make("input", "KIT_SLUG", "Give kit='<slug>' (lowercase letters, digits, - or _).", meaning="A new kit needs a slug.", next_action="fix_input"))
            k = _kit_or_fail(kit, must_exist=False)
            existed = k.exists()
            if existed and project and _project_or_fail(project) != k.state.get("project"):
                # the same guard as action='use': a kit with generations never moves to another project (its attempts
                # and approvals would become invisible), and a kit that does move into a shared project gets the tag prefix
                _refuse_rebind_if_busy(k)
                k.state["tag_prefix"] = f"{k.slug}."
            replaced: list[str] = []
            if seed:
                src = K.seed_dir(seed)
                if not src:
                    raise fail(E.make("input", "KIT_SEED", f"No seed '{seed}' in kits_seed/ ({', '.join(K.list_seeds()) or 'none'}).",
                                      meaning="Unknown seed kit.", next_action="fix_input"))
                fresh = not k.file.exists()
                replaced = K.copy_seed(src, k.path, replace=force) or []
                if (fresh or "kit.py" in replaced) and title and seed == "ugc":   # the blank kit takes the ad's name; a full seed keeps its own
                    K.retitle_kit_file(k.file, title)
            k.new_from_template(K.example_kit_path(), title)
            pid = k.project
            created = False
            if project:
                pid = _project_or_fail(project)
            elif not pid:
                r = await backend.create_project()
                if not r.get("ok"):
                    raise fail(E.from_text(r.get("error"), context="project"))
                pid = r["projectId"]
                created = True
                await backend.rename_project(pid, title or kit)
                await backend.open_project(pid)
            k.state["project"] = pid
            if project and not existed:
                # a shared project: prefix this kit's tags so two kits never collide on 'B01'
                k.state["tag_prefix"] = f"{k.slug}."
            k.save()
            ledger.set_current_project(pid)
            _set_current_kit(k.slug)
            k.event("kit created" if not existed else "kit re-bound")
            out = {"ok": True, "kit": k.slug, "path": str(k.path), "kit_file": str(k.file), "project8": pid[:8], "project_created": created or None,
                   "existed": existed or None,
                   "replaced_from_seed": (replaced or None) if seed else None,
                   "template": None if existed else (f"kits_seed/{seed} was copied (kit.py and its files)" + (": replace its data top to bottom" if seed == "ugc" else "")
                                                     if seed else "the example kit.py was copied - replace its data top to bottom"),
                   "page": f"http://127.0.0.1:{CFG.port}/kits/{k.slug}",
                   "next": (f"flow_kit(action='validate', kit='{k.slug}')" if seed and seed != "ugc" and (not existed or replaced)
                            else f"write {k.file}, then flow_kit(action='validate', kit='{k.slug}')")}
            done(True, f"new {k.slug} -> {pid[:8]}")
            return J(_with_notices(out))
        k = _kit_or_fail(kit)
        if action == "use":
            if project:
                new_pid = _project_or_fail(project)
                if new_pid != k.state.get("project"):
                    _refuse_rebind_if_busy(k)
                    k.state["project"] = new_pid
                    k.state["tag_prefix"] = f"{k.slug}."       # a shared project: prefixed tags, like action='new' with project=
                    k.save()
            _set_current_kit(k.slug)
            if k.project:
                ledger.set_current_project(k.project)
            try:
                k.load()
                st = k.status(detail)
            except K.KitError as err:
                st = {"kit": k.slug, "load_error": str(err)}
            done(True, f"use {k.slug}")
            return J(_with_notices({"ok": True} | st | {"path": str(k.path)}))
        k = _kit_loaded(kit)
        if action == "validate":
            _set_current_kit(k.slug)             # new / use / validate switch the current kit; a status or plan read of another kit does not
            v = k.validate()
            done(v["ok"], f"{len(v['errors'])} error(s)")
            nxt = "flow_kit(action='plan')" if v["ok"] else f"fix {k.file}"
            return J({"kit": k.slug, "project8": (k.project or "")[:8] or None} | v | {"next": nxt})
        if action == "render":
            want = ids or (k.ids_of(stage) if stage else [])
            if not want:
                raise fail(E.make("input", "KIT_IDS", "Give ids=[...] (and/or stage).", meaning="Nothing to render.", next_action="fix_input"))
            rows = []
            for cid in want[:20]:
                for st in ([stage] if stage else [s for s in k.stages if cid in k.ids_of(s)]):
                    try:
                        p, refs = k.rendered(st, cid)
                        rows.append({"id": cid, "stage": st, "chars": len(p), "refs": refs or None, "prompt": p})
                    except K.KitError as err:
                        rows.append({"id": cid, "stage": st, "error": E.make("input", "KIT_ERROR", str(err), meaning="This prompt cannot be rendered.", next_action="fix_input")})
            done(True, f"render {len(rows)}")
            return J({"kit": k.slug, "rendered": rows, "more": max(0, len(want) - 20) or None})
        if action == "plan":
            p = k.plan(stage)
            done(True, "plan")
            return J({"kit": k.slug, "project8": (k.project or "")[:8] or None} | p)
        if action == "status":
            st = k.status(detail)
            done(True, "status")
            return J(_with_notices(st))
        if action == "page":
            done(True, "page")
            return J({"kit": k.slug, "page": f"http://127.0.0.1:{CFG.port}/kits/{k.slug}", "all_kits": f"http://127.0.0.1:{CFG.port}/kits/"})
        if action == "think":
            if getattr(k, "category", "") != "ugc":
                raise fail(E.make("input", "KIT_THINK", "think is for UGC kits (CATEGORY='ugc').", meaning="This kit has no reasoning cards.", next_action="fix_input"))
            if not ids or len(ids) != 1:
                raise fail(E.make("input", "KIT_THINK", "think needs ids=[one id] and text=... (empty text clears it).", meaning="Which card?", next_action="fix_input"))
            st_name = stage or ("avatar" if ids[0] in getattr(k, "avatars", {}) and ids[0] not in getattr(k, "lines", {}) else "line")
            rec = k.set_thinking(st_name, ids[0], text or "")
            done(True, f"think {ids[0]}")
            return J({"kit": k.slug} | rec)
        if action == "refs":
            if getattr(k, "category", "") != "ugc":
                raise fail(E.make("input", "KIT_REFS", "refs is for UGC kits (CATEGORY='ugc').", meaning="This kit has no named references.", next_action="fix_input"))
            if not k.project:
                raise fail(E.make("project", "NO_PROJECT", "The kit has no Flow project.", meaning="Nothing to upload into.", next_action="fix_input"))
            # every reference, and every frame that is approved: the frames still waiting are named when they are approved
            keys = [r.lstrip("@") for r in k.refs] + [a for a in k.avatar_ids if k.stage_state("avatar", a)["state"] == "approved"]
            res = await k.ensure_named(keys, force=force)
            done(not res["errors"], f"refs {len(res['named'])} named")
            again = any(e.get("retry") for e in res["errors"])
            return J(_with_notices({"kit": k.slug, "in_flow_as": res["named"] or None, "errors": res["errors"] or None,
                                    "next": f"flow_kit(action='refs', kit='{k.slug}') again for the rest" if again else k.plan().get("next")}))
        if action == "check":
            if getattr(k, "category", "") != "ugc":
                raise fail(E.make("input", "KIT_CHECK", "check is for UGC kits (CATEGORY='ugc').", meaning="This kit has no spoken lines.", next_action="fix_input"))
            from app.mcp.ugc import CHECK_BATCH
            res = await k.run_checks(ids, force=force, limit=CHECK_BATCH)
            done(True, f"check {len(res.get('checked') or [])}")
            nxt = (f"flow_kit(action='check', kit='{k.slug}'{', force=True' if force else ''}) again for the {res['remaining']} take(s) left" if res.get("remaining")
                   else "write a think note per line, then flow_kit(action='status') for the user's marks")
            return J(_with_notices({"kit": k.slug} | res | {"next": nxt}))
        if action == "mark":
            if not stage or not ids or mark is None:
                raise fail(E.make("input", "KIT_MARK", "mark needs stage, ids and mark ('approve'|'redo'|'clear').", meaning="Incomplete mark.", next_action="fix_input"))
            recs = {}
            for cid in ids:
                try:
                    recs[cid] = k.set_mark(stage, cid, "" if mark == "clear" else mark, note)
                except K.KitError as err:
                    recs[cid] = {"error": E.make("input", "KIT_ERROR", str(err), meaning="This mark was refused.", next_action="fix_input")}
            done(True, f"mark {mark} x {len(ids)}")
            return J({"kit": k.slug, "marks": recs, "counts": k.status()["counts"], "next": k.plan().get("next")})
        if action == "approve_unmarked":
            if not stage:
                raise fail(E.make("input", "KIT_STAGE", "approve_unmarked needs stage.", meaning="Which stage?", next_action="fix_input"))
            ok_ids = k.approve_unmarked(stage)
            done(True, f"approve_unmarked {len(ok_ids)}")
            return J({"kit": k.slug, "approved": ok_ids, "next": k.plan().get("next")})
        if action == "texts":
            paths = k.write_texts()
            done(True, "texts")
            return J({"kit": k.slug, "written": paths})
        if action == "collect":
            if not k.project:
                raise fail(E.make("project", "NO_PROJECT", "The kit has no Flow project.", meaning="Nothing to collect from.", next_action="fix_input"))
            if getattr(k, "category", "") == "ugc":
                res = await k.collect_ugc(which)
                done(True, f"collect {res.get('lines')} line(s)")
                return J(_with_notices({"kit": k.slug} | res))
            d = k.path / "deliver"
            d.mkdir(parents=True, exist_ok=True)
            manifest_path = d / "manifest.json"
            manifest = K._load_json(manifest_path, {})
            copied, skipped, failed, pending = [], 0, [], 0
            t0 = time.monotonic()
            for st in k.stages:
                for cid in k.ids_of(st):
                    s = k.stage_state(st, cid)
                    if which == "approved" and s["state"] != "approved":
                        continue
                    if s["state"] not in ("approved", "generated"):
                        continue
                    mid = k.chosen_media(st, cid)
                    if not mid:
                        continue
                    name = f"{cid}_end" if st == "end" else cid
                    key = f"{st}:{cid}"                      # the file stem is shared by a clip's frame and video; the manifest key is not
                    want_q = quality if st == "video" else "original"
                    have = manifest.get(key, {})
                    have_q = have.get("quality", "original")
                    if have.get("mediaId") == mid and Path(have.get("path", "")).exists():
                        if have_q == want_q or (want_q == "original" and have_q != "original"):
                            # the same take is already there at this quality - or at a menu quality a plain collect must not downgrade
                            skipped += 1
                            continue
                    if time.monotonic() - t0 > wait_seconds:
                        pending += 1
                        continue
                    try:
                        if st == "video" and quality != "original":
                            r = await backend.download_quality(k.project, mid, quality, False)
                        else:
                            r = await backend.ensure_local_media(k.project, mid, allow_browser=True)
                        if not r.get("ok"):
                            failed.append({"id": name, "error": E.from_text(r.get("error"), context="download")})
                            continue
                        src = Path(r["path"])
                        dst = d / f"{name}{src.suffix.lower() or ('.mp4' if st == 'video' else '.png')}"
                        import shutil
                        shutil.copy2(src, dst)
                        manifest[key] = {"mediaId": mid, "path": str(dst), "stage": st, "quality": quality if st == "video" else "original", "at": iso_now_z()}
                        copied.append(dst.name)
                    except Exception as err:  # noqa: BLE001
                        failed.append({"id": name, "error": E.from_text(str(err), context="download")})
            K._atomic_write(manifest_path, manifest)
            texts = k.write_texts()
            done(True, f"collect {len(copied)}")
            return J(_with_notices({"kit": k.slug, "dir": str(d), "quality": quality, "copied": copied, "already_there": skipped or None, "failed": failed or None,
                                    "pending": pending or None, "texts": texts,
                                    "next": f"flow_kit(action='collect', quality='{quality}') again" if pending else None}))
        raise fail(E.make("input", "KIT_ACTION", f"unknown action {action}", meaning="Bad action.", next_action="fix_input"))
    except ToolError as te:
        done(False, error=str(te)[:200])
        raise
    except K.KitError as err:
        done(False, error=str(err)[:200])
        raise fail(E.make("input", "KIT_ERROR", str(err), meaning="The kit refused the request.", next_action="fix_input"))
    except backend.BusyError as err:
        done(False, error=str(err))
        raise fail(E.from_text(str(err)))
    except Exception as err:  # noqa: BLE001 - a kit.py of the wrong shape is the agent's input error, never "Error executing tool"
        done(False, error=f"{type(err).__name__}: {str(err)[:160]}")
        raise fail(_kit_py_error(None, err))


def _refuse_rebind_if_busy(k) -> None:
    """A kit that has generations in its project never moves to another one (its attempts and approvals would become
    invisible). A kit.py that cannot be read counts as busy too: the attempts cannot be checked, so the move is refused
    until the file is fixed - never a silent move on a broken kit."""
    try:
        busy = k.load().has_attempts()
    except K.KitError as err:
        raise fail(E.make("input", "KIT_REBIND", f"Kit '{k.slug}' cannot be re-bound while its kit.py does not load: {str(err)[:160]}",
                          meaning="The kit's attempts cannot be checked.", next_action="fix_input",
                          do="Fix kit.py (flow_kit action='validate' shows the line), then try again - or make a new kit for the other project."))
    if busy:
        raise fail(E.make("input", "KIT_REBIND", f"Kit '{k.slug}' already has generations in project {(k.project or '')[:8]}; it cannot move to another project.",
                          meaning="Re-binding would orphan the existing attempts.", next_action="fix_input",
                          do="Create a new kit for the other project (another slug), or keep this one where it is."))


def _kit_py_error(k, err: Exception) -> dict:
    """The one error object for a kit.py the server could import but cannot read (a field of the wrong type, a missing key)."""
    import traceback as _tb
    where = ""
    for fr in reversed(_tb.extract_tb(err.__traceback__)):
        if fr.filename.endswith("kit.py") and "app" not in Path(fr.filename).parts:
            where = f" (kit.py line {fr.lineno})"
            break
    slug = f" of kit '{k.slug}'" if k is not None else ""
    return E.make("input", "KIT_PY", f"kit.py{slug} cannot be read: {type(err).__name__}: {str(err)[:200]}{where}",
                  meaning="A value in kit.py has the wrong shape (a tuple where a string belongs, a missing key, a list where a dict belongs).",
                  next_action="fix_input", do="Fix the named block in kit.py (compare it with the example kit), then flow_kit(action='validate').")


@mcp.tool(structured_output=False, annotations=RO, title="Analyze a reference ad")
async def flow_analyze(video: str, kit: str | None = None, out_dir: str | None = None, shots: int | None = None, threshold: float | None = None,
                       transcribe: bool = True, sheets: bool = True, show_sheets: bool = True, language: str | None = None) -> list:
    """Tear a reference ad (local video file) down: ffprobe facts, scene cuts (threshold picked so shots average 1-3 s, or shots=N / threshold=), ONE labelled frame per shot on contact sheets (returned as images), a word-timed transcript (faster-whisper, CPU) aligned to the shots, and the beat table skeleton [n, start, dur, VO] you complete with 'what is on screen'. Files land in <kit>/reference/ (analysis.json, transcript.txt, shots_N.jpg)."""
    p = Path(video)
    if not p.is_absolute():
        raise fail(E.make("input", "VIDEO_PATH", "video must be an absolute file path.", meaning="Relative paths are ambiguous for the server.", next_action="fix_input"))
    if not p.exists():
        raise fail(E.make("input", "VIDEO_MISSING", f"{p} does not exist.", meaning="No such file.", next_action="fix_input"))
    if out_dir:
        out = Path(out_dir)
    elif kit or ledger.state.get("current_kit"):
        out = _kit_or_fail(kit).path / "reference"
    else:
        out = CFG.mcp_dir / "analysis" / re.sub(r"[^A-Za-z0-9_-]+", "_", p.stem)[:40]
    done = _act("flow_analyze", p.name)
    t0 = time.monotonic()
    try:
        res = await AN.analyze(p, out, want_shots=shots, threshold=threshold, asr=transcribe, sheets=sheets, language=language)
    except (AN.AnalyzeError, M.MediaToolError) as err:
        done(False, error=str(err)[:200])
        raise fail(E.make("input", "ANALYZE_FAILED", str(err), meaning="The media tools could not process the file.", next_action="fix_input",
                          do="Check the path, that ffmpeg is installed and that the file is a video."))
    except Exception as err:  # noqa: BLE001 - never leave the activity 'running' or hand the agent a raw traceback
        done(False, error=str(err)[:200])
        raise fail(E.make("server", "ANALYZE_CRASHED", f"{type(err).__name__}: {str(err)[:200]}", meaning="The analyzer hit an unexpected error.",
                          next_action="retry_once", do="Retry once; if it repeats, pass transcribe=False or sheets=False to isolate the step and report it."))
    content: list = []
    beats = [[s["n"], s["t0"], s["dur"], s.get("vo", "")] for s in res["shots"]]
    summary = {"video": str(p), "stats": res["stats"], "threshold": res.get("threshold"), "asr": res.get("asr"), "audio": res.get("audio"),
               "files": {"analysis": res.get("analysis"), "transcript": res.get("transcript"), "sheets": [s["path"] for s in res.get("sheets") or []]},
               "beats": beats, "beats_columns": ["n", "start_s", "dur_s", "vo"],
               "next": "Look at the sheets, fill 'on screen' + register per beat, write the teardown (stats, 7-12 rules, beats, style bible) into kit.py TEARDOWN.",
               "elapsed_s": int(time.monotonic() - t0)}
    content.append(_text(J(summary)))
    if show_sheets:
        for s in res.get("sheets") or []:
            content.append(_text(f"shots {s['shots'][0]}-{s['shots'][-1]} · {s['grid']} · tiles {s['tile'][0]}x{s['tile'][1]} · {s['path']}"))
            content.append(_image(Path(s["path"]).read_bytes()))
    done(True, f"{res['stats']['shots']} shots")
    return content


@mcp.tool(structured_output=False, annotations=IDEMP, title="Write SRT captions")
async def flow_captions(audio: str, script: str | None = None, kit: str | None = None, out: str | None = None, terms: list[str] | None = None,
                        max_words: int = 4, language: str | None = None) -> str:
    """SRT captions for a finished voice track (or the final video): word-timed ASR aligned to your script (spelling and punctuation stay the script's), chunked by the caption rules (3-4 meaningful words; compound terms, brand and ingredient names and number+unit count as one word and are never split; never across a full stop; contiguous unless the pause is longer than 0.6 s). terms: extra compound terms. Returns the .srt path."""
    p = Path(audio)
    if not p.is_absolute() or not p.exists():
        raise fail(E.make("input", "AUDIO_MISSING", f"{audio} must be an existing absolute path.", meaning="No such file.", next_action="fix_input"))
    extra = list(terms or [])
    k = None
    kit_note = None
    if kit or ledger.state.get("current_kit"):
        try:
            k = _kit_or_fail(kit).load()
            extra += [c.get("name") for c in k.cast.values() if c.get("name")]
            if k.state.get("brand"):
                extra.append(k.state["brand"])
        except (ToolError, K.KitError, Exception) as err:  # noqa: BLE001 - a kit.py of any shape must not crash the caption writer
            if kit:
                # an explicit kit that does not exist or cannot load is an input error: the SRT must not quietly land elsewhere
                raise fail(E.make("input", "KIT_ERROR", f"kit '{kit}': {str(err)[:200]}", meaning="The kit named in the call is missing or broken.", next_action="fix_input",
                                  do="flow_kit(action='list') for the slugs; flow_kit(action='validate') for a broken kit.py; or call without kit=."))
            k = None
            kit_note = f"current kit ignored ({str(err)[:120]}): no cast/brand terms, the SRT lands beside the audio"
    dest = Path(out) if out else ((k.path / "deliver" / f"{p.stem}.srt") if k else p.with_suffix(".srt"))
    dest.parent.mkdir(parents=True, exist_ok=True)
    done = _act("flow_captions", p.name)
    try:
        res = await AN.captions(p, script, dest, extra, max_words, language)
    except (AN.AnalyzeError, M.MediaToolError) as err:
        done(False, error=str(err)[:200])
        raise fail(E.make("input", "CAPTIONS_FAILED", str(err), meaning="Transcription or alignment failed.", next_action="fix_input"))
    except Exception as err:  # noqa: BLE001
        done(False, error=str(err)[:200])
        raise fail(E.make("server", "CAPTIONS_CRASHED", f"{type(err).__name__}: {str(err)[:200]}", meaning="The caption writer hit an unexpected error.",
                          next_action="retry_once", do="Retry once; if it repeats, report the message."))
    done(True, f"{res['captions']} captions")
    return J(res | ({"kit_note": kit_note} if kit_note else {}) | {"next": "Open the .srt in the editor; spot-check 2-3 captions against the audio."})


# ------------------------------------------------------------------ resources
@mcp.resource("flowpilot://guide", mime_type="text/markdown", description="The operating manual for agents (short).")
def res_guide() -> str:
    from app.mcp.docs import guide_markdown
    return guide_markdown()


@mcp.resource("flowpilot://errors", mime_type="text/markdown", description="The complete error catalogue: code, kind, meaning, next action, what the server does.")
def res_errors() -> str:
    return E.catalogue_markdown()


@mcp.resource("flowpilot://errors/{code}", mime_type="application/json", description="One error code explained.")
def res_error(code: str) -> dict:
    return {"query": code, "matches": E.explain(code)[:5]}


@mcp.resource("flowpilot://models", mime_type="application/json", description="Models, ratios, durations, quantities, reference rules, free vs paid, typical durations.")
def res_models() -> dict:
    from app.engine.settings import (DEFAULT_IMAGE_MODEL, IMAGE_MODELS, IMAGE_OPTION_DEFAULTS, IMAGE_OPTION_GROUPS, IMAGE_OPTION_MODELS,
                                     IMAGE_RATIOS, IMAGE_RESOLUTIONS, NB21_ONLY_RATIOS, NEW_RATIO_MODELS, OMNI_12, QUANTITIES, RETIRED_MODELS,
                                     THINKING_LEVELS, VIDEO_MODELS, VIDEO_RATIOS, VIDEO_RESOLUTIONS, allowed_durations, free_models,
                                     routine_models)
    return {"image_models": IMAGE_MODELS, "video_models": [m for m in VIDEO_MODELS if m != "Omni Flash"], "free_models": free_models(),
            "default_image_model": DEFAULT_IMAGE_MODEL,    # the user, 2026-12-10: "we will be nano banana 3 from now on"
            "image_options": {"defaults": IMAGE_OPTION_DEFAULTS,    # set on every Nano Banana 3 picture unless an item asks otherwise
                              "imageResolution": {"group": IMAGE_OPTION_GROUPS["imageResolution"], "values": IMAGE_RESOLUTIONS,
                                                  "models": IMAGE_OPTION_MODELS["imageResolution"], "item_key": "image_resolution"},
                              "thinkingLevel": {"group": IMAGE_OPTION_GROUPS["thinkingLevel"], "values": THINKING_LEVELS,
                                                "models": IMAGE_OPTION_MODELS["thinkingLevel"], "item_key": "thinking_level"}},
            "routine_models": routine_models(),            # cost credits, but run without allow_paid (the user approved them)
            "image_ratios": IMAGE_RATIOS, "video_ratios": VIDEO_RATIOS, "quantities": QUANTITIES, "resolutions": VIDEO_RESOLUTIONS,
            "image_ratio_rules": {", ".join(IMAGE_RATIOS[:5]): "every image model",
                                  ", ".join(NB21_ONLY_RATIOS): " and ".join(NEW_RATIO_MODELS) + " only"},
            "image_model_notes": {"Nano Banana 3": "in Flow since 2026-12-10, FlowPilot's default image model and Nano Banana Pro's "
                                                   "daily-cap fallback: every image ratio, x1-x4, 0 credits; made at 'Image resolution' "
                                                   "2k and 'Thinking level' High unless an item asks otherwise (image_resolution, thinking_level)",
                                  "Nano Banana Pro": "Flow's menu says 'Leaving Dec 22' (read 2026-12-10); its daily cap sends its items "
                                                     "as Nano Banana 3"},
            "durations": {"frames+Veo": ["4s", "6s", "8s"], "ingredients+Veo": ["8s"], OMNI_12: allowed_durations(OMNI_12, "frames")},
            "video_model_notes": {OMNI_12: "Flow's only Omni since 2026-12-05 (read live 2026-12-11): a Length slider of 3-15 s in 1 s steps, the "
                                           "same in frames and ingredients; 'Video resolution' 360p / 720p - FlowPilot asks for 720p unless an "
                                           "item names one; x1-x4"},
            "retired_models": RETIRED_MODELS,
            "references": {"frames": "start then end (video frames mode; end needs start)", "ingredients": "up to 3 for Veo; image mode takes reference images",
                           "video_ingredient": f"only {OMNI_12} in ingredients mode"},
            "costs": {"image 2K/4K upscale": "free", "video 4K download": "50 credits (allow_paid)", "other Veo models": "credits (allow_paid)",
                      OMNI_12: "Flow's panel (2026-12-11, x1): at 720p 3 credits a second up to 10 s and 6 a second above (4 s = 12, "
                               "10 s = 30, 11 s = 36, 15 s = 60); 360p costs a third; x2-x4 multiply it. Paid: allow_paid",
                      "Veo 3.1 - Lite [Lower Priority]": "a few credits per clip (about 5 per x2 on 2026-10-24; Flow's panel shows 0) - approved routine, no allow_paid"},
            "typical_seconds": {"image": "20-40", "Veo-Lite-LP 4-8 s video": "60-600 (low priority can take tens of minutes)", "4K image upscale": "20-60 each, 6 in parallel"}}


@mcp.resource("flowpilot://session", mime_type="application/json", description="Session memory: current project, pauses, unread results, last error/recovery.")
def res_session() -> dict:
    st = ledger.state
    return {"current_project": st.get("current_project"), "dispatcher": st.get("dispatcher"), "done_unread": st.get("done_unread"),
            "last_error": st.get("last_error"), "last_recovery": st.get("last_recovery"), "batches": list(st.get("batches", {}))[-10:],
            "projects_worked": st.get("projects_worked")}


@mcp.resource("flowpilot://projects/{project}/history", mime_type="application/json", description="A project's generation history digest.")
def res_history(project: str) -> dict:
    pid, _ = RC.find_project(project, None)
    return RC.history_digest(pid, limit=30) if pid else {"error": f"unknown project {project}"}


@mcp.resource("flowpilot://batches/{batch}", mime_type="application/json", description="Snapshot of one batch (like flow_wait with timeout 0).")
def res_batch(batch: str) -> dict:
    b = ledger.state["batches"].get(batch)
    if not b:
        return {"error": f"unknown batch {batch}"}
    return {"batch": batch, **b, "items": [dispatcher.item_view(b["project"], t, ledger.find_attempt(b["project"], t) or {}) for t in b["items"]]}


@mcp.resource("flowpilot://timings", mime_type="application/json", description="Limits and timings of Flow and the API.")
def res_timings() -> dict:
    from app.mcp import safety
    st = safety.load(ledger.root)
    return {"flow_slots": CFG.flowMaxConcurrent, "max_in_flight": st["max_in_flight"], "pacing_s": st["pacing_seconds"],
            "uploads_at_once": st["uploads_at_once"], "submit_confirm_s": 35, "image_answer_s": CFG.imageAnswerWaitSeconds, "tracker_poll_s": 3,
            "generation_timeout_min": 40, "lost_after_s": {"with_ids": 180, "without_ids": 900}, "upload_timeout_min": 5,
            "upscale_timeout_s": 600, "page_health_s": "35-40 with 3 reloads", "relaunch_cap": "2 per 15 min",
            "claude_code": {"auto_background_s": 120, "result_limit_tokens": 25000}}


@mcp.resource("flowpilot://api-map", mime_type="text/markdown", description="Endpoints reachable through flow_api, with side effects.")
def res_api_map() -> str:
    from app.mcp.docs import api_map_markdown
    return api_map_markdown()


@mcp.resource("flowpilot://paths", mime_type="application/json", description="Where files land on this PC.")
def res_paths() -> dict:
    return {"dataDir": CFG.dataDir, "archive": f"{CFG.dataDir}\\projects\\<projectId>\\media|thumbs|manifest.json",
            "downloads": str(CFG.downloads_dir), "uploads": str(CFG.uploads_dir), "mcp": str(CFG.mcp_dir),
            "failure_screenshots": str(CFG.debug_screenshots_path)}


@mcp.resource("flowpilot://kits", mime_type="application/json", description="Ad-production kits on this PC (flow_kit).")
def res_kits() -> str:
    return J({"kits": K.list_kits(), "current": ledger.state.get("current_kit"), "root": str(K.kits_root())})


@mcp.resource("flowpilot://kits/{slug}", mime_type="application/json", description="One kit's status: counts per stage, rows, redo notes, next step.")
def res_kit(slug: str) -> str:
    try:
        return J(K.Kit(slug).load().status("brief"))
    except K.KitError as err:
        return J({"error": str(err)})
    except Exception as err:  # noqa: BLE001
        return J({"error": f"kit.py cannot be read: {type(err).__name__}: {str(err)[:200]}"})


# ------------------------------------------------------------------ prompts (human shortcuts)
@mcp.prompt(title="Produce an ad from a kit")
def produce_ad(kit: str = "") -> str:
    """The whole production loop of the flow-animation-skill for one kit."""
    return (f"Produce the ad kit '{kit or '<slug>'}' end to end. flow_kit(action='status') first. Phases: if the kit has no kit.py yet, "
            "analyze the reference (flow_analyze) and write kit.py (script slices, cast, DNA, one clip per shot), then flow_kit(action='validate') "
            "until it is clean. Then loop: flow_kit(action='plan') -> flow_generate(kit=..., stage=<first ready stage>) -> flow_wait(batch=...) "
            "until done -> look at the results with flow_view (contact sheet) -> report what is ready and what you would redo -> STOP at the gate "
            "and ask me to review on the kit page -> flow_kit(action='status') reads my approve/redo marks and notes -> rewrite the redo prompts in "
            "kit.py and generate those ids again -> next stage. Sheets before frames, frames before videos. When every video is approved: "
            "flow_kit(action='collect') and give me the deliver folder, prompts.txt and edit_spec.md.")


@mcp.prompt(title="Start a FlowPilot session")
def start() -> str:
    """Orient: status, blockers, pick or create a project, summarise what exists."""
    return ("Call flow_status. Fix every blocker it lists by following its `next` (flow_recover for browser/page; ask me to sign in "
            "if needed). Then flow_recall(what='projects') and pick the project I name (or create one with flow_project(action='create')). "
            "Summarise what exists there (flow_recall(what='history')) and what is unfinished, then propose the next step.")


@mcp.prompt(title="Continue the last project")
def continue_project() -> str:
    """Resume where the previous session stopped."""
    return ("Read flowpilot://session and call flow_status. Open the last project with flow_project. Call flow_recall(what='history') "
            "and flow_wait(all=true, timeout_seconds=0). Report done/running/failed/unreviewed in one short table, view unreviewed "
            "outputs, and continue toward the brief without repeating refused prompts.")


@mcp.prompt(title="Storyboard: images -> 4K -> videos")
def storyboard(concept: str, shots: str = "4", aspect: str = "9:16") -> str:
    """Images per shot, review, 4K, start frames, videos."""
    return (f"Concept: {concept}. Plan {shots} shots with tags s01..s{int(shots):02d}. Generate one image per shot in ONE flow_generate call "
            f"(mode image, aspect_ratio {aspect}). flow_wait until done, flow_view each, flow_annotate best/approve. Then generate the videos in one "
            f"call with start='<tag>@4k' (the server upscales to 4K and uses it as the start frame), 8 s, free Veo model. flow_wait, flow_view the "
            f"sheets, re-prompt only the shots whose error says rephrase, and finish with a table tag -> file path.")


@mcp.prompt(title="Batch of videos")
def batch_videos(brief: str, count: str = "6") -> str:
    """Many varied prompts in one call, tracked to the end."""
    return (f"Write {count} varied prompts for: {brief}. Submit them in ONE flow_generate call (mode video, free model). Loop flow_wait "
            f"until done is true; for each error follow `next` (rephrase on policy, stop on quota, wait on capacity). flow_view the sheets and "
            f"end with a table ref -> file -> one-line review.")


@mcp.prompt(title="Review a batch")
def review(batch: str) -> str:
    """View every finished output of a batch and judge it."""
    return (f"flow_view(targets=[every finished item of batch {batch}]) (sheets for videos). Judge adherence to the prompt and visible "
            f"defects, flow_annotate approve/reject/best, list keep/redo, propose concrete re-prompts for the redo list.")


@mcp.prompt(title="Triage failures")
def triage() -> str:
    """Apply the playbook to every failed item."""
    return ("flow_recall(what='history', include=['errors']). For each failed item read error.next: rephrase -> new prompt under the same tag; "
            "change_reference -> other image; wait_retry -> flow_wait later; stop_quota -> stop and tell me; human_* -> relay needs_human to me; "
            "check_outputs_then_retry -> flow_recall(what='media') first. Then flow_generate the fixed items in one call.")


@mcp.prompt(title="Recover when stuck")
def recover() -> str:
    """The stuck playbook."""
    return ("flow_status(detail='full'). flow_recover(level='auto'). If a blocker needs a human, tell me exactly what to do in the Chrome "
            "window and poll flow_status every 60 s until ready. Then flow_recover(level='resume') and flow_wait(all=true) to report what survived.")


@mcp.prompt(title="Hand off to the next session")
def handoff() -> str:
    """Write a 5-line brief into the ledger."""
    return "Write a 5-line state summary and the next steps into the project brief with flow_annotate(brief=...), so the next session starts informed."


# A session with no request in flight and no open GET stream for 2 h is closed (a live Claude session keeps its GET
# stream open). Without this, clients that never DELETE their session filled all slots and every new one got 503
# "Too many open sessions" until a restart (2026-10-29).
MCP_SESSION_IDLE_S = 2 * 3600
MCP_MAX_SESSIONS = 500
mcp_app = mcp.streamable_http_app(streamable_http_path="/", json_response=False, stateless_http=False,
                                  session_idle_timeout=MCP_SESSION_IDLE_S, max_sessions=MCP_MAX_SESSIONS)
