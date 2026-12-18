"""The Generate page: settings show only what applies, the "@" image references
follow Flow's rules (frames: start, end, then the start is replaced and its
chip greyed out; ingredients: Veo's cap of 3), the image list and the slots.
Needs: server running, Chrome running, the test project archived. Nothing is
generated or typed into Flow."""
import struct
import sys
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import Checks, Dash, api, projects  # noqa: E402

def png(w: int, h: int) -> bytes:
    """A small striped PNG (standard library only)."""
    raw = b"".join(b"\x00" + bytes((x * 7 + y) % 256 for x in range(w) for _ in range(3)) for y in range(h))

    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


STATE = """() => ({
  chips: [...document.querySelectorAll('#g-prompt .mention')].map(c => ({id: c.dataset.id, invalid: c.classList.contains('invalid')})),
  slots: [...document.querySelectorAll('#g-refs .ref-slot')].map(s => { const i = s.querySelector('.box img'); return i ? i.getAttribute('src') : null; }),
  menu: !document.querySelector('.mention-menu').classList.contains('hidden'),
  items: [...document.querySelectorAll('.mention-menu .mention-item b')].map(b => b.textContent),
  text: document.querySelector('#g-prompt').textContent,
})"""


def main():
    c = Checks()
    test, _big, _small = projects()
    if not api("/api/status").get("browserRunning"):
        c.record("Chrome is running (needed to read the project's images)", False)
        return c.finish()
    with Dash(f"#/project/{test}") as d:
        p = d.page
        d.goto("#/generate", 1200)
        p.wait_for_function("document.querySelectorAll('#g-gallery .tile').length > 0", timeout=30000)
        c.record("1. No console/page errors on load", not d.console_errors and not d.page_errors, d.errors())
        p.click("#g-mode [data-v=image]"); p.wait_for_timeout(200)
        ratios = p.eval_on_selector_all("#g-ratio option", "els => els.map(o => o.value)")
        c.record("2. Image: no sub-mode or duration; image ratios offered", not p.query_selector("#g-submode") and not p.query_selector("#g-seconds") and "1:1" in ratios, str(ratios))
        p.click("#g-mode [data-v=video]"); p.wait_for_timeout(200)
        p.click("#g-submode [data-v=frames]"); p.wait_for_timeout(200)
        ratios = p.eval_on_selector_all("#g-ratio option", "els => els.map(o => o.value)")
        c.record("3. Video: frames / ingredients, 9:16 and 16:9 only, a start and an end slot",
                 p.query_selector("#g-submode") is not None and sorted(ratios) == ["16:9", "9:16"]
                 and p.eval_on_selector_all("#g-refs .ref-slot", "els => els.length") == 2, str(ratios))
        media = [m for m in api(f"/api/media-gallery?projectId={test}").get("media", [])
                 if m["type"] == "image" and m.get("state") == "complete" and m["source"] != "upscale" and m.get("title")]
        titles = [m["title"] for m in media]
        uniq = [t for t in titles if titles.count(t) == 1 and not any(o != t and o.startswith(t) for o in titles)]
        shown = p.eval_on_selector_all("#g-gallery .tile", "els => els.length")
        if not c.record("4. The project's images are listed (and 3 have names no other image starts with)", shown > 0 and len(uniq) >= 3, f"{shown} shown, {len(uniq)} distinct"):
            return c.finish()
        a, b, cc = uniq[:3]
        p.click("#g-prompt")
        p.keyboard.type("mail@x ", delay=20)
        c.record("5. '@' right after a letter is plain text (no image list)", not p.evaluate(STATE)["menu"])
        p.keyboard.press("Control+A"); p.keyboard.press("Backspace")
        p.keyboard.type("From @", delay=30)
        st = p.evaluate(STATE)
        c.record("6. '@' after a space opens the project's images", st["menu"] and len(st["items"]) > 0, f"{len(st['items'])} items")
        p.keyboard.type(a, delay=20)
        st = p.evaluate(STATE)
        c.record("7. Typing filters the list by name", st["items"] and st["items"][0] == a and len(st["items"]) < len(titles), str(st["items"][:3]))
        p.keyboard.press("Enter")
        p.keyboard.type("to @", delay=30); p.keyboard.type(b, delay=20); p.keyboard.press("Enter")
        st = p.evaluate(STATE)
        c.record("8. Frames: the 1st reference is the start frame, the 2nd the end frame",
                 len(st["chips"]) == 2 and all(st["slots"]) and not any(x["invalid"] for x in st["chips"]), str(st["slots"]))
        first_start = st["slots"][0]
        p.keyboard.type("then @", delay=30); p.keyboard.type(cc, delay=20); p.keyboard.press("Enter")
        st = p.evaluate(STATE)
        c.record("9. Frames: the 3rd replaces the start frame; the replaced image's chip is greyed out",
                 [x["invalid"] for x in st["chips"]] == [True, False, False] and st["slots"][0] != first_start, str([x["invalid"] for x in st["chips"]]))
        p.keyboard.type(" @", delay=30)
        p.keyboard.press("Escape")
        st = p.evaluate(STATE)
        c.record("10. Escape closes the list and drops the '@'", not st["menu"] and not st["text"].rstrip().endswith("@"), repr(st["text"][-20:]))
        p.click("#g-submode [data-v=ingredients]"); p.wait_for_timeout(300)
        st = p.evaluate(STATE)
        c.record("11. Switching to ingredients keeps the two frames as ingredients", st["slots"].count(None) == 1 and len([s for s in st["slots"] if s]) == 2, str(st["slots"]))
        sec = p.eval_on_selector_all("#g-seconds option", "els => els.map(o => o.value)")
        c.record("12. Veo ingredients only offer 8 s", sec == ["8s"], str(sec))
        p.click("#g-gallery .tile")
        p.wait_for_timeout(300)
        st = p.evaluate(STATE)
        c.record("13. Clicking an image adds it as a reference at the end of the prompt", len(st["chips"]) == 4)
        lay = d.layout_ok()
        c.record("14. No sideways scrolling and nothing prints 'null'", lay["overflow"] <= 0 and not lay["stray"], str(lay))
        # Upload through the page while Flow is in video frames mode (the case that used to fail)
        r = api("/api/set-settings", "POST", {"mode": "video", "subMode": "frames", "modelName": "Veo 3.1 - Lite [Lower Priority]"}, timeout=180)
        api("/api/clear-prompt", "POST", {}, timeout=120)
        if c.record("15. Flow is in video frames mode for the upload", r.get("success") is True, r.get("error") or ""):
            name = f"dash_upload_{int(time.time())}.png"
            before = len(api(f"/api/media-gallery?projectId={test}").get("media", []))
            p.set_input_files("#g-file", files=[{"name": name, "mimeType": "image/png", "buffer": png(180, 320)}])
            try:
                p.wait_for_function("(n) => [...document.querySelectorAll('#g-uploads .upload-card')].some(c => c.textContent.includes(n) && /complete/.test(c.textContent))",
                                    arg=name, timeout=180000)
                done = True
            except Exception:
                done = False
            card = p.evaluate("() => document.querySelector('#g-uploads') && document.querySelector('#g-uploads').innerText")
            c.record("16. An upload from the page completes while Flow is in frames mode", done, (card or "").replace("\n", " | ")[:200])
            p.wait_for_timeout(2500)
            after = len(api(f"/api/media-gallery?projectId={test}").get("media", []))
            listed = p.evaluate("(n) => [...document.querySelectorAll('#g-gallery .tile .title')].some(t => t.textContent === n)", name)
            c.record("17. The uploaded image is on Flow and listed for @", after == before + 1 and listed, f"{before} -> {after}, listed={listed}")
    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
