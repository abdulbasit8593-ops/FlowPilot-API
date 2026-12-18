import { $ } from "./util.js";

const views = new Map();
const ALIASES = { flow: "activity" };
let active = null;

export function register(name, view) { views.set(name, view); }
export function parse(hash) {
  const parts = (hash || "#/overview").replace(/^#\/?/, "").split("/").filter(Boolean);
  return { name: parts[0] || "overview", params: parts.slice(1).map(decodeURIComponent) };
}
export function current() { return parse(location.hash); }
export function navigate(path) { location.hash = path.startsWith("#") ? path : "#/" + path; }

async function render() {
  const { name, params } = current();
  const resolved = views.has(name) ? name : "overview";
  const view = views.get(resolved);
  const root = $("main");
  if (active && active.unmount) { try { active.unmount(); } catch (e) { console.error(e); } }
  root.innerHTML = "";
  root.scrollTop = 0;
  root.dataset.view = resolved;
  const route = ALIASES[resolved] || resolved;
  document.querySelectorAll(".rail-link").forEach((a) => a.classList.toggle("active", a.dataset.route === route));
  active = view;
  await view.mount(root, params);
}
export function start() {
  window.addEventListener("hashchange", render);
  if (!location.hash) location.hash = "#/overview"; else render();
}
