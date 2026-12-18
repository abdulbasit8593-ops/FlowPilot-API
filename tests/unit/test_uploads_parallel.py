"""MCP uploads several at once, matched exactly (app/mcp/refs.py, 2026-10-29).

The user: "make sure that we can easily do many uploads at the same time". Before, each upload held a lock from the
hand-over until Flow had finished it (one for every named upload, one per project for the rest). Now the waits overlap -
at most the user's "uploads at once" - and an upload is matched by something only it has: its file name is unique among
the uploads in flight (two pictures under one name go up one after the other), and a picture is taken from Flow's listing
only when it is new (an older picture of that name never, even when the "before" listing could not be read).
No browser, no real data folder: Flow is a fake, the data folder and the ledger are temp folders.
  .venv\\Scripts\\python.exe -m unittest tests.unit.test_uploads_parallel"""
import asyncio
import hashlib
import tempfile
import time
import unittest
import uuid
from pathlib import Path

import app.main  # noqa: F401  (configures logging, builds the app)
from app.config import CFG
from app.mcp import backend, safety
from app.mcp import refs as R
from app.mcp.ledger import Ledger
from app.services.registry import registry

PID = "0d7f23ff-0000-4000-8000-0000000000cc"           # not a real project


class FakeFlow:
    """Flow's file chooser and project listing: a handed-over file becomes a media of its file name after `delay` s."""

    def __init__(self, delay: float = 0.15):
        self.delay = delay
        self.media: list[dict] = []
        self.picks: list[list[str]] = []
        self.processing: dict[str, int] = {}          # file name -> uploads of it not in the listing yet
        self.busy = 0
        self.max_busy = 0
        self.same_name_overlap = False
        self.fail_listing = 0
        self.refuse: set[str] = set()

    async def upload_files(self, project_id, paths):
        await asyncio.sleep(0.02)
        names = [p.name for p in paths]
        self.picks.append(names)
        for p in paths:
            if self.processing.get(p.name):
                self.same_name_overlap = True         # a second upload of a name while the first is still on its way
            self.processing[p.name] = self.processing.get(p.name, 0) + 1
            asyncio.get_running_loop().create_task(self._finish(p.name, hashlib.sha256(p.read_bytes()).hexdigest()))
        return {"ok": True, "uploads": [{"filename": n} for n in names], "netSeq": 10 ** 9}

    async def _finish(self, name: str, sha: str) -> None:
        self.busy += 1
        self.max_busy = max(self.max_busy, self.busy)
        await asyncio.sleep(self.delay)
        failed = name in self.refuse
        self.media.append({"mediaId": str(uuid.uuid4()), "title": name, "state": "failed" if failed else "complete",
                           "errorName": "PUBLIC_ERROR_IMAGE_REJECTED" if failed else None,
                           "createdSec": time.time(), "sha": sha})
        self.processing[name] -= 1
        self.busy -= 1

    async def project_contents(self, project_id):
        if self.fail_listing > 0:
            self.fail_listing -= 1
            return {"ok": False, "media": [], "error": "Flow did not answer"}
        return {"ok": True, "media": [dict(m) for m in self.media]}

    def sha_of(self, media_id: str) -> str | None:
        return next((m["sha"] for m in self.media if m["mediaId"] == media_id), None)


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.flow = FakeFlow()
        self.saved = (CFG.dataDir, R.ledger, R.POLL_S, R.LIST_EVERY_S, backend.upload_files, backend.project_contents,
                      registry.mark_image_hash, registry.find_by_hash, registry.forget_image_hash)
        CFG.dataDir = str(self.dir / "data")
        R.ledger = Ledger(self.dir / "data" / "mcp")
        R.POLL_S, R.LIST_EVERY_S = 0.02, 0.05
        backend.upload_files = self.flow.upload_files
        backend.project_contents = self.flow.project_contents
        registry.mark_image_hash = lambda *a, **k: None
        registry.find_by_hash = lambda *a, **k: None
        registry.forget_image_hash = lambda *a, **k: None
        for st in (R._busy_titles, R._claimed, R._waiting, R._listing, R._listing_busy):
            st.clear()
        R._in_flight[0] = 0
        backend._upload_locks.clear()

    def tearDown(self):
        (CFG.dataDir, R.ledger, R.POLL_S, R.LIST_EVERY_S, backend.upload_files, backend.project_contents,
         registry.mark_image_hash, registry.find_by_hash, registry.forget_image_hash) = self.saved
        backend._upload_locks.clear()
        self.tmp.cleanup()

    def picture(self, name: str, content: str) -> Path:
        p = self.dir / "src" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\x89PNG fake " + content.encode())
        return p

    @staticmethod
    def sha(p: Path) -> str:
        return hashlib.sha256(p.read_bytes()).hexdigest()

    def gather(self, *coros):
        async def go():
            return await asyncio.gather(*coros)
        return asyncio.run(go())

    def test_many_uploads_travel_together_up_to_the_users_number(self):
        safety.save({"uploads_at_once": 3}, R.ledger.root)
        files = [self.picture(f"f{i}.png", f"picture {i}") for i in range(6)]
        t0 = time.monotonic()
        rs = self.gather(*(R.upload_once(PID, f, timeout_s=20) for f in files))
        took = time.monotonic() - t0
        self.assertTrue(all(r["ok"] for r in rs), rs)
        self.assertEqual(len({r["mediaId"] for r in rs}), 6)
        for f, r in zip(files, rs):
            self.assertEqual(self.flow.sha_of(r["mediaId"]), self.sha(f))      # every file got its own picture's id
            self.assertEqual(R.ledger.project(PID)["assets"][r["mediaId"]]["sha256"], self.sha(f))
        self.assertGreaterEqual(self.flow.max_busy, 2)                        # they travelled together ...
        self.assertLessEqual(self.flow.max_busy, 3)                           # ... never more than the setting
        self.assertLess(took, 6 * self.flow.delay + 1.5)
        self.assertEqual(R.uploads_in_flight(), 0)

    def test_two_pictures_under_one_name_never_swap_ids(self):
        a, b = self.picture("a.png", "bottle one"), self.picture("b.png", "bottle two")
        rs = self.gather(R.upload_once(PID, a, name="Tavio_Bottle.png", timeout_s=20),
                         R.upload_once(PID, b, name="Tavio_Bottle.png", timeout_s=20))
        self.assertTrue(all(r["ok"] for r in rs), rs)
        self.assertNotEqual(rs[0]["mediaId"], rs[1]["mediaId"])
        self.assertEqual(self.flow.sha_of(rs[0]["mediaId"]), self.sha(a))
        self.assertEqual(self.flow.sha_of(rs[1]["mediaId"]), self.sha(b))
        self.assertFalse(self.flow.same_name_overlap)                         # one after the other

    def test_without_a_before_listing_an_older_picture_of_that_name_is_never_taken(self):
        old = {"mediaId": str(uuid.uuid4()), "title": "Hero.png", "state": "complete", "createdSec": time.time() - 3600,
               "sha": "an older picture of that name"}
        self.flow.media.append(old)
        self.flow.fail_listing = 2                                            # the "before" listing cannot be read
        p = self.picture("hero.png", "the new hero")
        r = self.gather(R.upload_once(PID, p, name="Hero.png", timeout_s=20))[0]
        self.assertTrue(r["ok"], r)
        self.assertNotEqual(r["mediaId"], old["mediaId"])
        self.assertEqual(self.flow.sha_of(r["mediaId"]), self.sha(p))

    def test_one_call_puts_a_shared_name_in_separate_picks(self):
        a, b, c = self.picture("x1.png", "one"), self.picture("x2.png", "two"), self.picture("x3.png", "three")
        rs = asyncio.run(R.upload_named_many(PID, [(a, "Same.png"), (b, "Same.png"), (c, "Other.png")], timeout_s=20))
        self.assertTrue(all(r["ok"] for r in rs), rs)
        self.assertEqual(len({r["mediaId"] for r in rs}), 3)
        for f, r in zip((a, b, c), rs):
            self.assertEqual(self.flow.sha_of(r["mediaId"]), self.sha(f))
        self.assertTrue(all(pick.count("Same.png") <= 1 for pick in self.flow.picks), self.flow.picks)
        self.assertFalse(self.flow.same_name_overlap)

    def test_the_same_picture_twice_at_once_goes_up_once(self):
        p = self.picture("same.png", "one picture")
        rs = self.gather(R.upload_once(PID, p, timeout_s=20), R.upload_once(PID, p, timeout_s=20))
        self.assertEqual(rs[0]["mediaId"], rs[1]["mediaId"])
        self.assertEqual(sum(len(pick) for pick in self.flow.picks), 1)
        self.assertEqual(sorted(bool(r.get("deduped")) for r in rs), [False, True])

    def test_a_refused_upload_fails_with_flows_reason(self):
        p = self.picture("bad.png", "refused")
        self.flow.refuse.add("Bad.png")
        r = self.gather(R.upload_once(PID, p, name="Bad.png", timeout_s=20))[0]
        self.assertFalse(r["ok"])
        self.assertIn("IMAGE_REJECTED", str(r["error"]))


if __name__ == "__main__":
    unittest.main()
