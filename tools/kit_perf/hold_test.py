from playwright.sync_api import sync_playwright
JS = """async () => {
  const frames = []; let last = performance.now(), run = true;
  const longs = []; const po = new PerformanceObserver(l => { for (const e of l.getEntries()) longs.push(e.duration); }); po.observe({type: 'longtask'});
  (function f(now) { frames.push(now - last); last = now; if (run) requestAnimationFrame(f); })(performance.now());
  for (let i = 0; i < 60; i++) {           // ArrowDown held: 60 repeats, 33 ms apart (Windows key repeat)
    document.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', code: 'ArrowDown', repeat: i > 0, bubbles: true}));
    await new Promise(r => setTimeout(r, 33));
  }
  await new Promise(r => setTimeout(r, 400)); run = false; po.disconnect();
  frames.shift(); const s = [...frames].sort((a, b) => a - b);
  return {moved_to: window.__kit.S.cursor.key, frames: frames.length, p95: +s[Math.floor(s.length * .95)].toFixed(1), max: Math.round(s[s.length - 1]), over50: frames.filter(x => x > 50).length,
          longTasks: longs.length, nodes: document.getElementsByTagName('*').length};
}"""
with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    pg = b.new_page(viewport={"width": 1600, "height": 1000})
    pg.goto("http://127.0.0.1:8001/kits/sacred-oil#brolls/H1-1/video/1"); pg.wait_for_timeout(1500)
    print("hold ArrowDown 2 s:", pg.evaluate(JS))
    b.close()
