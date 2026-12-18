// Everything the keys, the mouse and the buttons can do: move the cursor, select, mark, save, ask for videos, undo.
// Each action is one function named by its KEYMAP id (run(id)), so the keys, the palette and the buttons share them.
import {S, UI, item, part, takeId, viewKeys, bumpView, patchLocal, saveSettings, FILTERS, REDO_KINDS, section, counts} from './store.js';
import {api, store as LS} from './util.js';
import * as UP4 from './up4k.js';

const lastViewed = new Map();            // "key|pi" -> take id viewed last (the landing rule)
const undoStack = [], redoStack = [];
let pendingSend = null;                  // the 5 s countdown of "videos from both frames"
let lastEntry = null, noteEntry = null;  // the undo entry of the last R, which its note joins

// ---------------------------------------------------------------- the cursor
export function cursorTake() {
  const p = part(S.cursor.key, S.cursor.pi);
  if (!p) return null;
  const tk = p.takes || [];
  const ti = tk.findIndex(t => takeId(t) === S.cursor.mid);
  return ti >= 0 ? {p, t: tk[ti], ti} : (tk.length ? {p, t: tk[tk.length - 1], ti: tk.length - 1} : {p, t: null, ti: -1});
}

function landing(key, kind, pi) {
  const it = item(key);
  if (!it || !it.parts.length) return {pi: 0, mid: null};
  let i = pi !== undefined ? pi : it.parts.findIndex(p => p.kind === kind);
  if (i < 0) i = 0;
  const p = it.parts[i], tk = p.takes || [];
  const lv = lastViewed.get(`${key}|${i}`);
  const t = tk.find(t => t.approved) || tk.find(t => takeId(t) === lv) || tk.find(t => t.isNew) || tk.find(t => t.picked) || tk[0];
  return {pi: i, mid: t ? takeId(t) : null};
}

export function setCursor(key, pi, mid, opts = {}) {
  const old = S.cursor.key;
  S.cursor = {key, pi, mid};
  if (key && mid) lastViewed.set(`${key}|${pi}`, mid);
  if (S.section) S.cursorBySection[S.section] = S.cursor;
  // decided items stay visible in a filtered view until the cursor leaves them (KEYBOARD.md "Filtered views")
  if (old !== key && S.sticky.size) {
    let drop = false;
    for (const k of [...S.sticky]) if (k !== key) { S.sticky.delete(k); drop = true; }
    if (drop) { bumpView(); UI.relayout(); }
  }
  if (old && old !== key) UI.refresh([old]);
  if (key) UI.refresh([key]);
  if (key && key !== '__end' && opts.reveal !== false) UI.list.reveal(key, opts.held || !!opts.instant);
  UI.syncActive();
  UI.inspector.show({held: !!opts.held, play: opts.play !== false});
  UI.hash();
}

function curKind() { const p = part(S.cursor.key, S.cursor.pi); return p ? p.kind : null; }

function offscreenStart() {
  // the user scrolled away with the wheel: the next arrow starts from the first fully visible item
  if (!S.cursor.key || S.cursor.key === '__end' || UI.list.visible(S.cursor.key) || !UI.list.index || !UI.list.index.has(S.cursor.key)) return null;
  const r = UI.list.firstVisible(r => r.kind === 'item');
  return r ? r.key : null;
}

export function moveItem(d, opts = {}) {
  const keys = viewKeys();
  if (!keys.length) return;
  if (S.cursor.key === '__end') { if (d < 0) { const k = keys[keys.length - 1]; const l = landing(k, curKind()); setCursor(k, l.pi, l.mid, opts); } return; }
  const vis = offscreenStart();
  if (vis) { const l = landing(vis, curKind()); setCursor(vis, l.pi, l.mid, opts); return; }
  let i = keys.indexOf(S.cursor.key);
  if (i < 0) { const k = keys[0]; const l = landing(k, curKind()); setCursor(k, l.pi, l.mid, opts); return; }
  const j = i + d;
  if (j < 0 || j >= keys.length) { UI.bump(); return; }
  const l = landing(keys[j], curKind());
  setCursor(keys[j], l.pi, l.mid, opts);
}

function flatTakes(key) {
  const it = item(key); const out = [];
  if (!it) return out;
  it.parts.forEach((p, pi) => (p.takes || []).forEach(t => out.push({pi, mid: takeId(t)})));
  return out;
}

export function moveTake(d, opts = {}) {
  if (!S.cursor.key) return moveItem(1, opts);
  const flat = flatTakes(S.cursor.key);
  const i = flat.findIndex(x => x.pi === S.cursor.pi && x.mid === S.cursor.mid);
  const j = (i < 0 ? 0 : i + d);
  if (j < 0 || j >= flat.length) { UI.bump(); return; }
  setCursor(S.cursor.key, flat[j].pi, flat[j].mid, opts);
}

export function movePart(d, opts = {}) {
  const it = item(S.cursor.key); if (!it) return;
  const pi = S.cursor.pi + d;
  if (pi < 0 || pi >= it.parts.length) { UI.bump(); return; }
  const l = landing(it.key, null, pi);
  setCursor(it.key, l.pi, l.mid, opts);
}

function moveToItem(key, opts = {}) { if (!key) return; const l = landing(key, curKind()); setCursor(key, l.pi, l.mid, opts); }

export function setSection(id, keepCursor) {
  if (!S.sections.some(s => s.id === id)) return;
  if (S.section) S.cursorBySection[S.section] = S.cursor;
  S.section = id; S.sticky.clear(); clearSel(true);
  bumpView();
  UI.renderChrome(); UI.relayout(true);
  const c = S.cursorBySection[id];
  if (c && item(c.key)) setCursor(c.key, c.pi, c.mid, {instant: true});
  else if (!keepCursor) { const k = viewKeys()[0]; if (k) moveToItem(k, {instant: true, play: false}); else { S.cursor = {key: null, pi: 0, mid: null}; UI.inspector.show({}); } }
  UI.hash();
}

export function setFilter(f, redoKind = 'all') {
  if (!FILTERS.some(x => x.id === f)) return;
  S.filter = f; S.redoKind = f === 'redo' && REDO_KINDS.some(x => x.id === redoKind) ? redoKind : 'all';
  S.sticky.clear(); bumpView();
  UI.renderChrome(); UI.relayout();
  const keys = viewKeys();
  if (S.cursor.key && keys.includes(S.cursor.key)) { UI.list.reveal(S.cursor.key, true); UI.refresh([S.cursor.key]); }
  else if (keys.length) moveToItem(keys[0], {instant: true, play: false});
  else { UI.inspector.show({}); }
}

export function setQuery(q) {
  S.query = q; bumpView(); UI.renderChrome(); UI.relayout();
}

// ---------------------------------------------------------------- auto-advance (KEYBOARD.md section 4)
function advance(flip) {
  let mode = S.settings.advance;
  if (flip) mode = mode === 'off' ? 'review' : 'off';
  if (mode === 'off') return;
  const keys = viewKeys();
  const it = item(S.cursor.key);
  if (mode === 'review' && it) {
    const nextPart = it.parts.findIndex((p, i) => i > S.cursor.pi && p.state === 'review');
    if (nextPart >= 0) { const l = landing(it.key, null, nextPart); setCursor(it.key, l.pi, l.mid); return; }
  }
  const i = keys.indexOf(S.cursor.key);
  for (let j = i + 1; j < keys.length; j++) {
    const nx = item(keys[j]);
    if (!nx || nx.status === 'progress') continue;
    if (mode === 'item' || nx.status === 'review') {
      const pr = nx.parts.findIndex(p => p.state === 'review');
      const l = landing(nx.key, null, pr >= 0 ? pr : undefined);
      setCursor(nx.key, l.pi, l.mid, {held: false});
      return;
    }
  }
  toEnd();
}

function toEnd() {
  S.cursor = {key: '__end', pi: 0, mid: null};
  UI.relayout();
  UI.list.reveal('__end');
  UI.syncActive(); UI.inspector.show({});
}

export function endInfo() {
  const sec = section(); const keys = viewKeys();
  const ci = keys.indexOf(S.cursor.key);
  const left = keys.filter(k => (item(k) || {}).status === 'review');
  const label = sec ? sec.label : '';
  if (S.cursor.key === '__end' && left.length) return {title: `${left.length} earlier ${left.length === 1 ? 'item is' : 'items are'} still to review`, text: 'Enter goes to the first.', keys: 'Enter: first one to review · Up: back'};
  const work = S.sections.filter(s => s.id !== S.section && counts(s.id).review > 0).map(s => s.label);
  return {title: left.length ? `${left.length} to review in ${label}` : `To review done in ${label}`,
          text: work.length ? `Still to review: ${work.join(', ')}.` : 'Nothing else waits for a review.', keys: 'Enter: next section with work · G A: show all · Up: back'};
}

export function endEnter() {
  const keys = viewKeys();
  const left = keys.find(k => (item(k) || {}).status === 'review');
  if (left) { moveToItem(left); return; }
  const next = S.sections.find(s => s.id !== S.section && counts(s.id).review > 0);
  if (next) { setSection(next.id); const k = viewKeys().find(k => item(k).status === 'review'); if (k) moveToItem(k); }
}

export function nextTodo(d) {
  const keys = viewKeys();
  let i = keys.indexOf(S.cursor.key);
  for (let j = i + d; j >= 0 && j < keys.length; j += d) {
    if ((item(keys[j]) || {}).status === 'review') { const pr = item(keys[j]).parts.findIndex(p => p.state === 'review'); const l = landing(keys[j], null, pr >= 0 ? pr : undefined); setCursor(keys[j], l.pi, l.mid); return; }
  }
  UI.toast('No other item to review in this view.');
}

// ---------------------------------------------------------------- selection: a set of takes
const selId = (key, pi, mid) => `${key}|${pi}|${mid}`;
export function clearSel(silent) { if (!S.sel.size) return; const keys = new Set([...S.sel.values()].map(x => x.key)); S.sel.clear(); S.anchor = null; if (!silent) { UI.refresh([...keys]); UI.renderChrome(); } }
function addSel(key, pi, mid, on = true) {
  if (!mid) return;
  const id = selId(key, pi, mid);
  if (on) S.sel.set(id, {key, pi, mid}); else S.sel.delete(id);
}
export function toggleSel(key = S.cursor.key, pi = S.cursor.pi, mid = S.cursor.mid) {
  if (!key || !mid) return;
  const id = selId(key, pi, mid);
  addSel(key, pi, mid, !S.sel.has(id));
  S.anchor = {key, pi, mid};
  UI.refresh([key]); UI.renderChrome();
}
function shownMid(key, pi) { const l = landing(key, null, pi); return l.mid; }
export function extendRows(d) {
  const keys = viewKeys();
  if (!S.cursor.key || !keys.length) return;
  if (!S.anchor) { S.anchor = {...S.cursor}; addSel(S.cursor.key, S.cursor.pi, S.cursor.mid); }
  const i = keys.indexOf(S.cursor.key), j = i + d;
  if (j < 0 || j >= keys.length) { UI.bump(); return; }
  const ai = keys.indexOf(S.anchor.key);
  const kind = curKind();
  const nx = keys[j];
  const npi = item(nx).parts.findIndex(p => p.kind === kind);
  const pi = npi >= 0 ? npi : 0;
  const mid = shownMid(nx, pi);
  // moving back toward the anchor shrinks the range
  if ((d > 0 && i < ai) || (d < 0 && i > ai)) {
    for (const [id, x] of S.sel) if (x.key === S.cursor.key) S.sel.delete(id);
  } else addSel(nx, pi, mid);
  UI.refresh([S.cursor.key, nx]);
  setCursor(nx, pi, mid, {held: true, play: false});
  UI.renderChrome();
}
export function extendTakes(d) {
  if (!S.cursor.key) return;
  if (!S.anchor) { S.anchor = {...S.cursor}; addSel(S.cursor.key, S.cursor.pi, S.cursor.mid); }
  const flat = flatTakes(S.cursor.key);
  const i = flat.findIndex(x => x.pi === S.cursor.pi && x.mid === S.cursor.mid), j = i + d;
  if (j < 0 || j >= flat.length) { UI.bump(); return; }
  addSel(S.cursor.key, flat[j].pi, flat[j].mid);
  setCursor(S.cursor.key, flat[j].pi, flat[j].mid, {held: true, play: false});
  UI.renderChrome();
}
export function selectItem() {
  const it = item(S.cursor.key); if (!it) return;
  it.parts.forEach((p, pi) => { const m = shownMid(it.key, pi); if (m) addSel(it.key, pi, m); });
  UI.refresh([it.key]); UI.renderChrome();
}
export function selectColumn() {
  const kind = curKind(); if (!kind) return;
  for (const k of viewKeys()) { const it = item(k); const pi = it.parts.findIndex(p => p.kind === kind); if (pi >= 0) { const m = shownMid(k, pi); if (m) addSel(k, pi, m); } }
  UI.list.refreshAll(); UI.renderChrome();
}
export function rangeClick(key, pi, mid) {
  // Shift+click: from the anchor down or up the column, the shown take of the same part in every item between
  if (!S.anchor) { toggleSel(key, pi, mid); return; }
  const keys = viewKeys();
  const a = keys.indexOf(S.anchor.key), b = keys.indexOf(key);
  if (a < 0 || b < 0) { toggleSel(key, pi, mid); return; }
  const kind = (part(key, pi) || {}).kind;
  for (let i = Math.min(a, b); i <= Math.max(a, b); i++) {
    const k = keys[i], it = item(k); const p2 = it.parts.findIndex(p => p.kind === kind);
    if (p2 < 0) continue;
    addSel(k, p2, k === key && pi === p2 ? mid : k === S.anchor.key && S.anchor.pi === p2 ? S.anchor.mid : shownMid(k, p2));
  }
  UI.list.refreshAll(); UI.renderChrome();
}
export function selSummary() {
  const v = [...S.sel.values()];
  return {takes: v.length, items: new Set(v.map(x => x.key)).size};
}

// ---------------------------------------------------------------- marks
function targets() {
  if (S.sel.size) return [...S.sel.values()].filter(x => item(x.key));
  const c = cursorTake();
  return c && c.t ? [{key: S.cursor.key, pi: S.cursor.pi, mid: takeId(c.t)}] : (S.cursor.key && part(S.cursor.key, S.cursor.pi) ? [{key: S.cursor.key, pi: S.cursor.pi, mid: null}] : []);
}

function localMark(key, pi, mark, mid, note) {
  patchLocal(key, it => {
    const p = it.parts[pi]; if (!p) return;
    if (mark === 'approve') {
      p.state = 'approved'; p.statusText = 'Approved'; p.tone = 'ok';
      for (const t of p.takes || []) { if (t.mid === mid) t.approved = true; else delete t.approved; }
      // approving any take settles a redone part, not only the new take (kit_model._settled)
      if (p.redonePending) { delete p.redonePending; it.redonePending = it.parts.some(x => x.redonePending) || undefined; }
      p.shown = mid; if (p.mark && p.mark.api === 'broll' && note === undefined) p.note = '';
    } else if (mark === 'redo') {
      p.state = 'redo'; p.statusText = 'Redo'; p.tone = 'bad';
      if (note !== undefined) p.note = note;
      for (const t of p.takes || []) delete t.approved;
    } else {
      p.state = (p.takes || []).length ? 'review' : 'missing'; p.statusText = p.state === 'review' ? 'To review' : 'Not made'; p.tone = p.state === 'review' ? 'warn' : 'off';
      for (const t of p.takes || []) delete t.approved;
    }
  });
}

async function sendMarks(ops, label, opts = {}) {
  // ops: [{key, pi, mark, mid, note}] -> one POST; one undo entry
  const body = ops.filter(o => { const p = part(o.key, o.pi); return p && p.mark; }).map(o => {
    const p = part(o.key, o.pi);
    const op = {ref: p.mark, mark: o.mark};
    if (o.mid) op.mediaId = o.mid;
    if (o.note !== undefined) op.note = o.note;
    return op;
  });
  const keys = ops.map(o => o.key);
  const cursorBefore = {...S.cursor};
  if (!body.length) { UI.toast('Nothing here can be marked (your own frame or a clip that is not generated).', 'warn'); return null; }
  ops.forEach(o => { if (part(o.key, o.pi) && part(o.key, o.pi).mark) localMark(o.key, o.pi, o.mark, o.mid, o.note); });
  if (S.filter !== 'all') keys.forEach(k => S.sticky.add(k));
  UI.refresh(keys); UI.renderChrome(); UI.inspector.show({keepMedia: true});
  for (const k of new Set(keys)) { const el = UI.list.el(k); const c = el && el.querySelector('.card'); if (c) { c.classList.add('flash'); setTimeout(() => c.classList.remove('flash'), 300); } }
  try {
    const d = await api(`/api/kits/${encodeURIComponent(S.slug)}/review/batch`, {method: 'POST', body: {ops: body}});
    const bad = d.results.filter(r => !r.ok);
    if (!opts.noUndo) {
      const top = undoStack[undoStack.length - 1];
      if (opts.mergeWith && top === opts.mergeWith) { top.label = label; top.redo = body; }      // R then its note: one undo step
      else {
        const entry = {label, cursor: cursorBefore, ops: body.map((op, i) => ({ref: op.ref, prev: d.results[i] && d.results[i].ok ? d.results[i].prev : undefined})).filter(x => x.prev !== undefined), redo: body};
        undoStack.push(entry);
        if (undoStack.length > 50) undoStack.shift();
        lastEntry = entry;
      }
      redoStack.length = 0;
    }
    if (bad.length) UI.toast(`${bad.length} not saved: ${bad[0].error}`, 'bad');
    else UI.toast(label, 'ok', {undo: !opts.noUndo});
  } catch (err) {
    UI.toast('Not saved: ' + err.message, 'bad');
  }
  UI.poll(true);
  return true;
}

function groupByPart(ts) {
  const g = new Map();
  for (const t of ts) { const k = `${t.key}|${t.pi}`; if (!g.has(k)) g.set(k, []); g.get(k).push(t); }
  return g;
}

export async function approve(flip) {
  const ts = targets(); if (!ts.length) return;
  const skipped = [], ops = [];
  for (const [k, list] of groupByPart(ts)) {
    if (list.length > 1) { skipped.push(`${item(list[0].key).title} ${part(list[0].key, list[0].pi).label.toLowerCase()}`); continue; }
    if (!list[0].mid) continue;
    ops.push({key: list[0].key, pi: list[0].pi, mark: 'approve', mid: list[0].mid});
  }
  if (skipped.length && !ops.length) { UI.toast(`Two takes of one part are selected: pick one (${skipped.join(', ')}).`, 'warn'); return; }
  // a UGC frame: changing its approved take makes the lines already made from it "Old frame" (as the old page asked)
  const swaps = ops.filter(o => { const p = part(o.key, o.pi); return p && p.mark && p.mark.stage === 'avatar' && (p.takes || []).some(t => t.approved && t.mid !== o.mid); });
  if (swaps.length && !confirm(`Approve this take of ${swaps.map(o => item(o.key).title).join(', ')} instead? Lines already made from the approved take will show "Old frame" and need new takes.`)) return;
  const single = !S.sel.size;
  const already = single && ops.length === 1 && (cursorTake() || {}).t && cursorTake().t.approved;
  if (already) { advance(flip); return; }
  const label = ops.length === 1 ? `${item(ops[0].key).title} ${part(ops[0].key, ops[0].pi).label.toLowerCase()} approved` : `${ops.length} approved` + (skipped.length ? ` (skipped ${skipped.join(', ')}: two takes selected)` : '');
  if (!single) clearSel();
  const p = sendMarks(ops, label);
  if (single) advance(flip);
  return p;
}

export async function approveN(n) {
  const p = part(S.cursor.key, S.cursor.pi); if (!p) return;
  const t = (p.takes || [])[n - 1]; if (!t || !t.mid) return;
  S.cursor.mid = t.mid;
  sendMarks([{key: S.cursor.key, pi: S.cursor.pi, mark: 'approve', mid: t.mid}], `${item(S.cursor.key).title} take ${n} approved`);
  advance(false);
}

export async function redo(plain) {
  const ts = targets(); if (!ts.length) return;
  const parts = [...groupByPart(ts).values()].map(l => l[0]);
  const ops = parts.map(t => ({key: t.key, pi: t.pi, mark: 'redo', note: plain ? '' : undefined}));
  const one = parts.length === 1 ? `${item(parts[0].key).title} ${part(parts[0].key, parts[0].pi).label.toLowerCase()}` : `${parts.length} parts`;
  if (plain) {
    const single = !S.sel.size;
    if (!single) clearSel();
    sendMarks(ops, `${one}: redo with the same prompt`);
    if (single) advance(false);
    return;
  }
  // R: the redo is marked now; the box only adds a note (Esc keeps the plain redo)
  const need = ops.filter(o => (part(o.key, o.pi) || {}).state !== 'redo');
  noteEntry = null;
  if (need.length) { const sent = sendMarks(need, `${one}: redo`); UI.inspector.openNote(parts.map(t => ({key: t.key, pi: t.pi}))); await sent; noteEntry = lastEntry; return; }
  UI.inspector.openNote(parts.map(t => ({key: t.key, pi: t.pi})));
}

export async function saveNote(targetParts, text, advanceAfter) {
  const ops = targetParts.map(t => ({key: t.key, pi: t.pi, mark: 'redo', note: text}));
  const one = targetParts.length === 1 ? `${item(targetParts[0].key).title}` : `${targetParts.length} parts`;
  if (S.sel.size) clearSel();
  const merge = noteEntry; noteEntry = null;
  const sent = sendMarks(ops, text ? `${one}: redo with your note` : `${one}: redo with the same prompt`, {mergeWith: merge});
  if (advanceAfter) advance(false);
  await sent;
}

export function clearMark() {
  const ts = targets(); if (!ts.length) return;
  const parts = [...groupByPart(ts).values()].map(l => l[0]);
  const frames = parts.filter(t => { const p = part(t.key, t.pi); return p && p.mark && p.mark.stage === 'avatar' && p.state === 'approved'; });
  if (frames.length && !confirm(`Take back the approval of ${frames.map(t => item(t.key).title).join(', ')}? Lines wait for a frame until one of its takes is approved again.`)) return;
  if (S.sel.size) clearSel();
  sendMarks(parts.map(t => ({key: t.key, pi: t.pi, mark: ''})), parts.length === 1 ? `${item(parts[0].key).title}: mark cleared` : `${parts.length} marks cleared`);
}

// ---------------------------------------------------------------- library
export async function toggleSave() {
  const ts = targets().filter(t => t.mid && /^[0-9a-f-]{36}$/i.test(t.mid)); if (!ts.length) return;
  const isSaved = t => ((part(t.key, t.pi) || {}).takes || []).some(x => x.mid === t.mid && x.saved);
  const action = ts.every(isSaved) ? 'unsave' : 'save';
  const list = action === 'save' ? ts.filter(t => !isSaved(t)) : ts;
  await library(action, list, true);
  if (S.sel.size) clearSel();
}

async function library(action, list, record) {
  list.forEach(t => patchLocal(t.key, it => { const p = it.parts[t.pi]; const x = (p.takes || []).find(x => x.mid === t.mid); if (x) { if (action === 'save') x.saved = true; else delete x.saved; } }));
  UI.refresh(list.map(t => t.key)); UI.renderChrome();
  try {
    const d = await api(`/api/kits/${encodeURIComponent(S.slug)}/library`, {method: 'POST', body: {action, takes: list.map(t => ({key: t.key, part: (part(t.key, t.pi) || {}).kind, mid: t.mid}))}});
    const bad = d.results.filter(r => !r.ok);
    if (record) { undoStack.push({label: action, cursor: {...S.cursor}, lib: {action, list}}); redoStack.length = 0; }
    if (bad.length) UI.toast(`${bad.length} not saved: ${bad[0].error}`, 'bad');
    else UI.toast(action === 'save' ? `${d.done} saved to the library (library\\${S.slug})` : `${d.done} removed from the library`, 'ok', {undo: record});
  } catch (err) { UI.toast('Not saved: ' + err.message, 'bad'); }
  UI.poll(true);
}

// ---------------------------------------------------------------- videos from both frames (a request file; never Flow)
export function videosFromFrames() {
  const byItem = new Map();
  const add = (key, kind, mid) => { if (!mid || !/^[0-9a-f-]{36}$/i.test(mid)) return; if (!byItem.has(key)) byItem.set(key, []); byItem.get(key).push({part: kind, mid}); };
  const skipped = [];
  if (S.sel.size) {
    for (const t of S.sel.values()) { const p = part(t.key, t.pi); if (p && (p.kind === 'frame' || p.kind === 'end' || p.kind === 'image') && p.media === 'image') add(t.key, p.kind === 'image' ? 'frame' : p.kind, t.mid); }
    for (const k of new Set([...S.sel.values()].map(t => t.key))) if (!byItem.has(k)) skipped.push({key: k, why: 'no frame take selected'});
  } else if (S.cursor.key) {
    const it = item(S.cursor.key);
    for (const kind of ['frame', 'end']) {
      const p = it.parts.find(p => p.kind === kind); if (!p) continue;
      const t = (p.takes || []).find(t => t.approved) || (p.takes || []).find(t => t.mid === p.shown);
      if (t) add(it.key, kind, t.mid);
    }
    if (!byItem.has(it.key)) skipped.push({key: it.key, why: 'no start frame'});
  }
  if (!byItem.size) { UI.toast('Select frame takes (X, Shift+X) first: no start frame here.', 'warn'); return; }
  const items = [...byItem.entries()].map(([key, frames]) => ({key, frames}));
  const nVideos = items.reduce((a, x) => { const s = x.frames.filter(f => f.part === 'frame').length, e = x.frames.filter(f => f.part === 'end').length; return a + (e ? s * e : s); }, 0);
  const names = skipped.length ? ` Skipped: ${skipped.map(s => (item(s.key) || {}).title || s.key).join(', ')}.` : '';
  if (pendingSend) clearTimeout(pendingSend.timer);
  pendingSend = {items, skipped, timer: setTimeout(async () => {
    const p = pendingSend; pendingSend = null;
    try {
      const d = await api(`/api/kits/${encodeURIComponent(S.slug)}/requests`, {method: 'POST', body: {type: 'videos_from_frames', items: p.items, skipped: p.skipped}});
      UI.toast(`Asked Claude for ${d.videos} video${d.videos === 1 ? '' : 's'} from ${d.items} item${d.items === 1 ? '' : 's'} (requests\\${d.file.split(/[\\/]/).pop()}).`, 'ok');
      if (S.sel.size) clearSel();
      UI.poll(true);
    } catch (err) { UI.toast('Not sent: ' + err.message, 'bad'); }
  }, 5000)};
  UI.toast(`Sending a request for ${nVideos} video${nVideos === 1 ? '' : 's'} from ${items.length} item${items.length === 1 ? '' : 's'} in 5 s. Z or Esc cancels.${names}`, 'accent', {countdown: 5000, cancel: cancelSend});
}
export function cancelSend() {
  if (!pendingSend) return false;
  clearTimeout(pendingSend.timer); pendingSend = null;
  UI.toast('Request cancelled: nothing was sent.');
  return true;
}
export const sending = () => !!pendingSend;

// ---------------------------------------------------------------- undo
export async function undo() {
  if (cancelSend()) return;
  const e = undoStack.pop();
  if (!e) { UI.toast('Nothing to undo.'); return; }
  if (e.lib) { await library(e.lib.action === 'save' ? 'unsave' : 'save', e.lib.list, false); redoStack.push(e); }
  else {
    try {
      await api(`/api/kits/${encodeURIComponent(S.slug)}/review/batch`, {method: 'POST', body: {ops: e.ops.map(o => ({ref: o.ref, mark: '', restore: o.prev}))}});
      redoStack.push(e);
      UI.toast(`Undone: ${e.label}`);
    } catch (err) { UI.toast('Undo failed: ' + err.message, 'bad'); }
  }
  await UI.poll(true);
  if (e.cursor && item(e.cursor.key)) setCursor(e.cursor.key, e.cursor.pi, e.cursor.mid);
}

export async function undoAgain() {
  const e = redoStack.pop();
  if (!e) { UI.toast('Nothing to redo.'); return; }
  if (e.lib) { await library(e.lib.action, e.lib.list, false); undoStack.push(e); }
  else {
    try {
      const d = await api(`/api/kits/${encodeURIComponent(S.slug)}/review/batch`, {method: 'POST', body: {ops: e.redo}});
      e.ops = e.redo.map((op, i) => ({ref: op.ref, prev: d.results[i] && d.results[i].ok ? d.results[i].prev : undefined})).filter(x => x.prev !== undefined);
      undoStack.push(e);
      UI.toast(`Redone: ${e.label}`);
    } catch (err) { UI.toast('Redo failed: ' + err.message, 'bad'); }
  }
  await UI.poll(true);
}

// ---------------------------------------------------------------- the dispatcher every key, button and palette row uses
export function run(id, arg, e) {
  const held = !!(e && e.repeat);
  switch (id) {
    case 'nav.itemNext': return moveItem(1, {held});
    case 'nav.itemPrev': return moveItem(-1, {held});
    case 'nav.takeNext': return moveTake(1, {held});
    case 'nav.takePrev': return moveTake(-1, {held});
    case 'nav.partNext': return movePart(1, {held});
    case 'nav.partPrev': return movePart(-1, {held});
    case 'nav.takeFirst': case 'nav.takeLast': { const f = flatTakes(S.cursor.key); if (!f.length) return; const x = id === 'nav.takeFirst' ? f[0] : f[f.length - 1]; return setCursor(S.cursor.key, x.pi, x.mid); }
    case 'nav.itemFirst': case 'nav.itemLast': { const k = viewKeys(); if (!k.length) return; return moveToItem(id === 'nav.itemFirst' ? k[0] : k[k.length - 1], {instant: true}); }
    case 'nav.tabNext': case 'nav.tabPrev': {          // Tab / Shift+Tab: the tabs of the page, round and round
      const n = S.sections.length; if (!n) return;
      const i = S.sections.findIndex(s => s.id === S.section);
      setSection(S.sections[(i + (id === 'nav.tabNext' ? 1 : -1) + n) % n].id); return; }
    case 'nav.sectionNext': case 'nav.sectionPrev': { const i = S.sections.findIndex(s => s.id === S.section); const j = i + (id === 'nav.sectionNext' ? 1 : -1); if (j >= 0 && j < S.sections.length) setSection(S.sections[j].id); return; }
    case 'nav.todoNext': return nextTodo(1);
    case 'nav.todoPrev': return nextTodo(-1);
    case 'nav.takeN': { const p = part(S.cursor.key, S.cursor.pi); const t = p && (p.takes || [])[arg - 1]; if (t) setCursor(S.cursor.key, S.cursor.pi, takeId(t)); return; }
    case 'view.overlay': if (S.cursor.key === '__end') return endEnter(); return UI.inspector.toggleOverlay();
    case 'palette.jump': return UI.palette.open('jump');
    case 'rev.approve': return approve(false);
    case 'rev.approveFlip': return approve(true);
    case 'rev.approveN': return approveN(arg);
    case 'rev.redoNote': return redo(false);
    case 'rev.redoPlain': return redo(true);
    case 'rev.clear': return clearMark();
    case 'lib.save': return toggleSave();
    case 'gen.videos': return videosFromFrames();
    case 'gen.upscale': return UP4.request(targets().filter(t => t.mid));
    case 'prompt.edit': if (S.cursor.key && item(S.cursor.key)) UI.notes.startInlineEdit(S.cursor.key, S.cursor.pi); return;
    case 'prompt.note': if (S.cursor.key && item(S.cursor.key)) UI.notes.openPromptNote(S.cursor.key, S.cursor.pi); return;
    case 'kit.instructions': return UI.notes.toggleInstr(true);
    case 'play.toggle': return UI.inspector.playToggle();
    case 'play.back': return UI.inspector.seek(-1);
    case 'play.fwd': return UI.inspector.seek(1);
    case 'play.framePrev': return UI.inspector.frame(-1);
    case 'play.frameNext': return UI.inspector.frame(1);
    case 'play.slower': return UI.inspector.speed(-1);
    case 'play.faster': return UI.inspector.speed(1);
    case 'play.restart': return UI.inspector.restart();
    case 'play.loop': S.settings.loop = !S.settings.loop; saveSettings(); UI.inspector.applySettings(); return UI.toast(`Loop ${S.settings.loop ? 'on' : 'off'}`);
    case 'play.mute': S.settings.muted = !S.settings.muted; saveSettings(); UI.inspector.applySettings(); return UI.toast(S.settings.muted ? 'Muted' : 'Sound on');
    case 'view.full': return UI.inspector.fullscreen();
    case 'view.inspector': S.view.inspector = !S.view.inspector; LS.set('kit:inspector', S.view.inspector); return UI.renderChrome();
    case 'view.compare': return UI.inspector.toggleCompare();
    case 'sel.toggle': return toggleSel();
    case 'sel.rowsDown': return extendRows(1);
    case 'sel.rowsUp': return extendRows(-1);
    case 'sel.takesNext': return extendTakes(1);
    case 'sel.takesPrev': return extendTakes(-1);
    case 'sel.item': return selectItem();
    case 'sel.column': return selectColumn();
    case 'go.all': return setFilter('all');
    case 'go.review': return setFilter('review');
    case 'go.redo': return setFilter('redo');
    case 'go.redoImages': return setFilter('redo', 'image');
    case 'go.redoVideos': return setFilter('redo', 'video');
    case 'go.approved': return setFilter('approved');
    case 'go.progress': return setFilter('progress');
    case 'go.saved': return setFilter('saved');
    case 'go.section': { const s = S.sections[arg - 1]; if (s) setSection(s.id); return; }
    case 'go.top': { const k = viewKeys()[0]; if (k) moveToItem(k, {instant: true}); return; }
    case 'undo': return undo();
    case 'undo.again': return undoAgain();
    case 'help': return UI.help.toggle();
    case 'palette': return UI.palette.open('all');
    case 'esc': return UI.escape();
    default: return undefined;
  }
}
