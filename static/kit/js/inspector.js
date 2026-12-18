// The viewer (design revision 2): the picture or video of the cursor take, as large as the window allows, and one thin
// caption line. Nothing else lives here: the actions, words and prompts are on the cards. One <video> or <img> shows; the
// previous and next items' takes preload in two hidden <video>s. Also the redo note box (placed under its card), the large
// view (Enter) and compare (C).
import {S, UI, item, part, takeId, viewKeys} from './store.js';
import {$, esc, icon, promptHtml, store as LS, clock} from './util.js';
import {thumbUrl, mediaUrl, chip, PART_ICON} from './card.js';
import {saveNote, cursorTake} from './actions.js';
import * as UP4 from './up4k.js';

const root = document.documentElement;
let el = {};
let pool = [];
let current = null;            // the shown <video>
let loadTimer = 0;
let noteTargets = null;
const drafts = new Map();
const SPEEDS = [0.25, 0.5, 1, 2];

export function initInspector() {
  el = {insp: $('#insp'), stage: $('#stage'), poster: $('#poster'), still: $('#still'), empty: $('#stage-empty'), caption: $('#caption'),
        note: $('#notebox'), ta: $('#note-ta'), noteHead: $('#note-head'), cmp: $('#cmp'), speed: $('#speed')};
  pool = [0, 1, 2].map(() => {
    const v = document.createElement('video');
    v.className = 'vid'; v.playsInline = true; v.preload = 'auto'; v.hidden = true; v.controls = true;
    v.addEventListener('loadeddata', () => { if (v === current) el.poster.hidden = true; });
    v.addEventListener('ratechange', () => { if (v === current) showSpeed(v.playbackRate); });
    el.stage.appendChild(v);
    return v;
  });
  applySettings();
  el.still.addEventListener('load', () => { if (!el.still.hidden) el.poster.hidden = true; });
  el.ta.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); e.stopPropagation(); submitNote(); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeNote(true); }
  });
  el.ta.addEventListener('input', () => { if (noteTargets) drafts.set(noteKey(noteTargets), el.ta.value); });
  $('#note-save').addEventListener('click', submitNote);
  $('#note-close').addEventListener('click', () => closeNote(true));
  el.cmp.addEventListener('click', e => {
    const pane = e.target.closest('[data-cmp]');
    if (pane) { const p = part(S.cursor.key, S.cursor.pi); const t = p && p.takes[Number(pane.dataset.cmp)]; if (t) UI.setCursor(S.cursor.key, S.cursor.pi, takeId(t)); }
    if (e.target.closest('[data-cmp-close]')) toggleCompare(false);
  });
}

export function applySettings() {
  for (const v of pool) { v.loop = S.settings.loop; v.muted = S.settings.muted; }
  if (S.view && S.view.compare) setSound();          // compare loops by hand (all panes restart together)
}

// ---------------------------------------------------------------- media
function videoFor(src, avoid) {
  let v = pool.find(v => v.dataset.src === src);
  if (v) return v;
  v = pool.find(v => v !== current && !avoid.has(v.dataset.src || '')) || pool.find(v => v !== current) || pool[0];
  v.dataset.src = src; v.src = src;
  return v;
}

function neighbours() {
  const keys = viewKeys();
  const i = keys.indexOf(S.cursor.key);
  const kind = (part(S.cursor.key, S.cursor.pi) || {}).kind;
  const out = [];
  for (const j of [i + 1, i - 1]) {
    const it = item(keys[j]); if (!it) continue;
    const p = it.parts.find(p => p.kind === kind) || it.parts[0]; if (!p) continue;
    const t = (p.takes || []).find(t => t.approved) || (p.takes || []).find(t => takeId(t) === p.shown) || (p.takes || [])[0];
    if (t) out.push({t, p});
  }
  return out;
}

function preload() {
  const n = neighbours();
  const wanted = new Set(n.filter(x => x.p.media === 'video').map(x => mediaUrl(x.t)));
  for (const x of n) {
    if (x.p.media === 'video') {
      const src = mediaUrl(x.t);
      if (!pool.some(v => v.dataset.src === src)) {
        const v = pool.find(v => v !== current && !wanted.has(v.dataset.src || ''));
        if (v) { v.pause(); v.dataset.src = src; v.src = src; v.preload = 'auto'; }
      }
    } else { const im = new Image(); im.decoding = 'async'; im.src = mediaUrl(x.t); }
  }
}

function showMedia(c, opts) {
  clearTimeout(loadTimer);
  if (!c || !c.t) {
    for (const v of pool) { v.pause(); v.hidden = true; }
    current = null; el.still.hidden = true; el.poster.hidden = true; el.empty.hidden = false;
    UP4.decorate(null);
    return;
  }
  el.empty.hidden = true;
  const src = mediaUrl(c.t), th = thumbUrl(c.t);
  if (c.p.media === 'image') {
    for (const v of pool) { v.pause(); v.hidden = true; }
    current = null;
    if (el.still.dataset.src !== src) {
      el.poster.src = th; el.poster.hidden = false;
      el.still.dataset.src = src; el.still.src = src;
    }
    el.still.hidden = false;
    if (el.still.complete && el.still.naturalWidth) el.poster.hidden = true;
    UP4.decorate(c, src);
    preload();
    return;
  }
  UP4.decorate(null);
  el.still.hidden = true;
  if (current && current.dataset.src === src) { if (!opts.keepMedia && opts.play && S.settings.autoplay && !S.view.compare) current.play().catch(() => {}); return; }
  el.poster.src = th; el.poster.hidden = false;
  if (current) current.pause();
  const go = () => {
    const v = videoFor(src, new Set(neighbours().map(x => mediaUrl(x.t))));
    for (const o of pool) if (o !== v) { o.pause(); o.hidden = true; }
    current = v; v.hidden = false; v.loop = S.settings.loop; v.muted = S.settings.muted; v.playbackRate = 1; showSpeed(1);
    if (v.readyState >= 2) el.poster.hidden = true;
    try { v.currentTime = 0; } catch (e) { /* not loaded yet */ }
    if (opts.play && S.settings.autoplay && !S.view.compare) v.play().catch(() => {});
    preload();
  };
  // while an arrow is held, only the poster changes; the video loads 120 ms after the last press
  if (opts.held) loadTimer = setTimeout(go, 120); else go();
}

function showSpeed(r) { el.speed.textContent = r === 1 ? '' : `${r}x`; el.speed.hidden = r === 1; }

// ---------------------------------------------------------------- the caption: one thin line under the picture
function renderCaption() {
  const it = item(S.cursor.key);
  if (!it) { el.caption.innerHTML = '<span class="muted">Arrow keys move through the takes. Enter shows one large. ? lists every key.</span>'; return; }
  const c = cursorTake(); const p = c ? c.p : null; const t = c ? c.t : null;
  el.caption.innerHTML = `${p ? icon(PART_ICON[p.kind] || 'image') : ''}<span class="cid">${esc(it.title)}</span>
    <span class="cpart">${p ? esc(p.label) : ''}${t ? `, take ${t.n} of ${p.takes.length}` : p ? `, ${esc((p.statusText || 'not made').toLowerCase())}` : ''}</span>${chip(it)}
    ${p && t && t.mid && p.media === 'image' ? `<span class="grow"></span>${UP4.buttonHtml(t.mid)}` : ''}`;
}

export function show(opts = {}) {
  if (!el.caption) return;
  const c = S.cursor.key && S.cursor.key !== '__end' ? cursorTake() : null;
  if (S.view.compare) { renderCompare(); }
  else showMedia(c, opts);
  renderCaption();
}

// ---------------------------------------------------------------- note box (R)
const noteKey = ts => ts.map(t => `${t.key}|${t.pi}`).join(',');
export function openNote(ts) {
  noteTargets = ts;
  const one = ts.length === 1 ? part(ts[0].key, ts[0].pi) : null;
  const draft = drafts.get(noteKey(ts));
  el.ta.value = draft !== undefined ? draft : (one && one.note) || '';
  el.noteHead.textContent = ts.length === 1 ? `What should change in ${item(ts[0].key).title} (${one.label.toLowerCase()})?` : `One note for the ${ts.length} parts`;
  el.note.hidden = false;
  if (S.view.overlay) { el.note.classList.add('in-overlay'); el.note.style.top = ''; }
  else {
    // under the card it belongs to (the box lives in the list, outside the rows, so a poll never redraws it)
    el.note.classList.remove('in-overlay');
    const L = UI.list, i = L && L.index ? L.index.get(ts[0].key) : undefined;
    if (i !== undefined) {
      const top = L.tops[i] + L.rows[i].h - 22;
      el.note.style.top = `${top}px`;
      const want = L.listTop + top + 190 - L.sc.clientHeight;
      if (L.sc.scrollTop < want) L.sc.scrollTo({top: want, behavior: 'auto'});
    }
  }
  el.ta.focus();
  el.ta.setSelectionRange(el.ta.value.length, el.ta.value.length);
}
export function noteOpen() { return !el.note.hidden; }
function submitNote() {
  if (!noteTargets) return;
  const ts = noteTargets, text = el.ta.value.trim();
  drafts.delete(noteKey(ts));
  closeNote(false);
  saveNote(ts, text, true);
}
export function closeNote(keepDraft) {
  if (keepDraft && noteTargets) drafts.set(noteKey(noteTargets), el.ta.value);
  noteTargets = null;
  el.note.hidden = true;
  if (document.activeElement === el.ta) el.ta.blur();
}

// ---------------------------------------------------------------- large view, compare, playback
export function toggleOverlay(on) {
  S.view.overlay = on === undefined ? !S.view.overlay : on;
  root.classList.toggle('overlay', S.view.overlay);
  if (S.view.overlay && !S.view.inspector) root.classList.add('insp-forced');
  else root.classList.remove('insp-forced');
}

export function toggleCompare(on) {
  const p = part(S.cursor.key, S.cursor.pi);
  const want = on === undefined ? !S.view.compare : on;
  if (want && (!p || (p.takes || []).length < 2)) { UI.toast('This part has one take: nothing to compare.'); return; }
  S.view.compare = want;
  el.cmp.hidden = !want;
  if (want) { for (const v of pool) v.pause(); renderCompare(); }
  else { releaseCompare(); el.cmp.innerHTML = ''; el.cmp.dataset.sig = ''; show({}); }
}

// ---------------------------------------------------------------- compare: every take of the part plays side by side
// (the user, 2026-10-26: "let compare mode (C) play all the takes side by side at the same time"). The panes start
// together and stay in step: the focused pane is the clock, the others follow it; one play / pause, seek, speed and loop
// for all; only the focused pane has sound. Closing compare (or moving to another item) releases every video.
let cmp = [];                 // [{v, idx}] the compare videos, in pane order
let cmpTimer = 0;
const DRIFT = 0.06;           // seconds a follower may drift before it is pulled back

function releaseCompare() {
  clearInterval(cmpTimer); cmpTimer = 0;
  for (const {v} of cmp) { v.pause(); v.removeAttribute('src'); v.load(); v.remove(); }   // frees the decoders and buffers
  cmp = [];
}
const master = () => { const c = cursorTake(); return (cmp.find(x => c && x.idx === c.ti) || cmp[0] || {}).v || null; };

function syncFollowers() {
  const m = master(); if (!m) return;
  for (const {v} of cmp) {
    if (v === m) continue;
    if (v.playbackRate !== m.playbackRate) v.playbackRate = m.playbackRate;
    const want = Math.min(m.currentTime, (v.duration || m.currentTime) - 0.02);
    if (!v.ended && Math.abs(v.currentTime - want) > DRIFT) v.currentTime = want;
    if (m.paused && !v.paused) v.pause();
    if (!m.paused && v.paused && !v.ended && v.currentTime < (v.duration || 1e9) - 0.05) v.play().catch(() => {});
  }
}

function setSound() {
  const m = master();
  for (const {v} of cmp) v.muted = v !== m || S.settings.muted;
}

async function startTogether(play) {
  // wait (at most 4 s) until every pane can play, then start them all at 0
  const ready = cmp.map(({v}) => v.readyState >= 3 ? Promise.resolve() : new Promise(r => { v.addEventListener('canplay', r, {once: true}); v.addEventListener('error', r, {once: true}); }));
  await Promise.race([Promise.all(ready), new Promise(r => setTimeout(r, 4000))]);
  if (!S.view.compare) return;
  for (const {v} of cmp) { try { v.currentTime = 0; } catch (e) { /* not loaded */ } }
  if (play) await Promise.all(cmp.map(({v}) => v.play().catch(() => {})));
}

function buildCompareVideos(c, shown, start) {
  releaseCompare();
  shown.forEach((t, i) => {
    const pane = el.cmp.querySelector(`.pane[data-cmp="${start + i}"]`); if (!pane) return;
    const v = document.createElement('video');
    v.className = 'cvid'; v.playsInline = true; v.preload = 'auto'; v.controls = false; v.loop = false; v.muted = true;
    v.src = mediaUrl(t);
    pane.appendChild(v);
    cmp.push({v, idx: start + i});
  });
  setSound();
  for (const {v} of cmp) v.addEventListener('ended', () => {
    if (v !== master()) return;
    if (S.settings.loop) { for (const x of cmp) { x.v.currentTime = 0; x.v.play().catch(() => {}); } }
    else for (const x of cmp) x.v.pause();
  });
  cmpTimer = setInterval(syncFollowers, 200);
  startTogether(S.settings.autoplay);
}

function renderCompare() {
  const it = item(S.cursor.key), c = cursorTake();
  if (!it || !c || !c.p || !(c.p.takes || []).length) { toggleCompare(false); return; }   // one take: one pane (Up / Down keep compare open)
  const tk = c.p.takes;
  let start = 0;
  if (tk.length > 4) start = Math.max(0, Math.min(tk.length - 4, c.ti - 1));
  const shown = tk.slice(start, start + 4);
  const sig = `${it.key}|${S.cursor.pi}|${shown.map(takeId).join(',')}`;
  if (el.cmp.dataset.sig !== sig) {
    el.cmp.dataset.sig = sig;
    releaseCompare();
    const isVid = c.p.media === 'video';
    el.cmp.innerHTML = `<div class="cmp-top"><span class="iid">${esc(it.title)}</span><span>${esc(c.p.label)}: ${tk.length} takes</span>
      <span class="muted small">${isVid ? 'All takes play together · Space play / pause · J L seek · &lt; &gt; speed · ' : ''}← → or 1-4 choose (its sound) · A approves · ↑ ↓ items · C or Esc closes</span><button class="btn" data-cmp-close>Close</button></div>
      <div class="cmp-grid n${shown.length}">${shown.map((t, i) => `<div class="pane" data-cmp="${start + i}"><img src="${isVid ? thumbUrl(t) : mediaUrl(t)}" alt="" decoding="async">
        <span class="pl">Take ${t.n}${t.approved ? ` ${icon('check')}` : ''}${t.isNew ? ' · new' : ''}${t.picked && !t.approved ? ' · pick' : ''}</span></div>`).join('')}</div>`;
    if (isVid) buildCompareVideos(c, shown, start);
  }
  el.cmp.querySelectorAll('.pane').forEach(pn => pn.classList.toggle('active', Number(pn.dataset.cmp) === c.ti));
  setSound();
}

const activeVideo = () => (S.view.compare ? master() : current);
const allVideos = () => (S.view.compare ? cmp.map(x => x.v) : current ? [current] : []);
export function playToggle() {
  const c = cursorTake();
  if (c && c.p && c.p.media === 'image' && !S.view.compare) { toggleOverlay(); return; }
  const m = activeVideo(); if (!m) return;
  if (m.paused) {
    if (S.view.compare && m.ended) for (const v of allVideos()) v.currentTime = 0;
    for (const v of allVideos()) v.play().catch(() => UI.toast('This take cannot play yet.', 'warn'));
  } else for (const v of allVideos()) v.pause();
}
export function seek(d) { const m = activeVideo(); if (!m) return; const t = Math.max(0, Math.min(m.duration || 0, m.currentTime + d)); for (const v of allVideos()) v.currentTime = Math.min(t, v.duration || t); }
export function frame(d) { const m = activeVideo(); if (!m) return; const t = Math.max(0, m.currentTime + d / 24); for (const v of allVideos()) { v.pause(); v.currentTime = Math.min(t, v.duration || t); } }
export function speed(d) { const m = activeVideo(); if (!m) return; const i = SPEEDS.indexOf(m.playbackRate); const r = SPEEDS[Math.max(0, Math.min(SPEEDS.length - 1, (i < 0 ? 2 : i) + d))]; for (const v of allVideos()) v.playbackRate = r; UI.toast(`Speed ${r}x`); }
export function restart() { for (const v of allVideos()) v.currentTime = 0; }
export const compareVideos = () => cmp.map(x => x.v);
export function fullscreen() {
  if (document.fullscreenElement) { document.exitFullscreen().catch(() => {}); return; }
  const t = S.view.compare ? el.cmp : el.stage;
  if (t.requestFullscreen) t.requestFullscreen().catch(() => {});
}
