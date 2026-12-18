"""Liked-video downloads and Flow's tile Download menu.

download_liked_video        one clip by media id (media-source ladder)
download_all_liked_videos   sweep the project on the scan tab for liked clips,
                            name them after the ClipPilot clip list, download them
_download_via_tile_menu     "More options -> Download" on a tile (Playwright
                            captures the browser download)
"""
import asyncio
import base64
import re
import time
from pathlib import Path

from app.config import CFG
from app.engine.batches import scan_batch_items
from app.engine.browser import refresh_active_page
from app.engine.human import capture_failure, random_delay
from app.engine.js_assets import js
from app.engine.state import STATE

# A ClipPilot line prefix such as "P1 L12 - " at the start of a clip name.
_PREINDEX_RE = re.compile(r"^([PH]\d+\s+L\d+)(\s*-\s*)")


def _now_ms() -> int:
    return int(time.time() * 1000)


def _norm_prompt(s: str) -> str:
    # letters and digits only, lower case
    return re.sub(r"[^a-z0-9]", "", s.strip().lower(), flags=re.IGNORECASE)


_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


async def _download_via_tile_menu(page, media_name, log, resolution: str = "720p",
                                  attempts: int = 3) -> dict:
    """Download a clip through Flow's OWN "More options -> Download" menu.

    Videos in the grid expose only a CDN thumbnail token -- never the media
    UUID that media.getMediaUrlRedirect needs -- so there is no URL we can
    build for them. Flow's menu is the supported path, and Playwright captures
    the resulting browser download.

    The menu is flaky under repeated use: the same clip can download fine on
    one pass and silently do nothing on the next, so each attempt starts from a
    clean overlay state and a failed one is retried rather than reported as a
    missing clip.
    """
    from app.engine.human import human_move_and_click

    last_err = "unknown"
    for attempt in range(1, attempts + 1):
        # Start from a clean slate: a menu left open by a PREVIOUS download
        # leaves a CDK backdrop over the page, which silently swallows the
        # first click on the next tile.
        try:
            await page.evaluate(js("close_popovers"))
        except Exception:
            pass
        await random_delay(400, 700)

        reached = await page.evaluate(js("scroll_to_media"), {"mediaName": media_name})
        if not reached.get("ok"):
            return {"ok": False, "error": reached.get("error") or "Clip not found in the grid."}

        btn = (await page.evaluate_handle(
            js("find_tile_menu_btn"), {"mediaName": media_name})).as_element()
        if not btn:
            shown = media_name[0] if isinstance(media_name, list) and media_name else media_name
            last_err = f"Could not find the options button for clip {shown}."
            continue
        await human_move_and_click(page, btn, log)
        await random_delay(700, 1000)

        item = (await page.evaluate_handle(js("find_menu_item"), {"label": "download"})).as_element()
        if not item:
            last_err = "Google Flow's tile menu has no Download entry."
            continue

        # For videos "Download" is a submenu trigger (aria-haspopup="menu") that
        # opens a quality list; for some media it is the download itself.
        has_popup = (await item.get_attribute("aria-haspopup")) or ""
        quality_text = None
        try:
            if has_popup.lower() in ("menu", "true", "listbox"):
                await human_move_and_click(page, item, log)
                await asyncio.sleep(1.4)
                quality = (await page.evaluate_handle(
                    js("find_download_quality"), {"resolution": resolution})).as_element()
                if not quality:
                    last_err = "Google Flow offered no free download quality for this clip."
                    continue
                quality_text = ((await quality.inner_text()) or "").replace("\n", " ").strip()
                target = quality
            else:
                target = item
            STATE.capturing_downloads += 1
            try:
                async with page.expect_download(timeout=75_000) as dl_info:
                    await human_move_and_click(page, target, log)
                download = await dl_info.value
                tmp = await download.path()   # raises for a failed/cancelled download
            finally:
                STATE.capturing_downloads = max(0, STATE.capturing_downloads - 1)
        except Exception as err:
            last_err = f"Google Flow did not start (or did not finish) a download: {str(err)[:140]}"
            if attempt < attempts:
                log("warn", f"Download attempt {attempt}/{attempts} for this clip produced "
                            f"nothing - retrying with a fresh menu.")
            continue

        try:
            await page.evaluate(js("close_popovers"))
        except Exception:
            pass

        if not tmp:
            last_err = "The download produced no file."
            continue
        return {"ok": True, "tmp": tmp, "suggested": download.suggested_filename,
                "quality": quality_text}

    try:
        await page.evaluate(js("close_popovers"))
    except Exception:
        pass
    return {"ok": False, "error": f"{last_err} (after {attempts} attempts)"}


# Download Liked Video 720p via Fast Direct-Cache Browser Fetch
async def download_liked_video(
    tile_id,
    batch_index,
    resolution="720p",
    log=None,
    download_dir=None,
    custom_filename=None,
):
    page = await refresh_active_page(log)
    if not page:
        return {"ok": False, "error": "Browser not active."}

    log("info", f"Initiating direct-cache download for tile: {tile_id} at index: {batch_index}")
    try:
        # The media-source ladder decides the route: a signed URL from Flow's
        # data feed when known, otherwise a real hover or Flow's Download menu.
        from app.engine.location import classify_location
        from app.engine.media_source import MENU, fetch_media
        from app.services.flow_rpc import STORE as rpc

        media_id = rpc.resolve_media_name(tile_id) or tile_id
        project_id = classify_location(page.url).get("projectId")
        fetched = await fetch_media(project_id, tile_id, log, allow_browser=True, resolution=resolution)
        if not fetched.get("ok"):
            raise Exception(fetched.get("error") or "Download failed.")
        data = fetched["data"]
        suggested = None
        quality = fetched.get("quality") or ("original" if fetched.get("source") != MENU else None)

        default_path = Path(download_dir) if download_dir else CFG.downloads_dir
        default_path.mkdir(parents=True, exist_ok=True)

        # Clean versioned naming or standard unique filename
        # Name the file after what it ACTUALLY is: a "liked" tile can be an
        # image as easily as a clip, and calling a JPEG .mp4 breaks players.
        from app.engine.media_tracker import _media_ext
        ext = (Path(suggested).suffix if suggested else "") or _media_ext(data) or ".mp4"
        filename = custom_filename or f"flowpilot_video_{tile_id[:12]}_{_now_ms()}{ext}"
        target_file_path = default_path / filename

        target_file_path.write_bytes(data)
        log.success(f"Clip saved to: {target_file_path}")
        return {"ok": True, "path": str(target_file_path), "filename": filename,
                "mediaId": media_id if _UUID_RE.match(media_id or "") else None,
                "quality": quality, "bytes": len(data), "source": fetched.get("source")}

    except Exception as err:
        log("error", f"Failed in downloadLikedVideo: {err}")
        await capture_failure(page, f"download_{tile_id}", log)
        return {"ok": False, "error": str(err)}


# Download All Liked Videos Natively in stealth Playwright sequence
async def download_all_liked_videos(resolution="720p", log=None, download_dir=None,
                                    max_steps: int = 400, deadline_s: float = 420.0):
    page = await refresh_active_page(log)
    if not page:
        return {"ok": False, "error": "Browser not active."}

    from app.engine.location import classify_location
    loc = classify_location(page.url)
    if loc.get("area") != "project" or not loc.get("projectId"):
        return {"ok": False, "error": "Not inside a project - open one first (POST /api/open-project)."}

    log("info", f"Initiating scroll-sweep to collect all liked videos at resolution: {resolution}")
    try:
        liked_videos_list = []
        failures: list[dict] = []
        download_deadline = time.monotonic() + max(600.0, deadline_s * 3)
        seen_tile_ids = set()
        scrolled_bottom = False
        last_scroll_top = -1
        sweep_iteration = 0
        truncated = False

        # The sweep (batch view, identity records, scroll-collect) runs on the
        # SCAN tab, so the generation tab the user works in is never scrolled.
        # The scan lock is released before the download loop further down,
        # which takes it again per clip (media-source ladder).
        from app.services.flow_rpc import ensure_records
        from app.engine.projects import ensure_in_project
        from app.services.scanner import scan_scope
        async with scan_scope(log) as page:
            nav = await ensure_in_project(loc["projectId"], log)
            if not nav.get("ok"):
                return {"ok": False, "error": nav.get("error")}
            await ensure_records(page, loc["projectId"], log)

            # Scroll to the very top to start a clean sweep
            await page.evaluate(js("scroll_to_top"))
            await random_delay(1000, 1500)

            # The grid is virtualised: a big project needs a hundred-plus steps to
            # reach the bottom. Stopping early does not just miss clips, it reports
            # "0 liked" for a project that has them -- so the cap is generous and a
            # truncated sweep is called out explicitly below.
            sweep_deadline = time.monotonic() + deadline_s
            while not scrolled_bottom and sweep_iteration < max_steps:
                sweep_iteration += 1
                if time.monotonic() > sweep_deadline:
                    truncated = True
                    break

                scan_result = await scan_batch_items(log)
                if not scan_result["ok"]:
                    raise Exception(f"Failed to scan batches: {scan_result['error']}")

                batches = scan_result.get("data") or []
                for batch in batches:
                    for tile in batch["tiles"]:
                        if (
                            tile.get("type") == "video"
                            and tile.get("liked")
                            and tile.get("id") not in seen_tile_ids
                            and not str(tile.get("id") or "").startswith("pos:")
                        ):
                            seen_tile_ids.add(tile.get("id"))
                            liked_videos_list.append({
                                "tileId": tile.get("id"),
                                "batchIndex": batch.get("index"),
                                "prompt": batch.get("prompt"),
                                "src": tile.get("src"),
                            })

                # Scroll down to load more virtualized items
                scroll_state = await page.evaluate(js("scroll_sweep_step"))
                if scroll_state.get("found") is False:
                    raise Exception(scroll_state.get("error") or "The project grid is not on screen.")

                if scroll_state["reachedBottom"] or scroll_state["scrollTop"] == last_scroll_top:
                    scrolled_bottom = True
                last_scroll_top = scroll_state["scrollTop"]

            if not scrolled_bottom:
                truncated = True
            if truncated:
                log("warn",
                    f"The sweep stopped before the end of the grid after {sweep_iteration} step(s) - "
                    f"there may be more liked clips further down than the "
                    f"{len(liked_videos_list)} found.")
            log("info", f"Scroll sweep complete ({sweep_iteration} steps). Found {len(liked_videos_list)} "
                        f"liked video(s). Grouping by manifest clips...")
        # scan lock released here - everything below is either pure
        # computation (matching) or drives the SCAN tab via download_liked_video
        # -> the media-source ladder, which takes scan_lock itself.

        # Group liked videos by ClipRecord key
        clips_map: dict = {}

        # Sort activeManifestClips by prompt length descending to match the longest first
        sorted_clips_for_match = sorted(
            list(STATE.active_manifest_clips),
            key=lambda c: max(len(c.get("prompt") or ""), len(c.get("overridePrompt") or "")),
            reverse=True,
        )

        for item in liked_videos_list:
            liked_prompt = _norm_prompt(item["prompt"])

            if not liked_prompt:
                if "unmatched" not in clips_map:
                    clips_map["unmatched"] = []
                clips_map["unmatched"].append(item)
                continue

            match = None
            for c in sorted_clips_for_match:
                p1 = _norm_prompt(c.get("prompt") or "")
                p2 = _norm_prompt(c.get("overridePrompt") or "")
                if (
                    (p1 and p1 in liked_prompt) or (p2 and p2 in liked_prompt)
                    or (p1 and liked_prompt in p1) or (p2 and liked_prompt in p2)
                    or liked_prompt == p1 or liked_prompt == p2
                ):
                    match = c
                    break

            if match:
                if match["key"] not in clips_map:
                    clips_map[match["key"]] = []
                clips_map[match["key"]].append({**item, "clip": match})
            else:
                if "unmatched" not in clips_map:
                    clips_map["unmatched"] = []
                clips_map["unmatched"].append(item)

        results = []
        target_dest_path = Path(download_dir) if download_dir else CFG.downloads_dir
        target_dest_path.mkdir(parents=True, exist_ok=True)

        # Process matched groups
        for key in list(clips_map.keys()):
            if key == "unmatched":
                for item in clips_map[key]:
                    if time.monotonic() > download_deadline:
                        failures.append({"tileId": item["tileId"], "error": "Skipped: the download phase ran out of time."})
                        truncated = True
                        continue
                    filename = f"unmatched_video_{item['tileId'][:12]}_{_now_ms()}.mp4"
                    dl_res = await download_liked_video(
                        item["tileId"], item["batchIndex"], resolution, log,
                        str(target_dest_path), filename,
                    )
                    if dl_res["ok"]:
                        results.append(dl_res)
                    else:
                        failures.append({"tileId": item["tileId"], "error": dl_res.get("error")})
                continue

            lst = clips_map[key]
            clip = lst[0]["clip"]

            for i in range(len(lst)):
                item = lst[i]

                # Clean double quotes from the filename
                clean_name = clip["filename"].replace('"', "")

                # If multiple videos are liked, append V number next to the line number
                if len(lst) > 1:
                    if _PREINDEX_RE.search(clean_name):
                        clean_name = _PREINDEX_RE.sub(
                            rf"\g<1> V{i + 1}\g<2>", clean_name, count=1
                        )
                    else:
                        clean_name = re.sub(r"\.mp4$", f"_V{i + 1}.mp4", clean_name, count=1)

                log("info", f"Downloading liked video [{i + 1}/{len(lst)}] for line {clip['key']} as: {clean_name}")

                # Ensure no leftover dialog overlays
                try:
                    await page.keyboard.press("Escape")
                except Exception:
                    pass
                await random_delay(100, 200)

                dl_res = await download_liked_video(
                    item["tileId"], item["batchIndex"], resolution, log,
                    str(target_dest_path), clean_name,
                )
                if dl_res["ok"]:
                    results.append(dl_res)
                else:
                    log("error", f"Failed to download tile {item['tileId']}: {dl_res['error']}")
                    failures.append({"tileId": item["tileId"], "error": dl_res.get("error")})

        if failures:
            log("warn", f"{len(failures)} liked clip(s) could NOT be downloaded - see the failures list.")
        log("success", f"Swept complete timeline. Downloaded {len(results)} liked videos to: {target_dest_path}")
        return {
            "ok": True,
            "downloadedCount": len(results),
            "totalLiked": len(liked_videos_list),
            # False means the grid was not walked to the end, so "totalLiked"
            # is a floor, not a total. A client must not read 0 here as proof
            # that the project has no liked clips.
            "complete": not truncated,
            "sweepSteps": sweep_iteration,
            "downloads": results,
            # Every clip Flow would not hand over, with Flow's/our exact reason.
            "failures": failures,
            "failedCount": len(failures),
        }

    except Exception as err:
        log("error", f"Failed in downloadAllLikedVideos: {err}")
        await capture_failure(page, "download_all_liked", log)
        return {"ok": False, "error": str(err)}
