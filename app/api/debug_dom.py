"""Dev-only DOM inspection — how we adapt when Google Flow changes its UI.

Flow is a third-party app we drive by selector; when Google ships a redesign
(e.g. the React -> Angular rewrite of 2026-09) every selector must be re-derived
from the live page. These endpoints make that a two-minute job instead of a
guessing game. Localhost-only tooling; not part of the client-facing contract.

  POST /api/debug-eval  {js, tab}            -> evaluate JS on a tab
  GET  /api/debug-dom?selector=&tab=&limit=  -> outerHTML of matching nodes
"""
from fastapi import APIRouter, Body

from app.api.helpers import fail, ok
from app.engine.state import STATE
from app.logger import LOG
from app.services.locks import engine_lock

router = APIRouter()


def _pick(tab: str):
    return STATE.scan_page if tab == "scan" else STATE.active_page


@router.post("/api/debug-eval")
async def debug_eval(payload: dict = Body(default={})):
    code = payload.get("js") or ""
    tab = (payload.get("tab") or "gen").lower()
    if not code:
        return fail("js is required", status=400)
    page = _pick(tab)
    if not page:
        return fail(f"{tab} tab not open", status=400)
    try:
        async with engine_lock:
            result = await page.evaluate(code)
        return ok(result=result)
    except Exception as e:
        LOG.error(f"debug-eval failed: {e}")
        return fail(str(e))


@router.post("/api/debug-act")
async def debug_act(payload: dict = Body(default={})):
    """Dev-only: run a short script of REAL input on a tab and report each step.

    Angular Material overlays (pickers, menus, the prompt's @ menu) only react
    to genuine pointer / keyboard events, so probing how Flow behaves needs
    real input, not el.click(). Steps (one key each):
      {"click": "<js returning an element>"}   real pointer move + click
      {"hover": "<js returning an element>"}
      {"type": "text", "delay": 40}            keyboard typing
      {"press": "Enter"}                       one key
      {"wait": 500}                            milliseconds
      {"eval": "<js>"}                         result is returned
      {"shot": "label"}                        screenshot -> /debug/screenshots/...
      {"upload": "<js returning an element>", "files": ["C:/path.png"]}
                                               click it and answer the OS file chooser
    """
    import asyncio
    import time

    from app.config import CFG
    from app.engine.human import human_move_and_click

    tab = (payload.get("tab") or "gen").lower()
    steps = payload.get("steps") or []
    page = _pick(tab)
    if not page:
        return fail(f"{tab} tab not open", status=400)

    async def element(code: str):
        handle = await page.evaluate_handle(code)
        el = handle.as_element()
        if not el:
            raise RuntimeError("the script returned no element")
        return el

    out: list[dict] = []
    async with engine_lock:
        for step in steps:
            res: dict = {"step": {k: (v[:80] if isinstance(v, str) else v) for k, v in step.items()}}
            try:
                if "upload" in step:
                    el = await element(step["upload"])
                    async with page.expect_file_chooser(timeout=float(step.get("timeout", 10000))) as fc:
                        await human_move_and_click(page, el, LOG)
                    await (await fc.value).set_files(step.get("files") or [])
                elif "click" in step:
                    await human_move_and_click(page, await element(step["click"]), LOG)
                elif "hover" in step:
                    await (await element(step["hover"])).hover()
                elif "type" in step:
                    await page.keyboard.type(step["type"], delay=float(step.get("delay", 40)))
                elif "press" in step:
                    await page.keyboard.press(step["press"])
                elif "wait" in step:
                    await asyncio.sleep(float(step["wait"]) / 1000)
                elif "eval" in step:
                    res["result"] = await page.evaluate(step["eval"])
                elif "shot" in step:
                    name = f"act_{step['shot'] or 'shot'}_{int(time.time() * 1000)}.png"
                    CFG.debug_screenshots_path.mkdir(parents=True, exist_ok=True)
                    await page.screenshot(path=str(CFG.debug_screenshots_path / name))
                    res["url"] = f"/debug/screenshots/{name}"
                    res["path"] = str(CFG.debug_screenshots_path / name)
                res["ok"] = True
            except Exception as e:
                res.update(ok=False, error=str(e))
                out.append(res)
                if step.get("optional"):
                    continue
                break
            out.append(res)
    return ok(steps=out)


@router.get("/api/debug-dom")
async def debug_dom(selector: str = "", tab: str = "gen", limit: int = 3, maxLen: int = 6000):
    if not selector:
        return fail("selector is required", status=400)
    page = _pick(tab)
    if not page:
        return fail(f"{tab} tab not open", status=400)
    js = """
    ([sel, limit, maxLen]) => {
      const out = [];
      document.querySelectorAll(sel).forEach((el, i) => {
        if (i >= limit) return;
        let h = el.outerHTML || "";
        if (h.length > maxLen) h = h.slice(0, maxLen) + `…[+${h.length - maxLen} chars]`;
        out.push(h);
      });
      return { count: document.querySelectorAll(sel).length, html: out };
    }
    """
    try:
        async with engine_lock:
            res = await page.evaluate(js, [selector, limit, maxLen])
        return ok(**res)
    except Exception as e:
        return fail(str(e))


@router.post("/api/debug-capture")
async def debug_capture(payload: dict = Body(default={})):
    """Dev-only: record network RESPONSES whose URL contains `urlPattern` for
    `seconds`, optionally after reloading the page (`action: "reload"`), and
    return their bodies (each truncated to `maxBody` chars).

    Exists because Flow's Angular grid no longer exposes a stable id for video
    tiles in the DOM -- only a rotating signed CDN token -- so the mapping from
    what we can SEE (the token) to what Flow actually calls the clip (a UUID)
    has to be read from Flow's own RPC traffic.
    """
    import asyncio

    pattern = payload.get("urlPattern") or "batchexecute"
    seconds = float(payload.get("seconds") or 8)
    action = (payload.get("action") or "none").lower()
    max_body = int(payload.get("maxBody") or 300_000)
    tab = (payload.get("tab") or "gen").lower()
    page = _pick(tab)
    if not page:
        return fail(f"{tab} tab not open", status=400)

    captured: list[dict] = []

    async def on_response(resp):
        try:
            if pattern not in resp.url:
                return
            try:
                body = await resp.text()
            except Exception as err:  # body already gone / binary
                body = f"<unreadable: {err}>"
            captured.append({
                "url": resp.url[:400],
                "status": resp.status,
                "len": len(body),
                "body": body[:max_body],
            })
        except Exception as err:
            LOG.warn(f"debug-capture listener error: {err}")

    page.on("response", on_response)
    try:
        async with engine_lock:
            if action == "reload":
                await page.reload(wait_until="domcontentloaded")
            await asyncio.sleep(seconds)
            # Snapshot what the grid shows NOW, in the same session as the
            # captured traffic, so tokens can be correlated with bodies.
            tokens = await page.evaluate(
                r"""() => [...document.querySelectorAll('flow-grid-tile-container img')].map(i => ({
                       mid: i.getAttribute('data-media-id'),
                       tok: ((i.getAttribute('src')||'').match(/\/asb\/([^=?]+)/)||[])[1] || null,
                       video: !!i.closest('flow-video-tile')
                   })).filter(x => x.tok || x.mid)"""
            )
    finally:
        try:
            page.remove_listener("response", on_response)
        except Exception:
            pass
    return ok(count=len(captured), responses=captured, visibleTiles=tokens)


@router.post("/api/debug-media-probe")
async def debug_media_probe(payload: dict = Body(default={})):
    """Dev-only: HOW does Flow deliver one media item's bytes right now?

    Opens the project on the SCAN tab, scrolls the tile into view, hovers it
    with a real pointer and records for `seconds`: every response whose URL or
    content-type looks like media (plus batchexecute), the signed URL / thumb
    URL the data feed knows before and after, and any <video> in the tile.
    This is how the media-source ladder (app/engine/media_source.py) was
    derived; run it again whenever Flow changes how it serves media.
    """
    import asyncio
    import time

    from app.engine.js_assets import js
    from app.engine.projects import ensure_in_project
    from app.services.flow_rpc import STORE as RPC, ensure_records
    from app.services.scanner import scan_scope

    project_id = payload.get("projectId")
    media_name = payload.get("mediaName")
    seconds = float(payload.get("seconds") or 6)
    if not project_id or not media_name:
        return fail("projectId and mediaName are required", status=400)
    mid = RPC.resolve_media_name(media_name) or media_name
    seen: list[dict] = []

    def on_response(resp):
        try:
            url = resp.url
            ctype = (resp.headers or {}).get("content-type", "")
        except Exception:
            return
        if "google-analytics" in url or "gstatic.com" in url:
            return
        if (mid in url or "/asb/" in url or "flow-content" in url or "batchexecute" in url
                or ctype.startswith(("video/", "image/"))):
            seen.append({"t": round(time.time(), 3), "url": url[:300], "status": resp.status,
                         "type": ctype[:60], "range": (resp.headers or {}).get("content-range")})

    try:
        async with scan_scope(LOG) as page:
            nav = await ensure_in_project(project_id, LOG)
            if not nav.get("ok"):
                return fail(nav.get("error", "could not open the project"), status=400)
            await ensure_records(page, project_id, LOG)
            before = {"signed": RPC.signed_url(mid), "thumb": RPC.thumb_url(mid), "records": RPC.count(project_id)}
            locator = RPC.locators_for(mid) or [media_name]
            page.on("response", on_response)
            hovered = False
            try:
                reached = await page.evaluate(js("scroll_to_media"), {"mediaName": locator})
                handle = await page.evaluate_handle(js("find_tile"), {"mediaName": locator})
                el = handle.as_element()
                if el:
                    await el.scroll_into_view_if_needed(timeout=3000)
                    await el.hover(timeout=3000)
                    hovered = True
                await asyncio.sleep(seconds)
                videos = await page.evaluate(
                    "(locs) => [...document.querySelectorAll('flow-grid-tile-container')]"
                    ".filter(t => [...t.querySelectorAll('img')].some(i => locs.some(loc => i.getAttribute('data-media-id') === loc"
                    " || (i.getAttribute('src') || '').indexOf(loc) !== -1)))"
                    ".flatMap(t => [...t.querySelectorAll('video')].map(v => ({src: (v.getAttribute('src') || '').slice(0, 300),"
                    " currentSrc: (v.currentSrc || '').slice(0, 300), readyState: v.readyState,"
                    " sources: [...v.querySelectorAll('source')].map(s => (s.getAttribute('src') || '').slice(0, 300))})))",
                    locator)
            finally:
                page.remove_listener("response", on_response)
                try:
                    await page.mouse.move(5, 5)
                except Exception:
                    pass
        after = {"signed": RPC.signed_url(mid), "thumb": RPC.thumb_url(mid), "records": RPC.count(project_id)}
        return ok(mediaId=mid, locator=locator, reached=reached, hovered=hovered,
                  before=before, after=after, videos=videos, responses=seen)
    except Exception as e:
        LOG.error(f"debug-media-probe failed: {e}")
        return fail(str(e))
