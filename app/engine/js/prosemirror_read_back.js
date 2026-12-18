(selector) => {
  const el = document.querySelector(selector);
  if (!el) return "";
  const clone = el.cloneNode(true);
  clone.querySelectorAll(".prosemirror-placeholder, .ProseMirror-separator, .ProseMirror-trailingBreak").forEach((n) => n.remove());
  return (clone.innerText || "").replace(/\u00a0/g, " ").trim();
}
