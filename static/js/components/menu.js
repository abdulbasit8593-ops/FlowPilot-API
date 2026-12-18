import { h } from "../util.js";
import { icon } from "../ui.js";

// One right-click menu for the whole dashboard. items: [{label, icon?, danger?, disabled?, hint?, onclick}] or "-" separators.
let el = null;
function ensure() {
  if (el) return el;
  el = h("div", { class: "ctx hidden", role: "menu" });
  document.body.append(el);
  const close = () => el.classList.add("hidden");
  document.addEventListener("click", (e) => { if (!el.contains(e.target)) close(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  window.addEventListener("blur", close);
  document.addEventListener("scroll", close, true);
  return el;
}
export function openMenu(ev, items, title) {
  ev.preventDefault(); ev.stopPropagation();
  const m = ensure();
  m.innerHTML = "";
  if (title) m.append(h("div", { class: "ctx-title", text: title }));
  for (const it of items) {
    if (it === "-") { m.append(h("div", { class: "ctx-sep" })); continue; }
    if (!it) continue;
    m.append(h("button", { class: "ctx-item" + (it.danger ? " danger" : ""), disabled: it.disabled || undefined, title: it.hint || null,
      onclick: (e) => { e.stopPropagation(); m.classList.add("hidden"); it.onclick && it.onclick(e); } },
      it.icon ? icon(it.icon, "sm") : h("span", { class: "ic sm" }), h("span", { class: "ctx-label", text: it.label }),
      it.badge ? h("span", { class: "ctx-badge", text: it.badge }) : null));
  }
  m.classList.remove("hidden");
  const w = m.offsetWidth, hh = m.offsetHeight;
  const x = Math.min(ev.clientX, window.innerWidth - w - 8), y = Math.min(ev.clientY, window.innerHeight - hh - 8);
  m.style.left = Math.max(4, x) + "px"; m.style.top = Math.max(4, y) + "px";
}
export function closeMenu() { if (el) el.classList.add("hidden"); }
