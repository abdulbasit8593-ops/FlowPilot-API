import json
import tempfile
import unittest
from pathlib import Path

from app.config import CFG
from app.services.project_archive import archive_manager


def _write_manifest(tiles):
    p = CFG.project_manifest_path("p1")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({
        "projectId": "p1", "projectUid": "PRJ-0001", "name": "t",
        "archivedAt": "2026-09-05T00:00:00Z", "updatedAt": "2026-09-05T00:00:00Z",
        "generationCount": 1, "clipCount": len(tiles),
        "generations": [{"uid": "GEN-00001", "tiles": tiles}],
    }), encoding="utf-8")
    return p


class VerifyProjectTests(unittest.TestCase):
    def setUp(self):
        self._old = CFG.dataDir
        self.tmp = tempfile.TemporaryDirectory()
        CFG.dataDir = self.tmp.name
        CFG.project_media_dir("p1").mkdir(parents=True)
        CFG.project_thumbs_dir("p1").mkdir(parents=True)
        (CFG.project_media_dir("p1") / "a.mp4").write_bytes(b"video")
        (CFG.project_thumbs_dir("p1") / "a.jpg").write_bytes(b"thumb")

    def tearDown(self):
        CFG.dataDir = self._old
        self.tmp.cleanup()

    def test_not_archived(self):
        res = archive_manager.verify_project("p1")
        self.assertFalse(res["ok"])

    def test_missing_file_is_flagged_and_zero_byte_counts_as_missing(self):
        (CFG.project_media_dir("p1") / "z.mp4").write_bytes(b"")
        p = _write_manifest([
            {"mediaName": "a", "mediaFile": "a.mp4", "thumbFile": "a.jpg"},
            {"mediaName": "b", "mediaFile": "b.mp4", "thumbFile": None},
            {"mediaName": "z", "mediaFile": "z.mp4", "thumbFile": None},
            {"mediaName": "n", "mediaFile": None, "thumbFile": None},
        ])
        res = archive_manager.verify_project("p1")
        self.assertTrue(res["ok"])
        self.assertEqual(res["checked"], 3)
        self.assertEqual(res["present"], 1)
        self.assertEqual({m["mediaName"] for m in res["missing"]}, {"b", "z"})
        m = json.loads(p.read_text(encoding="utf-8"))
        tiles = {t["mediaName"]: t for t in m["generations"][0]["tiles"]}
        self.assertTrue(tiles["b"]["missing"])
        self.assertTrue(tiles["b"]["missingSince"])
        self.assertNotIn("missing", tiles["a"])
        self.assertEqual(m["integrity"]["missing"], 2)
        self.assertEqual(m["integrity"]["present"], 1)

    def test_flag_clears_when_file_returns(self):
        p = _write_manifest([{"mediaName": "b", "mediaFile": "b.mp4", "thumbFile": None}])
        archive_manager.verify_project("p1")
        (CFG.project_media_dir("p1") / "b.mp4").write_bytes(b"back")
        res = archive_manager.verify_project("p1")
        self.assertEqual(res["missing"], [])
        m = json.loads(p.read_text(encoding="utf-8"))
        self.assertNotIn("missing", m["generations"][0]["tiles"][0])
        self.assertEqual(m["integrity"]["missing"], 0)

    def test_rebuild_flags_a_vanished_file_without_a_prior_verify(self):
        """F2: rebuild_manifest is the FIRST thing /api/project-scan runs, before
        any verify pass. A file that disappeared since the last manifest must be
        flagged there and then — and keep its recorded name, or download_missing
        has nothing to fetch back."""
        import app.services.project_archive as pa
        from app.services.registry import Registry

        reg = Registry()
        store = reg._gen_store("p1")
        store["generations"] = {
            "GEN-00001": {
                "uid": "GEN-00001", "tileCount": 1, "stableIds": ["e:e1"],
                "tiles": [{"tileId": "T1", "editId": "e1", "mediaName": "a",
                           "isVideo": True, "state": "complete"}],
            }
        }
        store["order"] = ["GEN-00001"]
        reg._save_gens("p1")
        _write_manifest([{"mediaName": "a", "mediaFile": "a.mp4", "thumbFile": "a.jpg"}])
        (CFG.project_media_dir("p1") / "a.mp4").unlink()      # deleted behind our back

        old_registry = pa.registry
        pa.registry = reg
        try:
            m = pa.archive_manager.rebuild_manifest("p1")     # NO verify_project first
        finally:
            pa.registry = old_registry

        tile = m["generations"][0]["tiles"][0]
        self.assertTrue(tile.get("missing"))
        self.assertTrue(tile.get("missingSince"))
        self.assertEqual(tile["mediaFile"], "a.mp4")
        self.assertEqual(tile["thumbFile"], "a.jpg")
        self.assertIsNone(m["integrity"])                     # M14: not carried over

    def test_local_media_file_ignores_zero_byte_files(self):
        """F6: a zero-byte file is a failed download; the helpers every caller
        uses to ask "is it on disk?" must not report it as present."""
        from app.engine.media_tracker import local_media_file, local_thumb_file

        (CFG.project_media_dir("p1") / "empty.mp4").write_bytes(b"")
        (CFG.project_thumbs_dir("p1") / "empty.jpg").write_bytes(b"")
        self.assertEqual(local_media_file("p1", "a"), CFG.project_media_dir("p1") / "a.mp4")
        self.assertIsNone(local_media_file("p1", "empty"))
        self.assertIsNone(local_media_file("p1", "absent"))
        self.assertEqual(local_thumb_file("p1", "a"), CFG.project_thumbs_dir("p1") / "a.jpg")
        self.assertIsNone(local_thumb_file("p1", "empty"))

    def test_usable_file_rejects_missing_and_empty(self):
        from app.services.project_archive import _usable_file
        good = CFG.project_media_dir("p1") / "a.mp4"
        empty = CFG.project_media_dir("p1") / "empty.mp4"
        empty.write_bytes(b"")
        self.assertEqual(_usable_file(good), good)
        self.assertIsNone(_usable_file(empty))
        self.assertIsNone(_usable_file(CFG.project_media_dir("p1") / "absent.mp4"))
        self.assertIsNone(_usable_file(None))
