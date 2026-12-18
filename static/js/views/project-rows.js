// One generation row of the Project page: its tiles (each in its real shape)
// on the left, what it is and how it was made on the right.
import { h, aspectFrom } from "../util.js";
import { emit } from "../bus.js";
import { apiCall } from "../api.js";
import * as log from "../log.js";
import { tileBadge } from "../components/badge.js";
import { openPath, copyButton } from "../components/chip.js";
import { project } from "../state.js";
import { attachTileMenu } from "../components/tile-menu.js";
import { badge, button, icon, kv } from "../ui.js";

// Tiles picked for a bulk action (download 4K ...): media ids.
export const selection = new Set();

export function genSignature(g) {
  return JSON.stringify([g.tileCount, g.likedCount, g.failedCount, g.prompt, g.aspectRatio, g.model, isNewGen(g),
    (g.tiles || []).map((t) => [t.mediaName || t.tileId, t.state, !!t.mediaFile, !!t.thumbFile, !!t.missing, !!t.liked, t.errorMessage || null, t.progress ?? null, selection.has(t.mediaName)])]);
}
// NEW = this generation was not in the manifest when you opened the project.
export function isNewGen(g) { return !!(project.openedUids && !project.openedUids.has(g.uid)); }

export function genKind(g) {
  if (g.mode === "upload") return "upload";
  if (g.mode === "video" || g.mode === "image") return g.mode;
  if ((g.tiles || []).some((t) => t.isVideo)) return "video";
  if (g.duration || /veo|omni/i.test(g.model || "")) return "video";
  return "image";
}
export const KIND_ICON = { video: "movie", image: "image", upload: "upload_file" };

export function buildRow(g) {
  const row = h("div", { class: "gen-row", dataset: { uid: g.uid || "" } });
  fillRow(row, g);
  return row;
}

export function fillRow(row, g) {
  row.dataset.sig = genSignature(g);
  row.innerHTML = "";
  const isNew = isNewGen(g);
  row.classList.toggle("new", isNew);
  const kind = genKind(g);
  const tiles = g.tiles || [];
  const localN = tiles.filter((t) => t.mediaFile && !t.missing).length;
  const missingN = tiles.filter((t) => t.missing).length;
  const flowOnlyN = tiles.filter((t) => !t.mediaFile && !t.missing && t.state !== "failed").length;
  const select = () => emit("select", { projectId: project.pid, uid: g.uid });
  const promptText = g.prompt || (kind === "upload" ? "Uploaded by you" : "(no prompt)");
  row.append(
    h("div", { class: "gen-media" }, ...tiles.map((t) => buildTile(t, g, isNew))),
    h("div", { class: "gen-side" },
      h("div", { class: "row" },
        badge(kind, kind === "upload" ? "" : "flow"),
        h("a", { class: "mono small gen-uid", href: "#", title: "Inspect this generation", text: g.uid || "",
          onclick: (e) => { e.preventDefault(); select(); } }),
        h("span", { class: "spacer" }), isNew ? badge("New", "warn") : null),
      h("div", { class: "gen-prompt", text: promptText, title: "Click to show all", onclick: (ev) => ev.currentTarget.classList.toggle("open") }),
      kv([[kind === "upload" ? "size" : "model", g.model], ["ratio", g.aspectRatio], kind === "video" ? ["duration", g.duration] : null,
        ["resolution", g.resolution], ["items", `${g.tileCount} ${kind === "video" ? "clip" : "image"}${g.tileCount === 1 ? "" : "s"}`], ["created", g.created]]),
      h("div", { class: "row" },
        localN ? badge(`${localN} local`, "ok") : null, flowOnlyN ? badge(`${flowOnlyN} on Flow only`, "flow") : null,
        missingN ? badge(`${missingN} missing`, "bad") : null, g.likedCount ? badge(`♥ ${g.likedCount}`) : null,
        g.failedCount ? badge(`${g.failedCount} failed`, "bad") : null),
      ...tiles.filter((t) => t.state === "failed" && t.errorMessage).map((t) => h("div", { class: "bad-text small", text: "Flow: " + t.errorMessage })),
      h("div", { class: "row" },
        flowOnlyN ? button(`Fetch ${flowOnlyN}`, { icon: "download", size: "sm", needsBrowser: true, title: "Fetch every file of this generation that is not on disk yet",
          onclick: async (ev) => { const b = ev.currentTarget; b.disabled = true;
            for (const t of tiles.filter((x) => !x.mediaFile && !x.missing && x.state !== "failed" && x.mediaName)) await downloadTile(t);
            emit("project:changed", { projectId: project.pid, reason: "download" }); } }) : null,
        button("Inspect", { icon: "data_object", size: "sm", kind: "quiet", title: "Manifest row, registry record, Flow record, last scan row, files", onclick: select }))));
}

// One file from Flow to disk through the API's media-source ladder.
export async function downloadTile(t) {
  if (t.isVideo) {
    const r = await apiCall("/api/download-clip", "POST", { mediaName: t.mediaName, projectId: project.pid });
    if (r.success) log.local("success", `Fetched ${t.mediaName.slice(0, 8)}… from Flow (${r.source || "?"}).`);
    return r;
  }
  try {
    const res = await fetch(t.clipUrl);
    if (!res.ok) { const j = await res.json().catch(() => ({})); log.local("error", `Fetch failed for ${t.mediaName.slice(0, 8)}…: ${j.error || res.status}`); return { success: false, error: j.error }; }
    await res.blob();
    log.local("success", `Fetched ${t.mediaName.slice(0, 8)}… from Flow (${res.headers.get("X-Media-Source") || "?"}).`);
    return { success: true, source: res.headers.get("X-Media-Source") };
  } catch (e) { log.local("error", `Fetch failed: ${e.message}`); return { success: false, error: e.message }; }
}

export function buildTile(t, g, isNew) {
  const [bText, bTone] = tileBadge(t, isNew);
  const dir = project.localStatus && project.localStatus.directory;
  const isLocal = !!t.mediaFile && !t.missing;
  const canHoverPlay = t.isVideo && t.clipUrl && isLocal && t.state !== "failed";
  const isFlowOnly = !isLocal && t.state !== "failed" && !!t.mediaName;
  const picked = selection.has(t.mediaName);
  const tile = h("div", {
    class: "tile" + (t.state === "failed" ? " failed" : "") + (picked ? " selected" : ""),
    dataset: { media: t.mediaName || "", uid: g.uid || "", video: t.isVideo ? "1" : "" },
    style: { aspectRatio: aspectFrom(g.aspectRatio, t.isVideo ? "16 / 9" : "9 / 16") },
    onclick: (ev) => {
      if (ev.target.closest(".tile-check, .chip-btn")) return;
      if (t.state !== "failed" && t.mediaName) emit("tile:open", { projectId: project.pid, uid: g.uid, mediaName: t.mediaName });
    },
  });
  const thumb = t.state === "failed" ? null : t.thumbUrl;
  if (thumb) {
    const img = h("img", { loading: "lazy", decoding: "async", src: thumb, alt: t.title || t.mediaName || "" });
    img.addEventListener("load", () => { if (img.naturalWidth && img.naturalHeight) tile.style.aspectRatio = `${img.naturalWidth} / ${img.naturalHeight}`; });
    img.addEventListener("error", () => { img.remove(); tile.append(h("div", { class: "tile-fallback", text: t.thumbFile ? "thumbnail unreadable" : "no preview yet" })); });
    tile.append(img);
  } else {
    tile.append(h("div", { class: "tile-fallback" + (t.state === "failed" ? " bad" : ""), title: t.errorMessage || "",
      text: t.state === "failed" ? "Failed" : t.state === "uploading" ? (t.progress || 0) + "%" : (t.state || "—") }));
  }
  if (canHoverPlay) attachHoverPlay(tile, t);
  if (t.mediaName && t.state !== "failed")
    attachTileMenu(tile, { projectId: project.pid, uid: g.uid, mediaName: t.mediaName, isVideo: !!t.isVideo, isLocal, mediaFile: t.mediaFile, thumbFile: t.thumbFile, dir, title: t.title });
  const check = t.mediaName && t.state !== "failed"
    ? h("span", { class: "tile-check", title: "Select for a bulk download", onclick: (ev) => { ev.stopPropagation(); toggleSelect(t.mediaName, tile); } }, picked ? icon("check", "sm") : null)
    : null;
  tile.append(h("div", { class: "tile-top" }, check, h("span", { class: "spacer" }), t.liked ? badge("♥") : null,
    badge(t.isVideo ? "video" : "image"), badge(bText, bTone)));
  const acts = h("div", { class: "tile-bottom" }, h("span", { class: "title", text: t.title || "" }));
  if (isFlowOnly)
    acts.append(h("button", { class: "chip-btn", type: "button", title: "Fetch this file from Flow to disk", "data-needs-browser": true,
      onclick: async (ev) => { ev.stopPropagation(); const b = ev.currentTarget; b.disabled = true;
        const r = await downloadTile(t); if (r.success) emit("project:changed", { projectId: project.pid, reason: "download" }); else b.disabled = false; } },
      icon("download", "sm")));
  if (t.mediaName) acts.append(copyButton(t.mediaName, "Copy media id"));
  if (isLocal && dir)
    acts.append(h("button", { class: "chip-btn", type: "button", title: "Reveal the file in Explorer",
      onclick: (ev) => { ev.stopPropagation(); openPath(`${dir}\\media\\${t.mediaFile}`); } }, icon("folder_open", "sm")));
  tile.append(acts);
  return tile;
}
function toggleSelect(mediaName, tile) {
  if (selection.has(mediaName)) selection.delete(mediaName); else selection.add(mediaName);
  const on = selection.has(mediaName);
  tile.classList.toggle("selected", on);
  const c = tile.querySelector(".tile-check");
  if (c) { c.innerHTML = ""; if (on) c.append(icon("check", "sm")); }
  emit("selection:changed", selection.size);
}

// Hover to preview, muted. The <video> exists only after the first hover and
// only for tiles that are already local, so nothing is fetched by hovering.
export function attachHoverPlay(tile, t) {
  let video = null;
  const start = () => {
    if (!video) {
      video = h("video", { class: "hover-video", loop: true, playsinline: true, preload: "none" });
      video.muted = true;
      video.addEventListener("error", () => { video.removeAttribute("src"); video.load(); });
      tile.append(video);
    }
    if (!video.src) { video.src = t.clipUrl; video.load(); }
    video.currentTime = 0;
    const p = video.play();
    if (p && p.catch) p.catch(() => {});
  };
  tile.addEventListener("mouseenter", start);
  tile.addEventListener("mouseleave", () => { if (video) { try { video.pause(); } catch (e) { /* ignore */ } } });
}
