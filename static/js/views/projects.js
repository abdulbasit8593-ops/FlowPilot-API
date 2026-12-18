// Projects: the Google account's projects on Flow, with their cover, what is
// archived on this PC and whether Flow has anything newer.
import { h, $, timeAgo } from "../util.js";
import { apiCall } from "../api.js";
import * as log from "../log.js";
import { on } from "../bus.js";
import { status, setBusy, clearBusy, applyGating, prefs } from "../state.js";
import { pathChip } from "../components/chip.js";
import { navigate } from "../router.js";
import { handleThumbnailsFrame } from "../procs.js";
import { page, card, button, badge, select, input, empty, icon } from "../ui.js";

let offs = [];
let projects = [];            // /api/project-list rows (non-deleted)
let archives = new Map();     // projectId -> /api/archives row
let account = null;           // the Google account signed in to Flow (from /api/project-list)
let otherCount = 0;           // projects that belong to other accounts
let filter = prefs.get("projects.filter", "all");
let showAll = prefs.get("projects.allAccounts", false);
let query = "";
let checking = false;
const AUTO_CHECK_AFTER_MS = 2 * 60 * 1000;

export async function mount(root) {
  root.append(page("Projects", "The projects of the Google account signed in to Flow. Opening this page checks Flow for new, changed and deleted projects.",
    [button("New project", { icon: "add", needsBrowser: true, id: "pj-new", onclick: newProject }),
     button("Check for changes", { icon: "sync", kind: "primary", needsBrowser: true, id: "pj-sync", title: "Read the project list from Flow until the first unchanged project", onclick: (e) => sync("incremental", e.currentTarget) })],
    card({
      body: [
        h("div", { class: "row l" },
          h("div", { style: { flex: "1 1 260px" } }, input("pj-search", { placeholder: "Search by name, PRJ id or Flow id…", oninput: (e) => { query = e.target.value.trim().toLowerCase(); render(); } })),
          h("div", { style: { width: "220px" } }, select("pj-filter", [["all", "All projects"], ["archived", "Archived"], ["not-archived", "Not archived"], ["stale", "Archive behind Flow"], ["missing", "With missing files"]], filter,
            { onchange: (e) => { filter = e.target.value; prefs.set("projects.filter", filter); render(); } })),
          h("span", { class: "badge", id: "pj-count", title: "projects shown", text: "0" }),
          button("Full re-sync", { size: "sm", kind: "quiet", needsBrowser: true, id: "pj-resync", title: "Read the whole project list from Flow and mark deleted projects", onclick: (e) => sync("full", e.currentTarget) }),
          button("Re-save covers", { size: "sm", kind: "quiet", needsBrowser: true, id: "pj-thumbs", title: "Save every project's cover image again", onclick: saveThumbs })),
        h("div", { class: "row" },
          h("span", { class: "muted small", id: "pj-status", text: "Loading the local library…" }),
          h("span", { class: "spacer" }),
          h("label", { class: "check hidden", id: "pj-all-wrap" },
            h("input", { type: "checkbox", id: "pj-all", checked: showAll || undefined, onchange: (e) => { showAll = e.target.checked; prefs.set("projects.allAccounts", showAll); load(); } }),
            h("span", { id: "pj-all-text", text: "show other accounts' projects" }))),
        h("div", { class: "muted small hidden", id: "pj-thumbs-line" }),
      ],
    }),
    h("div", { class: "project-grid", id: "projects-grid" })));
  applyGating();
  await load();
  offs.push(on("status", () => { applyGating(); markOpen(); }), on("thumbnails", onThumbs), on("projects:changed", load));
  autoCheck();
}
export function unmount() { offs.forEach((f) => f()); offs = []; }

async function load() {
  const [pl, ar] = await Promise.all([apiCall(`/api/project-list?account=${showAll ? "all" : "current"}`, "GET"), apiCall("/api/archives", "GET")]);
  archives = new Map((ar.archives || []).map((a) => [a.projectId, a]));
  account = pl.account || null;
  if (pl.success && Array.isArray(pl.projects)) {
    projects = pl.projects.filter((p) => !p.deleted);
    if (!showAll) otherCount = pl.otherAccountsProjects || 0;
  } else projects = [];
  renderStatus();
  render();
}
function renderStatus(extra) {
  const stat = $("pj-status");
  if (!stat) return;
  const archivedHere = projects.filter((p) => archives.has(p.projectId)).length;
  const behind = projects.filter((p) => p.stale).length;
  stat.textContent = extra || (`${projects.length} project(s) · ${account ? account.email : "account not known yet"} · ${archivedHere} archived`
    + (behind ? ` · ${behind} archive(s) behind Flow` : "")
    + (account && account.projectsSyncedAt ? ` · list checked ${timeAgo(account.projectsSyncedAt)}` : " · never synced"));
  const wrap = $("pj-all-wrap");
  if (wrap) {
    wrap.classList.toggle("hidden", !otherCount && !showAll);
    $("pj-all-text").textContent = `show other accounts' projects${otherCount ? ` (${otherCount})` : ""}`;
  }
}
async function autoCheck() {
  if (!status.browserRunning || checking) return;
  const last = account && account.projectsSyncedAt ? new Date(account.projectsSyncedAt).getTime() : 0;
  if (Date.now() - last < AUTO_CHECK_AFTER_MS) return;
  const w = await apiCall("/api/warmup", "GET");
  if (w.success && w.warmup && w.warmup.state === "running") return;
  await sync("incremental", null, true);
}
function stateOf(p) {
  const a = archives.get(p.projectId);
  if (!a) return { tone: "off", text: "not archived", a: null };
  if (a.manifestError) return { tone: "bad", text: "manifest unreadable", a };
  if (a.missingCount) return { tone: "bad", text: `${a.mediaOnDisk} local · ${a.missingCount} missing`, a };
  return { tone: a.mediaOnDisk ? "ok" : "", text: `archived · ${a.mediaOnDisk} local`, a };
}
function visible() {
  return projects.filter((p) => {
    const a = archives.get(p.projectId);
    if (filter === "archived" && !a) return false;
    if (filter === "not-archived" && a) return false;
    if (filter === "missing" && !(a && a.missingCount)) return false;
    if (filter === "stale" && !p.stale) return false;
    if (query && !((p.name || "").toLowerCase().includes(query) || p.projectId.includes(query) || (p.uid || "").toLowerCase().includes(query))) return false;
    return true;
  });
}
function render() {
  const grid = $("projects-grid");
  if (!grid) return;
  const list = visible();
  $("pj-count").textContent = `${list.length}${list.length !== projects.length ? " / " + projects.length : ""}`;
  grid.innerHTML = "";
  if (!list.length) {
    grid.append(empty(projects.length ? "No project matches." : (account ? "No projects in this account yet." : "No projects yet - the list fills in once Google Flow says who is signed in.")));
    return;
  }
  for (const p of list) grid.append(projectCard(p));
  markOpen();
  applyGating();
}
function projectCard(p) {
  const st = stateOf(p);
  const a = st.a;
  const foreign = account && p.owner && p.owner !== account.gaiaId;
  const cover = h("div", { class: "project-cover" });
  if (p.thumbnailUrl) {
    const img = h("img", { loading: "lazy", decoding: "async", src: p.thumbnailUrl, alt: "" });
    img.addEventListener("error", () => { img.remove(); cover.append(icon("image", "lg")); });
    cover.append(img);
  } else cover.append(icon("image", "lg"));
  return h("div", { class: "project-card", dataset: { pid: p.projectId },
      onclick: (ev) => { if (ev.target.closest("button")) return; navigate(`#/project/${p.projectId}`); } },
    cover,
    h("div", { class: "project-body" },
      h("div", { class: "project-name" + (p.isNamed ? "" : " untitled"), title: p.name || p.projectId, text: p.name || "(untitled)" }),
      h("div", { class: "row small faint" }, h("span", { class: "mono", text: p.uid || "—" }), h("span", { class: "mono", title: p.projectId, text: p.projectId.slice(0, 8) + "…" }),
        p.generationCount != null ? h("span", { text: `${p.generationCount} gen` }) : null),
      h("div", { class: "row" }, badge(st.text, st.tone),
        p.stale ? badge(`${p.newOnFlow || "new"} new on Flow`, "warn") : null,
        foreign ? badge(p.ownerEmail ? `account: ${p.ownerEmail}` : "another account") : (showAll && !p.owner ? badge("account unknown", "off") : null)),
      h("div", { class: "faint small", text: a ? `archive updated ${timeAgo(a.updatedAt || a.archivedAt)}` : (p.updatedAt ? `created or renamed ${timeAgo(p.updatedAt)}` : "") })),
    foreign ? h("div", { class: "project-actions faint small", text: "Sign in to Flow with this account to open it." }) :
    h("div", { class: "project-actions" },
      button("Open in Flow", { size: "sm", needsBrowser: true, title: "Navigate the generation tab to this project on Flow",
        onclick: async (e) => { const b = setBusy(e.currentTarget, "Opening…"); const r = await apiCall("/api/open-project", "POST", { projectId: p.projectId }); clearBusy(b);
          if (r.success) { log.local("success", `Opened ${p.name || p.projectId} on Flow.`); navigate(`#/project/${p.projectId}`); } } }),
      h("span", { class: "spacer" }),
      button("", { icon: "edit", size: "sm", kind: "quiet", needsBrowser: true, title: "Rename on Flow",
        onclick: async (e) => { const next = window.prompt(`Rename "${p.name || p.projectId}" to:`, p.name || ""); if (next == null || !next.trim()) return;
          const b = setBusy(e.currentTarget, "…"); const r = await apiCall("/api/rename-project", "POST", { projectId: p.projectId, name: next.trim() }); clearBusy(b);
          if (r.success) { p.name = r.name || next.trim(); p.isNamed = true; render(); } } }),
      button("", { icon: "delete", size: "sm", kind: "danger", needsBrowser: true, title: "Delete on Flow",
        onclick: async (e) => { if (!window.confirm(`Delete "${p.name || p.projectId}" permanently on Flow?`)) return;
          const b = setBusy(e.currentTarget, "…"); const r = await apiCall("/api/delete-project", "POST", { projectId: p.projectId, confirm: true }); clearBusy(b);
          if (r.success) { projects = projects.filter((x) => x.projectId !== p.projectId); render(); } } })));
}
function markOpen() {
  const open = status.location && status.location.projectId;
  document.querySelectorAll(".project-card").forEach((c) => c.classList.toggle("open", c.dataset.pid === open));
}
async function sync(mode, btn, auto) {
  if (checking) return;
  checking = true;
  if (btn) setBusy(btn, mode === "full" ? "Re-syncing…" : "Checking…");
  renderStatus(mode === "full" ? "Reading the whole project list from Google Flow…" : "Checking Google Flow for new, changed and deleted projects…");
  const res = await apiCall("/api/sync-projects", "POST", { mode, downloadThumbnails: true });
  if (btn) clearBusy(btn);
  checking = false;
  if (res.success) {
    const n = (res.added || []).length, d = (res.deleted || []).length, c = (res.changed || []).length;
    if (n || d || c || !auto) log.local("success", `Project list (${res.mode}): ${res.listed} read from Flow · ${n} new · ${c} renamed · ${d} deleted.`);
    await load();
  } else renderStatus("Could not check Flow: " + (res.error || "unknown"));
}
async function saveThumbs(e) {
  const b = setBusy(e.currentTarget, "Starting…");
  const res = await apiCall("/api/download-project-thumbnails", "POST", { refresh: false, force: true });
  clearBusy(b);
  if (res.success) { log.local("info", `Cover job ${res.jobId} started - progress in Running now.`); handleThumbnailsFrame(res.status); }
}
function onThumbs(s) {
  const line = $("pj-thumbs-line");
  if (!line) return;
  line.classList.remove("hidden");
  line.innerHTML = "";
  if (s.status === "complete" || s.status === "failed") {
    line.append(document.createTextNode(`Covers: ${s.saved} saved, ${s.skipped} already had, ${s.failed} failed → `), pathChip(s.directory, false));
    if (s.status === "complete") load();
  } else line.textContent = `Covers: ${s.status} ${s.done}/${s.total}`;
}
async function newProject(e) {
  const b = setBusy(e.currentTarget, "Creating…");
  const res = await apiCall("/api/create-project", "POST");
  clearBusy(b);
  if (res.success) { log.local("success", `Created project ${res.projectId} - the generation tab is inside it now.`); await load(); }
  else if (/already being created/i.test(res.error || "")) log.local("warn", "A project is already being created - wait for it instead of clicking again.");
}
