"""TEST 10 - Batch view guarantee on the Angular UI.

Puts the open project into GRID view through the API, then proves that a scan
switches it back to BATCH and reads rows. No generation, no credits.

    python tests\\run.py 10
"""
from __future__ import annotations

from harness import Reporter, aapi, ensure_browser_and_project

NAME = "Test 10 - Batch view guarantee"
DESCRIPTION = "Scans must switch Flow to batch view (and refuse to run if they cannot)."


async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)
    if not ensure_browser_and_project(rep, project_url):
        return rep.summary()

    r = await aapi("/api/view-settings", "POST", {"viewMode": "grid"}, timeout=120)
    rep.check(r.get("success") is True, "Switch the project to GRID view", r.get("error", ""))

    r = await aapi("/api/ensure-batch-view", "POST", {}, timeout=120)
    rep.check(r.get("success") is True and r.get("switched") is True,
              "ensure-batch-view switched grid -> batch", str({k: r.get(k) for k in ("switched", "error")}))

    r = await aapi("/api/view-settings", "POST", {"viewMode": "grid"}, timeout=120)
    rep.check(r.get("success") is True, "Back to GRID view for the scan test", r.get("error", ""))

    r = await aapi("/api/project-scan", "POST", {}, timeout=900)
    gens = r.get("generations") or []
    rep.check(r.get("success") is True and len(gens) > 0,
              "project-scan from grid view still returns rows (it switched to batch first)", f"{len(gens)} row(s)")

    r = await aapi("/api/view-settings", "POST", {"viewMode": "batch"}, timeout=120)
    rep.check(r.get("success") is True, "Leave the project in BATCH view", r.get("error", ""))
    return rep.summary()
