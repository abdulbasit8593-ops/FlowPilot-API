import tempfile
import unittest

from app.config import CFG


class PruneLegacyTests(unittest.TestCase):
    def setUp(self):
        self._old = CFG.dataDir
        self.tmp = tempfile.TemporaryDirectory()
        CFG.dataDir = self.tmp.name
        from app.services.registry import Registry
        self.reg = Registry()
        store = self.reg._gen_store("p1")
        store["generations"] = {
            "GEN-00001": {"uid": "GEN-00001", "stableIds": ["t:11111111-2222-3333-4444-555555555555", "e:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"],
                          "tiles": [{"mediaName": "11111111-2222-3333-4444-555555555555"}]},
            "GEN-00002": {"uid": "GEN-00002", "stableIds": ["t:AB-nOUaEABJOv1-0NF_YG58dMfOyWyuDipBuNjXnW"],
                          "tiles": [{"mediaName": "AB-nOUaEABJOv1-0NF_YG58dMfOyWyuDipBuNjXnW"}]},
            "GEN-00003": {"uid": "GEN-00003", "stableIds": ["t:99999999-2222-3333-4444-555555555555"],
                          "tiles": [{"mediaName": "99999999-2222-3333-4444-555555555555"}]},
            "GEN-00004": {"uid": "GEN-00004", "stableIds": [], "tiles": [{"mediaName": None, "errorMessage": None}]},
        }
        store["order"] = ["GEN-00001", "GEN-00002", "GEN-00003", "GEN-00004"]
        self.reg._save_gens("p1")

    def tearDown(self):
        CFG.dataDir = self._old
        self.tmp.cleanup()

    def test_complete_sweep_drops_ghosts_and_token_only_records(self):
        dead = self.reg.prune_ghosts("p1", matched_uids={"GEN-00001"})
        self.assertEqual(sorted(dead), ["GEN-00002", "GEN-00004"])   # token-only + ghost
        left = set(self.reg._gen_store("p1")["generations"])
        self.assertEqual(left, {"GEN-00001", "GEN-00003"})           # matched + unmatched UUID history kept
        self.assertEqual(self.reg._gen_store("p1")["order"], ["GEN-00001", "GEN-00003"])

    def test_matched_token_only_record_is_kept(self):
        dead = self.reg.prune_ghosts("p1", matched_uids={"GEN-00001", "GEN-00002", "GEN-00003"})
        self.assertEqual(dead, ["GEN-00004"])

    def test_unmatched_token_only_record_with_media_on_disk_is_kept(self):
        """F7: the clip is archived on this PC — dropping the record would orphan
        a file the local-first dashboard can still play."""
        d = CFG.project_media_dir("p1")
        d.mkdir(parents=True, exist_ok=True)
        (d / "AB-nOUaEABJOv1-0NF_YG58dMfOyWyuDipBuNjXnW.mp4").write_bytes(b"video")
        dead = self.reg.prune_ghosts("p1", matched_uids={"GEN-00001"})
        self.assertEqual(dead, ["GEN-00004"])                 # ghost only
        left = set(self.reg._gen_store("p1")["generations"])
        self.assertEqual(left, {"GEN-00001", "GEN-00002", "GEN-00003"})

    def test_unmatched_mixed_token_and_uuid_record_is_kept(self):
        """F7: 'token-only' means EVERY id is a CDN token; a row that also has a
        real identity is history, not a pre-identity duplicate."""
        store = self.reg._gen_store("p1")
        store["generations"]["GEN-00005"] = {
            "uid": "GEN-00005",
            "stableIds": ["t:AB-mixedTOKENvalue", "e:77777777-2222-3333-4444-555555555555"],
            "tiles": [{"mediaName": "AB-mixedTOKENvalue"},
                      {"mediaName": "77777777-2222-3333-4444-555555555555"}],
        }
        store["order"].append("GEN-00005")
        self.reg._save_gens("p1")
        dead = self.reg.prune_ghosts("p1", matched_uids={"GEN-00001"})
        self.assertEqual(sorted(dead), ["GEN-00002", "GEN-00004"])
        self.assertIn("GEN-00005", self.reg._gen_store("p1")["generations"])
