import { h, $, escapeHtml } from "./util.js";
import { emit } from "./bus.js";
import * as log from "./log.js";
import { apiCall } from "./api.js";

// Everything running right now: key -> {key, kind, title, detail(html), error, progress, external, projectId, done, ok, ts}
export const procs = new Map();

export function upsertProc(key, data) {
  const prev = procs.get(key) || {};
  procs.set(key, { ...prev, ...data, key, ts: prev.ts || Date.now() });
  render();
}
export function finishProc(key, ok, lingerMs) {
  const p = procs.get(key);
  if (!p) return;
  p.done = true; p.ok = ok; render();
  setTimeout(() => { procs.delete(key); render(); }, lingerMs || (ok ? 5000 : 30000));
}
function render() {
  const items = [...procs.values()].sort((a, b) => b.ts - a.ts);
  const running = items.filter((p) => !p.done);
  const count = $("procs-count");
  if (count) count.textContent = String(running.length);
  const list = $("procs-list");
  if (list) {
    list.innerHTML = "";
    if (!items.length) list.append(h("div", { class: "faint tiny", text: "Nothing running." }));
    for (const p of items.slice(0, 5)) {
      list.append(h("a", { class: "proc-mini" + (p.done ? (p.ok ? " done" : " error") : ""), href: "#/activity",
        title: (p.detail || "").replace(/<[^>]+>/g, "") + (p.error ? "\n" + p.error : "") },
        h("span", { class: "k", text: (p.kind || "task") + (p.external ? " · manual" : "") + (p.done ? (p.ok ? " · done" : " · failed") : "") }),
        h("span", { class: "t", text: p.title || "" }),
        p.progress != null && !p.done ? h("div", { class: "progress" }, h("span", { style: { width: Math.max(2, Math.min(100, p.progress)) + "%" } })) : null));
    }
    if (items.length > 5) list.append(h("div", { class: "faint tiny", text: `+${items.length - 5} more` }));
  }
  emit("procs:changed", running.length);
}

export function handleActivityStart(ev) {
  upsertProc("act:" + ev.id, { kind: "request", title: ev.title || ev.path, detail: `<b>${escapeHtml(ev.path)}</b>`, progress: null });
}
export function handleActivityEnd(ev) {
  if (!procs.has("act:" + ev.id)) return;
  upsertProc("act:" + ev.id, { detail: `<b>${escapeHtml(ev.path)}</b> — ${escapeHtml(ev.summary || "")} (${ev.durationMs}ms)`,
    error: ev.ok ? null : ev.error || ev.summary });
  finishProc("act:" + ev.id, !!ev.ok, ev.ok ? 3500 : 25000);
}
const GEN_TERMINAL = ["complete", "partial", "failed", "lost", "timeout"];
export function handleGenerationFrame(g) {
  const key = "gen:" + g.generationId;
  const expected = g.expectedCount || (g.tiles ? g.tiles.length : 0) || "?";
  const counts = `<b>${g.completedCount || 0}</b>/${expected} done` +
    (g.failedCount ? ` · <b>${g.failedCount} failed</b>` : "") + (g.missingCount ? ` · ${g.missingCount} missing` : "");
  const meta = [g.modelText, g.aspectRatio, g.duration].filter(Boolean).join(" · ");
  const e0 = g.errors && g.errors[0];
  const firstErr = e0 ? `${e0.message || ""}${e0.name ? " (" + e0.name + ")" : ""}${(e0.reasons || []).length ? " [" + e0.reasons.join(", ") + "]" : ""}` : null;
  upsertProc(key, { kind: "generation", external: !!g.external, projectId: g.projectId,
    title: `${g.mode === "video" ? "Video" : "Image"}: ${(g.prompt || "").slice(0, 60) || "(no prompt)"}`,
    detail: `${escapeHtml(g.status === "queued" ? "waiting in Flow's queue" : g.status)} · ${counts}` + (meta ? `<br>${escapeHtml(meta)}` : ""),
    error: g.status === "failed" || g.status === "partial" ? (firstErr || g.error) : null,
    progress: g.progress ?? 0 });
  if (GEN_TERMINAL.includes(g.status)) {
    const ok = g.status === "complete";
    finishProc(key, ok, ok ? 8000 : 60000);
    if (g.status === "failed" || g.status === "partial")
      log.local("error", `Generation ${g.generationId}${g.external ? " (manual)" : ""} ${g.status.toUpperCase()}: ${firstErr || g.error || "no message"}`);
    if (g.projectId) emit("project:changed", { projectId: g.projectId, reason: "generation " + g.status });
  }
}
const UP_TERMINAL = ["complete", "failed", "lost", "timeout"];
export function handleUploadFrame(u) {
  const key = "up:" + (u.uploadId || u.filename);
  upsertProc(key, { kind: "upload", title: `Upload: ${u.filename || "?"}`,
    detail: `${escapeHtml(u.status)}${u.mediaName ? ` · <b>${escapeHtml(u.mediaName.slice(0, 12))}…</b>` : ""}`,
    error: UP_TERMINAL.includes(u.status) && u.status !== "complete" ? (u.error || u.status) : null,
    progress: u.progress ?? (u.status === "complete" ? 100 : 10) });
  if (UP_TERMINAL.includes(u.status)) {
    finishProc(key, u.status === "complete", u.status === "complete" ? 6000 : 30000);
    if (u.status === "complete") emit("upload:done", u);
  }
}
export function handleArchiveFrame(s) {
  const key = "arch:" + s.projectId;
  const pct = s.total ? Math.round((100 * s.done) / s.total) : (s.status === "complete" ? 100 : 3);
  upsertProc(key, { kind: s.kind || "archive", projectId: s.projectId, title: `${s.kind === "gallery-sync" ? "Gallery sync" : "Archive"} ${String(s.projectId).slice(0, 8)}…`,
    detail: `${escapeHtml(s.phase || s.status)} · ${s.done}/${s.total} clip(s) · ${Math.round((s.savedBytes || 0) / 1048576)} MB`,
    error: s.status === "failed" ? s.error : null, progress: pct });
  emit("archive", s);
  if (s.status === "complete" || s.status === "failed") {
    finishProc(key, s.status === "complete", 8000);
    log.local(s.status === "complete" ? "success" : "error",
      s.status === "complete" ? `Project archived: ${s.done - s.failed}/${s.total} clip(s) on disk.` : `Archive failed: ${s.error || "unknown"}`);
    emit("project:changed", { projectId: s.projectId, reason: "archive " + s.status });
  }
}
export function handleJobFrame(j) {
  const key = "job:" + j.jobId;
  upsertProc(key, { kind: "job", title: `Generate & return (${j.mode})`, detail: `${escapeHtml(j.status)} — ${escapeHtml(j.phase || "")}`,
    error: j.status === "failed" ? j.error : null,
    progress: { queued: 5, preparing: 25, generating: 55, downloading: 85, complete: 100, failed: 100 }[j.status] ?? 10 });
  if (j.status === "complete" || j.status === "failed") finishProc(key, j.status === "complete", j.status === "complete" ? 8000 : 45000);
}
// Frames can arrive out of order on localhost; never move a job's display backwards.
const THUMB_RANK = { starting: 0, listing: 1, downloading: 2, complete: 3, failed: 3 };
const thumbLatest = new Map();
export function handleThumbnailsFrame(s) {
  if (!s) return;
  const rank = THUMB_RANK[s.status] ?? 0;
  const seen = thumbLatest.get(s.jobId);
  if (seen && (rank < seen.rank || (rank === seen.rank && (s.done || 0) < seen.done))) return;
  thumbLatest.set(s.jobId, { rank, done: s.done || 0 });
  const key = "thumbs:" + s.jobId;
  const pct = s.total ? Math.round((100 * s.done) / s.total) : (s.status === "complete" ? 100 : 3);
  upsertProc(key, { kind: "thumbnails", title: "Project thumbnails",
    detail: `${escapeHtml(s.status)} · ${s.done}/${s.total} · ${s.saved} saved · ${s.skipped} skipped · ${s.failed} failed`,
    error: s.status === "failed" ? s.error : (s.failed ? `${s.failed} failed — see log` : null), progress: pct });
  emit("thumbnails", s);
  if (s.status === "complete" || s.status === "failed") {
    finishProc(key, s.status === "complete" && !s.failed, 8000);
    for (const e of (s.errors || []).slice(0, 10)) log.local("warn", `Thumbnail failed for ${e.projectId} (${e.name || "?"}): ${e.error}`, true);
  }
}
export function handleWarmupFrame(w) {
  if (!w) return;
  const key = "warmup:" + w.runId;
  const steps = w.steps || [];
  const done = steps.filter((s) => s.status === "done").length;
  const cur = steps.find((s) => s.status === "running" || s.status === "waiting");
  upsertProc(key, { kind: "warmup", title: "Warm-up" + (w.account && w.account.email ? ": " + w.account.email : ""),
    detail: escapeHtml(cur ? `${cur.label}: ${cur.detail || "…"}` : w.state),
    error: w.state === "failed" ? w.error : null, progress: Math.round((100 * done) / Math.max(1, steps.length)) });
  if (["ready", "failed", "signed-out"].includes(w.state)) finishProc(key, w.state === "ready", w.state === "ready" ? 5000 : 30000);
}
export function handleDownloadFrame(b) {
  if (!b) return;
  const key = "dl:" + b.batchId;
  const c = b.counts || {};
  const total = (b.items || []).length;
  const finished = (c.done || 0) + (c.failed || 0);
  upsertProc(key, { kind: "download", projectId: b.projectId, title: `Download ${total} × ${String(b.quality || "").toUpperCase()}`,
    detail: `${c.done || 0} saved · ${(c.upscaling || 0) + (c.requesting || 0) + (c.downloading || 0) + (c.saving || 0)} working · ${c.failed || 0} failed`,
    error: c.failed ? `${c.failed} failed` : null, progress: total ? Math.round((100 * finished) / total) : 0 });
  emit("download", b);
  if (b.status === "done") finishProc(key, !c.failed, c.failed ? 30000 : 8000);
}
export async function seedProcesses() {
  const res = await apiCall("/api/processes", "GET");
  if (!res.success) return;
  (res.requests || []).forEach(handleActivityStart);
  (res.generations || []).forEach(handleGenerationFrame);
  (res.uploads || []).forEach(handleUploadFrame);
  (res.archives || []).forEach(handleArchiveFrame);
  (res.integrationJobs || []).forEach(handleJobFrame);
  (res.downloads || []).forEach(handleDownloadFrame);
  if (res.warmup) handleWarmupFrame(res.warmup);
  const t = await apiCall("/api/thumbnails-status", "GET");
  if (t.success && t.status && t.status.status !== "complete") handleThumbnailsFrame(t.status);
}
