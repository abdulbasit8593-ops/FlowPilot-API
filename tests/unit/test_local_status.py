import json
import tempfile
import unittest
from pathlib import Path

from app.config import CFG
from app.services.project_archive import archive_manager


def _manifest(tiles):
    return {"projectId": "p1", "projectUid": "PRJ-0001", "name": "t", "archivedAt": "2026-09-05T00:00:00Z",
            "updatedAt": "2026-09-05T01:00:00Z", "generationCount": 1, "clipCount": len(tiles),
            "generations": [{"uid": "GEN-00001", "tiles": tiles}]}


class LocalStatusTests(unittest.TestCase):
    def setUp(self):
        self._old = CFG.dataDir
        self.tmp = tempfile.TemporaryDirectory()
        CFG.dataDir = self.tmp.name

    def tearDown(self):
        CFG.dataDir = self._old
        self.tmp.cleanup()

    def test_not_archived(self):
        st = archive_manager.local_status("p1", verify_if_stale=False)
        self.assertFalse(st["archived"])
        self.assertEqual(Path(st["directory"]), CFG.project_dir("p1"))
        self.assertEqual(st["projectId"], "p1")

    def test_archived_counts(self):
        p = CFG.project_manifest_path("p1")
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps(_manifest([
            {"mediaName": "a", "mediaFile": "a.mp4"},
            {"mediaName": "b", "mediaFile": "b.jpg", "missing": True},
            {"mediaName": "c", "mediaFile": None},
        ])), encoding="utf-8")
        st = archive_manager.local_status("p1", verify_if_stale=False)
        self.assertTrue(st["archived"])
        self.assertEqual(st["generationCount"], 1)
        self.assertEqual(st["clipCount"], 3)
        self.assertEqual(st["mediaOnDisk"], 1)
        self.assertEqual(st["missingCount"], 1)
        self.assertEqual(st["lastArchiveAt"], "2026-09-05T01:00:00Z")
        self.assertEqual(len(st["hash"]), 40)

    def test_corrupted_manifest(self):
        p = CFG.project_manifest_path("p1")
        p.parent.mkdir(parents=True)
        p.write_bytes(b"{not json")
        st = archive_manager.local_status("p1", verify_if_stale=False)
        self.assertTrue(st["archived"])
        self.assertEqual(st["generationCount"], 0)
        self.assertEqual(st["clipCount"], 0)
        self.assertEqual(st["mediaOnDisk"], 0)
        self.assertEqual(st["missingCount"], 0)
        self.assertIsNone(st["lastArchiveAt"])
        self.assertIsNone(st["archivedAt"])
        self.assertIsNone(st["integrity"])
        self.assertIsNone(st["lastArchiveAt"])
        self.assertEqual(len(st["hash"]), 40)
        self.assertTrue(st["manifestError"].startswith("manifest unreadable:"))
