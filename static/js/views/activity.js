// Activity: every process the API runs, drawn as a chain of boxes with arrows
// (request -> each step -> result), live at the top and the full history below.
// Data: the WebSocket frames (progress, generation, upload, archive, job,
// thumbnails, download, warmup, activity) - replayed from /api/ws-history on
// open, then live.
import { h, $, fmtTime, timeAgo, fmtBytes } from "../util.js";
import { apiCall } from "../api.js";
import { on } from "../bus.js";
import { frames as liveFrames } from "../ws.js";
import { prefs } from "../state.js";
import { page, card, badge, button, input, segmented, icon, empty } from "../ui.js";

const runs = new Map();     // key -> run
const flipped = new Set();  // finished runs shown the other way (open / folded) than by default
let offs = [];
let kindFilter = "all";
let query = "";
let showRequests = prefs.get("flow.requests", false);
let raf = 0;

const ICON = { scan: "search", refresh: "sync", archive: "download", "gallery-sync": "photo_library", restore: "restore",
  generation: "auto_awesome", upload: "upload", job: "rocket_launch", thumbnails: "image", request: "http", warmup: "sync_saved_locally", download: "download" };
const KINDS = [["all", "All"], ["generation", "Generations"], ["upload", "Uploads"], ["download", "Downloads"], ["scan", "Scans"], ["refresh", "Refreshes"],
  ["archive", "Archives"], ["job", "Generate & return"], ["warmup", "Warm-up"], ["request", "API requests"]];
const TERMINAL = new Set(["complete", "partial", "failed", "lost", "timeout", "done", "stopped"]);

export async function mount(root) {
  root.append(page("Activity", "What the API is doing, step by step — and everything it did in this server session.", [],
    card({ body: [h("div", { class: "row l" },
      segmented("flow-kinds", KINDS.map(([k, l]) => [k, l]), kindFilter, (k) => { kindFilter = k; render(); }),
      h("div", { style: { flex: "1 1 220px" } }, input("flow-search", { placeholder: "Search prompt, file, project, phase…", oninput: (e) => { query = e.target.value.trim().toLowerCase(); render(); } })),
      h("label", { class: "check" }, h("input", { type: "checkbox", id: "flow-req", checked: showRequests || undefined,
        onchange: (e) => { showRequests = e.target.checked; prefs.set("flow.requests", showRequests); render(); } }), "show plain API requests"))] }),
    card({ title: "Running now", icon: "pending", actions: [h("span", { class: "badge flow", id: "flow-live-n", text: "0" })], body: [h("div", { class: "runs", id: "flow-live" })] }),
    card({ title: "History", icon: "history", subtitle: "newest first · kept for this server session", actions: [h("span", { class: "badge", id: "flow-hist-n", text: "0" })],
      body: [h("div", { class: "runs", id: "flow-hist" })] })));
  runs.clear();
  for (const f of liveFrames) ingest(f);
  const [hist, act, procs] = await Promise.all([apiCall("/api/ws-history?limit=1000", "GET"), apiCall("/api/activity?limit=400", "GET"), apiCall("/api/processes", "GET")]);
  if (!$("flow-live")) return;
  const all = [...(hist.frames || []), ...(act.events || []).map((e) => ({ ts: e.ts, type: "activity", data: e }))]
    .sort((a, b) => String(a.ts).localeCompare(String(b.ts)));
  for (const f of all) ingest(f);
  if (procs.success) {
    (procs.requests || []).forEach((e) => ingest({ ts: e.ts, type: "activity-start", data: e }));
    (procs.generations || []).forEach((g) => ingest({ ts: new Date().toISOString(), type: "generation", data: g }));
    (procs.uploads || []).forEach((u) => ingest({ ts: new Date().toISOString(), type: "upload", data: u }));
    (procs.archives || []).forEach((a) => ingest({ ts: new Date().toISOString(), type: "archive", data: a }));
    (procs.integrationJobs || []).forEach((j) => ingest({ ts: new Date().toISOString(), type: "job", data: j }));
    (procs.downloads || []).forEach((d) => ingest({ ts: new Date().toISOString(), type: "download", data: d }));
  }
  render();
  offs.push(on("ws:frame", (f) => { ingest(f); schedule(); }));
}
export function unmount() { offs.forEach((f) => f()); offs = []; if (raf) { cancelAnimationFrame(raf); raf = 0; } }
function schedule() { if (!raf) raf = requestAnimationFrame(() => { raf = 0; render(); }); }

/* ---------- frames -> runs ---------- */
function run(key, kind, init) {
  let r = runs.get(key);
  if (!r) { r = { key, kind, title: "", sub: "", projectId: null, startedAt: null, updatedAt: null, done: false, ok: null, nodes: [], ...init }; runs.set(key, r); }
  return r;
}
// Add a step; a repeat of the same phase updates the box instead of adding another.
function step(r, ts, phase, msg, opts = {}) {
  r.updatedAt = ts;
  if (!r.startedAt) r.startedAt = ts;
  const last = r.nodes[r.nodes.length - 1];
  if (last && last.phase === phase && !opts.fresh) { last.msg = msg; last.ts = ts; Object.assign(last, opts); return last; }
  const n = { phase, msg, ts, source: opts.source || null, cls: opts.cls || "" };
  r.nodes.push(n);
  return n;
}
function finish(r, ts, ok, msg) {
  const last = r.nodes[r.nodes.length - 1];
  if (r.done && last && (last.phase === "done" || last.phase === "failed")) { last.msg = msg || last.msg; return; }   // replayed frame
  r.done = true; r.ok = ok; r.updatedAt = ts;
  step(r, ts, ok ? "done" : "failed", msg || (ok ? "finished" : "failed"), { cls: ok ? "ok" : "bad", fresh: true });
}
const short = (id) => (id ? String(id).slice(0, 8) + "…" : "");
// A scan's counters in words: "4/4 done · 1 new · 4 saved · 238 KB" (zeros and flags left out).
const COUNT_LABEL = { attempted: "restore attempts", batchRows: "batch rows", batchSaved: "saved from batches" };
function countsLine(c) {
  if (!c) return "";
  const out = c.total ? [`${c.done ?? 0}/${c.total} done`] : [];
  for (const [k, v] of Object.entries(c)) {
    if (k === "done" || k === "total" || typeof v !== "number" || !v) continue;
    out.push(k === "bytes" ? fmtBytes(v) : `${v} ${COUNT_LABEL[k] || k.replace(/([A-Z])/g, " $1").toLowerCase()}`);
  }
  return out.join(" · ");
}

function ingest(f) {
  if (!f || !f.type) return;
  const d = f.data || {}, ts = f.ts || d.ts || new Date().toISOString();
  switch (f.type) {
    case "progress": {
      const r = run("prog:" + d.jobId, d.kind || "scan", { title: `${d.kind} ${d.projectId ? short(d.projectId) : ""}`.trim(), projectId: d.projectId, startedAt: d.startedAt });
      r.sub = countsLine(d.counts);
      if (!r.nodes.length) step(r, d.startedAt || ts, "request", `${d.kind} started`, { cls: "start" });
      if (d.done) finish(r, ts, d.ok !== false, d.message);
      else if (d.phase && d.phase !== "start") step(r, ts, d.phase, d.message, { source: d.source, cls: "" });
      break;
    }
    case "generation": {
      const r = run("gen:" + d.generationId, "generation", { projectId: d.projectId });
      r.title = `${d.mode === "video" ? "Video" : "Image"}: ${(d.prompt || "").slice(0, 80) || "(no prompt)"}` + (d.external ? " · manual" : "");
      const expected = d.expectedCount || (d.tiles ? d.tiles.length : 0) || "?";
      r.sub = [d.modelText, d.aspectRatio, d.duration, `${d.completedCount || 0}/${expected} done`, d.failedCount ? `${d.failedCount} failed` : null].filter(Boolean).join(" · ");
      if (!r.nodes.length) step(r, ts, "request", d.external ? "started outside the API (adopted from Flow's data)" : `Flow accepted it · ${(d.mediaIds || []).length || "?"} output(s)`, { cls: "start" });
      const e0 = d.errors && d.errors[0];
      if (TERMINAL.has(d.status)) finish(r, ts, d.status === "complete", `${d.status} · ${d.completedCount || 0}/${expected}`
        + (e0 ? ` · ${e0.message || ""}${e0.name ? " (" + e0.name + ")" : ""}${(e0.reasons || []).length ? " [" + e0.reasons.join(", ") + "]" : ""}` : (d.error && d.status !== "complete" ? " · " + d.error : "")));
      else step(r, ts, d.status || "tracking", d.status === "queued" ? "waiting in Flow's queue" : `${d.completedCount || 0}/${expected} done · ${d.progress ?? 0}%`, { source: "Flow" });
      break;
    }
    case "upload": {
      const r = run("up:" + (d.uploadId || d.filename), "upload", { projectId: d.projectId });
      r.title = `Upload: ${d.filename || "?"}`;
      r.sub = d.mediaName ? `media ${short(d.mediaName)}` : "";
      if (!r.nodes.length) step(r, ts, "request", "file sent to Flow", { cls: "start" });
      if (TERMINAL.has(d.status)) finish(r, ts, d.status === "complete", d.status + (d.error ? " · " + d.error : ""));
      else step(r, ts, d.status || "uploading", `${d.progress ?? 0}%` + (d.tileId ? " · on the grid" : " · waiting for Flow's answer"), { source: "Flow" });
      break;
    }
    case "archive": {
      const kind = d.kind || "archive";
      const r = run(`arch:${kind}:${d.projectId}:${d.startedAt || ""}`, kind, { projectId: d.projectId, startedAt: d.startedAt });
      r.title = `${kind === "gallery-sync" ? "Gallery sync" : "Archive"} ${short(d.projectId)}`;
      r.sub = `${d.done || 0}/${d.total || 0} clips · ${Math.round((d.savedBytes || 0) / 1048576)} MB`;
      if (!r.nodes.length) step(r, ts, "request", `${kind} started`, { cls: "start" });
      if (d.status === "complete" || d.status === "failed") finish(r, ts, d.status === "complete", d.status === "failed" ? d.error : `${(d.done || 0) - (d.failed || 0)}/${d.total} on disk`);
      else step(r, ts, d.phase || d.status || "running", `${d.done || 0}/${d.total || 0}`, { source: "Flow" });
      break;
    }
    case "job": {
      const r = run("job:" + d.jobId, "job", {});
      r.title = `Generate & return (${d.mode || "?"})`; r.sub = d.phase || "";
      if (!r.nodes.length) step(r, ts, "request", "job queued", { cls: "start" });
      if (d.status === "complete" || d.status === "failed") finish(r, ts, d.status === "complete", d.error || d.phase);
      else step(r, ts, d.status || "running", d.phase || "", { source: "Flow" });
      break;
    }
    case "thumbnails": {
      const r = run("thumbs:" + d.jobId, "thumbnails", {});
      r.title = "Project thumbnails"; r.sub = `${d.saved || 0} saved · ${d.skipped || 0} skipped · ${d.failed || 0} failed`;
      if (!r.nodes.length) step(r, ts, "request", "thumbnail job started", { cls: "start" });
      if (d.status === "complete" || d.status === "failed") finish(r, ts, d.status === "complete" && !d.failed, `${d.saved || 0} saved`);
      else step(r, ts, d.status || "running", `${d.done || 0}/${d.total || 0}`, { source: "Flow" });
      break;
    }
    case "activity-start": {
      const r = run("act:" + d.id, "request", { startedAt: ts });
      r.title = `${(d.method || "").toUpperCase()} ${d.path}`; r.sub = d.title || "";
      step(r, ts, "request", d.title || d.path, { cls: "start" });
      step(r, ts, "working", "waiting for the answer…", { source: d.source === "flow" ? "Flow" : d.source });
      break;
    }
    case "activity": {
      const r = run("act:" + d.id, "request", { startedAt: ts });
      r.title = `${(d.method || "").toUpperCase()} ${d.path}`; r.sub = d.title || "";
      r.nodes = [];
      step(r, ts, "request", d.title || d.path, { cls: "start" });
      step(r, ts, d.source === "flow" ? "Google Flow" : d.source === "local" ? "local disk" : "compute", d.what || "", { source: d.source === "flow" ? "Flow" : d.source === "local" ? "disk" : null, fresh: true });
      finish(r, ts, !!d.ok, `${d.status} · ${d.durationMs} ms` + (d.summary ? " · " + d.summary : "") + (d.error ? " · " + d.error : ""));
      break;
    }
    case "warmup": {
      const r = run("warmup:" + d.runId, "warmup", { startedAt: d.startedAt });
      r.title = `Warm-up (${d.reason || "start"})`;
      r.sub = d.account && d.account.email ? d.account.email : "";
      r.nodes = [];
      step(r, d.startedAt || ts, "request", "check account, projects and archives against Flow", { cls: "start" });
      for (const st of d.steps || []) {
        if (st.status === "pending" || st.status === "skipped") continue;
        step(r, st.endedAt || st.startedAt || ts, st.label, st.detail || st.status,
          { source: "Flow", cls: st.status === "done" ? "ok" : st.status === "failed" ? "bad" : "", fresh: true });
      }
      r.updatedAt = d.finishedAt || ts;
      if (["ready", "failed", "signed-out"].includes(d.state)) { r.done = false; finish(r, d.finishedAt || ts, d.state === "ready", d.state === "ready" ? "up to date" : (d.error || d.state)); }
      break;
    }
    case "download": {
      const r = run("dl:" + d.batchId, "download", { projectId: d.projectId, startedAt: d.createdAt });
      const c = d.counts || {}, total = (d.items || []).length;
      r.title = `Download ${total} × ${String(d.quality || "").toUpperCase()}`;
      r.sub = `${c.done || 0} saved · ${c.failed || 0} failed · ${d.concurrency || "?"} at a time`;
      if (!r.nodes.length) step(r, d.createdAt || ts, "request", `${total} item(s) queued`, { cls: "start" });
      if (d.status === "done") finish(r, ts, !c.failed, `${c.done || 0}/${total} saved` + (c.failed ? ` · ${c.failed} failed` : ""));
      else step(r, ts, "working", `${c.upscaling || 0} upscaling · ${c.requesting || 0} requesting · ${c.done || 0} saved`, { source: "Flow" });
      break;
    }
    default: break;
  }
}

/* ---------- render ---------- */
function matches(r) {
  if (r.kind === "request" && !showRequests && kindFilter !== "request") return false;
  if (kindFilter !== "all" && r.kind !== kindFilter) return false;
  if (query) {
    const hay = (r.title + " " + r.sub + " " + (r.projectId || "") + " " + r.nodes.map((n) => n.phase + " " + n.msg).join(" ")).toLowerCase();
    if (!hay.includes(query)) return false;
  }
  return true;
}
function render() {
  const live = $("flow-live"), hist = $("flow-hist");
  if (!live || !hist) return;
  const all = [...runs.values()].filter(matches).sort((a, b) => String(b.updatedAt).localeCompare(String(a.updatedAt)));
  const running = all.filter((r) => !r.done), done = all.filter((r) => r.done).slice(0, 150);
  $("flow-live-n").textContent = String(running.length);
  $("flow-hist-n").textContent = String(all.length - running.length);
  live.innerHTML = ""; hist.innerHTML = "";
  if (!running.length) live.append(empty("Nothing running. Start a scan, an upload, a download or a generation and its steps appear here as they happen.", true));
  for (const r of running) live.append(runCard(r, true));
  if (!done.length) hist.append(empty(runs.size ? "Nothing matches." : "No history yet in this server session.", true));
  for (const r of done) hist.append(runCard(r, false));
}
function runCard(r, isLive) {
  const t0 = new Date(r.startedAt || r.updatedAt).getTime();
  const total = Math.max(0, new Date(r.updatedAt).getTime() - t0);
  const chain = h("div", { class: "chain" });
  r.nodes.forEach((n, i) => {
    if (i) chain.append(arrow());
    const isCurrent = isLive && i === r.nodes.length - 1;
    const srcCls = n.source ? " src-" + String(n.source).toLowerCase().replace(/[^a-z]+/g, "-").replace(/-+$/, "") : "";
    chain.append(h("div", { class: "node " + (n.cls || "") + (isCurrent ? " current" : "") + srcCls, title: `${n.phase}\n${n.msg || ""}\n${fmtTime(n.ts)}` },
      h("div", { class: "n-phase", text: n.phase }),
      n.msg ? h("div", { class: "n-msg", text: n.msg }) : null,
      h("div", { class: "n-meta" }, n.source ? h("span", { text: n.source }) : null, h("span", { text: "+" + ((new Date(n.ts).getTime() - t0) / 1000).toFixed(1) + " s" }))));
  });
  // Finished runs are folded to one line of steps (failed ones open); a click shows the boxes.
  const failed = r.done && r.ok === false;
  const open = isLive || (flipped.has(r.key) ? !failed : failed);
  const fold = isLive ? null : button(open ? "Hide steps" : `Show ${r.nodes.length} steps`, { size: "xs", kind: "quiet",
    onclick: () => { if (flipped.has(r.key)) flipped.delete(r.key); else flipped.add(r.key); render(); } });
  return h("div", { class: "run" + (isLive ? " live" : "") + (failed ? " failed" : ""), dataset: { key: r.key } },
    h("div", { class: "run-head" },
      icon(ICON[r.kind] || "bolt", "faint"),
      h("span", { class: "run-title", text: r.title || r.kind, title: r.title }),
      badge(r.kind),
      r.done ? badge(r.ok ? "done" : "failed", r.ok ? "ok" : "bad") : badge("running", "flow"),
      h("span", { class: "spacer" }),
      h("span", { class: "run-sub", text: [r.sub, r.projectId ? "project " + short(r.projectId) : null, `${fmtTime(r.startedAt || r.updatedAt)} · ${timeAgo(r.updatedAt)}`, r.done && total > 0 ? (total / 1000).toFixed(1) + " s" : null].filter(Boolean).join(" · ") }),
      fold),
    open ? chain : h("div", { class: "run-path", text: r.nodes.map((n) => n.phase).join("  →  ") }));
}
function arrow() {
  const a = h("span", { class: "arrow" });
  a.innerHTML = '<svg viewBox="0 0 26 14" aria-hidden="true"><path d="M0 7h22M17 2l6 5-6 5" stroke="currentColor" fill="none" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  return a;
}
