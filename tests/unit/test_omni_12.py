"""Omni 1.2 Flash, Google Flow's only Omni since 2026-12-05 (read live on 2026-12-11 in the test project f162faf7,
nothing generated).

- Flow's video model menu: "Omni 1.2 Flash", "Veo 3.1 - Lite", "Veo 3.1 - Lite [Lower Priority]" (Omni 1.1 Flash is gone).
- Omni 1.2's length is a slider (flow-duration-slider "Length", input[type=range] 0..12 = 3..15 s in 1 s steps), the same in
  Frames and Ingredients, instead of the "Video duration" toggles (4/6/8/10 s) of Omni 1.1. Veo keeps its toggles.
- Omni 1.2 has "Video resolution" 360p / 720p (the test project was on 360p). Flow's panel at 720p, x1: 3 credits a second up
  to 10 s, then 6 a second (11 s = 36, 15 s = 60); 360p costs a third.
- The user, 2026-12-11: a kit or a call that still says "Omni 1.1 Flash" runs on Omni 1.2.
"""
import shutil
import tempfile
import unittest
from pathlib import Path

from app.engine.settings import (OMNI_12, VIDEO_MODELS, _settings_diff, allowed_durations, canonical_model, estimated_credits,
                                 is_free, is_routine, lengths_text, validate_settings)
from app.mcp import kit as K
from app.mcp import ugc as U
from app.mcp.ledger import Ledger

OMNI_LENGTHS = [f"{s}s" for s in range(3, 16)]

# three lines of TREVO B329 (2026-12-11): 12 s, 15 s and 4 s, under the kit's old FORMAT name "Omni 1.1 Flash"
OMNI_KIT = '''from app.mcp.ugc import line
CATEGORY = "ugc"
TITLE = "Omni 1.2 lines"
FORMAT = {"aspect": "9:16", "line_model": "Omni 1.1 Flash", "frame_model": "Nano Banana 3", "frame_quantity": 4,
          "file_prefix": "O12", "pace": [3.3, 4.6]}
SECTIONS = [("H1", "Hook"), ("P5", "The one thing"), ("P6", "CTA")]
SCRIPT = {
    "H1": "At least three guys a week sit in my chair and ask me the same thing. Like they're embarrassed to say it out loud. "
          "How do I get my hair back?",
    "P5": "There's only one thing I've seen actually work. And it doesn't sit on top of the scalp. It goes into it. "
          "I started sending a specific article to my clients. The ones who read it, came back looking different.",
    "P6": "Tap the button below to read it.",
}
AVATAR = [dict(id="A1", file="refs/frameA.jpg")]
MASTER = {"A1": "The barber talks to the camera.{say}\\n\\nHe says: \\"{line}\\""}
LINES = [
    line(id="H1-L01", section="H1", lead="Listen to me now.", seconds=12, frame="A1",
         text="At least three guys a week sit in my chair and ask me the same thing. Like they're embarrassed to say it out loud. "
              "How do I get my hair back?"),
    line(id="P5-L01", section="P5", lead="Listen to me now.", seconds=15, frame="A1",
         text="There's only one thing I've seen actually work. And it doesn't sit on top of the scalp. It goes into it. "
              "I started sending a specific article to my clients. The ones who read it, came back looking different."),
    line(id="P6-L01", section="P6", lead="Listen to me now.", seconds=4, frame="A1", text="Tap the button below to read it."),
]
'''


def write_kit(folder: Path, text: str = OMNI_KIT) -> Path:
    (folder / "refs").mkdir(parents=True, exist_ok=True)
    shutil.copy2(K.seed_dir("dct1356") / "refs" / "bottle.jpg", folder / "refs" / "frameA.jpg")
    (folder / "kit.py").write_text(text, encoding="utf-8")
    return folder


class Names(unittest.TestCase):
    def test_flows_label(self):
        self.assertEqual(OMNI_12, "Omni 1.2 Flash")
        self.assertIn(OMNI_12, VIDEO_MODELS)
        for gone in ("Omni 1.1 Flash", "Omni Flash"):
            self.assertNotIn(gone, VIDEO_MODELS)

    def test_its_own_names(self):
        for name in ("Omni 1.2 Flash", "omni 1.2 flash", "Omni 1.2", "Omni Flash 1.2", "Gemini Omni Flash 1.2",
                     "Gemini Omni 1.2 Flash", "Omni"):
            self.assertEqual(canonical_model(name), OMNI_12, name)

    def test_the_retired_names_run_as_omni_1_2(self):
        # the user, 2026-12-11: old kits and calls that say Omni 1.1 Flash run on Omni 1.2
        for name in ("Omni 1.1 Flash", "Omni Flash", "Gemini Omni 1.1 Flash", "Gemini Omni Flash"):
            self.assertEqual(canonical_model(name), OMNI_12, name)

    def test_veo_names_are_untouched(self):
        for name in ("Veo 3.1 - Lite", "Veo 3.1 - Lite [Lower Priority]"):
            self.assertEqual(canonical_model(name), name)


class Lengths(unittest.TestCase):
    def test_three_to_fifteen_seconds_in_both_video_types(self):
        for sub in ("frames", "ingredients"):
            for name in (OMNI_12, "Omni 1.1 Flash"):
                self.assertEqual(allowed_durations(name, sub), OMNI_LENGTHS, (name, sub))

    def test_veo_keeps_its_rules(self):
        self.assertEqual(allowed_durations("Veo 3.1 - Lite [Lower Priority]", "frames"), ["4s", "6s", "8s"])
        self.assertEqual(allowed_durations("Veo 3.1 - Lite", "ingredients"), ["8s"])

    def test_validation(self):
        for secs in (3, "11", "12s", "15 s"):
            r = validate_settings({"mode": "video", "subMode": "frames", "modelName": "Omni 1.1 Flash", "seconds": secs})
            self.assertTrue(r["valid"], (secs, r["errors"]))
            self.assertEqual(r["normalized"]["modelName"], OMNI_12)
        for secs in (2, 16, 20):
            r = validate_settings({"mode": "video", "subMode": "ingredients", "modelName": OMNI_12, "seconds": secs})
            self.assertFalse(r["valid"], secs)
            self.assertIn("3s", r["errors"]["seconds"])
            self.assertIn("15s", r["errors"]["seconds"])

    def test_lengths_read_as_a_range(self):
        self.assertEqual(lengths_text(range(3, 16)), "3-15")
        self.assertEqual(lengths_text(["4s", "6s", "8s"]), "4, 6, 8")
        self.assertEqual(lengths_text([8]), "8")


class Cost(unittest.TestCase):
    def test_it_stays_paid(self):
        self.assertFalse(is_free(OMNI_12))
        self.assertFalse(is_routine(OMNI_12))      # flow_generate needs allow_paid=True

    def test_flows_panel_at_720p(self):
        # read live 2026-12-11 (x1, 720p), the same in Frames and Ingredients
        panel = {3: 9, 4: 12, 5: 15, 6: 18, 7: 21, 8: 24, 9: 27, 10: 30, 11: 36, 12: 42, 13: 48, 14: 54, 15: 60}
        for secs, credits in panel.items():
            self.assertEqual(estimated_credits(OMNI_12, secs), credits, secs)
        self.assertEqual(estimated_credits("Omni 1.1 Flash", "10s", quantity="x2"), 60)

    def test_360p_is_a_third(self):
        # read live 2026-12-11, x4 at 360p: 3 s = 12, 4 s = 16, 8 s = 32, 10 s = 40, 15 s = 80
        for secs, credits in {3: 12, 4: 16, 8: 32, 10: 40, 15: 80}.items():
            self.assertEqual(estimated_credits(OMNI_12, secs, quantity=4, resolution="360p"), credits, secs)

    def test_no_estimate_without_a_known_price(self):
        self.assertIsNone(estimated_credits("Veo 3.1 - Lite", 8))
        self.assertIsNone(estimated_credits("Nano Banana 3", None))
        self.assertIsNone(estimated_credits(OMNI_12, 16))          # not a length Flow makes
        self.assertIsNone(estimated_credits(OMNI_12, 8, resolution="1080p"))


class Resolution(unittest.TestCase):
    def test_a_resolution_flow_shows_otherwise_counts(self):
        target = {"mode": "video", "modelName": OMNI_12, "resolution": "720p"}
        self.assertEqual(_settings_diff(target, {"mode": "video", "activeModel": OMNI_12, "resolution": "360p"}),
                         ["resolution: wanted 720p, Flow shows 360p"])
        self.assertEqual(_settings_diff(target, {"mode": "video", "activeModel": OMNI_12, "resolution": "720p"}), [])

    def test_a_model_without_the_group_is_not_held_to_it(self):
        # Veo has no "Video resolution" group, so Flow shows none
        self.assertEqual(_settings_diff({"mode": "video", "resolution": "720p"}, {"mode": "video", "resolution": None}), [])

    def test_omni_items_are_made_at_720p_unless_asked(self):
        from app.mcp.server import _infer_settings
        s, _, _, errs = _infer_settings({"model": "Omni 1.1 Flash", "seconds": 12, "start": "x"}, {}, {})
        self.assertEqual(errs, [])
        self.assertEqual((s["modelName"], s["subMode"], s["seconds"], s["resolution"]), (OMNI_12, "frames", "12s", "720p"))
        s, _, _, errs = _infer_settings({"model": OMNI_12, "seconds": 15, "ingredients": ["x"]}, {}, {})
        self.assertEqual(errs, [])
        self.assertEqual((s["subMode"], s["seconds"], s["resolution"]), ("ingredients", "15s", "720p"))
        s, _, _, _ = _infer_settings({"model": OMNI_12, "seconds": 4, "resolution": "360p", "start": "x"}, {}, {})
        self.assertEqual(s["resolution"], "360p")
        s, _, _, _ = _infer_settings({"model": "Veo 3.1 - Lite [Lower Priority]", "seconds": 4, "start": "x"}, {}, {})
        self.assertNotIn("resolution", s)

    def test_a_length_omni_does_not_make_is_refused_before_flow(self):
        from app.mcp.server import _infer_settings
        _, _, _, errs = _infer_settings({"model": OMNI_12, "seconds": 16, "start": "x"}, {}, {})
        self.assertTrue(errs)


class ModelsResource(unittest.TestCase):
    def test_it_lists_omni_1_2_with_its_lengths_and_cost(self):
        from app.mcp.server import res_models
        r = res_models()
        self.assertIn(OMNI_12, r["video_models"])
        self.assertNotIn("Omni 1.1 Flash", r["video_models"])
        self.assertEqual(r["durations"][OMNI_12], OMNI_LENGTHS)
        self.assertNotIn(OMNI_12, r["free_models"])
        cost = r["costs"][OMNI_12]
        for bit in ("720p", "3 credits a second", "6 a second", "15 s = 60", "allow_paid"):
            self.assertIn(bit, cost)
        self.assertIn("Omni 1.1 Flash", r["retired_models"])


class AnimationKitRealisticClips(unittest.TestCase):
    def test_omni_clip_lengths(self):
        self.assertEqual(K.OMNI_SECONDS, tuple(str(s) for s in range(3, 16)))
        # a VO slice of about 4.5 s (plus air) gets 5 s on Omni 1.2 (6 s on Omni 1.1's 4/6/8/10); a long one up to 15 s
        vo = "She walks into the kitchen and pours a glass of water slowly."
        self.assertEqual(K.auto_seconds(vo, K.OMNI_SECONDS, 4), 5)
        self.assertEqual(K.auto_seconds(vo, ("4", "6", "8", "10")), 6)
        self.assertEqual(K.auto_seconds(" ".join(["word"] * 30), K.OMNI_SECONDS, 4), 12)


class UgcLines(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fp_o12_"))
        self._ledger = K.ledger
        K.ledger = Ledger(self.tmp / "mcp")
        self.path = write_kit(self.tmp / "o12")
        self.k = K.Kit("o12", self.path).load()
        self.k.state["project"] = "p1"
        self.k.save()

    def tearDown(self):
        K.ledger = self._ledger
        shutil.rmtree(self.tmp, ignore_errors=True)

    def reload(self):
        self.k = K.Kit("o12", self.path).load()

    def test_the_constants(self):
        self.assertEqual(U.LINE_SECONDS, tuple(range(3, 16)))
        self.assertEqual(U.seconds_allowed("Omni 1.1 Flash"), tuple(range(3, 16)))
        self.assertEqual(U.seconds_allowed(OMNI_12), tuple(range(3, 16)))
        self.assertEqual(U.seconds_allowed("Veo 3.1 - Lite [Lower Priority]"), (4, 6, 8))
        self.assertEqual(U.LINE_MODEL_KEYS["omni"], OMNI_12)

    def test_lines_of_11_to_15_seconds_validate(self):
        v = self.k.validate()
        self.assertTrue(v["ok"], v["errors"])
        self.assertEqual((v["lines"], v["seconds_of_takes"], v["models"]), (3, 31, [OMNI_12]))
        self.assertEqual(v["credits_est"], 42 + 60 + 12)          # one take of every line at 720p
        self.assertEqual(self.k.format["line_model"], "Omni 1.1 Flash")     # kit.py is never rewritten
        self.assertEqual(self.k.model_of("P5-L01"), OMNI_12)

    def test_a_length_omni_does_not_make_is_an_error(self):
        for secs in (16, 2):
            (self.path / "kit.py").write_text(OMNI_KIT.replace("seconds=15", f"seconds={secs}"), encoding="utf-8")
            self.reload()
            v = self.k.validate()
            self.assertFalse(v["ok"])
            self.assertIn(f"line P5-L01: {secs} s is not a length Omni 1.2 Flash makes (3-15 s)", v["errors"])

    def test_the_line_item(self):
        it = self.k.item("line", "P5-L01")
        self.assertEqual((it["mode"], it["model"], it["seconds"], it["quantity"], it["aspect_ratio"]),
                         ("video", OMNI_12, 15, 1, "9:16"))
        from app.mcp.server import _infer_settings
        s, refs, _, errs = _infer_settings(it, {}, {})
        self.assertEqual(errs, [])
        self.assertEqual((s["modelName"], s["subMode"], s["seconds"], s["resolution"]), (OMNI_12, "frames", "15s", "720p"))
        self.assertTrue(refs.get("start"))

    def test_an_old_line_model_override_runs_as_omni_1_2(self):
        U.write_overrides(self.path, {"line_model": "Omni 1.1 Flash"})       # written by the page before 2026-12-11
        self.reload()
        self.assertEqual(self.k.format["line_model"], OMNI_12)
        self.assertTrue(self.k.validate()["ok"])


class AudioTrackSwitches(unittest.TestCase):
    """POST /api/kits/<slug>/lines/override: the kit page's length and model switches."""

    def setUp(self):
        try:
            from fastapi import FastAPI
            from fastapi.testclient import TestClient
        except Exception:  # noqa: BLE001 - httpx missing
            self.skipTest("fastapi.testclient needs httpx")
        from app.api import kit_ui as KU
        from app.config import CFG
        self.tmp = Path(tempfile.mkdtemp(prefix="fp_o12_r_"))
        self._kits_dir = CFG.kitsDir
        CFG.kitsDir = str(self.tmp)
        self._ledger = K.ledger
        K.ledger = Ledger(self.tmp / "_mcp")
        write_kit(self.tmp / "o12")
        app = FastAPI()
        app.include_router(KU.router)
        self.c = TestClient(app)

    def tearDown(self):
        from app.config import CFG
        CFG.kitsDir = self._kits_dir
        K.ledger = self._ledger
        shutil.rmtree(self.tmp, ignore_errors=True)

    def post(self, body):
        return self.c.post("/api/kits/o12/lines/override", json=body)

    def test_veo_snaps_long_lines_to_8_and_omni_brings_them_back(self):
        r = self.post({"model": "veo"}).json()
        self.assertEqual(sorted(r["snapped"]), ["H1-L01", "P5-L01"])
        secs = {ln["id"]: ln["seconds"] for ln in r["lines"]}
        self.assertEqual(secs, {"H1-L01": 8, "P5-L01": 8, "P6-L01": 4})
        r = self.post({"model": "omni"}).json()
        self.assertEqual((r["lineModelName"], sorted(r["restored"])), (OMNI_12, ["H1-L01", "P5-L01"]))
        secs = {ln["id"]: ln["seconds"] for ln in r["lines"]}
        self.assertEqual(secs, {"H1-L01": 12, "P5-L01": 15, "P6-L01": 4})
        self.assertTrue(all(ln["secondsAllowed"] == list(range(3, 16)) and ln["secondsOk"] for ln in r["lines"]))

    def test_a_line_takes_any_length_from_3_to_15_on_omni(self):
        r = self.post({"id": "P6-L01", "seconds": 13})
        self.assertEqual(r.status_code, 200, r.text)
        r = self.post({"id": "P6-L01", "seconds": 16})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Omni 1.2 Flash makes 3-15 s clips", r.text)


if __name__ == "__main__":
    unittest.main()
