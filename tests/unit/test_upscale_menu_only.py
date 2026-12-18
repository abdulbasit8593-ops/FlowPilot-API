"""Extension mode upscales (2026-10-29): never a replayed upscale call (its reCAPTCHA token is spent: FLOW_49), never a
saved template; Flow's own download of the upscaled picture is held open for FlowPilot, taken out of the way, and used
as the answer when Flow's answer never reached the feed.
  .venv\\Scripts\\python.exe -m unittest tests.unit.test_upscale_menu_only"""
from __future__ import annotations

import asyncio
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app.config import CFG
from app.engine import batch_download as BD
from app.engine.state import STATE
from app.services.flow_rpc import UPSCALES

MID = "b798bbf9-64b4-47b9-b6e6-ae8d4a10f2d3"
OTHER = "74a3a0b6-0000-4000-8000-000000000000"


class FakeDownload:
    def __init__(self, name: str, data: bytes, folder: Path):
        self.suggested_filename = name
        self.file = folder / "guid-1234"
        self.file.write_bytes(data)
        self.deleted = False

    async def path(self):
        return str(self.file)

    async def delete(self):
        self.deleted = True
        self.file.unlink(missing_ok=True)


class UpscaleMenuOnlyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="upsc_"))
        self.old_engine, self.old_data = getattr(CFG, "engine", None), CFG.dataDir
        CFG.engine, CFG.dataDir = "extension", str(self.tmp)
        self.cap0 = STATE.capturing_downloads
        BD._HOLDS.clear()
        UPSCALES.answers.pop(MID, None)
        UPSCALES.answers.pop(OTHER, None)
        titles = {MID: "Vet and dog at the steel table", OTHER: "Woman with a bottle"}
        self.p = mock.patch.object(BD.RPC, "title_for", side_effect=lambda m: titles.get((m or "").lower()))
        self.p.start()

    def tearDown(self):
        self.p.stop()
        for m in list(BD._HOLDS):
            BD.release_upscale_download(m)
        CFG.engine, CFG.dataDir = self.old_engine, self.old_data
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_async(self, coro):
        return asyncio.run(coro)

    def test_no_replay_and_no_template(self):
        with mock.patch("app.services.flow_rpc.call_rpc_action") as call:
            r = self.run_async(BD.request_upscale_rpc("0d7f23ff-a08d-4928-a716-9b64d2305463", MID, "4k"))
        call.assert_not_called()
        self.assertTrue(r["no_template"] and r["menuOnly"])
        BD.save_upscale_template("4k", "f.req=whatever", MID, "p")
        self.assertFalse((self.tmp / "mcp" / "upscale_templates.json").exists())

    def test_hold_raises_the_capture_once(self):
        BD.hold_upscale_download(MID, "4k")
        BD.hold_upscale_download(OTHER, "4k")
        self.assertEqual(STATE.capturing_downloads, self.cap0 + 1)
        BD.release_upscale_download(MID)
        self.assertEqual(STATE.capturing_downloads, self.cap0 + 1)
        BD.release_upscale_download(OTHER)
        self.assertEqual(STATE.capturing_downloads, self.cap0)

    def test_download_becomes_the_answer_and_ends_the_hold(self):
        async def go():
            since = time.time()
            BD.hold_upscale_download(MID, "4k")
            BD.hold_upscale_download(OTHER, "4k")
            d = FakeDownload("Vet_and_dog_at_the_steel_table_4K_20261029010101.jpg", b"\xff\xd8 four k", self.tmp)
            took = await BD.take_upscale_download(d)
            return since, d, took
        since, d, took = self.run_async(go())
        self.assertTrue(took and d.deleted)
        self.assertEqual(UPSCALES.answer(MID, since)["data"], b"\xff\xd8 four k")
        self.assertIsNone(UPSCALES.answer(OTHER, since))
        self.assertNotIn(MID, BD._HOLDS)
        self.assertIn(OTHER, BD._HOLDS)

    def test_two_waiting_and_no_title_match_takes_nothing(self):
        async def go():
            since = time.time()
            BD.hold_upscale_download(MID, "4k")
            BD.hold_upscale_download(OTHER, "4k")
            took = await BD.take_upscale_download(FakeDownload("Something_else_4K_20261029010101.jpg", b"x", self.tmp))
            return since, took
        since, took = self.run_async(go())
        self.assertTrue(took)
        self.assertIsNone(UPSCALES.answer(MID, since))
        self.assertEqual(set(BD._HOLDS), {MID, OTHER})

    def test_other_downloads_are_left_alone(self):
        d = FakeDownload("clip.mp4", b"video", self.tmp)
        self.assertFalse(self.run_async(BD.take_upscale_download(d)))
        self.assertFalse(d.deleted)

    def test_flow_answer_wins_over_the_file(self):
        since = time.time()
        UPSCALES.answers[MID] = {"data": b"from the answer", "upscaledId": "u1", "qualityCode": 2, "bytes": 15, "at": time.time()}
        UPSCALES.from_download(MID, b"from the file", since)
        self.assertEqual(UPSCALES.answer(MID, since)["data"], b"from the answer")


if __name__ == "__main__":
    unittest.main()
