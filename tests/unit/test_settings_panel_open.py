"""Opening and closing Flow's settings panel when real clicks do not reach the page.

2026-12-05: right after a FlowPilot restart the hidden Flow window did not paint and Chrome dropped real mouse clicks
on it: set_settings failed with "Flow's settings panel did not open" (SETTINGS_REJECTED, no automatic retry), while
a click from inside the page (element.click()) still opened the panel. open_settings_panel / close_settings_panel
fall back to that script click. Run against tests/unit/fixtures/flow_settings_panel_2026-12-04.html in headless
Chromium (its dropRealClicks switch ignores trusted clicks on the settings button). Skipped without Chromium.
"""
import unittest
from pathlib import Path

from app.engine.settings import PANEL_OPEN_JS, close_settings_panel, open_settings_panel

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "flow_settings_panel_2026-12-04.html"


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


class SettingsPanelOpenClose(unittest.IsolatedAsyncioTestCase):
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

    async def asyncTearDown(self):
        await self.browser.close()
        await self.pw.stop()

    async def panel_open(self) -> bool:
        return bool(await self.page.evaluate(PANEL_OPEN_JS))

    async def test_a_real_click_opens_and_closes_it(self):
        self.assertTrue(await open_settings_panel(self.page, self.log))
        self.assertTrue(await self.panel_open())
        self.assertTrue(await close_settings_panel(self.page, self.log))
        self.assertFalse(await self.panel_open())
        self.assertFalse(any(level == "warn" for level, _ in self.log.lines), self.log.lines)

    async def test_opens_with_a_script_click_when_real_clicks_are_dropped(self):
        await self.page.evaluate("() => window.__fixture.set({dropRealClicks: true})")
        self.assertTrue(await open_settings_panel(self.page, self.log))
        self.assertTrue(await self.panel_open())
        self.assertTrue(any("from inside the page" in m for _, m in self.log.lines), self.log.lines)

    async def test_closes_with_a_script_click_when_real_clicks_are_dropped(self):
        await self.page.evaluate("() => { window.__fixture.openSettings(); window.__fixture.set({dropRealClicks: true}); }")
        self.assertTrue(await self.panel_open())
        self.assertTrue(await close_settings_panel(self.page, self.log))
        self.assertFalse(await self.panel_open())


if __name__ == "__main__":
    unittest.main()
