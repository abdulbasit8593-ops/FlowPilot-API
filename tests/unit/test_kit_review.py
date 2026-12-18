"""Regression tests for the findings of the kit-layer review (2026-10-10): marks before any attempt, approving an
older take, a failed retry after approval, placeholders, caption edge cases."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from app.mcp import analyze as A
from app.mcp.kit import Kit, KitError, example_kit_path
from app.mcp.ledger import Ledger


class MarksAndAttempts(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fp_kitr_"))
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

    def _attempt(self, tag, mids=(), status="complete", error=None):
        a = self.KM.ledger.add_attempt("p1", tag, {"prompt": "x", "settings": {"mode": "image"}, "mode": "image"})
        a["status"] = status
        a["outputs"] = [{"mediaId": m, "state": "complete"} for m in mids]
        if error:
            a["error"] = error
        self.KM.ledger.save_project("p1")
        return a

    def test_redo_before_any_attempt_then_generated(self):
        self.k.set_mark("frame", "B01", "redo", "make him older")
        self.assertEqual(self.k.stage_state("frame", "B01")["state"], "redo")
        self._attempt("B01", ["aaaa0000-0000-0000-0000-000000000001"])
        st = self.k.stage_state("frame", "B01")           # used to raise TypeError (None >= 1)
        self.assertEqual(st["state"], "generated")
        self.assertIn("B01", self.k.plan("frame")["review"]["frame"])
        self.assertTrue(self.k.status()["rows"])

    def test_approve_an_older_take_explicitly(self):
        m1, m2 = "1111aaaa-0000-0000-0000-000000000001", "2222bbbb-0000-0000-0000-000000000002"
        self._attempt("C1", [m1])
        self._attempt("C1", [m2])
        rec = self.k.set_mark("sheet", "C1", "approve", media_id="1111aaaa")   # prefix of the older take
        self.assertEqual(rec["mediaId"], m1)
        self.assertEqual(rec["attempt"], 1)
        st = self.k.stage_state("sheet", "C1")
        self.assertEqual(st["state"], "approved")
        self.assertEqual(st["approved_attempt"], 1)
        self.assertEqual(st.get("new_take"), 2)
        self.assertEqual(self.k.chosen_media("sheet", "C1"), m1)
        self.assertEqual(self.k.item("sheet", "C2")["ingredients"], [m1])
        with self.assertRaises(KitError):
            self.k.set_mark("sheet", "C1", "approve", media_id="9999dead")
        # a note added later keeps the chosen take
        rec2 = self.k.set_mark("sheet", "C1", "approve", note="keep the glasses")
        self.assertEqual(rec2["mediaId"], m1)
        # approve_unmarked never touches an approved item
        self.assertEqual(self.k.approve_unmarked("sheet"), [])

    def test_failed_retry_keeps_the_approval(self):
        m1 = "f1f1f1f1-0000-0000-0000-000000000001"
        self._attempt("S0", [m1])
        self.k.set_mark("sheet", "S0", "approve")
        self._attempt("S0", [], status="failed", error={"code": "FLOW_12", "kind": "policy", "next": "rephrase"})
        st = self.k.stage_state("sheet", "S0")
        self.assertEqual(st["state"], "approved")
        self.assertTrue(st.get("last_attempt_failed"))
        self.assertEqual(self.k.chosen_media("sheet", "S0"), m1)
        self.assertIn("S0", self.k.plan("sheet")["done"]["sheet"])
        self.assertTrue(self.k.deps_ok("frame", "B08")[0])          # B08 only needs S0
        self.assertIn("retry failed FLOW_12", self.k.status()["rows"][0]["sheet"])

    def test_tag_prefix_in_sheet_fallbacks(self):
        self.k.state["tag_prefix"] = "kit."
        self.k.save()
        it = self.k.item("frame", "K01")                     # C1 has no output yet -> its (prefixed) tag
        self.assertEqual(it["ingredients"], ["kit.C1"])
        self.assertEqual(it["tag"], "kit.K01")


class Placeholders(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fp_kitp_"))
        self.k = Kit("example", self.tmp / "example")
        self.k.new_from_template(example_kit_path(), "Example")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _patch(self, extra: str):
        self.k.file.write_text(self.k.file.read_text(encoding="utf-8") + "\n" + extra + "\n", encoding="utf-8")
        self.k.load()

    def test_continuity_placeholder_rejected_in_video_text(self):
        self._patch('CLIPS[-1]["video"] = "Slow push-in on the jar from {F_B03}."\nCLIPS[-1]["refs"] = ["JAR", "F_B03"]')
        v = self.k.validate()
        self.assertTrue(any("cannot be used in video text" in e for e in v["errors"]), v["errors"])

    def test_lowercase_continuity_ids_and_leftovers(self):
        self._patch('CONT["F_E1a"] = "K01"\nCLIPS[-1]["refs"] = ["JAR", "F_E1a"]\n'
                    'CLIPS[-1]["start"] = "{JAR} in the room of {F_E1a}, plus {NOPE} and {#JAR}."')
        self.k.load()
        v = self.k.validate()
        self.assertTrue(any("NOPE" in e for e in v["errors"]), v["errors"])
        self._patch('CLIPS[-1]["start"] = "{JAR} in the room of {F_E1a}, Image {#JAR}."')
        p, refs = self.k.frame_prompt("B08")
        self.assertIn("Image 2 is my approved K01 frame", p)
        self.assertIn("room of Image 2", p)
        self.assertNotIn("{", p)


class CaptionEdgeCases(unittest.TestCase):
    def test_leading_unmatched_words_never_go_negative(self):
        toks = A.script_tokens("Gentlemen, listen up right now.")
        words = [{"w": "listen", "s": 0.0, "e": 0.3}, {"w": "up", "s": 0.3, "e": 0.5}, {"w": "right", "s": 0.5, "e": 0.7}, {"w": "now", "s": 0.7, "e": 0.9}]
        A.align_script(toks, words)
        self.assertGreaterEqual(toks[0]["s"], 0.0)
        caps = A.chunk_captions(toks)
        self.assertTrue(all(c["end"] > c["start"] >= 0 for c in caps), caps)
        self.assertEqual(A.srt_time(-0.6), "00:00:00,000")

    def test_terms_never_cross_a_sentence_end(self):
        toks = A.script_tokens("It is in your blood. Sugar spikes wreck your energy.")
        for i, t in enumerate(toks):
            t["s"], t["e"] = i * 0.3, i * 0.3 + 0.25
        caps = A.chunk_captions(toks)
        texts = [c["text"] for c in caps]
        self.assertTrue(any(t.endswith("blood.") for t in texts), texts)
        self.assertFalse(any("blood. Sugar" in t for t in texts), texts)

    def test_abbreviations_are_not_sentence_ends(self):
        toks = A.script_tokens("Ask Dr. Smith about Primal Storm today. Thanks.")
        self.assertFalse(toks[1]["end"])
        self.assertTrue(toks[6]["end"])
        self.assertFalse(A.is_sentence_end("e.g."))
        self.assertTrue(A.is_sentence_end("now!"))


class SecondReview(unittest.TestCase):
    """Regressions for the second adversarial review (2026-10-10, afternoon): marks while a take generates, the page's
    chosen output, note-only marks, the ledger's best after a redo, plan.next with blocked items, kit.py shape errors,
    hook vo drift, aspects and models, F_ refs in end frames, word counting, the seconds warning, duplicate ids, cycles."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fp_kitr2_"))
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

    def _attempt(self, tag, mids=(), status="complete"):
        a = self.KM.ledger.add_attempt("p1", tag, {"prompt": "x", "settings": {"mode": "image"}, "mode": "image"})
        a["status"] = status
        a["outputs"] = [{"mediaId": m, "state": "complete"} for m in mids]
        self.KM.ledger.save_project("p1")
        return a

    def _patch(self, extra: str):
        self.k.file.write_text(self.k.file.read_text(encoding="utf-8") + "\n" + extra + "\n", encoding="utf-8")
        self.k.load()

    M1 = "aaaa1111-0000-0000-0000-000000000001"
    M2 = "bbbb2222-0000-0000-0000-000000000002"
    M3 = "cccc3333-0000-0000-0000-000000000003"

    def test_redo_while_a_take_generates_keeps_it_in_flight_and_reviews_it(self):
        self._attempt("B01", [self.M1])
        self._attempt("B01", status="generating")                    # take 2 is working
        rec = self.k.set_mark("frame", "B01", "redo", "older")
        self.assertEqual(rec["attempt"], 1)                           # bound to the take the user has seen
        self.assertEqual(self.k.stage_state("frame", "B01")["state"], "generating")
        self.assertNotIn("B01", self.k.plan("frame").get("ready", {}).get("frame", []))
        a2 = self.KM.ledger.shot("p1", "B01")["attempts"][-1]
        a2["status"], a2["outputs"] = "complete", [{"mediaId": self.M2, "state": "complete"}]
        self.KM.ledger.save_project("p1")
        st = self.k.stage_state("frame", "B01")
        self.assertEqual(st["state"], "generated")                   # the new take awaits review, the note travels with it
        self.assertEqual(st["note"], "older")
        self.assertIn("B01", self.k.plan("frame")["review"]["frame"])
        # a redo with no finished take at all binds to nothing and never hides the first take
        self._attempt("B02", status="queued")
        self.k.set_mark("frame", "B02", "redo", "bluer")
        self.assertEqual(self.k.stage_state("frame", "B02")["state"], "queued")

    def test_approve_without_a_pick_takes_the_output_the_page_shows(self):
        self._attempt("K01", [self.M1, self.M2])                      # quantity 2: the page shows the LAST output large
        self.assertEqual(self.k.chosen_media("frame", "K01"), self.M2)
        self.assertEqual(self.k.stage_state("frame", "K01")["media8"], "bbbb2222")
        rec = self.k.set_mark("frame", "K01", "approve")
        self.assertEqual(rec["mediaId"], self.M2)

    def test_note_alone_is_a_comment_and_a_redo_clears_the_ledger_best(self):
        self._attempt("C1", [self.M1])
        self.k.set_mark("sheet", "C1", "approve")
        self.assertEqual(self.KM.ledger.shot("p1", "C1")["best"], self.M1)
        self.k.set_mark("sheet", "C1", "", "love the glasses")      # a note without a mark: the approval is taken back, the note stays
        st = self.k.stage_state("sheet", "C1")
        self.assertEqual((st["state"], st["note"]), ("generated", "love the glasses"))
        self.assertEqual(self.k.redo_list(), {})
        self.assertEqual(self.KM.ledger.shot("p1", "C1")["best"], self.M1)   # best falls back to the newest take (the only one here), never to None or the oldest output
        self.assertNotIn(self.M1, self.KM.ledger.shot("p1", "C1")["approved"])
        self.k.set_mark("sheet", "C1", "")                            # clear with note=None keeps the comment
        self.assertEqual(self.k.mark("sheet", "C1")["note"], "love the glasses")
        self.k.set_mark("sheet", "C1", "", "")                        # an explicit empty note removes the record
        self.assertIsNone(self.k.mark("sheet", "C1"))
        with self.assertRaises(KitError):
            self.k.set_mark("sheet", "C1", "approved")                # not a mark

    def test_plan_next_names_the_blocked_items_not_collect(self):
        nxt = self.k.plan("video")["next"]
        self.assertIn("blocked", nxt)
        self.assertNotIn("collect", nxt)
        self.assertIn("frame not approved", nxt)

    def test_tuple_field_is_a_kit_error_not_a_traceback(self):
        self.k.file.write_text(self.k.file.read_text(encoding="utf-8") + '\nCLIPS[0]["start"] = ("a line",\n    "another line")\n', encoding="utf-8")
        with self.assertRaises(KitError) as cm:
            self.k.load()
        self.assertIn("stray comma", str(cm.exception))
        self.assertIn("K01", str(cm.exception))

    def test_hook_clip_vo_must_be_its_slice(self):
        self._patch('CLIPS[0]["vo"] = "If your afternoon crash hits"')
        v = self.k.validate()
        self.assertTrue(any("differs from its slice" in e for e in v["errors"]), v["errors"])

    def test_aspect_and_model_names_are_checked(self):
        self._patch('CLIPS[1]["aspect"] = "1:1"\nCLIPS[2]["model"] = "Veo 9"\nCLIPS[3]["image_model"] = "Gemini Omni 1.1 Flash"')
        v = self.k.validate()
        self.assertTrue(any("K02: aspect '1:1'" in e for e in v["errors"]), v["errors"])
        self.assertTrue(any("K03: model 'Veo 9'" in e for e in v["errors"]), v["errors"])
        self.assertTrue(any("K04: image_model" in e for e in v["errors"]), v["errors"])
        # the skill's name for the paid video model is accepted through the alias
        self._patch('CLIPS[2]["model"] = "Gemini Omni 1.1 Flash"\nCLIPS[3]["image_model"] = "Nano Banana Pro"\nCLIPS[1]["aspect"] = "9:16"')
        v2 = self.k.validate()
        self.assertFalse(any("K03" in e for e in v2["errors"]), v2["errors"])
        self.assertTrue(self.k._is_realistic(self.k.clips["K03"]))

    def test_cast_without_sheet_in_refs_is_an_error(self):
        self._patch('CAST["BOSS"] = dict(name="the boss", long="the boss from Image {n} (grey suit)")\nCLIPS[0]["refs"] = ["LEO", "BOSS"]')
        v = self.k.validate()
        self.assertTrue(any("BOSS" in e and "no sheet" in e for e in v["errors"]), v["errors"])

    def test_continuity_ref_works_in_end_text_and_gates_the_end_frame(self):
        self._patch('CLIPS[8]["refs"] = ["LEO", "F_B03"]\nCLIPS[8]["end"] = "The same desk from {F_B03}: the list is ticked."')   # B05
        ep, refs = self.k.end_prompt("B05")
        self.assertEqual(refs, ["@FRAME", "LEO", "F_B03"])
        self.assertIn("Image 3 is my approved B03 frame", ep)
        self.assertIn("desk from Image 3", ep)
        self.assertIn("9:16 framing", ep)
        self.assertEqual(self.k.deps_ok("end", "B05"), (False, "frame not approved"))
        self._attempt("B05", [self.M1])
        self.k.set_mark("frame", "B05", "approve")
        self.assertEqual(self.k.deps_ok("end", "B05"), (False, "sheet C1 not approved"))   # the end frame attaches Leo's sheet too
        self._attempt("C1", [self.M3])
        self.k.set_mark("sheet", "C1", "approve")
        self.assertEqual(self.k.deps_ok("end", "B05"), (False, "frame B03 not approved"))

    def test_words_count_unicode_apostrophes_and_accents(self):
        from app.mcp.kit import words
        self.assertEqual(words("wasn’t it"), 2)
        self.assertEqual(words("wasn't it"), 2)
        self.assertEqual(words("café au lait, 30 days"), 5)

    def test_explicit_seconds_warning_matches_the_auto_rule(self):
        self._patch('CLIPS[6]["seconds"] = 4')           # B03: 15 words -> cut 5.6 s, auto picks 6
        v = self.k.validate()
        self.assertTrue(any("B03" in w and "seconds=4" in w for w in v["warnings"]), v["warnings"])

    def test_duplicate_ids_and_cycles_are_errors(self):
        self._patch('clip(**dict(CLIPS[0], start="Another take of the office."))')
        self.assertEqual(self.k.clip_ids.count("K01"), 1)
        v = self.k.validate()
        self.assertTrue(any("duplicate clip ids" in e for e in v["errors"]), v["errors"])
        self._patch('CONT["F_B06"] = "B06"\nCLIPS[6]["refs"] = ["MAYA", "LEO", "JAR", "F_B06"]')   # B03 -> B06 -> B03
        v = self.k.validate()
        self.assertTrue(any("cycle" in e for e in v["errors"]), v["errors"])
        self._patch('SHEETS[1]["attach"] = ["C2"]')                                                 # C1 <-> C2
        v = self.k.validate()
        self.assertTrue(any("sheets attach each other" in e for e in v["errors"]), v["errors"])

    def test_sections_ids_are_checked(self):
        self._patch('SECTIONS.append(("Typo", "B0X", "B08", "x"))')
        v = self.k.validate()
        self.assertTrue(any("SECTIONS 'Typo'" in e for e in v["errors"]), v["errors"])

    def test_sheet_id_in_refs_waits_for_that_sheet(self):
        self._patch('CLIPS[0]["refs"] = ["C1"]')
        self.assertEqual(self.k.deps_ok("frame", "K01"), (False, "sheet C1 not approved"))


class CaptionEdgeCases2(unittest.TestCase):
    def _timed(self, toks, step=0.3):
        for i, t in enumerate(toks):
            t["s"], t["e"] = round(i * step, 2), round(i * step + 0.25, 2)
        return toks

    def test_us_and_no_end_sentences_but_dotted_abbreviations_do_not(self):
        toks = A.script_tokens("Join us. Trust us. The answer is no. Meet at 3 p.m. today. He said “now.” Then… silence.")
        ends = [t["w"] for t in toks if t["end"]]
        self.assertEqual(ends, ["us.", "us.", "no.", "today.", "“now.”", "Then…", "silence."])
        self.assertFalse(A.is_sentence_end("p.m."))
        self.assertFalse(A.is_sentence_end("U.S."))
        self.assertTrue(A.is_sentence_end("us."))
        caps = A.chunk_captions(self._timed(toks))
        for t in [c["text"] for c in caps]:
            self.assertFalse("us. " in t or "no. " in t, t)

    def test_symbol_tokens_stay_in_the_captions(self):
        toks = A.script_tokens("Ben & Jerry's ... and more - now!")
        self.assertEqual([t["w"] for t in toks], ["Ben &", "Jerry's ...", "and", "more -", "now!"])
        self.assertTrue(toks[1]["end"])          # the ellipsis is a pause the chunker respects

    def test_number_rule_never_swallows_a_compound_term(self):
        toks = self._timed(A.script_tokens("I took 3 Primal Storm capsules."))
        units = A._units(toks, ["Primal Storm"])
        self.assertEqual([u["text"] for u in units], ["I", "took", "3", "Primal Storm", "capsules."])

    def test_trailing_unheard_words_get_a_real_duration(self):
        toks = A.script_tokens("one two three four five six")
        words = [{"w": "one", "s": 0.0, "e": 0.3}, {"w": "two", "s": 0.3, "e": 0.6}]
        A.align_script(toks, words)
        self.assertEqual([t["s"] for t in toks[2:]], [0.6, 0.9, 1.2, 1.5])
        self.assertEqual(toks[-1]["e"], 1.8)
        self.assertEqual([t["hit"] for t in toks], [True, True, False, False, False, False])

    def test_cues_never_overlap_after_the_minimum_length_fix(self):
        toks = A.script_tokens("Gentlemen, listen up right now.")
        words = [{"w": "listen", "s": 0.0, "e": 0.3}, {"w": "up", "s": 0.3, "e": 0.5}, {"w": "right", "s": 0.5, "e": 0.7}, {"w": "now", "s": 0.7, "e": 0.9}]
        A.align_script(toks, words)
        caps = A.chunk_captions(toks)
        for a, b in zip(caps, caps[1:]):
            self.assertLessEqual(a["end"], b["start"], caps)
        self.assertTrue(all(c["end"] - c["start"] >= 0.2 for c in caps), caps)

    def test_one_shot_means_no_cut(self):
        cands = [(2.0, 0.6), (4.0, 0.5)]
        self.assertEqual(A.pick_cuts(cands, 6.0, want_shots=1), ([], None))
        self.assertEqual(len(A.pick_cuts(cands, 6.0, want_shots=2)[0]), 1)

class ThirdPass(unittest.TestCase):
    """The verifier panel's corrections: plan.next scoped to a stage, more apostrophes in word counts."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fp_kitr3_"))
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

    def _approve(self, stage, cid, mid):
        a = self.KM.ledger.add_attempt("p1", self.k.tag(stage, cid), {"prompt": "x", "settings": {"mode": "image"}, "mode": "image"})
        a["status"], a["outputs"] = "complete", [{"mediaId": mid, "state": "complete"}]
        self.KM.ledger.save_project("p1")
        self.k.set_mark(stage, cid, "approve")

    def test_plan_next_scoped_to_a_stage(self):
        for i, sid in enumerate(self.k.sheet_ids):
            self._approve("sheet", sid, f"aaaa000{i}-0000-0000-0000-00000000000{i}")
        nxt = self.k.plan("sheet")["next"]
        self.assertIn("every sheet is approved", nxt)
        self.assertNotIn("collect')", nxt.split("or")[0])
        self.k.file.write_text(self.k.file.read_text(encoding="utf-8") + "\nfor c in CLIPS:\n    c.pop('end', None)\n", encoding="utf-8")
        self.k.load()
        self.assertIn("no end items", self.k.plan("end")["next"])
        self.assertNotIn("every stage is approved", self.k.plan("end")["next"])

    def test_words_with_every_apostrophe(self):
        from app.mcp.kit import words
        self.assertEqual(words("don‘t ʼtis rock ’n’ roll"), 5)   # don‘t, ʼtis, rock, n, roll

class PostFixPanel(unittest.TestCase):
    """What the post-fix verifier panel still found (2026-10-10, evening): kit.py blocks of a non-list shape, the 'clear'
    alias, comments surviving an approve, the ledger after a redo, a function word followed by a riding symbol."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fp_kitr4_"))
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

    def _attempt(self, tag, mids):
        a = self.KM.ledger.add_attempt("p1", tag, {"prompt": "x", "settings": {"mode": "image"}, "mode": "image"})
        a["status"], a["outputs"] = "complete", [{"mediaId": m, "state": "complete"} for m in mids]
        self.KM.ledger.save_project("p1")
        return a

    def _append(self, extra: str):
        self.k.file.write_text(self.k.file.read_text(encoding="utf-8") + "\n" + extra + "\n", encoding="utf-8")

    def test_non_list_blocks_are_kit_errors(self):
        base = example_kit_path().read_text(encoding='utf-8')
        for line, word in (('CLIPS = 5', 'CLIPS'), ('SHEETS = 42', 'SHEETS'), ('CLIPS = clip', 'CLIPS'), ("CAST = 'x'", 'CAST')):
            self.k.file.write_text(base + chr(10) + line + chr(10), encoding='utf-8')
            with self.assertRaises(KitError, msg=line) as cm:
                self.k.load()
            self.assertIn(word, str(cm.exception))
        self.k.file.write_text(base, encoding='utf-8')
        self.k.load()

    def test_clear_is_accepted_and_a_comment_survives_an_approve(self):
        m1 = "aaaa1111-0000-0000-0000-000000000001"
        self._attempt("C1", [m1])
        self.k.set_mark("sheet", "C1", "", "lovely light")              # a comment on an unmarked, generated item
        self.assertEqual(self.k.stage_state("sheet", "C1")["state"], "generated")
        self.k.approve_unmarked("sheet")                                 # approves it and KEEPS the comment
        st = self.k.stage_state("sheet", "C1")
        self.assertEqual((st["state"], st["note"]), ("approved", "lovely light"))
        rec = self.k.set_mark("sheet", "C1", "approve")                  # a chat approve without note= keeps it too
        self.assertEqual(rec["note"], "lovely light")
        rec = self.k.set_mark("sheet", "C1", "approve", "")              # an explicit empty note clears it
        self.assertIsNone(rec["note"])
        self.k.set_mark("sheet", "C1", "clear")                          # the word the message offers
        self.assertIsNone(self.k.mark("sheet", "C1"))

    def test_redo_withdraws_every_approval_and_points_best_at_the_newest_take(self):
        m1, m2 = "aaaa1111-0000-0000-0000-000000000001", "bbbb2222-0000-0000-0000-000000000002"
        self._attempt("K01", [m1])
        self.k.set_mark("frame", "K01", "approve")
        self._attempt("K01", [m2])
        self.k.set_mark("frame", "K01", "approve", media_id="bbbb2222")   # the thumbnail pick
        shot = self.KM.ledger.shot("p1", "K01")
        self.assertEqual(shot["best"], m2)
        self.k.set_mark("frame", "K01", "redo", "older")
        shot = self.KM.ledger.shot("p1", "K01")
        self.assertEqual(shot["approved"], [])
        self.assertEqual(shot["best"], m2)                                # the newest take, never the oldest output
        self.assertEqual(self.KM.ledger.best_output("p1", "K01")["mediaId"], m2)


class CaptionEdgeCases3(unittest.TestCase):
    def test_function_word_with_a_riding_symbol_never_ends_a_caption(self):
        toks = A.script_tokens("Take the - big red one now please.")
        for i, t in enumerate(toks):
            t["s"], t["e"] = round(i * 0.3, 2), round(i * 0.3 + 0.25, 2)
        self.assertEqual(A._last_word("the -"), "the")
        caps = A.chunk_captions(toks, max_words=3)
        for c in caps[:-1]:
            self.assertNotEqual(A._last_word(c["text"]), "the", [c["text"] for c in caps])


if __name__ == "__main__":
    unittest.main()
