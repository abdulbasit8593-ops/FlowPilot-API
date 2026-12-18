import * as log from "./log.js";
import { emit } from "./bus.js";

export const counters = { calls: 0, errors: 0 };

// Every fetch to the API goes through here: the envelope is unwrapped, failures
// become log lines (a 404 for "not archived" is expected and stays quiet).
export async function apiCall(endpoint, method = "POST", body = null, opts = {}) {
  counters.calls++;
  try {
    const o = { method, headers: { "Content-Type": "application/json" } };
    if (body) o.body = JSON.stringify(body);
    const res = await fetch(endpoint, o);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const msg = data.error || "request failed";
      const expected = res.status === 404 && (opts.quiet404 || /not been archived|not archived/i.test(msg));
      if (!expected) counters.errors++;
      log.local(expected ? "info" : "error", `API ${endpoint} → HTTP ${res.status}: ${msg}`, expected);
      return { success: false, error: msg, status: res.status };
    }
    if (data.success === false) { counters.errors++; log.local("warn", `API ${endpoint} → ${data.error || "reported failure"}`); }
    return data;
  } catch (err) {
    counters.errors++;
    log.local("error", `API failure [${endpoint}]: ${err.message}`);
    return { success: false, error: err.message };
  } finally {
    emit("api:call", { endpoint, method });
  }
}
