"""Offline tests for the ad-production kit (app/mcp/kit.py), the reference analyzer's pure parts and the caption
chunker (app/mcp/analyze.py). No browser, no Flow, no ffmpeg (except the sheet geometry which is arithmetic)."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from app.mcp import analyze as A
from app.mcp.kit import Kit, KitError, auto_seconds, cut_len, example_kit_path
from app.mcp.ledger import Ledger


class KitLoadAndRender(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fp_kit_"))
        self.k = Kit("example", self.tmp / "example")
        self.k.new_from_template(example_kit_path(), "Example")
        self.k.load()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_example_kit_validates(self):
        v = self.k.validate()
        self.assertTrue(v["ok"], v["errors"])
        self.assertEqual(v["counts"]["hooks"], 2)
        self.assertEqual(v["counts"]["clips"], 12)
        self.assertEqual(v["counts"]["sheets"], 3)
        self.assertEqual(v["counts"]["end_frames"], 1)
        # no false positives: 'bloodstream' must not trigger 'blood'
        self.assertFalse(any("blood" in w for w in v["warnings"]), v["warnings"])
        # sheets carry a card by design: no 'no text' warning for them
        self.assertFalse(any(w.startswith("C1") or w.startswith("C2") for w in v["warnings"]), v["warnings"])

    def test_fill_numbers_references_in_order(self):
        p, refs = self.k.frame_prompt("B03")
        self.assertEqual(refs, ["MAYA", "LEO", "JAR"])
        self.assertIn("Maya from Image 1 (", p)
        self.assertIn("Leo from Image 2 (", p)
        self.assertIn("the Dawn Brew jar from Image 3", p)
        self.assertTrue(p.startswith("Use the attached reference images"))
        self.assertIn("No captions, subtitles, watermarks or extra text.", p)
        # second mention of a cast member is the plain name
        p2, _ = self.k.frame_prompt("K01")
        self.assertEqual(p2.count("Leo from Image 1"), 1)

    def test_continuity_reference_line(self):
        p, refs = self.k.frame_prompt("B06")
        self.assertEqual(refs, ["JAR", "F_B03"])
        self.assertIn("Image 2 is my approved B03 frame", p)

    def test_video_prompt_uses_names_only(self):
        vp = self.k.video_prompt("B03")
        self.assertNotIn("Image", vp)
        self.assertIn("No speech, no music", vp)
        self.assertIn("Keep the exact Pixar-style look", vp)

    def test_end_prompt_and_sheet_prompt(self):
        ep, refs = self.k.end_prompt("B05")
        self.assertEqual(refs[0], "@FRAME")
        self.assertTrue(ep.startswith("Image 1 is the start frame"))
        sp, srefs = self.k.sheet_prompt("C2")
        self.assertEqual(srefs, ["C1"])
        self.assertIn("'AGE: 38'", sp)
        self.assertIn("MAYA", sp)
        self.assertIn("Landscape 16:9", sp)
        s0, r0 = self.k.sheet_prompt("S0")
        self.assertIn("DAWN BREW", s0)
        self.assertEqual(r0, [])

    def test_auto_seconds_from_vo(self):
        self.assertEqual(auto_seconds("this is for you.", ("4", "6", "8")), 4)
        self.assertEqual(auto_seconds("A friend handed me Dawn Brew: lion's mane, cordyceps and a quarter of the caffeine.", ("4", "6", "8")), 6)
        self.assertEqual(auto_seconds(" ".join(["word"] * 24), ("4", "6", "8")), 8)
        self.assertEqual(self.k.clip_seconds(self.k.clips["B03"]), 6)
        self.assertEqual(self.k.clip_seconds(self.k.clips["K02"]), 4)
        self.assertIsNone(cut_len("(end card)"))

    def test_items_by_stage(self):
        s0 = self.k.item("sheet", "S0")
        self.assertEqual((s0["mode"], s0["aspect_ratio"], s0["tag"]), ("image", "16:9", "S0"))
        c2 = self.k.item("sheet", "C2")
        self.assertEqual(c2["ingredients"], ["C1"])          # unapproved sheet -> its tag
        fr = self.k.item("frame", "B03")
        self.assertEqual(fr["ingredients"], ["C2", "C1", "S0"])
        self.assertEqual(fr["aspect_ratio"], "9:16")
        with self.assertRaises(KitError):
            self.k.item("video", "B03")                       # no frame yet

    def test_plan_and_marks(self):
        p = self.k.plan()
        self.assertEqual(p["ready"]["sheet"], ["S0", "C1"])
        self.assertIn("C2", p["blocked"]["sheet"])
        self.assertEqual(p["ready"]["frame"], ["B02", "B04"])  # the two MICRO clips without references
        self.assertIn("flow_generate(kit='example', stage='sheet')", p["next"])
        self.k.set_mark("frame", "B01", "redo", "make him older")
        self.assertEqual(self.k.redo_list(), {"frame": [{"id": "B01", "note": "make him older"}]})
        self.assertEqual(self.k.stage_state("frame", "B01")["state"], "redo")
        self.k.set_mark("frame", "B01", "")
        self.assertEqual(self.k.redo_list(), {})
        with self.assertRaises(KitError):
            self.k.set_mark("frame", "B01", "approve")        # nothing generated yet
        st = self.k.status()
        self.assertEqual(len(st["rows"]), 15)
        self.assertTrue(st["page"].endswith("/kits/example"))

    def test_validate_catches_script_mismatch_and_bad_refs(self):
        text = self.k.file.read_text(encoding="utf-8")
        broken = text.replace('("K02", "this is for you.")', '("K02", "this is for you")').replace('refs=["LEO", "MAYA"]', 'refs=["LEO", "NOBODY"]')
        self.k.file.write_text(broken, encoding="utf-8")
        self.k.load()
        v = self.k.validate()
        self.assertFalse(v["ok"])
        self.assertTrue(any("hook H1" in e for e in v["errors"]), v["errors"])
        self.assertTrue(any("NOBODY" in e for e in v["errors"]), v["errors"])

    def test_sheet_with_a_newer_ratio_needs_nano_banana_2_1_or_3(self):
        # Flow offers 4:5, 2:3, 21:9 ... only on Nano Banana 2.1 and (since 2026-12-10) Nano Banana 3. Kit sheets default
        # to Nano Banana 3 since 2026-12-10 (the user: "we will be nano banana 3 from now on"), so a 4:5 sheet is fine
        # until the kit names a model without those ratios.
        text = self.k.file.read_text(encoding="utf-8")
        with_45 = text.replace('dict(id="S0", ', 'dict(id="S0", aspect="4:5", ', 1)
        self.assertNotEqual(with_45, text)
        self.k.file.write_text(with_45, encoding="utf-8")
        self.k.load()
        v = self.k.validate()
        self.assertTrue(v["ok"], v["errors"])
        pro = with_45.replace('FORMAT = {"aspect": "9:16", "seconds": 4, "safe_45": False}',
                              'FORMAT = {"aspect": "9:16", "seconds": 4, "safe_45": False, "sheet_model": "Nano Banana Pro"}')
        self.assertNotEqual(pro, with_45)
        self.k.file.write_text(pro, encoding="utf-8")
        self.k.load()
        v = self.k.validate()
        self.assertTrue(any("sheet S0" in e and "only with Nano Banana 2.1 or Nano Banana 3" in e for e in v["errors"]), v["errors"])

    def test_duplicate_prompts_are_errors(self):
        text = self.k.file.read_text(encoding="utf-8")
        broken = text + "\nCLIPS.append(dict(CLIPS[1], id='K99', vo='(dup of K02)'))\n"
        self.k.file.write_text(broken, encoding="utf-8")
        self.k.load()
        v = self.k.validate()
        self.assertTrue(any("identical prompts" in e for e in v["errors"]), v["errors"])


class KitWithLedger(unittest.TestCase):
    """Marks and stage states against a fake ledger project."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fp_kitl_"))
        import app.mcp.kit as KM
        self.KM = KM
        self._ledger = KM.ledger
        KM.ledger = Ledger(self.tmp / "mcp")
        self.k = Kit("example", self.tmp / "example")
        self.k.new_from_template(example_kit_path(), "Example")
        self.k.state["project"] = "p1"
        self.k.save()
        self.k.load()

    def tearDown(self):
        self.KM.ledger = self._ledger
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _complete(self, tag, mid):
        a = self.KM.ledger.add_attempt("p1", tag, {"prompt": "x", "settings": {"mode": "image"}, "mode": "image"})
        a["status"] = "complete"
        a["outputs"] = [{"mediaId": mid, "state": "complete"}]
        self.KM.ledger.save_project("p1")
        return a

    def test_generated_approved_redo_cycle(self):
        self._complete("C1", "aaaa1111-0000-0000-0000-000000000001")
        self.assertEqual(self.k.stage_state("sheet", "C1")["state"], "generated")
        self.k.set_mark("sheet", "C1", "approve")
        self.assertEqual(self.k.stage_state("sheet", "C1")["state"], "approved")
        self.assertEqual(self.KM.ledger.shot("p1", "C1")["best"], "aaaa1111-0000-0000-0000-000000000001")
        self.assertEqual(self.k.item("sheet", "C2")["ingredients"], ["aaaa1111-0000-0000-0000-000000000001"])
        # a redo note, then a second take: the new take awaits review and the old approval is remembered
        self.k.set_mark("sheet", "C1", "redo", "warmer light")
        self.assertEqual(self.k.stage_state("sheet", "C1")["state"], "redo")
        self._complete("C1", "bbbb2222-0000-0000-0000-000000000002")
        st = self.k.stage_state("sheet", "C1")
        self.assertEqual(st["state"], "generated")
        self.assertEqual(st["attempt"], 2)
        p = self.k.plan("sheet")
        self.assertIn("C1", p["review"]["sheet"])
        self.k.approve_unmarked("sheet")
        self.assertEqual(self.k.chosen_media("sheet", "C1"), "bbbb2222-0000-0000-0000-000000000002")

    def test_video_item_needs_frame_output(self):
        self._complete("S0", "cccc3333-0000-0000-0000-000000000003")
        self.k.set_mark("sheet", "S0", "approve")
        self._complete("B08", "dddd4444-0000-0000-0000-000000000004")
        self.k.set_mark("frame", "B08", "approve")
        it = self.k.item("video", "B08")
        self.assertEqual(it["start"], "dddd4444-0000-0000-0000-000000000004")
        self.assertEqual(it["mode"], "video")
        self.assertEqual(it["seconds"], 4)
        self.assertIn("B08", self.k.plan("video")["ready"]["video"])
        page = self.k.page_state()
        self.assertEqual(page["clips"][-1]["frame"]["state"], "approved")
        self.assertIn("prompts", page["clips"][-1])


class AnalyzePure(unittest.TestCase):
    def test_pick_cuts_adaptive(self):
        # 20 s clip with 10 clear cuts (score .6) and jitter (.1): the adaptive threshold keeps the clear ones
        cands = [(i * 2.0, 0.6) for i in range(1, 10)] + [(i * 2.0 + 0.9, 0.1) for i in range(0, 10)]
        cuts, th = A.pick_cuts(cands, 20.0)
        self.assertEqual(len(cuts), 9)
        self.assertGreaterEqual(th, 0.15)
        shots = A.shots_from_cuts(cuts, 20.0)
        self.assertEqual(len(shots), 10)
        self.assertAlmostEqual(shots[0]["dur"], 2.0, places=2)
        # want_shots picks the strongest N-1 cuts
        cuts2, _ = A.pick_cuts(cands, 20.0, want_shots=4)
        self.assertEqual(len(cuts2), 3)
        # near-duplicate spikes merge
        self.assertEqual(A._merge_close([1.0, 1.1, 1.2, 5.0]), [1.0, 5.0])

    def test_align_words_to_shots_and_stats(self):
        shots = A.shots_from_cuts([2.0, 4.0], 6.0)
        words = [{"w": "one", "s": 0.2, "e": 0.5}, {"w": "two", "s": 2.2, "e": 2.6}, {"w": "three", "s": 5.0, "e": 5.4}]
        A.align_words_to_shots(words, shots)
        self.assertEqual([s["vo"] for s in shots], ["one", "two", "three"])
        st = A.speech_stats(words)
        self.assertEqual(st["words"], 3)

    def test_sheet_grid_tiles_legible(self):
        g = A.M.plan_grid(28, 9 / 16, A.SHEET_BUDGET)
        self.assertGreaterEqual(g["tile_w"], 170)


class Captions(unittest.TestCase):
    def _tokens(self, script, t0=0.0, step=0.3):
        toks = A.script_tokens(script)
        for i, t in enumerate(toks):
            t["s"], t["e"] = round(t0 + i * step, 2), round(t0 + i * step + 0.25, 2)
        return toks

    def test_chunks_respect_rules(self):
        script = "I took Primal Storm every day, for thirty days. My blood sugar went down. Wow."
        caps = A.chunk_captions(self._tokens(script), terms=["Primal Storm"])
        texts = [c["text"] for c in caps]
        # never across a full stop
        for t in texts[:-1]:
            self.assertFalse("." in t[:-1], t)
        # compound terms stay together
        self.assertTrue(any("Primal Storm" in t for t in texts))
        self.assertFalse(any(t.endswith("Primal") for t in texts))
        self.assertTrue(all(c["words"] <= 4 for c in caps))
        self.assertEqual(texts[-1], "Wow.")
        # contiguous timing: each caption ends where the next starts
        for a, b in zip(caps, caps[1:]):
            self.assertEqual(a["end"], b["start"])

    def test_srt_time_and_alignment(self):
        self.assertEqual(A.srt_time(61.5), "00:01:01,500")
        toks = A.script_tokens("Hello there friend.")
        words = [{"w": "hello", "s": 0.1, "e": 0.4}, {"w": "friend", "s": 1.0, "e": 1.3}]
        A.align_script(toks, words)
        self.assertEqual(toks[0]["s"], 0.1)
        self.assertEqual(toks[2]["s"], 1.0)
        self.assertIsNotNone(toks[1]["s"])             # interpolated
        self.assertTrue(0.4 <= toks[1]["s"] <= 1.0)

    def test_units_number_plus_word(self):
        toks = self._tokens("Take 3 capsules every morning.")
        units = A._units(toks, [])
        self.assertEqual(units[1]["text"], "3 capsules")

    def test_no_caption_ends_on_a_function_word(self):
        caps = A.chunk_captions(self._tokens("Every day at three my brain just switched off. Coffee gave me a spike and then a harder crash."))
        texts = [c["text"] for c in caps]
        determiners = {"a", "an", "the", "my", "your", "his", "her", "our", "their", "to", "of", "at", "in", "for"}
        for t in texts:
            if not t.endswith("."):
                self.assertNotIn(t.split()[-1].lower(), determiners, texts)
        self.assertTrue(all(2 <= c["words"] <= 4 for c in caps), texts)
        self.assertEqual(texts[:3], ["Every day at three", "my brain just", "switched off."])


if __name__ == "__main__":
    unittest.main()
