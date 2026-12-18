// Project: one project's generations as archived on this PC (local first),
// checked against Google Flow when it opens; scan, download, select images
// for 4K downloads, inspect.
import { h, $, fmtDateTime, timeAgo, put } from "../util.js";
import { apiCall } from "../api.js";
import * as log from "../log.js";
import { on } from "../bus.js";
import { status, project, resetProject, RENDER_CAP, setBusy, clearBusy, applyGating, prefs } from "../state.js";
import { navigate } from "../router.js";
import { pathChip, idChip } from "../components/chip.js";
import { showJsonModal } from "../components/json-view.js";
import { buildRow, fillRow, genSignature, selection } from "./project-rows.js";
import { createTimeline } from "../components/timeline.js";
import { downloadUpscaled } from "../components/tile-menu.js";
import { page, card, button, badge, stat, input, empty, notice, icon, progress } from "../ui.js";

let offs = [];
let timeline = null;
let reloadTimer = null, reloadInFlight = false, reloadQueued = false;
let restoreInFlight = null;
let query = "";

export async function mount(root, params) {
  // The project you last opened wins; the generation tab's project is only a fallback.
  const pid = params[0] || project.pid || status.location.projectId || prefs.get("project.last", null) || null;
  if (pid && params[0] !== pid) { navigate(`#/project/${pid}`); return; }
  if (!pid) {
    root.append(page("Project", "No project selected yet.", [button("Pick a project", { icon: "grid_view", kind: "primary", onclick: () => navigate("#/projects") })],
      empty("Open one from the Projects page.")));
    // the first status frame may still bring the project open in Flow
    offs.push(on("status", () => { if (status.location.projectId && !project.pid) navigate(`#/project/${status.location.projectId}`); }));
    return;
  }
  if (project.pid !== pid) { resetProject(pid); selection.clear(); }
  query = "";
  root.append(h("div", { class: "page" },
    h("div", { class: "page-header", id: "project-head" }),
    h("div", { class: "stack hidden", id: "project-notices" }, h("div", { id: "project-notice" }), h("div", { id: "project-check" })),
    h("div", { class: "stats", id: "project-stats" }),
    h("div", { class: "card hidden", id: "archive-progress" }),
    h("div", { class: "runs hidden", id: "timeline" }),
    card({ body: [
      h("div", { class: "row l" },
        h("div", { style: { flex: "1 1 280px" } }, input("gen-search", { placeholder: "Search prompt or GEN id…", oninput: (e) => { query = e.target.value.trim().toLowerCase(); project.shown = RENDER_CAP; patchRows("search"); } })),
        h("span", { class: "badge", id: "gen-count", text: "—" }), h("span", { class: "faint small", text: "generations shown" }),
        h("span", { class: "spacer" }),
        h("div", { class: "row hidden", id: "sel-bar" },
          h("span", { class: "badge accent", id: "sel-count", text: "0 selected" }),
          button("Download 4K", { icon: "4k", size: "sm", kind: "primary", needsBrowser: true, id: "sel-4k", title: "Flow upscales the selected images in parallel; follow them on the Downloads page", onclick: () => bulk("4k") }),
          button("2K", { size: "sm", needsBrowser: true, id: "sel-2k", onclick: () => bulk("2k") }),
          button("Clear", { size: "sm", kind: "quiet", onclick: clearSelection }))),
    ] }),
    h("div", { class: "gen-list", id: "gen-list" }),
    h("div", { class: "row" }, button("Show more", { id: "show-more", cls: "hidden", onclick: () => { project.shown += RENDER_CAP; patchRows("show more"); } }))));
  renderHead(); renderNotice(); renderSelection();
  timeline = createTimeline($("timeline"));
  offs.push(on("ws:progress", (f) => { if (f && f.projectId === project.pid) timeline.ingest(f); }));
  apiCall(`/api/ws-history?type=progress&limit=80`, "GET").then((r) => {
    if (!r.success || project.pid !== pid) return;
    for (const f of r.frames || []) if (f.data && f.data.projectId === pid) timeline.ingest(f.data);
  });
  await loadFromDisk(false, "open");
  checkFlow(pid, false);
  offs.push(
    on("project:changed", (e) => { if (e && e.projectId === project.pid) scheduleReload(e.reason); }),
    on("archive", showArchiveProgress),
    on("selection:changed", renderSelection),
    on("status", () => { applyGating(); renderNotice(); }));
}
export function unmount() {
  offs.forEach((f) => f()); offs = [];
  if (reloadTimer) { clearTimeout(reloadTimer); reloadTimer = null; }
  reloadQueued = false;
}

/* ---------- selection: bulk downloads ---------- */
function selectedImages() {
  const all = project.order.map((u) => project.byUid.get(u)).filter(Boolean).flatMap((g) => g.tiles || []);
  return all.filter((t) => selection.has(t.mediaName) && !t.isVideo).map((t) => t.mediaName);
}
function renderSelection() {
  const bar = $("sel-bar");
  if (!bar) return;
  const n = selection.size, imgs = selectedImages().length;
  bar.classList.toggle("hidden", !n);
  $("sel-count").textContent = `${n} selected` + (n !== imgs ? ` · ${imgs} image(s)` : "");
  $("sel-4k").disabled = !imgs || !status.browserRunning;
  $("sel-2k").disabled = !imgs || !status.browserRunning;
}
async function bulk(quality) {
  const ids = selectedImages();
  if (!ids.length) return log.local("warn", "Select images (4K / 2K upscales are for images).");
  const r = await downloadUpscaled(project.pid, ids, quality);
  if (r.success) { clearSelection(); navigate("#/downloads"); }
}
function clearSelection() {
  selection.clear();
  document.querySelectorAll("#gen-list .tile.selected").forEach((t) => { t.classList.remove("selected"); const c = t.querySelector(".tile-check"); if (c) c.innerHTML = ""; });
  renderSelection();
}

/* ---------- Flow check ---------- */
const lastCheck = new Map();
async function checkFlow(pid, force) {
  if (!status.browserRunning) return;
  if (!force && Date.now() - (lastCheck.get(pid) || 0) < 60000) return;
  lastCheck.set(pid, Date.now());
  const show = (tone, ic, text, ...extra) => {
    const el = $("project-check");
    if (project.pid !== pid || !el) return;
    el.innerHTML = "";
    el.append(notice(tone, ic, text, ...extra));
    $("project-notices").classList.remove("hidden");
  };
  show("info", "progress_activity", "Checking Google Flow for changes in this project…");
  const r = await apiCall("/api/project-check", "POST", { projectId: pid });
  if (project.pid !== pid) return;
  if (!r.success) { show("bad", "error", "Could not check Google Flow: " + (r.error || "unknown")); return; }
  if (r.ownedByOtherAccount) { show("bad", "person_off", r.note || "This project belongs to another Google account."); return; }
  if (r.fullRescanSuggested) {
    show("warn", "update", `Google Flow has ${r.newOnFlow} item(s) newer than this archive.`,
      h("div", { class: "row" }, button("Run a full rescan", { size: "sm", kind: "primary", needsBrowser: true, onclick: () => { const b = $("act-scan"); if (b) b.click(); } })));
    applyGating();
    return;
  }
  if (!r.archived && !r.refreshed) show("info", "info", `Google Flow has ${r.flowMediaCount ?? "?"} item(s) in this project; nothing is archived on this PC yet.`);
  else if (r.refreshed) { show("ok", "check_circle", `Read ${r.newCount || 0} new row(s) from Google Flow.`); await loadFromDisk(true, "flow check"); }
  else if (r.refreshError || r.busy) { show("bad", "error", r.busy ? "A refresh of this project is already running." : "Could not read the new rows: " + r.refreshError); return; }
  else show("ok", "check_circle", `Up to date with Google Flow${r.flowMediaCount != null ? ` (${r.flowMediaCount} item(s) on Flow)` : ""}.`);
  setTimeout(() => { const el = $("project-check"); if (project.pid === pid && el && el.querySelector(".notice.ok")) { el.innerHTML = ""; tidyNotices(); } }, 5000);
}
function tidyNotices() {
  const box = $("project-notices");
  if (box) box.classList.toggle("hidden", !$("project-notice").childElementCount && !$("project-check").childElementCount);
}
// The generation tab moved to another project: say so and offer to follow.
function renderNotice() {
  const el = $("project-notice");
  if (!el) return;
  el.innerHTML = "";
  const open = status.browserRunning && status.location && status.location.projectId;
  if (open && project.pid && open !== project.pid) {
    el.append(notice("info", "swap_horiz", `Google Flow is on another project (${open.slice(0, 8)}…). This page and its buttons stay on ${project.pid.slice(0, 8)}….`,
      h("div", { class: "row" }, button("Show Flow's project here", { size: "sm", onclick: () => navigate(`#/project/${open}`) }))));
  }
  tidyNotices();
}

/* ---------- local-first loading ---------- */
export function scheduleReload(reason) {
  if (reloadTimer) return;
  reloadTimer = setTimeout(async () => {
    reloadTimer = null;
    if (reloadInFlight) { reloadQueued = true; return; }
    reloadInFlight = true;
    try { await loadFromDisk(true, reason); }
    finally { reloadInFlight = false; if (reloadQueued) { reloadQueued = false; scheduleReload("queued"); } }
  }, 1500);
}
async function loadFromDisk(silent, reason) {
  const pid = project.pid;
  if (!pid) return;
  const st = await apiCall(`/api/project-local-status?projectId=${pid}`, "GET");
  if (project.pid !== pid) return;
  project.localStatus = st.success ? st : null;
  if (st.success && !st.archived) {
    project.byUid = new Map(); project.order = []; project.hash = null; project.meta = null;
    renderHead(); renderNotArchived(st);
    return;
  }
  const q = project.hash ? `&ifHash=${encodeURIComponent(project.hash)}` : "";
  const res = await apiCall(`/api/archive-manifest?projectId=${pid}${q}`, "GET", null, { quiet404: true });
  if (project.pid !== pid) return;
  if (res.success && res.unchanged) { renderHead(); patchRows(reason || "cached"); return; }
  if (res.success && res.manifest) {
    project.hash = res.hash || null;
    ingest(res.manifest);
    renderHead(); patchRows(reason || "load");
  } else if (!silent) { renderHead(); patchRows("empty"); }
}
function ingest(m) {
  const gens = (m.generations || []).map((g) => ({ ...g, tiles: (g.tiles || []).map((t) => ({ ...t,
    clipUrl: t.mediaName ? `/api/clip?name=${encodeURIComponent(t.mediaName)}&projectId=${m.projectId}` : null,
    thumbUrl: t.mediaName ? `/api/media-image?name=${encodeURIComponent(t.thumbName || t.mediaName)}&thumbnail=true&projectId=${m.projectId}` : null })) }));
  project.meta = { uid: m.projectUid, name: m.name, projectId: m.projectId, archivedAt: m.archivedAt, updatedAt: m.updatedAt, integrity: m.integrity };
  project.byUid = new Map(gens.map((g) => [g.uid, g]));
  project.order = gens.map((g) => g.uid);
  if (!project.openedUids) project.openedUids = new Set(project.order);
  project.lastLoadedAt = new Date().toISOString();
}

/* ---------- header and actions ---------- */
function renderHead() {
  const head = $("project-head");
  if (!head) return;
  const st = project.localStatus || {}, meta = project.meta;
  const pid = project.pid;
  head.innerHTML = "";
  put(head,
    h("div", { class: "titles" },
      h("h1", { class: "page-title", text: (meta && meta.name) || (meta && meta.uid) || st.registryUid || "Project" }),
      h("div", { class: "row" }, (meta && meta.uid) || st.registryUid ? h("span", { class: "mono faint small", text: (meta && meta.uid) || st.registryUid }) : null,
        idChip(pid, "flow id"), st.directory ? pathChip(st.directory, false) : null,
        st.manifestPath ? button("manifest.json", { size: "xs", kind: "quiet", icon: "data_object", onclick: async () => {
          const r = await apiCall(`/api/archive-manifest?projectId=${pid}`, "GET");
          if (r.success && r.manifest) showJsonModal(`manifest.json — ${meta ? meta.uid : pid}`, r.manifest); } }) : null),
      h("p", { class: "page-subtitle small", text: sourceLine(st, meta) })),
    h("div", { class: "page-actions" },
      button("Check for new", { icon: "sync", kind: "primary", needsBrowser: true, id: "act-refresh", title: "Read only the new rows at the top of the project and download them",
        onclick: async (e) => { const b = setBusy(e.currentTarget, "Checking…"); const r = await apiCall("/api/project-refresh", "POST", { projectId: pid, autoDownload: true }); clearBusy(b);
          if (r.success) { log.local(r.newCount ? "success" : "info", `Check for new: ${r.newCount || 0} new generation(s).`); await loadFromDisk(true, "refresh"); } } }),
      button("Full rescan", { icon: "manage_search", needsBrowser: true, id: "act-scan", title: "Read every row on the scan tab and rewrite manifest.json + thumbnails",
        onclick: async (e) => { const b = setBusy(e.currentTarget, "Scanning…"); const r = await apiCall("/api/project-scan", "POST", { projectId: pid, inject: false }); clearBusy(b);
          if (r.success) { await loadFromDisk(true, "scan");
            if (r.complete === false) log.local("warn", `Scan stopped before the end of the grid — the list is PARTIAL (${(r.generations || []).length} rows).`);
            if (r.note) log.local("info", r.note); } } }),
      button("Download all", { icon: "download", needsBrowser: true, id: "act-archive", title: "Scan, then save every file and thumbnail", onclick: () => startArchive(false) }),
      button("Liked only", { kind: "quiet", needsBrowser: true, onclick: () => startArchive(true) }),
      st.missingCount ? button(restoreInFlight === pid ? "Restoring…" : `Restore missing (${st.missingCount})`, { kind: "danger", needsBrowser: true, id: "act-restore",
        disabled: restoreInFlight === pid, onclick: restoreMissing }) : null,
      button("Open in Flow", { icon: "open_in_new", kind: "quiet", needsBrowser: true, onclick: async (e) => { const b = setBusy(e.currentTarget, "Opening…"); await apiCall("/api/open-project", "POST", { projectId: pid }); clearBusy(b); } })));
  const all = project.order.map((u) => project.byUid.get(u)).filter(Boolean);
  const tiles = all.flatMap((g) => g.tiles || []);
  const localN = tiles.filter((t) => t.mediaFile && !t.missing).length;
  const missingN = tiles.filter((t) => t.missing).length;
  const flowOnly = tiles.filter((t) => !t.mediaFile && !t.missing && t.state !== "failed").length;
  const newN = project.openedUids ? project.order.filter((u) => !project.openedUids.has(u)).length : 0;
  const stats = $("project-stats");
  stats.innerHTML = "";
  put(stats, stat(all.length, "generations"), stat(tiles.length, "files"), stat(localN, "on disk", null, "ok"), stat(flowOnly, "on Flow only", null, "flow"),
    missingN ? stat(missingN, "missing", null, "bad") : null, newN ? stat(newN, "new since you opened it", null, "flow") : null);
  applyGating();
}
function sourceLine(st, meta) {
  if (!st.archived) return "Nothing on disk for this project yet.";
  const parts = [`Local manifest from ${fmtDateTime(meta ? meta.updatedAt : st.lastArchiveAt)}`];
  parts.push(st.lastScanAt ? `Flow last scanned ${fmtDateTime(st.lastScanAt)}` : "never scanned by this API");
  if (st.integrity) parts.push(`files checked ${timeAgo(st.integrity.checkedAt)} (${st.integrity.present}/${st.integrity.checked} present)`);
  if (status.location && status.location.projectId === project.pid) parts.push("open on the generation tab");
  return parts.join(" · ");
}
async function restoreMissing() {
  const pid = project.pid;
  if (restoreInFlight === pid) return log.local("info", "Restore already running for this project.");
  restoreInFlight = pid; renderHead();
  try {
    const r = await apiCall("/api/restore-missing", "POST", { projectId: pid });
    if (r.success) log.local(r.failed ? "warn" : "success", `Restore: ${r.restored} restored, ${r.failed} failed.`);
  } finally { restoreInFlight = null; renderHead(); }
  scheduleReload("restore");
}
async function startArchive(likedOnly) {
  const r = await apiCall("/api/download-project", "POST", { projectId: project.pid, likedOnly });
  if (r.success) log.local("info", `Downloading ${likedOnly ? "liked files" : "the whole project"} — progress below and in Running now.`);
}
function showArchiveProgress(s) {
  const el = $("archive-progress");
  if (!el || !s || s.projectId !== project.pid) return;
  el.classList.remove("hidden");
  const total = s.total || 0, done = s.done || 0, remaining = s.remaining ?? Math.max(0, total - done);
  const pct = total ? Math.round((100 * done) / total) : (s.status === "complete" ? 100 : 2);
  const src = Object.entries(s.sources || {}).map(([k, v]) => `${v} via ${k}`).join(" · ");
  el.innerHTML = "";
  el.append(h("div", { class: "card-body tight" },
    h("div", { class: "row" },
      icon(s.status === "complete" ? "check_circle" : s.status === "failed" ? "error" : "download", s.status === "complete" ? "ok-text" : s.status === "failed" ? "bad-text" : ""),
      h("span", { class: "strong", text: s.status === "complete" ? `Download complete — ${done - (s.failed || 0)}/${total} file(s) on disk`
        : s.status === "failed" ? `Download failed: ${s.error || "unknown"}` : (s.phase || s.status) }),
      h("span", { class: "spacer" }),
      h("span", { class: "muted small", text: `${done} of ${total} done · ${remaining} remaining` + (s.failed ? ` · ${s.failed} failed` : "") + (s.skipped ? ` · ${s.skipped} already had` : "") + ` · ${Math.round((s.savedBytes || 0) / 1048576)} MB` })),
    progress(pct, s.status === "failed" ? "bad" : s.status === "complete" ? "ok" : ""),
    src ? h("div", { class: "faint small", text: "Sources: " + src + (s.errors && s.errors.length ? ` · last error: ${s.errors[s.errors.length - 1].error}` : "") }) : null));
  if (s.status === "complete" || s.status === "failed") setTimeout(() => { el.classList.add("hidden"); }, 15000);
}

/* ---------- rows: reconcile by uid, never rebuild the list ---------- */
export function patchRows(reason) {
  const list = $("gen-list");
  if (!list) return;
  const t0 = performance.now();
  const na = list.querySelector(":scope > .not-archived");
  if (na) na.remove();
  const all = project.order.map((u) => project.byUid.get(u)).filter(Boolean);
  const shown = query ? all.filter((g) => (g.prompt || "").toLowerCase().includes(query) || (g.uid || "").toLowerCase().includes(query)) : all;
  $("gen-count").textContent = all.length ? `${shown.length}${query ? " / " + all.length : ""}` : "—";
  const existing = new Map();
  for (const el of list.querySelectorAll(":scope > .gen-row")) existing.set(el.dataset.uid, el);
  let emptyEl = list.querySelector(":scope > .empty");
  if (!shown.length) {
    if (!emptyEl) { emptyEl = empty(""); list.prepend(emptyEl); }
    emptyEl.textContent = all.length ? "No generation matches." : "Nothing local yet.";
  } else if (emptyEl) emptyEl.remove();
  const visible = shown.slice(0, project.shown);
  let created = 0, updated = 0;
  visible.forEach((g, i) => {
    let row = existing.get(g.uid);
    if (!row) { row = buildRow(g); created++; }
    else if (row.dataset.sig !== genSignature(g)) { fillRow(row, g); updated++; }
    row.hidden = false;
    const at = list.children[i];
    if (at !== row) list.insertBefore(row, at || null);
    existing.delete(g.uid);
  });
  for (const [uid, row] of existing) {
    if (project.byUid.has(uid)) row.hidden = true;
    else row.remove();
  }
  const more = $("show-more");
  const remaining = shown.length - project.shown;
  more.classList.toggle("hidden", remaining <= 0);
  if (remaining > 0) more.textContent = `Show ${Math.min(RENDER_CAP, remaining)} more (${remaining} hidden)`;
  applyGating();
  const ms = Math.round(performance.now() - t0);
  if (created || updated) log.local("info", `Project view ${reason || "patched"}: ${created} new, ${updated} updated row(s), ${visible.length}/${shown.length} shown, ${ms} ms.`, true);
}
function renderNotArchived(st) {
  const list = $("gen-list");
  list.innerHTML = "";
  $("show-more").classList.add("hidden");
  $("gen-count").textContent = "—";
  list.append(card({ cls: "not-archived", title: "Nothing on disk for this project yet", body: [
    h("div", { class: "muted", text: `Flow project ${st.projectId}` + (st.registryUid ? ` is known to the registry as ${st.registryUid}.` : " has never been scanned by this API.") + " Its files will be written to:" }),
    pathChip(st.directory, false),
    h("div", { class: "row" },
      button("Scan project", { kind: "primary", needsBrowser: true, onclick: () => $("act-scan").click(), title: "Read every generation from Flow and write manifest.json + thumbnails" }),
      button("Download all", { needsBrowser: true, onclick: () => startArchive(false), title: "Scan, then save every file and thumbnail" })),
    h("div", { class: "faint small", text: "Both run on the scan tab; the generation tab is not touched." }),
  ] }));
  applyGating();
}
