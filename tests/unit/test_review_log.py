"""A redo click must never erase an approval (2026-10-29): every mark write - the live page's /review/batch route (b-roll,
kit and generic marks) and Kit.set_mark - keeps the approval it replaces as `was`, appends one line to
<kit>/review_log.jsonl, and the ledger keeps the approved media ids as `approved_before`. Throwaway data folder only.
  .venv\\Scripts\\python.exe -m unittest tests.unit.test_review_log"""
from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from app.config import CFG
from app.mcp.kit import Kit, example_kit_path, kept_approval
from app.mcp.ledger import Ledger
from app.services import kit_model as KM

M1, M2 = "aaaa1111-0000-0000-0000-000000000001", "bbbb2222-0000-0000-0000-000000000002"


def _log(path: Path) -> list[dict]:
    f = path / "review_log.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


class KitSetMark(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fp_revlog_"))
        import app.mcp.kit as KMOD
        self.KMOD = KMOD
        self._ledger = KMOD.ledger
        KMOD.ledger = Ledger(self.tmp / "mcp")
        self.k = Kit("example", self.tmp / "example")
        self.k.new_from_template(example_kit_path(), "Example")
        self.k.state["project"] = "p1"
        self.k.save()
        self.k.load()

    def tearDown(self):
        self.KMOD.ledger = self._ledger
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _attempt(self, tag, mids):
        a = self.KMOD.ledger.add_attempt("p1", tag, {"prompt": "x", "settings": {"mode": "image"}, "mode": "image"})
        a["status"], a["outputs"] = "complete", [{"mediaId": m, "state": "complete"} for m in mids]
        self.KMOD.ledger.save_project("p1")

    def test_redo_keeps_the_approval_everywhere(self):
        self._attempt("K01", [M1, M2])
        self.k.set_mark("frame", "K01", "approve", media_id=M1)
        rec = self.k.set_mark("frame", "K01", "redo", "older")
        self.assertEqual(rec["was"]["mediaId"], M1)               # the record still says which take was approved
        shot = self.KMOD.ledger.shot("p1", "K01")
        self.assertEqual(shot["approved"], [])                    # no longer approved ...
        self.assertEqual(shot["approved_before"], [M1])           # ... but never forgotten
        st = self.k.stage_state("frame", "K01")
        self.assertEqual((st["state"], st["approved_before"]), ("redo", M1[:8]))
        rec2 = self.k.set_mark("frame", "K01", "redo", "older and taller")   # a note on the redo keeps `was`
        self.assertEqual(rec2["was"]["mediaId"], M1)
        lines = _log(self.k.path)
        self.assertEqual([(x["part"], (x["old"] or {}).get("mark"), x["new"]["mark"]) for x in lines],
                         [("frame:K01", None, "approve"), ("frame:K01", "approve", "redo"), ("frame:K01", "redo", "redo")])
        self.assertEqual(lines[1]["media"], M1)
        self.assertEqual(lines[1]["was"]["mediaId"], M1)
        self.assertEqual(lines[2]["note"], "older and taller")
        self.k.set_mark("frame", "K01", "approve", media_id=M2)  # approving again drops `was`; the log keeps it all
        self.assertNotIn("was", self.k.mark("frame", "K01"))
        self.assertEqual(len(_log(self.k.path)), 4)

    def test_kept_approval_rules(self):
        ap = {"mark": "approve", "mediaId": M1, "at": "t1", "attempt": 1}
        self.assertEqual(kept_approval(ap, {"mark": "redo"})["mediaId"], M1)
        self.assertEqual(kept_approval(ap, {"mark": "approve", "mediaId": M2})["mediaId"], M1)   # another take approved
        self.assertIsNone(kept_approval(ap, {"mark": "approve", "mediaId": M1}))                 # same take: nothing replaced
        self.assertEqual(kept_approval({"mark": "redo", "was": {"mediaId": M1}}, {"mark": ""})["mediaId"], M1)
        self.assertIsNone(kept_approval(None, {"mark": "redo"}))


class PageRoute(unittest.TestCase):
    """POST /api/kits/{slug}/review/batch - what the live kit page sends (static/kit/js/actions.js sendMarks)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fp_revlog_page_"))
        self.old = (CFG.dataDir, CFG.kitsDir)
        CFG.dataDir, CFG.kitsDir = str(self.tmp), str(self.tmp / "kits")
        KM._cache.clear()
        import app.mcp.kit as KMOD
        self.KMOD = KMOD
        self._ledger = KMOD.ledger
        KMOD.ledger = Ledger(self.tmp / "mcp")
        self.kit = self.tmp / "kits" / "revk"
        k = Kit("revk")
        k.new_from_template(example_kit_path(), "Review kit")
        k.state["project"] = "p1"
        k.save()
        (self.kit / "broll").mkdir(parents=True, exist_ok=True)
        page = {"updated": "x", "sections": [{"id": "H1", "name": "Hook 1"}], "shots": [
            {"id": "B1", "section": "H1", "line": "Hook 1", "words": "w", "kind": "made",
             "frame": {"prompt": "f", "takes": [M1, M2], "picked": M1, "status": "complete"}}]}
        (self.kit / "broll" / "broll_page.json").write_text(json.dumps(page), encoding="utf-8")
        a = KMOD.ledger.add_attempt("p1", "K01", {"prompt": "x", "settings": {"mode": "image"}, "mode": "image"})
        a["status"], a["outputs"] = "complete", [{"mediaId": M1, "state": "complete"}]
        KMOD.ledger.save_project("p1")

    def tearDown(self):
        CFG.dataDir, CFG.kitsDir = self.old
        KM._cache.clear()
        self.KMOD.ledger = self._ledger
        shutil.rmtree(self.tmp, ignore_errors=True)

    def post(self, ops):
        from app.api.kit_ui import review_batch
        r = asyncio.run(review_batch("revk", {"ops": ops}))
        body = json.loads(r.body)
        self.assertTrue(body["success"], body)
        self.assertTrue(all(x["ok"] for x in body["results"]), body)
        return body["results"]

    def test_broll_redo_keeps_the_approval_and_logs_both(self):
        ref = {"api": "broll", "kind": "frame", "id": "B1"}
        self.post([{"ref": ref, "mark": "approve", "mediaId": M2}])
        res = self.post([{"ref": ref, "mark": "redo", "note": "brighter"}])      # the page sends no media id on a redo
        marks = json.loads((self.kit / "broll" / "broll_marks.json").read_text(encoding="utf-8"))
        self.assertEqual(marks["frame:B1"]["mark"], "redo")
        self.assertEqual(marks["frame:B1"]["was"]["mediaId"], M2)
        self.assertEqual(res[0]["prev"]["mediaId"], M2)                          # the page's undo still gets the old record
        lines = _log(self.kit)
        self.assertEqual([(x["part"], x["new"]["mark"]) for x in lines], [("broll frame:B1", "approve"), ("broll frame:B1", "redo")])
        self.assertEqual((lines[1]["old"]["mediaId"], lines[1]["note"], lines[1]["by"]), (M2, "brighter", "page"))
        # the page model gains one field the page does not need to know (approvedBefore) and nothing else changes
        part = KM.model("revk")["items"]["brolls/B1"]["parts"][0]
        self.assertEqual((part["state"], part["approvedBefore"]), ("redo", M2))
        # undo (restore the previous record) is logged too
        self.post([{"ref": ref, "mark": "", "restore": res[0]["prev"]}])
        self.assertEqual(json.loads((self.kit / "broll" / "broll_marks.json").read_text(encoding="utf-8"))["frame:B1"]["mark"], "approve")
        self.assertEqual(_log(self.kit)[-1]["by"], "page undo")

    def test_kit_marks_go_through_set_mark(self):
        ref = {"api": "kit", "stage": "frame", "id": "K01"}
        self.post([{"ref": ref, "mark": "approve", "mediaId": M1}])
        self.post([{"ref": ref, "mark": "redo"}])
        st = json.loads((self.kit / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(st["marks"]["frame:K01"]["was"]["mediaId"], M1)
        self.assertEqual(self.KMOD.ledger.shot("p1", "K01")["approved_before"], [M1])
        lines = _log(self.kit)
        self.assertEqual([x["new"]["mark"] for x in lines], ["approve", "redo"])
        self.assertEqual(lines[-1]["by"], "page")

    def test_generic_marks(self):
        ref = {"api": "generic", "section": "scenes", "id": "S1", "part": "image"}
        self.post([{"ref": ref, "mark": "approve", "mediaId": M1}])
        self.post([{"ref": ref, "mark": "redo", "note": "wider"}])
        marks = json.loads((self.kit / "review_marks.json").read_text(encoding="utf-8"))
        self.assertEqual(marks["scenes:S1:image"]["was"]["mediaId"], M1)
        self.assertEqual(len(_log(self.kit)), 2)


if __name__ == "__main__":
    unittest.main()
