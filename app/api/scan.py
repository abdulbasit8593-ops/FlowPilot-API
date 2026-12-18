"""Reading Flow's state.

POST /api/scan-flow-settings   Flow's current settings, read from its settings panel
GET  /api/scan-ui-structure    the interactive elements of the generation tab
GET  /api/debug                failure screenshots taken by the engine
"""
import os

from fastapi import APIRouter

from app.api.helpers import fail, ok
from app.config import CFG
from app.engine.browser import refresh_active_page
from app.engine.flow_state import get_flow_state
from app.engine.ui_scan import scan_ui_structure
from app.logger import LOG
from app.ws import manager
from app.services.locks import engine_lock

router = APIRouter()


@router.post("/api/scan-flow-settings")
async def scan_flow_settings():
    LOG.info("Starting Google Flow settings and frame inputs scan...")
    try:
        async with engine_lock:
            await refresh_active_page(LOG)
            result = await get_flow_state(LOG, True)
        if result["ok"]:
            state = result["state"]
            manager.remember_settings(state)   # later passive status reads reuse model/sub-mode
            ingredients = [i if isinstance(i, str) else (i.get("label") or (i.get("src") or "?")[:60])
                           for i in (state.get("ingredients") or [])]
            LOG.success(f"""
  ╔══════════════════════════════════════════════════════════╗
  ║                 GOOGLE FLOW CURRENT SETTINGS             ║
  ╚══════════════════════════════════════════════════════════╝
  - Generation Mode:  {(state.get("mode") or "Unknown").upper()}
  - Sub-Mode:         {(state.get("subMode") or "Unknown").upper()}
  - Model:            {state.get("activeModel") or "Default Model"}
  - Aspect Ratio:     {state.get("aspectRatio") or "Default"}
  - Duration:         {state.get("seconds") or "Default"}
  - Quantity:         {state.get("quantity") or "Default"}
  - Start Frame:      {state.get("startFrameImage") or "None"}
  - End Frame:        {state.get("endFrameImage") or "None"}
  - Ingredients:      {", ".join(ingredients) if ingredients and len(ingredients) > 0 else "None"}
  - Prompt:           "{state.get("promptText") or "(empty)"}"
  - Active View:      {(state.get("activeViewMode") or "grid").upper()}
      """)
            return ok(flowState=state)
        return fail(result["error"])
    except Exception as e:
        LOG.error(f"Unhandled scan-flow-settings exception: {e}")
        return fail(str(e))


@router.get("/api/scan-ui-structure")
async def scan_ui_structure_route():
    LOG.info("Client requested active Google Flow DOM UI structure scan.")
    try:
        async with engine_lock:
            await refresh_active_page(LOG)
            result = await scan_ui_structure(LOG)
        if result["ok"]:
            structure = result["structure"]
            LOG.success(
                f"Scanned {len(structure['elements'])} interactive elements from {structure.get('title') or 'active tab'}."
            )

            filtered = [
                el
                for el in structure["elements"]
                if el.get("tag") in ("button", "input", "a", "video") or el.get("role") == "textbox"
            ]
            summary_lines = []
            for el in filtered[:20]:
                role_part = f'role="{el.get("role")}"' if el.get("role") else ""
                classes = ", ".join(el.get("classes") or [])
                summary_lines.append(
                    f'  [#{el.get("index")}] <{el.get("tag")}> {role_part} text="{el.get("text")}" classes=[{classes}]'
                )
            elements_summary = "\n".join(summary_lines)

            LOG.info(
                f"\n  ╔══════════════════════════════════════════════════════════╗\n  ║                 SCANNED INTERACTIVE ELEMENTS             ║\n  ╚══════════════════════════════════════════════════════════╝\n{elements_summary}\n  ... and {max(0, len(structure['elements']) - 20)} more elements."
            )

            return ok(structure=structure)
        return fail(result["error"])
    except Exception as e:
        LOG.error(f"Unhandled scan-ui-structure exception: {e}")
        return fail(str(e))


@router.get("/api/debug")
async def debug():
    debug_dir = CFG.debug_screenshots_path
    if not debug_dir.exists():
        return ok(screenshots=[])

    files = os.listdir(debug_dir)
    screenshots = [f for f in files if f.lower().endswith(".png")]
    return ok(screenshots=screenshots)
