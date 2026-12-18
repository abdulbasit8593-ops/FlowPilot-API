"""Flow's asset picker in its MOBILE layout (and the desktop one it replaces in narrow tabs).

2026-12-11: FlowPilot put its three Flow windows (the generation tab and two project lanes) side by side, a third of the
screen each, so every tab was 670 px wide and Flow drew its mobile layout. The "+" menu, a Start / End slot's picker
and the prompt's "@" menu became a full-screen flow-mobile-add-menu instead of the flow-add-menu-popover-content popover
FlowPilot waited for: every @ mention failed with MENTION_NOT_FOUND ("Typing "@" did not open Flow's image menu"),
every start frame and upload with "its media picker did not open", and after three in a row the queue paused
(ui_changed). In that layout "@" also leaves the focus on the page, so the typed name went nowhere; a click on an
entry takes it at once (no "Add to prompt"); the "Upload media" button is an icon with an aria-label.

These tests run the real engine code (app/engine/mentions.py, app/engine/media.py and their scripts) in headless
Chromium against tests/unit/fixtures/flow_add_menu_2026-12-11.html, a stand-in built from the live markup that behaves
like Flow in both layouts (see the comment at its top). Skipped without Chromium.
"""
import os
import tempfile
import unittest
from pathlib import Path

from app.engine.js_assets import js
from app.engine.media import PICKER_OPEN_JS, UPLOAD_BUTTON, _close_upload_picker, _open_upload_picker, select_media_by_name
from app.engine.mentions import MentionError, _type_mention, prompt_state, type_prompt
from app.engine.pagectx import use_page
from app.services.flow_rpc import STORE

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "flow_add_menu_2026-12-11.html"
PROJECT = "FlowPilot API tests"


def _asset(n: int, title: str, sub: str = "Image") -> dict:
    return {"id": f"11111111-2222-4333-8444-{n:012d}", "token": f"ANqvLOtest{n:02d}" + "Q" * 40, "title": title, "sub": sub}


# newest first; the fixture lists the 4 newest before a search, like Flow's "recent" pictures
MUG_1 = _asset(1, "Ceramic mug on wooden table")
MUG_2 = _asset(2, "Ceramic mug on wooden table")
POUCH = _asset(3, "Pouch standing on counter")
STEAM = _asset(4, "Steam rising from coffee mug", "Video")
CAST = _asset(5, "TREVO369_Cast_Grant.jpg")          # older: only a search finds it
SCALP = _asset(6, "TREVO369_Look_Scalp.jpg")
ASSETS = [MUG_1, MUG_2, POUCH, STEAM, CAST, SCALP]


class _Log:
    def __init__(self):
        self.lines = []

    def __call__(self, level, message):
        self.lines.append((level, message))


class _Fixture(unittest.IsolatedAsyncioTestCase):
    layout = "mobile"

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
        self.page = await self.browser.new_page(viewport={"width": 670, "height": 1100})
        await self.page.set_content(FIXTURE.read_text(encoding="utf-8"))
        await self.flow(layout=self.layout, assets=ASSETS, project=PROJECT)
        self.log = _Log()
        # Flow's data feed taught FlowPilot each picture's thumbnail token (the picker shows only that token)
        self._known = []
        with STORE._lock:
            for a in ASSETS:
                if a["id"] not in STORE.tokens_by_media:
                    STORE.tokens_by_media[a["id"]] = [a["token"]]
                    STORE.token_index[a["token"]] = a["id"]
                    self._known.append(a)

    async def asyncTearDown(self):
        with STORE._lock:
            for a in self._known:
                STORE.tokens_by_media.pop(a["id"], None)
                STORE.token_index.pop(a["token"], None)
        await self.browser.close()
        await self.pw.stop()

    async def flow(self, **patch):
        await self.page.evaluate("(p) => window.__fixture.set(p)", patch)

    async def state(self) -> dict:
        return await self.page.evaluate("() => window.__fixture.state()")

    async def picker_open(self) -> bool:
        return bool(await self.page.evaluate(PICKER_OPEN_JS))

    async def click(self, selector: str):
        await self.page.locator(selector).first.click()


class MobilePickerScripts(_Fixture):
    async def test_the_picker_counts_as_open_in_both_layouts(self):
        self.assertFalse(await self.picker_open())
        await self.click("#plus")
        self.assertTrue(await self.picker_open(), "the mobile panel (flow-mobile-add-menu) is the picker")
        await self.page.keyboard.press("Escape")
        self.assertFalse(await self.picker_open())
        await self.flow(layout="desktop")
        await self.click("#plus")
        self.assertTrue(await self.picker_open(), "the desktop popover still counts")

    async def test_menu_state_reports_the_mobile_layout_without_focus(self):
        await self.page.locator("div.ProseMirror").click()
        await self.page.keyboard.type("A man @")
        st = await self.page.evaluate(js("mention_menu"), {"action": "state"})
        self.assertTrue(st["open"])
        self.assertTrue(st["mobile"])
        self.assertFalse(st["focused"], "Flow's mobile @ menu leaves the focus on the page")
        self.assertEqual(st["activeIndex"], -1, "nothing is highlighted")
        self.assertEqual(st["count"], 4, "before a search only the recent pictures are listed")
        box = await self.page.evaluate_handle(js("mention_menu"), {"action": "input"})
        self.assertIsNotNone(box.as_element())

    async def test_find_prefers_the_media_identity_over_a_shared_title(self):
        await self.click("#plus")
        found = await self.page.evaluate(js("mention_menu"), {
            "action": "find", "cands": [MUG_2["id"], MUG_2["token"]], "name": MUG_2["title"]})
        self.assertEqual(found["index"], 1)
        self.assertEqual(found["by"], "id")
        self.assertEqual(found["sameTitle"], 2)

    async def test_close_popovers_closes_the_mobile_panel(self):
        await self.click("#plus")
        self.assertTrue(await self.page.evaluate("() => window.__fixture.menuOpen()"))
        await self.page.evaluate(js("close_popovers"))
        self.assertFalse(await self.page.evaluate("() => window.__fixture.menuOpen()"),
                         "its Close button closes it (it has no backdrop and ignores a scripted Escape)")

    async def test_the_upload_button_is_found_in_both_layouts(self):
        await self.click("#plus")
        self.assertEqual(await self.page.locator(UPLOAD_BUTTON).count(), 1, "the mobile icon-only button")
        await self.page.keyboard.press("Escape")
        await self.flow(layout="desktop")
        await self.click("#plus")
        self.assertEqual(await self.page.locator(UPLOAD_BUTTON).count(), 1, "the desktop labelled button")


class MentionsInTheMobileMenu(_Fixture):
    async def test_an_older_picture_is_searched_for_and_taken_by_its_id(self):
        r = await type_prompt(self.page, f"A man like @[{CAST['title']}]({CAST['id']}) in an office.", self.log)
        self.assertTrue(r["ok"], r)
        self.assertEqual([m["mediaId"] for m in r["mentions"]], [CAST["id"]])
        st = await self.state()
        self.assertEqual([a["id"] for a in st["ingredients"]], [CAST["id"]])
        self.assertIsNone(st["menu"], "the menu closed")
        self.assertEqual(r["text"].replace(" ", " "), f"A man like {CAST['title']} in an office.")

    async def test_two_mentions_in_one_prompt(self):
        prompt = f"@[{CAST['title']}]({CAST['id']}) looks at @[{SCALP['title']}]({SCALP['id']}) closely."
        r = await type_prompt(self.page, prompt, self.log)
        self.assertTrue(r["ok"], r)
        self.assertEqual([m["mediaId"] for m in r["mentions"]], [CAST["id"], SCALP["id"]])
        st = await self.state()
        self.assertEqual([a["id"] for a in st["ingredients"]], [CAST["id"], SCALP["id"]])

    async def test_the_right_one_of_two_pictures_with_one_title(self):
        r = await type_prompt(self.page, f"The mug @[{MUG_2['title']}]({MUG_2['id']}) on a desk.", self.log)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["mentions"][0]["mediaId"], MUG_2["id"])

    async def test_a_name_flow_does_not_have_fails_and_takes_the_at_back(self):
        await self.page.locator("div.ProseMirror").click()
        await self.page.keyboard.type("A man like ")
        with self.assertRaises(MentionError) as cm:
            await _type_mention(self.page, {"name": "Nobody_here.jpg", "mediaId": None}, self.log)
        self.assertIn("No image called", str(cm.exception))
        self.assertFalse(await self.picker_open())
        st = await prompt_state(self.page)
        self.assertNotIn("@", st["text"])
        self.assertFalse(st["mentions"])


class MentionsInTheDesktopMenu(_Fixture):
    layout = "desktop"

    async def test_the_highlighted_entry_is_taken_with_enter(self):
        r = await type_prompt(self.page, f"A man like @[{CAST['title']}]({CAST['id']}).", self.log)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["mentions"][0]["mediaId"], CAST["id"])
        self.assertEqual(r["mentions"][0]["via"], "enter")

    async def test_another_entry_is_clicked_and_added_to_the_prompt(self):
        r = await type_prompt(self.page, f"The mug @[{MUG_2['title']}]({MUG_2['id']}).", self.log)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["mentions"][0]["mediaId"], MUG_2["id"])
        self.assertEqual(r["mentions"][0]["via"], "click + add")


class PicksAndUploads(_Fixture):
    async def pick(self, asset: dict, role: str) -> dict:
        with use_page(self.page):
            return await select_media_by_name(asset["title"], role, asset["id"], self.log, title=asset["title"],
                                              project_name=PROJECT)

    async def test_a_start_frame_from_the_mobile_picker(self):
        await self.flow(mode="frames")
        r = await self.pick(CAST, "start")
        self.assertTrue(r["ok"], (r, self.log.lines))
        st = await self.state()
        self.assertEqual((st["frames"]["start"] or {}).get("id"), CAST["id"])
        self.assertFalse(await self.picker_open())

    async def test_an_ingredient_by_media_id_among_shared_titles(self):
        r = await self.pick(MUG_2, "add")
        self.assertTrue(r["ok"], (r, self.log.lines))
        st = await self.state()
        self.assertEqual([a["id"] for a in st["ingredients"]], [MUG_2["id"]])

    async def test_a_start_frame_from_the_desktop_picker(self):
        await self.flow(layout="desktop", mode="frames")
        r = await self.pick(SCALP, "start")
        self.assertTrue(r["ok"], (r, self.log.lines))
        st = await self.state()
        self.assertEqual((st["frames"]["start"] or {}).get("id"), SCALP["id"])

    async def _upload_through(self, opened_via: str):
        opened = await _open_upload_picker(self.page, self.log)
        self.assertTrue(opened["ok"], opened)
        self.assertEqual(opened["via"], opened_via)
        fd, path = tempfile.mkstemp(suffix=".png", prefix="TREVO369_Test_")
        os.close(fd)
        try:
            button = self.page.locator(UPLOAD_BUTTON).first
            async with self.page.expect_file_chooser(timeout=5000) as fc:
                await button.click()
            await (await fc.value).set_files(path)
        finally:
            os.unlink(path)
        await _close_upload_picker(self.page, opened)
        self.assertFalse(await self.picker_open())
        st = await self.state()
        self.assertEqual(st["uploads"], [Path(path).name])
        return st

    async def test_an_upload_through_the_mobile_add_menu(self):
        await self._upload_through("add menu")

    async def test_an_upload_through_the_add_menu_in_frames_mode(self):
        await self.flow(mode="frames")         # live 2026-12-11: frames mode keeps the "+" too
        await self._upload_through("add menu")

    async def test_an_upload_through_the_at_menu_when_both_frames_are_set_and_there_is_no_plus(self):
        await self.flow(mode="frames")
        self.assertTrue((await self.pick(MUG_1, "start"))["ok"])
        self.assertTrue((await self.pick(POUCH, "end"))["ok"])
        await self.flow(plus=False)
        await self.page.locator("div.ProseMirror").click()
        await self.page.keyboard.type("Two frames")
        st = await self._upload_through("@ menu")
        self.assertEqual(st["frames"]["start"]["id"], MUG_1["id"], "nothing was picked")
        self.assertEqual((await prompt_state(self.page))["text"], "Two frames", "the @ was taken back")


if __name__ == "__main__":
    unittest.main()
