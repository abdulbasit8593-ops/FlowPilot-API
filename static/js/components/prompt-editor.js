// The Generate page's prompt box, with Google Flow's "@" references.
//
// Typing "@" at the start of the prompt or right after a space / line break
// opens this project's images; keep typing the image's name (Flow's own name
// for it) to filter, Enter or a click takes the highlighted one, Escape closes
// the list (and drops the "@", as Flow does). An "@" right after any other
// character (an e-mail address) is just text.
//
// The picked image becomes a chip in the text. getValue() writes each chip as
//     @[Name.png](<media id>)
// which the API types through Flow's own "@" menu.
import { h } from "../util.js";
import { icon } from "../ui.js";

export function createPromptEditor({ placeholder = "", getImages, onChange, onMention, onSubmit }) {
  const editor = h("div", { class: "prompt-editor", contenteditable: "true", spellcheck: "true", "data-placeholder": placeholder,
    role: "textbox", "aria-multiline": "true", id: "g-prompt" });
  const menu = h("div", { class: "mention-menu hidden", role: "listbox" });
  const wrap = h("div", { class: "prompt-box" }, editor, menu);
  let at = null;            // {node, offset} of the "@" being completed
  let active = 0;
  let shown = [];

  const emitChange = () => onChange && onChange();

  // ---- caret helpers
  const sel = () => window.getSelection();
  function caret() {
    const s = sel();
    if (!s.rangeCount) return null;
    const r = s.getRangeAt(0);
    return editor.contains(r.startContainer) ? r : null;
  }
  function charBefore(r) {
    // the character right before the caret (null at the very start)
    const pre = document.createRange();
    pre.selectNodeContents(editor);
    pre.setEnd(r.startContainer, r.startOffset);
    const t = pre.toString();
    if (!t.length) {
      // a chip right before the caret counts as a word
      return prevChip(r) ? "x" : null;
    }
    return t[t.length - 1];
  }
  function prevChip(r) {
    const n = r.startContainer;
    if (n === editor && r.startOffset > 0) return isChip(editor.childNodes[r.startOffset - 1]);
    if (n.nodeType === 3 && r.startOffset === 0) return isChip(n.previousSibling);
    return false;
  }
  const isChip = (n) => !!(n && n.nodeType === 1 && n.classList.contains("mention"));

  // ---- typing
  editor.addEventListener("beforeinput", (e) => {
    if (e.inputType === "insertText" && e.data === "@") {
      const r = caret();
      if (!r) return;
      const before = charBefore(r);
      if (before === null || /\s| /.test(before)) {
        // remember where the "@" goes; it is inserted by the browser
        setTimeout(() => {
          const r2 = caret();
          if (!r2 || r2.startContainer.nodeType !== 3) return;
          at = { node: r2.startContainer, offset: r2.startOffset - 1 };
          active = 0;
          renderMenu();
        }, 0);
      }
    }
    if (e.inputType === "insertParagraph" || e.inputType === "insertLineBreak") {
      if (at) { e.preventDefault(); pick(shown[active]); }
      else if (onSubmit && (e.ctrlKey || e.metaKey)) { e.preventDefault(); onSubmit(); }
    }
  });
  editor.addEventListener("input", () => { if (at) renderMenu(); emitChange(); });
  editor.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); if (onSubmit) onSubmit(); return; }
    if (!at) return;
    if (e.key === "ArrowDown") { e.preventDefault(); active = Math.min(shown.length - 1, active + 1); paintActive(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); active = Math.max(0, active - 1); paintActive(); }
    else if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); pick(shown[active]); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancel(); }
  });
  editor.addEventListener("blur", () => setTimeout(() => { if (at && !wrap.contains(document.activeElement)) closeMenu(); }, 150));
  // pasted text stays plain text (no foreign markup in the editor)
  editor.addEventListener("paste", (e) => {
    e.preventDefault();
    const text = (e.clipboardData || window.clipboardData).getData("text/plain");
    document.execCommand("insertText", false, text);
  });

  // the text typed after the "@" (the search)
  function query() {
    if (!at || !at.node.isConnected) return null;
    const r = caret();
    if (!r || r.startContainer !== at.node || r.startOffset <= at.offset) return null;
    const t = at.node.nodeValue;
    if (t[at.offset] !== "@") return null;
    return t.slice(at.offset + 1, r.startOffset);
  }
  const norm = (s) => String(s || "").toLowerCase().replace(/\s+/g, " ").trim();
  function renderMenu() {
    const q = query();
    if (q === null || q.length > 120) { closeMenu(); return; }
    const want = norm(q);
    const all = (getImages && getImages()) || [];
    shown = all.filter((m) => !want || norm(m.title).includes(want) || norm(m.title).replace(/\.[a-z0-9]{2,5}$/, "").startsWith(want)).slice(0, 40);
    // exact / prefix matches first, as Flow's search does
    shown.sort((a, b) => rank(a) - rank(b));
    function rank(m) { const t = norm(m.title); return t === want ? 0 : t.startsWith(want) ? 1 : 2; }
    if (active >= shown.length) active = 0;
    menu.innerHTML = "";
    menu.append(h("div", { class: "head" }, icon("alternate_email", "sm"),
      h("span", { text: want ? `Images matching "${q}"` : "Images in this project — type a name to filter" }),
      h("span", { class: "spacer" }), h("span", { class: "faint tiny", text: "Enter to pick · Esc to close" })));
    const items = h("div", { class: "items" });
    if (!shown.length) items.append(h("div", { class: "none", text: all.length ? "No image in this project has that name." : "This project has no images yet — upload one first." }));
    shown.forEach((m, i) => items.append(h("div", { class: "mention-item" + (i === active ? " active" : ""), role: "option", dataset: { i },
      onmousedown: (ev) => { ev.preventDefault(); pick(m); } },
      h("img", { src: m.thumbUrl, alt: "", loading: "lazy" }),
      h("div", { class: "t" }, h("b", { text: m.title || m.mediaId }), h("span", { class: "faint tiny", text: (m.source === "upload" ? "upload" : "generated") + " · " + m.mediaId.slice(0, 8) })))));
    menu.append(items);
    menu.classList.remove("hidden");
    place();
  }
  function paintActive() {
    menu.querySelectorAll(".mention-item").forEach((el, i) => el.classList.toggle("active", i === active));
    const el = menu.querySelector(".mention-item.active");
    if (el) el.scrollIntoView({ block: "nearest" });
  }
  function place() {
    const r = caret();
    if (!r) return;
    const rect = r.getBoundingClientRect(), box = wrap.getBoundingClientRect();
    const left = Math.max(8, Math.min((rect.left || box.left) - box.left, box.width - 348));
    menu.style.left = left + "px";
    menu.style.top = ((rect.bottom || box.top + 30) - box.top + 6) + "px";
  }
  function closeMenu() { at = null; shown = []; menu.classList.add("hidden"); }
  function cancel() {
    // drop the "@" itself (Flow does the same); what was typed after it stays
    if (at && at.node.isConnected && at.node.nodeValue[at.offset] === "@") {
      const r = caret();
      const keep = r && r.startContainer === at.node ? r.startOffset - 1 : null;
      at.node.deleteData(at.offset, 1);
      if (keep != null) setCaret(at.node, keep);
    }
    closeMenu();
    emitChange();
  }
  function pick(m) {
    if (!m || !at) { cancel(); return; }
    const r = caret();
    const end = r && r.startContainer === at.node ? r.startOffset : at.offset + 1;
    const node = at.node;
    const tail = node.splitText(at.offset);          // tail starts with "@query..."
    tail.deleteData(0, end - at.offset);              // drop "@query"
    const chip = makeChip(m);
    node.parentNode.insertBefore(chip, tail);
    const space = document.createTextNode(" ");
    node.parentNode.insertBefore(space, tail);
    setCaret(space, 1);
    closeMenu();
    if (onMention) onMention(m);
    emitChange();
  }
  function setCaret(node, offset) {
    const r = document.createRange();
    r.setStart(node, Math.min(offset, node.nodeValue ? node.nodeValue.length : 0));
    r.collapse(true);
    const s = sel(); s.removeAllRanges(); s.addRange(r);
    editor.focus();
  }
  function makeChip(m) {
    return h("span", { class: "mention", contenteditable: "false", dataset: { id: m.mediaId, name: m.title || m.mediaId },
      title: `${m.title || m.mediaId} · ${m.mediaId}` }, m.thumbUrl ? h("img", { src: m.thumbUrl, alt: "" }) : null, m.title || m.mediaId);
  }

  // ---- value
  function serialize(node) {
    let out = "";
    node.childNodes.forEach((n) => {
      if (n.nodeType === 3) out += n.nodeValue.replace(/ /g, " ");
      else if (isChip(n)) out += `@[${n.dataset.name}](${n.dataset.id})`;
      else if (n.nodeName === "BR") out += "\n";
      else if (n.nodeType === 1) { const inner = serialize(n); out += (/^(DIV|P)$/.test(n.nodeName) && out && !out.endsWith("\n") ? "\n" : "") + inner; }
    });
    return out;
  }
  const MENTION_RE = /@\[([^\]\n]{1,200})\](?:\(([0-9a-fA-F-]{36})\))?/g;
  function setValue(text, images) {
    editor.innerHTML = "";
    const byId = new Map((images || []).map((m) => [m.mediaId, m]));
    let pos = 0;
    for (const m of String(text || "").matchAll(MENTION_RE)) {
      if (m.index > pos) editor.append(document.createTextNode(text.slice(pos, m.index)));
      const img = byId.get(m[2]) || { mediaId: m[2] || m[1], title: m[1] };
      editor.append(makeChip({ ...img, title: m[1] }));
      pos = m.index + m[0].length;
    }
    if (pos < String(text || "").length) editor.append(document.createTextNode(text.slice(pos)));
    emitChange();
  }
  return {
    el: wrap,
    editor,
    getValue: () => serialize(editor).replace(/\s+$/, ""),
    setValue,
    // chips in text order: [{mediaId, name, el}]
    mentions: () => [...editor.querySelectorAll(".mention")].map((el) => ({ mediaId: el.dataset.id, name: el.dataset.name, el })),
    // Flow greys out a chip whose image is no longer a reference
    setValidity: (validIds) => editor.querySelectorAll(".mention").forEach((el) => el.classList.toggle("invalid", !validIds.has(el.dataset.id))),
    focus: () => editor.focus(),
    isEmpty: () => !serialize(editor).trim(),
  };
}
