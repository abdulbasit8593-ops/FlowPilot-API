"""The MCP dispatcher adopts outputs that exist on Flow instead of generating
them again (no browser: the backend calls are stubbed).

2026-10-22, project 89967e75, b42.1 (tag AV-B, Nano Banana Pro x4): Flow's
answer carried no ids, the tracker session went "lost" after 15 minutes, and
the lost path looked up the attempt by media ids only - it had none - so the
item was resubmitted as attempt 2 although its 4 images were in the project."""
import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path

import app.main  # noqa: F401  (configures logging, builds the app)
from app.logger import iso_now_z
from app.mcp import backend
from app.mcp import dispatcher as D
from app.mcp.ledger import Ledger
from app.services.flow_rpc import STORE
from app.services.generation_tracker import GenerationTracker

PID = "89967e75-0000-4000-8000-000000000001"
PROMPT = "The woman in Image 1 is holding the bottle in Image 2"
IDS = [f"cccccccc-0000-4000-8000-00000000000{i}" for i in range(4)]


def row(mid: str, created: float, prompt: str = PROMPT) -> dict:
    """One media of Flow's GetProjectContents answer, as project_contents returns it."""
    return {"mediaId": mid, "projectId": PID, "prompt": prompt, "createdSec": int(created), "state": "complete",
            "isVideo": False, "isUpload": False, "upscaleOf": None, "errorName": None, "modelKey": None}


def iso(sec: float) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(sec, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class LostPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (D.ledger, backend.project_contents, backend.all_sessions_public)
        D.ledger = Ledger(Path(self.tmp.name))
        self.contents: list[dict] = []

        async def contents(project_id):
            return {"ok": True, "media": list(self.contents), "error": None}

        backend.project_contents = contents
        backend.all_sessions_public = lambda: []
        self.d = D.Dispatcher()
        self.submitted = time.time() - 1000

    def tearDown(self):
        D.ledger, backend.project_contents, backend.all_sessions_public = self.saved
        self.tmp.cleanup()

    def attempt(self, tag: str = "AV-B", media_ids=None) -> dict:
        a = D.ledger.add_attempt(PID, tag, {
            "ref": "b42.1", "prompt": PROMPT, "mode": "image", "auto_retry": True,
            "settings": {"mode": "image", "quantity": "x4", "modelName": "Nano Banana Pro", "aspectRatio": "9:16"}})
        a.update(status="submitted", submittedAt=iso(self.submitted), generationId="gen_lost_1",
                 mediaIds=list(media_ids or []), submitStatus="sent")
        return a

    def lost(self) -> dict:
        return {"generationId": "gen_lost_1", "status": "lost", "prompt": PROMPT, "mediaIds": [], "tiles": [],
                "expectedCount": 4, "completedCount": 0, "createdAt": iso(self.submitted + 143),
                "completedAt": iso_now_z(), "error": "Google Flow never reported this generation's outputs."}

    def test_lost_without_ids_adopts_the_outputs_on_flow(self):
        a = self.attempt()
        self.contents = [row(m, self.submitted + 29) for m in IDS]
        asyncio.run(self.d._on_terminal(PID, "AV-B", a, self.lost()))
        self.assertEqual(a["status"], "complete")
        self.assertEqual(sorted(a["mediaIds"]), sorted(IDS))
        self.assertEqual(len(D.ledger.shot(PID, "AV-B")["attempts"]), 1)     # not generated a second time
        self.assertTrue(any("Flow's records have the outputs" in x for x in a["server_did"]))

    def test_lost_without_ids_and_nothing_on_flow_is_resubmitted_once(self):
        a = self.attempt()
        self.contents = [row(m, self.submitted - 600) for m in IDS]           # older outputs of the same prompt
        asyncio.run(self.d._on_terminal(PID, "AV-B", a, self.lost()))
        self.assertEqual(a["status"], "retried")
        self.assertEqual(len(D.ledger.shot(PID, "AV-B")["attempts"]), 2)

    def test_outputs_owned_by_another_attempt_are_not_adopted(self):
        other = self.attempt(tag="AV-C", media_ids=IDS)
        other["status"] = "complete"
        a = self.attempt()
        self.contents = [row(m, self.submitted + 29) for m in IDS]
        asyncio.run(self.d._on_terminal(PID, "AV-B", a, self.lost()))
        self.assertEqual(a["status"], "retried")
        self.assertEqual(other["mediaIds"], IDS)


class ResumeTests(unittest.TestCase):
    """flow_recover(level='resume') found the live session and only re-applied it;
    it now lets the session claim the outputs already in Flow's records."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = GenerationTracker()
        self.saved = (D.ledger, backend.project_contents, backend.tracker)
        D.ledger = Ledger(Path(self.tmp.name))
        self.ids = [f"cccccccc-0000-4000-8000-00000000010{i}" for i in range(4)]
        self.click = time.time() - 200

        async def contents(project_id):
            # Flow's answer to GetProjectContents reaches the data feed (call_rpc ingests it)
            for m in self.ids:
                meta = [[int(self.click + 6), 0], "resume me please", None, None, None, None,
                        [None, [["gem_pix_2", 1]]], None, [3], 1]
                STORE.ingest_body(")]}'\n\n1\n" + json.dumps(
                    [["wrb.fr", "Zzl0ze", json.dumps([[[m, PID, m, None, None, meta]]]), None, None, None, "generic"]]))
            STORE.drain_events()
            return {"ok": True, "media": [], "error": None}

        backend.project_contents = contents
        backend.tracker = lambda: self.t
        self.d = D.Dispatcher()

    def tearDown(self):
        D.ledger, backend.project_contents, backend.tracker = self.saved
        self.tmp.cleanup()

    def test_resume_claims_outputs_for_the_live_session(self):
        s = self.t.create_session("resume me please", "image", {"quantity": "x4"}, PID,
                                  submit={"status": "sent", "mediaIds": [], "clickedAtMs": int(self.click * 1000)})
        self.assertEqual(s.status, "submitted")
        a = D.ledger.add_attempt(PID, "AV-R", {"prompt": "resume me please", "mode": "image",
                                               "settings": {"mode": "image", "quantity": "x4", "modelName": "Nano Banana Pro"}})
        a.update(status="submitted", submittedAt=iso(self.click - 25), generationId=s.generationId, mediaIds=[])
        self.d.running[s.generationId] = (PID, "AV-R")
        self.t.subscribe(self.d._on_session)

        async def go():
            await self.d._reconcile_attempt(PID, "AV-R", a)
            await asyncio.sleep(0.05)                    # let _on_terminal (a task) run

        asyncio.run(go())
        self.assertEqual(s.status, "complete")
        self.assertEqual(sorted(s.mediaIds), sorted(self.ids))
        self.assertEqual(a["status"], "complete")
        self.assertEqual(len(D.ledger.shot(PID, "AV-R")["attempts"]), 1)
        self.assertTrue(any("claimed 4 output(s)" in x for x in a["server_did"]))


if __name__ == "__main__":
    unittest.main()
