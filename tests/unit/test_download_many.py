import asyncio
import tempfile
import unittest
from unittest import mock

from app.config import CFG
from app.services.project_archive import ArchiveManager


class DownloadManyTests(unittest.TestCase):
    def setUp(self):
        self._old = CFG.dataDir
        self.tmp = tempfile.TemporaryDirectory()
        CFG.dataDir = self.tmp.name
        CFG.project_media_dir("p1").mkdir(parents=True)
        (CFG.project_media_dir("p1") / "ondisk.mp4").write_bytes(b"v")

    def tearDown(self):
        CFG.dataDir = self._old
        self.tmp.cleanup()

    def test_counts_sources_errors_and_progress(self):
        calls = []

        async def fake_media(pid, mn, log=None, *, allow_browser=True, **kw):
            calls.append(("media", mn))
            if mn == "bad":
                return {"ok": False, "error": "Google Flow did not hand over media bad: menu: no Download entry"}
            return {"ok": True, "path": f"{mn}.mp4", "bytes": 100, "source": "signed-url"}

        async def fake_thumb(pid, mn, log=None, *, allow_browser=True):
            calls.append(("thumb", mn))
            if mn == "thumbless":
                return {"ok": False, "error": "thumbnail URL: HTTP 403"}
            return {"ok": True, "path": f"{mn}.jpg", "bytes": 5}

        steps = []

        class P:
            def step(self, phase, message, source=None, **counts):
                steps.append((phase, message, source, counts))
                return self

            def finish(self, *a, **k):
                return self

        am = ArchiveManager()
        with mock.patch("app.engine.media_tracker.archive_media", fake_media), \
             mock.patch("app.engine.media_tracker.archive_thumb", fake_thumb):
            res = asyncio.run(am._download_many("p1", ["ondisk", "good", "bad", "thumbless"], progress=P()))
        self.assertEqual((res["skipped"], res["saved"], res["failed"], res["bytes"]), (1, 2, 1, 200))
        self.assertEqual(res["sources"], {"signed-url": 2})
        errs = {e["mediaName"]: e["error"] for e in res["errors"]}
        self.assertIn("menu: no Download entry", errs["bad"])
        self.assertTrue(errs["thumbless"].startswith("thumbnail:"))   # media saved, thumb failure recorded
        self.assertNotIn(("media", "ondisk"), calls)                   # already on disk: not fetched again
        self.assertEqual(steps[-1][0], "download")
        self.assertEqual((steps[-1][3]["done"], steps[-1][3]["total"]), (4, 4))
        self.assertEqual(steps[-1][2], "Flow")

    def test_thumbnails_only(self):
        async def fake_thumb(pid, mn, log=None, *, allow_browser=True):
            if mn == "have":
                return {"ok": True, "path": "have.jpg", "skipped": True}
            if mn == "nope":
                return {"ok": False, "error": "thumbnail URL: HTTP 403"}
            return {"ok": True, "path": f"{mn}.jpg", "bytes": 5}

        am = ArchiveManager()
        with mock.patch("app.engine.media_tracker.archive_thumb", fake_thumb):
            res = asyncio.run(am._download_many("p1", ["have", "new", "nope"], want_media=False, want_thumb=True))
        self.assertEqual((res["skipped"], res["saved"], res["failed"]), (1, 1, 1))
        self.assertEqual(res["errors"][0]["mediaName"], "nope")

    def test_empty_list(self):
        am = ArchiveManager()
        res = asyncio.run(am._download_many("p1", []))
        self.assertEqual(res, {"saved": 0, "skipped": 0, "failed": 0, "bytes": 0, "errors": [], "sources": {},
                               "breakerTripped": False})

    def test_breaker_trips_after_three_consecutive_browser_refusals(self):
        """R2: after BROWSER_FAILURE_LIMIT (3) consecutive MEDIA fetches fail on
        the browser rungs (hover:/menu:/browser: in the error text), every
        remaining item in the batch is fetched with allow_browser=False."""
        calls = []

        async def fake_media(pid, mn, log=None, *, allow_browser=True, **kw):
            calls.append((mn, allow_browser))
            if allow_browser:
                return {"ok": False, "error": (
                    "Google Flow did not hand over media X: no fresh signed URL known "
                    "| hover: no media response | menu: did not start (or did not finish) "
                    "a download (after 3 attempts)")}
            return {"ok": False, "error": "Media X is not fetchable without the browser: no fresh signed URL known"}

        async def fake_thumb(pid, mn, log=None, *, allow_browser=True):
            return {"ok": True, "path": f"{mn}.jpg", "bytes": 5}

        names = [f"m{i}" for i in range(1, 7)]   # 6 media names, none on disk
        am = ArchiveManager()
        with mock.patch("app.engine.media_tracker.archive_media", fake_media), \
             mock.patch("app.engine.media_tracker.archive_thumb", fake_thumb), \
             mock.patch("app.services.project_archive.ARCHIVE_CONCURRENCY", 1):
            res = asyncio.run(am._download_many("p1", names))

        self.assertEqual(res["failed"], 6)
        self.assertTrue(res["breakerTripped"])
        by_name = {mn: allow_browser for mn, allow_browser in calls}
        self.assertEqual([by_name[n] for n in names[:3]], [True, True, True])
        self.assertEqual([by_name[n] for n in names[3:]], [False, False, False])
        errs = {e["mediaName"]: e["error"] for e in res["errors"]}
        for n in names[3:]:
            self.assertTrue(errs[n].startswith("skipped browser rungs after"), errs[n])
        for n in names[:3]:
            self.assertFalse(errs[n].startswith("skipped browser rungs after"), errs[n])

    def test_breaker_trips_on_thumbnail_only_batch(self):
        """F1: a thumbnails-only batch (want_media=False, as download_thumbnails
        calls it) must feed the SAME circuit breaker as a media batch — a
        thumbnail failure whose error text shows a browser-rung refusal counts
        toward BROWSER_FAILURE_LIMIT too, not just a media failure."""
        calls = []

        async def fake_thumb(pid, mn, log=None, *, allow_browser=True):
            calls.append((mn, allow_browser))
            if allow_browser:
                return {"ok": False, "error": (
                    f"Google Flow gave no thumbnail for {mn}: thumbnail URL: HTTP 403 | browser: refused")}
            return {"ok": False, "error": "thumbnail URL: HTTP 403 (no browser)"}

        names = [f"m{i}" for i in range(1, 7)]   # 6 media names, none on disk
        am = ArchiveManager()
        with mock.patch("app.engine.media_tracker.archive_thumb", fake_thumb), \
             mock.patch("app.services.project_archive.ARCHIVE_CONCURRENCY", 1):
            res = asyncio.run(am._download_many("p1", names, want_media=False, want_thumb=True))

        self.assertEqual(res["failed"], 6)
        self.assertTrue(res["breakerTripped"])
        by_name = {mn: allow_browser for mn, allow_browser in calls}
        self.assertEqual([by_name[n] for n in names[:3]], [True, True, True])
        self.assertEqual([by_name[n] for n in names[3:]], [False, False, False])
        errs = {e["mediaName"]: e["error"] for e in res["errors"]}
        for n in names:
            self.assertTrue(errs[n].startswith("thumbnail:"), errs[n])

    def test_skip_path_records_failed_thumbnail(self):
        """F1: media already on disk still attempts (and keeps the result of)
        its thumbnail fetch — a failure there is recorded in errors[] instead of
        being swallowed by a bare `except Exception: pass`, and the clip still
        counts as skipped rather than failed."""
        async def fake_thumb(pid, mn, log=None, *, allow_browser=True):
            return {"ok": False, "error": "thumbnail URL: HTTP 403"}

        am = ArchiveManager()
        with mock.patch("app.engine.media_tracker.archive_thumb", fake_thumb):
            res = asyncio.run(am._download_many("p1", ["ondisk"], want_media=True, want_thumb=True))

        self.assertEqual((res["skipped"], res["saved"], res["failed"]), (1, 0, 0))
        self.assertEqual(len(res["errors"]), 1)
        self.assertEqual(res["errors"][0]["mediaName"], "ondisk")
        self.assertTrue(res["errors"][0]["error"].startswith("thumbnail:"), res["errors"][0]["error"])
