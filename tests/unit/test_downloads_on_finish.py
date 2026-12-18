"""Downloads without the grid (2026-10-29): every finished output is saved by its signed URL the moment Flow reports it
done, a failed one keeps its reason, automatic refreshes never scroll, a canceled-but-whole answer still counts, and a
4K whose answer the browser called canceled is not asked twice.
  .venv\\Scripts\\python.exe -m unittest tests.unit.test_downloads_on_finish"""
from __future__ import annotations

import asyncio
import base64
import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app.config import CFG
from app.engine import batch_download as BD
from app.engine.state import STATE
from app.services import auto_download as AD
from app.services import flow_rpc
from app.services.flow_rpc import UPSCALES
from app.services.registry import registry

PID = "0f0f0f0f-a08d-4928-a716-000000000001"         # not a real project: the real registry is never read
MID = "d8f34c07-1111-4222-8333-444455556666"
MID2 = "381dcf91-1111-4222-8333-444455556666"
JPEG = b"\xff\xd8\xff\xe0" + b"picture" * 50
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"video" * 50


def session(*tiles, pid=PID) -> dict:
    return {"generationId": "gen_1", "projectId": pid, "status": "generating",
            "tiles": [{"mediaId": m, "state": s, "isVideo": v} for m, s, v in tiles]}


class TempData(unittest.TestCase):
    """A data folder of its own; the registry singleton (bound to the real folder) is never written."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dlfin_"))
        self.old = (CFG.dataDir, getattr(CFG, "autoDownloadFinished", True), CFG.engine)
        CFG.dataDir = str(self.tmp)
        CFG.autoDownloadFinished = True
        self.patches = [mock.patch.object(registry, "mark_clip_downloaded"), mock.patch.object(registry, "mark_image_hash"),
                        mock.patch("app.services.kit_thumbs.on_media_stored"),
                        mock.patch("app.engine.media_tracker.archive_thumb", mock.AsyncMock(return_value={"ok": True}))]
        for p in self.patches:
            p.start()
        AD._state.clear()
        AD._tasks.clear()
        AD._on_disk.clear()
        AD._sem = None
        AD._loaded = False

    def tearDown(self):
        for p in self.patches:
            p.stop()
        AD._state.clear()
        AD._tasks.clear()
        AD._sem = None
        AD._loaded = False
        CFG.dataDir, CFG.autoDownloadFinished, CFG.engine = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def media_files(self) -> list[str]:
        d = CFG.project_media_dir(PID)
        return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


class SavedWhenFinished(TempData):
    def test_each_finished_output_is_saved_once_by_signed_url(self):
        calls = []

        async def fetch(pid, mid, log=None, **kw):
            calls.append((mid, kw.get("allow_browser")))
            return {"ok": True, "data": MP4 if kw.get("is_video") else JPEG, "source": "signed-url"}

        async def go():
            AD.on_session(session((MID, "complete", True), (MID2, "generating", True)))
            AD.on_session(session((MID, "complete", True), (MID2, "generating", True)))     # the tracker repeats itself
            await asyncio.sleep(0.05)
            AD.on_session(session((MID, "complete", True), (MID2, "complete", True)))
            await asyncio.sleep(0.05)
        with mock.patch("app.engine.media_source.fetch_media", fetch):
            asyncio.run(go())
        self.assertEqual(calls, [(MID, False), (MID2, False)])          # never the browser, never twice
        self.assertEqual(self.media_files(), sorted([f"{MID}.mp4", f"{MID2}.mp4"]))
        self.assertEqual(AD.status_of(MID)["state"], "done")
        self.assertEqual(AD.public(), {})

    def test_a_take_on_disk_is_not_fetched(self):
        d = CFG.project_media_dir(PID)
        d.mkdir(parents=True)
        (d / f"{MID}.jpg").write_bytes(JPEG)
        fetch = mock.AsyncMock()

        async def go():
            AD.on_session(session((MID, "complete", False)))
            await asyncio.sleep(0.02)
        with mock.patch("app.engine.media_source.fetch_media", fetch):
            asyncio.run(go())
        fetch.assert_not_called()

    def test_switched_off(self):
        CFG.autoDownloadFinished = False
        fetch = mock.AsyncMock()

        async def go():
            AD.on_session(session((MID, "complete", False)))
            await asyncio.sleep(0.02)
        with mock.patch("app.engine.media_source.fetch_media", fetch):
            asyncio.run(go())
        fetch.assert_not_called()

    def test_a_failure_is_retried_then_kept_with_its_reason(self):
        tries = []

        async def fetch(pid, mid, log=None, **kw):
            tries.append(mid)
            return {"ok": False, "error": f"Media {mid[:8]} is not fetchable without the browser: no fresh signed URL"}

        async def go():
            AD.on_session(session((MID, "complete", False)))
            for _ in range(50):
                await asyncio.sleep(0.01)
                if (AD.status_of(MID) or {}).get("state") == "failed":
                    break
            AD.on_session(session((MID, "complete", False)))        # a failed take is not retried by broadcasts
            await asyncio.sleep(0.02)
        with mock.patch.object(AD, "RETRY_DELAYS_S", (0, 0, 0)), mock.patch("app.engine.media_source.fetch_media", fetch):
            asyncio.run(go())
        self.assertEqual(len(tries), 3)
        st = AD.status_of(MID)
        self.assertEqual((st["state"], st["tries"]), ("failed", 3))
        self.assertIn("no fresh signed URL", AD.describe(st))
        self.assertTrue(AD.describe(st).startswith("Flow did not hand this take over (3 tries"))
        kept = json.loads((self.tmp / "mcp" / "auto_downloads.json").read_text(encoding="utf-8"))
        self.assertIn(MID, kept)
        line = json.loads((self.tmp / "mcp" / "download_errors.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual((line["kind"], line["media"], line["tries"]), ("take", MID, 3))
        self.assertTrue(line["at"].startswith("20"))
        # after a restart the reason is still there
        AD._state.clear()
        AD._loaded = False
        self.assertEqual(AD.status_of(MID)["state"], "failed")

    def test_asking_again_waits_out_the_gap_then_fetches(self):
        fetch = mock.AsyncMock(return_value={"ok": True, "data": JPEG, "source": "signed-url"})
        AD._state[MID] = {"project": PID, "state": "failed", "tries": 5, "of": 5, "error": "x", "at": "2026-10-29T08:00:00Z",
                          "ts": time.time()}

        async def go():
            first = AD.kick(PID, MID)
            await asyncio.sleep(0.02)
            AD._state[MID]["ts"] = time.time() - AD.KICK_EVERY_S - 1
            AD.kick(PID, MID, is_video=False)
            await asyncio.sleep(0.05)
            return first
        with mock.patch("app.engine.media_source.fetch_media", fetch):
            first = asyncio.run(go())
        self.assertEqual(first["state"], "failed")
        self.assertEqual(fetch.await_count, 1)
        self.assertEqual(AD.status_of(MID)["state"], "done")
        self.assertEqual(self.media_files(), [f"{MID}.jpg"])

    def test_kit_page_wait_and_status_words(self):
        async def fetch(pid, mid, log=None, **kw):
            await asyncio.sleep(0.05)
            return {"ok": True, "data": JPEG, "source": "signed-url"}

        with mock.patch("app.engine.media_source.fetch_media", fetch):
            st = asyncio.run(AD.wait_for([PID], MID, wait_s=2.0))
        self.assertEqual(st["state"], "done")
        self.assertEqual(AD.describe(None), "this take is not on disk yet")
        self.assertEqual(AD.describe({"state": "downloading", "tries": 2, "of": 5}), "downloading from Flow (try 2 of 5)...")
        self.assertEqual(asyncio.run(AD.wait_for([PID], "ANqvLOtoken-not-an-id")), {})

    def test_ensure_local_media_joins_the_fetch_on_its_way(self):
        from app.mcp import backend
        AD._state[MID] = {"project": PID, "state": "downloading", "tries": 1, "of": 5}

        async def go():
            async def land():
                await asyncio.sleep(0.2)
                d = CFG.project_media_dir(PID)
                d.mkdir(parents=True, exist_ok=True)
                (d / f"{MID}.jpg").write_bytes(JPEG)
                AD._state[MID]["state"] = "done"
            asyncio.get_running_loop().create_task(land())
            return await backend.ensure_local_media(PID, MID)
        clip = mock.AsyncMock(side_effect=AssertionError("fetched twice"))
        with mock.patch("app.engine.media_tracker.download_clip", clip):
            r = asyncio.run(go())
        self.assertEqual((r["ok"], r["source"]), (True, "disk"))
        clip.assert_not_called()


class NoHiddenScroll(TempData):
    def test_download_clip_thumbnail_follows_the_caller(self):
        from app.engine import media_tracker as MT
        fetch = mock.AsyncMock(return_value={"ok": True, "data": JPEG, "source": "signed-url"})
        with mock.patch("app.engine.media_source.fetch_media", fetch), mock.patch.object(STATE, "context", object()):
            r = asyncio.run(MT.download_clip(MID, mock.MagicMock(), PID, hover_fallback=False))
        self.assertTrue(r["ok"])
        self.assertEqual(MT.archive_thumb.await_args.kwargs.get("allow_browser"), False)


class Relay:
    """Just enough of the extension link for the relay's feed."""
    relay = None

    async def cdp(self, tab_id, method, params, session_id=None, timeout_s=None):
        return {"result": {}} if method == "Network.streamResourceContent" else {"result": None}


ANSWER = ")]}'\n\n120\n" + json.dumps([["wrb.fr", "SPrCad", json.dumps([["rec"], "QUJD"]), None, None, None, "generic"]])


class CanceledAnswers(unittest.TestCase):
    def setUp(self):
        from app.bridge.relay import CdpRelay, Tab
        self.old_feed = flow_rpc.EXTERNAL_FEED
        self.relay = CdpRelay(Relay())
        self.tab = Tab(tab_id=7, target_id="T", session="S", announced=True)

    def tearDown(self):
        flow_rpc.EXTERNAL_FEED = self.old_feed

    def run_request(self, text: str):
        url = "https://flow.google.com/_/AiSandboxAngularFrontend/data/batchexecute?rpcids=SPrCad&reqid=55"
        ev = self.relay._feed_event

        async def go():
            ev(self.tab, "Network.requestWillBeSent", {"requestId": "r1", "request": {"url": url, "method": "POST",
                                                                                      "postData": "f.req=x"}})
            ev(self.tab, "Network.responseReceived", {"requestId": "r1", "response": {"status": 200}})
            ev(self.tab, "Network.dataReceived", {"requestId": "r1", "data": base64.b64encode(text.encode()).decode()})
            ev(self.tab, "Network.loadingFailed", {"requestId": "r1", "errorText": "net::ERR_ABORTED", "canceled": True})
            await asyncio.sleep(0.05)
        hand = mock.AsyncMock()
        with mock.patch.object(flow_rpc, "ingest_answer", hand):
            asyncio.run(go())
        return hand

    def test_a_whole_answer_is_read_although_chrome_called_it_canceled(self):
        hand = self.run_request(ANSWER)
        hand.assert_awaited_once()
        self.assertEqual(hand.await_args.args[3], ANSWER)
        self.assertEqual(self.relay.feed_stats["salvaged"], 1)
        self.assertTrue(any("before the cancel" in e for e in self.relay.feed_log[-1]["ev"]))

    def test_a_cut_off_answer_is_not(self):
        hand = self.run_request(ANSWER[:60])
        hand.assert_not_awaited()
        self.assertEqual(self.relay.feed_stats["salvaged"], 0)

    def test_whole_answer(self):
        self.assertTrue(flow_rpc.whole_answer(ANSWER))
        self.assertFalse(flow_rpc.whole_answer(ANSWER[:-5]))
        self.assertFalse(flow_rpc.whole_answer(""))


class FakeDownload:
    def __init__(self, name: str, data: bytes, folder: Path):
        self.suggested_filename = name
        self.file = folder / f"guid-{abs(hash(name))}"
        self.file.write_bytes(data)
        self.deleted = False

    async def path(self):
        return str(self.file)

    async def delete(self):
        self.deleted = True
        self.file.unlink(missing_ok=True)


class UpscaleNotAskedTwice(TempData):
    def setUp(self):
        super().setUp()
        CFG.engine = "extension"
        BD._HOLDS.clear()
        for m in (MID, MID2):
            UPSCALES.answers.pop(m, None)
            UPSCALES.failures.pop(m, None)
        self.p = mock.patch.object(BD.RPC, "title_for", return_value="Hand squeezing dropper into bowl")
        self.p.start()

    def tearDown(self):
        self.p.stop()
        for m in list(BD._HOLDS):
            BD.release_upscale_download(m)
        super().tearDown()

    def test_flows_current_file_name_is_matched_by_its_media_id(self):
        self.assertEqual(BD.upscale_name("Hand_squeezing_dropper_into_bowl_d8f34c07_4K.jpg"),
                         ("4k", "d8f34c07", "Hand_squeezing_dropper_into_bowl"))
        self.assertEqual(BD.upscale_name("Amber_glass_bottle_on_table_b798bbf9_4K (1).jpg")[:2], ("4k", "b798bbf9"))
        self.assertEqual(BD.upscale_name("Vet_and_dog_4K_20261029010101.jpg")[:2], ("4k", None))
        self.assertIsNone(BD.upscale_name("Some_clip_d8f34c07_4K.mp4"))          # a 4K video is not an upscale file

        async def go():
            since = time.time()
            BD.hold_upscale_download(MID, "4k")
            BD.hold_upscale_download(MID2, "4k")                                  # same title, another picture
            d = FakeDownload("Hand_squeezing_dropper_into_bowl_d8f34c07_4K.jpg", JPEG, self.tmp)
            return since, await BD.take_upscale_download(d)
        since, took = asyncio.run(go())
        self.assertTrue(took)
        self.assertEqual(UPSCALES.answer(MID, since)["data"], JPEG)
        self.assertIsNone(UPSCALES.answer(MID2, since))

    def test_a_canceled_request_waits_for_the_answer_instead_of_asking_again(self):
        async def go():
            since = time.time()
            UPSCALES.failures[MID] = {"error": "the upscale request was cancelled in the browser (net::ERR_ABORTED)",
                                      "retryable": True, "at": time.time()}

            async def arrive():
                await asyncio.sleep(0.3)
                UPSCALES.from_download(MID, JPEG, since)
            asyncio.get_running_loop().create_task(arrive())
            return await BD.wait_upscale(MID, since, timeout_s=5)
        a = asyncio.run(go())
        self.assertTrue(a["ok"])
        self.assertEqual(a["data"], JPEG)

    def test_still_nothing_after_the_grace_is_retryable(self):
        async def go():
            since = time.time()
            UPSCALES.failures[MID] = {"error": "cancelled", "retryable": True, "at": time.time()}
            return await BD.wait_upscale(MID, since, timeout_s=5)
        with mock.patch.object(BD, "CANCEL_GRACE_S", 0.3):
            a = asyncio.run(go())
        self.assertFalse(a["ok"])
        self.assertTrue(a["retryable"])


class GridHint(unittest.TestCase):
    def test_place_in_the_project_newest_first(self):
        recs = [{"mediaId": f"{i:08x}-0000-4000-8000-000000000000", "createdSec": 1000 + i} for i in range(101)]
        recs.append({"mediaId": "ffffffff-0000-4000-8000-000000000000", "createdSec": 5000, "upscaleOf": "x"})
        with mock.patch.object(BD.RPC, "project_records", return_value=recs):
            self.assertEqual(BD.grid_hint(PID, recs[100]["mediaId"]), 0.0)       # the newest: the top
            self.assertEqual(BD.grid_hint(PID, recs[0]["mediaId"]), 1.0)         # the oldest: the bottom
            self.assertEqual(BD.grid_hint(PID, recs[50]["mediaId"]), 0.5)
            self.assertIsNone(BD.grid_hint(PID, "aaaaaaaa-0000-4000-8000-000000000000"))
        with mock.patch.object(BD.RPC, "project_records", return_value=recs[:10]):
            self.assertIsNone(BD.grid_hint(PID, recs[5]["mediaId"]))             # a small project: sweep


class ReachTile(unittest.TestCase):
    def test_a_new_picture_reloads_first_and_a_token_keeps_its_case(self):
        calls = []

        class Page:
            async def evaluate(self, script, arg=None):
                if "timeOrigin" in script:
                    return 1_000_000.0                                              # the tab loaded at 1000 s
                calls.append(arg)
                return {"ok": True, "scrolled": 0}

            async def reload(self, **kw):
                calls.append("reload")

        with mock.patch.object(BD, "ensure_in_project", mock.AsyncMock(return_value={"ok": True})), \
             mock.patch.object(BD, "ensure_records", mock.AsyncMock()), \
             mock.patch("app.services.flow_rpc.wait_upscales_done", mock.AsyncMock()), \
             mock.patch.object(BD.RPC, "record", return_value={"createdSec": 2000}), \
             mock.patch.object(BD.RPC, "project_records", return_value=[]), \
             mock.patch.object(BD.RPC, "locators_for", return_value=[]):
            asyncio.run(BD.reach_tile(Page(), PID, MID.upper(), mock.MagicMock()))
            self.assertEqual(calls[0], "reload")                                    # made after the tab loaded
            self.assertEqual(calls[1], {"mediaName": [MID], "hint": None})
            calls.clear()
            asyncio.run(BD.reach_tile(Page(), PID, "ANqvLOAbCdEf", mock.MagicMock()))
            self.assertEqual(calls, [{"mediaName": ["ANqvLOAbCdEf"], "hint": None}])


class FakeGridPage:
    url = f"https://flow.google.com/project/{PID}"

    def __init__(self):
        self.scrolled_to = []

    async def evaluate(self, script, arg=None):
        if arg is None:                                                             # grid_scroll_state
            return {"found": True, "scrollTop": 0, "clientHeight": 800, "scrollHeight": 9000}
        self.scrolled_to.append(arg)                                                # grid_scroll_to
        return True


class AutomaticRefreshNeverScrolls(unittest.TestCase):
    def run_scan(self, scroll: bool):
        from app.engine import project_scan as PS
        page = FakeGridPage()
        rows = {"ok": True, "generations": [{"prompt": "a", "tiles": [{"mediaName": MID}]},
                                            {"prompt": "b", "tiles": [{"mediaName": MID2}]}]}
        reg = mock.MagicMock()
        reg.is_known_generation.return_value = None
        reg.register_generation.return_value = {"uid": "GEN-1", "firstSeenAt": "x", "seenBefore": False}
        reg.downloaded_media.return_value = set()
        with mock.patch.object(PS, "current_page", return_value=page), \
             mock.patch.object(PS, "_scan_once", mock.AsyncMock(return_value=rows)), \
             mock.patch.object(PS, "registry", reg), mock.patch.object(PS, "random_delay", mock.AsyncMock()), \
             mock.patch("app.engine.settings.ensure_batch_view", mock.AsyncMock(return_value={"ok": True})):
            r = asyncio.run(PS.scan_incremental(mock.MagicMock(), max_scroll_steps=3, scroll=scroll))
        return r, page, reg

    def test_first_screen_only_and_nothing_half_registered(self):
        r, page, reg = self.run_scan(scroll=False)
        self.assertTrue(r["ok"])
        self.assertEqual((r["newGenerations"], r["deferred"], r["reachedBoundary"]), ([], 2, False))
        self.assertEqual([a for a in page.scrolled_to if a], [])                    # never scrolled down
        reg.register_generation.assert_not_called()

    def test_a_refresh_someone_asked_for_still_scrolls(self):
        r, page, reg = self.run_scan(scroll=True)
        self.assertTrue(any(a for a in page.scrolled_to))
        self.assertFalse(r.get("deferred"))


if __name__ == "__main__":
    unittest.main()
