import { h } from "../util.js";

export function badge(text, tone = "") { return h("span", { class: "badge " + tone, text }); }
export const pill = badge;

// What a tile IS, in one word. Order matters: a failed tile is FAILED even if a file exists.
export function tileBadge(t, isNew = false) {
  if (t.state === "failed") return ["Failed", "bad"];
  if (t.missing) return ["Missing", "bad"];
  if (t.mediaFile) return ["Local", "ok"];
  if (isNew) return ["New", "warn"];
  return ["On Flow", "flow"];
}
// The badge in words, for the inspector and the viewer.
export function sourceWords(t, dir, isNew = false) {
  if (t.state === "failed") return "Failed on Flow" + (t.errorMessage ? ": " + t.errorMessage : "") + " — nothing to download.";
  if (t.missing) return `Recorded on disk as ${t.mediaFile || t.thumbFile} but the file is gone` +
    (t.missingSince ? ` since ${new Date(t.missingSince).toLocaleString()}` : "") + " — restored by the next scan, refresh or Restore.";
  if (t.mediaFile) return `On disk: ${dir ? dir + "\\media\\" : "media\\"}${t.mediaFile}`;
  return (isNew ? "New since you opened this project. " : "") + "Known from Flow's data, not downloaded — Download all, or open it in the viewer to fetch it.";
}
