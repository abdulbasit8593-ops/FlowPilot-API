"""Bridge routes: the extension's WebSocket, the engine's DevTools endpoint and the bridge status.

/ext/ws    only the FlowPilot extension (Origin chrome-extension://...). A web page can never connect: browsers always
           send their page's Origin on a WebSocket.
/ext/cdp   only this server's own Playwright: no Origin header and the per-process token. Anything that could reach it
           could run code in the user's signed-in Flow tab, so a web page must never get in.
"""
from __future__ import annotations

import hmac

from fastapi import APIRouter, WebSocket

from app.bridge import engine
from app.bridge.relay import LINK, RELAY

router = APIRouter()


@router.websocket("/ext/ws")
async def extension_ws(ws: WebSocket):
    origin = ws.headers.get("origin") or ""
    if not origin.startswith("chrome-extension://"):
        await ws.close(code=4403)
        return
    await LINK.serve(ws)


@router.websocket("/ext/cdp")
async def devtools_ws(ws: WebSocket):
    token = ws.query_params.get("token") or ""
    if ws.headers.get("origin") or not hmac.compare_digest(token, engine.RELAY_TOKEN):
        await ws.close(code=4403)
        return
    await RELAY.serve(ws)


@router.get("/api/ext/status")
async def ext_status():
    return {"success": True, **engine.status()}


@router.get("/api/ext/whoami")
async def ext_whoami():
    from app import datalock
    from app.config import CFG
    return {"success": True, "app": "FlowPilot-Extension", "port": CFG.port, "mode": datalock.MODE.mode}


@router.post("/api/ext/show-flow")
async def ext_show_flow():
    """Bring FlowPilot's Flow window forward (the popup's "Show the Flow window" button)."""
    from app.engine.state import STATE
    page = STATE.active_page
    if page is None:
        return {"success": False, "error": "No FlowPilot tab is open yet."}
    tab = next((t for t in RELAY.tabs.values() if page.url and t.url == page.url), None) \
        or next(iter(RELAY.tabs.values()), None)
    if tab is None:
        return {"success": False, "error": "No FlowPilot tab is open yet."}
    await LINK.job("focusTab", tabId=tab.tab_id)
    return {"success": True}


@router.post("/api/ext/test-download")
async def ext_test_download(payload: dict):
    """Developer check of the download path through the extension: clicks the element `click` (JS returning an
    element) on the generation tab while the engine waits for a browser download, and returns the file it got."""
    from pathlib import Path

    from app.engine.state import STATE
    page = STATE.active_page
    if page is None:
        return {"success": False, "error": "No FlowPilot tab."}
    STATE.capturing_downloads += 1
    try:
        el = (await page.evaluate_handle(payload.get("click") or "null")).as_element()
        if el is None:
            return {"success": False, "error": "click returned no element"}
        from app.logger import LOG
        async with page.expect_download(timeout=float(payload.get("timeout", 30000))) as info:
            await el.click(no_wait_after=True)
            LOG.info("test-download: clicked")
        dl = await info.value
        LOG.info(f"test-download: download event {dl.suggested_filename}")
        path = await dl.path()
        LOG.info(f"test-download: file {path}")
        return {"success": True, "suggested": dl.suggested_filename, "bytes": Path(path).stat().st_size,
                "head": Path(path).read_bytes()[:40].decode("utf-8", "replace")}
    except Exception as err:
        return {"success": False, "error": str(err)[:300]}
    finally:
        STATE.capturing_downloads = max(0, STATE.capturing_downloads - 1)
