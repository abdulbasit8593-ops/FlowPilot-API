// Generate: settings, the prompt (with "@" image references), the frames /
// ingredients it uses, uploads, and the generations it started - followed live
// to the end with Google Flow's own error and a screenshot when one fails.
//
// The page keeps its own state and sends everything at once; the API then
// clears Flow's prompt box, types the prompt (each @ through Flow's own "@"
// menu, so Flow attaches the images exactly as for a person) and brings the
// frames / ingredients to what this page shows.
import { h, $, fmtTime, put } from "../util.js";
import { apiCall } from "../api.js";
import * as log from "../log.js";
import { on } from "../bus.js";
import { status, setBusy, clearBusy, applyGating, currentProjectId, prefs } from "../state.js";
import { jsonBlock } from "../components/json-view.js";
import { createPromptEditor } from "../components/prompt-editor.js";
import { page, card, button, badge, select, segmented, field, notice, empty, kv, progress, icon, errorBox, statusTone } from "../ui.js";

// Flow's video menu on 2026-12-11: Omni 1.2 Flash, Veo 3.1 - Lite, Veo 3.1 - Lite [Lower Priority] (Omni 1.1 retired 2026-12-05)
const VIDEO_MODELS = ["Veo 3.1 - Lite [Lower Priority]", "Veo 3.1 - Lite", "Omni 1.2 Flash", "Veo 3.1 - Fast", "Veo 3.1 - Quality"];
const IMAGE_MODELS = ["Nano Banana 3", "Nano Banana 2.1", "Nano Banana 2 Lite", "Nano Banana Pro"];   // Nano Banana 3 first: the default since 2026-12-10
// Image: Flow's 14 ratios since 2026-12-04 (app/engine/settings.py IMAGE_RATIOS), the usual ones first. The nine newer
// ones exist only on Nano Banana 2.1 and (since 2026-12-10) Nano Banana 3, so they are offered with those two only.
const RATIOS = { video: ["9:16", "16:9"],
                 image: ["9:16", "16:9", "1:1", "4:5", "3:4", "4:3", "2:3", "3:2", "5:4", "21:9", "4:1", "1:4", "8:1", "1:8"] };
const NB21_ONLY = new Set(["4:5", "2:3", "3:2", "5:4", "21:9", "4:1", "1:4", "8:1", "1:8"]);
const NEW_RATIO_MODELS = new Set(["Nano Banana 2.1", "Nano Banana 3"]);
const ratiosNow = () => (form.mode === "video" ? RATIOS.video
  : RATIOS.image.filter((r) => NEW_RATIO_MODELS.has(form.imageModel) || !NB21_ONLY.has(r)));
const FREE = new Set([...IMAGE_MODELS, "Veo 3.1 - Lite [Lower Priority]"]);
const GEN_TERMINAL = new Set(["complete", "partial", "failed", "lost", "timeout", "refused"]);

let offs = [];
let ed = null;                    // the prompt editor
let images = [];                  // this project's images (Flow's contents): {mediaId, title, thumbUrl, source}
let imagesPid = null;
let showAllImages = false;
const uploads = new Map();        // uploadId -> last upload frame
const gens = new Map();           // generationId -> last tracking frame
// What this page will send: settings + references (Flow's rules applied as you go)
let form = prefs.get("generate.form", { mode: "image", subMode: "frames", imageModel: "Nano Banana 3", videoModel: "Veo 3.1 - Lite [Lower Priority]",
  ratio: "9:16", seconds: "8s", quantity: "x1" });
// A form saved before 2026-12-11 may still name Omni 1.1 Flash, which Flow retired: it is Omni 1.2 now.
if (/omni/i.test(form.videoModel || "") && !VIDEO_MODELS.includes(form.videoModel)) form.videoModel = "Omni 1.2 Flash";
let refs = { start: null, end: null, ingredients: [] };
let flowBox = null;               // Flow's prompt box after "Prepare in Flow" (text, chips, references, disabled flags)

export async function mount(root) {
  ed = createPromptEditor({
    placeholder: "Describe what to make. Type @ after a space to reference an image of this project…",
    getImages: () => images,
    onChange: () => paintValidity(),
    onMention: (m) => mentioned(m),
    onSubmit: () => { const b = $("g-submit"); if (b && !b.disabled) b.click(); },
  });
  root.append(page("Generate", "Write the prompt, reference images with @, pick the settings. Google Flow's own answer decides; every output is followed to the end.",
    [button("Read Flow's settings", { icon: "download", size: "sm", kind: "quiet", needsBrowser: true, id: "g-scan", title: "Fill the form with what Flow's prompt box is set to now", onclick: scanSettings })],
    h("div", { class: "split" },
      h("div", { class: "stack l" },
        card({ title: "Prompt", icon: "edit_note", subtitle: "@ after a space opens this project's images · Enter picks · Ctrl+Enter generates", body: [
          h("div", { id: "g-project-line" }),
          ed.el,
          h("div", { class: "stack s", id: "g-refs" }),
          h("div", { class: "row l" },
            button("Generate", { icon: "auto_awesome", kind: "primary", needsBrowser: true, id: "g-submit", onclick: submit }),
            button("Prepare in Flow", { size: "sm", kind: "quiet", needsBrowser: true, id: "g-inject", title: "Set Flow up exactly as Generate would (settings, prompt with its @ references, frames / ingredients) without pressing Generate", onclick: inject }),
            button("Apply settings only", { size: "sm", kind: "quiet", needsBrowser: true, id: "g-apply", onclick: applySettings }),
            h("span", { class: "spacer" }), h("span", { class: "faint small", id: "g-cost" })),
          h("div", { id: "g-submit-error" }),
        ] }),
        card({ title: "Your generations", icon: "history", subtitle: "followed through Google Flow's own status answers", id: "g-gens-card", flush: true, bodyId: "g-gens", body: [] })),
      h("div", { class: "stack l" },
        card({ title: "Settings", icon: "tune", bodyId: "g-settings", body: [] }),
        card({ title: "Images in this project", icon: "photo_library", subtitle: "what @ and the frame / ingredient slots can use",
          actions: [button("Upload", { icon: "upload", size: "sm", kind: "primary", needsBrowser: true, id: "g-upload", onclick: () => $("g-file").click() }),
            h("input", { type: "file", id: "g-file", accept: "image/*", class: "hidden", multiple: true, onchange: uploadFiles })],
          body: [h("div", { class: "stack s", id: "g-uploads" }), h("div", { id: "g-gallery" })] }),
        card({ title: "Flow right now", icon: "visibility", subtitle: "the generation tab's prompt box", bodyId: "g-live",
          actions: [button("Copy into the form", { size: "sm", kind: "quiet", onclick: () => syncForm(status.flowState, true) })], body: [] })))));
  renderSettings(); renderRefs(); renderLive(); renderProjectLine(); renderGens(); renderUploads();
  offs.push(
    on("status", () => { renderLive(); renderProjectLine(); if (currentProjectId() !== imagesPid) loadImages(); applyGating(); }),
    on("ws:upload", (u) => { uploads.set(u.uploadId || u.filename, u); renderUploads();
      if (u.status === "complete") { showNewMedia(u.mediaName); setTimeout(() => { uploads.delete(u.uploadId); renderUploads(); }, 8000); } }),
    on("ws:generation", (g) => { gens.set(g.generationId, g); renderGens(); }),
    on("project:changed", (e) => { if (e && e.projectId === currentProjectId()) loadImages(); }));
  applyGating();
  apiCall("/api/generations", "GET").then((r) => { if (r.success) { for (const g of r.generations || []) gens.set(g.generationId, g); renderGens(); } });
  apiCall("/api/uploads", "GET").then((r) => { if (r.success) { for (const u of (r.uploads || []).slice(0, 6)) if (!["complete"].includes(u.status)) uploads.set(u.uploadId, u); renderUploads(); } });
  await loadImages();
}
export function unmount() { offs.forEach((f) => f()); offs = []; ed = null; }

/* ---------- settings ---------- */
const save = () => prefs.set("generate.form", form);
const isVideo = () => form.mode === "video";
const isFrames = () => isVideo() && form.subMode === "frames";
const model = () => (isVideo() ? form.videoModel : form.imageModel);
// Flow's caps: Veo uses 3 ingredients, and ingredients need an 8 s duration with Veo.
const ingredientCap = () => (isVideo() && !/omni/i.test(model()) ? 3 : null);
function allowedSeconds() {
  if (/omni/i.test(model())) return Array.from({ length: 13 }, (_, i) => `${i + 3}s`);   // Omni 1.2: 3-15 s (a slider on Flow)
  return form.subMode === "ingredients" ? ["8s"] : ["4s", "6s", "8s"];
}
function renderSettings() {
  const box = $("g-settings");
  if (!box) return;
  if (!ratiosNow().includes(form.ratio)) form.ratio = ratiosNow()[0];
  if (isVideo() && !allowedSeconds().includes(form.seconds)) form.seconds = allowedSeconds().slice(-1)[0];
  box.innerHTML = "";
  put(box,
    field("Kind", segmented("g-mode", [["image", "Image", "image"], ["video", "Video", "movie"]], form.mode, (v) => { setMode(v); })),
    isVideo() ? field("Video from", segmented("g-submode", [["frames", "Frames", "start"], ["ingredients", "Ingredients", "category"]], form.subMode, (v) => { setSubMode(v); }),
      form.subMode === "frames" ? "A start (and end) frame image; @ fills them in order." : "Up to 3 images the video is made of (Veo); needs 8 s.") : null,
    h("div", { class: "form-grid" },
      field("Model", select("g-model", (isVideo() ? VIDEO_MODELS : IMAGE_MODELS).map((m) => [m, m + (FREE.has(m) ? " · free" : "")]), model(),
        { onchange: (e) => { if (isVideo()) form.videoModel = e.target.value; else form.imageModel = e.target.value; save(); renderSettings(); renderRefs(); } }),
        null, { span: true }),
      field("Aspect ratio", select("g-ratio", ratiosNow(), form.ratio, { onchange: (e) => { form.ratio = e.target.value; save(); renderRefs(); } }),
        !isVideo() && !NEW_RATIO_MODELS.has(form.imageModel) ? "4:5, 2:3, 21:9 and more: Nano Banana 2.1 and 3 only." : null),
      isVideo() ? field("Duration", select("g-seconds", allowedSeconds().map((s) => [s, s.replace("s", " s")]), form.seconds, { onchange: (e) => { form.seconds = e.target.value; save(); } })) : null,
      field("Outputs", select("g-qty", [["x1", "1"], ["x2", "2"], ["x3", "3"], ["x4", "4"]], form.quantity, { onchange: (e) => { form.quantity = e.target.value; save(); renderCost(); } }))));
  renderCost();
}
function renderCost() {
  const el = $("g-cost");
  if (el) el.textContent = FREE.has(model()) ? `${model()} · free on your plan` : `${model()} · uses Flow credits`;
}
function setMode(m) {
  if (m === form.mode) return;
  const wasFrames = isFrames();
  form.mode = m; save();
  convertRefs(wasFrames);
  renderSettings(); renderRefs();
}
function setSubMode(s) {
  if (s === form.subMode) return;
  const wasFrames = isFrames();
  form.subMode = s; save();
  convertRefs(wasFrames);
  renderSettings(); renderRefs();
}
// Frames <-> ingredients keep the same images, in order.
function convertRefs(wasFrames) {
  if (wasFrames && !isFrames()) refs = { start: null, end: null, ingredients: [refs.start, refs.end].filter(Boolean) };
  else if (!wasFrames && isFrames()) refs = { start: refs.ingredients[0] || null, end: refs.ingredients[1] || null, ingredients: [] };
}
function payload() {
  const s = { mode: form.mode, aspectRatio: form.ratio, quantity: form.quantity, modelName: model() };
  if (isVideo()) { s.subMode = form.subMode; s.seconds = form.seconds; }
  return s;
}
function syncForm(fs, announce) {
  if (!fs || !(fs.activeModel || fs.aspectRatio || fs.quantity)) { if (announce) log.local("warn", "Flow's settings are not known yet — press Read Flow's settings first."); return; }
  const m = fs.mode || (IMAGE_MODELS.includes(fs.activeModel) ? "image" : fs.activeModel ? "video" : null);
  if (m) form.mode = m;
  if (fs.activeModel) { if (IMAGE_MODELS.includes(fs.activeModel)) form.imageModel = fs.activeModel; else if (VIDEO_MODELS.includes(fs.activeModel)) form.videoModel = fs.activeModel; }
  if (fs.aspectRatio && ratiosNow().includes(fs.aspectRatio)) form.ratio = fs.aspectRatio;
  if (fs.seconds) form.seconds = fs.seconds;
  if (fs.quantity) form.quantity = fs.quantity;
  const sub = (fs.subMode || "").toLowerCase();
  if (sub) form.subMode = sub.includes("ingredient") ? "ingredients" : "frames";
  save(); renderSettings(); renderRefs();
  if (announce) log.local("info", "The form now matches Flow's current settings.");
}
async function scanSettings(e) {
  const b = setBusy(e.currentTarget, "Reading…");
  const r = await apiCall("/api/scan-flow-settings", "POST");
  clearBusy(b);
  if (r.success && r.flowState) { syncForm(r.flowState, true); renderLive(r.flowState); }
}
async function applySettings(e) { const b = setBusy(e.currentTarget, "Applying…"); await apiCall("/api/set-settings", "POST", payload()); clearBusy(b); }

/* ---------- references (Flow's rules, applied as you go) ---------- */
// An @ reference does what it does in Flow: frames -> start, then end, then it
// REPLACES the start; image / ingredients -> one more ingredient.
function mentioned(m) {
  if (isFrames()) {
    if (!refs.start) refs.start = m.mediaId;
    else if (!refs.end) refs.end = m.mediaId;
    else refs.start = m.mediaId;
  } else if (!refs.ingredients.includes(m.mediaId)) refs.ingredients.push(m.mediaId);
  renderRefs();
}
function validIds() {
  if (isFrames()) return new Set([refs.start, refs.end].filter(Boolean));
  const cap = ingredientCap();
  return new Set(cap ? refs.ingredients.slice(0, cap) : refs.ingredients);
}
function paintValidity() { if (ed) ed.setValidity(validIds()); }
const imageOf = (id) => images.find((m) => m.mediaId === id) || { mediaId: id, title: id ? id.slice(0, 8) + "…" : "", thumbUrl: id ? `/api/media-image?name=${id}&thumbnail=true&projectId=${currentProjectId() || ""}` : null };

function renderRefs() {
  const box = $("g-refs");
  if (!box) return;
  box.innerHTML = "";
  const shape = isFrames() ? form.ratio.replace(":", " / ") : "1 / 1";
  const slot = (label, ic, id, onclear, onpick, extra = {}) => h("div", { class: "ref-slot" + (extra.over ? " over" : "") },
    h("div", { class: "lbl" }, icon(ic, "sm"), label, extra.note ? h("span", { class: "faint tiny", text: extra.note }) : null),
    id ? h("div", { class: "box filled", title: imageOf(id).title, style: { aspectRatio: shape } },
          h("img", { src: imageOf(id).thumbUrl, alt: "" }),
          button("", { icon: "close", size: "xs", cls: "x", title: "Remove", onclick: onclear }))
       : h("div", { class: "box", style: { aspectRatio: shape, cursor: "pointer" }, onclick: onpick, title: "Pick an image" },
          h("div", { class: "stack xs" }, icon("add_photo_alternate", "lg"), h("span", { text: "@ in the prompt, or click to pick" }))),
    id ? h("div", { class: "name", text: imageOf(id).title }) : null);
  if (isFrames()) {
    box.append(h("div", { class: "field-label", text: "Frames" }),
      h("div", { class: "ref-slots" },
        slot("Start frame", "first_page", refs.start, () => { refs.start = null; renderRefs(); }, () => pickImage((m) => { refs.start = m.mediaId; renderRefs(); })),
        slot("End frame", "last_page", refs.end, () => { refs.end = null; renderRefs(); }, () => pickImage((m) => { refs.end = m.mediaId; renderRefs(); }), // Flow ignores an end frame until there is a start frame
          refs.end && !refs.start ? { note: "needs a start frame", over: true } : { note: "optional" })));
  } else {
    const cap = ingredientCap();
    box.append(h("div", { class: "row" }, h("span", { class: "field-label", text: isVideo() ? "Ingredients" : "Reference images" }),
      cap ? h("span", { class: "faint small", text: `${model()} uses up to ${cap}` }) : null),
      h("div", { class: "ref-slots square" },
        ...refs.ingredients.map((id, i) => slot(`#${i + 1}`, "image", id, () => { refs.ingredients.splice(i, 1); renderRefs(); }, null,
          { over: cap && i >= cap, note: cap && i >= cap ? "not used" : null })),
        slot("Add", "add", null, null, () => pickImage((m) => { if (!refs.ingredients.includes(m.mediaId)) refs.ingredients.push(m.mediaId); renderRefs(); }))));
    if (cap && refs.ingredients.length > cap) box.append(notice("warn", "warning", `Flow uses only the first ${cap} ingredients with ${model()}; the others are shown disabled there too.`));
  }
  paintValidity();
  applyGating();
}
// A small picker over this project's images (the same list "@" shows).
function pickImage(done) {
  if (!images.length) { log.local("warn", "This project has no images yet — upload one first."); return; }
  let q = "";
  const close = () => ov.remove();
  const grid = h("div", { class: "tile-grid small" });
  const draw = () => {
    grid.innerHTML = "";
    const want = q.toLowerCase();
    for (const m of images.filter((x) => !want || (x.title || "").toLowerCase().includes(want)))
      grid.append(h("div", { class: "tile", style: { aspectRatio: "1 / 1" }, title: m.title, onclick: () => { close(); done(m); } },
        h("img", { src: m.thumbUrl, alt: "", loading: "lazy" }), h("div", { class: "tile-bottom", style: { opacity: 1 } }, h("span", { class: "title", text: m.title || m.mediaId }))));
  };
  const ov = h("div", { class: "overlay", onclick: (e) => { if (e.target === ov) close(); } },
    h("div", { class: "modal" },
      h("div", { class: "modal-head" }, icon("photo_library"), "Pick an image", h("span", { class: "spacer" }), button("", { icon: "close", size: "xs", kind: "quiet", onclick: close })),
      h("div", { class: "modal-body" },
        h("input", { class: "input", placeholder: "Filter by name…", oninput: (e) => { q = e.target.value; draw(); } }), grid)));
  document.body.append(ov);
  draw();
}

/* ---------- this project's images ---------- */
// Flow's project records list a fresh upload a moment after the tile is named: reload the
// gallery now and again until the new media shows up (bounded).
async function showNewMedia(mediaId, delays = [0, 2500, 6000, 15000]) {
  for (const d of delays) {
    if (d) await new Promise((r) => setTimeout(r, d));
    await loadImages();
    if (!mediaId || images.some((m) => m.mediaId === mediaId)) return;
  }
}

async function loadImages() {
  const pid = currentProjectId();
  imagesPid = pid;
  const box = $("g-gallery");
  if (!box) return;
  if (!pid) { images = []; box.innerHTML = ""; box.append(empty("Open a project first (Projects → Open in Flow).", true)); return; }
  if (!status.browserRunning) { box.innerHTML = ""; box.append(empty("Launch Chrome to read this project's images from Flow.", true)); return; }
  const r = await apiCall(`/api/media-gallery?projectId=${pid}`, "GET");
  if (imagesPid !== pid || !$("g-gallery")) return;
  if (!r.success) { box.innerHTML = ""; box.append(empty("Could not read the project's images: " + (r.error || "unknown"), true)); return; }
  images = (r.media || []).filter((m) => m.type === "image" && m.state === "complete" && m.source !== "upscale")
    .map((m) => ({ mediaId: m.mediaId, title: m.title || (m.prompt || "").slice(0, 40) || m.mediaId.slice(0, 8), thumbUrl: m.thumbUrl, source: m.source }));
  box.innerHTML = "";
  if (!images.length) { box.append(empty("No images yet — upload one, or generate some.", true)); renderRefs(); return; }
  const grid = h("div", { class: "tile-grid mini" });
  const limit = showAllImages ? images.length : 16;
  for (const m of images.slice(0, limit))
    grid.append(h("div", { class: "tile", style: { aspectRatio: "1 / 1" }, title: `${m.title}\nClick to reference it with @`,
      onclick: () => insertMention(m) },
      h("img", { src: m.thumbUrl, alt: "", loading: "lazy" }),
      h("div", { class: "tile-top" }, h("span", { class: "spacer" }), m.source === "upload" ? badge("upload", "warn") : null),
      h("div", { class: "tile-bottom" }, h("span", { class: "title", text: m.title }))));
  put(box, h("div", { class: "stack s" }, grid,
    images.length > 16 ? h("div", { class: "row" }, h("span", { class: "faint small", text: showAllImages ? `${images.length} images` : `${images.length - 16} more — or type @ and a name` }),
      h("span", { class: "spacer" }), button(showAllImages ? "Show fewer" : "Show all", { size: "xs", kind: "quiet", onclick: () => { showAllImages = !showAllImages; loadImages(); } })) : null,
    h("div", { class: "faint small", text: "Click an image to reference it at the end of the prompt." })));
  renderRefs();
}
// Clicking an image = typing "@" and picking it, at the end of the prompt.
function insertMention(m) {
  if (!ed) return;
  const cur = ed.getValue();
  const sep = cur && !/\s$/.test(cur) ? " " : "";
  ed.setValue(cur + sep + `@[${m.title}](${m.mediaId}) `, images);
  mentioned(m);
  ed.focus();
}

/* ---------- uploads (any mode: Flow's picker is opened without changing settings) ---------- */
async function uploadFiles(e) {
  const files = Array.from(e.target.files || []);
  e.target.value = "";
  const pid = currentProjectId();
  for (const f of files) {
    const key = "local:" + f.name;
    uploads.set(key, { uploadId: key, filename: f.name, status: "sending", progress: 2 });
    renderUploads();
    const dataUrl = await new Promise((resolve, reject) => { const r = new FileReader(); r.onload = () => resolve(r.result); r.onerror = reject; r.readAsDataURL(f); });
    const r = await apiCall("/api/upload-media", "POST", { filename: f.name, fileData: dataUrl, projectId: pid || undefined });
    uploads.delete(key);
    if (!r.success) uploads.set("err:" + f.name, { uploadId: "err:" + f.name, filename: f.name, status: "failed", error: r.error, screenshot: r.screenshot });
    else if (!uploads.has(r.uploadId)) uploads.set(r.uploadId, { uploadId: r.uploadId, filename: f.name, status: "uploading", progress: 10, via: r.via });
    renderUploads();
  }
}
function renderUploads() {
  const box = $("g-uploads");
  if (!box) return;
  box.innerHTML = "";
  for (const u of [...uploads.values()].reverse()) {
    const bad = ["failed", "lost", "timeout"].includes(u.status), done = u.status === "complete";
    box.append(h("div", { class: "stack s" },
      h("div", { class: "upload-card" }, icon(done ? "check_circle" : bad ? "error" : "upload", done ? "ok-text" : bad ? "bad-text" : "flow-text"),
        h("div", { class: "main-col" }, h("span", { class: "truncate", text: u.filename || "" }),
          !done && !bad ? progress(u.progress || 5, "flow") : h("span", { class: "faint small", text: done ? `on Flow · ${String(u.mediaName || "").slice(0, 8)}…` : u.status })),
        badge(u.status, statusTone(u.status)),
        bad ? button("", { icon: "close", size: "xs", kind: "quiet", onclick: () => { uploads.delete(u.uploadId); renderUploads(); } }) : null),
      bad ? errorBox(u.error || `Upload ${u.status}`, u.screenshot) : null));
  }
}

/* ---------- submit ---------- */
function wantedReferences() {
  if (isFrames()) return { start: refs.start, end: refs.end };
  return { ingredients: refs.ingredients.slice(0, ingredientCap() || undefined) };
}
async function submit(e) {
  const prompt = ed.getValue().trim();
  if (!prompt) return log.local("warn", "Write a prompt first.");
  const errBox = $("g-submit-error");
  errBox.innerHTML = "";
  const b = setBusy(e.currentTarget, "Submitting…");
  const r = await apiCall("/api/submit-generation-tracked", "POST", { prompt, settings: payload(), projectId: currentProjectId() || undefined,
    references: wantedReferences(), waitForSlot: true });
  clearBusy(b);
  if (r.success) { log.local("success", `Google Flow accepted it: ${(r.mediaIds || []).length} output(s) - tracking ${r.generationId}.`); return; }
  const id = "refused_" + Date.now();
  gens.set(id, { generationId: id, status: "refused", prompt, mode: form.mode, createdAt: new Date().toISOString(),
    expectedCount: 0, errors: r.flowError ? [r.flowError] : [], error: r.error, screenshot: r.screenshot });
  renderGens();
}
async function inject(e) {
  const prompt = ed.getValue().trim();
  if (!prompt) return log.local("warn", "Write a prompt first.");
  const errBox = $("g-submit-error");
  errBox.innerHTML = "";
  const b = setBusy(e.currentTarget, "Preparing…");
  // everything Generate does, except pressing Generate: the settings, a clean
  // prompt box, the prompt with its @ references, then the frames / ingredients
  const pid = currentProjectId() || undefined;
  if (pid && status.location && status.location.projectId !== pid) {
    const o = await apiCall("/api/open-project", "POST", { projectId: pid });
    if (!o.success) { clearBusy(b); errBox.append(errorBox(o.error, o.screenshot)); return; }
  }
  const st = await apiCall("/api/set-settings", "POST", payload());
  if (!st.success) { clearBusy(b); errBox.append(errorBox(st.error, st.screenshot)); return; }
  const r = await apiCall("/api/inject-prompt", "POST", { prompt, projectId: pid, clear: true });
  if (r.success) flowBox = r.promptState || null;
  if (!r.success) { clearBusy(b); errBox.append(errorBox(r.error, r.screenshot)); return; }
  log.local("success", `Typed into Flow: "${(r.verifiedText || "").slice(0, 60)}" (${(r.mentions || []).length} @ reference(s)).`);
  // then the frames / ingredients this page shows (picked in the slots, or set by @)
  const w = wantedReferences();
  if ((w.start || w.end) || (w.ingredients && w.ingredients.length)) {
    const a = await apiCall("/api/apply-references", "POST", { references: w });
    if (!a.success) errBox.append(errorBox(a.error, a.screenshot));
    else flowBox = a.promptState || flowBox;
  }
  clearBusy(b);
  renderLive();
}

/* ---------- generations ---------- */
function renderGens() {
  const box = $("g-gens");
  if (!box) return;
  const pid = currentProjectId();
  const list = [...gens.values()].filter((g) => !pid || !g.projectId || g.projectId === pid)
    .sort((a, b) => String(b.createdAt || "").localeCompare(String(a.createdAt || ""))).slice(0, 12);
  box.innerHTML = "";
  if (!list.length) { box.append(empty("Nothing generated from here yet.")); return; }
  for (const g of list) {
    const expected = g.expectedCount || (g.tiles ? g.tiles.length : 0) || "?";
    const term = GEN_TERMINAL.has(g.status);
    const errs = g.errors || [];
    box.append(h("div", { class: "gen-card" },
      h("div", { class: "row nowrap" },
        icon(g.mode === "video" ? "movie" : "image", "faint"),
        h("span", { class: "truncate", style: { flex: "1" }, text: (g.prompt || "(no prompt)").replace(/@\[([^\]]+)\]\([^)]*\)/g, "@$1") }),
        g.external ? badge("started in Chrome") : null,
        badge(g.status || "…", statusTone(g.status)),
        h("span", { class: "faint small", text: `${g.completedCount || 0}/${expected}` + (g.failedCount ? ` · ${g.failedCount} failed` : "") }),
        h("span", { class: "faint small mono", text: fmtTime(g.createdAt) })),
      !term ? progress(g.progress || 3, "flow") : null,
      errs.length ? h("div", { class: "stack s" }, ...dedupe(errs).map(({ e, n }) => errorBox({ ...e, message: (n > 1 ? `${n}× ` : "") + (e.message || "Google Flow reported a failure without a message.") }, g.screenshot)))
        : (g.error && term && g.status !== "complete" ? errorBox(g.error, g.screenshot) : null),
      g.status === "complete" || g.status === "partial" ? h("div", { class: "outputs" }, ...(g.tiles || []).filter((t) => t.mediaName && t.state === "complete").map((t) =>
        h("img", { src: `/api/media-image?name=${encodeURIComponent(t.mediaName)}&thumbnail=true&projectId=${g.projectId || pid}`, alt: "", loading: "lazy",
          title: "Open the file", onclick: () => window.open(`/api/clip?name=${encodeURIComponent(t.mediaName)}&projectId=${g.projectId || pid}`, "_blank") }))) : null));
  }
}
function dedupe(errors) {
  const seen = new Map();
  for (const e of errors) {
    const k = [e.message, e.name, (e.reasons || []).join(",")].join("|");
    seen.set(k, { e, n: (seen.get(k) || { n: 0 }).n + 1 });
  }
  return [...seen.values()];
}

/* ---------- what Flow shows now ---------- */
function renderLive(fsOverride) {
  const box = $("g-live");
  if (!box) return;
  const fs = fsOverride || status.flowState || {};
  box.innerHTML = "";
  const d = (v) => v || "—";
  box.append(kv([["kind", d(fs.mode)], ["video from", d(fs.subMode)], ["model", d(fs.activeModel)], ["ratio", d(fs.aspectRatio)], ["duration", d(fs.seconds)],
    ["outputs", d(fs.quantity)], ["project", status.location && status.location.projectId ? status.location.projectId.slice(0, 8) + "…" : "—"]]));
  // what "Prepare in Flow" left in Flow's prompt box, with Flow's own verdict on each reference
  if (flowBox) {
    const name = (id) => imageOf(id).title;
    const rows = [];
    if (flowBox.frames) {
      for (const [k, label] of [["start", "start frame"], ["end", "end frame"]]) {
        const id = flowBox.frames[k];
        if (id) rows.push(h("div", { class: "row nowrap small" }, badge(label, flowBox.frames[k + "Disabled"] ? "bad" : "ok"),
          h("span", { class: "truncate", text: name(id) }), flowBox.frames[k + "Disabled"] ? h("span", { class: "bad-text", text: "Flow will not use it" }) : null));
      }
    }
    for (const it of flowBox.ingredients || [])
      rows.push(h("div", { class: "row nowrap small" }, badge("ingredient", it.disabled ? "bad" : "ok"), h("span", { class: "truncate", text: name(it.mediaId) }),
        it.disabled ? h("span", { class: "bad-text", text: "Flow will not use it" }) : null));
    const bad = (flowBox.mentions || []).filter((m) => !m.valid).length;
    box.append(h("div", { class: "stack s" }, h("div", { class: "field-label", text: "Flow's prompt box after Prepare in Flow" }),
      h("div", { class: "muted small clamp-3", text: flowBox.text || "(empty)" }),
      ...rows, bad ? h("div", { class: "faint small", text: `${bad} @ reference(s) greyed out by Flow (no longer a reference)` }) : null));
  }
  box.append(h("details", {}, h("summary", { class: "faint small", text: "raw state" }), jsonBlock(fs, { title: "flowState" })));
}
function renderProjectLine() {
  const el = $("g-project-line");
  if (!el) return;
  el.innerHTML = "";
  const pid = currentProjectId();
  if (!pid) el.append(notice("warn", "folder_off", "No project open. Open one from Projects; generations run inside the open project."));
  else if (status.location && status.location.projectId && status.location.projectId !== pid)
    el.append(notice("info", "swap_horiz", `Generating into project ${pid.slice(0, 8)}… (Flow shows ${status.location.projectId.slice(0, 8)}… - it is opened first).`));
}
