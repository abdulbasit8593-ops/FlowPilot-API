import { $ } from "./util.js";
import { on, emit } from "./bus.js";
import { apiCall } from "./api.js";
import { connectWS } from "./ws.js";
import { status } from "./state.js";
import * as router from "./router.js";
import * as procs from "./procs.js";
import * as activity from "./activity.js";
import { openPath } from "./components/chip.js";
import * as inspector from "./inspector.js";
import * as viewer from "./components/viewer.js";
import * as warmup from "./components/warmup.js";
import * as extStatus from "./components/ext-status.js";
import * as safetyBar from "./components/safety.js";
import * as overview from "./views/overview.js";
import * as projects from "./views/projects.js";
import * as projectView from "./views/project.js";
import * as generate from "./views/generate.js";
import * as downloads from "./views/downloads.js";
import * as activityView from "./views/activity.js";
import * as developer from "./views/developer.js";
import * as settings from "./views/settings.js";
import * as test from "./views/test.js";

router.register("overview", overview);
router.register("projects", projects);
router.register("project", projectView);
router.register("generate", generate);
router.register("downloads", downloads);
router.register("test", test);
router.register("activity", activityView);
router.register("flow", activityView);          // old links
router.register("developer", developer);
router.register("settings", settings);

// WS frames -> running-process cards (they re-emit the bus events the views listen to)
on("ws:activity-start", procs.handleActivityStart);
on("ws:activity", procs.handleActivityEnd);
on("ws:generation", procs.handleGenerationFrame);
on("ws:upload", procs.handleUploadFrame);
on("ws:archive", procs.handleArchiveFrame);
on("ws:job", procs.handleJobFrame);
on("ws:thumbnails", procs.handleThumbnailsFrame);
on("ws:warmup", procs.handleWarmupFrame);
on("ws:download", procs.handleDownloadFrame);
// Project covers saved in the background after a project-list sync.
on("ws:projects", () => emit("projects:changed", { reason: "covers" }));

function setBadge(el, text, tone, title) {
  el.textContent = text;
  el.className = "badge " + (tone || "") + (el.id === "tb-warmup" ? " clickable" : "");
  if (title) el.title = title;
}
function renderTopbar() {
  setBadge($("tb-browser"), status.browserRunning ? "Chrome running" : "Chrome closed", status.browserRunning ? "ok" : "off");
  const loc = status.location || {}, l = $("tb-location");
  l.classList.toggle("hidden", !status.browserRunning);
  if (status.browserRunning && !l.dataset.health) setBadge(l, "Flow: " + (loc.label || loc.area || "—"), "");
  renderAccount(status.account);
  refreshScanTab();
}
function renderAccount(a) {
  const el = $("tb-account");
  const shown = !!(a && a.signedIn && (a.email || a.name));
  el.classList.toggle("hidden", !shown);
  if (!shown) return;
  const img = $("tb-avatar");
  if (a.avatar && img.getAttribute("src") !== a.avatar) img.src = a.avatar;
  img.classList.toggle("hidden", !a.avatar);
  $("tb-account-name").textContent = a.name || a.email;
  $("tb-tier").textContent = a.tier || "";
  $("tb-tier").classList.toggle("hidden", !a.tier);
  $("tb-credits").textContent = a.credits != null ? a.credits.toLocaleString() + " credits" : "credits ?";
  el.title = `Signed in to Google Flow as ${a.name || ""} <${a.email || "?"}>` + (a.creditsAt ? ` · credits as of ${new Date(a.creditsAt).toLocaleTimeString()}` : "");
}
let scanAt = 0;
async function refreshScanTab() {
  if (!status.browserRunning || Date.now() - scanAt < 4000) return;
  scanAt = Date.now();
  const r = await apiCall("/api/flow-location", "GET");
  if (!r.success) return;
  emit("flowLocation", r);   // one /api/flow-location poller for the whole dashboard
  const hh = r.health || {}, l = $("tb-location"), loc = status.location || {};
  if (hh.state && hh.state !== "ok") {
    l.dataset.health = hh.state;
    setBadge(l, hh.state === "loading" ? "Flow: loading…" : hh.state === "auth" ? "Flow: sign-in needed" : "Flow: " + hh.state, "warn");
  } else {
    delete l.dataset.health;
    setBadge(l, "Flow: " + (loc.label || loc.area || "—"), "");
  }
}
on("status", renderTopbar);
on("ws:open", () => setBadge($("tb-ws"), "live", "ok", "Connected to the API's live updates"));
on("ws:close", () => setBadge($("tb-ws"), "offline", "bad", "Lost the live connection - retrying"));

document.addEventListener("click", (ev) => {
  const el = ev.target.closest(".path-link");
  if (el) openPath(el.dataset.path);
});
inspector.init();
viewer.init();
$("side-close").addEventListener("click", inspector.close);
document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && !viewer.isOpen() && inspector.isOpen()) inspector.close(); });

settings.applyPrefs();
activity.init();
connectWS();
warmup.init();
extStatus.init();
safetyBar.init();          // Flow's "unusual activity" / "too much traffic" banner above every page
procs.seedProcesses();
activity.seed(apiCall);
router.start();
