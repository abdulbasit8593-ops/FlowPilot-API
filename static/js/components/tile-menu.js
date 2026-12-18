import { emit } from "../bus.js";
import { apiCall } from "../api.js";
import * as log from "../log.js";
import { openMenu } from "./menu.js";
import { copyText, openPath } from "./chip.js";

// Right-click menu for a media tile (Project and Generate pages share it).
// t: {projectId, uid, mediaName, isVideo, isLocal, mediaFile?, thumbFile?, dir?, title?}
export function attachTileMenu(el, t) {
  el.addEventListener("contextmenu", (ev) => openMenu(ev, buildItems(t), (t.title || t.mediaName || "").slice(0, 60)));
}

// 2K / 4K images go through the download jobs (Flow upscales them in parallel;
// each one is followed on the Downloads page).
export async function downloadUpscaled(projectId, mediaIds, quality) {
  const r = await apiCall("/api/download-jobs", "POST", { projectId, mediaIds, quality, concurrency: 6 });
  if (r.success) log.local("success", `${mediaIds.length} ${quality.toUpperCase()} download(s) started - follow them on the Downloads page.`);
  return r;
}

function buildItems(t) {
  const pid = t.projectId;
  const dl = async (quality, allowPaid) => {
    log.local("info", `Asking Flow for the ${quality} download of ${t.mediaName.slice(0, 8)}… (scan tab; a few seconds)`);
    const r = await apiCall("/api/download-media", "POST", { projectId: pid, mediaName: t.mediaName, quality, allowPaid: !!allowPaid, filename: t.title || null });
    if (r.success) { log.local("success", `Saved ${r.filename} (${Math.round(r.bytes / 1024)} KB, Flow entry "${r.chosen}") → downloads folder.`); emit("project:changed", { projectId: pid, reason: "download" }); }
    else if (r.options) log.local("warn", "Flow offers: " + r.options.join(" · "));
  };
  const row = async () => {
    log.local("info", "One 'Download batch' click on Flow for the whole row…");
    const r = await apiCall("/api/download-batch", "POST", { projectId: pid, uid: t.uid });
    if (r.success) { log.local("success", `Row ${t.uid}: ${r.saved.length} file(s) saved${r.unmatched.length ? `, ${r.unmatched.length} unmatched in downloads/` : ""}.`); emit("project:changed", { projectId: pid, reason: "batch download" }); }
  };
  const items = [
    { label: "Open in viewer", icon: "open_in_full", onclick: () => emit("tile:open", { projectId: pid, uid: t.uid, mediaName: t.mediaName }) },
    "-",
  ];
  if (t.isVideo) {
    items.push(
      { label: t.isLocal ? "Original (720p) is on disk" : "Download original (720p)", icon: "download", disabled: t.isLocal, onclick: () => dl("original", false) },
      { label: "Download 1080p upscaled", icon: "hd", hint: "Flow's Download → 1080p Upscaled (free)", onclick: () => dl("1080p", false) },
      { label: "Download 4K upscaled", icon: "4k", badge: "credits", hint: "Flow charges credits for 4K video; you will be asked to confirm",
        onclick: () => { if (window.confirm("Flow charges credits for a 4K video upscale (it showed 50 credits). Spend them?")) dl("4k", true); } });
  } else {
    items.push(
      { label: t.isLocal ? "Original (1K) is on disk" : "Download original (1K)", icon: "download", disabled: t.isLocal, onclick: () => dl("original", false) },
      { label: "Download 2K upscaled", icon: "hd", hint: "Flow upscales it; followed on the Downloads page", onclick: () => downloadUpscaled(pid, [t.mediaName], "2k") },
      { label: "Download 4K upscaled", icon: "4k", hint: "Flow upscales it (free for images); followed on the Downloads page", onclick: () => downloadUpscaled(pid, [t.mediaName], "4k") });
  }
  if (t.uid) items.push({ label: "Download whole row (batch)", icon: "download_for_offline", hint: "Flow's 'Download batch' button: every clip of this generation in one go", onclick: row });
  items.push("-", { label: "Copy media id", icon: "content_copy", onclick: () => copyText(t.mediaName) });
  if (t.isLocal && t.dir && t.mediaFile) items.push({ label: "Reveal file in Explorer", icon: "folder_open", onclick: () => openPath(`${t.dir}\\media\\${t.mediaFile}`) });
  if (t.thumbFile && t.dir) items.push({ label: "Reveal thumbnail", icon: "image", onclick: () => openPath(`${t.dir}\\thumbs\\${t.thumbFile}`) });
  return items;
}
