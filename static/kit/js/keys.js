// The keyboard layer: one handler reads KEYMAP (keymap.js). Also the "?" overlay, the Ctrl+K palette and the G popup,
// all built from the same table (docs/KEYBOARD.md).
import {S, UI, item, viewKeys, saveSettings, part, FILTERS} from './store.js';
import {$, esc} from './util.js';
import {KEYMAP, SYNONYMS, combo, lookup, keyLabel, prettyKey} from './keymap.js';
import {run, cancelSend, clearSel, setCursor, cursorTake} from './actions.js';
import * as INS from './inspector.js';
import * as SCN from './scenes.js';
import * as DOC from './document.js';
import * as TL from './timeline.js';
import * as VD from './video.js';
import * as AUD from './audio.js';

// in the Scenes and Document sections the rows have their own keys (scenes.js, document.js); of the kit's keys only these
// still work there
const SCENES_KEEP = new Set(['help', 'palette', 'esc', 'nav.sectionNext', 'nav.sectionPrev', 'nav.tabNext', 'nav.tabPrev', 'go.section', 'kit.instructions', 'view.full']);

let gUntil = 0, gTimer = 0;
let typedAt = 0;
const PREVENT = new Set(['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', ' ', 'PageUp', 'PageDown', 'Home', 'End', '/', 'Ctrl+a', 'Ctrl+k',
  'Ctrl+ArrowLeft', 'Ctrl+ArrowRight', 'Ctrl+Home', 'Ctrl+End', 'Shift+ArrowUp', 'Shift+ArrowDown', 'Shift+ArrowLeft', 'Shift+ArrowRight', 'Enter', 'Ctrl+z', 'Ctrl+y', 'Ctrl+Shift+z']);

const isTyping = t => !!(t && t.matches && t.matches('input, textarea, select, [contenteditable=""], [contenteditable="true"]'));

export function initKeys() {
  document.addEventListener('input', e => { if (isTyping(e.target)) typedAt = Date.now(); }, true);
  document.addEventListener('keydown', onKey);
  initHelp(); initPalette();
}

function onKey(e) {
  if (e.isComposing || e.keyCode === 229) return;
  if (isTyping(e.target)) {
    if (e.key === 'Escape' && (e.target.id === 'q' || e.target.id === 'instr-ta' || e.target.id === 'dinstr-ta' || e.target.id === 'dreq-note')) { e.target.blur(); }
    return;                                   // typing never fires a shortcut (the note box handles its own Enter / Esc)
  }
  if (e.altKey) return;                        // AltGr on Windows reports Ctrl+Alt
  if (!S.settings.shortcuts && e.key !== '?' && e.key !== 'Escape') return;
  if (palette.open_ && e.key !== 'Escape') return;
  if (!$('#pnote').hidden) return;                // the prompt note dialog handles its own keys
  if (!$('#help').hidden && e.key === 'Tab') return;  // the settings sheet: Tab moves between its fields
  const c = combo(e);
  if (!c) return;
  // the G sequence: G, then one key within 1.5 s
  if (Date.now() < gUntil && !e.ctrlKey && !e.metaKey) {
    endG();
    const r = lookup(`g ${c.replace('Shift+', '')}`);
    e.preventDefault();
    if (r) run(r.id, r.id === 'go.section' ? Number(c.slice(-1)) : undefined, e);
    return;
  }
  if ((SCN.isOn() || SCN.lightboxOpen()) && SCN.onKey(e, c)) { e.preventDefault(); return; }
  if (DOC.isOn() && DOC.onKey(e, c)) { e.preventDefault(); return; }
  if (TL.isOn() && TL.onKey(e, c)) { e.preventDefault(); return; }
  if (VD.isOn() && VD.onKey(e, c)) { e.preventDefault(); return; }
  if (c === 'g' && S.slug) { startG(); e.preventDefault(); return; }
  const r = lookup(c);
  if (r && (SCN.isOn() || DOC.isOn() || TL.isOn() || VD.isOn()) && !SCENES_KEEP.has(r.id)) { e.preventDefault(); return; }
  if (!r) return;                             // Ctrl/Meta with a key not in KEYMAP stays the browser's
  if (!S.slug && !['help', 'palette', 'esc'].includes(r.id)) return;
  if (Date.now() - typedAt < 1000 && /^[a-z0-9]$/i.test(e.key)) return;   // a text box just lost focus: drop letters for 1 s
  if (e.repeat && !r.repeat) { e.preventDefault(); return; }               // holding A never approves 30 items
  if (r.when === 'vid') { const ct = cursorTake(); if (!ct || !ct.p || ct.p.media !== 'video') return; }
  if (PREVENT.has(c) || r.id !== 'esc') e.preventDefault();
  // compare keeps its own meaning for Left / Right (the takes of this part only) and closes on C / Esc
  if (S.view.compare && (r.id === 'nav.takeNext' || r.id === 'nav.takePrev')) {
    const ct = cursorTake(); if (!ct) return;
    const j = ct.ti + (r.id === 'nav.takeNext' ? 1 : -1);
    const t = ct.p.takes[j]; if (t) setCursor(S.cursor.key, S.cursor.pi, t.mid || t.file); else UI.bump();
    return;
  }
  if (S.view.compare && r.id === 'rev.approve') { run('rev.approve', undefined, e); INS.toggleCompare(false); return; }
  const arg = r.id === 'nav.takeN' || r.id === 'go.section' ? Number(c.slice(-1)) : r.id === 'rev.approveN' ? Number(c.slice(-1)) : undefined;
  run(r.id, arg, e);
}

function startG() {
  gUntil = Date.now() + 1500;
  const pop = $('#gpop');
  pop.innerHTML = `<div class="gt">Go to…</div>` + KEYMAP.filter(r => r.group === 'Go' && r.id !== 'go.section').map(r => `<div><kbd>${esc(r.keys[0].split(' ')[1].toUpperCase())}</kbd>${esc(r.label)}</div>`).join('')
    + `<div><kbd>1-${Math.min(9, S.sections.length)}</kbd>Section</div>`;
  pop.hidden = false;
  clearTimeout(gTimer); gTimer = setTimeout(endG, 1500);
}
function endG() { gUntil = 0; clearTimeout(gTimer); $('#gpop').hidden = true; }

// Esc: one step back per press: note box, palette / help / G popup, compare, large view, selection
export function escape() {
  if (cancelSend()) return;
  if (INS.noteOpen()) { INS.closeNote(true); return; }
  if (palette.open_) { closePalette(); return; }
  if (!$('#help').hidden) { $('#help').hidden = true; return; }
  if (!$('#gpop').hidden) { endG(); return; }
  if (S.view.compare) { INS.toggleCompare(false); return; }
  if (S.view.overlay) { INS.toggleOverlay(false); return; }
  if (S.sel.size) { clearSel(); return; }
}

// ---------------------------------------------------------------- "?" overlay: every key from KEYMAP + the settings
function initHelp() {
  const h = $('#help');
  h.addEventListener('click', e => { if (e.target === h || e.target.closest('[data-close]')) h.hidden = true; });
  h.addEventListener('change', e => {
    const k = e.target.dataset.set; if (!k) return;
    S.settings[k] = e.target.type === 'checkbox' ? e.target.checked : e.target.value;
    saveSettings(); INS.applySettings();
  });
  UI.help = {toggle() { if (h.hidden) { renderHelp(); h.hidden = false; } else h.hidden = true; }};
}
function renderHelp() {
  const groups = [...new Set(KEYMAP.map(r => r.group))];
  const st = S.settings;
  $('#help').innerHTML = `<div class="sheet" role="dialog" aria-label="Keyboard shortcuts"><div class="sh-top"><h2><svg class="ic"><use href="#ph-keyboard"/></svg>Keyboard and settings</h2><button class="btn" data-close>Close <kbd>Esc</kbd></button></div>
    <div class="sh-set">
      <label>Auto-advance <select data-set="advance">${[['review', 'Next to review'], ['item', 'Next item'], ['off', 'Off']].map(([v, l]) => `<option value="${v}" ${st.advance === v ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
      <label><input type="checkbox" data-set="autoplay" ${st.autoplay ? 'checked' : ''}> Autoplay the cursor video</label>
      <label><input type="checkbox" data-set="loop" ${st.loop ? 'checked' : ''}> Loop</label>
      <label><input type="checkbox" data-set="muted" ${st.muted ? 'checked' : ''}> Start muted</label>
      <label><input type="checkbox" data-set="shortcuts" ${st.shortcuts ? 'checked' : ''}> Shortcuts on</label>
    </div>
    <div class="sh-cols">${groups.map(g => `<section><h3>${esc(g)}</h3><table>${KEYMAP.filter(r => r.group === g).map(r => `<tr><td>${r.keys.length ? '' : '<span class="muted">Ctrl+K</span>'}${r.keys.slice(0, r.id === 'go.section' || r.id === 'nav.takeN' || r.id === 'rev.approveN' ? 1 : 3).map(k => `<kbd>${esc(prettyKey(k))}</kbd>`).join(' ')}${r.keys.length > 3 || ['go.section', 'nav.takeN', 'rev.approveN'].includes(r.id) ? '…' : ''}</td><td>${esc(r.label)}</td></tr>`).join('')}</table></section>`).join('')}</div>
    <p class="muted small">With takes selected (X, Shift+arrows, Shift+X, Ctrl+A, Ctrl/Shift+click), A, R, Shift+R, U, S and Shift+V act on all of them.</p></div>`;
  AUD.leadsSettingsHtml().then(h => { const sh = $('#help .sheet'); if (sh && !sh.querySelector('.sh-leads')) sh.insertAdjacentHTML('beforeend', h); });
}

// ---------------------------------------------------------------- Ctrl+K palette ("/" = go to an item)
const palette = {open_: false, mode: 'all', rows: [], i: 0};
function initPalette() {
  const p = $('#palette'), inp = $('#pal-in');
  inp.addEventListener('input', () => { palette.i = 0; renderPalette(); });
  inp.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown') { palette.i = Math.min(palette.rows.length - 1, palette.i + 1); renderPalette(true); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { palette.i = Math.max(0, palette.i - 1); renderPalette(true); e.preventDefault(); }
    else if (e.key === 'Enter') { e.preventDefault(); pick(palette.rows[palette.i]); }
    else if (e.key === 'Escape') { e.preventDefault(); closePalette(); }
  });
  p.addEventListener('click', e => { const r = e.target.closest('[data-i]'); if (r) pick(palette.rows[Number(r.dataset.i)]); else if (e.target === p) closePalette(); });
  UI.palette = {open(mode) { palette.mode = mode; palette.open_ = true; palette.i = 0; p.hidden = false; inp.value = ''; inp.placeholder = mode === 'jump' ? 'Go to an item: its id or words from its line' : 'Type a command, a setting or an item'; renderPalette(); inp.focus(); }};
}
function closePalette() { palette.open_ = false; $('#palette').hidden = true; $('#pal-in').blur(); }
function score(hay, q) {
  if (!q) return 1;
  hay = hay.toLowerCase();
  let s = 0;
  for (const w of q.toLowerCase().split(/\s+/).filter(Boolean)) { const i = hay.indexOf(w); if (i < 0) return 0; s += i === 0 ? 3 : 1; }
  return s;
}
function renderPalette(keepScroll) {
  const q = $('#pal-in').value.trim();
  let rows = [];
  if (palette.mode !== 'jump') {
    for (const r of KEYMAP) {
      if (r.box || r.id === 'palette' || r.id === 'esc') continue;
      const sc = score(`${r.label} ${r.id} ${SYNONYMS[r.id] || ''}`, q);
      if (sc) rows.push({kind: 'cmd', id: r.id, label: r.label, keys: keyLabel(r.id), sc});
    }
    for (const [k, l] of [['autoplay', 'Autoplay the cursor video'], ['loop', 'Loop videos'], ['muted', 'Start muted'], ['shortcuts', 'Keyboard shortcuts']]) {
      const sc = score(`setting ${l}`, q); if (sc) rows.push({kind: 'set', id: k, label: `${l}: ${S.settings[k] ? 'on' : 'off'} (switch)`, keys: '', sc});
    }
    for (const v of ['review', 'item', 'off']) { const sc = score(`setting auto-advance ${v}`, q); if (sc && q) rows.push({kind: 'adv', id: v, label: `Auto-advance: ${v === 'review' ? 'next to review' : v === 'item' ? 'next item' : 'off'}`, keys: '', sc}); }
    for (const s of S.sections) { const sc = score(`section ${s.label}`, q); if (sc && q) rows.push({kind: 'sec', id: s.id, label: `Section: ${s.label}`, keys: '', sc}); }
  }
  if (q && S.slug) {
    for (const k of viewKeys().length ? (S.sections.find(s => s.id === S.section) || {items: []}).items : []) {
      const it = item(k); if (!it) continue;
      const sc = score(`${it.id} ${it.words || ''} ${it.idea || ''}`, q);
      if (sc) rows.push({kind: 'item', id: k, label: `${it.title}: ${(it.words || it.idea || '').slice(0, 90)}`, keys: it.statusLabel || '', sc: sc + (it.id.toLowerCase() === q.toLowerCase() ? 10 : 0)});
    }
  }
  rows.sort((a, b) => b.sc - a.sc);
  palette.rows = rows.slice(0, 60);
  $('#pal-list').innerHTML = palette.rows.map((r, i) => `<div class="pr${i === palette.i ? ' on' : ''}" data-i="${i}"><span>${esc(r.label)}</span><kbd>${esc(r.keys)}</kbd></div>`).join('')
    || '<div class="pr muted">Nothing matches.</div>';
  const on = $('#pal-list .pr.on'); if (on && keepScroll) on.scrollIntoView({block: 'nearest'});
}
function pick(r) {
  if (!r) return;
  closePalette();
  if (r.kind === 'cmd') run(r.id, r.id === 'nav.takeN' || r.id === 'go.section' ? 1 : undefined);
  else if (r.kind === 'set') { S.settings[r.id] = !S.settings[r.id]; saveSettings(); INS.applySettings(); UI.toast(`${r.label.split(':')[0]}: ${S.settings[r.id] ? 'on' : 'off'}`); }
  else if (r.kind === 'adv') { S.settings.advance = r.id; saveSettings(); UI.toast(`Auto-advance: ${r.label.split(': ')[1]}`); }
  else if (r.kind === 'sec') UI.setSection(r.id);
  else if (r.kind === 'item') {
    if (!viewKeys().includes(r.id)) { UI.setFilter('all'); }
    const it = item(r.id); const pi = Math.max(0, it.parts.findIndex(p => p.state === 'review'));
    const p = it.parts[pi]; const t = p && ((p.takes || []).find(t => t.approved) || (p.takes || [])[0]);
    setCursor(r.id, pi, t ? (t.mid || t.file) : null);
  }
}
