"""Generation sessions follow Flow's own records (no browser needed)."""
import json
import time
import unittest
from pathlib import Path

from app.services import flow_rpc
from app.services.flow_rpc import STORE, parse_submit
from app.services.generation_tracker import GenerationTracker

FIX = Path(__file__).with_name("fixtures")
PID = "0396913d-0622-4e26-877f-48157020f1b0"


def body(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def status_body(mid: str, code, prompt: str = "a boat", error: str | None = None, reasons=None,
                created: int | None = None, wid: str = "11111111-2222-3333-4444-555555555555") -> str:
    """A status answer for one video output, shaped like Flow's."""
    st = [code] if error is None else [code, [3, error], reasons or []]
    meta = [[created or int(time.time()), 0], prompt, None, None, None, None,
            [None, [["veo_3_1_t2v_lite_4s_low_priority", 1, None, None, 1, 1]]], None, st, 1]
    rec = [mid, PID, wid, None, None, meta]
    return ")]}'\n\n1\n" + json.dumps([["wrb.fr", "jwpduf", json.dumps([None, 25000, [rec]]), None, None, None, "generic"]])


def ingest(b: str) -> None:
    STORE.ingest_body(b)
    STORE.drain_events()


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.t = GenerationTracker()

    def test_video_from_submit_to_complete(self):
        ingest(body("video_submit.txt"))
        sub = parse_submit(body("video_submit.txt"))
        s = self.t.create_session("A ceramic coffee mug", "video", {"quantity": "x1"}, PID, submit=sub)
        self.assertEqual(s.mediaIds, ["c816beab-e42b-4c81-b23b-89749c59fb68"])
        self.assertEqual(s.expectedCount, 1)
        self.assertEqual(s.status, "queued")
        ingest(body("video_status_generating.txt"))
        self.t._apply(s)
        self.assertEqual(s.status, "generating")
        ingest(body("video_status_done.txt"))
        self.t._apply(s)
        self.assertEqual(s.status, "complete")
        self.assertEqual(s.progress, 100)
        self.assertEqual(s.tiles[0]["mediaName"], "c816beab-e42b-4c81-b23b-89749c59fb68")
        self.assertTrue(s.tiles[0]["isVideo"])

    def test_failure_carries_flows_message_code_and_reasons(self):
        ingest(body("video_failed.txt"))
        s = self.t.create_session("Barack Obama", "video", {}, PID,
                                  submit={"mediaIds": ["7af526a1-dc24-4aec-825d-ee7138aeef70"]})
        self.assertEqual(s.status, "failed")
        e = s.errors[0]
        self.assertEqual((e["code"], e["name"], e["category"], e["reasons"]),
                         (12, "PUBLIC_ERROR_PROMINENT_PEOPLE_FILTER_FAILED", "policy", ["PROMINENT_PERSON"]))
        self.assertIn("prominent people", e["message"])
        self.assertEqual(s.error, e["message"])

    def test_image_is_complete_at_submit(self):
        ingest(body("image_submit.txt"))
        s = self.t.create_session("A red apple", "image", {}, PID, submit=parse_submit(body("image_submit.txt")))
        self.assertEqual(s.status, "complete")
        self.assertFalse(s.tiles[0]["isVideo"])

    def test_partial(self):
        a, b = "aaaaaaaa-0000-4000-8000-000000000001", "aaaaaaaa-0000-4000-8000-000000000002"
        ingest(status_body(a, 3))
        ingest(status_body(b, 4, error="PUBLIC_ERROR_UNSAFE_GENERATION"))
        s = self.t.create_session("two", "video", {}, PID, submit={"mediaIds": [a, b]})
        self.assertEqual(s.status, "partial")
        self.assertEqual((s.completedCount, s.failedCount), (1, 1))
        self.assertEqual(s.errors[0]["code"], 1)

    def test_status_never_steps_back(self):
        m = "aaaaaaaa-0000-4000-8000-000000000003"
        ingest(status_body(m, 2))
        s = self.t.create_session("x", "video", {}, PID, submit={"mediaIds": [m]})
        self.assertEqual(s.status, "generating")
        ingest(status_body(m, 6))          # an older answer arriving late
        self.t._apply(s)
        self.assertEqual(s.status, "generating")

    def test_generation_started_by_hand_is_adopted(self):
        m = "aaaaaaaa-0000-4000-8000-000000000004"
        STORE.ingest_body(status_body(m, 2, prompt="by hand"))
        for kind, rec in STORE.drain_events():
            if kind == "media":
                self.t._on_media(rec)
        self.assertIn(m, self.t._candidates)
        rec, seen = self.t._candidates[m]
        self.t._candidates[m] = (rec, seen - 10)          # past the grace period
        self.t._adopt_candidates()
        s = next(x for x in self.t.sessions.values() if m in x.mediaIds)
        self.assertTrue(s.external)
        self.assertEqual(s.prompt, "by hand")
        self.assertEqual(s.status, "generating")

    def test_submission_without_ids_claims_its_outputs_by_prompt(self):
        s = self.t.create_session("claim me", "video", {"quantity": "x1"}, PID, submit={})
        self.assertEqual(s.status, "submitted")
        m = "aaaaaaaa-0000-4000-8000-000000000005"
        STORE.ingest_body(status_body(m, 6, prompt="Claim  me"))
        for kind, rec in STORE.drain_events():
            if kind == "media":
                self.t._on_media(rec)
        self.assertEqual(s.mediaIds, [m])
        self.assertEqual(s.status, "queued")
        self.assertNotIn(m, self.t._candidates)

    def test_claimed_batch_waits_for_its_other_outputs(self):
        """Flow's answer had no ids (it answered something else first): the
        outputs are claimed by prompt one by one, and the batch is not complete
        after the first finished one."""
        s = self.t.create_session("four lighthouses", "image", {"quantity": "x4"}, PID, submit={})
        first = "aaaaaaaa-0000-4000-8000-000000000021"
        STORE.ingest_body(status_body(first, 3, prompt="four lighthouses"))
        for kind, rec in STORE.drain_events():
            if kind == "media":
                self.t._on_media(rec)
        self.assertEqual(s.mediaIds, [first])
        self.assertEqual(s.status, "generating")          # 1 of 4: keep waiting
        second = "aaaaaaaa-0000-4000-8000-000000000022"
        STORE.ingest_body(status_body(second, 3, prompt="four lighthouses"))
        for kind, rec in STORE.drain_events():
            if kind == "media":
                self.t._on_media(rec)
        self.assertEqual(len(s.mediaIds), 2)
        s.claimedAtMs -= 60_000                            # the grace period is over
        self.t._apply(s)
        self.assertEqual(s.status, "partial")
        self.assertEqual(s.missingCount, 2)
        self.assertIn("never reported the other 2", s.error)

    def test_slots(self):
        for i in range(3):
            m = f"aaaaaaaa-0000-4000-8000-00000000001{i}"
            ingest(status_body(m, 2))
            self.t.create_session("s", "video", {}, PID, submit={"mediaIds": [m]})
        self.assertEqual(self.t.inflight(), 3)


def feed(t: GenerationTracker) -> None:
    """Hand the feed's pending 'media' events to the tracker, like flow_rpc does."""
    for kind, rec in STORE.drain_events():
        if kind == "media":
            t._on_media(rec)


class LateSessionTests(unittest.TestCase):
    """2026-10-22, project 89967e75, b42.1 (Nano Banana Pro x4): Flow answered the
    image submission only after generate_prompt stopped waiting (120 s), so the
    session was created ~2 min after the Generate click without ids, and the
    outputs Flow had stamped right after the click were never claimed."""

    def setUp(self):
        self.t = GenerationTracker()

    def test_outputs_reported_before_the_session_existed_are_claimed(self):
        click = time.time() - 125
        ids = [f"bbbbbbbb-0000-4000-8000-00000000010{i}" for i in range(4)]
        for m in ids:
            STORE.ingest_body(status_body(m, 3, prompt="late lighthouse", created=int(click + 6), wid=m))
        feed(self.t)                                    # no session yet: nobody claims them
        s = self.t.create_session("Late  lighthouse", "image", {"quantity": "x4"}, PID,
                                  submit={"status": "sent", "mediaIds": [], "clickedAtMs": int(click * 1000)})
        self.assertEqual(sorted(s.mediaIds), sorted(ids))
        self.assertEqual(s.status, "complete")
        self.assertEqual(s.completedCount, 4)

    def test_claim_compares_with_the_click_not_with_the_session(self):
        click = time.time() - 125
        s = self.t.create_session("slow answer", "image", {"quantity": "x1"}, PID,
                                  submit={"status": "sent", "mediaIds": [], "clickedAtMs": int(click * 1000)})
        self.assertEqual(s.status, "submitted")
        m = "bbbbbbbb-0000-4000-8000-000000000111"
        STORE.ingest_body(status_body(m, 3, prompt="slow answer", created=int(click + 6), wid=m))
        feed(self.t)                                    # stamped 119 s before the session was created
        self.assertEqual(s.mediaIds, [m])
        self.assertEqual(s.status, "complete")

    def test_older_outputs_of_the_same_prompt_are_not_claimed(self):
        old = "bbbbbbbb-0000-4000-8000-000000000121"
        STORE.ingest_body(status_body(old, 3, prompt="same words", created=int(time.time() - 900), wid=old))
        feed(self.t)
        s = self.t.create_session("same words", "image", {"quantity": "x1"}, PID,
                                  submit={"mediaIds": [], "clickedAtMs": int((time.time() - 10) * 1000)})
        self.assertEqual(s.mediaIds, [])
        self.assertEqual(self.t.reclaim(s.generationId), 0)

    def test_outputs_of_another_session_are_not_claimed(self):
        m = "bbbbbbbb-0000-4000-8000-000000000131"
        STORE.ingest_body(status_body(m, 2, prompt="twin prompt", created=int(time.time() - 5), wid=m))
        STORE.drain_events()
        first = self.t.create_session("twin prompt", "video", {}, PID, submit={"mediaIds": [m]})
        second = self.t.create_session("twin prompt", "video", {"quantity": "x1"}, PID,
                                       submit={"mediaIds": [], "clickedAtMs": int((time.time() - 20) * 1000)})
        self.assertEqual(first.mediaIds, [m])
        self.assertEqual(second.mediaIds, [])

    def test_reclaim_takes_outputs_that_came_without_an_event(self):
        s = self.t.create_session("quiet record", "video", {"quantity": "x1"}, PID,
                                  submit={"mediaIds": [], "clickedAtMs": int((time.time() - 30) * 1000)})
        m = "bbbbbbbb-0000-4000-8000-000000000141"
        STORE.ingest_body(status_body(m, 3, prompt="quiet record", created=int(time.time() - 25), wid=m))
        STORE.drain_events()                            # e.g. read by a project scan: no event reached the tracker
        self.assertEqual(s.mediaIds, [])
        self.assertEqual(self.t.reclaim(s.generationId), 1)
        self.assertEqual(s.mediaIds, [m])
        self.assertEqual(s.status, "complete")

    def test_output_adopted_as_outside_generation_is_handed_back(self):
        """A video Flow reported (in flight) while the API still waited for its
        answer was adopted as an `external` session after ADOPT_GRACE_S."""
        click = time.time() - 60
        m = "bbbbbbbb-0000-4000-8000-000000000151"
        STORE.ingest_body(status_body(m, 2, prompt="in flight first", created=int(click + 3), wid=m))
        feed(self.t)
        rec, seen = self.t._candidates[m]
        self.t._candidates[m] = (rec, seen - 10)
        self.t._adopt_candidates()
        ext = next(x for x in self.t.sessions.values() if m in x.mediaIds)
        self.assertTrue(ext.external)
        s = self.t.create_session("in flight first", "video", {"quantity": "x1"}, PID,
                                  submit={"status": "sent", "mediaIds": [], "clickedAtMs": int(click * 1000)})
        self.assertEqual(s.mediaIds, [m])
        self.assertEqual(s.status, "generating")
        self.assertEqual(ext.status, "abandoned")
        self.assertEqual(ext.mediaIds, [])

    def test_session_without_click_time_keeps_the_old_window(self):
        """Callers that pass no clickedAtMs: the session's creation is the reference, as before."""
        m = "bbbbbbbb-0000-4000-8000-000000000161"
        STORE.ingest_body(status_body(m, 3, prompt="no click time", created=int(time.time() - 120), wid=m))
        feed(self.t)
        s = self.t.create_session("no click time", "image", {"quantity": "x1"}, PID, submit={"mediaIds": []})
        self.assertEqual(s.mediaIds, [])


class ReadOnlyGuard(unittest.TestCase):
    def test_only_read_endpoints_can_be_called(self):
        import asyncio
        r = asyncio.run(flow_rpc.call_rpc("YhhmEf", []))
        self.assertFalse(r["ok"])
        self.assertIn("not an allowed read-only", r["error"])


if __name__ == "__main__":
    unittest.main()
