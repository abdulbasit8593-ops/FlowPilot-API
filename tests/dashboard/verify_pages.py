"""Downloads, Activity, Developer, Settings and Pipeline test pages.
Needs: server running (the Downloads image list needs Chrome)."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import Checks, Dash, api, projects  # noqa: E402


def main():
    c = Checks()
    test, _big, _small = projects()
    browser = bool(api("/api/status").get("browserRunning"))
    with Dash(f"#/project/{test}") as d:
        p = d.page
        # Downloads
        d.goto("#/downloads", 1500)
        if browser:
            p.wait_for_function("document.querySelectorAll('#dl-picker .tile').length > 0", timeout=30000)
            c.record("1. Downloads lists the project's generated images", p.eval_on_selector_all("#dl-picker .tile", "els => els.length") > 0)
            disabled_before = p.is_disabled("#dl-start")
            p.click("#dl-picker .tile")
            p.wait_for_timeout(200)
            c.record("2. Picking an image enables Download selected", disabled_before and not p.is_disabled("#dl-start") and p.query_selector("#dl-picker .tile.selected") is not None)
            # Two images at 4K from the page (free for images), both followed to the end
            p.click("#dl-picker .tile:not(.selected)")
            p.select_option("#dl-quality", "4k"); p.select_option("#dl-conc", "2")
            before = {b["batchId"] for b in api("/api/download-jobs").get("batches", [])}
            p.click("#dl-start")
            new, t0 = None, time.time()
            while time.time() - t0 < 400:
                fresh = [b for b in api("/api/download-jobs").get("batches", []) if b["batchId"] not in before]
                if fresh and fresh[0].get("status") == "done":
                    new = fresh[0]
                    break
                time.sleep(3)
            shown = 0
            if new:
                try:
                    p.wait_for_function("(id) => document.querySelectorAll(`#dl-batches [data-batch=\"${id}\"] .dl-item[data-status=done]`).length === 2",
                                        arg=new["batchId"], timeout=15000)
                except Exception:
                    pass
                shown = p.eval_on_selector_all(f'#dl-batches [data-batch="{new["batchId"]}"] .dl-item[data-status=done]', "els => els.length")
            c.record("2b. 'Download selected' upscales 2 images to 4K at once; the page follows each one to 'done'",
                     bool(new) and (new.get("counts") or {}).get("done") == 2 and shown == 2,
                     f"batch {new and new['batchId']}: {(new or {}).get('counts')}, {shown} shown done")
        batches = api("/api/download-jobs").get("batches", [])
        if batches:
            n_items = p.eval_on_selector_all("#dl-batches .dl-item", "els => els.length")
            c.record("3. Earlier download batches are listed with one row per item", n_items == sum(len(b["items"]) for b in batches), str(n_items))
        lay = d.layout_ok()
        c.record("4. Downloads: no sideways scrolling, nothing prints 'null'", lay["overflow"] <= 0 and not lay["stray"], str(lay))
        # Activity
        d.goto("#/activity", 1500)
        p.wait_for_function("document.querySelectorAll('#flow-hist .run').length > 0 || document.querySelector('#flow-hist .empty')", timeout=10000)
        p.check("#flow-req"); p.wait_for_timeout(300)
        runs = p.eval_on_selector_all("#flow-hist .run", "els => els.length")
        opened = p.eval_on_selector_all("#flow-hist .run .chain", "els => els.length")
        folded = p.eval_on_selector_all("#flow-hist .run .run-path", "els => els.length")
        nodes = p.eval_on_selector_all("#flow-hist .run .node", "els => els.length")
        arrows = p.eval_on_selector_all("#flow-hist .run .arrow", "els => els.length")
        c.record("5. Activity: finished runs fold to one line of steps, open ones are boxes joined by arrows",
                 runs > 0 and opened + folded == runs and arrows == nodes - opened, f"{runs} runs ({folded} folded), {nodes} boxes, {arrows} arrows")
        key = p.evaluate("() => { const r = [...document.querySelectorAll('#flow-hist .run')].find(e => e.querySelector('.run-path')); return r ? r.dataset.key : null; }")
        if key:
            p.click(f'#flow-hist .run[data-key="{key}"] .run-head .btn'); p.wait_for_timeout(300)
            c.record("5b. 'Show steps' draws that run's boxes", p.evaluate("(k) => !!document.querySelector(`#flow-hist .run[data-key=\"${k}\"] .chain .node`)", key))
        p.click("#flow-kinds [data-v=download]"); p.wait_for_timeout(300)
        # the first badge of a run names its kind
        kinds = p.evaluate("() => [...new Set([...document.querySelectorAll('#flow-hist .run .run-head')].map(h => (h.querySelector('.badge') || {}).textContent))]")
        want = ["download"] if api("/api/download-jobs").get("batches") else []
        c.record("6. The Downloads filter shows the download batches and nothing else", kinds == want, f"{kinds} (expected {want})")
        # Developer
        d.goto("#/developer/terminal", 1000)
        api("/api/paths")
        p.wait_for_function("[...document.querySelectorAll('#term-list .act-item')].some(e => e.textContent.includes('/api/paths') || e.textContent.includes('Data paths'))", timeout=8000)
        noisy = p.evaluate("() => [...document.querySelectorAll('#term-list .act-item')].some(e => e.textContent.includes('/api/flow-location') || e.textContent.includes('/api/status'))")
        c.record("7. Terminal lists API calls live, never the dashboard's own polls", not noisy)
        p.fill("#act-filter", "zzzzzz"); p.wait_for_timeout(300)
        c.record("8. The terminal filter narrows to nothing for a nonsense query", "No rows match" in p.inner_text("#term-list"))
        p.fill("#act-filter", ""); p.wait_for_timeout(300)
        p.click("#term-list .act-item .act-row"); p.wait_for_timeout(200)
        c.record("9. Clicking a terminal row opens its details", p.eval_on_selector("#term-list .act-item", "e => e.classList.contains('expanded')"))
        d.goto("#/developer/log", 800)
        c.record("10. The engine log lists lines", p.eval_on_selector_all("#engine-log .log-line", "els => els.length") > 0)
        d.goto("#/developer/tester", 800)
        p.click("#t-send"); p.wait_for_selector("#t-out .json-wrap", timeout=10000)
        c.record("11. The API tester sends a request and shows the answer", '"success": true' in p.inner_text("#t-out"))
        d.goto("#/developer/ws", 1200)
        c.record("12. WebSocket frames are listed", p.eval_on_selector_all("#ws-frames .frame", "els => els.length") > 0)
        # Settings
        d.goto("#/settings", 800)
        p.evaluate("() => { const r = document.querySelector('#tile-h'); r.value = 300; r.dispatchEvent(new Event('input', {bubbles: true})); }")
        p.wait_for_timeout(200)
        w = p.eval_on_selector("#tile-preview .tile", "t => t.getBoundingClientRect().width")
        p.evaluate("() => { const r = document.querySelector('#tile-h'); r.value = 240; r.dispatchEvent(new Event('input', {bubbles: true})); }")
        c.record("13. Settings: the tile slider resizes the preview; the reset stays locked", w >= 298 and p.is_disabled("#st-reset"), f"preview width {w}")
        # Pipeline test
        d.goto("#/test", 1000)
        c.record("14. Pipeline test: the form and the runs list render", p.query_selector("#t-run") is not None and p.query_selector("#t-jobs") is not None)
        lay = d.layout_ok()
        c.record("15. No sideways scrolling and nothing prints 'null'", lay["overflow"] <= 0 and not lay["stray"], str(lay))
        c.record("16. No console/page errors on any page", not d.console_errors and not d.page_errors, d.errors())
    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
