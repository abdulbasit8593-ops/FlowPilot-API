"""Download batches: every item followed to the end, parallel within the
batch's limit, a request the browser dropped is asked again (no browser:
the engine calls are replaced by stand-ins)."""
import asyncio
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import app.engine.batch_download as bd
from app.config import CFG
from app.services import download_jobs as dj

PID = "0396913d-0622-4e26-877f-48157020f1b0"


class Batch(unittest.TestCase):
    def setUp(self):
        # failed items are written to <dataDir>/mcp/download_errors.jsonl (2026-10-29): never the real data folder
        self.tmp, self.old_data = tempfile.mkdtemp(prefix="dljobs_"), CFG.dataDir
        CFG.dataDir = self.tmp

    def tearDown(self):
        CFG.dataDir = self.old_data
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_batch(self, ids, behaviour, concurrency=6):
        """behaviour(mid, attempt) -> wait_upscale answer; returns (batch, max in flight)."""
        attempts: dict[str, int] = {}
        live = {"now": 0, "max": 0}

        async def request(project_id, mid, quality, log):
            attempts[mid] = attempts.get(mid, 0) + 1
            return {"ok": True, "mediaId": mid, "chosen": "4K Upscaled", "since": time.time()}

        async def wait(mid, since, timeout_s=600.0):
            live["now"] += 1
            live["max"] = max(live["max"], live["now"])
            await asyncio.sleep(0.05)
            live["now"] -= 1
            return behaviour(mid, attempts[mid])

        def save(project_id, mid, data, quality, title=None):
            return Path(f"C:/tmp/{mid}_4K.jpg")

        async def main():
            with mock.patch.object(bd, "request_upscale", request), mock.patch.object(bd, "wait_upscale", wait), \
                    mock.patch.object(bd, "save_upscale", save), mock.patch.object(bd, "is_image", lambda p, m: True):
                jobs = dj.DownloadJobs()
                b = jobs.create(PID, ids, "4k", concurrency)
                for _ in range(200):
                    await asyncio.sleep(0.02)
                    if b.status == "done":
                        break
                return b
        b = asyncio.run(main())
        return b, live["max"], attempts

    def test_all_done_in_parallel(self):
        ids = [f"{i:08d}-0000-0000-0000-000000000000" for i in range(6)]
        b, peak, _ = self.run_batch(ids, lambda m, a: {"ok": True, "data": b"x" * 10, "bytes": 10, "upscaledId": "u-" + m})
        self.assertEqual(b.status, "done")
        self.assertEqual([i.status for i in b.items], ["done"] * 6)
        self.assertTrue(all(i.path and i.bytes == 10 and i.upscaledMediaId for i in b.items))
        self.assertGreaterEqual(peak, 2)                       # really overlapped
        self.assertEqual(b.public()["counts"]["done"], 6)

    def test_concurrency_limit(self):
        ids = [f"{i:08d}-0000-0000-0000-000000000000" for i in range(6)]
        _b, peak, _ = self.run_batch(ids, lambda m, a: {"ok": True, "data": b"x", "bytes": 1}, concurrency=2)
        self.assertLessEqual(peak, 2)

    def test_dropped_request_is_asked_again(self):
        ids = ["00000001-0000-0000-0000-000000000000"]
        b, _peak, attempts = self.run_batch(ids, lambda m, a: {"ok": False, "retryable": True, "error": "cancelled"} if a == 1
                                            else {"ok": True, "data": b"xy", "bytes": 2})
        self.assertEqual(b.items[0].status, "done")
        self.assertEqual(attempts[ids[0]], 2)

    def test_flow_refusal_fails_the_item_only(self):
        ids = ["00000001-0000-0000-0000-000000000000", "00000002-0000-0000-0000-000000000000"]
        b, _peak, attempts = self.run_batch(ids, lambda m, a: {"ok": False, "error": "Google Flow refused the upscale: no", "flowError": {"code": 3}}
                                            if m.startswith("00000001") else {"ok": True, "data": b"x", "bytes": 1})
        st = {i.mediaId[:8]: i for i in b.items}
        self.assertEqual(st["00000001"].status, "failed")
        self.assertIn("refused", st["00000001"].error)
        self.assertEqual(st["00000001"].flowError, {"code": 3})
        self.assertEqual(attempts["00000001-0000-0000-0000-000000000000"], 1)      # a refusal is not retried
        self.assertEqual(st["00000002"].status, "done")
        self.assertEqual(b.public()["counts"]["failed"], 1)

    def test_same_media_twice_is_one_item(self):
        ids = ["00000001-0000-0000-0000-000000000000", "00000001-0000-0000-0000-000000000000"]
        b, _peak, _ = self.run_batch(ids, lambda m, a: {"ok": True, "data": b"x", "bytes": 1})
        self.assertEqual(len(b.items), 1)


if __name__ == "__main__":
    unittest.main()
