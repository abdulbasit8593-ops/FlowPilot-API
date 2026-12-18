"""Detailed in-project scan: every generation (scroll-swept, not just visible),
with stable project + generation ids from the registry.
"""
from __future__ import annotations

import asyncio

from app.engine.human import capture_failure, random_delay
from app.engine.js_assets import js
from app.engine.location import classify_location
from app.engine.state import STATE
from app.engine.pagectx import current_page
from app.services.registry import registry
from app.services.flow_rpc import STORE as RPC, ensure_records
from app.services.progress import NOOP


async def _scan_once(log) -> dict:
    if not current_page():
        return {"ok": False, "error": "Browser not active."}
    try:
        result = await current_page().evaluate(js("scan_project_generations"))
        if not isinstance(result, dict):
            result = {"ok": True, "generations": result or []}
        if result.get("ok"):
            pid = classify_location(current_page().url).get("projectId")
            for g in result.get("generations") or []:
                RPC.enrich_generation(pid, g)
        return result
    except Exception as err:
        log("error", f"Failed in scanProjectGenerations: {err}")
        return {"ok": False, "error": str(err)}


def _row_media(gen: dict) -> set:
    """The stable media ids a row is showing right now."""
    out = set()
    for t in gen.get("tiles", []):
        mn = t.get("mediaName") or t.get("editId")
        if mn:
            out.add(mn)
    return out


def _fallback_key(gen: dict) -> str:
    """For a row with no media yet (still generating): the best stable-ish
    description we have. Such a row gains real media ids once it finishes.

    Deliberately excludes the tile count -- it grows as the row's tiles render,
    which would split ONE in-flight generation into several entries."""
    return "pp:%s|%s" % (
        (gen.get("prompt") or "")[:120],
        gen.get("created") or "",
    )


def _row_key(gen: dict):
    """Dedupe key for rows seen across scroll steps: media identity when the
    row has media, otherwise the in-flight fallback key."""
    media = _row_media(gen)
    return ("m", min(media)) if media else ("pp", gen.get("_ppKey") or _fallback_key(gen))


def _merge_rows(base: dict, new: dict) -> dict:
    """Combine two readings of the SAME row seen at different scroll offsets.
    Tiles are unioned by tile id (a row renders a different subset of its tiles
    depending on how much of it is on screen) and scalar fields prefer whichever
    reading actually captured a value."""
    out = dict(base)
    tiles = {t.get("tileId"): t for t in base.get("tiles", []) if t.get("tileId")}
    order = [t.get("tileId") for t in base.get("tiles", []) if t.get("tileId")]
    for t in new.get("tiles", []):
        tid = t.get("tileId")
        if not tid:
            continue
        if tid not in tiles:
            tiles[tid] = t
            order.append(tid)
        elif not tiles[tid].get("mediaName") and t.get("mediaName"):
            tiles[tid] = t
    out["tiles"] = [tiles[i] for i in order]
    for f in ("prompt", "model", "aspectRatio", "duration", "resolution",
              "created", "references", "mode"):
        if not out.get(f) and new.get(f):
            out[f] = new[f]
    out["tileCount"] = len(out["tiles"])
    out["likedCount"] = sum(1 for t in out["tiles"] if t.get("liked"))
    out["failedCount"] = sum(1 for t in out["tiles"] if t.get("state") == "failed")
    return out


async def sweep_project_generations(log, max_steps: int = 800, settle_s: float = 0.4,
                                    deadline_s: float = 300.0, progress=None) -> dict:
    """Scroll the project grid top-to-bottom, capturing EVERY generation (the
    grid virtualizes, so a viewport scan misses off-screen rows). Caller holds
    the engine lock. Merges rows seen across steps by their clip-id identity,
    preferring the reading with the most tiles/metadata."""
    page = current_page()
    if not page:
        return {"ok": False, "error": "Browser not active."}
    p = progress or NOOP

    def _tiles_of(merged: dict) -> int:
        return sum(len(g.get("tiles", [])) for g in merged.values())

    original_top = 0
    started = False
    try:
        start = await page.evaluate(js("grid_scroll_state"))
        if not start.get("found"):
            return {"ok": False, "gridMissing": True, "error": "Project grid not visible."}
        original_top = start.get("scrollTop") or 0

        merged: dict[str, dict] = {}
        order: list[str] = []
        alias: dict[str, str] = {}   # media id -> merge key

        import time
        deadline = time.monotonic() + deadline_s
        started = True
        await page.evaluate(js("grid_scroll_to"), 0)
        await random_delay(int(settle_s * 1000), int(settle_s * 1000) + 150)

        def _absorb(g: dict) -> None:
            """Merge one scanned row into the accumulator by MEDIA IDENTITY.

            Position cannot be used: the CDK viewport only renders a window of
            rows, so a row's index restarts at 0 on every scan and the same
            index means a different generation at each scroll offset. Two
            readings belong to the same generation when they share ANY media
            id -- which also lets a row seen half-rendered merge with the same
            row seen in full later."""
            media = _row_media(g)
            hits = []
            for m in media:
                k = alias.get(m)
                if k and k not in hits:
                    hits.append(k)

            if hits:
                key = min(hits, key=lambda k: order.index(k))
                merged[key] = _merge_rows(merged[key], g)
                # This row bridged rows we had thought separate: fold them in.
                for other in hits:
                    if other == key:
                        continue
                    merged[key] = _merge_rows(merged[key], merged.pop(other))
                    order.remove(other)
                    for m, k in list(alias.items()):
                        if k == other:
                            alias[m] = key
            else:
                key = next(iter(sorted(media))) if media else (g.get("_ppKey") or _fallback_key(g))
                if media:
                    # A row we first saw while it was still generating (keyed by
                    # prompt) may have finished between two steps: adopt that
                    # entry instead of emitting the generation twice.
                    base = _fallback_key(g)
                    old = next((k for k in order if k.startswith(base) and not _row_media(merged[k])), None)
                    if old is not None:
                        merged[key] = _merge_rows(merged.pop(old), g)
                        order[order.index(old)] = key
                        for m_, k_ in list(alias.items()):
                            if k_ == old:
                                alias[m_] = key
                    elif key in merged:
                        merged[key] = _merge_rows(merged[key], g)
                    else:
                        merged[key] = g
                        order.append(key)
                elif key in merged:
                    merged[key] = _merge_rows(merged[key], g)
                else:
                    merged[key] = g
                    order.append(key)

            for m in _row_media(merged[key]):
                alias[m] = key

        reached_bottom = False
        scans_ok = 0
        step = 0
        while step < max_steps:
            step += 1
            scan = await _scan_once(log)
            if scan.get("gridMissing") and scans_ok == 0:
                return {"ok": False, "gridMissing": True, "error": scan.get("error") or "Project grid not visible."}
            if scan.get("ok"):
                scans_ok += 1
                rows = scan.get("generations", [])
                # Two in-flight rows with the same prompt (same day) must stay
                # two rows: number them by their order in this reading.
                ordinals: dict[str, int] = {}
                for g in rows:
                    if not _row_media(g):
                        base = _fallback_key(g)
                        n = ordinals.get(base, 0)
                        ordinals[base] = n + 1
                        g["_ppKey"] = f"{base}#{n}"
                for g in rows:
                    _absorb(g)

                if step % 5 == 0:
                    p.step("sweep", f"step {step} · {len(order)} rows · {_tiles_of(merged)} tiles", source="scan tab",
                           step=step, rows=len(order), tiles=_tiles_of(merged))

            pos = await page.evaluate(js("grid_scroll_state"))
            if not pos.get("found"):
                log("warn", "The grid disappeared mid-sweep - the result is marked incomplete.")
                break
            top = pos.get("scrollTop") or 0
            ch = pos.get("clientHeight") or 0
            sh = pos.get("scrollHeight") or 0
            if ch <= 0 or top + ch >= sh - 4:
                # Flow lazy-loads further pages at the bottom: wait, re-check,
                # and only then call it the end.
                await random_delay(1100, 1400)
                again = await page.evaluate(js("grid_scroll_state"))
                if (again.get("scrollHeight") or 0) > sh + 50 and time.monotonic() < deadline:
                    continue
                reached_bottom = True
                break
            if time.monotonic() > deadline:
                log("warn",
                    f"Project sweep hit its {deadline_s:.0f}s time limit after {step} step(s) "
                    f"with {len(order)} generation(s) so far - the result is marked incomplete.")
                break
            await page.evaluate(js("grid_scroll_to"), top + max(240, int(ch * 0.6)))
            await random_delay(int(settle_s * 1000), int(settle_s * 1000) + 150)
            after = await page.evaluate(js("grid_scroll_state"))
            if (after.get("scrollTop") or 0) <= top:
                reached_bottom = True
                break
        else:
            log("warn",
                f"Project sweep stopped at its {max_steps}-step limit with {len(order)} "
                f"generation(s) - the result is marked incomplete.")

        if scans_ok == 0:
            return {"ok": False, "error": "Could not read any generations."}

        pid = classify_location(page.url).get("projectId")
        out = []
        for k in order:
            g = merged[k]
            g.pop("_ppKey", None)
            # Records for rows near the top can arrive in a LATER data page that
            # Flow fetched while we scrolled: resolve once more on the merged result.
            RPC.enrich_generation(pid, g)
            out.append(g)
        p.step("sweep",
               f"{'reached the bottom' if reached_bottom else 'stopped early'} · {len(out)} rows · "
               f"{sum(len(g.get('tiles', [])) for g in out)} tiles",
               source="scan tab", step=step, rows=len(out), tiles=sum(len(g.get("tiles", [])) for g in out),
               complete=reached_bottom)
        return {
            "ok": True,
            "generations": out,
            "complete": reached_bottom,
        }
    except Exception as err:
        log("warn", f"Project generation sweep failed: {err}")
        return {"ok": False, "error": str(err)}
    finally:
        if started:
            try:
                await page.evaluate(js("grid_scroll_to"), original_top)
            except Exception:
                pass


async def scan_project(log, inject: bool = False, progress=None) -> dict:
    """Full detailed scan of the currently-open project: sweeps all generations,
    assigns/looks-up stable project + generation ids, optionally stamps the ids
    onto the page. Caller holds the engine lock."""
    page = current_page()
    if not page:
        return {"ok": False, "error": "Browser not active."}

    loc = classify_location(page.url)
    if loc["area"] != "project" or not loc.get("projectId"):
        return {"ok": False, "error": "Not inside a project — open one first (POST /api/open-project)."}
    project_id = loc["projectId"]
    p = progress or NOOP

    try:
        # The scanner only works in batch view — guarantee it before scanning.
        from app.engine.settings import ensure_batch_view
        bv = await ensure_batch_view(log)
        if not bv.get("ok"):
            return {"ok": False, "error": bv.get("error")}
        p.step("batch-view",
               "batch view: " + ("switched to batch" if bv.get("switched") else f"already {bv.get('mode') or 'batch'}"),
               source="scan tab", switched=bool(bv.get("switched")))
        await ensure_records(page, project_id, log)
        p.step("records", f"Flow data feed: {RPC.count(project_id)} media records for this project",
               source="Flow data feed", records=RPC.count(project_id))

        swept = await sweep_project_generations(log, progress=p)
        if not swept.get("ok"):
            if swept.get("gridMissing"):
                # Empty project — still register it as seen.
                proj = registry.touch_project(project_id)
                registry.bump_scan(project_id, 0)
                return {"ok": True, "projectId": project_id, "project": proj,
                        "generations": [], "complete": True, "note": "Empty project (no generations)."}
            return swept

        gens = swept["generations"]
        proj = registry.touch_project(project_id)

        downloaded = registry.downloaded_media(project_id)
        out_gens = []
        mapping: dict[str, str] = {}
        for g in gens:
            # Full-sweep rows are AUTHORITATIVE: they replace each record's
            # id-set and tiles, so any past mis-scan self-heals on rescan.
            reg = registry.register_generation(project_id, g, authoritative=True)
            g["uid"] = reg["uid"]
            g["firstSeenAt"] = reg["firstSeenAt"]
            g["seenBefore"] = reg["seenBefore"]
            for t in g.get("tiles", []):
                mn = t.get("mediaName")
                t["downloaded"] = bool(mn and mn in downloaded)
                t["clipUrl"] = (
                    f"/api/clip?name={mn}&projectId={project_id}" if mn else None
                )
                # thumbnail via project-scoped proxy (uses the archived copy when present)
                tn = t.get("thumbName") or mn
                t["thumbUrl"] = (
                    f"/api/media-image?name={tn}&thumbnail=true&projectId={project_id}" if tn else None
                )
                for k in ("editId", "tileId", "mediaName"):
                    if t.get(k):
                        mapping[t[k]] = reg["uid"]
            g["downloadedCount"] = sum(1 for t in g.get("tiles", []) if t.get("downloaded"))
            out_gens.append(g)

        # Record the Flow order (top-to-bottom = newest first) and annotate each
        # generation with its position, so downstream JSON keeps the sequence.
        # Only a COMPLETE sweep may rewrite the persisted order/count: a partial
        # one would silently shrink the project on disk.
        for i, g in enumerate(out_gens):
            g["flowOrder"] = i
        if swept.get("complete"):
            registry.set_order(project_id, [g["uid"] for g in out_gens])
            registry.bump_scan(project_id, len(out_gens))
        else:
            log("warn", f"Partial sweep ({len(out_gens)} rows) - the stored project order was NOT rewritten.")
        # A COMPLETE sweep rebuilds the stamp index from scratch — stale entries
        # from old mis-scans would keep stamping wrong uids on the page — and
        # drops ghost records (mid-flight rows whose ids were re-minted by a
        # reload before they finished; they never produced media or an error).
        dead = []
        if swept.get("complete"):
            registry.set_clip_index(project_id, mapping)
            dead = registry.prune_ghosts(project_id, {g["uid"] for g in out_gens})
            if dead:
                log("warn", f"Pruned {len(dead)} stale record(s) (ghosts or pre-identity duplicates): "
                            f"{', '.join(dead)}.")
        matched = sum(1 for g in out_gens if g.get("seenBefore"))
        dead_n = len(dead) if swept.get("complete") else 0
        p.step("registry",
               f"{matched} matched · {len(out_gens) - matched} new · {dead_n} pruned"
               + (" · Flow order rewritten" if swept.get("complete") else " · partial sweep: stored order kept"),
               source="registry", matched=matched, new=len(out_gens) - matched, pruned=dead_n)

        stamped = 0
        if inject and mapping:
            try:
                res = await page.evaluate(js("inject_generation_ids"), mapping)
                stamped = res.get("stamped", 0) if isinstance(res, dict) else 0
            except Exception as err:
                log("warn", f"Could not stamp generation ids: {err}")

        log.success(
            f"Scanned project {proj['uid']} ({project_id[:8]}): {len(out_gens)} generation(s), "
            f"{sum(g['tileCount'] for g in out_gens)} clip(s)"
            + (f", stamped {stamped}" if inject else "")
            + (" [complete]" if swept.get("complete") else " [partial]")
        )
        visible_ids = {t.get("mediaName") for g in out_gens for t in g.get("tiles", []) if t.get("mediaName")}
        unresolved = sum(g.get("unresolvedTiles") or 0 for g in out_gens)
        not_shown = RPC.not_shown(project_id, visible_ids) if RPC.count(project_id) else []
        resolved = sum(1 for g in out_gens for t in g.get("tiles", []) if t.get("rpcKnown"))
        p.step("identity",
               f"{resolved} tiles resolved to Flow ids · {unresolved} unresolved · "
               f"{len(not_shown)} in Flow's data but not in the grid",
               source="Flow data feed", resolved=resolved, unresolved=unresolved, notShown=len(not_shown))
        note = None
        if not out_gens:
            note = "Empty project (no generations)."
        if unresolved:
            note = (f"{unresolved} tile(s) could not be matched to Flow's data records; "
                    f"their identity is a session token that changes on reload.")
        return {
            "ok": True,
            "projectId": project_id,
            "project": proj,
            "generations": out_gens,
            "complete": swept.get("complete", False),
            "stamped": stamped,
            "note": note,
            # What Flow's own data feed says about this project, beyond the grid.
            "rpc": {
                "records": RPC.count(project_id),
                "unresolvedTiles": unresolved,
                "notShownInGridCount": len(not_shown),
                # Present in Flow's project data but rendered nowhere in the grid
                # (trashed, or filtered out of the current view). Reported so
                # nothing Flow knows about is silently dropped.
                "notShownInGrid": not_shown,
            },
        }
    except Exception as err:
        log("error", f"Failed in scanProject: {err}")
        await capture_failure(page, "scan_project", log)
        return {"ok": False, "error": str(err)}


async def scan_incremental(log, max_scroll_steps: int = 20, progress=None, scroll: bool = True) -> dict:
    """Scan only the NEW generations at the top of the grid.

    Google Flow puts new generations at the TOP (row 0). This reads from the top
    down and STOPS at the first generation already in the registry — everything
    below that boundary is old and comes from the cache, so nothing old is
    re-scanned or re-downloaded. Caller holds the engine lock.

    `scroll=False` (the automatic refreshes, 2026-10-29) reads the first screen
    only: when the new rows go past it, nothing is registered (`deferred`), so no
    gap is left under the top rows; a refresh someone asks for reads them all.

    Returns {ok, projectId, newGenerations:[...], boundaryUid, reachedBoundary, deferred?}.
    """
    page = current_page()
    if not page:
        return {"ok": False, "error": "Browser not active."}
    loc = classify_location(page.url)
    if loc["area"] != "project" or not loc.get("projectId"):
        return {"ok": False, "error": "Not inside a project."}
    project_id = loc["projectId"]
    p = progress or NOOP

    original_top = 0
    try:
        from app.engine.settings import ensure_batch_view
        bv = await ensure_batch_view(log)
        if not bv.get("ok"):
            return {"ok": False, "error": bv.get("error")}
        p.step("batch-view",
               "batch view: " + ("switched to batch" if bv.get("switched") else f"already {bv.get('mode') or 'batch'}"),
               source="scan tab", switched=bool(bv.get("switched")))

        # Start at the very top where new generations land.
        start = await page.evaluate(js("grid_scroll_state"))
        original_top = start.get("scrollTop", 0) if start.get("found") else 0
        if start.get("found"):
            await page.evaluate(js("grid_scroll_to"), 0)
            await random_delay(300, 500)

        new_gens: list[dict] = []
        refresh_gens: list[dict] = []   # known rows whose record needs updating
        seen_keys: set = set()
        boundary_uid = None
        reached = False
        deferred = False

        for step in range(max_scroll_steps):
            scan = await _scan_once(log)
            rows = scan.get("generations", []) if scan.get("ok") else []
            for g in rows:
                key = _row_key(g)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                known = registry.is_known_generation(project_id, g)
                if known:
                    # A known row is only a valid BOUNDARY when both the live
                    # row and its stored record are fully settled. An upload or
                    # generation first seen mid-flight (0%, no media yet) is
                    # "known" but stale — refresh it and keep scanning, or its
                    # record would stay a black 0% tile forever.
                    if registry.row_settled(g) and registry.record_settled(project_id, known):
                        boundary_uid = known
                        reached = True
                        break
                    refresh_gens.append(g)
                    continue
                new_gens.append(g)
            if reached:
                break
            # No boundary yet — could be many new; scroll down and keep looking.
            pos = await page.evaluate(js("grid_scroll_state"))
            top = pos.get("scrollTop", 0)
            ch = pos.get("clientHeight", 0)
            sh = pos.get("scrollHeight", 0)
            if ch <= 0 or top + ch >= sh - 4:
                break  # bottom — the whole project is new
            if not scroll:
                deferred = True     # the grid is never scrolled by an automatic refresh: the user watches that window
                break
            if step == 0:
                log("info", f"Incremental scan of {project_id[:8]}: the new rows go past the first screen - "
                            f"scrolling the scan tab's grid to read them.")
            await page.evaluate(js("grid_scroll_to"), top + max(240, int(ch * 0.6)))
            await random_delay(300, 500)

        if deferred:
            p.step("boundary", f"{len(new_gens) + len(refresh_gens)}+ new row(s) go past the first screen - not scrolled",
                   source="scan tab", new=0, refreshed=0, reachedBoundary=False, deferred=True)
            log("info", f"Incremental scan of {project_id[:8]}: {len(new_gens) + len(refresh_gens)}+ new row(s) go past the "
                        f"first screen; the grid is not scrolled for an automatic refresh (each take was saved when it "
                        f"finished). 'Check Flow for new' adds them to the project page.")
            return {"ok": True, "projectId": project_id, "newGenerations": [], "boundaryUid": None,
                    "reachedBoundary": False, "deferred": len(new_gens) + len(refresh_gens)}

        p.step("boundary",
               f"{len(new_gens)} new · {len(refresh_gens)} refreshed · "
               + (f"stopped at known row {boundary_uid}" if reached else "no known row reached (all new, or the step limit)"),
               source="scan tab", new=len(new_gens), refreshed=len(refresh_gens), reachedBoundary=reached)

        # Register new + refreshed rows (top-to-bottom = newest first) and annotate.
        downloaded = registry.downloaded_media(project_id)
        out_new = []
        for is_new, g in [(True, g) for g in new_gens] + [(False, g) for g in refresh_gens]:
            reg = registry.register_generation(project_id, g)
            g["uid"] = reg["uid"]
            g["firstSeenAt"] = reg["firstSeenAt"]
            g["seenBefore"] = reg["seenBefore"]
            g["refreshed"] = not is_new
            for t in g.get("tiles", []):
                mn = t.get("mediaName")
                t["downloaded"] = bool(mn and mn in downloaded)
                t["clipUrl"] = f"/api/clip?name={mn}&projectId={project_id}" if mn else None
                tn = t.get("thumbName") or mn
                t["thumbUrl"] = f"/api/media-image?name={tn}&thumbnail=true&projectId={project_id}" if tn else None
            g["downloadedCount"] = sum(1 for t in g.get("tiles", []) if t.get("downloaded"))
            out_new.append(g)

        # Only genuinely-new generations prepend to the Flow order — refreshed
        # rows already sit in it and must not be reordered.
        registry.prepend_order(
            project_id, [g["uid"] for g in out_new if not g.get("refreshed")]
        )

        if out_new:
            registry.touch_project(project_id)
            n_new = sum(1 for g in out_new if not g.get("refreshed"))
            n_ref = len(out_new) - n_new
            log("info",
                f"Incremental scan: {n_new} new, {n_ref} refreshed generation(s) "
                f"at the top of {project_id[:8]}.")
        return {
            "ok": True,
            "projectId": project_id,
            "newGenerations": out_new,
            "boundaryUid": boundary_uid,
            "reachedBoundary": reached,
        }
    except Exception as err:
        log("error", f"Failed in scanIncremental: {err}")
        return {"ok": False, "error": str(err)}
    finally:
        try:
            await page.evaluate(js("grid_scroll_to"), original_top)
        except Exception:
            pass


async def inject_ids(log) -> dict:
    """Stamp the stored generation uids onto the currently-open project's page,
    without a fresh sweep (uses the registry's clip index)."""
    page = current_page()
    if not page:
        return {"ok": False, "error": "Browser not active."}
    loc = classify_location(page.url)
    if loc["area"] != "project" or not loc.get("projectId"):
        return {"ok": False, "error": "Not inside a project."}
    project_id = loc["projectId"]
    try:
        store = registry._gen_store(project_id)
        mapping = dict(store.get("clipIndex", {}))
        if not mapping:
            return {"ok": True, "stamped": 0, "note": "No generations registered yet — scan first."}
        res = await page.evaluate(js("inject_generation_ids"), mapping)
        stamped = res.get("stamped", 0) if isinstance(res, dict) else 0
        log.success(f"Stamped {stamped} generation id badge(s) onto the Flow page.")
        return {"ok": True, "stamped": stamped}
    except Exception as err:
        log("error", f"Failed in injectIds: {err}")
        return {"ok": False, "error": str(err)}
