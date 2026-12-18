import { h, $, timeAgo } from "../util.js";
import { apiCall } from "../api.js";
import { on, emit } from "../bus.js";
import * as log from "../log.js";
import { icon, button } from "../ui.js";

// The warm-up the API runs at start and whenever the Google account in Flow
// changes: Chrome -> account -> credits -> project list -> archived projects.
// Shown as a panel over the dashboard while it runs, and as a badge in the top bar.
let state = null;
let dismissed = false;
let pinned = false;
let el = null;

const ICON = { pending: "radio_button_unchecked", running: "progress_activity", done: "check_circle",
  failed: "error", waiting: "hourglass_top", skipped: "remove" };

export async function init() {
  el = h("div", { class: "overlay hidden", id: "warmup-overlay", onclick: (e) => { if (e.target === el) { dismissed = true; close(); } } });
  document.body.append(el);
  $("tb-warmup").addEventListener("click", () => { dismissed = false; open(); });
  on("ws:warmup", (w) => apply(w));
  on("ws:account", onAccount);
  const r = await apiCall("/api/warmup", "GET");
  if (r.success) apply(r.warmup, true);
}
export function current() { return state; }

function apply(w, initial) {
  if (!w) return;
  const prev = state ? state.state : null;
  state = w;
  renderBadge();
  emit("warmup", w);
  const busy = w.state === "running" || w.state === "signed-out" || w.state === "failed";
  if ((initial && busy) || (w.state === "running" && !dismissed && prev !== "running")) open();
  if (!el.classList.contains("hidden")) render();
  if (prev && prev !== "ready" && w.state === "ready") {
    emit("projects:changed", { reason: "warm-up" });
    emit("warmup:ready", w);
    log.local("success", "Warm-up done - " + summaryText(w));
    setTimeout(() => { if (state && state.state === "ready" && !pinned) close(); }, 1800);
  }
}
function onAccount(a) {
  if (a && a.switched) {
    log.local("warn", `Google account changed in Flow: now ${a.email || a.name}. Projects of the previous account are hidden; warming up again.`);
    emit("projects:changed", { reason: "account changed" });
  }
}
export function summaryText(w) {
  const p = (w.summary || {}).projects || {}, a = (w.summary || {}).archives || {};
  const parts = [];
  if (p.total != null) parts.push(`${p.total} project(s)`);
  if (p.added && p.added.length) parts.push(`${p.added.length} new`);
  if (p.deleted && p.deleted.length) parts.push(`${p.deleted.length} deleted`);
  if (a.refreshed && a.refreshed.length) parts.push(`${a.refreshed.length} archive(s) updated`);
  if (a.leftStale && a.leftStale.length) parts.push(`${a.leftStale.length} archive(s) behind Flow`);
  return parts.join(" · ") || "nothing changed";
}
function renderBadge() {
  const b = $("tb-warmup");
  if (!b || !state) return;
  const steps = state.steps || [];
  const done = steps.filter((s) => s.status === "done").length;
  const map = { idle: ["warm-up idle", ""], running: [`warming up ${done}/${steps.length}`, "flow"], ready: ["up to date", "ok"],
    "signed-out": ["sign in to Flow", "warn"], failed: ["warm-up failed", "bad"] };
  const [text, tone] = map[state.state] || [state.state, ""];
  b.textContent = text;
  b.className = "badge clickable " + tone;
  b.title = state.finishedAt ? `Last warm-up ${timeAgo(state.finishedAt)} (${state.reason || ""}). Click for details.` : "Click for details.";
  b.classList.remove("hidden");
}
function open() { el.classList.remove("hidden"); render(); }
function close() { el.classList.add("hidden"); pinned = false; }

function render() {
  if (!state) return;
  const w = state, acc = w.account || {};
  const title = { running: "Getting up to date with Google Flow", ready: "Up to date", "signed-out": "Waiting for you to sign in",
    failed: "Warm-up stopped", idle: "Warm-up" }[w.state] || "Warm-up";
  const sub = w.state === "running"
    ? "Checking who is signed in, which projects exist and what changed since last time. The dashboard fills in with current data when this finishes."
    : w.state === "ready" ? `Finished ${timeAgo(w.finishedAt)} · ${summaryText(w)}`
    : w.state === "signed-out" ? "Sign in to Google Flow in the Chrome window. This continues by itself once you are signed in."
    : w.error || "";
  el.innerHTML = "";
  el.append(h("div", { class: "warmup-card", onclick: () => { pinned = true; } },
    h("div", { class: "row l nowrap" },
      acc.avatar ? h("img", { src: acc.avatar, alt: "", style: { width: "40px", height: "40px", borderRadius: "50%" } }) : icon("sync", "lg"),
      h("div", { class: "stack xs", style: { flex: "1" } }, h("div", { class: "card-title", text: title }), h("div", { class: "muted small", text: sub })),
      button("Hide", { size: "sm", kind: "quiet", title: "Keep it running in the background", onclick: (e) => { e.stopPropagation(); dismissed = true; close(); } })),
    h("ol", { class: "warmup-steps" }, ...(w.steps || []).map((s) => h("li", { class: "warmup-step " + s.status },
      icon(ICON[s.status] || "circle", s.status === "running" ? "spin" : ""),
      h("div", { class: "t" }, h("span", { text: s.label }), s.detail ? h("span", { class: "muted small", text: s.detail }) : null)))),
    details(w),
    h("div", { class: "row" },
      h("span", { class: "faint small", text: w.reason ? `Started: ${w.reason}${w.startedAt ? " · " + timeAgo(w.startedAt) : ""}` : "" }),
      h("span", { class: "spacer" }),
      button("Run again", { icon: "refresh", size: "sm", disabled: w.state === "running",
        onclick: async (e) => { e.stopPropagation(); dismissed = false; const r = await apiCall("/api/warmup/run", "POST"); if (r.success) apply(r.warmup); } }))));
}
function details(w) {
  const a = (w.summary || {}).archives || {}, p = (w.summary || {}).projects || {};
  const rows = [];
  const link = (pid, name, text, tone) => h("a", { class: "notice " + tone, href: "#/project/" + pid, onclick: () => close() },
    icon(tone === "ok" ? "check" : tone === "bad" ? "error" : "update"),
    h("div", { class: "body" }, h("b", { text: name || pid.slice(0, 8) + "…" }), h("span", { class: "small", text })));
  for (const r of a.refreshed || []) rows.push(link(r.projectId, r.name, `updated · ${r.newCount || 0} new row(s) read`, "ok"));
  for (const r of a.leftStale || []) rows.push(link(r.projectId, r.name, r.fullRescanSuggested
    ? `${r.newOnFlow} new item(s) on Flow - open it and run a full rescan` : `${r.newOnFlow} new item(s) on Flow - updated when you open it`, "warn"));
  for (const r of a.failed || []) rows.push(link(r.projectId, r.name, "could not be updated: " + (r.error || "unknown"), "bad"));
  if ((p.deleted || []).length) rows.push(h("div", { class: "muted small", text: `${p.deleted.length} project(s) no longer exist on Flow and are marked deleted.` }));
  return rows.length ? h("div", { class: "stack s" }, ...rows) : null;
}
