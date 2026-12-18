"""A video is never archived as a picture (no browser needed).

2026-10-22, project 89967e75, H2-L01: the Omni take 10214c6a (abra_i2v_6s) was
saved as 10214c6a-....jpg - 60 KB, its poster frame. Flow signs two URLs for a
video, /video/<id> and /image/<id> (the poster); the fetch asked for "the
freshest signed URL" of any kind and got the poster. The word check then said
NOT_CHECKED and flow_view could not extract frames, and the .jpg on disk kept
being served as the clip."""
import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app.config import CFG
from app.engine import media_source as MS
from app.engine.media_tracker import (BAD_DOWNLOADS, local_media_file, looks_like_video, media_is_video,
                                      store_media_file)
from app.engine.state import STATE
from app.services.flow_rpc import STORE

PID = "89967e75-0000-4000-8000-0000000000aa"
VID = "dddddddd-0000-4000-8000-000000000001"      # a video (Omni take)
IMG = "dddddddd-0000-4000-8000-000000000002"      # an image (Nano Banana)
UNKNOWN = "dddddddd-0000-4000-8000-0000000000ff"  # Flow's feed never described it
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 2000        # the poster frame
MP4 = b"\x00\x00\x00\x20ftypisom" + b"\x00" * 4000


def record_body(mid: str, model: str, urls: list[str]) -> str:
    """A GetProjectContents answer holding one media record and its signed URLs."""
    meta = [[int(time.time()) - 60, 0], "she says listen to me now", None, None, None, None,
            [None, [[model, 1, None, None, 1, 1]]], None, [3], 1]
    rec = [mid, PID, mid, None, None, meta, None, *urls]
    return ")]}'\n\n1\n" + json.dumps([["wrb.fr", "Zzl0ze", json.dumps([rec]), None, None, None, "generic"]])


def signed(kind: str, mid: str, expires: int) -> str:
    return f"https://flow-content.google/{kind}/{mid}?Expires={expires}&KeyName=k&Signature={kind}"


class MediaKindBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = CFG.dataDir
        CFG.dataDir = self.tmp.name
        self.media = CFG.project_media_dir(PID)
        self.media.mkdir(parents=True)
        now = int(time.time())
        # The poster's URL expires LATER than the video's: "the freshest URL" is the poster.
        STORE.ingest_body(record_body(VID, "abra_i2v_6s", [signed("video", VID, now + 3600), signed("image", VID, now + 7200)]))
        STORE.ingest_body(record_body(IMG, "gem_pix_2", [signed("image", IMG, now + 3600)]))
        STORE.drain_events()

    def tearDown(self):
        CFG.dataDir = self._old
        self.tmp.cleanup()


class LocalFileTests(MediaKindBase):
    def test_flow_record_decides_the_kind(self):
        self.assertTrue(media_is_video(PID, VID))
        self.assertTrue(media_is_video(PID, VID, hint=False))     # a stale registry/scan reading does not win
        self.assertFalse(media_is_video(PID, IMG))
        self.assertIsNone(media_is_video(PID, UNKNOWN))
        self.assertTrue(media_is_video(PID, UNKNOWN, hint=True))

    def test_a_picture_saved_for_a_video_is_not_the_clip(self):
        (self.media / f"{VID}.jpg").write_bytes(JPEG)
        self.assertIsNone(local_media_file(PID, VID))            # so ensure_local_media fetches it again
        (self.media / f"{VID}.mp4").write_bytes(MP4)
        self.assertEqual(local_media_file(PID, VID), self.media / f"{VID}.mp4")

    def test_a_picture_of_an_image_or_of_unknown_media_still_counts(self):
        (self.media / f"{IMG}.jpg").write_bytes(JPEG)
        (self.media / f"{UNKNOWN}.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)
        self.assertEqual(local_media_file(PID, IMG), self.media / f"{IMG}.jpg")
        self.assertEqual(local_media_file(PID, UNKNOWN), self.media / f"{UNKNOWN}.png")

    def test_poster_bytes_are_never_written_for_a_video(self):
        r = store_media_file(PID, VID, JPEG)
        self.assertFalse(r["ok"])
        self.assertIn("poster frame", r["error"])
        self.assertEqual(list(self.media.glob(f"{VID}.*")), [])
        r = store_media_file(PID, IMG, JPEG)
        self.assertTrue(r["ok"])
        self.assertEqual(r["path"], self.media / f"{IMG}.jpg")

    def test_the_real_video_moves_an_old_poster_aside(self):
        (self.media / f"{VID}.jpg").write_bytes(JPEG)
        bad = self.media / BAD_DOWNLOADS
        bad.mkdir()
        (bad / f"{VID}.jpg").write_bytes(b"moved here by hand")      # never overwritten
        r = store_media_file(PID, VID, MP4)
        self.assertTrue(r["ok"])
        self.assertEqual([p.name for p in self.media.glob(f"{VID}.*")], [f"{VID}.mp4"])
        self.assertEqual((bad / f"{VID}.jpg").read_bytes(), b"moved here by hand")
        self.assertEqual(len(list(bad.glob(f"{VID}*.jpg"))), 2)
        self.assertTrue(looks_like_video((self.media / f"{VID}.mp4").read_bytes()))


class FetchTests(MediaKindBase):
    def setUp(self):
        super().setUp()
        self._ctx = STATE.context
        STATE.context = object()
        self.got: list[str] = []
        self.answers: dict[str, bytes] = {}

        async def fake_get(url):
            self.got.append(url)
            kind = url.split("flow-content.google/", 1)[1].split("/", 1)[0]
            return {"ok": True, "data": self.answers.get(kind, MP4 if kind == "video" else JPEG)}

        async def no_answer(mid):
            return False

        self.patches = [mock.patch.object(MS, "_get", fake_get), mock.patch.object(MS, "ask_flow_for_media", no_answer)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        STATE.context = self._ctx
        super().tearDown()

    def test_a_video_is_fetched_from_its_video_url_not_the_newer_poster(self):
        r = asyncio.run(MS.fetch_media(PID, VID, allow_browser=False))
        self.assertTrue(r["ok"], r)
        self.assertTrue(looks_like_video(r["data"]))
        self.assertIn("/video/", r["url"])
        self.assertTrue(all("/image/" not in u for u in self.got))

    def test_poster_bytes_behind_a_video_url_are_refused(self):
        self.answers["video"] = JPEG
        r = asyncio.run(MS.fetch_media(PID, VID, allow_browser=False))
        self.assertFalse(r["ok"])
        self.assertIn("poster frame", r["error"])

    def test_a_video_with_only_its_poster_signed_is_not_fetchable_yet(self):
        late = "dddddddd-0000-4000-8000-000000000003"
        STORE.ingest_body(record_body(late, "abra_i2v_6s", [signed("image", late, int(time.time()) + 7200)]))
        STORE.drain_events()
        r = asyncio.run(MS.fetch_media(PID, late, allow_browser=False))
        self.assertFalse(r["ok"])                                  # MEDIA_NOT_FETCHABLE -> retried later
        self.assertIn("no fresh signed video URL", r["error"])
        self.assertEqual(self.got, [])

    def test_an_image_still_takes_its_picture_url(self):
        r = asyncio.run(MS.fetch_media(PID, IMG, allow_browser=False))
        self.assertTrue(r["ok"], r)
        self.assertIn("/image/", r["url"])


if __name__ == "__main__":
    unittest.main()
