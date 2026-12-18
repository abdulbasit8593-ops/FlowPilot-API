"""Accounts, per-account project ownership, change detection and uploads named by Flow."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app.config import CFG

A, B = "100000000000000000001", "100000000000000000002"


def row(pid, name, sec):
    return {"projectId": pid, "name": name, "updatedSec": sec, "updatedAt": "x", "coverUrl": None, "coverMediaId": None}


class AccountTests(unittest.TestCase):
    def setUp(self):
        self._old = CFG.dataDir
        self.tmp = tempfile.TemporaryDirectory()
        CFG.dataDir = self.tmp.name
        from app.services.accounts import Accounts
        self.acc = Accounts()

    def tearDown(self):
        CFG.dataDir = self._old
        self.tmp.cleanup()

    def test_switch_is_detected_and_remembered(self):
        r = self.acc.seen({"gaiaId": A, "email": "a@example.com", "name": "A"})
        self.assertEqual((r["switched"], r["firstConfirmation"]), (False, True))
        r = self.acc.seen({"gaiaId": A, "email": "a@example.com"})
        self.assertEqual((r["switched"], r["firstConfirmation"]), (False, False))
        r = self.acc.seen({"gaiaId": B, "email": "b@example.com"})
        self.assertTrue(r["switched"])
        self.assertEqual(r["previous"], A)
        self.assertEqual(self.acc.current_id(), B)
        from app.services.accounts import Accounts
        again = Accounts()                          # survives a restart, unconfirmed until Flow says so
        self.assertEqual(again.current_id(), B)
        self.assertFalse(again.confirmed)
        self.assertEqual({a["gaiaId"] for a in again.all()}, {A, B})

    def test_credits_are_per_account(self):
        self.acc.seen({"gaiaId": A, "email": "a@example.com"})
        self.acc.set_credits({"credits": 100, "tierCode": 2})
        self.acc.seen({"gaiaId": B, "email": "b@example.com"})
        self.acc.set_credits({"credits": 5})
        self.assertEqual(self.acc.get(A)["credits"], 100)
        self.assertEqual(self.acc.get(B)["credits"], 5)


class OwnershipTests(unittest.TestCase):
    def setUp(self):
        self._old = CFG.dataDir
        self.tmp = tempfile.TemporaryDirectory()
        CFG.dataDir = self.tmp.name
        from app.services.registry import Registry
        self.reg = Registry()

    def tearDown(self):
        CFG.dataDir = self._old
        self.tmp.cleanup()

    def test_each_account_sees_only_its_projects(self):
        self.reg.apply_project_list(A, [row("p1", "one", 10), row("p2", "two", 9)], complete=True)
        self.reg.apply_project_list(B, [row("p3", "three", 8)], complete=True)
        self.assertEqual({p["projectId"] for p in self.reg.project_list(owner=A)}, {"p1", "p2"})
        self.assertEqual({p["projectId"] for p in self.reg.project_list(owner=B)}, {"p3"})
        self.assertEqual(len(self.reg.project_list()), 3)
        self.assertEqual(self.reg.owner_counts(), {A: 2, B: 1})

    def test_deletions_only_within_the_listed_account(self):
        self.reg.apply_project_list(A, [row("p1", "one", 10), row("p2", "two", 9)], complete=True)
        self.reg.apply_project_list(B, [row("p3", "three", 8)], complete=True)
        res = self.reg.apply_project_list(A, [row("p1", "one", 10)], complete=True)
        self.assertEqual(res["deleted"], ["p2"])
        self.assertFalse(self.reg.project_record("p3").get("deleted"))      # B's project untouched
        res = self.reg.apply_project_list(A, [row("p1", "one", 10)], complete=False)
        self.assertEqual(res["deleted"], [])                                # a partial list proves nothing

    def test_new_changed_and_restored(self):
        self.reg.apply_project_list(A, [row("p1", "one", 10)], complete=True)
        res = self.reg.apply_project_list(A, [row("p1", "renamed", 20), row("p9", "new", 30)], complete=True)
        self.assertEqual(res["added"], ["p9"])
        self.assertEqual(res["changed"], ["p1"])
        self.assertEqual(self.reg.project_record("p1")["name"], "renamed")

    def test_stale_means_flow_has_newer_media(self):
        self.reg.apply_project_list(A, [row("p1", "one", 10)], complete=True)
        self.reg.mark_synced("p1")
        synced = self.reg.project_record("p1")["syncedSec"]
        self.reg.set_project_fields("p1", flowNewestSec=synced - 100)
        self.assertFalse(self.reg.project_list(owner=A)[0]["stale"])
        self.reg.set_project_fields("p1", flowNewestSec=synced + 100, newOnFlow=3)
        p = self.reg.project_list(owner=A)[0]
        self.assertTrue(p["stale"])
        self.assertEqual(p["newOnFlow"], 3)
        self.reg.mark_synced("p1")
        rec = self.reg.project_record("p1")
        rec_now = self.reg.project_list(owner=A)[0]
        self.assertEqual(rec["newOnFlow"], 0)
        self.assertEqual(rec_now["stale"], rec["flowNewestSec"] > rec["syncedSec"] + 2)

    def test_old_full_reconcile_never_deletes_other_accounts(self):
        self.reg.apply_project_list(B, [row("p3", "three", 8)], complete=True)
        res = self.reg.reconcile_projects([{"projectId": "p1"}], detect_deletions=True, owner=A)
        self.assertEqual(res["deleted"], [])
        res = self.reg.reconcile_projects([{"projectId": "p1"}], detect_deletions=True)   # owner unknown
        self.assertEqual(res["deleted"], [])


class UploadNamedByFlow(unittest.TestCase):
    def test_upload_completes_from_flows_answer(self):
        from app.services.flow_rpc import NET
        from app.services.upload_tracker import UploadTracker
        body = (Path(__file__).with_name("fixtures") / "upload_answer.txt").read_text(encoding="utf-8")
        t = UploadTracker()
        with mock.patch.object(UploadTracker, "_after_complete", staticmethod(lambda s: None)):
            seq0 = NET.seq
            s = t.create_session("fp_upload_test_1791156330.png", None, [], net_seq=seq0)
            other = t.create_session("someone_else.png", None, [], net_seq=seq0)
            NET.add({"ts": time.time(), "method": "POST", "url": "", "path": "batchexecute:maseQ", "rpc": "maseQ",
                     "status": 200, "request": "", "body": body, "errors": []})
            t._feed_complete([s, other])
        self.assertEqual(s.status, "complete")
        self.assertEqual(s.mediaName, "e163b840-14c8-4bbf-8d52-0cde9cf32597")
        self.assertEqual(s.projectId, "0396913d-0622-4e26-877f-48157020f1b0")
        self.assertNotEqual(other.status, "complete")            # a different file name never steals it

    def test_refused_upload_fails_with_flows_message(self):
        from app.services.flow_rpc import NET
        from app.services.upload_tracker import UploadTracker
        refused = ")]}'\n\n1\n" + json.dumps([["wrb.fr", "maseQ", None, None, None,
                                               [3, None, [["PUBLIC_ERROR_UNSAFE_IMAGE_UPLOAD"]]], "generic"]])
        t = UploadTracker()
        s = t.create_session("bad.png", None, [], net_seq=NET.seq)
        from app.services.flow_rpc import batch_errors
        NET.add({"ts": time.time(), "method": "POST", "url": "", "path": "batchexecute:maseQ", "rpc": "maseQ",
                 "status": 200, "request": "", "body": refused, "errors": batch_errors(refused)})
        t._feed_complete([s])
        self.assertEqual(s.status, "failed")
        self.assertTrue(s.error)
        self.assertIsNotNone(s.flowError)


if __name__ == "__main__":
    unittest.main()
