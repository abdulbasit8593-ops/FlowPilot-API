"""Batch-level read of the project grid (one entry per row: prompt, tiles,
metadata), used by GET /api/gallery and the liked-video sweep. The in-page
part is app/engine/js/scan_batches.js.
"""
from app.engine.js_assets import js
from app.engine.pagectx import current_page


async def scan_batch_items(log) -> dict:
    """One entry per generation row, each with its tiles. Tiles are identified
    by media id so a caller can dedupe across a scrolling sweep."""
    active_page = current_page()
    if not active_page:
        return {"ok": False, "error": "Browser not active."}

    try:
        from app.engine.settings import ensure_batch_view
        bv = await ensure_batch_view(log)
        if not bv.get("ok"):
            return {"ok": False, "error": bv.get("error")}
        data = await active_page.evaluate(js("scan_batches"))
        if not isinstance(data, list):
            return {"ok": False, "error": "Batch scan returned an unexpected shape."}
        # Token -> UUID identity from Flow's own records (videos have no UUID in the DOM).
        from app.engine.location import classify_location
        from app.services.flow_rpc import STORE as _rpc
        pid = classify_location(active_page.url).get("projectId")
        for b in data:
            if isinstance(b, dict):
                _rpc.resolve_tiles(pid, b.get("tiles") or [])
                first = next((t.get("mediaName") for t in b.get("tiles") or [] if t.get("mediaName")), None)
                if first:
                    b["batchId"] = first
        if not data:
            log("warn", "No generation rows are visible — is a project open and rendered?")
            return {"ok": True, "data": []}
        log("info", f"Scanned {len(data)} batch row(s) from the grid.")
        return {"ok": True, "data": data}
    except Exception as err:
        log("error", f"Failed to scan batch items: {err}")
        return {"ok": False, "error": str(err)}
