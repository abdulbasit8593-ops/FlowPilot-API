import { h, fmtTime } from "../util.js";
import { badge } from "../ui.js";

// The narration of a running job (scan / refresh / archive) on the project
// page: one block per job, one line per step; a repeated phase (sweep 5, 10,
// 15...) replaces its previous line. Finished jobs are removed after 90 s
// unless they are the only one left.
export function createTimeline(container) {
  const jobs = new Map();
  function ingest(f) {
    if (!f || !f.jobId) return;
    container.classList.remove("hidden");
    let j = jobs.get(f.jobId);
    if (!j) {
      j = { head: h("div", { class: "row" }), lines: h("div", { class: "stack xs" }), seen: new Set() };
      j.el = h("div", { class: "run", dataset: { job: f.jobId, kind: f.kind } }, j.head, j.lines);
      container.prepend(j.el);
      jobs.set(f.jobId, j);
      while (container.children.length > 2) { const last = container.lastElementChild; jobs.delete(last.dataset.job); last.remove(); }
    }
    j.head.innerHTML = "";
    j.head.append(h("span", { class: "strong", text: f.kind }), h("span", { class: "faint small", text: `started ${fmtTime(f.startedAt)}` + (f.projectId ? ` · ${f.projectId.slice(0, 8)}…` : "") }),
      h("span", { class: "spacer" }), f.done ? badge(f.ok ? "done" : "failed", f.ok ? "ok" : "bad") : badge("running", "flow"));
    j.el.classList.toggle("failed", !!f.done && f.ok === false);
    j.el.classList.toggle("live", !f.done);
    const key = `${f.phase}|${f.message}`;
    if (j.seen.has(key)) return;
    j.seen.add(key);
    const line = h("div", { class: "row nowrap small", dataset: { phase: f.phase } },
      h("span", { class: "mono faint", style: { width: "92px", flex: "none" }, text: f.phase }),
      h("span", { class: "truncate " + (f.phase === "failed" ? "bad-text" : "muted"), style: { flex: "1" }, text: f.message }),
      h("span", { class: "faint tiny", text: f.source || "" }), h("span", { class: "faint tiny mono", text: (f.elapsedMs / 1000).toFixed(1) + " s" }));
    const prev = j.lines.lastElementChild;
    if (prev && prev.dataset.phase === f.phase && ["sweep", "download", "thumbnails"].includes(f.phase)) prev.replaceWith(line);
    else j.lines.append(line);
    if (f.done) setTimeout(() => {
      if (container.children.length > 1) { j.el.remove(); jobs.delete(f.jobId); }
      if (!container.children.length) container.classList.add("hidden");
    }, 90000);
  }
  function clear() { container.innerHTML = ""; jobs.clear(); container.classList.add("hidden"); }
  return { ingest, clear };
}
