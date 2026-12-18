"""TEST 06 — Local-first project sync + the activity terminal.

Fast and FREE (no generations). Proves the "don't re-scan everything every time"
behaviour and the Terminal-tab data:

  * /api/project-list reads the local library instantly (source=local)
  * /api/sync-projects reads the account's project list from Flow's own
    endpoint; a partial (incremental) read never flags deletions
  * a full re-sync (opt-in) reads every page and may report deletions
  * /api/activity records every call with the right local-vs-flow source badge
  * /api/validate-settings names the exact bad field

    python tests\run.py 06
    python tests\run.py 06 --opt full=true      # also run a full re-sync
"""
from __future__ import annotations

import time

from harness import Reporter, aapi, ensure_browser_and_project


NAME = "Test 06 — Project sync (local-first) + activity terminal"
DESCRIPTION = "Incremental vs full sync, cached project-list, and per-request local/flow activity tagging."
VEO = "Veo 3.1 - Lite [Lower Priority]"


async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)

    # ---- 1. cached list is instant and browserless ----
    t0 = time.monotonic()
    res = await aapi("/api/project-list", timeout=30)
    dt = (time.monotonic() - t0) * 1000
    rep.check(res.get("success") is True and isinstance(res.get("projects"), list),
              "project-list returns the cached library", f"{len(res.get('projects', []))} projects")
    rep.check(dt < 2000, "project-list is fast (disk, no browser)", f"{dt:.0f} ms")
    baseline = len(res.get("projects", []))

    # ---- 2. validation names the exact field (no browser) ----
    v = await aapi("/api/validate-settings", "POST",
                   {"mode": "video", "modelName": VEO, "aspectRatio": "1:1", "seconds": "10s"}, timeout=30)
    errs = v.get("errors") or {}
    rep.check(v.get("valid") is False and "aspectRatio" in errs and "seconds" in errs,
              "validate-settings names the bad fields", f"errors={list(errs.keys())}")
    v2 = await aapi("/api/validate-settings", "POST",
                    {"mode": "video", "modelName": VEO, "aspectRatio": "9:16", "seconds": "6s"}, timeout=30)
    rep.check(v2.get("valid") is True, "validate-settings accepts a legal request", "")

    # ---- 3. incremental sync is fast and never marks deletions ----
    if ensure_browser_and_project(rep, project_url):
        t0 = time.monotonic()
        inc = await aapi("/api/sync-projects", "POST", {"mode": "incremental"}, timeout=180)
        dt = time.monotonic() - t0
        # An incremental sync becomes full on an account's first sync and once a day.
        rep.check(inc.get("success") is True and inc.get("mode") in ("incremental", "full"),
                  "project-list sync succeeds", f"{inc.get('mode')} · {inc.get('listed')} read · "
                                                f"+{inc.get('addedCount', 0)} new in {dt:.1f}s · {inc.get('source')}")
        rep.check(inc.get("source") == "flow-endpoint", "the list came from Flow's own endpoint", str(inc.get("source")))
        rep.check(inc.get("complete") or not inc.get("deleted"), "a partial read never flags deletions",
                  f"complete={inc.get('complete')} deleted={inc.get('deleted')}")
        rep.check(len(inc.get("projects", [])) >= baseline,
                  "sync keeps (or grows) the project list", f"{len(inc.get('projects', []))} total")

        if options.get("full"):
            rep.info("Running a FULL re-sync (slow)...")
            full = await aapi("/api/sync-projects", "POST", {"mode": "full"}, timeout=600)
            rep.check(full.get("success") is True and full.get("mode") == "full",
                      "full re-sync succeeds", f"+{full.get('addedCount', 0)} new, "
                      f"{len(full.get('deleted', []))} deleted")

    # ---- 4. activity terminal recorded these calls with the right source ----
    act = await aapi("/api/activity?limit=100", timeout=30)
    events = act.get("events", []) if act.get("success") else []
    rep.check(bool(events), "activity terminal has events", f"{len(events)} recorded")

    def _src(path_end: str):
        for e in reversed(events):
            if e.get("path") == path_end:
                return e.get("source")
        return None

    rep.check(_src("/api/project-list") == "local",
              "project-list tagged LOCAL in the terminal", str(_src("/api/project-list")))
    rep.check(_src("/api/validate-settings") == "none",
              "validate-settings tagged NONE (pure compute)", str(_src("/api/validate-settings")))
    if any(e.get("path") == "/api/sync-projects" for e in events):
        rep.check(_src("/api/sync-projects") == "flow",
                  "sync-projects tagged FLOW (live Google hit)", str(_src("/api/sync-projects")))

    return rep.summary()
