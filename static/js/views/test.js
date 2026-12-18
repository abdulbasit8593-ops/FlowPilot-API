// Pipeline test: the whole loop this API exists for, run from the dashboard.
// image prompt -> 1 image -> 4K download -> upload back -> videos from it (start frame) -> files.
import { h, $, fmtTime } from "../util.js";
import { apiCall } from "../api.js";
import * as log from "../log.js";
import { on } from "../bus.js";
import { status, setBusy, clearBusy, applyGating, currentProjectId, prefs } from "../state.js";
import { jsonBlock } from "../components/json-view.js";
import { page, card, button, badge, select, field, empty, notice, kv, icon, errorBox, statusTone } from "../ui.js";

let offs = [];
let current = null;
let jobs = [];
const STEP_LABEL = { project: "Project", image: "Generate image", "image-4k": "Download 4K", upload: "Upload back", videos: "Generate videos", deliver: "Deliver" };
const STEP_ICON = { project: "folder_open", image: "image", "image-4k": "4k", upload: "upload", videos: "movie", deliver: "inventory_2" };

export async function mount(root) {
  const f = prefs.get("test.form", {});
  root.append(page("Pipeline test", "The whole loop, live: image → 4K download → upload back → videos from it → files back to you.", [],
    h("div", { class: "split" },
      card({ title: "Run the pipeline", icon: "play_circle", body: [
        field("Image prompt", h("textarea", { class: "textarea", id: "t-iprompt", rows: 3, placeholder: "What the image should show…",
          text: f.imagePrompt || "A photorealistic portrait of a woman in a sunlit kitchen holding a glass of water, soft morning light, 35mm" })),
        field("Video prompt", h("textarea", { class: "textarea", id: "t-vprompt", rows: 3, placeholder: "Leave empty to reuse the image prompt",
          text: f.videoPrompt || "Camera slowly pushes in, she lifts the glass and smiles, natural motion" }), "The 4K image is the start frame of the videos."),
        h("div", { class: "form-grid" },
          field("Image model", select("t-imodel", ["Nano Banana 3", "Nano Banana 2.1", "Nano Banana 2 Lite", "Nano Banana Pro"], f.imageModel || "Nano Banana 3")),
          field("Aspect ratio", select("t-ratio", ["9:16", "16:9"], f.aspectRatio || "9:16")),
          field("Image download", select("t-quality", [["4k", "4K upscaled"], ["2k", "2K upscaled"], ["original", "Original 1K"]], f.imageQuality || "4k")),
          field("Videos", select("t-count", [["x1", "1"], ["x2", "2"], ["x3", "3"], ["x4", "4"]], f.videoCount || "x2")),
          field("Duration", select("t-seconds", [["4s", "4 s"], ["6s", "6 s"], ["8s", "8 s"]], f.seconds || "8s"))),
        h("div", { class: "faint small", text: "Videos use Veo 3.1 - Lite [Lower Priority] (free). Every step and every error is shown below." }),
        h("div", { class: "row l" }, button("Run test", { icon: "play_arrow", kind: "primary", needsBrowser: true, id: "t-run", onclick: run }), h("span", { class: "muted small", id: "t-project" })),
      ] }),
      card({ title: "Previous runs", icon: "history", subtitle: "this server session", flush: true, bodyId: "t-jobs", body: [] })),
    card({ title: "Pipeline", icon: "account_tree", id: "t-live", bodyId: "t-steps", body: [empty("Nothing running. Press Run test.", true)] }),
    card({ title: "Result", icon: "inventory_2", id: "t-result", cls: "hidden", bodyId: "t-result-body", body: [] })));
  updateProject();
  offs.push(on("status", () => { applyGating(); updateProject(); }),
    on("ws:pipeline", (j) => { upsert(j); if (!current || current.jobId === j.jobId || j.status === "running") { current = j; render(); } renderJobs(); }));
  applyGating();
  const r = await apiCall("/api/pipeline", "GET");
  if (r.success) { jobs = r.jobs || []; renderJobs(); const running = jobs.find((j) => j.status === "running") || jobs[0]; if (running) { current = running; render(); } }
  else renderJobs();
}
export function unmount() { offs.forEach((f) => f()); offs = []; }

function updateProject() {
  const el = $("t-project"); if (!el) return;
  const pid = currentProjectId();
  el.textContent = pid ? `Runs inside project ${pid.slice(0, 8)}…` : "Open a project on Flow first (Projects → Open in Flow).";
}
function upsert(j) { const i = jobs.findIndex((x) => x.jobId === j.jobId); if (i >= 0) jobs[i] = j; else jobs.unshift(j); }
async function run(e) {
  const form = { imagePrompt: $("t-iprompt").value.trim(), videoPrompt: $("t-vprompt").value.trim(), imageModel: $("t-imodel").value, aspectRatio: $("t-ratio").value,
    imageQuality: $("t-quality").value, videoCount: $("t-count").value, seconds: $("t-seconds").value, projectId: currentProjectId() };
  if (!form.imagePrompt) return log.local("warn", "Type an image prompt first.");
  prefs.set("test.form", form);
  const b = setBusy(e.currentTarget, "Starting…");
  const r = await apiCall("/api/pipeline/run", "POST", form);
  clearBusy(b);
  if (!r.success) return;
  current = r.job; upsert(r.job); render(); renderJobs();
  log.local("success", `Pipeline ${r.jobId} started — follow it below (and in Activity).`);
}
function renderJobs() {
  const box = $("t-jobs"); if (!box) return;
  box.innerHTML = "";
  if (!jobs.length) { box.append(empty("No runs yet.")); return; }
  const list = h("div", { class: "list" });
  for (const j of jobs.slice(0, 12)) list.append(h("a", { class: "list-row", href: "#", onclick: (ev) => { ev.preventDefault(); current = j; render(); renderJobs(); } },
    icon(j.status === "complete" ? "check_circle" : j.status === "failed" ? "error" : "progress_activity", j.status === "complete" ? "ok-text" : j.status === "failed" ? "bad-text" : "spin"),
    h("span", { class: "truncate", style: { flex: "1" }, text: (j.params && j.params.imagePrompt || "").slice(0, 60) }),
    badge(j.status, statusTone(j.status)), h("span", { class: "faint small mono", text: fmtTime(j.createdAt) })));
  box.append(list);
}
function render() {
  const box = $("t-steps"); if (!box || !current) return;
  const j = current;
  box.innerHTML = "";
  box.append(h("div", { class: "row" }, badge(j.status, statusTone(j.status)),
    h("span", { class: "mono small faint", text: j.jobId }), h("span", { class: "faint small", text: `started ${fmtTime(j.createdAt)}` + (j.completedAt ? ` · finished ${fmtTime(j.completedAt)}` : "") })));
  const chain = h("div", { class: "chain" });
  (j.steps || []).forEach((s, i) => {
    if (i) { const a = h("span", { class: "arrow" }); a.innerHTML = '<svg viewBox="0 0 26 14"><path d="M0 7h22M17 2l6 5-6 5" stroke="currentColor" fill="none" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>'; chain.append(a); }
    const cls = s.status === "done" ? " ok" : s.status === "failed" ? " bad" : s.status === "running" ? " current" : s.status === "skipped" ? " skipped" : "";
    chain.append(h("div", { class: "node" + cls },
      h("div", { class: "n-phase" }, icon(STEP_ICON[s.name] || "bolt", "sm"), " ", STEP_LABEL[s.name] || s.name),
      h("div", { class: "n-msg", text: s.error ? s.error : (s.detail || s.status) }),
      h("div", { class: "n-meta" }, s.startedAt ? h("span", { text: fmtTime(s.startedAt) + (s.endedAt ? " → " + fmtTime(s.endedAt) : " …") }) : h("span", { text: s.status }))));
  });
  box.append(chain);
  if (j.error) box.append(errorBox("Failed — " + j.error, j.screenshot));
  const rbox = $("t-result"), rb = $("t-result-body");
  const res = j.result || {};
  const has = res.image || res.image4k || (res.videos && res.videos.length) || (res.errors && res.errors.length);
  rbox.classList.toggle("hidden", !has);
  if (!has) return;
  rb.innerHTML = "";
  const files = h("div", { class: "result-list" });   // one file per row (the user's rule for review cards)
  if (res.image) files.append(fileCard("Generated image (1K)", h("img", { src: res.image.thumbUrl || res.image.clipUrl, alt: "" }), [["media id", res.image.mediaName], ["file", res.image.localFile]], res.image.clipUrl));
  if (res.image4k) files.append(fileCard(`Downloaded ${res.image4k.chosen || "4K"}`, h("img", { src: res.image4k.url, alt: "" }), [["file", res.image4k.path], ["size", Math.round((res.image4k.bytes || 0) / 1024) + " KB"]], res.image4k.url));
  if (res.upload) files.append(fileCard("Uploaded back to Flow", h("div", { class: "tile-fallback", text: "on Flow as " + res.upload.mediaName.slice(0, 8) + "…" }), [["media id", res.upload.mediaName], ["file name", res.upload.filename]], null));
  for (const v of res.videos || []) files.append(fileCard("Video", h("video", { src: v.clipUrl, controls: true, muted: true, playsinline: true, preload: "metadata" }), [["media id", v.mediaName], ["file", v.localFile]], v.clipUrl));
  rb.append(files);
  if (res.videoGeneration) rb.append(h("div", { class: "muted small", text: `Video batch ${res.videoGeneration.uid || ""}: ${res.videoGeneration.completedCount ?? "?"}/${res.videoGeneration.expectedCount ?? "?"} finished` + (res.videoGeneration.failedCount ? `, ${res.videoGeneration.failedCount} failed on Flow` : "") }));
  for (const e of res.errors || []) rb.append(errorBox(`${e.step}: ${e.error}`));
  rb.append(h("details", {}, h("summary", { class: "faint small", text: "raw job JSON" }), jsonBlock(j, { title: "pipeline job" })));
}
function fileCard(title, media, rows, href) {
  return h("div", { class: "card result-card" },
    h("div", { class: "tile", style: { aspectRatio: "16 / 10", border: "none", cursor: "default" } }, media),
    h("div", { class: "card-body tight" }, h("div", { class: "card-title", text: title }), kv(rows),
      href ? h("a", { class: "btn sm", href, target: "_blank", rel: "noopener" }, icon("open_in_new", "sm"), "Open file") : null));
}
