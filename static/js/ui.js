// The dashboard's building blocks. Every page is made of these, so spacing,
// type and colour are the same everywhere (styles: css/app.css).
import { h } from "./util.js";

// Icons: Phosphor (the kit pages' set), drawn from the sprite in index.html. The views still name icons by their
// old Material names; PH maps each one to its Phosphor icon (a Phosphor name with a dash works as it is).
const PH = {
  space_dashboard: "gauge", grid_view: "squares-four", folder_open: "folder-open", folder: "folder", folder_off: "folder-dashed",
  auto_awesome: "sparkle", download: "download-simple", upload: "upload-simple", upload_file: "file-arrow-up",
  movie: "video-camera", image: "image", photo_library: "images", science: "flask", account_tree: "tree-structure",
  terminal: "terminal-window", settings: "gear-six", menu_book: "book-open", data_object: "brackets-curly",
  close: "x", check: "check", check_circle: "check-circle", error: "x-circle", warning: "warning", info: "info",
  sync: "arrows-clockwise", refresh: "arrow-clockwise", history: "clock-counter-clockwise", restore: "clock-counter-clockwise",
  open_in_new: "arrow-square-out", open_in_full: "arrows-out", "4k": "arrows-out", hd: "arrows-out-simple",
  screenshot_monitor: "camera", play_arrow: "play", play_circle: "play-circle", pending: "hourglass-medium",
  hourglass_top: "hourglass-medium", inventory_2: "package", delete: "trash", delete_forever: "trash",
  account_circle: "user-circle", person_off: "user-minus", group: "users-three", visibility: "eye", tune: "sliders-horizontal",
  sync_saved_locally: "cloud-check", send: "paper-plane-tilt", schedule: "clock", photo_size_select_large: "frame-corners",
  monitor_heart: "heartbeat", manage_search: "magnifying-glass", search: "magnifying-glass", edit_note: "note-pencil",
  edit: "pencil-simple", download_for_offline: "arrow-circle-down", content_copy: "copy", alternate_email: "at",
  add_photo_alternate: "image-square", add_circle: "plus-circle", add: "plus", radio_button_unchecked: "circle",
  circle: "circle", progress_activity: "circle-notch", remove: "minus", update: "clock-clockwise", swap_horiz: "arrows-left-right",
  bolt: "lightning", rocket_launch: "rocket-launch", http: "globe-simple", ads_click: "cursor-click", auto_fix_high: "magic-wand",
  save: "floppy-disk", first_page: "image", last_page: "frame-corners", pause: "pause",
};
export const iconName = (name) => PH[name] || (/^[a-z0-9]+(-[a-z0-9]+)+$/.test(name || "") ? name : "circle");
const SVG_NS = "http://www.w3.org/2000/svg";
export function icon(name, cls = "") {
  const ph = iconName(name);
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", ["ic", cls, ph === "circle-notch" ? "spin" : ""].filter(Boolean).join(" "));
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", "#ph-" + ph);
  svg.append(use);
  return svg;
}

// A page: header (title, subtitle, actions) and its sections, stacked.
export function page(title, subtitle, actions, ...sections) {
  return h("div", { class: "page" },
    h("div", { class: "page-header" },
      h("div", { class: "titles" }, h("h1", { class: "page-title", text: title }), subtitle ? h("p", { class: "page-subtitle", text: subtitle }) : null),
      actions && actions.length ? h("div", { class: "page-actions" }, ...actions) : null),
    ...sections);
}

// A card: {title, subtitle, actions, id, body: [...], footer, flush, tight, cls}
export function card(o) {
  const body = h("div", { class: "card-body" + (o.flush ? " flush" : "") + (o.tight ? " tight" : ""), id: o.bodyId || null }, ...(o.body || []));
  return h("section", { class: "card " + (o.cls || ""), id: o.id || null },
    o.title || o.actions ? h("div", { class: "card-header" },
      h("div", { class: "titles" },
        o.title ? h("div", { class: "card-title" }, o.icon ? icon(o.icon) : null, o.title) : null,
        o.subtitle ? h("div", { class: "card-subtitle", id: o.subtitleId || null, text: o.subtitle }) : null),
      ...(o.actions || [])) : null,
    body,
    o.footer ? h("div", { class: "card-footer" }, ...o.footer) : null);
}

// A button: label, {icon, kind: primary|quiet|danger, size: sm|xs, onclick, title, id, needsBrowser, disabled}
export function button(label, o = {}) {
  const cls = ["btn", o.kind, o.size, !label && o.icon ? "icon" : null, o.cls].filter(Boolean).join(" ");
  return h("button", { class: cls, id: o.id || null, title: o.title || null, type: "button", disabled: o.disabled || undefined,
    "data-needs-browser": o.needsBrowser || undefined, onclick: o.onclick || null, dataset: o.dataset || undefined },
    o.icon ? icon(o.icon, o.size ? "sm" : "") : null, label || null);
}
export const badge = (text, tone = "", title) => h("span", { class: "badge " + tone, text, title: title || null });
export const dot = (tone) => h("span", { class: "dot " + (tone || "") });

export function field(label, control, help, o = {}) {
  const tag = control && /^(INPUT|SELECT|TEXTAREA)$/.test(control.tagName) ? "label" : "div";
  return h(tag, { class: "field", id: o.id || null, style: o.span ? { gridColumn: "1 / -1" } : null }, label ? h("span", { class: "field-label", text: label }) : null, control,
    help ? h("span", { class: "field-help", text: help }) : null);
}
export function select(id, options, value, o = {}) {
  const s = h("select", { class: "select", id, onchange: o.onchange || null },
    ...options.map((x) => (Array.isArray(x) ? h("option", { value: x[0], text: x[1] }) : h("option", { value: x, text: x }))));
  if (value != null) s.value = value;
  return s;
}
export const input = (id, o = {}) => h("input", { class: "input" + (o.mono ? " mono" : ""), id, type: o.type || "text", placeholder: o.placeholder || null,
  value: o.value ?? null, oninput: o.oninput || null, onkeydown: o.onkeydown || null, autocomplete: "off", spellcheck: o.spellcheck ?? null });
export function segmented(id, options, value, onpick) {
  const el = h("div", { class: "segmented", id });
  const draw = (v) => el.querySelectorAll(".btn").forEach((b) => b.classList.toggle("on", b.dataset.v === v));
  for (const [v, label, ic] of options)
    el.append(h("button", { class: "btn sm", type: "button", dataset: { v }, onclick: () => { draw(v); onpick(v); } }, ic ? icon(ic, "sm") : null, label));
  draw(value);
  el.set = draw;
  return el;
}

export function notice(tone, ic, text, ...extra) {
  return h("div", { class: "notice " + (tone || "info") }, icon(ic || "info"), h("div", { class: "body" }, h("div", { text }), ...extra));
}
export const empty = (text, left = false) => h("div", { class: "empty" + (left ? " left" : ""), text });
export function kv(rows) {
  return h("div", { class: "kv" }, ...rows.filter((r) => r && r[1] != null && r[1] !== "").flatMap(([k, v]) =>
    [h("span", { class: "k", text: k }), v instanceof Node ? h("span", { class: "v" }, v) : h("span", { class: "v", text: String(v) })]));
}
export function stat(value, label, sub, tone = "") {
  return h("div", { class: "stat " + tone }, h("div", { class: "v", text: String(value) }), h("div", { class: "k", text: label }),
    sub ? (sub instanceof Node ? h("div", { class: "s" }, sub) : h("div", { class: "s", text: sub })) : null);
}
export function progress(pct, tone = "") {
  return h("div", { class: "progress " + tone }, h("span", { style: { width: Math.max(2, Math.min(100, Math.round(pct || 0))) + "%" } }));
}
export const tabs = (items, active, onpick) => h("div", { class: "tabs" },
  ...items.map(([k, label]) => h("button", { class: "tab" + (k === active ? " on" : ""), type: "button", dataset: { k }, onclick: () => onpick(k) }, label)));

// A screenshot of the browser at the moment something failed (every failed
// API answer carries one): a thumbnail that opens full size.
export function shotThumb(shot) {
  if (!shot || !shot.url) return null;
  return h("a", { class: "shot-thumb", href: shot.url, title: "Screenshot of Google Flow when this failed - click to enlarge",
    onclick: (e) => { e.preventDefault(); openShot(shot); } },
    h("img", { src: shot.url, alt: "screenshot", loading: "lazy" }), h("span", { text: (shot.tab || "gen") + " tab" }));
}
export function openShot(shot) {
  const close = () => ov.remove();
  const ov = h("div", { class: "overlay", onclick: (e) => { if (e.target === ov) close(); } },
    h("div", { class: "modal" },
      h("div", { class: "modal-head" }, icon("screenshot_monitor"), h("span", { class: "truncate", text: `Google Flow at the failure · ${shot.label || ""}` }),
        h("span", { class: "spacer" }), h("a", { class: "btn xs quiet", href: shot.url, target: "_blank", rel: "noopener" }, icon("open_in_new", "sm"), "Open"),
        button("", { icon: "close", size: "xs", kind: "quiet", onclick: close })),
      h("div", { class: "modal-body" }, h("img", { class: "full", src: shot.url, alt: "screenshot" }),
        h("div", { class: "faint small mono", text: `${shot.path || shot.url}${shot.takenAt ? " · " + new Date(shot.takenAt).toLocaleString() : ""}` }))));
  document.body.append(ov);
  const onKey = (e) => { if (e.key === "Escape") { close(); document.removeEventListener("keydown", onKey, true); } };
  document.addEventListener("keydown", onKey, true);
}

// An error as Google Flow / the API reported it: the message, Flow's code and
// reasons, its notes, and the screenshot of the page.
export function errorBox(err, shot) {
  if (!err) return null;
  const e = typeof err === "string" ? { message: err } : err;
  const meta = [e.name, e.code != null ? `code ${e.code}` : null, e.category, (e.reasons || []).join(", ") || null,
    e.httpStatus ? `HTTP ${e.httpStatus}` : null].filter(Boolean).join(" · ");
  return h("div", { class: "error-box" },
    h("div", { class: "body" },
      h("div", { class: "msg", text: e.message || e.error || "Failed without a message." }),
      meta ? h("div", { class: "meta", text: meta }) : null,
      e.flowTileText ? h("div", { class: "note", text: "Flow's tile: " + e.flowTileText }) : null,
      e.note ? h("div", { class: "note", text: e.note }) : null,
      e.disclaimer ? h("div", { class: "note", text: e.disclaimer }) : null),
    shotThumb(shot || e.screenshot));
}

export function statusTone(s) {
  if (["complete", "done", "ready", "ok", "saved"].includes(s)) return "ok";
  if (["failed", "lost", "timeout", "refused", "error"].includes(s)) return "bad";
  if (["partial", "warn", "signed-out"].includes(s)) return "warn";
  if (["queued", "pending", "idle"].includes(s)) return "";
  return "flow";
}
