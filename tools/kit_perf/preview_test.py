from playwright.sync_api import sync_playwright
JS = """async () => {
  const S = window.__kit.S;
  const vids = () => [...document.querySelectorAll('#stage video')];
  const out = [];
  for (let i = 0; i < 12; i++) {
    const t0 = performance.now();
    document.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', code: 'ArrowDown', bubbles: true}));
    let ms = null;
    while (performance.now() - t0 < 3000) {
      const v = vids().find(v => !v.hidden);
      const img = document.getElementById('still');
      if (v && v.readyState >= 2) { ms = performance.now() - t0; break; }
      if (!img.hidden && img.complete && img.naturalWidth) { ms = performance.now() - t0; break; }
      await new Promise(r => setTimeout(r, 5));
    }
    out.push([S.cursor.key.split('/')[1], Math.round(ms)]);
    await new Promise(r => setTimeout(r, 700));
  }
  return out;
}"""
with sync_playwright() as p:
    b = p.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
    pg = b.new_page(viewport={"width": 1600, "height": 1000})
    pg.goto("http://127.0.0.1:8001/kits/sacred-oil#brolls/LIV-2/video/1"); pg.wait_for_timeout(1500)
    print("ms from ArrowDown to the take's first frame on screen (video part):", pg.evaluate(JS))
    pg.goto("http://127.0.0.1:8001/kits/sacred-oil#brolls/LIV-2/frame/1"); pg.wait_for_timeout(1500)
    print("same on the start-frame part (pictures):", pg.evaluate(JS))
    b.close()
