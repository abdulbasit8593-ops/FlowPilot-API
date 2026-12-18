"""The Project page, the inspector and the viewer. Needs: server running (Chrome optional;
the Flow check notice needs it)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import Checks, Dash, api, projects  # noqa: E402

CAP = 60
SECTIONS = ["Identity", "Source", "Generation", "References", "Raw data"]


def main():
    c = Checks()
    _test, big, _small = projects()
    total = len(api(f"/api/archive-manifest?projectId={big}")["manifest"]["generations"])
    with Dash(f"#/project/{big}") as d:
        p = d.page
        p.wait_for_function(f"document.querySelectorAll('#gen-list .gen-row:not([hidden])').length === {min(CAP, total)}", timeout=25000)
        c.record("1. No console/page errors on load", not d.console_errors and not d.page_errors, d.errors())
        head = p.inner_text("#project-head")
        stats = p.inner_text("#project-stats").replace("\n", " ")
        c.record("2. Header shows the project, its PRJ id and where the data comes from", "PRJ-" in head and "Local manifest from" in head, head[:160])
        c.record("3. The generation count is shown", f"{total} generations" in stats, stats)
        if total > CAP:
            p.click("#show-more")
            p.wait_for_timeout(500)
            c.record("4. Show more adds the next rows", p.eval_on_selector_all("#gen-list .gen-row:not([hidden])", "els => els.length") == min(2 * CAP, total))
        else:
            c.record("4. Show more adds the next rows", p.is_hidden("#show-more"), "fewer rows than one page")
        first_uid = p.get_attribute("#gen-list .gen-row", "data-uid")
        p.fill("#gen-search", first_uid)
        p.wait_for_timeout(300)
        c.record("5. Search by GEN id narrows to one row", p.eval_on_selector_all("#gen-list .gen-row:not([hidden])", "els => els.length") == 1)
        p.fill("#gen-search", "")
        p.wait_for_timeout(400)
        shapes = p.evaluate("""() => [...document.querySelectorAll('#gen-list .tile img')].filter(i => i.naturalWidth).slice(0, 20).map(i => {
            const r = i.closest('.tile').getBoundingClientRect();
            return Math.abs(r.width / r.height - i.naturalWidth / i.naturalHeight) < 0.03; })""")
        c.record("6. Every tile has its picture's real shape", shapes and all(shapes), f"{sum(shapes)}/{len(shapes)}")
        # selection for bulk downloads
        p.hover("#gen-list .tile:not(.failed)")
        p.click("#gen-list .tile:not(.failed) .tile-check")
        p.wait_for_timeout(200)
        c.record("7. Selecting a tile shows the bulk download bar", p.is_visible("#sel-bar") and p.inner_text("#sel-count").startswith("1 selected"), p.inner_text("#sel-count"))
        p.click("#sel-bar >> text=Clear")
        p.wait_for_timeout(200)
        c.record("8. Clear empties the selection", p.is_hidden("#sel-bar") and not p.query_selector("#gen-list .tile.selected"))
        # inspector
        inspects = []
        p.on("request", lambda r: inspects.append(r.url) if "/api/inspect/generation" in r.url else None)
        p.click("#gen-list .gen-row .gen-uid")
        p.wait_for_selector("#side:not(.hidden) .side-sec", timeout=10000)
        p.wait_for_timeout(400)
        titles = p.eval_on_selector_all("#side .side-sec > .card-title", "els => els.map(e => e.textContent)")
        c.record("9. A row's id opens the inspector with its five sections", titles == SECTIONS and len(inspects) == 1, f"{titles} requests={len(inspects)}")
        p.click("#side .tabs .tab[data-k=registry]")
        c.record("10. The raw tabs show the registry record", "stableIds" in p.inner_text("#side .side-sec:last-child"))
        p.keyboard.press("Escape")
        p.wait_for_timeout(200)
        c.record("11. Escape closes the inspector", p.is_hidden("#side"))
        # viewer
        tile = p.query_selector("#gen-list .tile:has(.badge.ok)")
        if tile:
            tile.click()
            p.wait_for_selector("#viewer:not(.hidden) .viewer-media", timeout=10000)
            src = p.get_attribute("#viewer .viewer-media", "src") or ""
            pos1 = p.inner_text("#viewer .viewer-pos")
            c.record("12. A local tile opens in the viewer, served from disk", "/api/clip?name=" in src and "served from disk" in p.inner_text("#viewer .viewer-src"), pos1)
            p.keyboard.press("ArrowRight"); p.wait_for_timeout(300)
            pos2 = p.inner_text("#viewer .viewer-pos")
            p.keyboard.press("Escape"); p.wait_for_timeout(200)
            c.record("13. Arrow keys move through the files; Escape closes the viewer", pos2 != pos1 and p.is_hidden("#viewer"), f"{pos1} -> {pos2}")
        else:
            c.record("12. A local tile opens in the viewer", False, "no LOCAL tile on the page")
        lay = d.layout_ok()
        c.record("14. No sideways scrolling and nothing prints 'null'", lay["overflow"] <= 0 and not lay["stray"], str(lay))
    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
