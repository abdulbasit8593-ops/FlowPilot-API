"""Parsers of Google Flow's own answers (fixtures are real answers, anonymised)."""
import json
import unittest
from pathlib import Path

from app.services.flow_errors import CODES, category, describe, names_in, table
from app.services.flow_rpc import (FlowRpcStore, _envelopes, batch_errors, image_records, media_state,
                                   parse_credits, parse_me, parse_project_page, parse_submit)

FIX = Path(__file__).with_name("fixtures")
PID = "0396913d-0622-4e26-877f-48157020f1b0"


def body(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def payload(name: str):
    return json.loads(next(_envelopes(body(name)))[1])


class MetaParsers(unittest.TestCase):
    def test_me(self):
        me = parse_me(payload("me.txt"))
        self.assertEqual(me["gaiaId"], "100000000000000000001")
        self.assertEqual(me["email"], "test.user@example.com")
        self.assertEqual(me["name"], "Test User")
        self.assertTrue(me["avatar"].startswith("https://"))

    def test_credits(self):
        cr = parse_credits(payload("credits.txt"))
        self.assertIsInstance(cr["credits"], int)
        self.assertTrue(cr["renewsAt"].endswith("Z"))

    def test_project_page(self):
        page = parse_project_page(payload("projects_page.txt"))
        self.assertEqual(len(page["projects"]), 21)
        first = page["projects"][0]
        self.assertTrue(first["updatedAt"].endswith("Z"))
        self.assertIsInstance(first["updatedSec"], int)
        secs = [p["updatedSec"] for p in page["projects"]]
        self.assertEqual(secs, sorted(secs, reverse=True))     # newest-modified first
        self.assertTrue(page["nextToken"])

    def test_meta_parsers_reject_other_payloads(self):
        for name in ("video_submit.txt", "image_submit.txt", "upload_answer.txt"):
            obj = payload(name)
            self.assertIsNone(parse_me(obj), name)
            self.assertIsNone(parse_credits(obj), name)
            self.assertIsNone(parse_project_page(obj), name)


class SubmitAndStatus(unittest.TestCase):
    def test_video_submit_names_the_output(self):
        sub = parse_submit(body("video_submit.txt"))
        self.assertEqual(sub["mediaIds"], ["c816beab-e42b-4c81-b23b-89749c59fb68"])
        self.assertEqual(len(sub["workflowIds"]), 1)
        self.assertIsInstance(sub["credits"], int)

    def test_image_submit_names_the_finished_image(self):
        sub = parse_submit(body("image_submit.txt"))
        self.assertEqual(sub["mediaIds"], ["4f39c159-7eb5-4bec-a8c3-520a4e50c5c1"])
        self.assertEqual(sub["images"], 1)
        recs = image_records(payload("image_submit.txt"))
        self.assertEqual(recs[0]["state"], "complete")
        self.assertEqual(recs[0]["projectId"], PID)
        self.assertEqual(recs[0]["dimensions"], [768, 1376])
        self.assertFalse(recs[0]["isVideo"])

    def test_status_mapping_is_flows_own(self):
        self.assertEqual([media_state(c) for c in (6, 1, 2, 3, 4, 7, 5, None, 99)],
                         ["queued", "generating", "generating", "complete", "failed", "failed", "canceled", None, "generating"])

    def test_store_follows_a_video_to_the_end(self):
        st = FlowRpcStore()
        mid = "c816beab-e42b-4c81-b23b-89749c59fb68"
        for name, state in (("video_submit.txt", "queued"), ("video_status_generating.txt", "generating"),
                            ("video_status_done.txt", "complete")):
            st.ingest_body(body(name))
            self.assertEqual(st.records([mid])[mid]["state"], state, name)
            events = [d for k, d in st.drain_events() if k == "media"]
            self.assertEqual([e["state"] for e in events], [state], name)   # one event per status change
        st.ingest_body(body("video_status_done.txt"))
        self.assertEqual([k for k, _ in st.drain_events() if k == "media"], [])   # no change, no event
        self.assertEqual(st.credits["credits"], 25011)

    def test_get_media_gives_both_signed_urls(self):
        st = FlowRpcStore()
        st.ingest_body(body("video_get_media.txt"))
        mid = "c816beab-e42b-4c81-b23b-89749c59fb68"
        self.assertEqual(st.signed_url(mid, min_ttl_s=-10**10, kind="video")["kind"], "video")
        self.assertEqual(st.signed_url(mid, min_ttl_s=-10**10, kind="image")["kind"], "image")

    def test_failed_generation_carries_flows_reason(self):
        st = FlowRpcStore()
        st.ingest_body(body("video_failed.txt"))
        rec = st.records(["7af526a1-dc24-4aec-825d-ee7138aeef70"])["7af526a1-dc24-4aec-825d-ee7138aeef70"]
        self.assertEqual(rec["state"], "failed")
        self.assertEqual(rec["errorName"], "PUBLIC_ERROR_PROMINENT_PEOPLE_FILTER_FAILED")
        self.assertEqual(rec["errorReasons"], ["PROMINENT_PERSON"])
        errs = batch_errors(body("video_failed.txt"))
        self.assertEqual(errs[0]["code"], 12)
        self.assertEqual(errs[0]["context"]["prompt"], "Barack Obama smiling and waving to a crowd at a rally")
        self.assertIn("prominent people", errs[0]["message"])

    def test_error_envelope(self):
        b = ")]}'\n\n80\n" + json.dumps([["wrb.fr", "YhhmEf", None, None, None, [8, None, [["PUBLIC_ERROR_USER_QUOTA_REACHED"]]], "generic"]])
        errs = batch_errors(b)
        self.assertEqual(errs[0]["name"], "PUBLIC_ERROR_USER_QUOTA_REACHED")
        self.assertEqual(errs[0]["code"], 2)
        self.assertIn("usage limit", errs[0]["message"])

    def test_tokens_are_all_kept(self):
        st = FlowRpcStore()
        mid = "c816beab-e42b-4c81-b23b-89749c59fb68"

        def rec_body(token):
            rec = [mid, PID, "42070ef8-ae55-4453-b72e-af81b80e0ca0", None, None,
                   [[1791153206, 0], "p", None, None, None, f"https://flow.google.com/asb/{token}", None]]
            return ")]}'\n\n1\n" + json.dumps([["wrb.fr", "Zzl0ze", json.dumps([rec]), None, None, None, "generic"]])
        st.ingest_body(rec_body("TOKENA"))
        st.ingest_body(rec_body("TOKENB"))
        self.assertEqual(st.locators_for(mid), [mid, "TOKENB", "TOKENA"])
        self.assertEqual(st.media_id_for_token("TOKENA"), mid)


class RecordKinds(unittest.TestCase):
    def test_upload_record_is_recognised(self):
        from app.services.flow_rpc import _walk_records, parse_record
        recs = []
        _walk_records(payload("upload_answer.txt"), recs)
        p = parse_record(recs[0])
        self.assertTrue(p["isUpload"])
        self.assertEqual((p["mimeType"], p["dimensions"]), ("image/jpeg", [320, 568]))
        self.assertFalse(p["isVideo"])

    def test_generated_image_record_has_its_prompt(self):
        from app.services.flow_rpc import parse_record
        mid, wid = "4f39c159-7eb5-4bec-a8c3-520a4e50c5c1", "db0dff03-27ba-4a0f-98ef-4f38cfcaca4b"
        prompt = "A single red apple on a white marble table"
        rec = [mid, PID, wid, None, None,
               [[1791155486, 0], None, None, None, None, None, [None, None, [[prompt, None, [[[prompt]]]]], [], 1]],
               [[None, 986095398, None, None, None, None, None, prompt, 29, "", None, wid]]]
        p = parse_record(rec)
        self.assertEqual(p["prompt"], prompt)
        self.assertFalse(p["isUpload"])
        self.assertFalse(p["isVideo"])


class References(unittest.TestCase):
    def test_start_frame_reference_is_read(self):
        from app.services.flow_rpc import parse_record
        rec = ["431c9f98-1507-4060-8265-61a0f4f8e0ad", PID, "2c7da982-06d8-4e35-aa89-fdca6346553d", None, None,
               [[1791158400, 0], "ripple", None, None, None, "https://lh3.googleusercontent.com/asb/TOKEN",
                [None, [["veo_3_1_i2v_s_lite_4s_low_priority", 2, [1], None, 1, 1],
                        [[None, 1, "6c33b07b-cb70-4e64-8042-03208c3bf1fb", [None, None, 1, 1]]]], None, None, 1],
                None, [3], 1]]
        p = parse_record(rec)
        self.assertEqual(p["referenceMediaIds"], [{"slot": 1, "mediaId": "6c33b07b-cb70-4e64-8042-03208c3bf1fb"}])
        self.assertTrue(p["isVideo"])
        self.assertEqual(p["thumbToken"], "TOKEN")


class ErrorTable(unittest.TestCase):
    def test_table(self):
        rows = table()
        self.assertGreaterEqual(len(rows), 60)
        self.assertEqual(len({r["code"] for r in rows}), len(rows))

    def test_describe(self):
        d = describe("PUBLIC_ERROR_PROMINENT_PEOPLE_FILTER_FAILED", "video")
        self.assertEqual((d["code"], d["category"]), (12, "policy"))
        self.assertEqual(describe(2)["category"], "quota")
        self.assertEqual(category(27), "timeout")
        generic = describe("PUBLIC_ERROR_UNSPECIFIED", "image")
        self.assertEqual(generic["message"], "Sorry, this image failed to generate.")

    def test_names_in(self):
        self.assertEqual(names_in('["x", "PUBLIC_ERROR_SEXUAL", 3]'), ["PUBLIC_ERROR_SEXUAL"])
        self.assertTrue(all(isinstance(c, int) for c in CODES))


if __name__ == "__main__":
    unittest.main()
