import asyncio
import unittest

from app.services.progress import NOOP, Progress, start_progress
from app.ws import manager


class ProgressTests(unittest.TestCase):
    def test_payload_shape_and_cumulative_counts(self):
        p = Progress("scan", "p1", {"inject": False})
        p.step("sweep", "step 5 · 10 rows", source="scan tab", rows=10, tiles=20)
        p.step("sweep", "step 10 · 20 rows", source="scan tab", rows=20)
        d = p.payload()
        self.assertTrue(d["jobId"].startswith("scan-"))
        self.assertEqual((d["kind"], d["projectId"], d["phase"]), ("scan", "p1", "sweep"))
        self.assertEqual(d["message"], "step 10 · 20 rows")
        self.assertEqual(d["source"], "scan tab")
        self.assertEqual(d["counts"], {"rows": 20, "tiles": 20})   # cumulative: tiles survive the second step
        self.assertEqual(d["seq"], 2)
        self.assertFalse(d["done"])
        self.assertIsNone(d["ok"])
        self.assertEqual(d["context"], {"inject": False})
        for k in ("elapsedMs", "startedAt", "ts"):
            self.assertIn(k, d)

    def test_finish(self):
        p = Progress("archive", "p1")
        p.finish(False, "boom")
        d = p.payload()
        self.assertEqual((d["done"], d["ok"], d["phase"], d["message"]), (True, False, "failed", "boom"))
        self.assertEqual(Progress("x", None).finish(True).payload()["phase"], "done")

    def test_noop_accepts_everything(self):
        self.assertIs(NOOP.step("a", "b", source="c", n=1), NOOP)
        self.assertIs(NOOP.finish(False, "x"), NOOP)

    def test_start_progress_without_a_loop_is_silent(self):
        p = start_progress("refresh", "p1", autoDownload=True)
        self.assertEqual(p.payload()["context"], {"autoDownload": True})

    def test_frame_history_records_everything_but_status_and_log(self):
        manager.frame_history.clear()

        async def go():
            await manager.send_all({"type": "status", "data": {"a": 1}})
            await manager.send_all({"type": "log", "data": {"m": "x"}})
            await manager.send_all({"type": "progress", "data": {"phase": "sweep"}})
            await manager.send_all({"type": "archive", "data": {"status": "complete"}})

        asyncio.run(go())
        self.assertEqual([f["type"] for f in manager.frame_history], ["progress", "archive"])
        self.assertEqual(manager.frame_history_list(limit=1)[0]["type"], "archive")
        self.assertEqual([f["type"] for f in manager.frame_history_list(limit=10, ftype="progress")], ["progress"])
        self.assertTrue(manager.frame_history[0]["ts"].endswith("Z"))
