"""The Projects page. Needs: server running (Chrome optional)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import Checks, Dash, api, projects  # noqa: E402


def main():
    c = Checks()
    live = [p for p in api("/api/project-list").get("projects", []) if not p.get("deleted")]
    archives = {a["projectId"]: a for a in api("/api/archives").get("archives", [])}
    test, big, _small = projects()
    with Dash("#/projects") as d:
        p = d.page
        p.wait_for_function(f"document.querySelectorAll('#projects-grid .project-card').length === {len(live)}", timeout=25000)
        c.record("1. No console/page errors on load", not d.console_errors and not d.page_errors, d.errors())
        c.record("2. One card per project of the signed-in account", p.eval_on_selector_all("#projects-grid .project-card", "els => els.length") == len(live), str(len(live)))
        card = p.query_selector(f".project-card[data-pid='{big}']") if big else None
        txt = card.inner_text().replace("\n", " | ") if card else ""
        a = archives.get(big, {})
        c.record("3. An archived project's card shows its local file count and PRJ id", "archived" in txt and f"{a.get('mediaOnDisk')} local" in txt and "PRJ-" in txt, txt[:200])
        never = next((x for x in live if x["projectId"] not in archives), None)
        if never:
            nv = p.query_selector(f".project-card[data-pid='{never['projectId']}']")
            c.record("4. A never-archived project says 'not archived'", nv is not None and "not archived" in nv.inner_text())
        else:
            c.record("4. A never-archived project says 'not archived'", True, "every project is archived")
        p.select_option("#pj-filter", "archived")
        p.wait_for_timeout(300)
        n = p.eval_on_selector_all("#projects-grid .project-card", "els => els.length")
        want = sum(1 for x in live if x["projectId"] in archives)
        c.record("5. Filter 'Archived' shows exactly the archived projects", n == want, f"{n} vs {want}")
        p.select_option("#pj-filter", "all")
        p.fill("#pj-search", (test or big)[:8])
        p.wait_for_timeout(300)
        shown = p.eval_on_selector_all("#projects-grid .project-card", "els => els.map(e => e.dataset.pid)")
        c.record("6. Searching an id narrows to that card, and the count badge follows", shown == [test or big] and p.inner_text("#pj-count").startswith("1"), str(shown))
        p.fill("#pj-search", "zzzz-no-such-project")
        p.wait_for_timeout(300)
        c.record("7. A search with no match says so", "No project matches" in p.inner_text("#projects-grid"))
        p.fill("#pj-search", "")
        p.wait_for_timeout(300)
        covers = p.evaluate("""() => [...document.querySelectorAll('.project-cover')].slice(0, 12).map(cv => {
            const r = cv.getBoundingClientRect(); return Math.round(100 * r.width / r.height) / 100; })""")
        c.record("8. Covers are all 16:9", all(abs(x - 16 / 9) < 0.03 for x in covers), str(covers[:6]))
        lay = d.layout_ok()
        c.record("9. No sideways scrolling and nothing prints 'null'", lay["overflow"] <= 0 and not lay["stray"], str(lay))
        p.click(f".project-card[data-pid='{test or big}'] .project-name")
        p.wait_for_timeout(800)
        c.record("10. Clicking a card opens that project's page", p.evaluate("() => location.hash") == f"#/project/{test or big}")
    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
