// The side panel: everything known about one generation (or one of its
// tiles) - identity, where its files are, how it was made, what it referenced,
// and the raw records from each source.
import { h, $, fmtBytes, fmtDateTime } from "./util.js";
import { apiCall } from "./api.js";
import { on } from "./bus.js";
import { project } from "./state.js";
import { badge, tileBadge, sourceWords } from "./components/badge.js";
import { idChip, pathChip } from "./components/chip.js";
import { jsonBlock } from "./components/json-view.js";
import { kv, empty } from "./ui.js";
import { isNewGen } from "./views/project-rows.js";

let current = null;   // {projectId, uid, mediaName?}
let seq = 0;

export function init() {
  on("select", (t) => open(t));
  on("project:changed", (e) => { if (current && e && e.projectId === current.projectId && isOpen()) open(current, true); });
}
export function isOpen() { return !$("side").classList.contains("hidden"); }
export function close() { $("side").classList.add("hidden"); document.body.classList.remove("side-open"); }
export function toggle(target) {
  target = target || current;
  if (isOpen() && current && target && current.uid === target.uid && current.mediaName === target.mediaName) close();
  else open(target);
}

export async function open(target, silent = false) {
  if (!target || !target.projectId || !target.uid) return;
  current = target;
  const body = $("side-body");
  $("side").classList.remove("hidden");
  document.body.classList.add("side-open");
  $("side-title").textContent = target.uid + (target.mediaName ? ` · ${target.mediaName.slice(0, 8)}…` : "");
  const my = ++seq;
  if (!silent) { body.innerHTML = ""; body.append(empty("Loading…", true)); }
  const r = await apiCall(`/api/inspect/generation?projectId=${encodeURIComponent(target.projectId)}&uid=${encodeURIComponent(target.uid)}`, "GET");
  if (my !== seq) return;                 // a newer selection won
  body.innerHTML = "";
  if (!r.success) { body.append(h("div", { class: "bad-text small", text: r.error || "inspect failed" })); return; }
  render(body, r, target);
}

const section = (title, ...kids) => h("section", { class: "side-sec" }, h("div", { class: "card-title", text: title }), ...kids);
const MISSING = {
  manifest: "not in manifest.json (never archived, or pruned)",
  registry: "not in the registry",
  flow: "no Flow record yet — the data feed learns it when the project is opened or scanned in this server session",
  scan: "no last_scan.json row — run Full rescan once",
  files: "no files",
};

function render(body, d, target) {
  const base = d.manifestRow || d.registryRecord || {};
  const tiles = base.tiles || [];
  const tile = target.mediaName ? tiles.find((t) => t.mediaName === target.mediaName) : null;
  const g = project.byUid.get(d.uid);
  const isNew = g ? isNewGen(g) : false;

  body.append(section("Identity", h("div", { class: "row" },
    idChip(d.uid, "uid"), idChip(d.projectId, "project"),
    ...(tile ? [idChip(tile.mediaName, "media"), tile.editId ? idChip(tile.editId, "edit") : null]
             : tiles.slice(0, 4).map((t) => idChip(t.mediaName, "media"))))));

  const srcTiles = tile ? [tile] : tiles;
  body.append(section("Source", ...srcTiles.map((t) => {
    const [txt, tone] = tileBadge(t, isNew);
    const f = (d.files || []).find((x) => x.mediaName === t.mediaName) || {};
    const kids = [h("div", { class: "row top nowrap" }, badge(txt, tone), h("span", { class: "small", text: sourceWords(t, d.directory, isNew) }))];
    if (f.media && f.media.exists) kids.push(h("div", { class: "row small" }, pathChip(f.media.path, true), h("span", { class: "faint", text: `${fmtBytes(f.media.bytes)} · ${fmtDateTime(f.media.modifiedAt)}` })));
    if (f.thumb && f.thumb.exists) kids.push(h("div", { class: "row small" }, pathChip(f.thumb.path, true), h("span", { class: "faint", text: "thumbnail · " + fmtBytes(f.thumb.bytes) })));
    const s = d.signedUrls && d.signedUrls[t.mediaName];
    kids.push(h("div", { class: "faint small", text: s
      ? `Flow signed URL known (${s.kind}, expires ${s.expires ? fmtDateTime(new Date(s.expires * 1000).toISOString()) : "no expiry"})`
      : "no signed Flow URL known in this server session" }));
    return h("div", { class: "stack s" }, ...kids);
  })));

  const flow0 = (d.flowRecords || [])[0];
  body.append(section("Generation", kv([
    ["prompt", base.prompt || "(none)"],
    ["model", base.model || (flow0 && flow0.modelKey) || "—"],
    ["settings", [base.aspectRatio, base.duration, base.resolution, base.mode].filter(Boolean).join(" · ") || "—"],
    ["created", (flow0 && flow0.createdAt) || base.created || "—"],
    ["seen by us", `first ${fmtDateTime(base.firstSeenAt)} · last ${fmtDateTime(base.lastSeenAt)}`],
    ["counts", `${base.tileCount || tiles.length} clips · ${base.likedCount || 0} liked · ${base.failedCount || 0} failed`],
  ])));

  const refs = d.references || [];
  body.append(section("References", refs.length
    ? h("div", { class: "refs" }, ...refs.map((r) => h("a", { href: "#", title: r.mediaId + (r.uid ? " → " + r.uid : " (upload, or outside this project)"),
        onclick: (ev) => { ev.preventDefault(); if (r.uid) open({ projectId: d.projectId, uid: r.uid }); } },
        h("img", { src: r.thumbUrl, alt: r.mediaId, loading: "lazy" }), h("span", { class: "mono tiny", text: r.uid || r.mediaId.slice(0, 8) + "…" }))))
    : h("div", { class: "faint small", text: "none" })));

  const flowTab = d.flowRecords && d.flowRecords.length
    ? (tile ? (d.flowRecords.find((r) => r.mediaId === tile.mediaName) || d.flowRecords) : d.flowRecords) : null;
  const tabs = [["manifest", d.manifestRow, "manifest.json row"], ["registry", d.registryRecord, "registry record"],
    ["flow", flowTab, "Flow data-feed record(s)"], ["scan", d.lastScanRow, "last scan row"], ["files", d.files, "files on disk"]];
  const bar = h("div", { class: "tabs" });
  const pane = h("div", { class: "stack" });
  const show = (key) => {
    bar.querySelectorAll(".tab").forEach((b) => b.classList.toggle("on", b.dataset.k === key));
    pane.innerHTML = "";
    const t = tabs.find((x) => x[0] === key);
    const none = t[1] == null || (Array.isArray(t[1]) && !t[1].length);
    pane.append(none ? h("div", { class: "faint small", text: MISSING[key] }) : jsonBlock(t[1], { title: t[2] }));
  };
  for (const [k, , label] of tabs) bar.append(h("button", { class: "tab", type: "button", dataset: { k }, onclick: () => show(k) }, label.split(" ")[0]));
  body.append(section("Raw data", bar, pane));
  show("manifest");
}
