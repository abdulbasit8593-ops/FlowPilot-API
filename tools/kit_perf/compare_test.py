"""Compare (C) with every take playing: start time, sync drift, sound only on the focused pane, shared controls, and
that closing compare frees the videos (DOM count, the browser's memory) and the page stays smooth.
  .venv\\Scripts\\python.exe tools\\kit_perf\\compare_test.py "http://127.0.0.1:8001/kits/sacred-oil#brolls/HIS-12/video/1"
Read-only: it never marks anything."""
import json
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

URL = sys.argv[1]


def browser_mem_mb() -> float:
    """Private memory of the headless test browser and all its child processes (renderer, GPU, media), in MB."""
    ps = ("$all = Get-CimInstance Win32_Process; $ids = @($all | Where-Object { $_.CommandLine -like '*playwright_chromiumdev_profile*' } | "
          "ForEach-Object { $_.ProcessId }); do { $n = $ids.Count; $ids = @($ids + @($all | Where-Object { $ids -contains $_.ParentProcessId } | "
          "ForEach-Object { $_.ProcessId }) | Select-Object -Unique) } while ($ids.Count -gt $n); "
          "($all | Where-Object { $ids -contains $_.ProcessId } | Measure-Object -Property PrivatePageCount -Sum).Sum")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.strip()
    return round(int(out or 0) / 1048576, 1)


STATE = """() => { const vs = [...document.querySelectorAll('#cmp video')]; const c = window.__kit.S.cursor;
  return {open: !document.getElementById('cmp').hidden, n: vs.length, playing: vs.filter(v => !v.paused).length,
          ready: vs.filter(v => v.readyState >= 3).length, t: vs.map(v => +v.currentTime.toFixed(2)), rate: vs.map(v => v.playbackRate),
          unmuted: vs.map((v, i) => !v.muted), active: [...document.querySelectorAll('#cmp .pane')].findIndex(p => p.classList.contains('active')),
          allVideosInPage: document.querySelectorAll('video').length, cursor: c.key}; }"""

DRIFT = """async () => { const vs = [...document.querySelectorAll('#cmp video')]; let worst = 0; const frames = []; let last = performance.now();
  const longs = []; const po = new PerformanceObserver(l => { for (const e of l.getEntries()) longs.push(e.duration); }); po.observe({type: 'longtask'});
  let run = true; (function f(now) { frames.push(now - last); last = now; if (run) requestAnimationFrame(f); })(performance.now());
  for (let i = 0; i < 50; i++) { await new Promise(r => setTimeout(r, 100)); const ts = vs.filter(v => !v.ended).map(v => v.currentTime);
    if (ts.length > 1) worst = Math.max(worst, Math.max(...ts) - Math.min(...ts)); }
  run = false; po.disconnect(); frames.shift(); const s = [...frames].sort((a, b) => a - b);
  return {worstDriftMs: Math.round(worst * 1000), frameP95: +s[Math.floor(s.length * .95)].toFixed(1), worstFrame: Math.round(s[s.length - 1]), longTasks: longs.length}; }"""

SCROLL = """async () => { const sc = document.getElementById('scroller'); const frames = []; let last = performance.now(); const t0 = last;
  const total = Math.min(sc.scrollHeight - sc.clientHeight, 30000);
  await new Promise(res => { function st(now) { frames.push(now - last); last = now; const p = Math.min(1, (now - t0) / 5000); sc.scrollTop = p * total; if (p < 1) requestAnimationFrame(st); else res(); } requestAnimationFrame(st); });
  frames.shift(); const s = [...frames].sort((a, b) => a - b); return {fps: Math.round(1000 / (frames.reduce((a, b) => a + b) / frames.length)), worstFrame: Math.round(s[s.length - 1])}; }"""

with sync_playwright() as p:
    b = p.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
    pg = b.new_page(viewport={"width": 1600, "height": 1000})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(URL)
    pg.wait_for_timeout(2500)
    m0 = browser_mem_mb()
    print("before compare: browser", m0, "MB;", pg.evaluate("document.querySelectorAll('video').length"), "<video> in the page (the inspector's 3)")
    t0 = time.perf_counter()
    pg.keyboard.press("c")
    st = None
    while time.perf_counter() - t0 < 8:
        st = pg.evaluate(STATE)
        if st["n"] and st["playing"] == st["n"]:
            break
        pg.wait_for_timeout(20)
    print(f"compare open: all {st['n']} takes playing after {round((time.perf_counter() - t0) * 1000)} ms; sound on pane {st['unmuted']}; times {st['t']}")
    print("while playing 5 s:", pg.evaluate(DRIFT))
    m1 = browser_mem_mb()
    print("browser while comparing", m1, "MB")
    pg.keyboard.press("Space"); pg.wait_for_timeout(300)
    a = pg.evaluate(STATE); print("Space -> playing", a["playing"], "of", a["n"])
    pg.keyboard.press("l"); pg.wait_for_timeout(300)
    a = pg.evaluate(STATE); print("L (seek +1 s) -> times", a["t"])
    pg.keyboard.press(">"); pg.wait_for_timeout(100)
    a = pg.evaluate(STATE); print("> -> rates", a["rate"])
    pg.keyboard.press("<"); pg.keyboard.press("Space"); pg.wait_for_timeout(300)
    pg.keyboard.press("ArrowRight"); pg.wait_for_timeout(300)
    a = pg.evaluate(STATE); print("Right -> active pane", a["active"], "sound", a["unmuted"], "same", a["n"], "videos, playing", a["playing"])
    pg.evaluate("window.__cmpRefs = [...document.querySelectorAll('#cmp video')]")
    pg.keyboard.press("Escape"); pg.wait_for_timeout(1500)
    rel = pg.evaluate("window.__cmpRefs.map(v => ({src: v.getAttribute('src'), inPage: document.contains(v), ready: v.readyState}))")
    print("closed: compare videos now", rel, "| <video> in the page:", pg.evaluate("document.querySelectorAll('video').length"))
    for i in range(5):
        pg.keyboard.press("c"); pg.wait_for_timeout(1500); pg.keyboard.press("Escape"); pg.wait_for_timeout(500)
    pg.wait_for_timeout(3000)
    m2 = browser_mem_mb()
    print(f"browser memory: before {m0} MB, comparing {m1} MB, after closing (+5 more open/close) {m2} MB")
    print("scroll after closing:", pg.evaluate(SCROLL))
    print("errors:", errs)
    b.close()
