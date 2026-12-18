"""Shared helpers for the headless dashboard checks (Playwright sync API).

Each script opens the dashboard, collects console/page errors, records named
checks, prints PASS/FAIL per check and exits 0 only when every check passed.
The server must be running; browser-dependent checks also need Chrome running
(the server starts it) - see each script's docstring."""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent))

BASE = "http://127.0.0.1:8001"
PAGE = "/"          # the dashboard root
# Chrome probes /favicon.ico on every load; the server has none.
BENIGN_CONSOLE = ("Failed to load resource: the server responded with a status of 404",)
TEST_PROJECT_NAME = "FlowPilot API tests"


def api(path, method="GET", body=None, timeout=60):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read())
        except Exception:
            return {"success": False, "error": f"HTTP {e.code}"}


def projects():
    """(test project id, biggest archived project id, smallest archived project id)."""
    live = [p for p in api("/api/project-list").get("projects", []) if not p.get("deleted")]
    test = next((p["projectId"] for p in live if p.get("name") == TEST_PROJECT_NAME), None)
    ar = sorted(api("/api/archives").get("archives", []), key=lambda a: a.get("generationCount") or 0)
    ids = {p["projectId"] for p in live}
    ar = [a for a in ar if a["projectId"] in ids]
    return test, (ar[-1]["projectId"] if ar else None), (ar[0]["projectId"] if ar else None)


class Checks:
    def __init__(self):
        self.results = []

    def record(self, name, ok, detail=""):
        self.results.append((name, bool(ok), detail))
        print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" -- {detail}" if detail else ""), flush=True)
        return bool(ok)

    def finish(self):
        n = sum(1 for _, ok, _ in self.results if ok)
        print(f"\nTOTAL: {n}/{len(self.results)} checks passed")
        print("OVERALL: " + ("PASS" if n == len(self.results) else "FAIL"))
        return 0 if n == len(self.results) else 1


class Dash:
    """Headless Chrome on the dashboard with console/page error capture."""

    def __init__(self, hash_route="#/overview", width=1500, height=950):
        self.route = hash_route
        self.size = (width, height)
        self.console_errors = []
        self.page_errors = []

    def __enter__(self):
        self._pw = sync_playwright().start()
        try:
            self.browser = self._pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            self.browser = self._pw.chromium.launch(headless=True)
        self.page = self.browser.new_page(viewport={"width": self.size[0], "height": self.size[1]})
        self.page.on("console", lambda m: self.console_errors.append(m.text)
                     if m.type == "error" and not any(b in m.text for b in BENIGN_CONSOLE) else None)
        self.page.on("pageerror", lambda e: self.page_errors.append(str(e)))
        self.page.goto(BASE + PAGE + self.route, wait_until="load", timeout=30000)
        self.page.wait_for_timeout(900)
        self.hide_warmup()
        return self

    def __exit__(self, *a):
        try:
            self.browser.close()
        finally:
            self._pw.stop()

    def goto(self, hash_route, settle_ms=900):
        self.page.evaluate("(h) => { location.hash = h; }", hash_route)
        self.page.wait_for_timeout(settle_ms)
        self.hide_warmup()

    def hide_warmup(self):
        self.page.evaluate("() => { const o = document.getElementById('warmup-overlay'); if (o) o.classList.add('hidden'); }")

    def layout_ok(self):
        """No sideways scrolling, no 'null' / 'undefined' printed on the page."""
        return self.page.evaluate("""() => {
          const m = document.getElementById('main');
          const txt = m.innerText;
          return {overflow: Math.max(document.documentElement.scrollWidth - innerWidth, m.scrollWidth - m.clientWidth),
                  stray: /(^|\\s)(null|undefined|NaN)(\\s|$)/.test(txt)};
        }""")

    def errors(self):
        return f"console={self.console_errors!r} page={self.page_errors!r}"
