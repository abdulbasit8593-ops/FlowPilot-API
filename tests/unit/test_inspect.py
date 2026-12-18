import json
import tempfile
import unittest
from unittest import mock

from app.config import CFG

PID = "p1"


class InspectTests(unittest.TestCase):
    def setUp(self):
        self._old = CFG.dataDir
        self.tmp = tempfile.TemporaryDirectory()
        CFG.dataDir = self.tmp.name
        from app.services.registry import Registry
        self.reg = Registry()
        self.reg.touch_project(PID, name="proj")
        gen = {"prompt": "a cat", "model": "Veo 3.1 - Lite [Lower Priority]", "aspectRatio": "16:9",
               "duration": "8s", "resolution": "720p", "mode": "video", "created": "Created Sep 6, 2026",
               "references": ["r1"],
               "tiles": [{"tileId": "m1", "editId": "e1", "mediaName": "m1", "isVideo": True, "liked": False,
                          "title": "t", "state": "complete", "errorMessage": None}]}
        self.uid = self.reg.register_generation(PID, gen, authoritative=True)["uid"]
        self.reg.set_order(PID, [self.uid])
        CFG.project_media_dir(PID).mkdir(parents=True)
        (CFG.project_media_dir(PID) / "m1.mp4").write_bytes(b"x" * 10)
        CFG.project_manifest_path(PID).write_text(json.dumps({
            "projectId": PID, "projectUid": "PRJ-0001", "name": "proj",
            "archivedAt": "2026-09-06T00:00:00Z", "updatedAt": "2026-09-06T00:00:00Z",
            "generationCount": 1, "clipCount": 1,
            "generations": [{"uid": self.uid, "prompt": "a cat", "aspectRatio": "16:9", "references": ["r1"],
                             "tiles": [{"mediaName": "m1", "isVideo": True, "mediaFile": "m1.mp4", "thumbFile": None}]}],
        }), encoding="utf-8")
        from app.services.scan_history import save_last_scan
        save_last_scan(PID, {"complete": True, "rpc": {"records": 1},
                             "generations": [{"uid": self.uid, "prompt": "a cat",
                                              "tiles": [{"mediaName": "m1", "src": "https://flow.google.com/asb/T"}]}]})
        self.patches = [mock.patch("app.services.inspect.registry", self.reg),
                        mock.patch("app.services.project_archive.registry", self.reg)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        CFG.dataDir = self._old
        self.tmp.cleanup()

    def test_generation_has_every_source(self):
        from app.services.inspect import inspect_generation
        d = inspect_generation(PID, self.uid)
        self.assertEqual(d["uid"], self.uid)
        self.assertEqual(d["manifestRow"]["tiles"][0]["mediaFile"], "m1.mp4")
        self.assertEqual(d["registryRecord"]["stableIds"], ["e:e1", "t:m1"])
        self.assertEqual(d["lastScanRow"]["tiles"][0]["src"], "https://flow.google.com/asb/T")
        self.assertEqual(d["flowRecords"], [])
        self.assertEqual(d["source"], {"manifest": True, "registry": True, "flowRecords": 0, "lastScan": True})
        f = d["files"][0]
        self.assertEqual(f["mediaName"], "m1")
        self.assertTrue(f["media"]["exists"])
        self.assertEqual(f["media"]["bytes"], 10)
        self.assertIsNone(f["thumb"])
        self.assertEqual(d["references"][0]["mediaId"], "r1")
        self.assertIsNone(d["references"][0]["uid"])
        self.assertEqual(d["directory"], str(CFG.project_dir(PID)))

    def test_unknown_uid_is_none(self):
        from app.services.inspect import inspect_generation
        self.assertIsNone(inspect_generation(PID, "GEN-99999"))

    def test_project_summary(self):
        from app.services.inspect import inspect_project
        d = inspect_project(PID)
        self.assertEqual(d["registryRecord"]["uid"], "PRJ-0001")
        self.assertTrue(d["localStatus"]["archived"])
        self.assertEqual(d["manifest"]["generationCount"], 1)
        self.assertNotIn("generations", d["manifest"])
        self.assertTrue(d["lastScan"]["complete"])
        self.assertEqual(d["lastScan"]["generationCount"], 1)
        self.assertEqual(d["files"]["mediaCount"], 1)
        self.assertEqual(d["files"]["mediaBytes"], 10)
        self.assertEqual(d["files"]["thumbCount"], 0)
        self.assertEqual(d["rpc"]["records"], 0)
        self.assertNotIn("watcher", d)          # the watcher was removed
        self.assertIsNone(d["archiveJob"])

    def test_last_scan_helpers(self):
        from app.services.scan_history import last_scan_path, last_scan_row, load_last_scan
        self.assertTrue(last_scan_path(PID).is_file())
        self.assertEqual(load_last_scan(PID)["generationCount"], 1)
        self.assertEqual(last_scan_row(PID, self.uid)["prompt"], "a cat")
        self.assertIsNone(last_scan_row(PID, "GEN-99999"))
        self.assertIsNone(load_last_scan("never-scanned"))
