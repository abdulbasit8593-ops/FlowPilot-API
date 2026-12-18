import { emit, on } from "./bus.js";

export const events = [];   // one entry per API request (the Terminal's data), oldest first, max 400

export function init() {
  on("ws:activity-history", (list) => { events.length = 0; for (const e of (list || []).slice(-400)) events.push(e); emit("activity:reset"); });
  on("ws:activity", (ev) => { events.push(ev); if (events.length > 400) events.shift(); emit("activity:new", ev); });
}
// Clear the Terminal's data (not just its view) so a late "activity:new" from
// an in-flight request doesn't re-populate a list the user just emptied.
export function clear() { events.length = 0; emit("activity:reset"); }
// In case the WS history frame was missed (late connect), read it over HTTP once.
export async function seed(apiCall) {
  if (events.length) return;
  const r = await apiCall("/api/activity?limit=200", "GET");
  if (r && r.success && Array.isArray(r.events) && !events.length) { for (const e of r.events) events.push(e); emit("activity:reset"); }
}
