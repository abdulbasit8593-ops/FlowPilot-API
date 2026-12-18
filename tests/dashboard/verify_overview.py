"""The shell and the Overview page. Needs: server running (Chrome optional)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import Checks, Dash, api  # noqa: E402

ROUTES = ["overview", "projects", "project", "generate", "downloads", "test", "activity", "developer", "settings"]


def main():
    c = Checks()
    st = api("/api/status")
    with Dash("#/overview") as d:
        p = d.page
        p.wait_for_function("document.querySelector('#tb-ws').textContent.includes('live')", timeout=10000)
        p.wait_for_selector("#ov-lib .stats", timeout=15000)
        c.record("1. No console/page errors on load", not d.console_errors and not d.page_errors, d.errors())
        routes = p.eval_on_selector_all(".rail-link", "els => els.map(e => e.dataset.route)")
        c.record("2. The rail lists the nine pages in order", routes == ROUTES, str(routes))
        c.record("3. Live connection badge says live", "live" in p.inner_text("#tb-ws"))
        c.record("4. Chrome badge matches /api/status", ("running" in p.inner_text("#tb-browser")) == bool(st.get("browserRunning")), p.inner_text("#tb-browser"))
        stats = p.eval_on_selector_all("#ov-status .stat .k", "els => els.map(e => e.textContent)")
        c.record("5. Status shows Chrome, the two tabs and the queue", stats == ["Chrome", "Generation tab", "Scan tab", "Queued jobs"], str(stats))
        cards = ["#ov-account", "#ov-warmup", "#ov-lib", "#ov-procs", "#ov-recent", "#ov-warn", "#ov-paths", "#ov-since"]
        c.record("6. Account, warm-up, library, running, recent, warnings, paths and session cards", all(p.query_selector(s) for s in cards))
        if st.get("browserRunning") and (st.get("account") or {}).get("signedIn"):
            acct = p.inner_text("#ov-account")
            c.record("7. The account card names the signed-in account and its credits",
                     st["account"]["email"] in acct and "credits" in acct, acct.replace("\n", " | ")[:160])
        else:
            c.record("7. The account card explains what is missing", len(p.inner_text("#ov-account").strip()) > 10)
        rows = p.eval_on_selector_all("#ov-paths .paths-row", "els => els.map(r => ({k: r.dataset.k, open: !!r.querySelector('[title=\"Open folder\"]'), copy: !!r.querySelector('[title=\"Copy path\"]')}))")
        c.record("8. Six data paths; the Chrome profile can be copied but not opened, dataDir can be opened",
                 len(rows) == 6 and any(r["k"] == "chromeProfile" and not r["open"] and r["copy"] for r in rows)
                 and any(r["k"] == "dataDir" and r["open"] for r in rows), str(rows))
        lay = d.layout_ok()
        c.record("9. No sideways scrolling and nothing prints 'null'", lay["overflow"] <= 0 and not lay["stray"], str(lay))
        gap = p.evaluate("() => getComputedStyle(document.querySelector('#main .page')).rowGap")
        sec = p.evaluate("""() => { const s = [...document.querySelectorAll('#main .page > *')].map(e => e.getBoundingClientRect());
            return s.slice(1).map((r, i) => Math.round(r.top - s[i].bottom)); }""")
        c.record("10. Sections are spaced evenly (24px between every block of the page)", gap == "24px" and all(g == 24 for g in sec), f"gap={gap} {sec}")
        d.goto("#/nonsense")
        c.record("11. An unknown route falls back to Overview", p.evaluate("() => document.getElementById('main').dataset.view") == "overview")
        if st.get("browserRunning"):
            w = api("/api/warmup").get("warmup") or {}
            c.record("12. Warm-up badge reflects /api/warmup", p.is_visible("#tb-warmup") and (w.get("state") != "ready" or "up to date" in p.inner_text("#tb-warmup")), p.inner_text("#tb-warmup"))
    with Dash("#/overview", width=760) as d:
        lay = d.layout_ok()
        c.record("13. A narrow window (760px) still has no sideways scrolling", lay["overflow"] <= 0, str(lay))
    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
