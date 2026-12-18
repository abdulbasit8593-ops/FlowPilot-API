() => {
  // #include _error_tile
  // #include _tile_identity
  // #include _liked
  // Scan the open project as GENERATIONS (one .batch-container = one prompt
  // submission or one upload, holding N clip tiles) on the Angular Flow UI
  // (rewrite of 2026-09). Mirrors scan_media_tiles.js but groups by batch and
  // carries the full per-generation metadata the registry/manifest store.
  const viewport =
    document.querySelector("cdk-virtual-scroll-viewport.tiles-container") ||
    document.querySelector("cdk-virtual-scroll-viewport");
  if (!viewport) return { ok: false, gridMissing: true, error: "Project grid not visible." };

  const isVisible = (el) => {
    if (!el) return false;
    const cs = window.getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden") return false;
    return parseFloat(cs.opacity || "1") >= 0.05;
  };
  const assetToken = (src) => {
    if (!src) return null;
    let m = src.match(/\/asb\/([A-Za-z0-9_\-]+)/);
    if (m) return m[1];
    m = src.match(/\/image\/([0-9a-fA-F-]{36})/);
    if (m) return m[1];
    return null;
  };

  const generations = [];
  const batches = [...viewport.querySelectorAll(".batch-container")];

  const posIds = flowPosIds(batches);
  batches.forEach((batch, rowIndex) => {
    const promptEl = batch.querySelector("flow-expandable-prompt .prompt-text");
    const prompt = promptEl ? (promptEl.innerText || "").replace(/\s+/g, " ").trim() || null : null;

    let created = null, model = null, aspectRatio = null,
        duration = null, resolution = null, isUploadedRow = false;

    batch.querySelectorAll(".metadata .metadata-row").forEach((row) => {
      const t = (row.innerText || "").replace(/\s+/g, " ").trim();
      if (/^Created\b/i.test(t)) { created = t; return; }
      [...row.querySelectorAll("span")].forEach((sp) => {
        const v = (sp.textContent || "").trim();
        if (!v || v === "•") return;
        if (/^\d{3,4}p$/.test(v)) resolution = v;
        else if (/^\d+s$/.test(v)) duration = v;
        else if (/^\d+:\d+$/.test(v)) aspectRatio = v;
        else if (/^Uploaded\b/i.test(v)) isUploadedRow = true;
        else if (!model) model = v;
      });
      if (!aspectRatio) {
        const icon = row.querySelector("mat-icon");
        const m = icon ? (icon.textContent || "").trim().match(/^crop_(\d+)_(\d+)$/) : null;
        if (m) aspectRatio = m[1] + ":" + m[2];
      }
    });

    // Reference / ingredient images used by this generation.
    const references = [];
    batch.querySelectorAll(".ingredients-list img").forEach((img) => {
      const id = assetToken(img.getAttribute("src"));
      if (id) references.push(id);
    });

    const tiles = [];
    [...batch.querySelectorAll("flow-grid-tile-container")].forEach((tile, tileIndex) => {
      const isVideo = !!tile.querySelector("flow-video-tile");
      const img =
        tile.querySelector("flow-image-tile img.image") ||
        tile.querySelector("flow-video-tile img.thumbnail") ||
        tile.querySelector("img");
      const src = img ? img.getAttribute("src") : null;
      const mediaName = (img ? img.getAttribute("data-media-id") : null) || assetToken(src) || null;

      const fe = flowTileError(tile, isVisible);
      const failed = fe.failed, errorMessage = fe.errorMessage;

      let progress = null;
      const pctEl = [...tile.querySelectorAll("div, span")].find((d) => {
        if (d.children.length) return false;
        return /^\d{1,3}%$/.test((d.textContent || "").trim()) && isVisible(d);
      });
      if (pctEl) progress = parseInt((pctEl.textContent || "").trim(), 10);

      const liked = flowTileLiked(tile);
      const footer = tile.querySelector(".footer-title");
      const title =
        (footer ? (footer.textContent || "").trim() : "") ||
        (tile.getAttribute("aria-label") || "").trim() ||
        null;

      // Hovering a video tile (by hand, or our own hover-sniff) swaps the
      // thumbnail <img> for a <video>: the media id is then only in the video
      // src. Without this the tile looks like a NEW, still-generating one.
      const hoverVideo = tile.querySelector("video");
      const vsrc = hoverVideo ? (hoverVideo.currentSrc || hoverVideo.getAttribute("src") ||
        ((hoverVideo.querySelector("source") || {}).getAttribute ? (hoverVideo.querySelector("source").getAttribute("src") || "") : "")) : "";
      let vidToken = null;
      if (vsrc) {
        let vm = vsrc.match(/\/asb\/([A-Za-z0-9_\-]+)/);
        if (!vm) vm = vsrc.match(/\/(?:image|video|media)\/([0-9a-fA-F-]{36})/);
        if (vm) vidToken = vm[1];
      }
      const mediaId = mediaName || vidToken || null;
      // A tile is WORKING only with a real progress signal (percentage, progress
      // bar, spinner). A tile whose image has simply not painted yet is not.
      const working = progress !== null || !!tile.querySelector(
        "mat-progress-bar, mat-spinner, mat-progress-spinner, [role=progressbar], .progress-bar, .loading-indicator");
      let state = "unknown";
      if (mediaId) state = "complete";
      else if (failed) state = "failed";
      else if (working) state = "uploading";

      tiles.push({
        tileId: mediaId || "pos:" + posIds.get(batch) + ":" + tileIndex,
        editId: null,
        mediaName: mediaId,
        thumbName: mediaId,
        src: src,
        isVideo: isVideo,
        state: state,
        progress: progress,
        liked: liked,
        title: title,
        errorMessage: errorMessage
      });
    });

    if (tiles.length === 0 && !prompt) return; // not a real batch

    const mode = tiles.some((t) => t.isVideo) ? "video" : (isUploadedRow ? "upload" : "image");
    generations.push({
      rowIndex: rowIndex,
      prompt: prompt,
      model: model,
      aspectRatio: aspectRatio,
      duration: duration,
      resolution: resolution,
      created: created,
      references: references,
      mode: mode,
      isUploadedRow: isUploadedRow,
      tileCount: tiles.length,
      likedCount: tiles.filter((t) => t.liked).length,
      failedCount: tiles.filter((t) => t.state === "failed").length,
      tiles: tiles
    });
  });

  return { ok: true, generations: generations };
}
