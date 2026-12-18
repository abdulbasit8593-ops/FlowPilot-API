"""TEST 07 - Failed-output detection on Flow's grid (offline, free, no server needed).

Builds a page from the markup Google Flow renders for a failed output (its
Angular <flow-error-tile>, captured live on 2026-10-05: a prominent-people
refusal on Veo 3.1 - Lite) next to a healthy image row, and runs both real
grid scanners against it:

  * scan_media_tiles.js          -> state="failed", Flow's message, title and disclaimer
  * scan_project_generations.js  -> the tile failed, the row's failedCount

The API's tracker takes the error itself from Flow's data (code, name,
message); these scanners supply the text of the tile and keep the archive
honest about failed rows.

    python tests\\run.py 07
"""
from __future__ import annotations

import sys
from pathlib import Path

from harness import Reporter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

OFFLINE = True  # no FlowPilot server required

NAME = "Test 07 - Failed-output scanner detection (offline fixture)"
DESCRIPTION = "Runs the real grid scanners against Flow's failed-tile markup; asserts Flow's text is read exactly."

MESSAGE = ("This prompt might violate our policies about generating prominent people. "
           "Please try a different prompt or send feedback.")
DISCLAIMER = "You have not been charged for this generation."

FAILED_ROW = f"""
<div class="batch-container">
  <div class="batch-tiles-section"><div class="tile-row">
    <flow-grid-tile-container aria-label="Man waving at crowd"><flow-tile-container><div class="container" style="width:172px;height:306px">
      <flow-error-tile><div class="error-tile"><div class="error-tile-content">
        <div class="error-message">
          <mat-icon class="mat-icon error-icon google-symbols">warning</mat-icon>
          <div class="error-title">Failed</div>
          <div class="error-subtitle"><span class="error-message-text"><!----> {MESSAGE} <!----></span><span class="disclaimer-message">{DISCLAIMER}</span></div>
        </div>
        <div class="buttons-container">
          <button aria-label="Retry"><mat-icon>refresh</mat-icon></button>
          <button aria-label="Reuse prompt"><mat-icon>undo</mat-icon></button>
          <button aria-label="Delete"><mat-icon>delete_forever</mat-icon></button>
        </div>
      </div></div></flow-error-tile>
    </div></flow-tile-container></flow-grid-tile-container>
  </div></div>
  <flow-batch-info>
    <div class="batch-toolbar"><button aria-label="Download batch"><mat-icon>download</mat-icon></button></div>
    <div class="below-toolbar">
      <flow-expandable-prompt><div class="prompt-text"><span class="text-part">Barack Obama waving at a crowd</span></div></flow-expandable-prompt>
      <div class="metadata"><div class="metadata-row"><span>Veo 3.1 - Lite</span><span>•</span><span>720p</span><span>•</span><span>4s</span><span>•</span><span>9:16</span></div></div>
    </div>
  </flow-batch-info>
</div>
"""

OK_ROW = """
<div class="batch-container">
  <div class="batch-tiles-section"><div class="tile-row">
    <flow-grid-tile-container aria-label="Red apple on table"><flow-tile-container><div class="container">
      <flow-image-tile><img class="image" data-media-id="4f39c159-7eb5-4bec-a8c3-520a4e50c5c1"
        src="https://flow-content.google/image/4f39c159-7eb5-4bec-a8c3-520a4e50c5c1?Expires=1&KeyName=k&Signature=s"></flow-image-tile>
    </div></flow-tile-container></flow-grid-tile-container>
  </div></div>
  <flow-batch-info><div class="below-toolbar">
    <flow-expandable-prompt><div class="prompt-text"><span class="text-part">A single red apple on a white marble table</span></div></flow-expandable-prompt>
    <div class="metadata"><div class="metadata-row"><span>Nano Banana 2</span><span>9:16</span></div></div>
  </div></flow-batch-info>
</div>
"""

PAGE = f"""<!DOCTYPE html><html><body>
<cdk-virtual-scroll-viewport class="tiles-container">{FAILED_ROW}{OK_ROW}</cdk-virtual-scroll-viewport>
</body></html>"""


async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)
    from playwright.async_api import async_playwright

    from app.engine.js_assets import js   # the scripts with their shared partials

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page()
        await page.set_content(PAGE)

        scan = await page.evaluate(js("scan_media_tiles"))
        rep.check(scan.get("ok") is True, "media-tile scanner runs on the fixture", str(scan.get("error") or ""))
        items = scan.get("items", [])
        bad = next((i for i in items if i.get("rowIndex") == 0), {})
        good = next((i for i in items if i.get("rowIndex") == 1), {})
        rep.check(bad.get("state") == "failed", "failed tile detected as state=failed", str(bad.get("state")))
        rep.check(bad.get("errorMessage") == MESSAGE, "Flow's message read verbatim", (bad.get("errorMessage") or "NONE")[:80])
        rep.check(bad.get("errorTitle") == "Failed", "the tile's title read", str(bad.get("errorTitle")))
        rep.check(bad.get("errorDisclaimer") == DISCLAIMER, "the not-charged disclaimer read", str(bad.get("errorDisclaimer")))
        rep.check(bad.get("isGenerationRow") is True and bad.get("rowPrompt") == "Barack Obama waving at a crowd",
                  "failed tile keeps its prompt row", str(bad.get("rowPrompt")))
        rep.check(good.get("state") == "complete" and not good.get("errorMessage")
                  and good.get("mediaName") == "4f39c159-7eb5-4bec-a8c3-520a4e50c5c1",
                  "healthy tile is NOT flagged failed and keeps its media id", str(good.get("state")))

        scan2 = await page.evaluate(js("scan_project_generations"))
        rep.check(scan2.get("ok") is True, "project scanner runs on the fixture", "")
        gens = scan2.get("generations", [])
        g_bad = next((g for g in gens if g.get("rowIndex") == 0), {})
        g_ok = next((g for g in gens if g.get("rowIndex") == 1), {})
        rep.check(g_bad.get("failedCount") == 1, "row reports failedCount=1", str(g_bad.get("failedCount")))
        t_bad = (g_bad.get("tiles") or [{}])[0]
        rep.check(t_bad.get("state") == "failed" and t_bad.get("errorMessage") == MESSAGE,
                  "row tile carries state=failed and Flow's message", (t_bad.get("errorMessage") or "NONE")[:60])
        rep.check(g_bad.get("duration") == "4s" and g_bad.get("aspectRatio") == "9:16",
                  "row metadata read (duration, ratio)", f"{g_bad.get('duration')} {g_bad.get('aspectRatio')}")
        rep.check(g_ok.get("failedCount") == 0 and (g_ok.get("tiles") or [{}])[0].get("state") == "complete",
                  "healthy row reports failedCount=0", "")
        await browser.close()

    return rep.summary()
