import json
import time
import unittest

from app.services.flow_rpc import FlowRpcStore

MID = "2e89ddd1-f3c6-4716-9958-fcccc014ddce"
PID = "a198b8fe-3151-478a-977c-e35ddeaa07bd"
EID = "9ac8f107-ccf2-474f-b72e-a0e9b47ca63f"


def body(expires: int, mid: str = MID, token: str = "TOKEN123") -> str:
    """One batchexecute response holding one media record with a signed URL,
    shaped like the live capture of 2026-09-06."""
    url = (f"https://flow-content.google/image/{mid}?Expires={expires}"
           f"&KeyName=labs-flow-prod-cdn-key&Signature=abc")
    record = [mid, PID, EID, "CAE", None,
              [[1788529390, 27353000], "a prompt", None, None, None,
               f"https://flow.google.com/asb/{token}", None],
              1, url, None, None, 660203]
    payload = json.dumps([record])
    return ")]}'\n\n123\n" + json.dumps([["wrb.fr", "Zzl0ze", payload, None, None, None, "generic"]])


class SignedUrlIndexTests(unittest.TestCase):
    def test_indexes_signed_url_by_media_id(self):
        store = FlowRpcStore()
        store.ingest_body(body(int(time.time()) + 3600))
        rec = store.signed_url(MID)
        self.assertIsNotNone(rec)
        self.assertTrue(rec["url"].startswith(f"https://flow-content.google/image/{MID}?Expires="))
        self.assertEqual(rec["kind"], "image")
        self.assertEqual(store.stats["signedUrls"], 1)

    def test_expired_url_is_not_offered_but_kept(self):
        store = FlowRpcStore()
        store.ingest_body(body(int(time.time()) - 10))
        self.assertIsNone(store.signed_url(MID))
        self.assertIsNotNone(store.signed_urls.get(MID))   # kept for the inspector

    def test_url_expiring_within_ttl_is_not_offered(self):
        store = FlowRpcStore()
        store.ingest_body(body(int(time.time()) + 10))
        self.assertIsNone(store.signed_url(MID, min_ttl_s=30))
        self.assertIsNotNone(store.signed_url(MID, min_ttl_s=5))

    def test_newer_expiry_replaces_older(self):
        store = FlowRpcStore()
        store.ingest_body(body(int(time.time()) + 100))
        store.ingest_body(body(int(time.time()) + 5000))
        self.assertGreater(store.signed_url(MID)["expires"], int(time.time()) + 4000)
        store.ingest_body(body(int(time.time()) + 100))      # an older one must not win
        self.assertGreater(store.signed_url(MID)["expires"], int(time.time()) + 4000)

    def test_thumb_url_from_record_token_or_raw_token(self):
        store = FlowRpcStore()
        store.ingest_body(body(int(time.time()) + 3600))
        self.assertEqual(store.thumb_url(MID), "https://flow.google.com/asb/TOKEN123")
        self.assertEqual(store.thumb_url(MID, size="s512-rw"), "https://flow.google.com/asb/TOKEN123=s512-rw")
        self.assertEqual(store.thumb_url("AB-rawtoken"), "https://flow.google.com/asb/AB-rawtoken")
        self.assertIsNone(store.thumb_url("00000000-0000-0000-0000-000000000000"))
        self.assertIsNone(store.thumb_url(None))
