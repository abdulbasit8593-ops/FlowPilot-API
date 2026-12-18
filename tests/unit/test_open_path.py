import tempfile
import unittest
from pathlib import Path

from app.config import CFG
from app.api.local_fs import resolve_openable


class OpenPathTests(unittest.TestCase):
    def setUp(self):
        self._old = CFG.dataDir
        self.tmp = tempfile.TemporaryDirectory()
        CFG.dataDir = self.tmp.name
        (Path(self.tmp.name) / "downloads").mkdir()
        (Path(self.tmp.name) / "downloads" / "a.mp4").write_bytes(b"x")

    def tearDown(self):
        CFG.dataDir = self._old
        self.tmp.cleanup()

    def test_inside_dir_ok(self):
        p = resolve_openable(str(Path(self.tmp.name) / "downloads"))
        self.assertTrue(p.is_dir())

    def test_inside_file_ok(self):
        p = resolve_openable(str(Path(self.tmp.name) / "downloads" / "a.mp4"))
        self.assertTrue(p.is_file())

    def test_root_itself_ok(self):
        self.assertEqual(resolve_openable(self.tmp.name), Path(self.tmp.name).resolve())

    def test_outside_refused(self):
        with self.assertRaises(ValueError):
            resolve_openable(str(Path(self.tmp.name).parent))

    def test_traversal_refused(self):
        with self.assertRaises(ValueError):
            resolve_openable(str(Path(self.tmp.name) / "downloads" / ".." / ".." / "x"))

    def test_missing_reported(self):
        with self.assertRaises(FileNotFoundError):
            resolve_openable(str(Path(self.tmp.name) / "downloads" / "nope.mp4"))
