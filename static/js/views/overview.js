// Overview: is everything healthy (Chrome, the two Flow tabs, the account and
// its credits, the warm-up), what is running, and where things are on disk.
import { h, $, fmtTime, timeAgo, fmtBytes, put } from "../util.js";
import { apiCall, counters } from "../api.js";
import * as log from "../log.js";
import { on } from "../bus.js";
import { status, setBusy, clearBusy, applyGating, openedAt } from "../state.js";
import { pathChip } from "../components/chip.js";
import { procs } from "../procs.js";
import { frames as liveFrames } from "../ws.js";
import { navigate } from "../router.js";
import * as warmup from "../components/warmup.js";
import { page, card, button, badge, stat, kv, empty, notice, progress, icon, statusTone } from "../ui.js";

let offs = [];
let library = { projects: 0, archived: 0, clips: 0, local: 0, bytes: 0, lastSync: null, names: new Map() };
let lastFlow = null;
const ICON = { scan: "search", refresh: "sync", archive: "download", "gallery-sync": "photo_library", restore: "restore",
  generation: "auto_awesome", upload: "upload", job: "rocket_launch", thumbnails: "image", download: "download", warmup: "sync_saved_locally" };

export async function mount(root) {
  root.append(page("Overview", "Is everything healthy, what is running, and where your files are.",
    [h("span", { id: "ov-chrome-btn" })],
    card({ title: "Status", icon: "monitor_heart", bodyId: "ov-status", body: [] }),
    h("div", { class: "grid two" },
      card({ title: "Google Flow account", icon: "account_circle", bodyId: "ov-account", body: [],
        actions: [button("Refresh credits", { icon: "refresh", size: "sm", needsBrowser: true, id: "ov-acct-refresh", title: "Ask Flow for the balance (no clicks in Chrome)",
          onclick: async (e) => { const b = setBusy(e.currentTarget, "Reading…"); const r = await apiCall("/api/account/refresh", "POST"); clearBusy(b);
            if (r.success) log.local("success", `Account: ${r.account.name} · ${r.account.creditsText || "credits unknown"}`); } }),
          button("Plan & links", { size: "sm", kind: "quiet", needsBrowser: true, title: "Open Flow's account panel for the plan links and the watermark setting (about 2 s on the generation tab)",
            onclick: async (e) => { const b = setBusy(e.currentTarget, "Reading…"); await apiCall("/api/account/refresh", "POST", { panel: true }); clearBusy(b); } })] }),
      card({ title: "Warm-up", icon: "sync_saved_locally", bodyId: "ov-warmup", body: [],
        actions: [button("Run again", { icon: "refresh", size: "sm", needsBrowser: true, onclick: async (e) => { const b = setBusy(e.currentTarget, "Starting…"); await apiCall("/api/warmup/run", "POST"); clearBusy(b); } })] })),
    h("div", { class: "grid two" },
      card({ title: "Library", icon: "photo_library", bodyId: "ov-lib", body: [empty("Loading…", true)],
        actions: [button("Check for changes", { icon: "sync", size: "sm", needsBrowser: true, onclick: syncProjects }), button("Browse", { size: "sm", kind: "quiet", onclick: () => navigate("#/projects") })] }),
      card({ title: "Running now", icon: "pending", bodyId: "ov-procs", flush: true, body: [],
        actions: [button("Activity", { size: "sm", kind: "quiet", onclick: () => navigate("#/activity") })] })),
    h("div", { class: "grid two" },
      card({ title: "Recently finished", icon: "history", bodyId: "ov-recent", flush: true, body: [] }),
      card({ title: "Warnings and errors", icon: "warning", bodyId: "ov-warn", flush: true, body: [],
        actions: [button("Engine log", { size: "sm", kind: "quiet", onclick: () => navigate("#/developer/log") })] })),
    h("div", { class: "grid two" },
      card({ title: "Data on this PC", icon: "folder", bodyId: "ov-paths", body: [empty("Loading…", true)],
        actions: [button("Settings", { size: "sm", kind: "quiet", onclick: () => navigate("#/settings") })] }),
      card({ title: "This session", icon: "schedule", bodyId: "ov-since", body: [] }))));
  renderStatus(); renderAccount(); renderWarmup(); renderProcs(); renderWarnings(); renderSince(); renderRecent();
  offs.push(on("status", () => { renderStatus(); renderAccount(); }), on("procs:changed", () => { renderProcs(); renderSince(); }),
    on("log", renderWarnings), on("log:history", renderWarnings), on("api:call", renderSince), on("warmup", renderWarmup),
    on("flowLocation", (r) => { lastFlow = r; renderStatus(); }), on("ws:frame", renderRecent), on("projects:changed", loadLibrary));
  applyGating();
  await Promise.all([loadPaths(), loadLibrary()]);
}
export function unmount() { offs.forEach((f) => f()); offs = []; }

function renderStatus() {
  const box = $("ov-status");
  if (!box) return;
  const loc = status.location || {}, hh = (lastFlow && lastFlow.health) || {}, sc = (lastFlow && lastFlow.scanTab) || {};
  const btn = $("ov-chrome-btn");
  if (btn) {
    btn.innerHTML = "";
    btn.append(status.browserRunning
      ? button("Close Chrome", { icon: "close", onclick: async (e) => { const b = setBusy(e.currentTarget, "Closing…"); await apiCall("/api/close", "POST"); clearBusy(b); } })
      : button("Launch Chrome", { icon: "play_arrow", kind: "primary", onclick: async (e) => { const b = setBusy(e.currentTarget, "Launching…"); await apiCall("/api/launch", "POST"); clearBusy(b); } }));
  }
  const pid = loc.projectId;
  const name = pid ? (library.names.get(pid) || pid.slice(0, 8) + "…") : null;
  const health = hh.state && hh.state !== "ok" ? (hh.state === "auth" ? "sign-in needed" : hh.state) : null;
  const job = status.activeJob;
  box.innerHTML = "";
  box.append(h("div", { class: "stats" },
    stat(status.browserRunning ? "Running" : "Closed", "Chrome", status.browserRunning ? "signed-in profile" : "launch it to use Flow", status.browserRunning ? "ok" : ""),
    stat(!status.browserRunning ? "—" : name || loc.label || loc.area || "—", "Generation tab",
      !status.browserRunning ? "prompts, settings, Generate" : health ? "Flow says: " + health : pid ? h("a", { href: "#/project/" + pid, text: "open this project →" }) : "not inside a project",
      health ? "warn" : pid ? "ok" : ""),
    stat(!status.browserRunning ? "—" : sc.open ? ((sc.location || {}).label || (sc.location || {}).area || "open") : "closed", "Scan tab",
      sc.open ? "scans, downloads and archives run here" : "opens on the first scan"),
    stat(String(status.queueSize || 0), "Queued jobs", job ? "working: " + (job.progress || "…").replace(/_/g, " ") : "idle", job ? "flow" : "")));
}

function renderAccount() {
  const box = $("ov-account");
  if (!box) return;
  const a = status.account;
  box.innerHTML = "";
  if (!status.browserRunning) { box.append(empty("Launch Chrome to see who is signed in to Google Flow.", true)); return; }
  if (!a || !a.signedIn) {
    box.append(notice("warn", "person_off", a && a.signedIn === false
      ? "Nobody is signed in to Google Flow in the automated Chrome. Sign in there once; the API then works unattended."
      : "Account not known yet - Google Flow names it as soon as a Flow page loads."));
    return;
  }
  put(box,
    h("div", { class: "row l nowrap" },
      a.avatar ? h("img", { src: a.avatar, alt: "", style: { width: "48px", height: "48px", borderRadius: "50%", flex: "none" } }) : icon("account_circle", "lg"),
      h("div", { class: "stack xs", style: { minWidth: "0" } },
        h("div", { class: "row" }, h("span", { class: "strong", text: a.name || "—" }), a.tier ? badge(a.tier, "flow") : null),
        h("span", { class: "muted small truncate", text: a.email || "" }))),
    h("div", { class: "stats" },
      stat(a.credits != null ? a.credits.toLocaleString() : "—", "credits", a.creditsAt ? "as of " + new Date(a.creditsAt).toLocaleTimeString() : "press Refresh credits"),
      stat(a.tier || "—", "plan", a.renewsAt ? "renews " + new Date(a.renewsAt).toLocaleDateString() : ""),
      stat(a.watermark == null ? "—" : a.watermark ? "on" : "off", "visible watermark", "Plan & links reads it")),
    a.knownAccounts > 1 ? notice("info", "group", `${a.knownAccounts} Google accounts have used Flow on this PC. Only this account's projects are listed (Projects → show other accounts).`) : null,
    h("div", { class: "row" },
      a.creditsUrl ? h("a", { class: "btn sm quiet", href: a.creditsUrl, target: "_blank", rel: "noopener" }, "Credits & activity ↗") : null,
      a.manageSubscriptionUrl ? h("a", { class: "btn sm quiet", href: a.manageSubscriptionUrl, target: "_blank", rel: "noopener" }, "Manage subscription ↗") : null,
      a.switchAccountUrl ? h("a", { class: "btn sm quiet", href: a.switchAccountUrl, target: "_blank", rel: "noopener" }, "Switch account ↗") : null,
      a.error ? h("span", { class: "bad-text small", text: a.error }) : null));
  applyGating();
}

function renderWarmup() {
  const box = $("ov-warmup");
  if (!box) return;
  const w = warmup.current();
  box.innerHTML = "";
  if (!w) { box.append(empty("Not run yet.", true)); return; }
  const steps = w.steps || [];
  const done = steps.filter((s) => s.status === "done").length;
  put(box,
    h("div", { class: "row" }, badge(w.state, statusTone(w.state === "ready" ? "ok" : w.state === "running" ? "running" : w.state)),
      h("span", { class: "muted small", text: w.finishedAt ? `finished ${timeAgo(w.finishedAt)} · ${warmup.summaryText(w)}` : w.state === "running" ? `${done}/${steps.length} steps` : "" })),
    w.state === "running" ? progress((100 * done) / Math.max(1, steps.length), "flow") : null,
    h("div", { class: "stack s" }, ...steps.map((s) => h("div", { class: "row nowrap small" },
      icon(s.status === "done" ? "check_circle" : s.status === "failed" ? "error" : s.status === "running" ? "progress_activity" : "radio_button_unchecked",
        "sm " + (s.status === "done" ? "ok-text" : s.status === "failed" ? "bad-text" : s.status === "running" ? "spin" : "faint")),
      h("span", { style: { width: "190px", flex: "none" }, text: s.label }), h("span", { class: "muted truncate", text: s.detail || "" })))));
}

async function loadLibrary() {
  const [pl, ar] = await Promise.all([apiCall("/api/project-list", "GET"), apiCall("/api/archives", "GET")]);
  const box = $("ov-lib");
  if (!box) return;
  const projects = (pl.projects || []).filter((p) => !p.deleted);
  const archives = ar.archives || [];
  library = {
    projects: projects.length, archived: archives.length,
    clips: archives.reduce((a, x) => a + (x.clipCount || 0), 0), local: archives.reduce((a, x) => a + (x.mediaOnDisk || 0), 0),
    bytes: archives.reduce((a, x) => a + (x.mediaBytes || 0), 0),
    lastSync: (pl.account && pl.account.projectsSyncedAt) || null,
    names: new Map(projects.map((p) => [p.projectId, p.name || p.uid || p.projectId.slice(0, 8) + "…"])),
  };
  box.innerHTML = "";
  put(box,
    h("div", { class: "stats" },
      stat(library.projects, "projects", pl.account ? pl.account.email : "in the local library"),
      stat(library.archived, "archived", "manifest on disk"),
      stat(library.local, "files on disk", `of ${library.clips} known${library.bytes ? " · " + fmtBytes(library.bytes) : ""}`, "ok"),
      stat(library.clips - library.local, "on Flow only", "known, not downloaded", "flow")),
    h("div", { class: "faint small", text: library.lastSync ? `Project list checked against Flow ${timeAgo(library.lastSync)}.` : "The project list has not been read from Flow yet." }),
    archives.length
      ? h("div", { class: "stack s" }, ...archives.slice().sort((a, b) => String(b.updatedAt || b.archivedAt).localeCompare(String(a.updatedAt || a.archivedAt))).slice(0, 5).map((a) =>
          h("a", { class: "row nowrap", href: "#/project/" + a.projectId },
            icon("folder_open", "sm faint"), h("span", { class: "truncate", style: { flex: "1" }, text: library.names.get(a.projectId) || a.projectUid || a.projectId }),
            a.missingCount ? badge(`${a.missingCount} missing`, "bad") : null,
            h("span", { class: "faint small", text: `${a.mediaOnDisk || 0}/${a.clipCount || 0} local · ${timeAgo(a.updatedAt || a.archivedAt)}` }))))
      : empty("Nothing archived yet. Open a project and press Full rescan or Download all.", true));
  renderStatus();
  applyGating();
}
async function syncProjects(e) {
  const b = setBusy(e.currentTarget, "Checking…");
  const r = await apiCall("/api/sync-projects", "POST", { mode: "incremental", downloadThumbnails: true });
  clearBusy(b);
  if (r.success) { log.local("success", `Project list: ${(r.added || []).length} new, ${(r.deleted || []).length} deleted.`); loadLibrary(); }
}

function renderProcs() {
  const box = $("ov-procs");
  if (!box) return;
  box.innerHTML = "";
  const items = [...procs.values()].filter((p) => !p.done).sort((a, b) => b.ts - a.ts);
  if (!items.length) { box.append(empty("Nothing running. Scans, downloads, uploads and generations (even ones started by hand in Chrome) appear here live.")); return; }
  const list = h("div", { class: "list" });
  for (const p of items) list.append(h("div", { class: "list-row" },
    icon(ICON[p.kind] || "bolt", "faint"),
    h("div", { class: "main-col" }, h("span", { class: "truncate", text: p.title || "" }), h("span", { class: "faint small", html: p.detail || "" }),
      p.progress != null ? progress(p.progress, "flow") : null),
    badge(p.kind || "task", "flow")));
  box.append(list);
}
// The last finished runs, from the frames this page received (Activity has the full story).
function renderRecent() {
  const box = $("ov-recent");
  if (!box) return;
  const done = [], seen = new Set();
  for (let i = liveFrames.length - 1; i >= 0 && done.length < 8; i--) {
    const f = liveFrames[i], d = f.data || {};
    let key = null, title = null, ok = null, kind = f.type;
    if (f.type === "progress" && d.done) { key = "p:" + d.jobId; kind = d.kind; title = `${d.kind} ${d.projectId ? (library.names.get(d.projectId) || d.projectId.slice(0, 8) + "…") : ""} — ${d.message || ""}`; ok = d.ok !== false; }
    else if (f.type === "generation" && ["complete", "partial", "failed", "lost", "timeout"].includes(d.status)) { key = "g:" + d.generationId; kind = "generation"; title = `${d.mode === "video" ? "Video" : "Image"}: ${(d.prompt || "").slice(0, 70)} — ${d.status}`; ok = d.status === "complete"; }
    else if (f.type === "upload" && ["complete", "failed", "lost", "timeout"].includes(d.status)) { key = "u:" + (d.uploadId || d.filename); kind = "upload"; title = `Upload ${d.filename} — ${d.status}`; ok = d.status === "complete"; }
    else if (f.type === "download" && d.status === "done") { key = "d:" + d.batchId; kind = "download"; const c = d.counts || {}; title = `Download ${(d.items || []).length} × ${String(d.quality).toUpperCase()} — ${c.done || 0} saved${c.failed ? ", " + c.failed + " failed" : ""}`; ok = !c.failed; }
    else if (f.type === "archive" && (d.status === "complete" || d.status === "failed")) { key = "a:" + d.projectId + d.startedAt; kind = d.kind || "archive"; title = `${d.kind === "gallery-sync" ? "Gallery sync" : "Archive"} ${library.names.get(d.projectId) || ""} — ${d.done}/${d.total} files`; ok = d.status === "complete"; }
    if (!key || seen.has(key)) continue;
    seen.add(key);
    done.push({ kind, title, ok, ts: f.ts });
  }
  box.innerHTML = "";
  if (!done.length) { box.append(empty("Nothing finished since this page opened. Activity keeps the whole history.")); return; }
  const list = h("div", { class: "list" });
  for (const r of done) list.append(h("div", { class: "list-row" },
    icon(r.ok ? "check_circle" : "error", r.ok ? "ok-text" : "bad-text"),
    h("span", { class: "truncate", style: { flex: "1" }, text: r.title }), badge(r.kind), h("span", { class: "faint small mono", text: fmtTime(r.ts) })));
  box.append(list);
}
async function loadPaths() {
  const r = await apiCall("/api/paths", "GET");
  const box = $("ov-paths");
  if (!box) return;
  box.innerHTML = "";
  if (!r.success) { box.append(empty("Paths unavailable: " + r.error, true)); return; }
  const openable = r.openable || {};
  box.append(h("div", { class: "kv" }, ...Object.entries(r.paths || {}).flatMap(([k, v]) =>
    [h("span", { class: "k", text: k }), h("span", { class: "v paths-row", dataset: { k } }, pathChip(v, false, !!openable[k]))])));
}
function renderWarnings() {
  const box = $("ov-warn");
  if (!box) return;
  box.innerHTML = "";
  const list = log.recent(["warn", "error"], 8);
  if (!list.length) { box.append(empty("No warnings or errors in this session's log.")); return; }
  const l = h("div", { class: "list" });
  for (const e of list) l.append(h("div", { class: "list-row small" },
    icon(e.level === "error" ? "error" : "warning", "sm " + (e.level === "error" ? "bad-text" : "warn-text")),
    h("span", { class: "faint mono", text: fmtTime(e.timestamp) }), h("span", { class: "clamp", style: { flex: "1" }, text: e.message })));
  box.append(l);
}
function renderSince() {
  const box = $("ov-since");
  if (!box) return;
  box.innerHTML = "";
  box.append(kv([
    ["page opened", `${timeAgo(openedAt)} (${fmtTime(openedAt)})`],
    ["API calls", `${counters.calls} (${counters.errors} failed)`],
    ["processes seen", String(procs.size)],
  ]));
}
