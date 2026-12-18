() => {
  // #include _tile_identity
  // #include _liked
  // Scan the project grid one entry per BATCH (generation row), reading the
  // same structure scan_media_tiles.js does:
  //
  //   .batch-container                      <- one generation / upload
  //     .batch-tiles-section flow-grid-tile-container   <- tiles
  //     flow-batch-info flow-expandable-prompt .prompt-text
  //
  // Tile identity is the MEDIA id (images: img[data-media-id]; videos: the CDN
  // asset token), never the position -- callers sweep across many scrolls and
  // positional ids would collide between scans.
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

  const batches = [...document.querySelectorAll(".batch-container")];
  const results = [];

  const posIds = flowPosIds(batches);
  batches.forEach((batch, index) => {
    const promptEl = batch.querySelector("flow-expandable-prompt .prompt-text");
    const prompt = promptEl ? (promptEl.innerText || "").replace(/\s+/g, " ").trim() : "";

    const tiles = [...batch.querySelectorAll("flow-grid-tile-container")].map((tile, tileIndex) => {
      const isVideo = !!tile.querySelector("flow-video-tile");
      const img =
        tile.querySelector("flow-image-tile img.image") ||
        tile.querySelector("flow-video-tile img.thumbnail") ||
        tile.querySelector("img");
      const src = img ? img.getAttribute("src") : null;
      const mediaName = (img ? img.getAttribute("data-media-id") : null) || assetToken(src) || null;

      const liked = flowTileLiked(tile);

      // If the video element is materialised (hover/playing) prefer its real src.
      const vid = tile.querySelector("video");
      const videoSrc = vid ? (vid.currentSrc || vid.getAttribute("src") || null) : null;

      const failed = [...tile.querySelectorAll("mat-icon")].some(
        (i) => (i.textContent || "").trim() === "warning" && isVisible(i)
      );

      return {
        id: mediaName || "pos:" + posIds.get(batch) + ":" + tileIndex,
        mediaName: mediaName,
        type: isVideo ? "video" : "image",
        liked: liked,
        failed: failed,
        src: videoSrc || src,
        thumbnail: src
      };
    });

    results.push({
      index: index,
      // Stable across scrolls; `index` restarts every scan because the CDK
      // viewport only renders a window of rows.
      batchId: (tiles.find((t) => t.mediaName) || {}).mediaName || null,
      prompt: prompt,
      isUpload: !promptEl,
      tiles: tiles
    });
  });

  return results;
}
