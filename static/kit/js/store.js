// The one store of the kit page: the model from the server, what is shown (section, filter, search), the cursor, the
// selection and the settings. Views subscribe; nothing else holds state (docs/UI_ARCHITECTURE.md).
import {store as LS} from './util.js';

const SLUG = decodeURIComponent((location.pathname.match(/^\/kits\/([^/]+)/) || [])[1] || '');

export const S = {
  slug: SLUG,
  kit: null, sections: [], items: new Map(), rev: null, thumbV: 1, analysisRev: null,
  section: null, filter: 'all', query: '', redoKind: 'all',   // redoKind: the Redo filter's choice (all, image, video)
  cursor: {key: null, pi: 0, mid: null},            // the cursor take: item key, part index, take (by media id or file)
  cursorBySection: {},
  sel: new Map(),                                    // selection: id -> {key, pi, mid}
  anchor: null,
  sticky: new Set(),                                 // decided items kept visible in a filtered view until the cursor leaves
  view: {overlay: false, compare: false, inspector: LS.get('kit:inspector', true)},
  settings: Object.assign({advance: 'review', autoplay: true, loop: true, muted: false, shortcuts: true}, LS.get('kit:settings', {})),
  viewVersion: 0,
};

// the views register themselves here (app.js): the list, its relayout, the inspector, toasts
export const UI = {};

const subs = {};
export function on(ev, fn) { (subs[ev] = subs[ev] || []).push(fn); }
export function emit(ev, data) { for (const fn of subs[ev] || []) { try { fn(data); } catch (e) { console.error(ev, e); } } }

export function saveSettings() { LS.set('kit:settings', S.settings); }

export const FILTERS = [
  {id: 'all', label: 'All', key: 'a'}, {id: 'review', label: 'To review', key: 't'}, {id: 'redo', label: 'Redo', key: 'r'},
  {id: 'approved', label: 'Approved', key: 'd'}, {id: 'progress', label: 'In progress', key: 'i'}, {id: 'saved', label: 'Saved', key: 's'},
];
// the choice under Redo (2026-10-29): every redo, or only those whose pictures (start / end frames) or videos went back
// or were redone; the server's _finish gives each redo item its redoKinds
export const REDO_KINDS = [{id: 'all', label: 'All', count: 'redo'}, {id: 'image', label: 'Images', count: 'redoImage'},
  {id: 'video', label: 'Videos', count: 'redoVideo'}];

export function matches(it, f) {
  if (f === 'all') return true;
  if (f === 'saved') return !!it.saved;
  if (f === 'redo' && S.redoKind !== 'all') return it.status === 'redo' && (it.redoKinds || []).includes(S.redoKind);
  return it.status === f;
}

function matchesQuery(it, q) {
  if (!q) return true;
  const hay = `${it.id} ${it.title || ''} ${it.lead || ''} ${it.words || ''} ${it.idea || ''} ${it.statusLabel || ''}`.toLowerCase();
  return q.split(/\s+/).every(w => hay.includes(w));
}

export const section = () => S.sections.find(s => s.id === S.section) || null;
export const item = key => S.items.get(key) || null;
export const part = (key, pi) => { const it = item(key); return it ? it.parts[pi] || null : null; };
export const takeId = t => t.mid || t.file;

// ---------------------------------------------------------------- the view: keys of the current section, filter and search
let viewCache = {v: -1, keys: []};
export function viewKeys() {
  if (viewCache.v === S.viewVersion) return viewCache.keys;
  const sec = section();
  const q = S.query.trim().toLowerCase();
  const keys = sec ? sec.items.filter(k => { const it = S.items.get(k); return it && ((matches(it, S.filter) && matchesQuery(it, q)) || S.sticky.has(k)); }) : [];
  viewCache = {v: S.viewVersion, keys};
  return keys;
}
export function bumpView() { S.viewVersion++; }

export function counts(secId) {
  const sec = S.sections.find(s => s.id === (secId || S.section));
  const c = {all: 0, review: 0, redo: 0, approved: 0, progress: 0, saved: 0, none: 0, redoImage: 0, redoVideo: 0};
  if (!sec) return c;
  for (const k of sec.items) {
    const it = S.items.get(k); if (!it) continue;
    c.all++; c[it.status] = (c[it.status] || 0) + 1; if (it.saved) c.saved++;
    if (it.status === 'redo') for (const rk of it.redoKinds || []) c[rk === 'video' ? 'redoVideo' : 'redoImage']++;
  }
  return c;
}

// ---------------------------------------------------------------- model updates from the server
export function applyModel(d) {
  if (d.same) return {changed: [], structural: false};
  const before = JSON.stringify(S.sections.map(s => [s.id, s.items.length]));
  S.kit = d.kit; S.thumbV = d.thumbV || 1;
  const structural = !S.sections.length || JSON.stringify(d.sections.map(s => s.items)) !== JSON.stringify(S.sections.map(s => s.items));
  S.sections = d.sections;
  const changed = [];
  if (d.full) {
    const old = S.items;
    S.items = new Map(Object.entries(d.items));
    for (const [k, it] of S.items) if (!old.has(k) || old.get(k).sig !== it.sig) changed.push(k);
  } else {
    for (const [k, it] of Object.entries(d.items || {})) { S.items.set(k, it); changed.push(k); }
    for (const k of d.removed || []) { S.items.delete(k); changed.push(k); }
  }
  S.rev = d.rev;
  const analysisChanged = S.analysisRev !== null && S.analysisRev !== d.analysisRev;
  S.analysisRev = d.analysisRev;
  if (!S.section || !S.sections.some(s => s.id === S.section)) { const first = S.sections.find(s => !['document', 'timeline', 'video', 'scenes'].includes(s.view)) || S.sections[0]; S.section = first ? first.id : null; }
  if (changed.length || structural) bumpView();
  return {changed, structural: structural || before !== JSON.stringify(S.sections.map(s => [s.id, s.items.length])), analysisChanged};
}

// a local change before the server confirms it (the next poll replaces it with the real item)
export function patchLocal(key, fn) {
  const it = S.items.get(key); if (!it) return;
  const copy = JSON.parse(JSON.stringify(it));
  fn(copy);
  recomputeStatus(copy);
  copy.sig = 'local-' + Math.random().toString(36).slice(2);
  S.items.set(key, copy);
  bumpView();
}

// the same buckets as app/services/kit_model.py _finish
export function recomputeStatus(it) {
  const parts = it.parts || [];
  const redo = parts.filter(p => p.state === 'redo');
  let status = 'none', label = '', tone = 'off';
  if (it.kindNote) { label = it.kindNote; }
  else if (redo.length) { const plain = redo.every(p => !(p.note || '').trim()); status = 'redo'; label = plain ? 'Redo, same prompt' : 'Redo with note'; tone = 'bad'; it.redo = plain ? 'plain' : 'note'; }
  else if (it.redonePending) { status = 'redo'; label = 'Redone'; tone = 'accent'; }
  else if (parts.length && parts[parts.length - 1].state === 'approved') { status = 'approved'; label = 'Approved'; tone = 'ok'; }
  else if (parts.some(p => p.state === 'review')) { status = 'review'; label = 'To review'; tone = 'warn'; }
  else if (parts.length) { status = 'progress'; const p = parts.find(p => p.state !== 'approved') || parts[parts.length - 1]; label = p.statusText || 'In progress'; tone = p.tone || 'accent'; }
  if (status !== 'redo') delete it.redo;
  const kinds = [...new Set(parts.filter(p => p.state === 'redo' || p.redonePending).map(p => p.media === 'video' ? 'video' : 'image'))].sort();
  if (status === 'redo' && kinds.length) it.redoKinds = kinds; else delete it.redoKinds;
  it.status = status; it.statusLabel = label; it.tone = tone;
  it.saved = parts.some(p => (p.takes || []).some(t => t.saved));
}
