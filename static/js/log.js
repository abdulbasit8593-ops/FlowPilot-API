import { emit } from "./bus.js";
import { $ } from "./util.js";

export const entries = [];   // engine log (server `log` frames + local lines), max 400

export function addEntry(entry) {
  entries.push(entry);
  if (entries.length > 400) entries.shift();
  emit("log", entry);
  if (entry.toast || entry.level === "error") toast(entry.level, entry.message);
  if (/debug\/screenshots\//.test(entry.message || "")) {
    const m = entry.message.match(/fail_[a-zA-Z0-9_.-]+_\d+\.png/);
    if (m) emit("screenshot", { url: `/debug/screenshots/${m[0]}`, name: m[0] });
  }
}
// A line produced by the dashboard itself; toasts unless `quiet`.
export function local(level, message, quiet = false) {
  addEntry({ timestamp: new Date().toISOString(), level, message, local: true, toast: !quiet });
}
export function replaceHistory(list) {
  entries.length = 0;
  for (const e of list || []) entries.push(e);
  emit("log:history", entries);
}
export function recent(levels = ["warn", "error"], n = 10) {
  return entries.filter((e) => levels.includes(e.level)).slice(-n).reverse();
}
let toastTimer = null;
export function toast(level, message) {
  const t = $("toast");
  if (!t) return;
  t.textContent = message;
  t.className = "toast " + level;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), level === "error" ? 8000 : 3500);
}
