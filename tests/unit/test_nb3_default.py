"""Nano Banana 3 as FlowPilot's default image model, made at 2k / Thinking level High (2026-12-11).

The user, 2026-12-10: "we will be nano banana 3 from now on and we will be using 2k with thinking level high".
The spec tests are in test_settings_models.py (ImageOptions, NanoBanana3IsTheDefault), test_settings_panel_js.py,
test_flow_safety.py, test_kit.py and test_ugc_kit.py. These add:
  - the refusals before Flow is touched (a model without the group, a value Flow does not offer);
  - set_settings itself against the copy of Flow's panel (tests/unit/fixtures/flow_settings_panel_2026-12-04.html,
    era "2026-12-10"): Nano Banana 3 gets 2k / High also when no model is asked and Flow shows it, and when Nano Banana
    Pro's daily cap sends a Pro item as Nano Banana 3 (the dispatcher changes only modelName). Skipped without Chromium.
  .venv\\Scripts\\python.exe -m unittest tests.unit.test_nb3_default
"""
import unittest
from pathlib import Path

import app.engine.flow_state as FS
import app.engine.health as H
import app.engine.settings as S
from app.engine.settings import validate_settings

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "flow_settings_panel_2026-12-04.html"


class Refusals(unittest.TestCase):
    def test_a_model_without_the_group_is_refused_offline(self):
        r = validate_settings({"mode": "image", "modelName": "Nano Banana Pro", "imageResolution": "2k"})
        self.assertFalse(r["valid"])
        self.assertIn("only with Nano Banana 3", r["errors"]["imageResolution"])
        r = validate_settings({"mode": "image", "modelName": "Nano Banana 2 Lite", "thinkingLevel": "High"})
        self.assertFalse(r["valid"])
        self.assertIn("Nano Banana 3 and Nano Banana 2.1", r["errors"]["thinkingLevel"])

    def test_2_1_has_a_thinking_level_and_no_model_is_fine(self):
        self.assertTrue(validate_settings({"mode": "image", "modelName": "Nano Banana 2.1", "thinkingLevel": "Low"})["valid"])
        self.assertFalse(validate_settings({"mode": "image", "modelName": "Nano Banana 2.1", "imageResolution": "1k"})["valid"])
        r = validate_settings({"mode": "image", "imageResolution": "1K", "thinkingLevel": "MEDIUM"})
        self.assertTrue(r["valid"], r)
        self.assertEqual((r["normalized"]["imageResolution"], r["normalized"]["thinkingLevel"]), ("1k", "Medium"))

    def test_a_raw_video_item_ignores_them_with_a_warning(self):
        from app.mcp.server import _infer_settings
        settings, _refs, warnings, errs = _infer_settings({"prompt": "x", "mode": "video", "seconds": 8, "image_resolution": "2k"}, {}, {})
        self.assertEqual(errs, [])
        self.assertNotIn("imageResolution", settings)
        self.assertTrue(any("image_resolution" in w for w in warnings), warnings)

    def test_defaults_for_every_item_do_not_break_videos(self):
        from app.mcp.server import _infer_settings
        settings, _refs, warnings, errs = _infer_settings({"prompt": "x", "mode": "video", "seconds": 8},
                                                          {"image_resolution": "1k"}, {})
        self.assertEqual((errs, warnings), ([], []))
        self.assertNotIn("imageResolution", settings)
        img, _r, _w, errs = _infer_settings({"prompt": "x", "mode": "image"}, {"image_resolution": "1k"}, {})
        self.assertEqual(errs, [])
        self.assertEqual((img["modelName"], img["imageResolution"], img["thinkingLevel"]), ("Nano Banana 3", "1k", "High"))
        # a batch default does not break a Pro item in the same batch; the Pro item's own value is refused
        pro, _r, _w, errs = _infer_settings({"prompt": "x", "model": "Nano Banana Pro"}, {"image_resolution": "1k"}, {})
        self.assertEqual(errs, [])
        self.assertNotIn("imageResolution", pro)
        _s, _r, _w, errs = _infer_settings({"prompt": "x", "model": "Nano Banana Pro", "image_resolution": "1k"}, {}, {})
        self.assertEqual(errs[0]["code"], "INVALID_SETTINGS")
        self.assertIn("only with Nano Banana 3", errs[0]["msg"] if "msg" in errs[0] else str(errs[0]))


class _Log:
    def __init__(self):
        self.lines = []

    def __call__(self, level, message):
        self.lines.append((level, message))

    def info(self, message):
        self("info", message)

    def warn(self, message):
        self("warn", message)

    def success(self, message):
        self("success", message)

    def error(self, message):
        self("error", message)


class SetSettingsOnFlowsPanel(unittest.IsolatedAsyncioTestCase):
    """app.engine.settings.set_settings end to end on the fixture: read, apply, read back, compare."""

    async def asyncSetUp(self):
        try:
            from playwright.async_api import async_playwright
            self.pw = await async_playwright().start()
        except Exception as err:  # pragma: no cover - depends on the machine
            raise unittest.SkipTest(f"Playwright is not available: {err}")
        try:
            self.browser = await self.pw.chromium.launch(headless=True)
        except Exception as err:  # pragma: no cover
            await self.pw.stop()
            raise unittest.SkipTest(f"Chromium could not start: {err}")
        self.page = await self.browser.new_page()
        await self.page.set_content(FIXTURE.read_text(encoding="utf-8"))
        self.log = _Log()
        page = self.page

        async def editor_ok(_page, _log, timeout_s=35.0):
            return {"ok": True}

        async def no_refresh(_log):
            return page

        async def no_shot(*_a, **_k):
            return None
        saved = (S.current_page, FS.current_page, FS.refresh_active_page, H.ensure_editor, S.capture_failure)
        S.current_page = FS.current_page = lambda: page
        FS.refresh_active_page, H.ensure_editor, S.capture_failure = no_refresh, editor_ok, no_shot

        def restore():
            S.current_page, FS.current_page, FS.refresh_active_page, H.ensure_editor, S.capture_failure = saved
        self.addCleanup(restore)

    async def asyncTearDown(self):
        await self.browser.close()
        await self.pw.stop()

    async def flow(self, **patch):
        """Flow as on 2026-12-10 (Nano Banana 3 in the menu), with these picks."""
        base = {"era": "2026-12-10", "model": {"image": "Nano Banana Pro", "video": "Omni 1.1 Flash"},
                "ratio": {"image": "9:16", "video": "9:16"}}
        await self.page.evaluate("(p) => window.__fixture.set(p)", {**base, **patch})

    async def shown(self) -> dict:
        st = await self.page.evaluate("() => window.__fixture.state()")
        return {"model": st["model"]["image"], "imgRes": st["imgRes"], "thinking": st["thinking"], "open": st["open"]}

    async def test_nano_banana_3_gets_2k_and_high(self):
        await self.flow(imgRes="1k", thinking="Low")
        r = await S.set_settings({"mode": "image", "modelName": "Nano Banana 3", "aspectRatio": "9:16", "quantity": "x1"}, self.log)
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["state"]["imageResolution"], r["state"]["thinkingLevel"]), ("2k", "High"))
        self.assertEqual(await self.shown(), {"model": "Nano Banana 3", "imgRes": "2k", "thinking": "High", "open": False})

    async def test_a_pro_item_sent_as_nano_banana_3_after_pros_cap(self):
        # the dispatcher's switch: the Pro item's settings with modelName changed, nothing else
        await self.flow(imgRes="1k", thinking="Medium")
        r = await S.set_settings({"mode": "image", "quantity": "x2", "aspectRatio": "9:16", "modelName": "Nano Banana 3"}, self.log)
        self.assertTrue(r["ok"], r)
        self.assertEqual(await self.shown(), {"model": "Nano Banana 3", "imgRes": "2k", "thinking": "High", "open": False})

    async def test_flow_showing_nano_banana_3_counts_when_no_model_is_asked(self):
        await self.flow(model={"image": "Nano Banana 3", "video": "Omni 1.1 Flash"}, imgRes="1k", thinking="Low")
        r = await S.set_settings({"mode": "image", "aspectRatio": "9:16"}, self.log)
        self.assertTrue(r["ok"], r)
        self.assertEqual(await self.shown(), {"model": "Nano Banana 3", "imgRes": "2k", "thinking": "High", "open": False})

    async def test_already_2k_and_high_changes_nothing(self):
        await self.flow(model={"image": "Nano Banana 3", "video": "Omni 1.1 Flash"})
        r = await S.set_settings({"mode": "image", "modelName": "Nano Banana 3", "aspectRatio": "9:16"}, self.log)
        self.assertTrue(r["ok"], r)
        self.assertFalse(r["changed"])

    async def test_a_callers_own_values_stay(self):
        await self.flow()
        r = await S.set_settings({"mode": "image", "modelName": "Nano Banana 3", "imageResolution": "1K", "thinkingLevel": "medium"}, self.log)
        self.assertTrue(r["ok"], r)
        self.assertEqual(await self.shown(), {"model": "Nano Banana 3", "imgRes": "1k", "thinking": "Medium", "open": False})

    async def test_pro_is_left_without_them(self):
        await self.flow(model={"image": "Nano Banana 3", "video": "Omni 1.1 Flash"}, imgRes="1k", thinking="Low")
        r = await S.set_settings({"mode": "image", "modelName": "Nano Banana Pro", "aspectRatio": "9:16"}, self.log)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r.get("notes") or [], [])
        self.assertEqual((await self.shown())["model"], "Nano Banana Pro")

    async def test_pro_with_an_image_resolution_is_refused_before_flow_is_touched(self):
        await self.flow()
        r = await S.set_settings({"mode": "image", "modelName": "Nano Banana Pro", "imageResolution": "2k"}, self.log)
        self.assertFalse(r["ok"])
        self.assertIn("only with Nano Banana 3", r["error"])
        self.assertEqual((await self.shown())["model"], "Nano Banana Pro")


if __name__ == "__main__":
    unittest.main()
