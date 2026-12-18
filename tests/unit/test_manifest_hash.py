import json
import tempfile
import unittest

from app.config import CFG
from app.services.project_archive import manifest_hash


class ManifestHashTests(unittest.TestCase):
    def setUp(self):
        self._old = CFG.dataDir
        self.tmp = tempfile.TemporaryDirectory()
        CFG.dataDir = self.tmp.name

    def tearDown(self):
        CFG.dataDir = self._old
        self.tmp.cleanup()

    def test_missing_manifest_has_no_hash(self):
        self.assertIsNone(manifest_hash(CFG.project_manifest_path("p1")))

    def test_hash_is_sha1_and_changes_with_content(self):
        p = CFG.project_manifest_path("p1")
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps({"a": 1}), encoding="utf-8")
        h1 = manifest_hash(p)
        p.write_text(json.dumps({"a": 2}), encoding="utf-8")
        h2 = manifest_hash(p)
        self.assertEqual(len(h1), 40)
        self.assertNotEqual(h1, h2)
