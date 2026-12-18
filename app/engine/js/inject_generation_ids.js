(mapping) => {
  // Stamp a visible uid badge onto each generation row on the real Flow page,
  // and keep them stamped as the virtualised grid renders new rows on scroll.
  // `mapping` is { clipId: uid } over editIds / tileIds / mediaNames.
  //
  // Angular rewrite (2026-09): rows are .batch-container inside the CDK
  // viewport; tiles no longer carry data-tile-id, so rows are matched by the
  // media id on their tile images (or the CDN asset token for videos).
  const w = window;
  w.__flowpilotGenMap = Object.assign(w.__flowpilotGenMap || {}, mapping || {});
  const map = w.__flowpilotGenMap;

  const assetToken = (src) => {
    if (!src) return null;
    let m = src.match(/\/asb\/([A-Za-z0-9_\-]+)/);
    if (m) return m[1];
    m = src.match(/\/image\/([0-9a-fA-F-]{36})/);
    return m ? m[1] : null;
  };

  const host = () =>
    document.querySelector("cdk-virtual-scroll-viewport.tiles-container") ||
    document.querySelector("cdk-virtual-scroll-viewport") ||
    document.querySelector(".virtual-scroll-container");

  function stampAll() {
    const root = host();
    if (!root) return 0;
    let n = 0;
    for (const row of Array.from(root.querySelectorAll(".batch-container"))) {
      let uid = null;
      for (const img of Array.from(row.querySelectorAll("flow-grid-tile-container img"))) {
        const key = img.getAttribute("data-media-id") || assetToken(img.getAttribute("src"));
        if (key && map[key]) { uid = map[key]; break; }
      }
      if (!uid) {
        // CDK recycles row elements: a badge left from a previous binding
        // would label the wrong generation.
        const stale = row.querySelector(":scope > .flowpilot-gen-badge");
        if (stale) stale.remove();
        continue;
      }
      let badge = row.querySelector(":scope > .flowpilot-gen-badge");
      if (!badge) {
        badge = document.createElement("div");
        badge.className = "flowpilot-gen-badge";
        badge.style.cssText =
          "position:absolute;z-index:40;top:6px;left:6px;background:#a7c957;color:#121420;" +
          "font:700 11px/1.4 monospace;padding:2px 7px;border-radius:5px;pointer-events:none;" +
          "box-shadow:0 1px 4px rgba(0,0,0,.4);";
        if (getComputedStyle(row).position === "static") row.style.position = "relative";
        row.appendChild(badge);
      }
      if (badge.textContent !== uid) badge.textContent = uid;
      n++;
    }
    return n;
  }

  const root = host();
  if (root && !w.__flowpilotGenObserver) {
    let queued = false;
    const obs = new MutationObserver(() => {
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => { queued = false; stampAll(); });
    });
    obs.observe(root, { childList: true, subtree: true });
    w.__flowpilotGenObserver = obs;
  }

  return { ok: true, stamped: stampAll(), persistent: !!w.__flowpilotGenObserver };
}
