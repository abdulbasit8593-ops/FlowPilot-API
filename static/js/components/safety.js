// Google Flow's warnings above every page: "unusual activity" (code 49) and "too much traffic" (code 50) - what happened
// and when, what your setting does, a countdown while it pauses, and the buttons Resume now / Pause N min / Wait for me.
// Also the Nano Banana Pro -> Nano Banana 3 notice (2.1 until 2026-12-10). GET /api/flow-safety every 3 s (plain fetch: the poll stays out of the
// API-call counters and the log); the buttons POST /api/flow-safety/action. The settings live on the Settings page.
import { $, h } from "../util.js";
import { apiCall } from "../api.js";
import { emit } from "../bus.js";
import { icon, button } from "../ui.js";
import * as log from "../log.js";

const EVERY_MS = 3000;
let state = null, gotAt = 0, busy = false, asked = false;

export function init() {
  poll();
  setInterval(() => { if (!document.hidden) poll(); }, EVERY_MS);
  setInterval(tick, 1000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
}
export const current = () => state;
export function show(d) { if (d) { state = d; gotAt = Date.now(); render(); emit("safety", d); } }

async function poll() {
  let d = null;
  try {
    const r = await fetch("/api/flow-safety", { cache: "no-store" });
    d = r.ok ? await r.json() : null;
  } catch (e) { d = null; }
  if (d) show(d);
}

const hhmm = (iso) => (iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "?");
function mmss(s) {
  const m = Math.floor(s / 60), r = s % 60;
  return m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min` : m ? `${m} min ${String(r).padStart(2, "0")} s` : `${r} s`;
}
function left() {
  const ev = state && state.event;
  if (!ev || ev.left_s == null) return null;
  return Math.max(0, ev.left_s - Math.floor((Date.now() - gotAt) / 1000));
}
function tick() {
  const l = left(), el = $("sb-count");
  if (el && l != null) el.textContent = mmss(l);
  if (l === 0 && !asked) { asked = true; setTimeout(() => { asked = false; poll(); }, 1500); }
}

async function act(action, minutes) {
  if (busy) return;
  busy = true;
  const r = await apiCall("/api/flow-safety/action", "POST", minutes != null ? { action, minutes } : { action });
  busy = false;
  if (r.success) { log.local("success", r.did || "Done."); show(r); }
  else log.local("error", `Could not ${action}: ${r.error || "unknown"}`);
}

function render() {
  const bar = $("safety-bar");
  if (!bar) return;
  const typing = bar.contains(document.activeElement) && document.activeElement.tagName === "INPUT";
  if (typing || busy) return;                      // never wipe the minutes while you type them
  const ev = state && state.event, pro = state && state.pro_fallback;
  bar.innerHTML = "";
  if (ev) bar.append(eventNotice(ev));
  if (pro) bar.append(proNotice(pro));
  bar.classList.toggle("hidden", !ev && !pro);
  tick();
}

function eventNotice(ev) {
  const s = (state && state.settings) || {};
  const rule = ev.code === 50 ? s.flow50 : s.flow49;
  const stopped = ev.reason === "flow49_stop" || ev.reason === "human";
  const tone = ev.paused ? (stopped ? "bad" : "warn") : "info";
  const title = ev.code
    ? `Google Flow said "${ev.event}" (code ${ev.code}) at ${hhmm(ev.at)}`
    : `Paused by you at ${hhmm(ev.at)}`;
  let status;
  if (ev.paused && ev.left_s != null) {
    status = h("span", {}, "The queue goes on by itself in ", h("span", { class: "sb-count", id: "sb-count", text: mmss(left() ?? ev.left_s) }),
      ` (at ${hhmm(ev.until)}).`);
  } else if (ev.paused && ev.reason === "flow49_stop") {
    status = h("span", { text: ev.text || "FlowPilot stopped sending work. Press Resume when Flow looks normal." });
  } else if (ev.paused && ev.reason === "human") {
    status = h("span", { text: "The refresh did not bring Flow's page back. Look at the Flow window in Chrome, then press Resume." });
  } else if (ev.paused && ev.waits_for_you) {
    status = h("span", { text: "The queue waits for you. Look at the Flow window in Chrome; press Resume when it looks normal." });
  } else if (ev.paused) {
    status = h("span", { text: "Refreshing FlowPilot's Flow tabs, then the queue goes on." });
  } else {
    const slow = ev.one_at_a_time_s ? `; one generation at a time for ${mmss(ev.one_at_a_time_s)} more` : "";
    status = h("span", { text: `The queue went on${ev.resumed_at ? " at " + hhmm(ev.resumed_at) : ""}${slow}.` });
  }
  const did = [];
  if (ev.code === 49 && ev.refresh) did.push({ running: "refreshing once…", done: "refreshed once", failed: "the refresh failed" }[ev.refresh] || "");
  if (ev.hits > 1) did.push(`warning ${ev.hits} within ${ev.window_min} min of work`);
  const minutes = h("input", { class: "input", type: "number", min: 1, max: 1440, step: 1, id: "sb-min",
    value: ev.minutes || (rule && rule.minutes) || 10, title: "Minutes to pause", "aria-label": "Minutes to pause" });
  const actions = h("div", { class: "sb-actions" },
    ev.paused ? button("Resume now", { kind: "primary", size: "sm", icon: "play_arrow", onclick: () => act("resume") }) : null,
    h("span", { class: "sb-min" }, minutes, "min"),
    button("Pause", { size: "sm", icon: "pause", title: "Pause the queue this many minutes, then go on by itself",
      onclick: () => act("pause", Number(minutes.value)) }),
    ev.paused && ev.waits_for_you ? null : button("Wait for me", { size: "sm", icon: "user-circle", title: "Pause until you press Resume",
      onclick: () => act("wait") }),
    h("a", { class: "btn sm quiet", href: "#/settings", title: "What FlowPilot does on Flow's warnings" }, icon("gear-six", "sm"), "Settings"),
    ev.paused ? null : button("", { size: "sm", kind: "quiet", icon: "close", title: "Hide", onclick: () => act("dismiss") }));
  return h("div", { class: "notice " + tone },
    icon(stopped ? "x-circle" : ev.paused ? "warning" : "info"),
    h("div", { class: "body" },
      h("div", { class: "sb-title", text: title }),
      h("div", { class: "sb-text" }, status, did.filter(Boolean).length ? ` · ${did.filter(Boolean).join(" · ")}` : null)),
    actions);
}

function proNotice(pro) {
  const tone = pro.fallback_blocked ? "warn" : "info";
  const when = pro.probing ? "one item is trying Pro now" : `Pro is tried again at ${hhmm(pro.probe_at)} (in ${mmss(pro.probe_in_s || 0)})`;
  return h("div", { class: "notice " + tone }, icon("info"),
    h("div", { class: "body" },
      h("div", { class: "sb-title", text: `Nano Banana Pro reached its daily cap: its items go as ${pro.goes_as}` }),
      h("div", { class: "sb-text", text: `${pro.switched || 0} item(s) switched, same prompt and settings; ${when}.`
        + (pro.fallback_blocked ? ` ${pro.goes_as} is capped too: those items wait.` : "") })),
    h("div", { class: "sb-actions" },
      h("a", { class: "btn sm quiet", href: "#/settings", title: "Turn the switch on or off" }, icon("gear-six", "sm"), "Settings")));
}
