// The header's extension pill: is the FlowPilot Chrome extension linked to this server, and which data folder the
// server uses (TEST data or your data). GET /api/ext/status every 5 s; plain fetch, so the poll stays out of the
// API-call counters and the log.
import { $ } from "../util.js";

const EVERY_MS = 5000;
let timer = null;

export function init() {
  poll();
  timer = setInterval(() => { if (!document.hidden) poll(); }, EVERY_MS);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
}
export function stop() { if (timer) clearInterval(timer); timer = null; }

async function poll() {
  let d = null;
  try {
    const r = await fetch("/api/ext/status", { cache: "no-store" });
    d = r.ok ? await r.json() : null;
  } catch (e) { d = null; }
  render(d);
}

function render(d) {
  const pill = $("tb-ext"), dot = $("tb-ext-dot"), text = $("tb-ext-text"), data = $("tb-data");
  if (!pill) return;
  const link = (d && d.link) || {}, browser = (d && d.browser) || {}, relay = (d && d.relay) || {}, mode = d && d.data && d.data.mode;
  const connected = !!link.connected;
  dot.className = "ext-dot " + (d ? (connected ? "on" : "off") : "");
  text.textContent = d ? (connected ? "connected" : "not connected") : "server not answering";
  const tabs = Array.isArray(relay.tabs) ? relay.tabs.length : 0;
  const ext = link.extension || {};
  pill.title = [
    connected ? `The FlowPilot Chrome extension is linked to this server${ext.version ? ` (version ${ext.version})` : ""}.` : "The FlowPilot Chrome extension is not linked to this server.",
    `Google Flow tabs it reaches: ${tabs}.`,
    `Browser: ${browser.connected ? "connected" : "not connected"}.`,
  ].join("\n");
  if (mode === "test" || mode === "shared") {
    data.classList.remove("hidden");
    data.className = "badge " + (mode === "test" ? "warn" : "ok");
    data.textContent = mode === "test" ? "TEST data" : "Your data";
    data.title = (mode === "test" ? "This copy writes to its own test data folder" : "This copy uses your FlowPilot data folder")
      + (d.data.dataDir ? `:\n${d.data.dataDir}` : ".");
  } else data.classList.add("hidden");
}
