"""Open a kit page in headless Chromium (Playwright) and measure it like a user would.
  python measure_page.py URL [SCROLLER_SELECTOR] [--label NAME]
Prints: cold open (new profile) and warm open (reload) - time to the first card and to the visible
thumbnails loaded, DOM nodes, <img>/<video> counts; then a 12 s steady scroll: frame times, long tasks."""
import json
import sys
import time

from playwright.sync_api import sync_playwright

URL = sys.argv[1]
SCROLLER = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("--") else None
CARD = "[data-card], .bshot, .card"
FILTERS = [a.split("=",1)[1] for a in sys.argv if a.startswith("--filter=")]

VISIBLE_DONE = """(sel) => {
  const vh = innerHeight, imgs = [...document.images].filter(i => { const r = i.getBoundingClientRect(); return r.bottom > 0 && r.top < vh && r.width > 0; });
  const cards = document.querySelectorAll(sel).length;
  return {cards, vis: imgs.length, done: imgs.filter(i => i.complete && i.naturalWidth > 0).length};
}"""

STATS = """() => ({nodes: document.getElementsByTagName('*').length, imgs: document.images.length, videos: document.querySelectorAll('video').length})"""

SCROLL = """async ([sel, dur, dist]) => {
  const sc = sel ? document.querySelector(sel) : document.scrollingElement;
  sc.scrollTop = 0; await new Promise(r => setTimeout(r, 400));
  const longs = []; const po = new PerformanceObserver(l => { for (const e of l.getEntries()) longs.push(e.duration); });
  try { po.observe({type: 'longtask', buffered: false}); } catch (e) {}
  const frames = []; let last = performance.now(); const t0 = last; const total = Math.min(sc.scrollHeight - sc.clientHeight, dist);
  await new Promise(res => { function step(now) { frames.push(now - last); last = now; const p = Math.min(1, (now - t0) / dur);
    sc.scrollTop = p * total; if (p < 1) requestAnimationFrame(step); else res(); } requestAnimationFrame(step); });
  po.disconnect(); frames.shift();
  const s = [...frames].sort((a, b) => a - b);
  return {frames: frames.length, fps: Math.round(1000 / (frames.reduce((a, b) => a + b, 0) / frames.length)), p50: +s[s.length >> 1].toFixed(1),
          p95: +s[Math.floor(s.length * 0.95)].toFixed(1), max: Math.round(s[s.length - 1]), over50: frames.filter(f => f > 50).length,
          longTasks: longs.length, longMs: Math.round(longs.reduce((a, b) => a + b, 0)), px: Math.round(total)};
}"""


def open_once(page, label, reload=False):
    t0 = time.perf_counter()
    if reload:
        page.reload(wait_until="commit")
    else:
        page.goto(URL, wait_until="commit")
    first = None
    done_at = None
    while time.perf_counter() - t0 < 60:
        try:
            v = page.evaluate(VISIBLE_DONE, CARD)
        except Exception:
            page.wait_for_timeout(20)
            continue
        el = time.perf_counter() - t0
        if first is None and v["cards"] > 0:
            first = el
        if v["cards"] > 0 and v["vis"] > 0 and v["done"] >= v["vis"]:
            done_at = el
            break
        page.wait_for_timeout(20)
    st = page.evaluate(STATS)
    print(f"[{label}] first card {first and round(first*1000)} ms; visible thumbnails loaded {done_at and round(done_at*1000)} ms; {json.dumps(st)}")


with sync_playwright() as p:
    b = p.chromium.launch(headless="--headed" not in sys.argv, args=["--disable-background-timer-throttling"])
    W, H = [int(x) for x in (next((a.split("=",1)[1] for a in sys.argv if a.startswith("--size=")), "1600x1000")).split("x")]
    ctx = b.new_context(viewport={"width": W, "height": H})
    page = ctx.new_page()
    open_once(page, "cold")
    page.wait_for_timeout(1500)
    open_once(page, "warm", reload=True)
    page.wait_for_timeout(1500)
    r = page.evaluate(SCROLL, [SCROLLER, 12000, 60000])
    print("[scroll 60,000 px in 12 s] " + json.dumps(r))
    # jump far down and time the thumbnails there
    t0 = time.perf_counter()
    page.evaluate("([sel]) => { const sc = sel ? document.querySelector(sel) : document.scrollingElement; sc.scrollTop = sc.scrollHeight * 0.7; }", [SCROLLER])
    while time.perf_counter() - t0 < 60:
        v = page.evaluate(VISIBLE_DONE, CARD)
        if v["vis"] and v["done"] >= v["vis"]:
            break
        page.wait_for_timeout(20)
    print(f"[jump to 70%] visible thumbnails loaded in {round((time.perf_counter()-t0)*1000)} ms ({v})")
    for sel in FILTERS:
        ms = page.evaluate("""async (sel) => { const b = document.querySelector(sel); if (!b) return null; const t = performance.now(); b.click();
            await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))); return Math.round(performance.now() - t); }""", sel)
        print(f"[filter click {sel}] next frame after {ms} ms; nodes now {page.evaluate(STATS)['nodes']}")
    b.close()
