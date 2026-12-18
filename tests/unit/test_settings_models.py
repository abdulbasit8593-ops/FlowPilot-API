"""Model names asked for -> the name Flow shows (Flow renamed "Omni Flash" to "Omni 1.1 Flash", then retired it for
"Omni 1.2 Flash" on 2026-12-05: every old Omni name now runs as Omni 1.2 (the user, 2026-12-11; tests/unit/test_omni_12.py);
"Veo 3.1 - Lite" must never become the [Lower Priority] one)."""
import unittest

from app.engine.settings import canonical_model, validate_settings


class CanonicalModel(unittest.TestCase):
    def test_exact_names_stay(self):
        for name in ("Veo 3.1 - Lite", "Veo 3.1 - Lite [Lower Priority]", "Omni 1.2 Flash", "Nano Banana 2.1", "Nano Banana 2 Lite", "Nano Banana Pro"):
            self.assertEqual(canonical_model(name), name)

    def test_retired_image_names_are_aliases(self):
        self.assertEqual(canonical_model("Nano Banana 2"), "Nano Banana 2.1")
        self.assertEqual(canonical_model("Imagen 4"), "Nano Banana 2.1")
        r = validate_settings({"mode": "image", "modelName": "Nano Banana 2"})
        self.assertTrue(r["valid"], r)
        self.assertEqual(r["normalized"]["modelName"], "Nano Banana 2.1")

    def test_old_and_loose_names(self):
        self.assertEqual(canonical_model("Omni Flash"), "Omni 1.2 Flash")
        self.assertEqual(canonical_model("veo 3.1 lite"), "Veo 3.1 - Lite")
        self.assertEqual(canonical_model("Veo 3.1 Lite Lower Priority"), "Veo 3.1 - Lite [Lower Priority]")

    def test_unknown_names_are_kept(self):
        self.assertEqual(canonical_model("Something Else"), "Something Else")
        self.assertIsNone(canonical_model(None))

    def test_validation_returns_flows_name(self):
        r = validate_settings({"mode": "video", "subMode": "frames", "modelName": "Omni Flash", "seconds": "4s"})
        self.assertTrue(r["valid"], r)
        self.assertEqual(r["normalized"]["modelName"], "Omni 1.2 Flash")


class NanoBanana3(unittest.TestCase):
    """Flow added Nano Banana 3 (read live on 2026-12-10 in the test project f162faf7): the model menu lists
    Nano Banana Pro ("Leaving Dec 22"), 2 Lite, 2.1 and 3. Nano Banana 3 keeps all 14 image ratios, offers x1-x4, and
    the panel says "Generating will use 0 credits"."""

    def test_its_name_stays_and_validates(self):
        for name in ("Nano Banana 3", "nano banana 3", "NanoBanana3"):
            self.assertEqual(canonical_model(name), "Nano Banana 3", name)
        r = validate_settings({"mode": "image", "model": "Nano Banana 3", "aspectRatio": "9:16", "quantity": "x1"})
        self.assertTrue(r["valid"], r)
        self.assertEqual(r["normalized"], {"mode": "image", "modelName": "Nano Banana 3", "aspectRatio": "9:16", "quantity": "x1"})

    def test_it_is_an_image_model_only(self):
        from app.engine.settings import IMAGE_MODELS, VIDEO_MODELS
        self.assertIn("Nano Banana 3", IMAGE_MODELS)
        self.assertNotIn("Nano Banana 3", VIDEO_MODELS)
        r = validate_settings({"mode": "video", "subMode": "frames", "modelName": "Nano Banana 3"})
        self.assertFalse(r["valid"])
        self.assertIn("modelName", r["errors"])

    def test_it_is_free(self):
        from app.engine.settings import is_free, is_routine
        self.assertTrue(is_free("Nano Banana 3"))
        self.assertTrue(is_routine("Nano Banana 3"))

    def test_every_image_ratio_works_with_it(self):
        from app.engine.settings import IMAGE_RATIOS, image_ratio_problem
        for ratio in IMAGE_RATIOS:
            r = validate_settings({"mode": "image", "modelName": "Nano Banana 3", "aspectRatio": ratio})
            self.assertTrue(r["valid"], (ratio, r))
            self.assertIsNone(image_ratio_problem("Nano Banana 3", ratio), ratio)

    def test_the_newer_ratio_message_names_both_models(self):
        bad = validate_settings({"mode": "image", "modelName": "Nano Banana Pro", "aspectRatio": "4:5"})
        self.assertFalse(bad["valid"])
        self.assertIn("Nano Banana 3", bad["errors"]["aspectRatio"])
        self.assertIn("Nano Banana 2.1", bad["errors"]["aspectRatio"])

    def test_a_bare_family_name_keeps_its_old_meaning(self):
        # "Nano Banana" alone used to land on Pro (the shortest name holding both words); the new, shorter
        # "Nano Banana 3" must not take it over without anyone asking for it.
        self.assertEqual(canonical_model("Nano Banana"), "Nano Banana Pro")
        self.assertEqual(canonical_model("Nano Banana 2.1"), "Nano Banana 2.1")
        self.assertEqual(canonical_model("Nano Banana Pro"), "Nano Banana Pro")

    def test_the_models_resource_lists_it(self):
        from app.mcp.server import res_models
        res = res_models()
        self.assertIn("Nano Banana 3", res["image_models"])
        self.assertIn("Nano Banana 3", res["free_models"])
        self.assertIn("Nano Banana 3", res["image_ratio_rules"]["4:5, 2:3, 3:2, 5:4, 21:9, 4:1, 1:4, 8:1, 1:8"])


class ImageOptions(unittest.TestCase):
    """The user, 2026-12-10: "we will be nano banana 3 from now on and we will be using 2k with thinking level high".
    Nano Banana 3's panel has "Image resolution" (1k / 2k) and "Thinking level" (Low / Medium / High): FlowPilot sets
    2k and High on every Nano Banana 3 generation unless the caller asks for something else, and checks them after."""

    def test_nano_banana_3_gets_2k_and_high(self):
        from app.engine.settings import with_model_defaults
        got = with_model_defaults({"mode": "image", "modelName": "Nano Banana 3", "aspectRatio": "9:16"})
        self.assertEqual((got["imageResolution"], got["thinkingLevel"]), ("2k", "High"))

    def test_a_callers_own_choice_stays(self):
        from app.engine.settings import with_model_defaults
        got = with_model_defaults({"mode": "image", "modelName": "Nano Banana 3", "imageResolution": "1k", "thinkingLevel": "Low"})
        self.assertEqual((got["imageResolution"], got["thinkingLevel"]), ("1k", "Low"))

    def test_other_models_and_videos_get_nothing(self):
        from app.engine.settings import with_model_defaults
        for s in ({"mode": "image", "modelName": "Nano Banana Pro"}, {"mode": "image", "modelName": "Nano Banana 2.1"},
                  {"mode": "video", "modelName": "Omni 1.1 Flash"}, {"mode": "video"}):
            got = with_model_defaults(s, current_model="Nano Banana 3")
            self.assertNotIn("imageResolution", got, s)
            self.assertNotIn("thinkingLevel", got, s)

    def test_the_model_flow_shows_counts_when_none_is_asked(self):
        from app.engine.settings import with_model_defaults
        got = with_model_defaults({"mode": "image", "aspectRatio": "9:16"}, current_model="Nano Banana 3")
        self.assertEqual((got.get("imageResolution"), got.get("thinkingLevel")), ("2k", "High"))

    def test_validation_normalizes_and_refuses(self):
        ok = validate_settings({"mode": "image", "modelName": "Nano Banana 3", "imageResolution": "2K", "thinkingLevel": "high"})
        self.assertTrue(ok["valid"], ok)
        self.assertEqual((ok["normalized"]["imageResolution"], ok["normalized"]["thinkingLevel"]), ("2k", "High"))
        bad = validate_settings({"mode": "image", "modelName": "Nano Banana 3", "imageResolution": "4k", "thinkingLevel": "Extreme"})
        self.assertFalse(bad["valid"])
        self.assertIn("imageResolution", bad["errors"])
        self.assertIn("thinkingLevel", bad["errors"])
        vid = validate_settings({"mode": "video", "subMode": "frames", "imageResolution": "2k", "thinkingLevel": "High"})
        self.assertFalse(vid["valid"])
        self.assertIn("imageResolution", vid["errors"])
        self.assertIn("thinkingLevel", vid["errors"])

    def test_the_check_after_applying_names_them(self):
        from app.engine.settings import _settings_diff
        target = {"mode": "image", "modelName": "Nano Banana 3", "imageResolution": "2k", "thinkingLevel": "High"}
        state = {"mode": "image", "activeModel": "Nano Banana 3", "imageResolution": "2k", "thinkingLevel": "High"}
        self.assertEqual(_settings_diff(target, state), [])
        diffs = _settings_diff(target, dict(state, imageResolution="1k", thinkingLevel="Medium"))
        self.assertEqual(len(diffs), 2, diffs)
        self.assertTrue(any(d.startswith("imageResolution") for d in diffs), diffs)
        self.assertTrue(any(d.startswith("thinkingLevel") for d in diffs), diffs)

    def test_the_models_resource_says_so(self):
        from app.mcp.server import res_models
        opts = res_models()["image_options"]
        self.assertEqual(opts["defaults"]["Nano Banana 3"], {"imageResolution": "2k", "thinkingLevel": "High"})


class NanoBanana3IsTheDefault(unittest.TestCase):
    """The user, 2026-12-10: "we will be nano banana 3 from now on"."""

    def test_raw_image_items_without_a_model(self):
        from app.mcp.server import _infer_settings
        settings, _refs, _warnings, errs = _infer_settings({"prompt": "x", "mode": "image", "aspect_ratio": "9:16"}, {}, {})
        self.assertEqual(errs, [])
        self.assertEqual(settings["modelName"], "Nano Banana 3")
        self.assertEqual((settings["imageResolution"], settings["thinkingLevel"]), ("2k", "High"))

    def test_an_item_may_ask_for_other_options(self):
        from app.mcp.server import _infer_settings
        settings, _refs, _warnings, errs = _infer_settings({"prompt": "x", "mode": "image", "model": "Nano Banana 3",
                                                            "image_resolution": "1k", "thinking_level": "medium"}, {}, {})
        self.assertEqual(errs, [])
        self.assertEqual((settings["imageResolution"], settings["thinkingLevel"]), ("1k", "Medium"))

    def test_pro_items_carry_no_nano_banana_3_options(self):
        from app.mcp.server import _infer_settings
        settings, _refs, _warnings, errs = _infer_settings({"prompt": "x", "mode": "image", "model": "Nano Banana Pro"}, {}, {})
        self.assertEqual(errs, [])
        self.assertNotIn("imageResolution", settings)
        self.assertNotIn("thinkingLevel", settings)

    def test_kits_and_the_pipeline_default_to_it(self):
        from app.config import Config
        from app.services.pipeline import DEFAULTS
        self.assertEqual((Config().kitSheetModel, Config().kitFrameModel), ("Nano Banana 3", "Nano Banana 3"))
        self.assertEqual(DEFAULTS["imageModel"], "Nano Banana 3")

    def test_pro_s_daily_cap_now_goes_to_nano_banana_3(self):
        from app.mcp.dispatcher import PRO_FALLBACK, PRO_MODEL
        self.assertEqual((PRO_MODEL, PRO_FALLBACK), ("Nano Banana Pro", "Nano Banana 3"))


class AspectRatios(unittest.TestCase):
    """Since 2026-12-04 Flow's image ratio menu lists 14 ratios. The first five work with every image model; the nine
    newer ones existed only on Nano Banana 2.1 (Flow switched Pro / 2 Lite to 2.1 for them, read live 2026-12-05) and,
    since 2026-12-10, on Nano Banana 3 too (picking one under Pro now switches to Nano Banana 3).
    Video keeps 16:9 and 9:16."""
    FLOW_IMAGE_MENU = ["8:1", "4:1", "21:9", "16:9", "3:2", "4:3", "5:4", "1:8", "1:4", "9:16", "2:3", "3:4", "4:5", "1:1"]
    OLD_FIVE = ["16:9", "4:3", "1:1", "3:4", "9:16"]
    NB21_ONLY = ["4:5", "2:3", "3:2", "5:4", "21:9", "4:1", "1:4", "8:1", "1:8"]

    def test_image_ratios_are_flows_menu(self):
        from app.engine.settings import IMAGE_RATIOS, NB21_ONLY_RATIOS
        self.assertEqual(sorted(IMAGE_RATIOS), sorted(self.FLOW_IMAGE_MENU))
        self.assertEqual(IMAGE_RATIOS[:5], self.OLD_FIVE, "the old five stay first")
        self.assertEqual(sorted(NB21_ONLY_RATIOS), sorted(self.NB21_ONLY))

    def test_the_old_five_work_with_every_image_model(self):
        for model in ("Nano Banana Pro", "Nano Banana 2.1", "Nano Banana 2 Lite", "Nano Banana 2", "Nano Banana 3"):
            for ratio in self.OLD_FIVE:
                r = validate_settings({"mode": "image", "modelName": model, "aspectRatio": ratio})
                self.assertTrue(r["valid"], (model, ratio, r))
                self.assertEqual(r["normalized"]["aspectRatio"], ratio)

    def test_the_new_ratios_need_nano_banana_2_1(self):
        for ratio in self.NB21_ONLY:
            ok = validate_settings({"mode": "image", "modelName": "Nano Banana 2.1", "aspectRatio": ratio})
            self.assertTrue(ok["valid"], (ratio, ok))
            self.assertTrue(validate_settings({"mode": "image", "aspectRatio": ratio})["valid"], "no model given: fine")
            self.assertTrue(validate_settings({"mode": "image", "modelName": "Nano Banana 2", "aspectRatio": ratio})["valid"],
                            "the old name of 2.1")
            for model in ("Nano Banana Pro", "Nano Banana 2 Lite"):
                bad = validate_settings({"mode": "image", "modelName": model, "aspectRatio": ratio})
                self.assertFalse(bad["valid"], (model, ratio))
                self.assertIn("only with Nano Banana 2.1", bad["errors"]["aspectRatio"])
                self.assertIn(model, bad["errors"]["aspectRatio"])

    def test_new_image_ratios_are_not_video_ratios(self):
        for ratio in ("4:5", "2:3", "21:9", "1:1"):
            r = validate_settings({"mode": "video", "subMode": "frames", "aspectRatio": ratio})
            self.assertFalse(r["valid"], ratio)
            self.assertIn("aspectRatio", r["errors"])
        for ratio in ("16:9", "9:16"):
            self.assertTrue(validate_settings({"mode": "video", "subMode": "frames", "aspectRatio": ratio})["valid"])

    def test_unknown_image_ratio_is_refused(self):
        r = validate_settings({"mode": "image", "aspectRatio": "7:3"})
        self.assertFalse(r["valid"])
        self.assertIn("4:5", r["errors"]["aspectRatio"], "the message lists what Flow offers")


if __name__ == "__main__":
    unittest.main()
