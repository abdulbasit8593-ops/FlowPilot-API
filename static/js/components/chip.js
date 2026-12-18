import { h } from "../util.js";
import { icon } from "../ui.js";
import { apiCall } from "../api.js";
import * as log from "../log.js";

export async function openPath(path) {
  const r = await apiCall("/api/open-path", "POST", { path });
  if (r.success) log.local("info", `Opened ${r.kind === "file" ? "file" : "folder"} in Explorer: ${r.opened}`);
}
export function copyText(text, note = "Copied.") {
  return navigator.clipboard.writeText(String(text)).then(() => log.local("info", note));
}
const ic = (name) => icon(name);
export function copyButton(text, title = "Copy") {
  return h("button", { class: "chip-btn", type: "button", title, onclick: (ev) => { ev.stopPropagation(); copyText(text); } }, ic("content_copy"));
}
// A path with copy and (inside dataDir only) open / reveal buttons.
export function pathChip(path, isFile, canOpen = true) {
  const wrap = h("span", { class: "chip" }, h("code", { text: path, title: canOpen ? path : path + " — outside the data folder, so it can't be opened from here" }));
  if (canOpen) wrap.append(h("button", { class: "chip-btn", type: "button", title: isFile ? "Reveal in Explorer" : "Open folder",
    onclick: (ev) => { ev.stopPropagation(); openPath(path); } }, ic("folder_open")));
  wrap.append(copyButton(path, "Copy path"));
  return wrap;
}
// Windows paths inside an already-escaped line become clickable (& excluded so an entity is never swallowed).
const PATH_RE = /([A-Za-z]:\\(?:[^\\\s"'<>|*?&]+\\)*[^\\\s"'<>|*?&]*)/g;
export function linkifyPaths(escaped) {
  return escaped.replace(PATH_RE, (m) => `<span class="path-link" data-path="${m}" title="Open in Explorer">${m}</span>`);
}
export function idChip(id, label) {
  const short = id && id.length > 14 ? id.slice(0, 8) + "…" : (id || "—");
  return h("span", { class: "chip", title: id || "" },
    label ? h("span", { class: "chip-k", text: label }) : null,
    h("code", { text: short }),
    id ? copyButton(id, "Copy " + (label || "id")) : null);
}
