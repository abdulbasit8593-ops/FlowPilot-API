import { emit } from "./bus.js";
import * as log from "./log.js";
import { setStatus } from "./state.js";
import { apiCall } from "./api.js";

export const frames = [];   // last 200 frames received (every type except status/log), oldest first
export let online = false;
let ws = null, fallbackTimer = null;

export function connectWS() {
  ws = new WebSocket("ws://" + location.host);
  ws.onopen = () => { online = true; emit("ws:open"); stopFallback(); };
  ws.onmessage = (ev) => {
    let p;
    try { p = JSON.parse(ev.data); } catch { return; }
    if (p.type !== "status" && p.type !== "log") {
      frames.push({ ts: new Date().toISOString(), type: p.type, data: p.data });
      if (frames.length > 200) frames.shift();
      emit("ws:frame", frames[frames.length - 1]);
    }
    if (p.type === "log") log.addEntry(p.data);
    else if (p.type === "history") log.replaceHistory(p.data);
    else if (p.type === "status") setStatus(p.data);
    else emit("ws:" + p.type, p.data);
  };
  ws.onclose = () => {
    online = false; emit("ws:close");
    log.local("error", "WebSocket lost. Retrying in 3s…", true);
    startFallback(); setTimeout(connectWS, 3000);
  };
  ws.onerror = () => ws.close();
}
function startFallback() {
  if (fallbackTimer) return;
  fallbackTimer = setInterval(async () => {
    const res = await apiCall("/api/status", "GET");
    if (res && res.success !== false) setStatus(res);
  }, 5000);
}
function stopFallback() { if (fallbackTimer) { clearInterval(fallbackTimer); fallbackTimer = null; } }
