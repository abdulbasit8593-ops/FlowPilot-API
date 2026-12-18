"""Dump of the interactive elements on the generation tab (debugging aid behind
GET /api/scan-ui-structure).
"""

from app.engine.browser import refresh_active_page
from app.engine.js_assets import js


async def scan_ui_structure(log):
    page = await refresh_active_page(log)
    if not page:
        return {"ok": False, "error": "Browser not active."}

    log("info", "Scanning active Google Flow DOM UI structure...")
    try:
        structure = await page.evaluate(js("scan_ui_structure"))
        return {"ok": True, "structure": structure}
    except Exception as err:
        log("error", f"Failed in scanUiStructure: {err}")
        return {"ok": False, "error": str(err)}
