"""The settings panel scripts against a copy of Flow's panel as it was on 2026-12-04.

On 2026-12-04 Flow moved the IMAGE aspect ratio out of the flow-toggles groups into a menu
(flow-aspect-ratio-menu); video mode kept its "Aspect ratio" toggles. Every image generation then failed
with SETTINGS_REJECTED "group 'Aspect ratio' not present". These tests run app/engine/js/apply_settings.js
and app/engine/js/flow_state_scan.js in headless Chromium on tests/unit/fixtures/flow_settings_panel_2026-12-04.html,
a stand-in built from the live markup that behaves like Flow (see the comment at its top).

Needs Playwright's Chromium (the dashboard tests use it too); skipped when it cannot start.
"""
import unittest
from pathlib import Path

from app.engine.js_assets import js

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "flow_settings_panel_2026-12-04.html"


class SettingsPanelScripts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
            cls._pw = sync_playwright().start()
        except Exception as err:  # pragma: no cover - depends on the machine
            raise unittest.SkipTest(f"Playwright is not available: {err}")
        try:
            cls.browser = cls._pw.chromium.launch(headless=True)
        except Exception as err:  # pragma: no cover
            cls._pw.stop()
            raise unittest.SkipTest(f"Chromium could not start: {err}")
        cls.html = FIXTURE.read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls._pw.stop()

    def setUp(self):
        self.page = self.browser.new_page()
        self.page.set_content(self.html)

    def tearDown(self):
        self.page.close()

    # ---------------------------------------------------------------- helpers
    def fixture(self, call: str, arg=None):
        return self.page.evaluate(f"(a) => window.__fixture.{call}", arg)

    def set_flow(self, **patch):
        self.page.evaluate("(p) => window.__fixture.set(p)", patch)

    def scan(self, open_dropdown: bool = True) -> dict:
        return self.page.evaluate(js("flow_state_scan"), {"shouldOpenDropdown": open_dropdown})

    def apply(self, target: dict) -> dict:
        """Like set_settings: the panel is opened first, then the script runs inside it."""
        self.page.evaluate("() => window.__fixture.openSettings()")
        res = self.page.evaluate(js("apply_settings"), target)
        self.page.wait_for_timeout(250)          # let a closing menu finish its exit animation
        return res

    def open_menus(self) -> int:
        return self.page.evaluate("() => window.__fixture.openMenus()")

    # ---------------------------------------------------------------- reading
    def test_scan_reads_the_image_ratio_menu(self):
        st = self.scan()
        self.assertEqual(st["mode"], "image")
        self.assertEqual(st["aspectRatio"], "9:16")
        self.assertEqual(st["activeModel"], "Nano Banana Pro")
        self.assertEqual(st["quantity"], "x2")
        self.assertEqual(self.page.evaluate("() => window.__fixture.openOverlays()"), 0, "the scan closes what it opened")

    def test_scan_reads_an_already_open_image_panel(self):
        self.set_flow(ratio={"image": "4:3", "video": "9:16"})
        self.page.evaluate("() => window.__fixture.openSettings()")
        st = self.scan(open_dropdown=False)
        self.assertEqual(st["aspectRatio"], "4:3")

    def test_scan_reads_the_ratio_from_the_closed_summary(self):
        self.set_flow(ratio={"image": "16:9", "video": "9:16"})
        st = self.scan(open_dropdown=False)
        self.assertEqual(st["aspectRatio"], "16:9")

    def test_scan_reads_the_video_ratio_toggles(self):
        self.set_flow(mode="video", ratio={"image": "9:16", "video": "16:9"})
        st = self.scan()
        self.assertEqual(st["mode"], "video")
        self.assertEqual(st["subMode"], "ingredients")
        self.assertEqual(st["aspectRatio"], "16:9")
        self.assertEqual(st["seconds"], "4s")
        self.assertEqual(st["activeModel"], "Omni 1.1 Flash")

    # ---------------------------------------------------------------- applying
    def test_apply_picks_an_image_ratio_from_the_menu(self):
        res = self.apply({"mode": "image", "aspectRatio": "16:9"})
        self.assertEqual(res["notes"], [])
        self.assertEqual(res["changedCount"], 1)
        self.assertEqual(self.open_menus(), 0, "the ratio menu is closed again")
        self.assertEqual(self.fixture("state()")["ratio"]["image"], "16:9")
        self.assertEqual(self.scan()["aspectRatio"], "16:9")

    def test_apply_picks_the_new_ratios_with_nano_banana_2_1(self):
        for ratio in ("4:5", "21:9", "1:8"):
            res = self.apply({"mode": "image", "aspectRatio": ratio, "modelName": "Nano Banana 2.1"})
            self.assertEqual(res["notes"], [], ratio)
            self.assertEqual(self.open_menus(), 0, ratio)
            st = self.scan()
            self.assertEqual((st["aspectRatio"], st["activeModel"]), (ratio, "Nano Banana 2.1"))

    def test_scan_reads_the_model_from_the_summary_when_flow_hides_the_picker(self):
        self.set_flow(ratio={"image": "4:5", "video": "9:16"}, model={"image": "Nano Banana 2.1", "video": "Omni 1.1 Flash"})
        self.page.evaluate("() => window.__fixture.openSettings()")
        self.assertEqual(self.page.evaluate("() => !!document.querySelector('button[aria-label=\"Select model family\"]')"),
                         False, "the fixture hides the picker like Flow")
        st = self.scan(open_dropdown=False)
        self.assertEqual((st["aspectRatio"], st["activeModel"]), ("4:5", "Nano Banana 2.1"))

    def test_apply_a_new_ratio_with_pro_says_flow_switched_the_model(self):
        res = self.apply({"mode": "image", "aspectRatio": "4:5", "modelName": "Nano Banana Pro"})
        self.assertEqual(len(res["notes"]), 1, res)
        self.assertIn("Flow uses Nano Banana 2.1", res["notes"][0])
        self.assertEqual(self.scan()["activeModel"], "Nano Banana 2.1")

    def test_apply_back_from_a_2_1_ratio_to_pro(self):
        self.set_flow(ratio={"image": "4:5", "video": "9:16"}, model={"image": "Nano Banana 2.1", "video": "Omni 1.1 Flash"})
        res = self.apply({"mode": "image", "aspectRatio": "9:16", "modelName": "Nano Banana Pro"})
        self.assertEqual(res["notes"], [])
        self.assertEqual(self.open_menus(), 0)
        st = self.scan()
        self.assertEqual((st["aspectRatio"], st["activeModel"]), ("9:16", "Nano Banana Pro"))

    def test_apply_leaves_a_ratio_that_is_already_set(self):
        res = self.apply({"mode": "image", "aspectRatio": "9:16"})
        self.assertEqual(res["notes"], [])
        self.assertEqual(res["changedCount"], 0)
        self.assertEqual(self.open_menus(), 0)

    def test_apply_sets_the_video_ratio_toggles(self):
        self.set_flow(mode="video")
        res = self.apply({"mode": "video", "subMode": "frames", "aspectRatio": "16:9", "seconds": "8s"})
        self.assertEqual(res["notes"], [])
        st = self.scan()
        self.assertEqual((st["mode"], st["subMode"], st["aspectRatio"], st["seconds"]), ("video", "frames", "16:9", "8s"))

    def test_apply_switches_video_to_image_and_sets_the_ratio(self):
        self.set_flow(mode="video", ratio={"image": "9:16", "video": "16:9"})
        res = self.apply({"mode": "image", "aspectRatio": "1:1"})
        self.assertEqual(res["notes"], [])
        st = self.scan()
        self.assertEqual((st["mode"], st["aspectRatio"]), ("image", "1:1"))

    def test_apply_switches_image_to_video_and_sets_the_ratio(self):
        res = self.apply({"mode": "video", "subMode": "frames", "aspectRatio": "16:9"})
        self.assertEqual(res["notes"], [])
        st = self.scan()
        self.assertEqual((st["mode"], st["aspectRatio"]), ("video", "16:9"))

    def test_apply_reports_a_ratio_flow_does_not_offer(self):
        res = self.apply({"mode": "image", "aspectRatio": "7:3"})
        self.assertEqual(len(res["notes"]), 1, res)
        self.assertIn("'7:3' not offered for Aspect ratio", res["notes"][0])
        self.assertIn("16:9", res["notes"][0])
        self.assertEqual(self.open_menus(), 0, "the ratio menu is closed again")
        self.assertEqual(self.fixture("state()")["ratio"]["image"], "9:16")

    def test_apply_ratio_and_model_together(self):
        res = self.apply({"mode": "image", "aspectRatio": "3:4", "modelName": "Nano Banana 2.1", "quantity": "x1"})
        self.assertEqual(res["notes"], [])
        self.assertEqual(self.open_menus(), 0)
        st = self.scan()
        self.assertEqual((st["aspectRatio"], st["activeModel"], st["quantity"]), ("3:4", "Nano Banana 2.1", "x1"))

    # ---------------------------------------------------------------- Nano Banana 3 (Flow on 2026-12-10)
    def flow_now(self, image_model: str = "Nano Banana Pro", ratio: str = "9:16"):
        """The fixture behaves like Flow on 2026-12-10: Nano Banana 3 in the menu, Pro marked "Leaving Dec 22"."""
        self.set_flow(era="2026-12-10", model={"image": image_model, "video": "Omni 1.1 Flash"},
                      ratio={"image": ratio, "video": "9:16"})

    def test_apply_picks_nano_banana_3(self):
        self.flow_now()
        res = self.apply({"mode": "image", "aspectRatio": "9:16", "modelName": "Nano Banana 3", "quantity": "x1"})
        self.assertEqual(res["notes"], [])
        self.assertEqual(res["changedCount"], 2, "the quantity and the model")
        self.assertEqual(self.open_menus(), 0, "the model menu is closed again")
        st = self.scan()
        self.assertEqual((st["mode"], st["activeModel"], st["aspectRatio"], st["quantity"]),
                         ("image", "Nano Banana 3", "9:16", "x1"))

    def test_pro_is_picked_beside_its_leaving_caption(self):
        self.flow_now(image_model="Nano Banana 3")
        res = self.apply({"mode": "image", "aspectRatio": "9:16", "modelName": "Nano Banana Pro"})
        self.assertEqual(res["notes"], [])
        self.assertEqual(self.scan()["activeModel"], "Nano Banana Pro")

    def test_scan_reads_nano_banana_3_from_the_open_panel(self):
        self.flow_now(image_model="Nano Banana 3")
        st = self.scan()
        self.assertEqual((st["mode"], st["activeModel"], st["aspectRatio"], st["creditCost"]),
                         ("image", "Nano Banana 3", "9:16", 0))

    def test_scan_reads_nano_banana_3_from_the_closed_summary(self):
        # No panel open: the model and the mode come from the summary "🍌 Nano Banana 3 crop_9_16 x2" alone.
        for ratio in ("9:16", "4:5"):          # 4:5 has no icon of its own (crop_portrait), so no ratio to go by
            self.flow_now(image_model="Nano Banana 3", ratio=ratio)
            st = self.scan(open_dropdown=False)
            self.assertEqual((st["mode"], st["activeModel"]), ("image", "Nano Banana 3"), ratio)

    def test_a_newer_ratio_under_pro_now_switches_to_nano_banana_3(self):
        self.flow_now(image_model="Nano Banana Pro")
        res = self.apply({"mode": "image", "aspectRatio": "4:5", "modelName": "Nano Banana 3"})
        self.assertEqual(res["notes"], [])
        self.assertEqual(self.open_menus(), 0)
        st = self.scan()
        self.assertEqual((st["aspectRatio"], st["activeModel"]), ("4:5", "Nano Banana 3"))

    def test_nano_banana_3_keeps_every_newer_ratio(self):
        self.flow_now(image_model="Nano Banana 3")
        for ratio in ("4:5", "21:9", "1:8", "2:3"):
            res = self.apply({"mode": "image", "aspectRatio": ratio, "modelName": "Nano Banana 3"})
            self.assertEqual(res["notes"], [], ratio)
            st = self.scan()
            self.assertEqual((st["aspectRatio"], st["activeModel"]), (ratio, "Nano Banana 3"))

    def test_nano_banana_2_1_is_picked_under_a_newer_ratio(self):
        self.flow_now(image_model="Nano Banana 3", ratio="4:5")
        res = self.apply({"mode": "image", "aspectRatio": "4:5", "modelName": "Nano Banana 2.1"})
        self.assertEqual(res["notes"], [])
        st = self.scan()
        self.assertEqual((st["aspectRatio"], st["activeModel"]), ("4:5", "Nano Banana 2.1"))

    # The user, 2026-12-10: "we will be using 2k with thinking level high" (Nano Banana 3's own groups).
    def test_scan_reads_image_resolution_and_thinking_level(self):
        self.flow_now(image_model="Nano Banana 3")
        self.set_flow(imgRes="1k", thinking="Medium")
        st = self.scan()
        self.assertEqual((st["imageResolution"], st["thinkingLevel"]), ("1k", "Medium"))

    def test_apply_sets_2k_and_high(self):
        self.flow_now(image_model="Nano Banana 3")
        self.set_flow(imgRes="1k", thinking="Low")
        res = self.apply({"mode": "image", "aspectRatio": "9:16", "modelName": "Nano Banana 3",
                          "imageResolution": "2k", "thinkingLevel": "High"})
        self.assertEqual(res["notes"], [])
        self.assertEqual(res["changedCount"], 2)
        self.assertEqual((self.fixture("state()")["imgRes"], self.fixture("state()")["thinking"]), ("2k", "High"))
        st = self.scan()
        self.assertEqual((st["activeModel"], st["imageResolution"], st["thinkingLevel"]), ("Nano Banana 3", "2k", "High"))

    def test_apply_sets_them_right_after_switching_to_nano_banana_3(self):
        # Pro has neither group: they appear only once the model is Nano Banana 3, in the same pass.
        self.flow_now(image_model="Nano Banana Pro")
        self.set_flow(imgRes="1k", thinking="Low")
        res = self.apply({"mode": "image", "aspectRatio": "9:16", "modelName": "Nano Banana 3",
                          "imageResolution": "2k", "thinkingLevel": "High"})
        self.assertEqual(res["notes"], [])
        self.assertEqual(self.open_menus(), 0)
        st = self.scan()
        self.assertEqual((st["activeModel"], st["imageResolution"], st["thinkingLevel"]), ("Nano Banana 3", "2k", "High"))

    def test_apply_says_when_a_model_has_no_such_group(self):
        self.flow_now(image_model="Nano Banana Pro")
        res = self.apply({"mode": "image", "aspectRatio": "9:16", "modelName": "Nano Banana Pro", "imageResolution": "2k"})
        self.assertEqual(len(res["notes"]), 1, res)
        self.assertIn("group 'Image resolution' not present", res["notes"][0])

    def test_under_a_newer_ratio_flow_offers_only_2_1_and_3(self):
        # validate_settings refuses Pro with 4:5 before Flow is touched; this is what Flow's own menu would answer.
        self.flow_now(image_model="Nano Banana 3", ratio="4:5")
        res = self.apply({"mode": "image", "aspectRatio": "4:5", "modelName": "Nano Banana Pro"})
        self.assertEqual(len(res["notes"]), 1, res)
        self.assertIn("not offered (has: Nano Banana 2.1, Nano Banana 3)", res["notes"][0])

    # ---------------------------------------------------------------- Omni 1.2 (Flow on 2026-12-11)
    def flow_omni(self, model: str = "Omni 1.2 Flash", length: int = 15, res: str = "360p", secs: str = "8s", sub: str = "ingredients"):
        """Flow as read live on 2026-12-11: Omni 1.2 Flash with its Length slider (the test project was on 360p, x4, 15 s)."""
        self.set_flow(era="2026-12-11", mode="video", sub=sub, model={"image": "Nano Banana 3", "video": model},
                      len=length, res=res, secs=secs, qty="x4")

    def test_scan_reads_omni_1_2s_length_slider(self):
        self.flow_omni(length=12)
        st = self.scan()
        self.assertEqual((st["mode"], st["subMode"], st["activeModel"], st["seconds"], st["resolution"]),
                         ("video", "ingredients", "Omni 1.2 Flash", "12s", "360p"))
        self.assertEqual(st["creditCost"], 4 * (10 + 2 * 2), "360p x4: 1 credit a second up to 10 s, 2 above")
        self.assertEqual(self.page.evaluate("() => window.__fixture.openOverlays()"), 0, "the scan closes what it opened")

    def test_scan_reads_the_length_from_the_closed_summary(self):
        self.flow_omni(length=13, res="720p")
        st = self.scan(open_dropdown=False)
        self.assertEqual((st["mode"], st["seconds"], st["resolution"]), ("video", "13s", "720p"))

    def test_apply_sets_any_length_on_the_slider(self):
        self.flow_omni(length=15)
        for secs in ("3s", "11s", "12s", "15s", "4s", "10s"):
            res = self.apply({"mode": "video", "subMode": "frames", "modelName": "Omni 1.2 Flash", "seconds": secs,
                              "resolution": "720p", "quantity": "x1"})
            self.assertEqual(res["notes"], [], secs)
            st = self.scan()
            self.assertEqual((st["subMode"], st["seconds"], st["resolution"], st["quantity"]), ("frames", secs, "720p", "x1"), secs)
            self.assertEqual(self.fixture("state()")["len"], int(secs[:-1]))

    def test_apply_leaves_a_length_that_is_already_set(self):
        self.flow_omni(length=12, res="720p")
        res = self.apply({"mode": "video", "subMode": "ingredients", "modelName": "Omni 1.2 Flash", "seconds": "12s", "resolution": "720p"})
        self.assertEqual((res["notes"], res["changedCount"]), ([], 0))

    def test_apply_switches_from_veo_to_omni_1_2_in_one_pass(self):
        # Veo has neither the slider nor "Video resolution": they appear once Omni 1.2 is picked, so in video mode the
        # model goes first.
        self.flow_omni(model="Veo 3.1 - Lite [Lower Priority]", secs="8s", res="360p", length=15)
        res = self.apply({"mode": "video", "subMode": "frames", "modelName": "Omni 1.2 Flash", "seconds": "12s", "resolution": "720p"})
        self.assertEqual(res["notes"], [])
        self.assertEqual(self.open_menus(), 0, "the model menu is closed again")
        st = self.scan()
        self.assertEqual((st["activeModel"], st["subMode"], st["seconds"], st["resolution"]), ("Omni 1.2 Flash", "frames", "12s", "720p"))

    def test_apply_switches_from_omni_1_2_back_to_veo(self):
        self.flow_omni(length=12, secs="4s")
        res = self.apply({"mode": "video", "subMode": "frames", "modelName": "Veo 3.1 - Lite [Lower Priority]", "seconds": "6s"})
        self.assertEqual(res["notes"], [])
        st = self.scan()
        self.assertEqual((st["activeModel"], st["seconds"]), ("Veo 3.1 - Lite [Lower Priority]", "6s"))
        self.assertEqual(self.fixture("state()")["len"], 12, "Omni's own length is left alone")

    def test_apply_switches_image_to_omni_1_2(self):
        self.set_flow(era="2026-12-11", model={"image": "Nano Banana 3", "video": "Veo 3.1 - Lite"}, len=15)
        res = self.apply({"mode": "video", "subMode": "frames", "aspectRatio": "9:16", "modelName": "Omni 1.2 Flash",
                          "seconds": "14s", "resolution": "720p", "quantity": "x1"})
        self.assertEqual(res["notes"], [])
        st = self.scan()
        self.assertEqual((st["mode"], st["activeModel"], st["aspectRatio"], st["seconds"], st["resolution"], st["quantity"]),
                         ("video", "Omni 1.2 Flash", "9:16", "14s", "720p", "x1"))
        self.assertEqual(st["creditCost"], 30 + 4 * 6)

    def test_apply_reports_a_length_the_slider_does_not_have(self):
        self.flow_omni(length=12)
        res = self.apply({"mode": "video", "modelName": "Omni 1.2 Flash", "seconds": "16s"})
        self.assertEqual(len(res["notes"]), 1, res)
        self.assertIn("'16s' not offered for Length", res["notes"][0])
        self.assertIn("3s", res["notes"][0])
        self.assertIn("15s", res["notes"][0])
        self.assertEqual(self.fixture("state()")["len"], 12, "the slider is put back")

    def test_omni_1_1_is_no_longer_in_flows_menu(self):
        # FlowPilot maps the old name to Omni 1.2 before the script runs (settings.canonical_model); Flow's menu alone has no 1.1
        self.flow_omni()
        res = self.apply({"mode": "video", "modelName": "Omni 1.1 Flash"})
        self.assertEqual(len(res["notes"]), 1, res)
        self.assertIn("not offered (has: Omni 1.2 Flash, Veo 3.1 - Lite, Veo 3.1 - Lite [Lower Priority])", res["notes"][0])


if __name__ == "__main__":
    unittest.main()
