"""The kit review app's server side (docs/UI_ARCHITECTURE.md), offline, on a throwaway data folder:
the model's buckets (redo with and without a note, redone, approved, to review, your clip), the diff protocol, a kit that
holds only analysis.md, the analysis renderer, and the media index (a video before its poster, empty files ignored).
  .venv\\Scripts\\python.exe -m unittest tests.unit.test_kit_ui"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from app.config import CFG
from app.services import kit_model as KM
from app.services import kit_thumbs as T

M1, M2, M3, M4 = ("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222",
                  "33333333-3333-3333-3333-333333333333", "44444444-4444-4444-4444-444444444444")


def shot(sid, frame=None, video=None, **kw):
    s = {"id": sid, "section": "H1", "line": "Hook 1", "time_label": "", "seconds": None, "words": f"words of {sid}",
         "idea": "", "family": None, "order": 0, "kind": "made"}
    if frame is not None:
        s["frame"] = {"prompt": "a frame", "takes": frame, "picked": frame[0] if frame else None, "status": "complete"}
    if video is not None:
        s["video"] = {"prompt": "Animate this scene.", "takes": video, "picked": video[0] if video else None, "status": "complete" if video else ""}
    s.update(kw)
    return s


class KitUiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="kitui_"))
        self.old = (CFG.dataDir, CFG.kitsDir)
        CFG.dataDir, CFG.kitsDir = str(self.tmp), str(self.tmp / "kits")
        KM._cache.clear()
        KM._analysis_cache.clear()
        k = self.tmp / "kits" / "brk"
        (k / "broll").mkdir(parents=True)
        (k / "state.json").write_text(json.dumps({"title": "B-roll kit", "project": "p1"}), encoding="utf-8")
        page = {"updated": "x", "sections": [{"id": "H1", "name": "Hook 1", "read": ""}], "shots": [
            shot("A1", [M1, M2], [M3]),                                  # video approved below
            shot("A2", [M1], [M3, M4]),                                  # to review
            shot("A3", [M1], [M3]),                                      # redo, no note
            shot("A4", [M1], [M3]),                                      # redo with a note
            shot("A5", [M1], [M3, M4], redone={"kind": "video", "take": M4, "note": "fixed"}),
            {**shot("A6"), "kind": "user_clip"},
        ]}
        (k / "broll" / "broll_page.json").write_text(json.dumps(page), encoding="utf-8")
        self.marks = {"video:A1": {"mark": "approve", "note": "", "mediaId": M3},
                      "video:A3": {"mark": "redo", "note": ""}, "video:A4": {"mark": "redo", "note": "steadier flame"}}
        (k / "broll" / "broll_marks.json").write_text(json.dumps(self.marks), encoding="utf-8")
        a = self.tmp / "kits" / "only-analysis"
        a.mkdir(parents=True)
        (a / "analysis.md").write_text("# New ad - how I read it\n\n**Takeaway.** A short **story**.\n\n## Category\n| a | b |\n| --- | --- |\n| x | y |\n", encoding="utf-8")
        (a / "analysis.json").write_text(json.dumps({"title": "New ad", "category": "cinematic-story", "tiles": [{"label": "Shots", "value": "168"}]}), encoding="utf-8")

    def tearDown(self):
        CFG.dataDir, CFG.kitsDir = self.old
        KM._cache.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_buckets(self):
        m = KM.model("brk")
        it = m["items"]
        self.assertEqual([s["id"] for s in m["sections"] if s.get("view") not in ("document", "timeline", "video", "scenes")], ["brolls"])   # every kit has the 4 universal tabs
        self.assertEqual([s.get("view") for s in m["sections"]][:3], ["document", "timeline", "video"])
        self.assertEqual(m["sections"][-1].get("view"), "scenes")
        self.assertEqual(it["brolls/A1"]["status"], "approved")
        self.assertEqual(it["brolls/A2"]["status"], "review")
        self.assertEqual((it["brolls/A3"]["status"], it["brolls/A3"]["statusLabel"], it["brolls/A3"]["redo"]), ("redo", "Redo, same prompt", "plain"))
        self.assertEqual((it["brolls/A4"]["status"], it["brolls/A4"]["statusLabel"]), ("redo", "Redo with note"))
        self.assertEqual((it["brolls/A5"]["status"], it["brolls/A5"]["statusLabel"]), ("redo", "Redone"))
        self.assertTrue(any(t.get("isNew") for t in it["brolls/A5"]["parts"][1]["takes"]))
        self.assertEqual(it["brolls/A5"]["redoKinds"], ["video"])
        self.assertEqual(it["brolls/A3"]["redoKinds"], ["video"])
        self.assertNotIn("redoKinds", it["brolls/A2"])
        self.assertEqual((it["brolls/A6"]["status"], it["brolls/A6"]["statusLabel"]), ("none", "Your clip"))
        self.assertEqual(it["brolls/A1"]["parts"][1]["shown"], M3)
        self.assertEqual(it["brolls/A1"]["parts"][1]["mark"], {"api": "broll", "kind": "video", "id": "A1"})

    def _redone_kit(self, marks):
        k = self.tmp / "kits" / "brk" / "broll"
        page = json.loads((k / "broll_page.json").read_text(encoding="utf-8"))
        page["shots"] = [shot("R1", [M1, M2], [M3], redone={"kind": "frame", "take": M2, "note": "", "at": "2026-10-28T15:19:30+00:00"})]
        (k / "broll_page.json").write_text(json.dumps(page), encoding="utf-8")
        (k / "broll_marks.json").write_text(json.dumps(marks), encoding="utf-8")
        KM._cache.clear()
        return KM.model("brk")["items"]["brolls/R1"]

    def test_redone_settled_by_any_approved_take(self):
        # P3-B2 on EL WK 41: the frame was redone at 15:19, the user approved an older take at 15:25 -> settled, not "Redone"
        it = self._redone_kit({"frame:R1": {"mark": "approve", "mediaId": M1, "at": "2026-10-28T15:25:09.313Z"},
                               "video:R1": {"mark": "approve", "mediaId": M3, "at": "2026-10-28T18:40:26.553Z"}})
        self.assertEqual(it["status"], "approved")
        self.assertNotIn("redonePending", it)
        self.assertNotIn("redoKinds", it)
        # an approval from before the redo does not settle it: the new take still waits for the user
        it = self._redone_kit({"frame:R1": {"mark": "approve", "mediaId": M1, "at": "2026-10-28T15:00:00Z"}})
        self.assertEqual((it["status"], it["statusLabel"], it["redoKinds"]), ("redo", "Redone", ["image"]))
        self.assertTrue(it["parts"][0]["redonePending"])
        # the new take approved: settled whatever the times say; nothing marked yet: still redone
        self.assertEqual(self._redone_kit({"frame:R1": {"mark": "approve", "mediaId": M2, "at": "2026-10-28T15:00:00Z"}})["status"], "review")
        self.assertEqual(self._redone_kit({})["statusLabel"], "Redone")

    def test_diff(self):
        m = KM.model("brk")
        self.assertEqual(KM.model("brk", since=m["rev"]), {"rev": m["rev"], "same": True})
        self.marks["video:A2"] = {"mark": "approve", "note": "", "mediaId": M4}
        f = self.tmp / "kits" / "brk" / "broll" / "broll_marks.json"
        f.write_text(json.dumps(self.marks), encoding="utf-8")
        os.utime(f, ns=(time.time_ns() + 10**9, time.time_ns() + 10**9))
        d = KM.model("brk", since=m["rev"])
        self.assertFalse(d["full"])
        self.assertEqual(list(d["items"]), ["brolls/A2"])
        self.assertEqual(d["items"]["brolls/A2"]["status"], "approved")
        self.assertTrue(KM.model("brk", since=12345)["full"])          # an unknown revision gets everything

    def test_analysis_only_kit(self):
        slugs = [k["slug"] for k in KM.list_index()]
        self.assertIn("only-analysis", slugs)
        m = KM.model("only-analysis")
        self.assertEqual([s.get("view") for s in m["sections"]], ["document", "timeline", "video", "scenes"])
        self.assertEqual(m["kit"]["title"], "New ad")
        self.assertEqual(m["kit"]["categoryLabel"], "Cinematic Story")
        a = KM.analysis("only-analysis")
        self.assertEqual(a["title"], "New ad - how I read it")
        self.assertIn("<strong>story</strong>", a["takeaway"])
        self.assertEqual(a["sections"][0]["title"], "Category")
        self.assertIn("<table>", a["sections"][0]["html"])
        self.assertEqual(a["tiles"][0]["value"], "168")
        (self.tmp / "kits" / "only-analysis" / "analysis.md").write_text("# X\n\n<script>alert(1)</script>\n", encoding="utf-8")
        KM._analysis_cache.clear()
        self.assertNotIn("<script>", json.dumps(KM.analysis("only-analysis")))   # raw HTML in the markdown is escaped

    def test_media_index(self):
        d = self.tmp / "projects" / "p1" / "media"
        d.mkdir(parents=True)
        (d / f"{M1}.jpg").write_bytes(b"poster")
        (d / f"{M1}.mp4").write_bytes(b"video")
        (d / f"{M2}.png").write_bytes(b"")                           # a failed download: not a file
        self.assertEqual(T.find(["p1"], M1).suffix, ".mp4")
        self.assertIsNone(T.find(["p1"], M2))
        self.assertEqual(T.kit_projects(self.tmp / "kits" / "brk"), ["p1"])


if __name__ == "__main__":
    unittest.main()
