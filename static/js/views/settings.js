// Settings: what FlowPilot does when Google Flow warns and how fast it works (saved on this PC, GET / PUT
// /api/flow-safety), how big tiles are, where the data lives, and the local reset.
import { h, $ } from "../util.js";
import { apiCall } from "../api.js";
import * as log from "../log.js";
import { emit, on } from "../bus.js";
import { prefs, setBusy, clearBusy, resetProject } from "../state.js";
import { pathChip } from "../components/chip.js";
import * as safetyBar from "../components/safety.js";
import { page, card, button, field, empty, segmented } from "../ui.js";

// Applied at startup (main.js) and whenever a control changes.
export function applyPrefs() {
  const tw = Number(prefs.get("tileW", 240)) || 240;
  document.documentElement.style.setProperty("--tile-w", tw + "px");
}

export async function mount(root) {
  const tileW = Number(prefs.get("tileW", 240)) || 240;
  const setW = (v) => { prefs.set("tileW", v); $("tile-h").value = v; $("tile-h-val").textContent = v + " px"; applyPrefs(); };
  root.append(page("Settings", "What FlowPilot does when Google Flow warns and how fast it works, how the dashboard looks, where data lives on this PC, and the local reset.", [],
    card({ title: "Flow safety and speed", icon: "warning", id: "fs-card",
      subtitle: "what FlowPilot does when Google Flow says \"unusual activity\" or \"too much traffic\", and how much it sends at once",
      bodyId: "fs-body", body: [empty("Loading…", true)],
      footer: [button("Save", { kind: "primary", icon: "check", id: "fs-save", onclick: saveSafety }),
        button("Back to the defaults", { kind: "quiet", icon: "restore", onclick: () => fillSafety(lastSafety, true) }),
        h("span", { class: "muted small", id: "fs-out" })] }),
    card({ title: "Tile size", icon: "photo_size_select_large", subtitle: "project tiles grow to fill a row and always keep their real shape", body: [
        h("div", { class: "row l" },
          h("input", { type: "range", id: "tile-h", min: 160, max: 520, step: 20, value: tileW, style: { flex: "1 1 220px" },
            oninput: (e) => setW(Number(e.target.value)) }),
          h("span", { class: "mono small", id: "tile-h-val", text: tileW + " px" })),
        h("div", { class: "row" }, ...[["S", 180], ["M", 240], ["L", 340], ["XL", 460]].map(([t, v]) => button(t, { size: "sm", kind: "quiet", onclick: () => setW(v) }))),
        h("div", { class: "tile-preview", id: "tile-preview" }, ...[["9 / 16", "9:16"], ["16 / 9", "16:9"], ["1 / 1", "1:1"]].map(([ar, label]) =>
          h("div", { class: "tile", style: { aspectRatio: ar, cursor: "default" } }, h("div", { class: "tile-fallback", text: label })))),
      ] }),
    h("div", { class: "grid two" },
      card({ title: "Data on this PC", icon: "folder", subtitle: "the Chrome profile keeps you signed in and is never touched by the reset", bodyId: "st-paths", body: [empty("Loading…", true)] }),
      card({ title: "Reset local data", icon: "delete_forever", cls: "danger", body: [
      h("div", { class: "muted", text: "Deletes every archive, manifest, registry record, project cover, clip, download, upload and screenshot this API saved. Nothing on Google Flow is touched." }),
      h("div", { style: { maxWidth: "260px" } }, field("Type DELETE to unlock the button",
        h("input", { class: "input", type: "text", id: "st-confirm", placeholder: "DELETE", autocomplete: "off", oninput: (e) => { $("st-reset").disabled = e.target.value.trim() !== "DELETE"; } }))),
      h("div", { class: "row" }, button("Delete all local data", { icon: "delete_forever", kind: "danger", id: "st-reset", disabled: true, onclick: resetAll })),
      h("div", { class: "muted small", id: "st-reset-out" }),
    ] }))));
  const fs = await apiCall("/api/flow-safety", "GET");
  if (fs.success) fillSafety(fs);
  else { const b = $("fs-body"); if (b) { b.innerHTML = ""; b.append(empty("Settings unavailable: " + fs.error, true)); } }
  offSafety = on("safety", (d) => { lastSafety = d; showLast(d); });
  const r = await apiCall("/api/paths", "GET");
  const box = $("st-paths");
  if (!box) return;
  box.innerHTML = "";
  if (!r.success) { box.append(empty("Paths unavailable: " + r.error, true)); return; }
  const openable = r.openable || {};
  box.append(h("div", { class: "kv" }, ...Object.entries(r.paths || {}).flatMap(([k, v]) =>
    [h("span", { class: "k", text: k }), h("span", { class: "v paths-row", dataset: { k } }, pathChip(v, false, !!openable[k]))])));
}
export function unmount() { if (offSafety) offSafety(); offSafety = null; }

// ------------------------------------------------------------------ Flow safety and speed
let lastSafety = null, offSafety = null;
const pick = {};                                       // flow49 / flow50 -> the action picked in the segmented control

function dirty() { const o = $("fs-out"); if (o) o.textContent = "Not saved yet."; }
function num(id, value, min, max, step = 1) {
  return h("input", { class: "input", type: "number", id, min, max, step, value, oninput: dirty });
}
const group = (...kids) => h("span", { class: "unit-group" }, ...kids);   // a number and its words never wrap apart
function rule(title, help, ...controls) {
  return h("div", { class: "rule-row" }, h("div", { class: "rule-k" }, h("b", { text: title }), help ? h("span", { text: help }) : null),
    h("div", { class: "rule-v" }, ...controls));
}
function warnRule(key, code, title, help, r) {
  pick[key] = r.action;
  const min = num(`fs-${code}-min`, r.minutes, 1, 1440);
  const sync = () => { min.disabled = pick[key] !== "pause"; };
  const seg = segmented(`fs-${code}`, [["wait", "Wait for me", "user-circle"], ["pause", "Pause", "pause"], ["refresh", "Refresh and go on", "refresh"]],
    r.action, (v) => { pick[key] = v; sync(); dirty(); });
  sync();
  return rule(title, help, seg, group(min, h("span", { class: "unit", text: "min" })));
}
function fillSafety(d, defaults = false) {
  const box = $("fs-body");
  if (!box || !d) return;
  lastSafety = d;
  const s = defaults ? d.defaults : d.settings, lim = d.limits || {};
  box.innerHTML = "";
  box.append(
    warnRule("flow49", 49, "Unusual activity (code 49)", "Flow thinks the clicks look automated. FlowPilot first refreshes its own Flow tabs once.", s.flow49),
    warnRule("flow50", 50, "Too much traffic (code 50)", "Flow is busy. FlowPilot never restarts for it.", s.flow50),
    rule("After resuming", "one generation at a time for a while (0 = off)",
      group(h("span", { class: "unit", text: "one at a time for" }), num("fs-slow", s.slow_minutes, 0, 1440), h("span", { class: "unit", text: "min" }))),
    rule("Stop and wait for me", "after this many warnings (49s and 50s) within these minutes of work (0 = off)",
      group(num("fs-hits", s.stop_after_hits, 0, 50), h("span", { class: "unit", text: "warnings within" })),
      group(num("fs-window", s.stop_window_minutes, 1, 1440), h("span", { class: "unit", text: "min of work" }))),
    rule("Nano Banana Pro daily cap", "Pro is tried again with one item after 6 h, or at midnight if sooner",
      h("label", { class: "check" }, h("input", { type: "checkbox", id: "fs-pro", checked: s.pro_fallback ? true : null, onchange: dirty }),
        "Send its items as Nano Banana 3, same prompt and settings")),
    rule("Generations at once", `every project together; Flow allows at most ${lim.max_in_flight || 25}`,
      group(num("fs-max", s.max_in_flight, 1, lim.max_in_flight || 25), h("span", { class: "unit", text: "at once" }))),
    rule("Seconds between submits", "the gap between two Generate clicks (8 recommended)",
      group(num("fs-gap", s.pacing_seconds, 1, 300, 0.5), h("span", { class: "unit", text: "s" }))),
    rule("Uploads at once", `pictures travelling to Flow together (1 to ${lim.uploads_at_once || 10})`,
      group(num("fs-up", s.uploads_at_once, 1, lim.uploads_at_once || 10), h("span", { class: "unit", text: "at once" }))),
    h("div", { class: "muted small", id: "fs-last" }));
  showLast(d);
  const o = $("fs-out");
  if (o) o.textContent = defaults ? "The defaults are filled in: press Save to keep them."
    : (s.updatedAt ? `Saved ${new Date(s.updatedAt).toLocaleString()}.` : "The defaults (never changed).");
}
function showLast(d) {
  const el = $("fs-last");
  if (!el || !d) return;
  const ev = d.last_event;
  const hhmm = (iso) => (iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "?");
  el.textContent = !ev ? "No warning from Google Flow so far."
    : `Last: ${ev.code ? `"${ev.event}" (code ${ev.code})` : "paused by you"} at ${hhmm(ev.at)}`
      + (ev.paused ? (ev.left_s != null ? `, pausing: goes on at ${hhmm(ev.until)}.` : ", waiting for you (the banner above has Resume).")
        : ev.resumed_at ? `, went on at ${hhmm(ev.resumed_at)}.` : ".");
}
async function saveSafety(e) {
  const val = (id) => Number(($(id) || {}).value);
  const body = {
    flow49: { action: pick.flow49, minutes: val("fs-49-min") },
    flow50: { action: pick.flow50, minutes: val("fs-50-min") },
    slow_minutes: val("fs-slow"), stop_after_hits: val("fs-hits"), stop_window_minutes: val("fs-window"),
    pro_fallback: !!($("fs-pro") || {}).checked, max_in_flight: val("fs-max"), pacing_seconds: val("fs-gap"), uploads_at_once: val("fs-up"),
  };
  const b = setBusy(e.currentTarget, "Saving…");
  const r = await apiCall("/api/flow-safety", "PUT", body);
  clearBusy(b);
  const o = $("fs-out");
  if (!r.success) { if (o) o.textContent = "Not saved: " + (r.error || "unknown"); return; }
  log.local("success", `Flow safety saved: code 49 -> ${r.actions.flow49}; code 50 -> ${r.actions.flow50}.`);
  fillSafety(r);
  if (o) o.textContent = "Saved. FlowPilot uses it from now on.";
  safetyBar.show(r);
}

async function resetAll(e) {
  const b = setBusy(e.currentTarget, "Deleting…");
  const r = await apiCall("/api/reset-local-data", "POST", { confirm: true });
  clearBusy(b);
  const out = $("st-reset-out");
  if (!r.success) { if (out) out.textContent = "Reset failed: " + (r.error || "unknown"); return; }
  const n = Object.values(r.removed || {}).reduce((a, x) => a + x, 0);
  if (out) out.textContent = `Done — ${n} item(s) removed under ${r.dataDir}. The Chrome profile was kept.`;
  log.local("success", `Local data reset: ${n} item(s) removed.`);
  resetProject(null);
  try { localStorage.removeItem("fp:project.last"); } catch { /* ignore */ }
  emit("projects:changed");
  const c = $("st-confirm"); if (c) c.value = "";
  $("st-reset").disabled = true;
}
