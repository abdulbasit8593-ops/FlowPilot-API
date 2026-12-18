// Downloads: several downloads at once, each followed to the end. Images at
// 2K / 4K are upscaled by Flow in parallel (a few at a time); every item shows
// its own status, timing, file, and Flow's error with a screenshot if it failed.
import { h, $, fmtTime, fmtBytes } from "../util.js";
import { apiCall } from "../api.js";
import * as log from "../log.js";
import { on } from "../bus.js";
import { status, setBusy, clearBusy, applyGating, currentProjectId } from "../state.js";
import { openPath } from "../components/chip.js";
import { page, card, button, badge, select, field, empty, notice, progress, icon, errorBox, statusTone } from "../ui.js";

let offs = [];
const batches = new Map();       // batchId -> batch
let images = [];
let imagesFor = null;           // "projectId|browser running" the images were read for
let picked = new Set();
const PHASE_ICON = { queued: "schedule", requesting: "ads_click", upscaling: "auto_fix_high", saving: "save", downloading: "download", done: "check_circle", failed: "error" };

export async function mount(root) {
  root.append(page("Downloads", "Pick images and download them at 2K or 4K: Google Flow upscales several at the same time and each one is followed to the end.",
    [],
    card({ title: "New download", icon: "add_circle", subtitle: "from the project open in the dashboard", body: [
      h("div", { id: "dl-project" }),
      h("div", { class: "row l bottom" },
        field("Quality", select("dl-quality", [["4k", "4K upscaled (free for images)"], ["2k", "2K upscaled"], ["original", "Original (1K)"]], "4k"), null),
        field("At the same time", select("dl-conc", [["6", "6"], ["5", "5"], ["4", "4"], ["3", "3"], ["2", "2"], ["1", "1"]], "6"), null),
        h("span", { class: "spacer" }),
        button("Select all", { size: "sm", kind: "quiet", onclick: () => { images.forEach((m) => picked.add(m.mediaId)); renderPicker(); } }),
        button("Clear", { size: "sm", kind: "quiet", onclick: () => { picked.clear(); renderPicker(); } }),
        button("Download selected", { icon: "download", kind: "primary", needsBrowser: true, id: "dl-start", onclick: start })),
      h("div", { id: "dl-error" }),
      h("div", { class: "stack s", id: "dl-picker" }),
    ] }),
    h("div", { class: "stack l", id: "dl-batches" })));
  offs.push(on("download", (b) => { batches.set(b.batchId, b); renderBatches(); }),
    on("status", () => { applyGating(); renderProjectLine(); if (`${currentProjectId()}|${!!status.browserRunning}` !== imagesFor) loadImages(); }));
  renderProjectLine();
  const r = await apiCall("/api/download-jobs", "GET");
  if (r.success) for (const b of r.batches || []) batches.set(b.batchId, b);
  renderBatches();
  await loadImages();
}
export function unmount() { offs.forEach((f) => f()); offs = []; }

function renderProjectLine() {
  const el = $("dl-project");
  if (!el) return;
  el.innerHTML = "";
  const pid = currentProjectId();
  if (!pid) el.append(notice("warn", "folder_off", "Open a project first (Projects → a project)."));
}
async function loadImages() {
  const pid = currentProjectId();
  const box = $("dl-picker");
  if (!box) return;
  imagesFor = `${pid}|${!!status.browserRunning}`;
  if (!pid) { box.innerHTML = ""; return; }
  if (!status.browserRunning) { box.innerHTML = ""; box.append(empty("Launch Chrome to read this project's images from Flow.", true)); return; }
  box.innerHTML = "";
  box.append(empty("Reading this project's images from Flow…", true));
  const r = await apiCall(`/api/media-gallery?projectId=${pid}`, "GET");
  if (!$("dl-picker")) return;
  if (!r.success) { box.innerHTML = ""; box.append(empty("Could not read the images: " + (r.error || "unknown"), true)); return; }
  images = (r.media || []).filter((m) => m.type === "image" && m.state === "complete" && m.source === "generated");
  picked = new Set([...picked].filter((id) => images.some((m) => m.mediaId === id)));
  renderPicker();
}
function renderPicker() {
  const box = $("dl-picker");
  if (!box) return;
  box.innerHTML = "";
  if (!images.length) { box.append(empty("No generated images in this project yet.", true)); return; }
  box.append(h("div", { class: "faint small", text: `${picked.size} of ${images.length} generated image(s) selected · click an image to select it` }));
  const grid = h("div", { class: "tile-grid small" });
  for (const m of images) {
    const on = picked.has(m.mediaId);
    grid.append(h("div", { class: "tile" + (on ? " selected" : ""), style: { aspectRatio: "1 / 1" }, title: m.title || m.prompt || m.mediaId,
      onclick: () => { if (picked.has(m.mediaId)) picked.delete(m.mediaId); else picked.add(m.mediaId); renderPicker(); } },
      h("img", { src: m.thumbUrl, alt: "", loading: "lazy" }),
      h("div", { class: "tile-top" }, h("span", { class: "tile-check" }, on ? icon("check", "sm") : null)),
      h("div", { class: "tile-bottom" }, h("span", { class: "title", text: m.title || (m.prompt || "").slice(0, 40) }))));
  }
  box.append(grid);
  const b = $("dl-start");
  if (b) b.disabled = !picked.size || !status.browserRunning;
}
async function start(e) {
  const pid = currentProjectId();
  if (!pid || !picked.size) return log.local("warn", "Select at least one image.");
  const b = setBusy(e.currentTarget, "Starting…");
  const r = await apiCall("/api/download-jobs", "POST", { projectId: pid, mediaIds: [...picked], quality: $("dl-quality").value, concurrency: Number($("dl-conc").value) });
  clearBusy(b);
  const err = $("dl-error");
  if (err) err.innerHTML = "";
  if (r.success) { batches.set(r.batchId, r); picked.clear(); renderPicker(); renderBatches(); log.local("success", `Started ${r.items.length} download(s).`); }
  else if (err) err.append(errorBox(r.error || "The downloads did not start.", r.screenshot));
}

function renderBatches() {
  const box = $("dl-batches");
  if (!box) return;
  box.innerHTML = "";
  const list = [...batches.values()].sort((a, b) => String(b.createdAt).localeCompare(String(a.createdAt)));
  if (!list.length) { box.append(card({ title: "Download batches", icon: "inventory_2", body: [empty("No downloads yet in this server session.", true)] })); return; }
  for (const b of list) box.append(batchCard(b));
}
function batchCard(b) {
  const c = b.counts || {};
  const total = (b.items || []).length;
  const finished = (c.done || 0) + (c.failed || 0);
  const working = total - finished - (c.queued || 0);
  const el = card({
    title: `${total} × ${String(b.quality).toUpperCase()}`, icon: "download",
    subtitle: `started ${fmtTime(b.createdAt)}${b.finishedAt ? " · finished " + fmtTime(b.finishedAt) : ""} · ${b.concurrency} at a time · project ${String(b.projectId).slice(0, 8)}…`,
    actions: [badge(b.status === "done" ? "finished" : "running", b.status === "done" ? (c.failed ? "warn" : "ok") : "flow"),
      c.done ? badge(`${c.done} saved`, "ok") : null, working > 0 ? badge(`${working} working`, "flow") : null,
      c.queued ? badge(`${c.queued} waiting`) : null, c.failed ? badge(`${c.failed} failed`, "bad") : null].filter(Boolean),
    flush: true,
    body: [b.status !== "done" ? h("div", { style: { padding: "12px 20px 0" } }, progress((100 * finished) / Math.max(1, total), "flow")) : null,
      h("div", { class: "dl-batch" }, ...(b.items || []).map((it) => itemRow(b, it)))].filter(Boolean),
  });
  el.dataset.batch = b.batchId;
  return el;
}
function itemRow(b, it) {
  const thumb = `/api/media-image?name=${encodeURIComponent(it.mediaId)}&thumbnail=true&projectId=${b.projectId}`;
  return h("div", { class: "dl-item", dataset: { status: it.status } },
    h("img", { class: "thumb", src: thumb, alt: "", loading: "lazy" }),
    h("div", { class: "main-col" },
      h("div", { class: "row nowrap" }, h("span", { class: "truncate strong", style: { flex: "1" }, text: it.title || it.mediaId })),
      h("div", { class: "row small" }, icon(PHASE_ICON[it.status] || "pending", "sm " + (it.status === "done" ? "ok-text" : it.status === "failed" ? "bad-text" : "flow-text") + (["requesting", "upscaling", "saving", "downloading"].includes(it.status) ? "" : "")),
        h("span", { class: "muted", text: it.phase || it.status }),
        it.chosen ? h("span", { class: "faint", text: `· Flow: ${it.chosen}` }) : null,
        it.seconds != null ? h("span", { class: "faint", text: `· ${it.seconds} s` }) : null,
        it.bytes ? h("span", { class: "faint", text: `· ${fmtBytes(it.bytes)}` }) : null),
      it.path ? h("div", { class: "row small" }, h("span", { class: "path-link mono tiny", "data-path": it.path, text: it.filename || it.path })) : null),
    h("div", { class: "row" }, badge(it.status, statusTone(it.status === "done" ? "done" : it.status)),
      it.path ? button("", { icon: "folder_open", size: "xs", kind: "quiet", title: "Show the file in Explorer", onclick: () => openPath(it.path) }) : null,
      it.path ? h("a", { class: "btn xs quiet icon", href: `/api/download-file?name=${encodeURIComponent(it.filename)}`, target: "_blank", rel: "noopener", title: "Open the file" }, icon("open_in_new", "sm")) : null),
    it.status === "failed" ? errorBox({ message: it.error, ...(it.flowError || {}) }, it.screenshot) : null);
}
