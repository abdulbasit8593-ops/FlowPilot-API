import { h } from "../util.js";
import { copyButton } from "./chip.js";

export function jsonBlock(obj, opts = {}) {
  const text = obj === undefined ? "undefined" : JSON.stringify(obj, null, 2);
  return h("div", { class: "json-wrap" },
    h("div", { class: "json-bar" }, h("span", { text: opts.title || "" }), h("span", { class: "spacer" }), copyButton(text, "Copy JSON")),
    h("pre", { class: "json", text }));
}
export function showJsonModal(title, obj) {
  const close = () => ov.remove();
  const ov = h("div", { class: "overlay", onclick: (e) => { if (e.target === ov) close(); } },
    h("div", { class: "modal" },
      h("div", { class: "modal-head" }, h("span", { class: "truncate", text: title }), h("span", { class: "spacer" }),
        h("button", { class: "btn xs quiet", type: "button", onclick: close }, "Close")),
      h("div", { class: "modal-body" }, jsonBlock(obj, { title }))));
  document.body.append(ov);
}
