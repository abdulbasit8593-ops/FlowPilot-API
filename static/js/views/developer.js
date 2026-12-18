// Developer: what the API did (one row per request, with where the answer came
// from), the engine log, an API tester and the WebSocket frames.
import { h, $, fmtTime, escapeHtml } from "../util.js";
import { apiCall } from "../api.js";
import * as log from "../log.js";
import { on } from "../bus.js";
import { setBusy, clearBusy } from "../state.js";
import { linkifyPaths } from "../components/chip.js";
import { jsonBlock } from "../components/json-view.js";
import { events as activity, clear as clearActivity } from "../activity.js";
import { frames } from "../ws.js";
import { navigate } from "../router.js";
import { page, card, button, badge, select, input, field, tabs, empty, errorBox, shotThumb } from "../ui.js";

let offs = [];
let tab = "terminal";
let actFilter = "", wsFilter = "";
const SOURCE_NOTE = { local: "Answered from the local disk library — no Google Flow call.", flow: "Fetched live from Google Flow through the logged-in browser.",
  mixed: "Part local, part fresh from Google Flow.", none: "No data source — pure validation / computation." };
const TABS = [["terminal", "Terminal"], ["log", "Engine log"], ["tester", "API tester"], ["ws", "WebSocket frames"]];

export async function mount(root, params) {
  tab = TABS.some(([k]) => k === params[0]) ? params[0] : "terminal";
  const pane = h("div", { class: "stack m", id: "dev-pane" });
  root.append(page("Developer", "What the API did, what the engine logged, what the server pushes.", [],
    h("div", { class: "stack m" }, tabs(TABS, tab, (k) => navigate(`#/developer/${k}`)), pane)));
  ({ terminal: renderTerminal, log: renderLog, tester: renderTester, ws: renderWs })[tab](pane);
}
export function unmount() { offs.forEach((f) => f()); offs = []; }

/* ---- Terminal: one row per API request ---- */
function renderTerminal(pane) {
  pane.append(h("div", { class: "row l" },
    h("div", { style: { flex: "1 1 260px" } }, input("act-filter", { placeholder: "Filter path, title, result…", value: actFilter, oninput: (e) => { actFilter = e.target.value.trim().toLowerCase(); listActivity(); } })),
    badge("local", "ok"), badge("flow", "flow"), h("span", { class: "faint small", text: "= where the answer came from" }),
    h("span", { class: "spacer" }), button("Clear", { size: "sm", kind: "quiet", onclick: () => clearActivity() })),
    h("div", { class: "term-list", id: "term-list" }));
  listActivity();
  offs.push(on("activity:new", appendActivity), on("activity:reset", listActivity));
}
function actMatches(ev) { return !actFilter || ((ev.path || "") + (ev.title || "") + (ev.summary || "") + (ev.method || "")).toLowerCase().includes(actFilter); }
function listActivity() {
  const list = $("term-list");
  if (!list) return;
  list.innerHTML = "";
  const rows = activity.filter(actMatches);
  if (!rows.length) {
    list.append(h("div", { class: "empty term-empty", text: activity.length ? "No rows match the filter." : "No API calls yet. Every request appears here live: what was asked, the result, and whether it came from the LOCAL library or from GOOGLE FLOW." }));
    return;
  }
  for (const ev of rows) list.append(actItem(ev));
  list.scrollTop = list.scrollHeight;
}
function appendActivity(ev) {
  const list = $("term-list");
  if (!list || !actMatches(ev)) return;
  const e0 = list.querySelector(":scope > .term-empty");
  if (e0) e0.remove();
  const stick = list.scrollHeight - list.scrollTop - list.clientHeight < 100;
  list.append(actItem(ev));
  while (list.childElementCount > 400) list.removeChild(list.firstChild);
  if (stick) list.scrollTop = list.scrollHeight;
}
function actItem(ev) {
  const src = ev.source || "none";
  const item = h("div", { class: "act-item" });
  item.append(
    h("div", { class: "act-row", onclick: () => item.classList.toggle("expanded") },
      h("span", { class: "faint mono small", text: fmtTime(ev.ts) }), h("span", { class: "mono small strong", text: (ev.method || "").toUpperCase() }),
      h("span", { class: "act-what" }, h("span", { class: "t", text: ev.title || ev.path }), h("span", { class: "s" + (ev.ok ? "" : " bad"), text: ev.summary || ev.path || "" })),
      badge(src === "none" ? "—" : src, src === "flow" ? "flow" : src === "local" ? "ok" : ""),
      h("span", { class: "mono small " + (ev.ok ? "faint" : "bad-text"), text: String(ev.status) }), h("span", { class: "faint small mono", text: `${ev.durationMs}ms` })),
    h("div", { class: "act-detail" },
      h("div", { class: "mono small", text: `${(ev.method || "").toUpperCase()} ${ev.path}` }),
      ev.what ? h("div", { class: "small", text: ev.what }) : null,
      h("div", { class: "faint small", text: SOURCE_NOTE[src] || "" }),
      ev.error ? h("div", { class: "bad-text small", text: String(ev.error) }) : null,
      ev.params && Object.keys(ev.params).length ? jsonBlock(ev.params, { title: "request" }) : null));
  return item;
}

/* ---- Engine log ---- */
let lastShot = null;
function renderLog(pane) {
  pane.append(h("div", { class: "row" },
    h("span", { class: "muted small", text: "Every engine log line, live. Windows paths are clickable (they open Explorer). The latest failure screenshot is shown below." }),
    h("span", { class: "spacer" }), button("Clear view", { size: "sm", kind: "quiet", onclick: () => { $("engine-log").innerHTML = ""; } })),
    h("div", { class: "log-box", id: "engine-log" }), h("div", { id: "shot" }));
  for (const e of log.entries) appendLog(e);
  if (lastShot) showShot(lastShot);
  offs.push(on("log", appendLog),
    on("log:history", () => { $("engine-log").innerHTML = ""; for (const e of log.entries) appendLog(e); }),
    on("screenshot", (s) => { lastShot = s; showShot(s); }));
}
function showShot(s) {
  const box = $("shot");
  if (!box) return;
  box.innerHTML = "";
  box.append(card({ title: "Latest failure screenshot", icon: "screenshot_monitor", subtitle: s.name, body: [shotThumb({ url: s.url, label: s.name, tab: "gen" })] }));
}
function appendLog(e) {
  const box = $("engine-log");
  if (!box) return;
  const stick = box.scrollHeight - box.scrollTop - box.clientHeight < 100;
  let level = e.level || "info";
  if (level === "sys") level = "system";
  box.append(h("div", { class: "log-line " + level, html: `<span class="t">${fmtTime(e.timestamp)}</span><span>${linkifyPaths(escapeHtml(e.message || ""))}</span>` }));
  while (box.childElementCount > 400) box.removeChild(box.firstChild);
  if (stick) box.scrollTop = box.scrollHeight;
}

/* ---- API tester ---- */
const TESTER = [
  ["GET", "/api/status", null], ["GET", "/api/processes", null], ["GET", "/api/activity?limit=50", null], ["GET", "/api/ws-history?limit=50", null],
  ["GET", "/api/warmup", null], ["POST", "/api/warmup/run", null], ["GET", "/api/account", null], ["GET", "/api/accounts", null],
  ["GET", "/api/project-list", null], ["GET", "/api/project-list?account=all", null], ["GET", "/api/archives", null],
  ["POST", "/api/project-check", { projectId: "" }], ["GET", "/api/media-gallery?projectId=", null],
  ["GET", "/api/prompt-state", null], ["POST", "/api/clear-prompt", null],
  ["POST", "/api/inject-prompt", { prompt: "A slow pan from @[Start image.png] to @[End image.png]" }],
  ["POST", "/api/apply-references", { references: { start: "", end: "" } }],
  ["POST", "/api/upload-media-local", { filePath: "", projectId: "" }],
  ["POST", "/api/download-jobs", { projectId: "", mediaIds: [], quality: "4k", concurrency: 6 }], ["GET", "/api/download-jobs", null],
  ["GET", "/api/flow-errors?limit=20", null], ["GET", "/api/flow-errors?table=true", null], ["GET", "/api/flow-traffic?limit=20", null],
  ["GET", "/api/project-local-status?projectId=", null], ["GET", "/api/archive-manifest?projectId=", null],
  ["GET", "/api/inspect/project?projectId=", null], ["GET", "/api/inspect/generation?projectId=&uid=", null],
  ["POST", "/api/sync-projects", { mode: "incremental", downloadThumbnails: true }],
  ["POST", "/api/validate-settings", { mode: "video", modelName: "Veo 3.1 - Lite [Lower Priority]", aspectRatio: "9:16", seconds: "6s" }],
  ["POST", "/api/submit-generation-tracked", { prompt: "…", settings: { mode: "video", subMode: "frames", modelName: "Veo 3.1 - Lite [Lower Priority]", aspectRatio: "9:16", quantity: "x1" } }],
  ["POST", "/api/generate-and-return", { prompt: "…", settings: { mode: "image", modelName: "Nano Banana 2.1", aspectRatio: "1:1", quantity: "x1" } }],
  ["GET", "/api/generation-job?jobId=", null], ["GET", "/api/project-gallery", null], ["POST", "/api/gallery-sync", {}],
  ["POST", "/api/project-refresh", { autoDownload: true }], ["POST", "/api/project-scan", { inject: false, thumbnails: true }],
  ["POST", "/api/restore-missing", { projectId: "" }], ["POST", "/api/open-project", { projectId: "" }], ["POST", "/api/download-clip", { mediaName: "", projectId: "" }],
  ["GET", "/api/generations", null], ["GET", "/api/uploads", null], ["POST", "/api/download-project", { likedOnly: false }], ["GET", "/api/flow-location", null], ["GET", "/api/paths", null],
];
function renderTester(pane) {
  const path = input("t-path", { mono: true, spellcheck: false });
  const body = h("textarea", { class: "textarea mono", id: "t-body", rows: 7, spellcheck: false });
  const out = h("div", { id: "t-out", class: "stack" });
  const sel = select("t-endpoint", TESTER.map(([m, p], i) => [String(i), `${m} ${p}`]), "0", { onchange: () => pick(+sel.value) });
  const pick = (i) => { const [m, p, b] = TESTER[i]; path.value = p; body.value = b ? JSON.stringify(b, null, 2) : ""; body.disabled = m === "GET"; };
  pane.append(card({ body: [
    h("div", { class: "form-grid", style: { gridTemplateColumns: "minmax(220px, 1fr) minmax(260px, 2fr)" } }, field("Endpoint", sel), field("Path", path)),
    field("Body (JSON)", body), h("div", { id: "t-err" }),
    h("div", { class: "row" }, button("Send", { icon: "send", kind: "primary", id: "t-send", onclick: async (e) => {
      $("t-err").innerHTML = "";
      const [m] = TESTER[+sel.value];
      let b = null;
      const raw = body.value.trim();
      if (raw && m !== "GET") { try { b = JSON.parse(raw); } catch (x) { $("t-err").append(errorBox("Invalid JSON: " + x.message)); return; } }
      const btn = setBusy(e.currentTarget, "Sending…");
      const t0 = performance.now();
      const r = await apiCall(path.value, m, b);
      clearBusy(btn);
      out.innerHTML = "";
      if (r.success === false) out.append(errorBox(r.error, r.screenshot));
      out.append(jsonBlock(r, { title: `${m} ${path.value} · ${Math.round(performance.now() - t0)} ms` }));
    } })), out] }));
  pick(0);
}

/* ---- WebSocket frames ---- */
let history = [];
function renderWs(pane) {
  pane.append(h("div", { class: "row l" },
    h("div", { style: { flex: "1 1 260px" } }, input("ws-filter", { placeholder: "type (progress, archive, download, activity, …)", value: wsFilter, oninput: (e) => { wsFilter = e.target.value.trim().toLowerCase(); listFrames(); } })),
    h("span", { class: "faint small", text: "Everything the server pushes except status/log · newest first · click a row for the JSON" }),
    h("span", { class: "spacer" }), h("span", { class: "badge", id: "ws-count", text: "0" })),
    h("div", { class: "frame-list", id: "ws-frames" }));
  apiCall("/api/ws-history?limit=200", "GET").then((r) => { history = r.success ? (r.frames || []) : []; listFrames(); });
  offs.push(on("ws:frame", appendFrame));
}
function allFrames() {
  const seen = new Set(), out = [];
  for (const f of [...history, ...frames]) {
    const k = f.type + "|" + JSON.stringify(f.data);
    if (seen.has(k)) continue;
    seen.add(k); out.push(f);
  }
  return out;
}
function summaryOf(f) {
  const d = f.data || {};
  if (f.type === "progress") return `${d.kind} · ${d.phase} · ${d.message}`;
  if (f.type === "activity" || f.type === "activity-start") return `${d.method} ${d.path}${d.status ? " → " + d.status : ""}`;
  if (f.type === "archive") return `${d.status} · ${d.done}/${d.total}`;
  if (f.type === "download") return `${d.status} · ${(d.counts || {}).done || 0}/${(d.items || []).length} saved`;
  if (f.type === "activity-history") return `${Array.isArray(d) ? d.length : 0} past requests`;
  return JSON.stringify(d).slice(0, 140);
}
function frameRow(f) {
  const item = h("div", { class: "frame", dataset: { type: f.type } });
  item.append(h("div", { class: "frame-row", onclick: () => { const open = item.querySelector(".json-wrap"); if (open) open.remove(); else item.append(jsonBlock(f.data, { title: f.type })); } },
    h("span", { class: "faint mono small", text: fmtTime(f.ts) }), badge(f.type), h("span", { class: "sum", text: summaryOf(f) })));
  return item;
}
function listFrames() {
  const box = $("ws-frames");
  if (!box) return;
  const rows = allFrames().filter((f) => !wsFilter || f.type.toLowerCase().includes(wsFilter)).slice(-200).reverse();
  $("ws-count").textContent = String(rows.length);
  box.innerHTML = "";
  if (!rows.length) { box.append(empty("No frames yet.")); return; }
  for (const f of rows) box.append(frameRow(f));
}
function appendFrame(f) {
  const box = $("ws-frames");
  if (!box) return;
  if (wsFilter && !f.type.toLowerCase().includes(wsFilter)) return;
  const e0 = box.querySelector(":scope > .empty");
  if (e0) e0.remove();
  box.prepend(frameRow(f));
  while (box.childElementCount > 200) box.removeChild(box.lastChild);
  $("ws-count").textContent = String(box.childElementCount);
}
