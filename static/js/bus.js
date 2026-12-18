// Tiny event bus: modules talk through named events instead of imports.
const target = new EventTarget();
export function on(type, fn) {
  const w = (e) => fn(e.detail);
  target.addEventListener(type, w);
  return () => target.removeEventListener(type, w);
}
export function emit(type, detail) { target.dispatchEvent(new CustomEvent(type, { detail })); }
