// Full-screen media viewer for the open project (arrow keys move, i inspects,
// Esc closes). A file that is only on Flow is fetched through the API as it opens.
import { h, $ } from "../util.js";
import { emit, on } from "../bus.js";
import { project } from "../state.js";
import { badge, tileBadge, sourceWords } from "./badge.js";
import * as inspector from "../inspector.js";
import { isNewGen } from "../views/project-rows.js";
import { button } from "../ui.js";

let items = [], idx = -1, root = null;

export function init() {
  root = $("viewer");
  on("tile:open", openFromProject);
  document.addEventListener("keydown", (ev) => {
    if (root.classList.contains("hidden")) return;
    if (ev.key === "Escape") { ev.stopImmediatePropagation(); close(); }
    else if (ev.key === "ArrowRight") show(idx + 1);
    else if (ev.key === "ArrowLeft") show(idx - 1);
    else if (ev.key === "i" || ev.key === "I") { const it = items[idx]; if (it) inspector.toggle({ projectId: it.projectId, uid: it.uid, mediaName: it.mediaName }); }
  }, true);   // capture: runs before main.js's Escape handler
}
export function isOpen() { return root && !root.classList.contains("hidden"); }
function collect() {
  const out = [];
  for (const uid of project.order) {
    const g = project.byUid.get(uid);
    if (!g) continue;
    for (const t of g.tiles || []) {
      if (t.state === "failed" || !t.mediaName) continue;
      out.push({ projectId: project.pid, uid, g, t, mediaName: t.mediaName, kind: t.isVideo ? "video" : "image", src: t.clipUrl, poster: t.thumbUrl });
    }
  }
  return out;
}
export function openFromProject(target) {
  items = collect();
  const i = items.findIndex((x) => x.mediaName === target.mediaName);
  if (i < 0) return;
  root.classList.remove("hidden");
  show(i);
}
export function close() { root.classList.add("hidden"); root.innerHTML = ""; idx = -1; }

function show(i) {
  if (i < 0 || i >= items.length) return;
  idx = i;
  const it = items[i], t = it.t, isNew = isNewGen(it.g);
  const [bText, bTone] = tileBadge(t, isNew);
  const wasLocal = !!t.mediaFile && !t.missing;
  root.innerHTML = "";
  const media = it.kind === "video"
    ? h("video", { class: "viewer-media", src: it.src, poster: it.poster || undefined, controls: true, autoplay: true, loop: true, playsinline: true })
    : h("img", { class: "viewer-media", src: it.src, alt: t.title || it.mediaName });
  if (it.kind === "video") media.muted = true;
  const dir = project.localStatus && project.localStatus.directory;
  const srcLine = h("div", { class: "viewer-src muted small", text: wasLocal
    ? "served from disk — " + sourceWords(t, dir, isNew)
    : "fetching from Flow through the API (the file is saved to media\\ as it arrives)…" });
  media.addEventListener(it.kind === "video" ? "loadeddata" : "load", () => {
    if (!wasLocal) {
      srcLine.textContent = "fetched from Flow and saved to media\\ — the tile turns LOCAL when the view reloads";
      emit("project:changed", { projectId: it.projectId, reason: "viewer fetched " + it.mediaName.slice(0, 8) });
    }
    const w = it.kind === "video" ? media.videoWidth : media.naturalWidth;
    if (w) media.style.maxWidth = w + "px";       // never upscale beyond the natural size
  });
  media.addEventListener("error", () => {
    srcLine.textContent = "Google Flow did not hand over this media — the engine log has the exact reason (Developer → Engine log)";
    srcLine.className = "viewer-src bad-text small";
  });
  root.append(
    h("div", { class: "viewer-top" },
      h("span", { class: "mono", text: it.uid }), h("span", { class: "mono faint small", text: it.mediaName }), badge(bText, bTone),
      h("span", { class: "spacer" }), h("span", { class: "faint small viewer-pos", text: `${i + 1} / ${items.length}` }),
      button("Inspect", { icon: "data_object", size: "sm", kind: "quiet", title: "Inspect (i)",
        onclick: () => inspector.toggle({ projectId: it.projectId, uid: it.uid, mediaName: it.mediaName }) }),
      button("", { icon: "close", size: "sm", kind: "quiet", title: "Close (Esc)", onclick: close })),
    h("div", { class: "viewer-stage", onclick: (ev) => { if (ev.target === ev.currentTarget) close(); } }, media),
    h("div", { class: "viewer-bottom" }, srcLine, h("span", { class: "spacer" }),
      h("span", { class: "faint small", text: [it.g.model, it.g.aspectRatio, it.g.duration, it.g.resolution].filter(Boolean).join(" · ") }),
      h("span", { class: "faint small", text: "← → next · i inspect · Esc close" })));
}
