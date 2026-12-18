"""UGC kits (app/mcp/ugc.py, studio phase 2): the shipped DCT #1356 kit validates; frames, lines and plans come out right;
the take checks read word timings correctly; checks, thinking and delivery work on real (synthetic) video files."""
from __future__ import annotations

import asyncio
import csv
import json
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

from app.mcp import kit as K
from app.mcp import ugc as U
from app.mcp.ledger import Ledger


def T(*words, available=True):
    """A transcript: T(('Listen', 0.2, 0.5), ...)"""
    return {"available": available, "words": [{"w": w, "s": s, "e": e} for w, s, e in words], "engine": "test"}


def flags(res):
    return [f["code"] for f in res.get("flags", [])]


def has_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def make_take(path: Path, seconds: float, tone_until: float) -> Path:
    """A 9:16 test video whose audio is a tone until `tone_until`, then silence."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=360x640:r=30:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=f=440:d={tone_until}", "-af", f"apad=whole_dur={seconds}", "-t", str(seconds),
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)
    return path


def duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True).stdout.strip()
    return float(out or 0)


class WordsAndPace(unittest.TestCase):
    def test_tokens_drop_apostrophes(self):
        self.assertEqual(U.tokens("Thats it. That's it!"), ["thats", "it", "thats", "it"])

    def test_digits_read_like_the_script(self):
        self.assertEqual(U.heard_tokens("41"), ["forty", "one"])
        self.assertEqual(U.heard_tokens("100%"), ["one", "hundred", "percent"])
        self.assertEqual(U.heard_tokens("3"), ["three"])
        self.assertEqual(U.tokens(U.spoken_digits("at 3 a.m. in 1990")), ["at", "three", "am", "in", "nineteen", "ninety"])
        self.assertEqual(U.heard_tokens("$2,000"), ["two", "thousand", "dollars"])
        self.assertEqual(U.heard_tokens("3.5"), ["three", "point", "five"])

    def test_pace_band(self):
        self.assertTrue(3.3 <= U.pace("Listen to me now. I'm a holistic doctor. I have been in practice for eleven years.", 8) <= 4.4)
        self.assertGreater(U.pace("Listen. " + "word " * 60, 6), 4.4)
        self.assertLess(U.pace("Listen. Yes.", 10), 3.3)


class AnalyzeTake(unittest.TestCase):
    LEAD = "Listen to me now."
    LINE = "I'm a holistic doctor."
    SAID = LEAD + " " + LINE

    def clean(self, gap_end=1.70):
        return T(("Listen", 0.20, 0.55), ("to", 0.55, 0.70), ("me", 0.70, 0.85), ("now.", 0.85, gap_end),
                 ("I'm", 2.00, 2.20), ("a", 2.20, 2.30), ("holistic", 2.30, 2.90), ("doctor.", 2.90, 3.50))

    def test_clean_take(self):
        r = U.analyze_take(self.SAID, self.LEAD, self.clean(), 4.2)
        self.assertEqual(flags(r), [])
        self.assertEqual(r["wer"], 0.0)
        self.assertAlmostEqual(r["trim_in"], 1.90)        # 0.10 s before 'I'm', in the pause
        self.assertEqual(r["engine"], "test")

    def test_cut_never_before_the_lead_in_ends_nor_inside_the_word(self):
        r = U.analyze_take(self.SAID, self.LEAD, self.clean(gap_end=1.98), 4.2)
        self.assertAlmostEqual(r["trim_in"], 1.98)        # words touch: 20 ms before the word, never inside it

    def test_lead_in_not_said(self):
        tr = T(("I'm", 0.30, 0.50), ("a", 0.50, 0.60), ("holistic", 0.60, 1.20), ("doctor.", 1.20, 1.80))
        r = U.analyze_take(self.SAID, self.LEAD, tr, 3.0)
        self.assertIn("LEAD_MISSING", flags(r))
        self.assertAlmostEqual(r["trim_in"], 0.20)

    def test_lead_in_unclear(self):
        tr = T(("Lizzie", 0.20, 0.60), ("knew", 0.60, 1.0), ("I'm", 1.30, 1.50), ("a", 1.50, 1.60), ("holistic", 1.60, 2.20), ("doctor.", 2.20, 2.80))
        r = U.analyze_take(self.SAID, self.LEAD, tr, 3.5)
        self.assertIn("LEAD_UNCLEAR", flags(r))
        self.assertAlmostEqual(r["trim_in"], 1.20)

    def test_ends_early_and_cut_off(self):
        tr = T(("Listen", 0.20, 0.55), ("to", 0.55, 0.70), ("me", 0.70, 0.85), ("now.", 0.85, 1.70), ("I'm", 2.00, 2.20), ("a", 2.20, 2.30),
               ("holistic", 2.30, 2.95))
        r = U.analyze_take(self.SAID, self.LEAD, tr, 3.0)
        self.assertIn("ENDS_EARLY", flags(r))
        self.assertIn("CUT_OFF", flags(r))
        self.assertNotIn("WORDS", flags(r))               # the missing end is reported once

    def test_loud_last_frames_mean_cut_off(self):
        r = U.analyze_take(self.SAID, self.LEAD, self.clean(), 3.9, end_level={"end_db": -18.0, "mean_db": -20.0})
        self.assertIn("CUT_OFF", flags(r))
        r2 = U.analyze_take(self.SAID, self.LEAD, self.clean(), 3.9, end_level={"end_db": -60.0, "mean_db": -20.0})
        self.assertNotIn("CUT_OFF", flags(r2))

    def test_tail_silence_and_late_start(self):
        tr = T(("Listen", 1.40, 1.70), ("to", 1.70, 1.80), ("me", 1.80, 1.90), ("now.", 1.90, 2.30), ("I'm", 2.60, 2.80), ("a", 2.80, 2.90),
               ("holistic", 2.90, 3.40), ("doctor.", 3.40, 3.90))
        r = U.analyze_take(self.SAID, self.LEAD, tr, 8.0)
        self.assertIn("TAIL_SILENCE", flags(r))
        self.assertIn("LATE_START", flags(r))

    def test_small_and_big_word_differences(self):
        line = "Medical schools spend four hours on parasitology because the companies fund the schools."
        words = [w for w in ("Listen. " + line).split()]
        tr = T(*[(w, 0.3 * i, 0.3 * i + 0.25) for i, w in enumerate(words)])
        self.assertEqual(flags(U.analyze_take("Listen. " + line, "Listen.", tr, 5.0)), [])
        small = [w for w in words if w != "four"]
        r = U.analyze_take("Listen. " + line, "Listen.", T(*[(w, 0.3 * i, 0.3 * i + 0.25) for i, w in enumerate(small)]), 5.0)
        self.assertEqual(flags(r), ["WORDS_MINOR"])
        big = [w for w in words if w not in ("four", "hours", "on", "because")]
        r = U.analyze_take("Listen. " + line, "Listen.", T(*[(w, 0.3 * i, 0.3 * i + 0.25) for i, w in enumerate(big)]), 4.2)
        self.assertIn("WORDS", flags(r))

    def test_another_text_altogether_places_no_cut(self):
        tr = T(("Like", 0.2, 0.4), ("somebody", 0.4, 0.9), ("had", 0.9, 1.1), ("coated", 1.1, 1.5), ("everything", 1.5, 2.0), ("in", 2.0, 2.1), ("wax.", 2.1, 2.6))
        r = U.analyze_take(self.SAID, self.LEAD, tr, 4.0)
        self.assertEqual(flags(r)[0], "OFF_SCRIPT")
        self.assertIn("something else", r["flags"][0]["text"])
        self.assertNotIn("trim_in", r)

    def test_numbers_heard_as_digits_match(self):
        said = "Listen. I have been in practice for forty one years."
        tr = T(("Listen.", 0.2, 0.6), ("I", 0.9, 1.0), ("have", 1.0, 1.2), ("been", 1.2, 1.4), ("in", 1.4, 1.5), ("practice", 1.5, 2.0), ("for", 2.0, 2.2),
               ("41", 2.2, 2.7), ("years.", 2.7, 3.2))
        self.assertEqual(flags(U.analyze_take(said, "Listen.", tr, 4.0)), [])

    def test_product_name_misheard(self):
        said = "Listen. I ordered Tavio that day."
        tr = T(("Listen.", 0.2, 0.6), ("I", 0.9, 1.0), ("ordered", 1.0, 1.4), ("Tabio", 1.4, 1.9), ("that", 1.9, 2.1), ("day.", 2.1, 2.5))
        r = U.analyze_take(said, "Listen.", tr, 3.5)
        self.assertIn("PRODUCT_NEAR", flags(r))
        self.assertIn("tabio", r["flags"][-1]["text"])

    def test_overlap_end_for_the_review_cut(self):
        said = "Listen. Different specialists who never talked. None looking for the cause."
        tr = T(("Listen.", 0.2, 0.6), ("Different", 1.0, 1.4), ("specialists", 1.4, 2.0), ("who", 2.0, 2.2), ("never", 2.2, 2.5), ("talked.", 2.5, 3.0),
               ("None", 3.4, 3.7), ("looking", 3.7, 4.0), ("for", 4.0, 4.1), ("the", 4.1, 4.2), ("cause.", 4.2, 4.8))
        r = U.analyze_take(said, "Listen.", tr, 5.5, overlap="Different specialists who never talked.")
        self.assertAlmostEqual(r["trim_in"], 0.90)
        self.assertAlmostEqual(r["after_overlap"], 3.30)

    def test_no_engine_is_info_and_retried(self):
        r = U.analyze_take(self.SAID, self.LEAD, {"available": False, "words": [], "error": "faster-whisper is not installed"}, 4.0)
        self.assertEqual((r["flags"][0]["level"], r["flags"][0]["code"]), ("info", "NOT_CHECKED"))
        self.assertTrue(r.get("retry"))

    def test_silent_take_is_bad_and_final(self):
        r = U.analyze_take(self.SAID, self.LEAD, {"available": True, "words": [], "error": "the take has no audio track"}, 4.0)
        self.assertEqual((r["flags"][0]["level"], r["flags"][0]["code"]), ("bad", "NO_SPEECH"))
        self.assertFalse(r.get("retry"))


class AnalyzeTakeReview(unittest.TestCase):
    """The cases the independent review found (2026-10-22)."""

    def test_misheard_first_word_is_kept_in_the_cut(self):
        said = "Listen to me now. And I'm going to explain something."
        tr = T(("Listen", 0.2, 0.5), ("to", 0.5, 0.6), ("me", 0.6, 0.7), ("now.", 0.7, 1.6), ("An", 1.85, 2.0), ("I'm", 2.05, 2.2),
               ("going", 2.2, 2.4), ("to", 2.4, 2.5), ("explain", 2.5, 3.0), ("something.", 3.0, 3.6))
        r = U.analyze_take(said, "Listen to me now.", tr, 4.5)
        self.assertAlmostEqual(r["trim_in"], 1.75)          # before 'An', not before "I'm"
        self.assertEqual(flags(r), ["WORDS_MINOR"])

    def test_two_word_and_contracted_forms_match(self):
        said = "Listen. I have been in practice. I'm sure it's not luck."
        tr = T(("Listen.", 0.2, 0.6), ("I've", 0.9, 1.1), ("been", 1.1, 1.3), ("in", 1.3, 1.4), ("practice.", 1.4, 2.0), ("I", 2.3, 2.4),
               ("am", 2.4, 2.5), ("sure", 2.5, 2.8), ("it", 2.8, 2.9), ("is", 2.9, 3.0), ("not", 3.0, 3.2), ("luck.", 3.2, 3.6))
        self.assertEqual(flags(U.analyze_take(said, "Listen.", tr, 4.5)), [])

    def test_a_skipped_lead_in_is_not_a_word_fault(self):
        said = "Listen to me now. That's not a healthcare failure."
        tr = T(("That's", 0.3, 0.6), ("not", 0.6, 0.8), ("a", 0.8, 0.9), ("healthcare", 0.9, 1.5), ("failure.", 1.5, 2.1))
        self.assertEqual(flags(U.analyze_take(said, "Listen to me now.", tr, 3.0)), ["LEAD_MISSING"])

    def test_a_misheard_last_word_is_not_an_early_end(self):
        said = "Listen. A sleep aid. Then Fenbendazole."
        tr = T(("Listen.", 0.2, 0.6), ("A", 0.9, 1.0), ("sleep", 1.0, 1.3), ("aid.", 1.3, 1.6), ("Then", 1.9, 2.1), ("fenbendazol.", 2.1, 2.9))
        r = U.analyze_take(said, "Listen.", tr, 3.8)
        self.assertNotIn("ENDS_EARLY", flags(r))
        self.assertNotIn("PRODUCT_NAME", flags(r))           # a SAY word is not the product
        self.assertEqual(flags(r), ["WORDS_MINOR"])

    def test_product_name_heard_near_is_a_warning_missing_is_bad(self):
        said = "Listen. There's a company that makes a proper one. Tavio."
        base = [("Listen.", 0.2, 0.6), ("There's", 0.9, 1.1), ("a", 1.1, 1.2), ("company", 1.2, 1.6), ("that", 1.6, 1.7), ("makes", 1.7, 2.0),
                ("a", 2.0, 2.1), ("proper", 2.1, 2.5), ("one.", 2.5, 2.9)]
        near = U.analyze_take(said, "Listen.", T(*base, ("Tabio.", 3.2, 3.7)), 4.5)
        self.assertEqual([(f["code"], f["level"]) for f in near["flags"]], [("PRODUCT_NEAR", "warn")])
        gone = U.analyze_take(said, "Listen.", T(*base), 3.6)
        self.assertIn(("PRODUCT_NAME", "bad"), [(f["code"], f["level"]) for f in gone["flags"]])
        self.assertIn("ENDS_EARLY", flags(gone))

    def test_a_take_that_stops_early_is_not_something_else(self):
        said = "Listen. Every dollar on your IBS medication. Your sleep aid. Your antidepressant. All of it depends on one thing."
        tr = T(("Listen.", 0.2, 0.6), ("Every", 0.9, 1.2), ("dollar", 1.2, 1.5), ("on", 1.5, 1.6), ("your", 1.6, 1.8), ("IBS", 1.8, 2.3),
               ("medication.", 2.3, 2.99))
        r = U.analyze_take(said, "Listen.", tr, 3.0)
        self.assertIn("ENDS_EARLY", flags(r))
        self.assertNotIn("something else", " ".join(f["text"] for f in r["flags"]))
        self.assertIn("trim_in", r)

    def test_only_the_lead_in_said(self):
        tr = T(("Listen", 0.2, 0.5), ("to", 0.5, 0.6), ("me", 0.6, 0.7), ("now.", 0.7, 1.3))
        r = U.analyze_take("Listen to me now. I'm a holistic doctor.", "Listen to me now.", tr, 4.0)
        self.assertEqual(r["flags"][0]["code"], "ENDS_EARLY")
        self.assertIn("only the lead-in", r["flags"][0]["text"])

    def test_lead_in_run_into_the_first_word(self):
        tr = T(("Listening", 0.2, 0.9), ("a", 1.0, 1.1), ("sleep", 1.1, 1.4), ("aid.", 1.4, 1.8))
        r = U.analyze_take("Listen. Then a sleep aid.", "Listen.", tr, 2.8)
        self.assertEqual(r["trim_in"], 0.1)                  # both kept: never a cut into a word
        self.assertIn("LEAD_UNCLEAR", flags(r))
        self.assertIn("by eye", next(f["text"] for f in r["flags"] if f["code"] == "LEAD_UNCLEAR"))

    def test_folding_is_the_same_both_ways(self):
        self.assertEqual(U.norm_tokens("we are not"), U.norm_tokens("we're not"))
        self.assertEqual(U.norm_tokens("they are not"), U.norm_tokens("they're not"))
        self.assertEqual(U.norm_tokens("I have"), U.norm_tokens("I've"))

    def test_three_am_written_together(self):
        self.assertEqual(U.heard_tokens("3am"), ["three", "am"])
        self.assertEqual(U.heard_tokens("3AM"), ["three", "am"])
        self.assertEqual(U.heard_tokens("1st"), ["one"])


class SeedKit(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fp_ugc_"))
        self._ledger = K.ledger
        K.ledger = Ledger(self.tmp / "mcp")
        self.path = self.tmp / "dct1356"
        K.copy_seed(K.seed_dir("dct1356"), self.path)
        self.k = K.Kit("dct1356", self.path).load()
        self.k.state["project"] = "p1"
        self.k.save()

    def tearDown(self):
        K.ledger = self._ledger
        U._RUNNING.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def attempt(self, tag, mids, mode="video", start=None):
        a = K.ledger.add_attempt("p1", tag, {"prompt": "x", "settings": {"mode": mode}, "mode": mode, "refs": {"start": start} if start else None})
        a["status"] = "complete"
        a["outputs"] = [{"mediaId": m, "state": "complete"} for m in mids]
        K.ledger.save_project("p1")
        return a

    def approve_frame(self, fid, n=1):
        mid = f"{n:08x}-0000-4000-8000-{fid.encode().hex()[:12].ljust(12, '0')}"
        self.attempt(f"AV-{fid}", [mid], mode="image")
        self.k.set_mark("avatar", fid, "approve", media_id=mid)
        return mid

    def name(self, key, name, mid, sha=None, source=None):
        """An upload under the standard name, as ensure_named records it."""
        self.k.state.setdefault("flow_names", {})[key] = {"name": name, "mediaId": mid, "sha": sha, "source": source}
        K.ledger.remember_asset("p1", mid, sha256=sha, title=name, path="x", kind="upload")

    def test_seeds_are_listed(self):
        self.assertIn("dct1356", K.list_seeds())
        self.assertIn("ugc", K.list_seeds())
        self.assertIsNone(K.seed_dir("../etc"))

    def test_class_and_validation(self):
        self.assertIsInstance(self.k, U.UgcKit)
        v = self.k.validate()
        self.assertTrue(v["ok"], v["errors"])
        self.assertEqual((v["lines"], v["frames"], v["seconds_of_takes"], v["models"]), (70, 6, 580, ["Omni 1.2 Flash"]))     # the seed says Omni 1.1 Flash: it runs as 1.2
        self.assertEqual(self.k.pace_band, (3.0, 4.4))
        self.assertEqual([w for w in v["warnings"] if "blood" not in w], [])     # the move line is slow on purpose: no warning
        self.assertIn("arm's-length handheld selfie", self.k.direction)

    def test_frames_come_first_faces_first(self):
        p = self.k.plan()
        self.assertEqual(p["ready"]["avatar"], ["Face"])
        self.assertEqual(p["blocked"]["avatar"]["A1"], "frame Face not approved")
        self.assertEqual(p["blocked"]["line"]["H1-L01"], "frame A1 not approved")
        self.assertIn("stage='avatar'", p["next"])

    def test_line_item_and_the_somber_master(self):
        a1 = self.approve_frame("A1")
        it = self.k.item("line", "P3-L02")
        self.assertEqual((it["mode"], it["model"], it["seconds"], it["quantity"], it["aspect_ratio"], it["start"]), ("video", "Omni 1.2 Flash", 8, 1, "9:16", a1))
        self.assertNotIn("end", it)
        p = it["prompt"]
        self.assertTrue(p.startswith("TEETH OF WOMAN SHOULD NEVER GLITCH."))
        for bit in ("low, tired", "pauses between phrases", "never smiles, not even after her last word", "never wide-eyed or shocked", 'She says: "And. Then, two years ago'):
            self.assertIn(bit, p)
        self.assertNotIn("confident", p)
        self.assertNotIn("TAH-vee-oh", p)
        self.assertIn("TAH-vee-oh", self.k.line_prompt("P6-L04"))
        self.assertIn("walks slowly", self.k.line_prompt("P4-L01"))                    # frame A2: she walks
        self.assertIn("holding the bottle", self.k.line_prompt("P9-L01"))              # the '*' master (B frames)

    def test_extra_sentence_goes_where_say_sits(self):
        self.k.lines["H1-L01"]["extra"] = "She speaks a little slower."
        p = self.k.line_prompt("H1-L01")
        self.assertIn("perfectly. She speaks a little slower.\n\nShe says:", p)

    def test_a_position_change_has_a_start_and_an_end_frame(self):
        a1 = self.approve_frame("A1")
        self.assertEqual(self.k.deps_ok("line", "P6-L03"), (False, "frame A3 not approved"))
        a3 = self.approve_frame("A3", 2)
        it = self.k.item("line", "P6-L03")
        self.assertEqual((it["start"], it["end"], it["seconds"]), (a1, a3, 8))
        self.assertIn("perfectly. She walks to the white chair behind her and sits down in it while she talks", it["prompt"])
        self.assertEqual(self.k.rendered("line", "P6-L03")[1], ["@A1", "@A3"])
        self.assertEqual(self.k.item("line", "P6-L04")["start"], a3)                  # the lines after it start from A3
        row = next(r for r in self.k.status()["rows"] if r["id"] == "P6-L03")
        self.assertEqual(row["frame"], "A1 -> A3")

    def test_frame_prompts_reference_pictures_by_their_names_in_flow(self):
        shown, refs = self.k.avatar_prompt("B1")
        self.assertIn("The woman in @[DCT1356_A3] is holding the bottle in @[Tavio_Bottle] in her left hand", shown)
        self.assertEqual(refs, ["@A3", "@Tavio_Bottle", "@Tavio_InHand"])
        self.assertNotIn("Image 1", shown)
        a3 = self.approve_frame("A3")
        with self.assertRaises(K.KitError):                                           # not in the Flow project under its name yet
            self.k.item("avatar", "B1")
        bottle = self.k._file_sha(self.path / "refs" / "bottle.jpg")
        inhand = self.k._file_sha(self.path / "refs" / "inhand.webp")
        self.name("A3", "DCT1356_A3.png", "a3a3a3a3-0000-4000-8000-0000000000a3", source=a3)
        self.name("Tavio_Bottle", "Tavio_Bottle.jpg", "b0b0b0b0-0000-4000-8000-0000000000b0", sha=bottle)
        self.name("Tavio_InHand", "Tavio_InHand.webp", "c0c0c0c0-0000-4000-8000-0000000000c0", sha=inhand)
        it = self.k.item("avatar", "B1")
        self.assertIn("The woman in @[DCT1356_A3.png](a3a3a3a3-0000-4000-8000-0000000000a3) is holding the bottle in "
                      "@[Tavio_Bottle.jpg](b0b0b0b0-0000-4000-8000-0000000000b0)", it["prompt"])
        self.assertNotIn("ingredients", it)                                          # Flow's @ menu attaches them
        self.assertEqual((it["mode"], it["model"], it["quantity"]), ("image", "Nano Banana 3", 4))    # the seed's model since 2026-12-10
        self.assertEqual(self.k.item("line", "P6-L04")["start"], "a3a3a3a3-0000-4000-8000-0000000000a3")   # lines use the named upload too
        self.assertEqual(self.k.named_keys("avatar", "B1"), ["A3", "Tavio_Bottle", "Tavio_InHand"])
        self.assertEqual(self.k.named_keys("line", "P6-L03"), ["A1", "A3"])

    def fake_flow(self, frames=None):
        """A fake Flow project for the naming code: uploads get new ids, `self.live` is what the project holds now
        (None = Flow's listing does not answer). frames: {approved media id: local file}."""
        from app.mcp import backend, refs as R
        self.sent, self.live = [], {}
        frames = frames or {}

        async def fake_upload(project_id, path, *, name=None, **kw):
            self.sent.append(name)
            mid = str(uuid.uuid4())
            K.ledger.remember_asset(project_id, mid, sha256=R.sha256_file(path), title=name, path=str(path), kind="upload")
            if self.live is not None:
                self.live[mid] = name
            return {"ok": True, "mediaId": mid, "name": name}

        async def fake_snapshot(project_id):
            return None if self.live is None else dict(self.live)

        async def fake_local(project_id, media_id, allow_browser=False):
            return {"ok": True, "path": str(frames[media_id])} if media_id in frames else {"ok": False, "error": "absent"}
        saved = (R.upload_once, R.live_snapshot, backend.ensure_local_media, backend.registry_media_titles)
        R.upload_once, R.live_snapshot, backend.ensure_local_media, backend.registry_media_titles = fake_upload, fake_snapshot, fake_local, lambda pid: {}
        self.addCleanup(lambda: setattr(R, "upload_once", saved[0]) or setattr(R, "live_snapshot", saved[1])
                        or setattr(backend, "ensure_local_media", saved[2]) or setattr(backend, "registry_media_titles", saved[3]))

    def test_uploads_go_in_under_standard_names_once(self):
        face = self.approve_frame("Face")
        self.fake_flow({face: self.path / "refs" / "bottle.jpg"})
        r = asyncio.run(self.k.ensure_named(["@Tavio_Bottle", "Face", "Nope"]))
        self.assertEqual(r["named"], {"Tavio_Bottle": "Tavio_Bottle.jpg", "Face": "DCT1356_Face.jpg"})
        self.assertIn("neither a frame", r["errors"][0]["error"])
        self.assertEqual(self.sent, ["Tavio_Bottle.jpg", "DCT1356_Face.jpg"])
        asyncio.run(self.k.ensure_named(["Tavio_Bottle", "Face"]))
        self.assertEqual(len(self.sent), 2)                                           # still in the project: nothing uploaded again
        saved_state = json.loads((self.path / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(saved_state["flow_names"]["Face"]["source"], face)
        # a changed file goes up again under the next free name
        with open(self.path / "refs" / "bottle.jpg", "ab") as fh:
            fh.write(b"\0")
        r = asyncio.run(self.k.ensure_named(["Tavio_Bottle"]))
        self.assertEqual(r["named"], {"Tavio_Bottle": "Tavio_Bottle_v2.jpg"})
        # a picture the user uploaded by hand under a name keeps it: ours takes the next one
        self.live["99999999-0000-4000-8000-000000000000"] = "DCT1356_A1.png"
        self.assertEqual(self.k._free_flow_name("DCT1356_A1", ".png", "abc", self.live), "DCT1356_A1_v2.png")

    def test_going_back_to_an_earlier_take_reuses_its_upload(self):
        t1 = self.approve_frame("A1", 1)
        self.fake_flow({t1: self.path / "refs" / "bottle.jpg"})
        asyncio.run(self.k.ensure_named(["A1"]))
        first = self.k.named_current("A1")["mediaId"]
        self.attempt("H1-L01", ["d1d1d1d1-0000-4000-8000-000000000001"], start=first)
        t2 = self.approve_frame("A1", 2)
        self.fake_flow({t1: self.path / "refs" / "bottle.jpg", t2: self.path / "refs" / "strap.jpg"})
        asyncio.run(self.k.ensure_named(["A1"]))
        self.assertEqual(self.k.named_current("A1")["name"], "DCT1356_A1_v2.jpg")
        self.assertEqual(self.k.stage_state("line", "H1-L01")["state"], "stale")    # made from take 1, take 2 is the frame now
        self.k.set_mark("avatar", "A1", "approve", media_id=t1)                       # back to take 1, before any upload pass
        self.assertEqual(self.k.named_current("A1")["mediaId"], first)
        self.assertEqual(self.k.stage_state("line", "H1-L01")["state"], "generated")  # its takes are not old
        self.assertNotIn("H1-L01", (self.k.plan().get("ready") or {}).get("line", []))

    def test_an_upload_deleted_in_flow_is_noticed(self):
        t1 = self.approve_frame("A1")
        self.fake_flow({t1: self.path / "refs" / "bottle.jpg"})
        asyncio.run(self.k.ensure_named(["A1", "Tavio_Bottle"]))
        old = self.k.named_current("A1")["mediaId"]
        self.attempt("H1-L01", ["d1d1d1d1-0000-4000-8000-000000000001"], start=old)
        del self.live[old]                                                            # someone deleted DCT1356_A1.jpg in Flow
        r = asyncio.run(self.k.ensure_named(["A1", "Tavio_Bottle"]))
        self.assertEqual(self.sent, ["DCT1356_A1.jpg", "Tavio_Bottle.jpg", "DCT1356_A1.jpg"])   # only the deleted one again
        self.assertNotEqual(self.k.named_current("A1")["mediaId"], old)
        self.assertEqual(r["named"]["A1"], "DCT1356_A1.jpg")
        self.assertEqual(self.k.stage_state("line", "H1-L01")["state"], "generated")  # the same picture: its takes are not old
        asyncio.run(self.k.ensure_named(["A1"]))
        self.assertEqual(len(self.sent), 3)                                           # and a second pass uploads nothing
        # Flow's listing does not answer: the record is trusted, unless force=True asks for the upload again
        self.live = None
        asyncio.run(self.k.ensure_named(["A1"]))
        self.assertEqual(len(self.sent), 3)
        asyncio.run(self.k.ensure_named(["A1"], force=True))
        self.assertEqual(len(self.sent), 4)

    def test_naming_errors_never_stop_the_others_and_never_run_twice_at_once(self):
        from app.mcp import refs as R
        self.fake_flow()
        good = R.upload_once

        async def busy_for_strap(project_id, path, *, name=None, **kw):
            if name.startswith("Tavio_Strap"):
                raise RuntimeError("Lock engine is busy")
            await asyncio.sleep(0.05)
            return await good(project_id, path, name=name, **kw)
        R.upload_once = busy_for_strap

        async def two_at_once():
            return await asyncio.gather(self.k.ensure_named(["Tavio_Strap", "Tavio_Bottle"]), self.k.ensure_named(["Tavio_Bottle"]))
        a, b = asyncio.run(two_at_once())
        self.assertEqual(self.sent, ["Tavio_Bottle.jpg"])                             # one upload for the two calls
        self.assertEqual((a["named"], b["named"]), ({"Tavio_Bottle": "Tavio_Bottle.jpg"}, {"Tavio_Bottle": "Tavio_Bottle.jpg"}))
        self.assertIn("busy", a["errors"][0]["error"])
        self.assertTrue(a["errors"][0]["retry"])

    def test_a_named_upload_reuses_only_live_copies_and_adopts_only_its_own(self):
        # 2026-10-29: uploads are handed over (backend.upload_files) and found in Flow's listing as NEW pictures of their
        # name (app/mcp/refs.py); the user's own older picture of that name is never taken. Staged copies go to a temp
        # data folder and the registry is not written (before, this test wrote the real uploads folder and registry).
        import time
        from app.config import CFG
        from app.mcp import backend, refs as R
        from app.services.registry import registry
        saved = (R.ledger, backend.upload_files, backend.project_contents, CFG.dataDir, registry.mark_image_hash,
                 R.POLL_S, R.LIST_EVERY_S)

        def restore():
            (R.ledger, backend.upload_files, backend.project_contents, CFG.dataDir, registry.mark_image_hash,
             R.POLL_S, R.LIST_EVERY_S) = saved
            backend._upload_locks.clear()
        self.addCleanup(restore)
        R.ledger = K.ledger
        CFG.dataDir = str(self.tmp / "data")
        registry.mark_image_hash = lambda *a, **k: None
        R.POLL_S, R.LIST_EVERY_S = 0.01, 0.02
        backend._upload_locks.clear()
        media = {"aaaaaaaa-0000-4000-8000-000000000001": {"title": "Tavio_Bottle.jpg", "isUpload": True,     # the user's own picture
                                                          "createdSec": time.time() - 3600}}
        uploads = []

        async def contents(project_id):
            return {"ok": True, "media": [{"mediaId": m, **v} for m, v in media.items()]}

        async def upload_files(project_id, paths):
            uploads.append(paths[0].name)
            media[f"bbbbbbbb-0000-4000-8000-00000000000{len(uploads)}"] = {"title": "Tavio_Bottle.jpg", "isUpload": True,
                                                                          "createdSec": time.time()}
            return {"ok": True, "uploads": [{"filename": p.name} for p in paths], "netSeq": 10 ** 9}
        backend.project_contents, backend.upload_files = contents, upload_files
        bottle = self.path / "refs" / "bottle.jpg"
        r = asyncio.run(R.upload_once("p1", bottle, name="Tavio_Bottle.jpg", timeout_s=10))
        self.assertEqual((r["ok"], r["mediaId"]), (True, "bbbbbbbb-0000-4000-8000-000000000001"))     # never the user's
        r2 = asyncio.run(R.upload_once("p1", bottle, name="Tavio_Bottle.jpg"))
        self.assertEqual((r2["mediaId"], r2["deduped"], len(uploads)), (r["mediaId"], True, 1))                          # still there: reused
        del media[r["mediaId"]]                                                       # deleted in Flow
        r3 = asyncio.run(R.upload_once("p1", bottle, name="Tavio_Bottle.jpg", timeout_s=10))
        self.assertEqual((len(uploads), r3["mediaId"]), (2, "bbbbbbbb-0000-4000-8000-000000000002"))
        r4 = asyncio.run(R.upload_once("p1", bottle, name="Tavio_Bottle.jpg"))
        self.assertEqual((len(uploads), r4["mediaId"]), (2, r3["mediaId"]))           # the live copy, not the deleted one

    def test_takes_from_an_old_frame_are_made_again(self):
        a1 = self.approve_frame("A1")
        for fid in ("Face", "A2", "A3", "B1", "B2"):
            self.approve_frame(fid)
        self.attempt("H1-L01", ["d1d1d1d1-0000-4000-8000-000000000001"], start=a1)
        self.assertEqual(self.k.stage_state("line", "H1-L01")["state"], "generated")
        self.assertIn("wait for the user's review", self.k.plan()["next"])
        self.approve_frame("A1", 9)                                                   # the user picked another A1
        s = self.k.stage_state("line", "H1-L01")
        self.assertEqual((s["state"], s["old_frame"]), ("stale", True))
        p = self.k.plan()
        self.assertEqual(p["old_frame"], ["H1-L01"])
        self.assertIn("ids=['H1-L01', 'H1-L02', 'H2-L01']", p["next"])               # the first small batch again
        self.assertTrue(next(r for r in self.k.status()["rows"] if r["id"] == "H1-L01")["old_frame"])
        # an approval stands, but the page says what it was made from
        self.k.set_mark("line", "H1-L01", "approve")
        s = self.k.stage_state("line", "H1-L01")
        self.assertEqual((s["state"], s["old_frame"]), ("approved", True))

    def test_an_approved_take_from_an_old_frame_never_skips_the_first_batch(self):
        a1 = self.approve_frame("A1")
        for fid in ("Face", "A2", "A3", "B1", "B2"):
            self.approve_frame(fid)
        old = "/old/kit/refs/frameA.jpg"                                              # the first version of the kit's Frame A
        self.attempt("H1-L01", ["d1d1d1d1-0000-4000-8000-000000000001"], start=old)
        self.k.set_mark("line", "H1-L01", "approve")
        self.attempt("H1-L02", ["d2d2d2d2-0000-4000-8000-000000000002"], start=old)
        p = self.k.plan()
        self.assertEqual(p["old_frame"], ["H1-L01", "H1-L02"])
        self.assertIn("H1-L01", p["ask_user"])
        self.assertIn("ids=['H1-L02', 'H2-L01', 'H2-L02']", p["next"])               # the first batch, not the whole ad
        self.attempt("H1-L02", ["d3d3d3d3-0000-4000-8000-000000000003"], start=a1)
        self.assertIn("wait for the user's review", self.k.plan()["next"])           # the old approval does not open the rest

    def test_a_frame_without_an_approved_picture_does_not_make_its_takes_old(self):
        a1 = self.approve_frame("A1")
        self.attempt("H1-L01", ["d1d1d1d1-0000-4000-8000-000000000001"], start=a1)
        self.attempt("H1-L02", ["d2d2d2d2-0000-4000-8000-000000000002"], start="/old/kit/refs/frameA.jpg")
        self.k.set_mark("avatar", "A1", "redo", "her hand looks wrong")               # no approved picture for now
        self.assertFalse(self.k.stage_state("line", "H1-L01").get("old_frame"))      # made from a picture A1 had
        self.assertTrue(self.k.stage_state("line", "H1-L02").get("old_frame"))       # made from another frame altogether

    def test_a_line_that_now_moves_needs_a_take_with_its_end_frame(self):
        a1 = self.approve_frame("A1")
        self.approve_frame("A3")
        self.attempt("P6-L03", ["d1d1d1d1-0000-4000-8000-000000000001"], start=a1)   # made before the move was written
        self.assertEqual(self.k.stage_state("line", "P6-L03")["state"], "stale")

    def test_validation_of_names_and_prompts(self):
        self.k.format["file_prefix"] = "DCT 1356"
        self.k.master["A1"] = self.k.master["A1"].replace("{say}", "")
        v = self.k.validate()
        text = " | ".join(v["errors"])
        self.assertIn("file_prefix 'DCT 1356'", text)
        self.assertIn("P6-L03: its MASTER has no {say}, so the move sentence would be left out", text)
        self.assertFalse(any("H1-L01" in w and "{say}" in w for w in v["warnings"]))   # nothing to add there: no warning

    def test_page_state_and_thinking(self):
        self.k.set_thinking("line", "H1-L01", "Clean take; approve.")
        st = K.Kit("dct1356", self.path).load().page_state()
        self.assertEqual((len(st["sections"]), len(st["avatars"]), len(st["lines"]), len(st["references"])), (13, 6, 70, 4))
        self.assertEqual(st["category"], "ugc")
        self.assertEqual(st["pace_band"], [3.0, 4.4])
        self.assertTrue(st["direction"].startswith("His voice"))
        face = st["avatars"][0]
        self.assertEqual((face["id"], face["flow_name"], face["in_flow"]), ("Face", "DCT1356_Face", False))
        self.assertEqual(st["avatars"][5]["refs"], ["B1", "Tavio_Bottle"])
        self.assertEqual(st["references"][0], {"key": "Tavio_Bottle", "file": "refs/bottle.jpg", "flow_name": "Tavio_Bottle", "in_flow": False})
        move = next(x for x in st["lines"] if x["id"] == "P6-L03")
        self.assertEqual((move["frame"], move["end"]), ("A1", "A3"))
        self.assertIn("sits down", move["move"])
        self.assertEqual(st["lines"][0]["thinking"]["text"], "Clean take; approve.")
        self.assertIn("words", st)
        self.k.set_thinking("line", "H1-L01", "")
        self.assertIsNone(K.Kit("dct1356", self.path).load().page_state()["lines"][0]["thinking"])
        with self.assertRaises(K.KitError):
            self.k.set_thinking("line", "NOPE", "x")

    def test_status_reports_flags_and_unchecked_takes(self):
        m1, m2 = "c1c1c1c1-0000-4000-8000-000000000001", "c2c2c2c2-0000-4000-8000-000000000002"
        self.attempt("H1-L01", [m1])
        self.attempt("H1-L02", [m2])
        self.k._store_checks({m1: {"flags": [{"level": "bad", "code": "ENDS_EARLY", "text": "x"}]}})
        rows = {r["id"]: r for r in self.k.status()["rows"]}
        self.assertEqual(rows["H1-L01"]["flags"], ["ENDS_EARLY"])
        self.assertEqual(rows["H1-L02"]["flags"], ["NOT_CHECKED"])

    def test_event_after_a_long_wait_keeps_marks_made_meanwhile(self):
        m1 = "d1d1d1d1-0000-4000-8000-000000000001"
        self.attempt("H1-L01", [m1])
        other = K.Kit("dct1356", self.path).load()          # the page, while collect is running
        other.set_mark("line", "H1-L01", "approve", media_id=m1)
        self.k._event_fresh("collect: 0 line(s)")
        saved = json.loads((self.path / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["marks"]["line:H1-L01"]["mark"], "approve")
        self.assertEqual(saved["events"][-1]["text"], "collect: 0 line(s)")

    def test_redo_note_of_a_removed_line_goes_away(self):
        mid = "f1f1f1f1-0000-4000-8000-000000000001"
        self.attempt("H3-L01", [mid])
        self.k.set_mark("line", "H3-L01", "redo", "split it")
        self.assertEqual(self.k.redo_list()["line"][0]["id"], "H3-L01")
        del self.k.lines["H3-L01"]
        self.k.line_ids.remove("H3-L01")                     # the line was split in kit.py
        self.assertNotIn("line", self.k.redo_list())
        self.assertTrue(self.k.set_mark("line", "H3-L01", "clear")["removed"])
        self.assertNotIn("line:H3-L01", self.k.state["marks"])

    def frames_made(self):
        """Face and A1 approved, A2 and A3 made and waiting for the user: lines are next."""
        self.approve_frame("Face")
        a1 = self.approve_frame("A1")
        self.attempt("AV-A2", ["a2a2a2a2-0000-4000-8000-0000000000a2"], mode="image")
        self.attempt("AV-A3", ["a3a3a3a3-0000-4000-8000-0000000000a3"], mode="image")
        return a1

    def test_plan_asks_for_a_small_first_batch_then_the_users_review(self):
        self.assertIn("stage='avatar'", self.k.plan()["next"])                         # her face comes first
        a1 = self.frames_made()
        nxt = self.k.plan()["next"]
        self.assertIn("ids=['H1-L01', 'H1-L02', 'H2-L01']", nxt)
        self.assertIn("allow_paid=True", nxt)
        self.attempt("H1-L01", ["b2b2b2b2-0000-4000-8000-000000000002"], start=a1)
        self.assertIn("wait for the user's review", self.k.plan()["next"])
        self.k.set_mark("line", "H1-L01", "approve")
        nxt = self.k.plan()["next"]
        self.assertIn("stage='line', allow_paid=True)", nxt)
        self.assertNotIn("ids=", nxt)

    def test_notes_come_before_new_lines(self):
        a1 = self.frames_made()
        first = ["H1-L01", "H1-L02", "H2-L01"]
        for n, lid in enumerate(first):
            self.attempt(lid, [f"c{n}c{n}c{n}c{n}-0000-4000-8000-00000000000{n}"], start=a1)
        self.k.set_mark("line", "H1-L01", "approve")
        self.k.set_mark("line", "H1-L02", "redo", "she smiles at the end")
        self.k.set_mark("line", "H2-L01", "redo", "too energetic")
        nxt = self.k.plan()["next"]
        self.assertIn("act on the user's notes", nxt)
        self.assertIn("ids=['H1-L02', 'H2-L01']", nxt)
        self.assertNotIn("# 6", nxt)                           # not the rest of the ad

    def test_product_words_as_one_string(self):
        self.k.kd.PRODUCT_WORDS = "Tavio"
        self.assertEqual(self.k.product_words(), ("tavio",))

    def test_a_seed_takes_its_title(self):
        f = self.tmp / "blank" / "kit.py"
        K.copy_seed(K.seed_dir("ugc"), f.parent)
        K.retitle_kit_file(f, "DCT #1400 hooks")
        k = K.Kit("blank", f.parent).load()
        self.assertEqual((k.state["title"], k.format["file_prefix"]), ("DCT #1400 hooks", "DCT1400"))
        v = k.validate()
        self.assertTrue(v["ok"] and not v["warnings"], v)                            # the blank kit validates as shipped

    def test_a_newer_seed_replaces_the_kit_files_and_keeps_the_old_ones(self):
        (self.path / "kit.py").write_text("# the old kit\n", encoding="utf-8")
        (self.path / "refs" / "mine.jpg").write_bytes(b"x")
        self.assertEqual(K.copy_seed(K.seed_dir("dct1356"), self.path), [])          # a plain copy never overwrites
        self.assertEqual((self.path / "kit.py").read_text(encoding="utf-8"), "# the old kit\n")
        replaced = K.copy_seed(K.seed_dir("dct1356"), self.path, replace=True)
        self.assertEqual(replaced, ["kit.py"])
        self.assertIn("DIRECTION", (self.path / "kit.py").read_text(encoding="utf-8"))
        kept = list((self.path / "_replaced").rglob("kit.py"))
        self.assertEqual([p.read_text(encoding="utf-8") for p in kept], ["# the old kit\n"])
        self.assertTrue((self.path / "refs" / "mine.jpg").exists())                  # files of yours stay

    def test_a_length_that_is_not_a_number_never_breaks_the_page(self):
        self.k.lines["H1-L01"]["seconds"] = "eight"
        st = self.k.page_state()
        self.assertIsNone(st["lines"][0]["pace"])
        self.assertIsNone({r["id"]: r for r in self.k.status()["rows"]}["H1-L01"]["s"])
        self.assertTrue(any("seconds must be a number" in e for e in self.k.validate()["errors"]))
        self.approve_frame("A1")
        with self.assertRaises(K.KitError):
            self.k.item("line", "H1-L01")

    def test_validation_catches_mistakes(self):
        (self.path / "kit.py").write_text(BROKEN_KIT, encoding="utf-8")
        v = K.Kit("dct1356", self.path).load().validate()
        text = " | ".join(v["errors"])
        self.assertFalse(v["ok"])
        for bit in ("16 s is not a length", "frame C is not in AVATAR", "@ghost", "MASTER B", "overlap must be the first words",
                    "section 'H9' is not in SECTIONS", "do not rebuild the script", "REFS @A: a frame has the same id",
                    "flow_name 'bad name.png'", "the end frame is its own start frame"):
            self.assertIn(bit, text)
        warns = " | ".join(v["warnings"])
        for bit in ("lead-in 'Hey.'", "'Image n'", "moves from frame A to B but has no move=", "move= without end="):
            self.assertIn(bit, warns)


BROKEN_KIT = """from app.mcp.ugc import line
CATEGORY = "ugc"
TITLE = "Broken"
FORMAT = {"line_model": "Omni 1.1 Flash"}
SECTIONS = [("H1", "Hook 1")]
SCRIPT = {"H1": "One two three. Four five six."}
REFS = {"@A": "refs/bottle.jpg"}
AVATAR = [dict(id="A", file="refs/bottle.jpg"), dict(id="B", prompt="The woman in Image 1 holds @ghost.", flow_name="bad name.png")]
MASTER = {"A": "She says: {line}", "B": "no placeholder"}
LINES = [
    line(id="H1-L01", section="H1", lead="Listen.", text="One two three.", seconds=16),
    line(id="H1-L02", section="H1", lead="Listen.", text="Four five seven.", seconds=8, frame="C"),
    line(id="H1-L03", section="H9", lead="Hey.", text="Six.", seconds=4, overlap="Five six.", end="A"),
    line(id="H1-L04", section="H1", text="Six.", seconds=4, end="B"),
    line(id="H1-L05", section="H1", text="Six.", seconds=4, move="She sits down."),
]
"""

MINI_FRAME_KIT = """from app.mcp.ugc import line
CATEGORY = "ugc"
AVATAR = [dict(id="A", file="refs/frameA.jpg"), dict(id="B", prompt="The woman in @A.")]
MASTER = {"*": "She says: {line}"}
LINES = [line(id="L1", text="One.", seconds=4)]
"""


@unittest.skipUnless(has_ffmpeg(), "ffmpeg is needed")
class ChecksAndDelivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.media_dir = Path(tempfile.mkdtemp(prefix="fp_ugc_media_"))
        cls.files = {"m1": make_take(cls.media_dir / "a.mp4", 4.0, 3.0), "m2": make_take(cls.media_dir / "b.mp4", 4.0, 3.9),
                     "m3": make_take(cls.media_dir / "c.mp4", 5.0, 4.0)}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.media_dir, ignore_errors=True)

    def setUp(self):
        from app.mcp import backend, words as WD
        self.tmp = Path(tempfile.mkdtemp(prefix="fp_ugc_d_"))
        self._ledger = K.ledger
        K.ledger = Ledger(self.tmp / "mcp")
        self.path = self.tmp / "mini"
        (self.path / "refs").mkdir(parents=True)
        shutil.copy2(K.seed_dir("dct1356") / "refs" / "bottle.jpg", self.path / "refs" / "frameA.jpg")
        (self.path / "kit.py").write_text('''from app.mcp.ugc import line
CATEGORY = "ugc"
TITLE = "Mini"
FORMAT = {"file_prefix": "MINI"}
SECTIONS = [("H1", "Hook 1"), ("H2", "Hook 2"), ("P1", "Body")]
AVATAR = [dict(id="A", file="refs/frameA.jpg")]
MASTER = {"A": "She says: \\"{line}\\""}
LINES = [
    line(id="H1-L01", section="H1", lead="Listen.", text="One two three.", seconds=4),
    line(id="H2-L01", section="H2", lead="Listen.", text="Not in the review cut.", seconds=4),
    line(id="P1-L01", section="P1", lead="Listen.", overlap="Four five.", text="Four five. Six seven.", seconds=4),
]
''', encoding="utf-8")
        self.k = K.Kit("mini", self.path).load()
        self.k.state["project"] = "p1"
        self.k.save()
        self.mids = {}
        for lid, key, n in (("H1-L01", "m1", 1), ("H2-L01", "m2", 2), ("P1-L01", "m3", 3)):
            mid = f"e{n}e{n}e{n}e{n}-0000-4000-8000-00000000000{n}"
            a = K.ledger.add_attempt("p1", lid, {"prompt": "x", "settings": {"mode": "video"}, "mode": "video"})
            a["status"], a["outputs"] = "complete", [{"mediaId": mid, "state": "complete"}]
            self.mids[lid] = (mid, self.files[key])
        K.ledger.save_project("p1")
        by_mid = {mid: str(p) for mid, p in self.mids.values()}

        async def fake_local(project_id, media_id, allow_browser=False):
            return {"ok": True, "path": by_mid[media_id]} if media_id in by_mid else {"ok": False, "error": "absent"}
        transcripts = {
            str(self.files["m1"]): T(("Listen.", 0.2, 0.6), ("One", 1.0, 1.3), ("two", 1.3, 1.9), ("three.", 1.9, 2.9)),
            str(self.files["m2"]): T(("Listen.", 0.2, 0.6), ("Not", 1.0, 1.2), ("in", 1.2, 1.3), ("the", 1.3, 1.4), ("review", 1.4, 1.8), ("cut.", 1.8, 3.95)),
            str(self.files["m3"]): T(("Listen.", 0.2, 0.6), ("Four", 1.0, 1.3), ("five.", 1.3, 1.7), ("Six", 2.2, 2.5), ("seven.", 2.5, 3.0)),
        }
        self.calls = []

        async def fake_words(paths):
            self.calls.append([str(p) for p in paths])
            return [transcripts[str(p)] for p in paths], {"engine": "test", "label": "test engine"}
        self._saved = (backend.ensure_local_media, WD.time_words)
        backend.ensure_local_media, WD.time_words = fake_local, fake_words

    def tearDown(self):
        from app.mcp import backend, words as WD
        backend.ensure_local_media, WD.time_words = self._saved
        K.ledger = self._ledger
        U._RUNNING.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_checks_are_stored_once_and_read_back(self):
        r = asyncio.run(self.k.run_checks())
        self.assertEqual(len(r["checked"]), 3)
        self.assertEqual(len(self.calls), 1)                 # one batch for the word timings
        checks = json.loads((self.path / "checks.json").read_text(encoding="utf-8"))
        c1 = checks[self.mids["H1-L01"][0]]
        self.assertEqual(flags(c1), [])
        self.assertAlmostEqual(c1["trim_in"], 0.90)
        self.assertIn("CUT_OFF", flags(checks[self.mids["H2-L01"][0]]))   # speech to 3.95 s of a 4.0 s take
        self.assertAlmostEqual(checks[self.mids["P1-L01"][0]]["after_overlap"], 2.10)
        r2 = asyncio.run(self.k.run_checks())
        self.assertEqual((r2["checked"], r2["already_checked"]), (None, 3))
        st = K.Kit("mini", self.path).load().page_state()
        self.assertEqual(st["lines"][0]["outputs"][0]["checks"]["trim_in"], 0.9)
        self.assertNotIn("checks", json.loads((self.path / "state.json").read_text(encoding="utf-8")))

    def test_a_call_checks_at_most_its_limit(self):
        r = asyncio.run(self.k.run_checks(limit=2))
        self.assertEqual((len(r["checked"]), r["remaining"]), (2, 1))
        r = asyncio.run(self.k.run_checks(limit=2))
        self.assertEqual((len(r["checked"]), r["remaining"], r["already_checked"]), (1, None, 2))

    def test_force_checks_every_take_over_several_calls(self):
        asyncio.run(self.k.run_checks())
        U._FORCE_SINCE.clear()
        r1 = asyncio.run(self.k.run_checks(force=True, limit=2))
        self.assertEqual((len(r1["checked"]), r1["remaining"]), (2, 1))
        r2 = asyncio.run(self.k.run_checks(force=True, limit=2))
        self.assertEqual((len(r2["checked"]), r2["remaining"]), (1, None))
        r3 = asyncio.run(self.k.run_checks(force=True, limit=2))
        self.assertEqual((r3["checked"], r3["already_checked"]), (None, 3))

    def test_slow_checks_never_starve_the_cutting(self):
        from app.mcp import words as WD
        fast = WD.time_words

        async def slow(paths):
            await asyncio.sleep(1.5)
            return await fast(paths)
        WD.time_words = slow
        budget = U.COLLECT_BUDGET_S
        U.COLLECT_BUDGET_S = 1.0
        try:
            for lid in self.k.line_ids:
                self.k.set_mark("line", lid, "approve", media_id=self.mids[lid][0])
            r = asyncio.run(self.k.collect_ugc())
        finally:
            U.COLLECT_BUDGET_S = budget
            WD.time_words = fast
        self.assertGreaterEqual(r["made"], 1)

    def test_takes_checked_without_an_engine_are_checked_again(self):
        from app.mcp import words as WD

        async def no_engine(paths):
            return [{"available": False, "words": [], "error": "no engine"} for _ in paths], {"engine": None, "note": "no engine"}
        good = WD.time_words
        WD.time_words = no_engine
        asyncio.run(self.k.run_checks(["H1-L01"]))
        WD.time_words = good
        self.assertTrue(self.k.checks()[self.mids["H1-L01"][0]]["retry"])
        r = asyncio.run(self.k.run_checks(["H1-L01"]))
        self.assertEqual(len(r["checked"]), 1)
        self.assertNotIn("retry", self.k.checks()[self.mids["H1-L01"][0]])

    def test_collect_names_cuts_and_joins(self):
        for lid in self.k.line_ids:
            self.k.set_mark("line", lid, "approve", media_id=self.mids[lid][0])
        r = asyncio.run(self.k.collect_ugc())
        d = self.path / "deliver"
        self.assertEqual(r["lines"], 3)
        self.assertEqual(sorted(p.name for p in (d / "lines").glob("*.mp4")), ["MINI_H1-L01.mp4", "MINI_H2-L01.mp4", "MINI_P1-L01.mp4"])
        self.assertAlmostEqual(duration(d / "lines" / "MINI_H1-L01.mp4"), 4.0 - 0.90, delta=0.1)
        self.assertAlmostEqual(duration(d / "lines" / "MINI_P1-L01.mp4"), 5.0 - 0.90, delta=0.1)
        # Hook 1 then the body (Hook 2 left out), the body line from the end of its repeated words
        self.assertAlmostEqual(duration(Path(r["review_cut"])), (4.0 - 0.90) + (5.0 - 2.10), delta=0.25)
        raw_csv = (d / "edit_list.csv").read_bytes()
        self.assertTrue(raw_csv.startswith(b"\xef\xbb\xbf"))           # Excel reads it as UTF-8
        self.assertNotIn(b"\r\r\n", raw_csv)                           # no blank rows on Windows
        rows = list(csv.reader((d / "edit_list.csv").read_text(encoding="utf-8-sig").splitlines()))
        self.assertEqual(rows[0][:5], ["line", "section", "file", "trim_in_s", "trim_from"])
        self.assertEqual([x[0] for x in rows[1:]], ["H1-L01", "H2-L01", "P1-L01"])
        self.assertEqual(rows[1][4], "words")
        self.assertEqual(json.loads((self.path / "state.json").read_text(encoding="utf-8"))["events"][-1]["text"], "collect: 3 line(s), 3 made, review cut")
        # a second collect keeps what is made; a collect already running is refused
        r2 = asyncio.run(self.k.collect_ugc())
        self.assertEqual((r2["made"], r2["kept"], r2["review_cut"]), (0, 3, r["review_cut"]))
        U._COLLECTING.add("mini")
        try:
            self.assertTrue(asyncio.run(self.k.collect_ugc())["busy"])
        finally:
            U._COLLECTING.discard("mini")

    def test_collect_warns_about_takes_from_an_old_frame(self):
        a = K.ledger.find_attempt("p1", "H1-L01")
        a["refs"] = {"start": "/somewhere/else/frame.jpg"}
        K.ledger.save_project("p1")
        self.assertEqual(self.k.stage_state("line", "H1-L01")["state"], "stale")
        self.k.set_mark("line", "H1-L01", "approve", media_id=self.mids["H1-L01"][0])
        r = asyncio.run(self.k.collect_ugc())
        self.assertEqual(r["made_from_an_old_frame"], ["H1-L01"])
        self.assertIn("old frame", r["warning"])

    def test_collect_without_checks_uses_the_lead_in_table(self):
        from app.mcp import words as WD

        async def no_engine(paths):
            return [{"available": False, "words": [], "error": "no engine"} for _ in paths], {"engine": None}
        WD.time_words = no_engine
        self.k.set_mark("line", "H1-L01", "approve", media_id=self.mids["H1-L01"][0])
        r = asyncio.run(self.k.collect_ugc())
        self.assertEqual(r["lines"], 1)
        self.assertIsNone(r["review_cut"])                   # the body line is not approved yet
        self.assertIn("P1-L01", r["next"])
        row = list(csv.reader((self.path / "deliver" / "edit_list.csv").read_text(encoding="utf-8-sig").splitlines()))[1]
        self.assertEqual((row[3], row[4]), ("1.4", "lead-in table"))

    def test_page_starts_checks_of_new_takes_only(self):
        async def go():
            started = U.kick_checks(self.k)
            await asyncio.sleep(0.5)
            for _ in range(50):
                if not U._lock("mini").locked():
                    break
                await asyncio.sleep(0.1)
            return started, U.kick_checks(self.k)
        U._KICKED.clear()
        first, again = asyncio.run(go())
        self.assertTrue(first)
        self.assertFalse(again)                               # everything is checked now (and the minimum gap applies)
        self.assertEqual(len(self.k.checks()), 3)


if __name__ == "__main__":
    unittest.main()


class Routes(unittest.TestCase):
    def setUp(self):
        try:
            from fastapi import FastAPI
            from fastapi.testclient import TestClient
        except Exception:  # noqa: BLE001 - httpx missing
            self.skipTest("fastapi.testclient needs httpx")
        from app.api import kits as KA
        from app.config import CFG
        self.tmp = Path(tempfile.mkdtemp(prefix="fp_ugc_r_"))
        self._kits_dir = CFG.kitsDir
        CFG.kitsDir = str(self.tmp)
        K.copy_seed(K.seed_dir("dct1356"), self.tmp / "dct1356")
        app = FastAPI()
        app.include_router(KA.router)
        self.c = TestClient(app)

    def tearDown(self):
        from app.config import CFG
        CFG.kitsDir = self._kits_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_file_route(self):
        self.assertEqual(self.c.get("/api/kits/dct1356/file", params={"path": "refs/bottle.jpg"}).status_code, 200)
        for bad in ("kit.py", "../dct1356/refs/bottle.jpg", "/etc/hostname", "\\\\host\\share\\x.jpg", "//host/share/x.jpg", "C:/x.jpg"):
            self.assertEqual(self.c.get("/api/kits/dct1356/file", params={"path": bad}).status_code, 404, bad)

    def test_frame_route_ref_route_and_page(self):
        mini = self.tmp / "mini"
        (mini / "refs").mkdir(parents=True)
        shutil.copy2(self.tmp / "dct1356" / "refs" / "bottle.jpg", mini / "refs" / "frameA.jpg")
        (mini / "kit.py").write_text(MINI_FRAME_KIT, encoding="utf-8")
        r = self.c.get("/api/kits/mini/frame/A")
        self.assertEqual((r.status_code, r.headers["content-type"]), (200, "image/jpeg"))
        self.assertEqual(self.c.get("/api/kits/mini/frame/B").status_code, 404)    # made by Claude, not a file
        r = self.c.get("/api/kits/dct1356/ref/Tavio_Bottle")
        self.assertEqual((r.status_code, r.headers["content-type"]), (200, "image/jpeg"))
        for bad in ("Nope", "..%2Fkit.py", "kit.py"):
            self.assertEqual(self.c.get(f"/api/kits/dct1356/ref/{bad}").status_code, 404, bad)
        app = self.c.get("/kits/dct1356").text                                    # 2026-10-26: one kit app for every category
        self.assertIn('src="/kit/js/app.js"', app)
        page = self.c.get("/kits/dct1356/classic").text                          # the previous page, kept for a while
        self.assertIn('data-slug="dct1356"', page)
        self.assertIn("<title>DCT #1356 · Review</title>", page)
        self.assertIn('href="/css/app.css"', page)                                 # FlowPilot's own design system
        self.assertNotIn("border-left:3px", page.replace(" ", ""))
