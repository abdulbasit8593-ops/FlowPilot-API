import { emit } from "./bus.js";

export const openedAt = new Date().toISOString();

// The live status frame (browser, queue, where the generation tab is).
export const status = { browserRunning: false, activeUrl: null, flowState: null, queueSize: 0, activeJob: null,
  location: { area: "offline", projectId: null } };
export function setStatus(d) {
  Object.assign(status, d || {});
  status.location = (d && d.location) || { area: d && d.browserRunning ? "other" : "offline", projectId: null };
  applyGating();
  emit("status", status);
}
export function applyGating() {
  document.querySelectorAll("[data-needs-browser]").forEach((b) => {
    b.disabled = !status.browserRunning || b.dataset.busy === "1";
  });
}
// The element most recently made busy. Handlers that read e.currentTarget
// AFTER an await get null (the event has finished dispatching), so
// clearBusy(null) falls back to this - a stuck "Applying..." button is a bug.
let lastBusy = null;
export function setBusy(btn, label) {
  if (!btn) return null;
  lastBusy = btn;
  btn.dataset.busy = "1";
  if (btn._idle === undefined) btn._idle = btn.innerHTML;
  btn.innerHTML = "";
  btn.innerHTML = '<svg class="ic sm spin" aria-hidden="true"><use href="#ph-circle-notch"/></svg>';   // Phosphor sprite (index.html)
  btn.append(document.createTextNode(label || ""));
  btn.disabled = true;
  return btn;
}
export function clearBusy(btn) {
  btn = btn || lastBusy;
  if (!btn) return;
  if (btn === lastBusy) lastBusy = null;
  if (btn._idle !== undefined) { btn.innerHTML = btn._idle; btn._idle = undefined; }
  delete btn.dataset.busy;
  btn.disabled = false;
  applyGating();
}

// The project the Project workspace shows - local-first (sub-project 1's detailStore).
export const RENDER_CAP = 60;
export const project = { pid: null, hash: null, byUid: new Map(), order: [], shown: RENDER_CAP,
  localStatus: null, meta: null, openedUids: null, lastLoadedAt: null };
export function resetProject(pid) {
  project.pid = pid; if (pid) prefs.set("project.last", pid); project.hash = null; project.byUid = new Map(); project.order = []; project.shown = RENDER_CAP;
  project.localStatus = null; project.meta = null; project.openedUids = null; project.lastLoadedAt = null;
}
// The project the dashboard is "on": the one you last opened in the Project
// view wins; the generation tab's project is only a fallback.
export function currentProjectId() { return project.pid || prefs.get("project.last", null) || status.location.projectId || null; }

export const prefs = {
  get(k, d) { try { const v = localStorage.getItem("fp:" + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("fp:" + k, JSON.stringify(v)); } catch { /* private mode */ } },
};
