// The Final edit tab (the user, 2026-12-12: "create me the complete video panel inside the kit page ... put the entire
// timeline there clip by clip"; 2026-12-13: renamed "Final edit", a note per clip, no black bars beside the 9:16 video,
// a click on a card shows everything about the clip, and editing: "change the starting and the ending time of the clip",
// "see the entire clip that was generated", "increase or decrease the speed of the clip", words instead of pictures on
// the timeline, and "i want some clip to go over the next clip duration as well and i dont want to use the next clip").
//   list     the script, top to bottom: each section, each line, and under it the clips that carry its words (one card
//            per row: picture, words lit while said, timing, made or not, the note button and the notes)
//   panel    the clip chosen: the whole generated clip with the part used marked (drag it to use another part), its
//            speed, its place on the timeline (cover the next clip, bring a covered clip back), its notes, its start /
//            end frames, every take and the prompts
//   player   9:16, exactly the video's size: the live edit (every clip at its in point and speed over the voice-over,
//            so a change shows at once) or the rendered cut
//   dock     the editor timeline: script, clips (drag a clip's right edge to move the cut; past the next clip it covers
//            it), voice-over, words; Pictures / Words; undo / redo
// Data: GET /api/kits/<slug>/video (app/services/kit_video.py); the user's notes and edits are POSTed to
// /video/notes and /video/edits (video/notes.json, video/edit_user.json). Claude's files are never written here.
import {S, UI, section} from './store.js';
import {$, api, esc, icon, store as LS} from './util.js';
import * as VW from './viewer.js';

const SLUG = () => encodeURIComponent(S.slug);
const V = {data: null, rev: null, loading: false, polling: false, filter: LS.get('kit:vd.filter', 'all'),
           follow: LS.get('kit:vd.follow', true), hover: LS.get('kit:vd.hover', true), cur: null, rowsOf: [], byId: new Map(),
           tl: LS.get('kit:vd.tl', 'pics'), noteFor: null, noteDraft: '', offline: {notes: false, edits: false}};
const P = {mode: LS.get('kit:vd.mode', 'edit'), t: 0, playing: false, raf: 0, last: 0, shot: null, wi: -1,
           zf: LS.get('kit:vd.zoom', 0), h: LS.get('kit:vd.tlh', 236), userScroll: 0, scrub: null, muted: LS.get('kit:vd.muted', false),
           peaks: null, drag: null, dirty: false, partEnd: undefined};
const HV = {v: null, id: null, timer: 0};             // the rows' silent hover preview (one shared <video>)
let E = null;                                          // the elements of the panel, the player and the dock
let lastWidth = 0;
let ED = {clips: {}, starts: {}, removed: []};          // the user's edit decisions (video/edit_user.json)
let SEQ = [], SEQ_BY = new Map(), COVER = new Map();   // the edit as it plays: kept clips with their times, in points, speeds
let OVER = [];                                         // the b-roll track (2026-12-14, B2255): clips over the main track,
                                                       // each on its own times; the main track runs on under them
let PLAY = [], PLAY_BY = new Map();                    // what the player shows: each clip, or each piece of a clip Claude's cut shows in pieces
const UNDO = [], REDO = [];
const LEN = new Map();                                 // a clip's real length, once its file was opened
const SPEED_STEPS = [0.94, 1, 1.04, 1.1, 1.25, 1.5, 2];

const STATE = {video: 'Made', frame: 'Start frame only', planned: 'Not made yet'};
const FILTERS = [
  {id: 'all', label: 'All', test: () => true},
  {id: 'video', label: 'Made', test: s => s.state === 'video'},
  {id: 'frame', label: 'Start frame only', test: s => s.state === 'frame'},
  {id: 'planned', label: 'Not made yet', test: s => s.state === 'planned'},
  {id: 'change', label: 'Change shots', test: s => s.change},
  {id: 'blank', label: 'Blanks', test: s => !!s.blank || (s.parts || []).some(x => x.blank)},
  {id: 'notes', label: 'With notes', test: s => notesOf(s.id).length > 0},
  {id: 'edited', label: 'Edited', test: s => isEdited(s.id)},
];

export const isOn = () => { const s = section(); return !!(s && s.view === 'video'); };
const shots = () => (V.data ? V.data.shots : []);
const shot = id => shots()[V.byId.get(id)];
const dur = () => (V.data ? V.data.duration || 0 : 0);
const baseSpeed = () => (V.data && V.data.speed) || 1.04;
const range = () => (V.data && V.data.speedRange) || [0.94, 3];
const passes = s => (FILTERS.find(f => f.id === V.filter) || FILTERS[0]).test(s);
const notesOf = id => (V.data && V.data.notes ? V.data.notes.filter(n => n.clip === id) : []);
const isEdited = id => !!((ED.clips || {})[id] || (ED.starts || {})[id] !== undefined || (ED.removed || []).includes(id));
export function clock(sec, digits = 2) {
  const s = Math.max(0, Math.round((sec || 0) * 10 ** digits) / 10 ** digits);
  const m = Math.floor(s / 60), r = s - m * 60;
  return `${m}:${r.toFixed(digits).padStart(digits ? digits + 3 : 2, '0')}`;
}
const secs = s => `${s.toFixed(s < 10 ? 2 : 1)} s`;
const fx = x => `${(+x).toFixed(2).replace(/0$/, '')}x`;
function srcLen(s) { const m = s && s.video && s.video.mid; return (m && LEN.get(m)) || (s && s.srcLen) || 4; }

// ---------------------------------------------------------------- the edit as it plays (SEQ)
function recompute() {
  const d = V.data; if (!d) { SEQ = []; OVER = []; SEQ_BY = new Map(); COVER = new Map(); return; }
  const rm = new Set(ED.removed || []);
  const seq = d.shots.filter(s => !rm.has(s.id) && s.track !== 'broll').map(s => ({id: s.id, s, t0: (ED.starts || {})[s.id] !== undefined ? ED.starts[s.id] : s.t0}));
  seq.sort((a, b) => a.t0 - b.t0);
  if (seq.length) seq[0].t0 = 0;
  for (let i = 0; i < seq.length; i++) {
    const e = seq[i];
    e.i = i; e.t1 = i + 1 < seq.length ? seq[i + 1].t0 : d.duration;
    const c = (ED.clips || {})[e.id] || {};
    e.speed = c.speed || baseSpeed();
    e.len = srcLen(e.s);
    const need = (e.t1 - e.t0) * e.speed, maxIn = Math.max(0, e.len - need);
    e.maxIn = maxIn;
    e.srcIn = c.src_in !== undefined ? Math.min(Math.max(0, c.src_in), maxIn) : (e.s.change ? maxIn : 0);
    e.short = need > e.len + 0.02;                     // the clip runs out: it holds its last frame
    e.parts = pieces(e, c);
    if (e.parts) e.short = e.parts.some(x => !x.blank && (x.t1 - x.t0) * x.speed > x.len - x.srcIn + 0.02);
  }
  SEQ = seq;
  OVER = d.shots.filter(s => s.track === 'broll' && !rm.has(s.id)).map(s => {
    const c = (ED.clips || {})[s.id] || {}, p0 = (s.parts || [])[0] || {};
    const t0 = (ED.starts || {})[s.id] !== undefined ? ED.starts[s.id] : s.t0, span = Math.max(0.05, s.t1 - s.t0);
    const len = srcLen(s), speed = c.speed || p0.speed || baseSpeed(), maxIn = Math.max(0, len - span * speed);
    const dflt = p0.srcIn !== undefined ? p0.srcIn : (s.srcIn || 0);
    const srcIn = Math.min(Math.max(0, c.src_in !== undefined ? c.src_in : dflt), maxIn);
    return {id: s.id, s, t0, t1: t0 + span, speed, len, maxIn, srcIn, short: span * speed > len + 0.02, track: 'broll', i: -1, parts: null};
  }).sort((a, b) => a.t0 - b.t0);
  SEQ_BY = new Map([...seq.map(e => [e.id, e]), ...OVER.map(o => [o.id, o])]);
  PLAY = [];
  for (const e of seq) {
    if (e.parts) e.parts.forEach((x, k) => PLAY.push({...x, uid: `${e.id}#${k}`, e}));
    else PLAY.push({uid: e.id, e, t0: e.t0, t1: e.t1, srcIn: e.srcIn, speed: e.speed, scale: 1, len: e.len,
                    src: (e.s.video || {}).src || '', mid: (e.s.video || {}).mid || null});
  }
  if (OVER.length) {                                   // the picture: a b-roll where one lies, else the main track under it
    const cut = [];
    for (const u of PLAY) {
      let t = u.t0, n = 0;                             // each piece its own uid, so the buffer for the piece after a b-roll
      const piece = (a, b) => cut.push({...u, uid: n++ ? `${u.uid}~${n}` : u.uid, t0: a, t1: b, srcIn: u.srcIn + (a - u.t0) * u.speed});
      for (const o of OVER) {                          // is loaded ahead at that piece's own in point
        if (o.t1 <= u.t0 + 1e-4 || o.t0 >= u.t1 - 1e-4) continue;
        if (o.t0 > t + 1e-4) piece(t, o.t0);
        t = Math.max(t, Math.min(u.t1, o.t1));
      }
      if (u.t1 > t + 1e-4) piece(t, u.t1);
    }
    for (const o of OVER) cut.push({uid: o.id, e: o, t0: o.t0, t1: o.t1, srcIn: o.srcIn, speed: o.speed, scale: 1, len: o.len,
                                    src: (o.s.video || {}).src || '', mid: (o.s.video || {}).mid || null});
    PLAY = cut.sort((a, b) => a.t0 - b.t0);
  }
  PLAY.forEach((u, i) => { u.i = i; });
  PLAY_BY = new Map(PLAY.map(u => [u.uid, u]));
  COVER = new Map();
  for (const id of rm) { const s = shot(id); const e = s && seqAt(s.t0 + (s.t1 - s.t0) / 2); if (e) COVER.set(id, e.id); }
}
// Claude's cut can show a clip in pieces (DCT 1631: a long stretch = the action, then its end, 15% closer when frames
// repeat; or an earlier shot reused for the same words). The live edit plays those pieces exactly, until the user
// changes this clip's in point, speed or start: then it plays as one piece from the user's in point.
function pieces(e, c) {
  const ps = e.s.parts;
  if (!ps || !ps.length || c.src_in !== undefined || c.speed || (ED.starts || {})[e.id] !== undefined) return null;
  const out = ps.filter(x => x.t0 < e.t1 - 1e-3).map(x => ({t0: x.t0, t1: x.t1, srcIn: x.srcIn, speed: x.speed || e.speed,
    scale: x.scale || 1, mid: x.mid, src: x.src || '', from: x.from || null, blank: !!x.blank,
    len: (x.mid && LEN.get(x.mid)) || x.len || e.len}));
  if (!out.length) return null;
  out[0].t0 = e.t0;
  for (let k = 0; k < out.length; k++) out[k].t1 = k + 1 < out.length ? out[k + 1].t0 : e.t1;
  return out;
}
function piecesHtml(e, s) {
  const out = [];
  if (s.reuse) out.push(`<p class="vds-hint">Reuses ${esc(s.reuse)}'s clip for these words.</p>`);
  const ps = e.parts || [];
  const blanks = ps.filter(x => x.blank), vids = ps.filter(x => !x.blank);
  if (blanks.length) out.push(`<p class="vds-hint vds-blank">${blanks.map(x => `Blank ${clock(x.t0)} – ${clock(x.t1)} (${secs(x.t1 - x.t0)})`).join(' · ')}: ${vids.length ? 'the clip runs out before its words end' : 'no clip of its own here'}; nothing is shown there, to fill later.</p>`);
  if (vids.length > 1 || vids.some(x => x.from || x.scale !== 1)) {
    out.push(`<p class="vds-hint">Claude's cut shows it in ${vids.length} piece${vids.length === 1 ? '' : 's'}: ${vids.map(x => `${clock(x.t0)} from ${x.srcIn.toFixed(2)} s${x.from && x.from !== s.reuse ? ` of ${esc(x.from)}'s clip` : ''}${x.scale !== 1 ? ` (${Math.round((x.scale - 1) * 100)}% closer)` : ''}`).join(' · ')}. Changing its in point, speed or start plays it as one piece.</p>`);
  }
  return out.join('');
}
function blankMarks(e) {                                       // the blank stretches of a clip's slot, hatched on the timeline
  const ps = (e.parts || []).filter(x => x.blank), w = e.t1 - e.t0;
  if (!ps.length || w <= 0 || ps.length === e.parts.length) return '';
  return ps.map(x => `<i class="vcbl" style="left:${((x.t0 - e.t0) / w * 100).toFixed(3)}%;width:${((x.t1 - x.t0) / w * 100).toFixed(3)}%" title="Blank ${secs(x.t1 - x.t0)}: to fill later"></i>`).join('');
}
const ideaOf = s => (s.blank ? `Blank in this cut, to fill later. Before: ${s.idea}` : s.idea);
function unitAt(t) {
  const a = PLAY; if (!a.length) return null;
  let lo = 0, hi = a.length - 1;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (a[m].t0 <= t + 1e-4) lo = m; else hi = m - 1; }
  return a[lo];
}
function seqAt(t) {
  const a = SEQ; if (!a.length) return null;
  let lo = 0, hi = a.length - 1;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (a[m].t0 <= t + 1e-4) lo = m; else hi = m - 1; }
  return a[lo];
}
function wordAt(t) {
  const w = V.data ? V.data.words : []; let lo = 0, hi = w.length - 1, best = -1;
  while (lo <= hi) { const m = (lo + hi) >> 1; if (w[m].t0 <= t) { best = m; lo = m + 1; } else hi = m - 1; }
  if (best >= 0 && t > w[best].t1 + 0.3) return -1;
  return best;
}
const lineOf = s => { const L = V.data ? V.data.lines : []; if (s.w0 === null || s.w0 === undefined) return null; return L.find(l => l.w0 !== undefined && s.w0 >= l.w0 && s.w0 <= l.w1) || null; };

// ---------------------------------------------------------------- data, saving, undo
async function load(force) {
  if (V.loading) return;
  V.loading = true;
  try {
    const d = await api(`/api/kits/${SLUG()}/video${V.rev && !force ? `?since=${encodeURIComponent(V.rev)}` : ''}`);
    if (d.same) return;
    const keepCur = V.cur;
    V.data = d; V.rev = d.rev;
    if (!d.notes) { d.notes = LS.get(`kit:vd.notes:${S.slug}`, []); V.offline.notes = true; }
    V.byId = new Map(d.shots.map((s, i) => [s.id, i]));
    if (!keepCur || !V.byId.has(keepCur)) V.cur = d.shots.length ? d.shots[0].id : null;
    const local = LS.get(`kit:vd.edits:${S.slug}`, null);
    if (!P.dirty) ED = normEdits(d.edits && Object.keys(d.edits).length ? d.edits : local);
    if (!d.edits && local) V.offline.edits = true;
    if (P.mode === 'cut' && !d.cut) P.mode = 'edit';
    recompute();
    if (E) { setSource(); tlBuild(); renderSide(); }
    UI.renderChrome(); UI.renderAbove(); UI.relayout();
    syncLocal(d, local);
  } catch (e) {
    UI.toast(`The Final edit could not load: ${e.message}`, 'bad');
  } finally { V.loading = false; }
}
// notes and edits kept in this browser while FlowPilot could not save them yet go to the kit as soon as it can
let syncing = false;
async function syncLocal(d, local) {
  if (syncing) return;
  const lnotes = LS.get(`kit:vd.notes:${S.slug}`, []);
  const serverNotes = Array.isArray(d.notes) && !V.offline.notes;
  const serverEdits = d.edits !== undefined && d.edits !== null;
  const hasLocalEdits = local && ((Object.keys(local.clips || {}).length) || Object.keys(local.starts || {}).length || (local.removed || []).length);
  if (!(serverNotes && lnotes.length) && !(serverEdits && hasLocalEdits && !Object.keys(d.edits).length)) return;
  syncing = true;
  try {
    if (serverNotes && lnotes.length) {
      for (const n of lnotes) await api(`/api/kits/${SLUG()}/video/notes`, {method: 'POST', body: {action: 'add', clip: n.clip, text: n.text, t: n.t, tc: n.tc}});
      LS.set(`kit:vd.notes:${S.slug}`, []);
    }
    if (serverEdits && hasLocalEdits && !Object.keys(d.edits).length) {
      await api(`/api/kits/${SLUG()}/video/edits`, {method: 'POST', body: {edits: local}});
      LS.set(`kit:vd.edits:${S.slug}`, null);
    }
    UI.toast('Your notes and edits from before are saved in the kit now.', 'ok');
    V.offline = {notes: false, edits: false};
    setTimeout(() => load(true), 50);
  } catch (e) { /* the next load tries again */ } finally { syncing = false; }
}
const normEdits = e => ({clips: {...((e && e.clips) || {})}, starts: {...((e && e.starts) || {})}, removed: [...((e && e.removed) || [])]});
export async function poll() { if (!V.polling && !P.drag) { V.polling = true; try { await load(false); } finally { V.polling = false; } } }
export const counts = () => (V.data ? V.data.counts : null);

const snapshot = () => JSON.stringify(ED);
function commit(label, before) {
  UNDO.push({ed: before, label}); if (UNDO.length > 60) UNDO.shift();
  REDO.length = 0;
  saveEdits(label);
}
function undo(redo = false) {
  const from = redo ? REDO : UNDO, to = redo ? UNDO : REDO;
  const step = from.pop(); if (!step) { UI.toast(redo ? 'Nothing to redo.' : 'Nothing to undo.'); return; }
  to.push({ed: snapshot(), label: step.label});
  ED = normEdits(JSON.parse(step.ed));
  saveEdits(`${redo ? 'Redone' : 'Undone'}: ${step.label}`);
}
let saveTimer = 0;
function saveEdits(label) {
  recompute(); afterEdit();
  if (label) UI.toast(label);
  P.dirty = true;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(async () => {
    try {
      const r = await api(`/api/kits/${SLUG()}/video/edits`, {method: 'POST', body: {edits: ED}});
      V.offline.edits = false; LS.set(`kit:vd.edits:${S.slug}`, null);
      if (r.rev) V.rev = r.rev;
    } catch (e) {
      LS.set(`kit:vd.edits:${S.slug}`, ED);
      if (!V.offline.edits) UI.toast('Saved in this browser for now: FlowPilot saves edits to the kit after its next restart.', 'warn');
      V.offline.edits = true;
    } finally { P.dirty = false; }
  }, 350);
}
function afterEdit() {
  if (!E) return;
  tlBuild(); renderSide(); refreshCards();
  if (P.mode === 'edit') showAt(now(), isPlaying(), true);
  renderBar(); UI.renderAbove();
}
function refreshCards(ids) {
  if (!UI.list) return;
  for (const s of shots()) if (!ids || ids.includes(s.id)) UI.list.refresh(`vd:s:${s.id}`);
}

async function noteAction(body) {
  try {
    const r = await api(`/api/kits/${SLUG()}/video/notes`, {method: 'POST', body});
    V.data.notes = r.notes; V.offline.notes = false;
    if (r.rev) V.rev = r.rev;
  } catch (e) {
    if (/no b-roll|404|not found|method not allowed|405/i.test(e.message) || V.offline.notes) {
      // FlowPilot not restarted yet: the notes stay in this browser until it can save them
      let list = V.data.notes || [];
      if (body.action === 'add') list.push({id: `n${Date.now()}`, clip: body.clip, text: body.text, t: body.t, tc: body.tc, at: new Date().toISOString().slice(0, 19), status: 'new', by: 'you'});
      else if (body.action === 'remove') list = list.filter(x => x.id !== body.id);
      else { const n = list.find(x => x.id === body.id); if (n && body.action === 'done') n.status = body.done === false ? 'new' : 'done'; if (n && body.action === 'edit') n.text = body.text; }
      V.data.notes = list;
      LS.set(`kit:vd.notes:${S.slug}`, list);
      if (!V.offline.notes) UI.toast('Note kept in this browser for now: FlowPilot saves notes to the kit after its next restart.', 'warn');
      V.offline.notes = true;
    } else { UI.toast(`Not saved: ${e.message}`, 'bad'); return false; }
  }
  refreshCards(body.clip ? [body.clip] : undefined);
  renderSide(); tlPins(); renderBar(); UI.renderAbove();
  return true;
}

// ---------------------------------------------------------------- the list: sections, script lines, one clip per row
function lineRowHeight(text) {
  const w = Math.max(320, (lastWidth || 900) - 150);
  const cpl = Math.max(30, Math.floor(w / 9.4));
  return 30 + 26 * Math.ceil(text.length / cpl);
}
const SHOT_H = 220;
export function rows() {
  lastWidth = UI.list ? UI.list.host.clientWidth : lastWidth;
  const d = V.data;
  if (!d) return [{id: 'vd:wait', kind: 'vdempty', h: 140}];
  const q = (S.query || '').trim().toLowerCase();
  const out = [];
  let lastSec = null, lastLine = null;
  const want = d.shots.filter(s => passes(s) && (!q || s.id.toLowerCase() === q || (s.words || '').toLowerCase().includes(q) || (s.idea || '').toLowerCase().includes(q)
    || notesOf(s.id).some(n => n.text.toLowerCase().includes(q))));
  for (const s of want) {
    if (s.section !== lastSec) {
      lastSec = s.section; lastLine = null;
      const sec = d.sections.find(x => x.id === s.section) || {id: s.section, label: s.section || ''};
      out.push({id: `vd:sec:${sec.id}:${out.length}`, kind: 'vdsec', sec, h: sec.read ? 76 : 56});
    }
    const ln = lineOf(s);
    if (ln && ln.n !== lastLine) { lastLine = ln.n; out.push({id: `vd:ln:${ln.n}`, kind: 'vdline', ln, h: lineRowHeight(ln.text)}); }
    out.push({id: `vd:s:${s.id}`, kind: 'vdshot', sid: s.id, h: SHOT_H});
  }
  if (!want.length) out.push({id: 'vd:none', kind: 'vdempty', h: 120});
  else out.push({id: 'vd:end', kind: 'vdend', h: 90});
  V.rowsOf = want.map(s => s.id);
  return out;
}
export function render(r) {
  if (r.kind === 'vdsec') return secHtml(r.sec);
  if (r.kind === 'vdline') return lineHtml(r.ln);
  if (r.kind === 'vdshot') return shotHtml(r.sid);
  if (r.kind === 'vdend') return `<div class="vd-end muted">${V.data ? `${V.data.counts.shots} clips · ${clock(dur(), 1)}${V.data.timing === 'vo' ? ' on the voice-over' : ' on their planned seconds'}` : ''}</div>`;
  if (r.id === 'vd:none') {
    const d = V.data;
    if (d && !d.shots.length) return `<div class="ss-note">${icon('info')} <div><b>Final edit was not completed here.</b>${d.statusNote ? ` ${esc(d.statusNote)}` : ' This kit has no clips assembled on the Final edit timeline.'}${d.externalCut ? `<div class="muted small">External file: ${esc(d.externalCut)}</div>` : ''}</div></div>`;
    return `<div class="emptyv">No clip is “${esc((FILTERS.find(f => f.id === V.filter) || {}).label || V.filter)}”${S.query ? ` with “${esc(S.query)}”` : ''}. <button class="btn sm" data-vdf="all">Show all</button></div>`;
  }
  return `<div class="emptyv muted">Loading the final edit…</div>`;
}
function secHtml(sec) {
  const n = (sec.shots || []).length;
  return `<div class="vd-sec"><div class="vd-sec-h"><h3>${esc(sec.label || sec.id || '')}</h3><span class="vd-sec-t">${clock(sec.t0, 1)} – ${clock(sec.t1, 1)} · ${n} clip${n === 1 ? '' : 's'}</span></div>${sec.read ? `<p class="vd-sec-r">${esc(sec.read)}</p>` : ''}</div>`;
}
function lineHtml(ln) {
  return `<div class="vd-line" data-vdline="${ln.n}"><span class="vd-ln" title="Line ${ln.n} of the script">${ln.n}</span><p>${esc(ln.text)}</p>${ln.t0 !== undefined ? `<span class="vd-lt">${clock(ln.t0, 1)}</span>` : ''}</div>`;
}
function wordsHtml(s) {
  const d = V.data;
  if (d.timing === 'vo' && s.w0 !== null && s.w0 !== undefined && d.words.length) {
    let h = '';
    for (let i = s.w0; i <= s.w1 && i < d.words.length; i++) h += `<span class="w" data-wi="${i}">${esc(d.words[i].w)}</span> `;
    return h;
  }
  return esc(s.words || '');
}
function picHtml(s) {
  const src = s.video ? s.video.thumb : s.frame ? s.frame.thumb : '';
  const e = SEQ_BY.get(s.id);
  const tag = s.state === 'video' ? '' : `<span class="vd-pic-tag">${icon(s.state === 'frame' ? 'image' : 'hourglass-medium')}${s.state === 'frame' ? 'Start frame' : 'Not made'}</span>`;
  return `<div class="vd-pic st-${s.state}" data-vdpic="${esc(s.id)}" title="Click: play from this clip${s.video && V.hover ? ' · hover: the clip, silent' : ''}">
    ${src ? `<img src="${esc(src)}" alt="" loading="lazy" decoding="async">` : `<span class="vd-pic-words">${esc(s.words || '')}</span>`}
    ${tag}<span class="vd-pic-d">${e ? secs(e.t1 - e.t0) : 'not used'}</span></div>`;
}
function editChips(id) {
  const e = SEQ_BY.get(id), c = (ED.clips || {})[id] || {}, out = [];
  if (!e) return '';
  if (c.speed && Math.abs(c.speed - baseSpeed()) > 0.001) out.push(`<span class="vd-ed" title="Your speed for this clip">${fx(c.speed)}</span>`);
  if (c.src_in !== undefined) out.push(`<span class="vd-ed" title="The part of the clip shown starts here">from ${e.srcIn.toFixed(2)} s</span>`);
  if ((ED.starts || {})[id] !== undefined) out.push(`<span class="vd-ed" title="You moved where this clip starts">starts ${clock(e.t0)}</span>`);
  const covers = [...COVER].filter(([, by]) => by === id).map(([k]) => k);
  if (covers.length) out.push(`<span class="vd-ed" title="This clip runs over them; they are not used">covers ${covers.map(esc).join(', ')}</span>`);
  if (e.short) out.push(`<span class="vd-ed warn" title="The clip runs out before its slot ends: its last frame holds">runs out ${secs((e.t1 - e.t0) * e.speed - e.len)}</span>`);
  return out.join('');
}
function shotHtml(sid) {
  const s = shot(sid); if (!s) return '';
  const e = SEQ_BY.get(sid);
  const live = P.shot === sid;
  const tags = [];
  if (s.change) tags.push(`<span class="vd-tag" title="A change shot: made from a start frame and an end frame; the edit shows the end of its clip">${icon('frame-corners')}Start → end</span>`);
  if (s.split) tags.push(`<span class="vd-tag" title="Before and after side by side, with ${esc(s.partner || '')}">${icon('columns')}Split ${s.split === 'left' ? 'left' : 'right'}</span>`);
  if (s.track === 'broll') tags.push(`<span class="vd-tag" title="On the b-roll track, over the main video">${icon('film-strip')}B-roll</span>`);
  const ns = notesOf(sid), open = ns.filter(n => n.status !== 'done');
  const noteLine = ns.length ? `<p class="vd-note1" title="${esc(ns.map(n => n.text).join('\n'))}">${icon('chat-circle-text')}<span>${esc(ns[ns.length - 1].text)}</span>${ns.length > 1 ? `<b>+${ns.length - 1}</b>` : ''}</p>` : '';
  const timing = e ? `${clock(e.t0)} – ${clock(e.t1)}` : `not used · covered by ${esc(COVER.get(sid) || 'a neighbour')}`;
  return `<div class="vd-shot st-${s.state}${V.cur === sid ? ' cur' : ''}${live ? ' vlive' : ''}${e ? '' : ' gone'}" data-vdshot="${esc(sid)}">
    ${picHtml(s)}
    <div class="vd-body">
      <div class="vd-head"><b class="vd-id">${esc(sid)}</b><span class="vd-time" title="Where it sits on the voice-over">${timing}</span>
        <span class="vd-chip st-${s.state}">${STATE[s.state]}</span>${tags.join('')}${editChips(sid)}<span class="grow"></span>
        ${e ? '' : `<button class="btn sm" data-vdback="${esc(sid)}" title="Use this clip again">Bring back</button>`}
        <button class="vd-nb${open.length ? ' has' : ''}" data-vdnote="${esc(sid)}" title="Write a revision note for this clip (N while it plays)">${icon('chat-circle-text')}${ns.length ? `<span>${ns.length}</span>` : 'Note'}</button></div>
      <p class="vd-words${live ? ' speak' : ''}">${wordsHtml(s)}</p>
      ${s.idea ? `<p class="vd-idea">${esc(ideaOf(s))}</p>` : ''}${noteLine}
    </div></div>`;
}

// ---------------------------------------------------------------- the bar above the list and the head of the tab
export function renderBar() {
  const bar = $('#vdbar'); if (!bar) return;
  bar.hidden = !isOn();
  if (!isOn()) return;
  const d = V.data, c = d ? d.counts : {};
  const n = f => !d ? 0 : f.id === 'all' ? c.shots : f.id === 'change' ? c.change : f.id === 'notes' ? new Set((d.notes || []).map(x => x.clip)).size : f.id === 'edited' ? d.shots.filter(s => isEdited(s.id)).length : f.id === 'blank' ? d.shots.filter(f.test).length : c[f.id] || 0;
  const chips = FILTERS.map(f => { const k = n(f); return (f.id === 'notes' || f.id === 'edited' || f.id === 'blank') && !k && V.filter !== f.id ? '' : `<button class="chip${V.filter === f.id ? ' on' : ''}" data-vdf="${f.id}" aria-pressed="${V.filter === f.id}">${esc(f.label)}<span class="cn">${k}</span></button>`; }).join('');
  const tog = (k, label, tip) => `<button class="chip${V[k] ? ' on' : ''}" data-vdtog="${k}" aria-pressed="${V[k]}" title="${esc(tip)}">${icon(V[k] ? 'check-circle' : 'circle')}${esc(label)}</button>`;
  const h = `<div class="ss-filters">${chips}</div><span class="grow"></span>${tog('follow', 'Follow', 'The list follows the video while it plays')}${tog('hover', 'Hover preview', 'Hovering a picture plays its clip, silent')}`;
  if (bar.dataset.h !== h) { bar.innerHTML = h; bar.dataset.h = h; }
}
export function headHtml() {
  const d = V.data;
  if (!d) return `<div class="sechead"><h2>${icon('film-strip')}Final edit</h2><p class="muted">Loading…</p></div>`;
  const c = d.counts, v = d.voice || {}, p = d.pauses || {};
  const made = !c.shots ? 'no clips on the final-edit timeline' : c.video === c.shots ? `all ${c.shots} clips made` : `${c.video} of ${c.shots} clips made${c.frame ? `, ${c.frame} start frame${c.frame === 1 ? '' : 's'} only` : ''}${c.planned ? `, ${c.planned} not made yet` : ''}`;
  const timing = d.timing === 'vo'
    ? `on the voice-over${v.name ? ` (${esc(v.provider || 'ElevenLabs')}: ${esc(v.name.split(' - ')[0])})` : ''}`
    : 'on their planned seconds (no voice-over yet)';
  const nEd = d.shots.filter(s => isEdited(s.id)).length, nNotes = (d.notes || []).filter(n => n.status !== 'done').length;
  const tiles = [
    [clock(dur(), 1), d.timing === 'vo' ? 'the edit, with the voice-over' : 'planned length'],
    [`${SEQ.length + OVER.length}/${c.shots}`, 'clips used'],
    [String(nEd), nEd === 1 ? 'clip you edited' : 'clips you edited'],
    [String(nNotes), nNotes === 1 ? 'note for Claude' : 'notes for Claude'],
  ];
  if (p.before) tiles.push([`${p.before.toFixed(1)} → ${p.after.toFixed(1)} s`, `voice-over tightened, ${p.cut} pauses cut`]);
  const off = V.offline.notes || V.offline.edits ? `<p class="vd-warn">${icon('warning')}Your notes and edits are kept in this browser until FlowPilot restarts with the Final edit saving; nothing is lost.</p>` : '';
  const notHere = (d.notCompletedHere || d.statusNote) && !d.cut ? `<p class="vd-warn">${icon('warning')}<span><b>Not completed here:</b> ${esc(d.statusNote || 'Final edit was not completed in FlowPilot for this project.')}${d.externalCut ? ` <span class="muted">(${esc(d.externalCut)})</span>` : ''}</span></p>` : '';
  const stale = d.cut && nEd ? `<p class="vd-sub">The live edit shows your changes at once; the rendered cut is the last one Claude made (ask Claude to render again).</p>` : '';
  return `<div class="sechead vd-headx"><h2>${icon('film-strip')}Final edit</h2>
    <p>The whole ad ${timing}: ${made}. Each line of the script, then the clips that carry its words. Click a card to see everything about the clip and to edit it; the note button keeps a revision for Claude.</p>${notHere}${off}
    <div class="vd-tiles">${tiles.map(([b, s]) => `<div class="vd-tile"><b>${esc(b)}</b><span>${esc(s)}</span></div>`).join('')}</div>${stale}</div>`;
}

// ---------------------------------------------------------------- the panel, the player and the dock
function build() {
  if (E) return;
  const side = document.createElement('aside');
  side.id = 'vdside'; side.className = 'vds'; side.hidden = true; side.setAttribute('aria-label', 'The clip');
  $('#app').insertBefore(side, $('#insp'));
  const box = document.createElement('div');
  box.id = 'vdinsp'; box.className = 'vdi'; box.hidden = true;
  box.innerHTML = `<div class="vdi-stage">
      <video class="vdi-v vdi-cut" playsinline preload="auto" disablepictureinpicture></video>
      <video class="vdi-v vdi-b" playsinline preload="auto" muted disablepictureinpicture></video>
      <video class="vdi-v vdi-b" playsinline preload="auto" muted disablepictureinpicture></video>
      <div class="vdi-split" hidden><video playsinline muted preload="auto" class="bw"></video><video playsinline muted preload="auto" class="co"></video><i></i></div>
      <img class="vdi-still" alt="" hidden>
      <div class="vdi-plan" hidden></div>
    </div>
    <div class="vdi-cap"><span class="vdi-id"></span><span class="vdi-words"></span></div>
    <div class="vdi-ctl">
      <button class="ibtn" data-vdi="play" title="Play / pause (Space)">${icon('play-fill')}</button>
      <span class="vdi-time"><b>0:00.00</b><span class="muted"> / 0:00.00</span></span><span class="grow"></span>
      <button class="ibtn" data-vdi="prev" title="The clip before (↑)">${icon('caret-left')}</button><button class="ibtn" data-vdi="next" title="The next clip (↓)">${icon('caret-right')}</button>
      <button class="ibtn vdi-mute" data-vdi="mute" title="Sound on / off (M)"></button>
      <button class="ibtn" data-vdi="full" title="Full screen (F)">${icon('arrows-out')}</button>
    </div>
    <div class="vdi-ctl2"><span class="vdi-modes" role="group" aria-label="What plays"><button class="chip" data-vdmode="edit" title="Every clip at its in point and speed over the voice-over: your changes show at once">Live edit</button><button class="chip" data-vdmode="cut" title="The last cut Claude rendered (the file)">Rendered cut</button></span><span class="grow"></span><button class="chip vdi-speed" data-vdi="speed" title="Playback speed of the player (not the clip's own)">1x</button></div>
    <audio class="vdi-a" preload="auto"></audio>`;
  $('#insp').appendChild(box);
  const dock = document.createElement('div');
  dock.className = 'vdt'; dock.hidden = true;
  dock.innerHTML = `<div class="vdt-grip" title="Drag to make the timeline taller or shorter"></div>
    <div class="vdt-bar"><span class="muted small vdt-info"></span><span class="grow"></span>
      <span class="vdt-modes" role="group" aria-label="The clips show"><button class="chip" data-vdtl="pics" title="The clips as pictures (W)">Pictures</button><button class="chip" data-vdtl="words" title="The words said in each clip (W)">Words</button></span>
      <span class="vdt-sep"></span>
      <button class="ibtn sm" data-vdi="undo" title="Undo (Ctrl+Z)">${icon('arrow-counter-clockwise')}</button><button class="ibtn sm" data-vdi="redo" title="Redo (Ctrl+Shift+Z)">${icon('arrow-clockwise')}</button>
      <span class="vdt-sep"></span>
      <button class="ibtn sm" data-vdi="zout" title="Zoom out (−)">−</button><button class="chip" data-vdi="fit" title="The whole video (0)">Fit</button><button class="ibtn sm" data-vdi="zin" title="Zoom in (+)">+</button></div>
    <div class="vdt-body">
      <div class="vdt-labels"><span class="lb-r"></span><span class="lb-s">Script</span><span class="lb-b">${icon('film-strip')}B-rolls</span><span class="lb-c">${icon('film-strip')}<em>Clips</em></span><span class="lb-a">${icon('waveform')}Voice-over</span><span class="lb-w">Words</span></div>
      <div class="vdt-scroll"><div class="vdt-content">
        <div class="vdt-ruler"></div><div class="vdt-script"></div><div class="vdt-brolls"><div class="vdt-bblocks"></div></div><div class="vdt-clips"><div class="vdt-blocks"></div><div class="vdt-pins"></div></div>
        <div class="vdt-wavebox"><canvas class="vdt-wave"></canvas></div><div class="vdt-words"></div>
        <div class="vdt-head"><i></i><span class="vdt-hl"></span></div><div class="vdt-ghost" hidden><i></i><span></span></div>
      </div></div>
    </div>`;
  $('#ssdock').appendChild(dock);
  const q = s => box.querySelector(s) || dock.querySelector(s);
  const bufs = [...box.querySelectorAll('.vdi-b')];
  E = {side, box, dock, stage: q('.vdi-stage'), cut: q('.vdi-cut'), bufs, buf: bufs.map(() => ({id: null, src: '', ready: false})), active: -1,
       split: q('.vdi-split'), sl: q('.vdi-split .bw'), sr: q('.vdi-split .co'), splitId: null,
       a: q('.vdi-a'), still: q('.vdi-still'), plan: q('.vdi-plan'),
       cap: q('.vdi-cap'), capId: q('.vdi-id'), capW: q('.vdi-words'), ctl: q('.vdi-ctl'), ctl2: q('.vdi-ctl2'), play: q('[data-vdi="play"]'), time: q('.vdi-time b'),
       total: q('.vdi-time .muted'), speed: q('.vdi-speed'), mute: q('.vdi-mute'), info: q('.vdt-info'),
       grip: q('.vdt-grip'), scroll: q('.vdt-scroll'), content: q('.vdt-content'), ruler: q('.vdt-ruler'), script: q('.vdt-script'),
       clips: q('.vdt-blocks'), brolls: q('.vdt-bblocks'), lbC: q('.lb-c em'), pins: q('.vdt-pins'), wavebox: q('.vdt-wavebox'), wave: q('.vdt-wave'), words: q('.vdt-words'), head: q('.vdt-head'), hl: q('.vdt-hl'),
       ghost: q('.vdt-ghost'), sv: null};
  dock.style.height = `${P.h}px`;
  for (const m of [E.cut, E.a]) {
    m.addEventListener('play', () => { if (clock_() === m) { P.playing = true; E.play.innerHTML = icon('pause'); startTick(); } });
    m.addEventListener('pause', () => { if (clock_() === m) { P.playing = false; E.play.innerHTML = icon('play-fill'); for (const b of E.bufs) b.pause(); E.sl.pause(); E.sr.pause(); tick(); } });
    m.addEventListener('seeked', () => tick());
    m.addEventListener('ended', () => { if (clock_() === m) { P.playing = false; E.play.innerHTML = icon('play-fill'); } });
  }
  E.bufs.forEach((b, i) => b.addEventListener('loadeddata', () => { E.buf[i].ready = true; if (P.mode === 'edit') showAt(now(), isPlaying(), true); }));
  E.cut.addEventListener('click', () => togglePlay());
  for (const b of E.bufs) b.addEventListener('click', () => togglePlay());
  E.split.addEventListener('click', () => togglePlay());
  E.still.addEventListener('click', () => togglePlay());
  E.cut.addEventListener('error', () => { if (P.mode === 'cut' && E.cut.getAttribute('src')) UI.toast('The cut could not be played in the player.', 'bad'); });
  side.addEventListener('click', onSideClick);
  side.addEventListener('input', onSideInput);
  side.addEventListener('keydown', onSideKey);
  box.addEventListener('click', onCtl);
  dock.addEventListener('click', onCtl);
  E.scroll.addEventListener('scroll', () => tlWindow(), {passive: true});
  E.scroll.addEventListener('wheel', onWheel, {passive: false});
  E.content.addEventListener('pointerdown', onScrubStart);
  E.grip.addEventListener('pointerdown', onGrip);
  new ResizeObserver(() => { if (!E.dock.hidden) { tlZoom(); sizeView(); } }).observe(E.scroll);
  addEventListener('resize', () => { if (isOn()) sizeView(); });
  setMute(P.muted);
}
function show(on) {
  if (!E) return;
  E.box.hidden = !on; E.dock.hidden = !on; E.side.hidden = !on;
  const sd = $('#ssdock');                       // the dock row is shared with the Scenes tab: its timeline hides here
  sd.classList.toggle('vd', on);
  if (on) sd.hidden = false; else if (!document.documentElement.classList.contains('ss-mode')) sd.hidden = true;
  document.documentElement.classList.toggle('vd-mode', on);
  if (on) requestAnimationFrame(() => { sizeView(); tlZoom(); });
}
// the player is exactly 9:16: its width follows the height left for it, the rest of the window is the UI's
function sizeView() {
  if (!E) return;
  const h = innerHeight - (E.dock.offsetHeight || P.h) - (E.cap.offsetHeight || 54) - (E.ctl.offsetHeight || 44) - (E.ctl2.offsetHeight || 38);
  document.documentElement.style.setProperty('--vd-view-w', `${Math.max(220, Math.floor(h * 9 / 16))}px`);
}

// one clock: the live edit runs on the voice-over (the clips follow it), the rendered cut on its own video; with no
// voice-over a timer runs over the planned seconds
const hasVO = () => !!(V.data && V.data.voice && V.data.voice.tight && V.data.timing === 'vo');
const clock_ = () => (!E ? null : P.mode === 'cut' ? E.cut : hasVO() ? E.a : null);
function now() { const c = clock_(); return c ? c.currentTime : P.t; }
function setSource() {
  if (!E || !V.data) return;
  const d = V.data;
  E.total.textContent = ` / ${clock(dur())}`;
  E.box.querySelectorAll('[data-vdmode]').forEach(b => { b.classList.toggle('on', b.dataset.vdmode === P.mode); b.disabled = b.dataset.vdmode === 'cut' && !d.cut; });
  if (P.mode === 'cut' && d.cut) {
    if (E.cut.getAttribute('src') !== d.cut.url) E.cut.src = d.cut.url;
    E.cut.muted = P.muted; E.cut.hidden = false;
    for (const b of E.bufs) { b.pause(); b.hidden = true; }
    E.split.hidden = true; E.still.hidden = true; E.plan.hidden = true;
    E.a.pause();
  } else {
    E.cut.pause(); E.cut.hidden = true;
    const tight = d.voice && d.voice.tight;
    if (tight && hasVO()) { const u = `/api/kits/${SLUG()}/video/f/${tight.split('/').map(encodeURIComponent).join('/')}`; if (E.a.getAttribute('src') !== u) E.a.src = u; E.a.muted = P.muted; }
    showAt(now(), false, true);
  }
}
function setMode(m) {
  if (m === P.mode || (m === 'cut' && !(V.data && V.data.cut))) return;
  const t = now(), was = isPlaying();
  const c = clock_(); if (c) c.pause(); P.playing = false;
  P.mode = m; LS.set('kit:vd.mode', m);
  setSource();
  seek(t, was);
}

// ---------------------------------------------------------------- the live edit: two buffers, the clip after this one ready
const expected = (e, t) => e.srcIn + Math.max(0, t - e.t0) * e.speed;
const bufFor = id => E.buf.findIndex(b => b.id === id);
function loadBuf(i, u) {                                     // u: a unit of PLAY (a clip, or one piece of it)
  const b = E.buf[i], el = E.bufs[i], src = u.src || '';
  if (b.id === u.uid && b.src === src) return;
  b.id = u.uid; b.src = src; b.ready = false;
  el.src = src;
  el.style.transform = u.scale && u.scale !== 1 ? `scale(${u.scale})` : '';
  el.addEventListener('loadedmetadata', () => { if (isFinite(el.duration) && u.mid) LEN.set(u.mid, el.duration); const un = PLAY_BY.get(u.uid) || u; try { el.currentTime = un.srcIn; } catch (er) { /* fine */ } }, {once: true});
}
function pairOf(e) {
  const s = e.s; if (!s.split || !s.partner) return null;
  const o = SEQ_BY.get(s.partner); if (!o) return null;
  return s.split === 'left' ? [e, o] : [o, e];
}
function showAt(t, playing, force) {
  if (!E || !V.data || P.mode === 'cut') return;
  const u0 = unitAt(t), e = (u0 && u0.t1 > t - 1e-4 ? u0.e : null) || seqAt(t);
  if (!e) {
    for (const b of E.bufs) { b.pause(); b.hidden = true; }
    E.split.hidden = true; E.still.hidden = true; E.plan.hidden = false;
    E.plan.innerHTML = `<b>Final edit</b><p>${esc(V.data.statusNote || 'Not completed here.')}</p>`;
    return;
  }
  const pair = pairOf(e);
  if (pair && pair[0].s.video && pair[1].s.video) {               // before | after: two clips side by side
    E.split.hidden = false; E.still.hidden = true; E.plan.hidden = true;
    for (const b of E.bufs) { b.pause(); b.hidden = true; }
    E.active = -1;
    const [L, R] = pair;
    if (E.splitId !== L.id) { E.splitId = L.id; E.sl.src = L.s.video.src; E.sr.src = R.s.video.src; }
    for (const [el, x] of [[E.sl, L], [E.sr, R]]) {
      el.playbackRate = x.speed;
      const want = x.srcIn + Math.max(0, t - L.t0) * x.speed;
      if (force || !playing || Math.abs(el.currentTime - want) > 0.15) { try { el.currentTime = want; } catch (er) { /* not ready */ } }
      if (playing && el.paused) el.play().catch(() => {});
      if (!playing && !el.paused) el.pause();
    }
    preloadAfter(lastUnit(pair[1]));
    return;
  }
  E.split.hidden = true; E.sl.pause(); E.sr.pause();
  if (!e.s.video) {
    for (const b of E.bufs) { b.pause(); b.hidden = true; }
    E.active = -1;
    if (e.s.frame) { E.plan.hidden = true; E.still.hidden = false; if (E.still.getAttribute('src') !== e.s.frame.src) E.still.src = e.s.frame.src; }
    else if (e.s.blank) { E.still.hidden = true; E.plan.hidden = false; E.plan.innerHTML = `<b>${esc(e.id)}</b><p>Blank</p><span class="muted">${secs(e.t1 - e.t0)} with nothing on screen, to fill later</span>`; }
    else { E.still.hidden = true; E.plan.hidden = false; E.plan.innerHTML = `<b>${esc(e.id)}</b><p>${esc(e.s.words || '')}</p><span class="muted">${esc(e.s.idea || 'Not made yet')}</span>`; }
    preloadAfter(lastUnit(e));
    return;
  }
  E.still.hidden = true; E.plan.hidden = true;
  let u = unitAt(t);
  if (!u || u.e !== e) u = PLAY_BY.get(e.id) || PLAY_BY.get(`${e.id}#0`);
  if (!u) return;
  if (u.blank) {                                              // left blank on purpose: black, to be filled later
    for (const b of E.bufs) { b.pause(); b.hidden = true; }
    E.active = -1; E.still.hidden = true; E.plan.hidden = false;
    const html = `<b>${esc(e.id)}</b><p>Blank</p><span class="muted">${secs(u.t1 - u.t0)} with nothing on screen, to fill later</span>`;
    if (E.plan.dataset.blank !== u.uid) { E.plan.innerHTML = html; E.plan.dataset.blank = u.uid; }
    preloadAfter(u);
    return;
  }
  E.plan.dataset.blank = '';
  let i = bufFor(u.uid);
  if (i < 0) { i = E.active === 0 ? 1 : 0; loadBuf(i, u); }
  const el = E.bufs[i], b = E.buf[i];
  if (b.ready) {
    if (E.active !== i) {                                     // the cut: the other buffer already shows this clip's first frame
      if (E.active >= 0) { E.bufs[E.active].pause(); E.bufs[E.active].hidden = true; }
      E.active = i;
    }
    el.hidden = false;
    el.playbackRate = u.speed;
    const len = LEN.get(u.mid) || u.len;
    const want = Math.min(expected(u, t), Math.max(0, len - 0.04));
    if (force || !playing || Math.abs(el.currentTime - want) > 0.15) { try { el.currentTime = want; } catch (er) { /* fine */ } }
    const ranOut = expected(u, t) >= len - 0.05;
    if (playing && el.paused && !ranOut) el.play().catch(() => {});
    if ((!playing || ranOut) && !el.paused) el.pause();       // paused, or the clip ran out: its last frame holds
  }
  preloadAfter(u);
}
const lastUnit = x => { let r = null; for (const u of PLAY) if (u.e === x) r = u; return r; };   // its last unit (or piece)
function preloadAfter(u) {
  if (!u) return;
  let nx = PLAY[(u.i || 0) + 1];
  while (nx && nx.blank) nx = PLAY[nx.i + 1];
  if (!nx || !nx.e.s.video || pairOf(nx.e)) return;
  if (bufFor(nx.uid) >= 0) return;
  const mine = bufFor(u.uid);
  const other = mine === 0 ? 1 : mine === 1 ? 0 : (E.active === 0 ? 1 : 0);
  if (other === E.active && mine < 0) return;                 // the shown buffer is still needed
  loadBuf(other, nx);
  if (other !== E.active) E.bufs[other].hidden = true;
}

function togglePlay() {
  if (!V.data) return;
  const c = clock_();
  if (c) { if (c.paused) { if (c.ended || c.currentTime >= (c.duration || dur()) - 0.05) c.currentTime = 0; c.play().catch(() => {}); } else c.pause(); return; }
  P.playing = !P.playing; P.last = performance.now();
  E.play.innerHTML = icon(P.playing ? 'pause' : 'play-fill');
  if (P.playing) { if (P.t >= dur() - 0.05) P.t = 0; startTick(); }
}
function seek(t, play) {
  if (!V.data || !E) return;
  t = Math.max(0, Math.min(t, Math.max(0, dur() - 0.02)));
  const c = clock_();
  if (c) { try { c.currentTime = t; } catch (e) { /* not ready */ } if (play) c.play().catch(() => {}); }
  else { P.t = t; if (play && !P.playing) togglePlay(); }
  if (P.mode === 'edit') showAt(t, !!play || isPlaying(), true);
  tick();
  if (!P.scrub) revealTime(t);
}
function revealTime(t) {
  if (!E || !E.scroll.clientWidth) return;
  const x = t * pps(), sc = E.scroll;
  if (x < sc.scrollLeft + 20 || x > sc.scrollLeft + sc.clientWidth - 60) { sc.scrollLeft = Math.max(0, x - sc.clientWidth * 0.3); tlWindow(true); }
}
function seekShot(sid, play) { const e = SEQ_BY.get(sid); if (e) seek(e.t0 + 0.001, play); }
function stepShot(d) {
  if (!SEQ.length) return;
  let cur = SEQ_BY.get(P.shot) || SEQ_BY.get(V.cur) || SEQ[0];
  if (cur && cur.i < 0) cur = seqAt(cur.t0) || SEQ[0];
  const i = Math.max(0, Math.min(SEQ.length - 1, cur.i + d));
  setCur(SEQ[i].id, {reveal: true}); seekShot(SEQ[i].id, isPlaying());
}
const isPlaying = () => { const c = clock_(); return c ? !c.paused : P.playing; };
function setMute(m) {
  P.muted = m; LS.set('kit:vd.muted', m);
  if (!E) return;
  E.cut.muted = m; E.a.muted = m;
  E.mute.innerHTML = m ? `<svg class="ic" viewBox="0 0 256 256"><path d="M155.5 24.8a8 8 0 0 0-8.4.9L77.3 80H32a16 16 0 0 0-16 16v64a16 16 0 0 0 16 16h45.3l69.8 54.3A8 8 0 0 0 160 224V32a8 8 0 0 0-4.5-7.2Z"/><path d="m184 104 48 48m0-48-48 48" fill="none" stroke="currentColor" stroke-width="16" stroke-linecap="round"/></svg>`
    : `<svg class="ic" viewBox="0 0 256 256"><path d="M155.5 24.8a8 8 0 0 0-8.4.9L77.3 80H32a16 16 0 0 0-16 16v64a16 16 0 0 0 16 16h45.3l69.8 54.3A8 8 0 0 0 160 224V32a8 8 0 0 0-4.5-7.2Z"/><path d="M192 96a40 40 0 0 1 0 64M216 72a72 72 0 0 1 0 112" fill="none" stroke="currentColor" stroke-width="16" stroke-linecap="round"/></svg>`;
}
function startTick() {
  cancelAnimationFrame(P.raf);
  P.last = performance.now();
  const step = ts => {
    if (!clock_() && P.playing) { P.t += (ts - P.last) / 1000; P.last = ts; if (P.t >= dur()) { P.t = dur(); P.playing = false; E.play.innerHTML = icon('play-fill'); } }
    tick();
    if (isPlaying()) P.raf = requestAnimationFrame(step);
  };
  P.raf = requestAnimationFrame(step);
}
let lastDrift = 0;
function tick() {
  if (!V.data || !E) return;
  const t = now();
  E.time.textContent = clock(t);
  E.head.style.left = `${(t * pps()).toFixed(1)}px`;
  E.hl.textContent = clock(t, 1);
  autoScroll(t);
  const u0 = unitAt(t), e = (u0 && u0.t1 > t - 1e-4 ? u0.e : null) || seqAt(t);
  if (P.mode === 'edit' && isPlaying()) { const ts = performance.now(); if ((e && e.id !== P.shot) || ts - lastDrift > 400) { lastDrift = ts; showAt(t, true); } }
  if (e && e.id !== P.shot) {
    const old = P.shot; P.shot = e.id; P.wi = -1;
    E.capId.textContent = e.id;
    for (const [id, on] of [[old, false], [e.id, true]]) {
      if (!id) continue;
      const el = UI.list && UI.list.el(`vd:s:${id}`); const c = el && el.querySelector('.vd-shot');
      if (c) { c.classList.toggle('vlive', on); const ws = c.querySelector('.vd-words'); if (ws) { ws.classList.toggle('speak', on); if (!on) ws.querySelectorAll('.w.cur, .w.past').forEach(w => w.classList.remove('cur', 'past')); } }
    }
    tlCur();
    if (V.follow && isPlaying() && Date.now() - P.userScroll > 2500 && V.rowsOf.includes(e.id)) setCur(e.id, {reveal: true, quiet: true});
    else if (!isPlaying()) setCur(e.id, {quiet: true});
  }
  karaoke(e, t);
}
function karaoke(e, t) {
  if (!e || !V.data || V.data.timing !== 'vo') { if (e) E.capW.textContent = e.s.words || ''; return; }
  const i = wordAt(t);
  if (i === P.wi) return;
  P.wi = i;
  const d = V.data, s = e.s;
  if (s.w0 !== null && s.w0 !== undefined) {
    let h = '';
    for (let k = s.w0; k <= s.w1 && k < d.words.length; k++) h += `<span class="${k === i ? 'cur' : k < i ? 'past' : ''}">${esc(d.words[k].w)}</span> `;
    E.capW.innerHTML = h;
  }
  const el = UI.list && UI.list.el(`vd:s:${s.id}`); if (!el) return;
  el.querySelectorAll('.vd-words .w').forEach(w => { const k = Number(w.dataset.wi); w.classList.toggle('cur', k === i); w.classList.toggle('past', i >= 0 && k < i); });
}

// ---------------------------------------------------------------- the clip panel
function renderSide() {
  if (!E || !V.data) return;
  const s = shot(V.cur);
  if (!s) { E.side.innerHTML = `<div class="vds-empty">Click a clip: everything about it shows here.</div>`; return; }
  const e = SEQ_BY.get(s.id), ln = lineOf(s);
  const words = (s.words || '').trim();
  const lineText = ln ? esc(ln.text) : '', wEsc = esc(words);
  const mark = ln && wEsc && lineText.includes(wEsc) ? lineText.replace(wEsc, `<mark>${wEsc}</mark>`) : lineText;
  const ns = notesOf(s.id);
  const used = e ? (s.video ? `<section class="vds-sec vds-src"><h4>The whole clip <span class="muted">· the light part is what the edit shows</span></h4>
      <div class="vds-mon"><video class="vds-v" playsinline muted preload="auto" src="${esc(s.video.src)}"></video></div>
      <div class="vds-bar" data-vdsbar title="The whole clip. Drag the light part to show another part of it; click elsewhere to look there.">
        <div class="vds-win" data-vdswin><span></span></div><i class="vds-ph"></i></div>
      <div class="vds-row"><span class="vds-io muted"></span><span class="grow"></span>
        <button class="btn sm" data-vds="playpart" title="Play only the part the edit shows, at the clip's speed">${icon('play-fill')}Part used</button>
        <button class="btn sm" data-vds="playall" title="Play or pause the whole clip">${icon('play-fill')}Whole clip</button></div>
      <div class="vds-row"><button class="btn sm" data-vds="inhere" title="The part shown starts where the clip view is paused">Use from here</button>
        <button class="btn sm" data-vds="instart" title="Show the clip's beginning">Use the start</button><button class="btn sm" data-vds="inend" title="Show the clip's end">Use the end</button></div>
    </section>` : `<section class="vds-sec"><div class="vds-mon">${s.frame ? `<img src="${esc(s.frame.src)}" alt="">` : `<p class="vds-p">${esc(s.words || '')}</p>`}</div><p class="vds-hint">${s.frame ? 'The video is not made yet: the start frame holds in the edit.' : 'Not made yet.'}</p></section>`)
    : `<p class="vds-gone">${icon('info')}Not used: ${esc(COVER.get(s.id) || 'the clip before')} runs over its place. <button class="btn sm" data-vdback="${esc(s.id)}">Bring back</button></p>`;
  const sp = e ? e.speed : baseSpeed();
  const [lo, hi] = range();
  const speed = e && s.video ? `<section class="vds-sec"><h4>Speed</h4>
      <div class="vds-speed"><button class="ibtn sm" data-vds="slower" title="Slower by 0.01 (Shift: 0.1). Never under ${lo}x">−</button><b>${fx(sp)}</b><button class="ibtn sm" data-vds="faster" title="Faster by 0.01 (Shift: 0.1)">+</button>
        <span class="vds-steps">${SPEED_STEPS.filter(x => x >= lo && x <= hi).map(x => `<button class="chip${Math.abs(x - sp) < 0.001 ? ' on' : ''}" data-vdsspeed="${x}">${fx(x)}</button>`).join('')}</span></div>
      <p class="vds-hint">The clip keeps its place on its words: faster shows more of it, slower less. The edit's speed is ${fx(baseSpeed())}; never under ${lo}x.</p></section>` : '';
  const nx = e && e.i >= 0 && SEQ[e.i + 1];
  const covers = [...COVER].filter(([, by]) => by === s.id).map(([k]) => k);
  const place = e ? `<section class="vds-sec"><h4>On the timeline</h4>
      <p class="vds-place"><b>${clock(e.t0)} – ${clock(e.t1)}</b> · ${secs(e.t1 - e.t0)} on screen${s.video ? (e.parts && e.parts.length > 1 ? ` · in ${e.parts.length} pieces` : ` · uses ${e.srcIn.toFixed(2)} – ${Math.min(e.len, e.srcIn + (e.t1 - e.t0) * e.speed).toFixed(2)} s of its ${e.len.toFixed(2)} s`) : ''}</p>
      ${piecesHtml(e, s)}
      <div class="vds-row">${nx ? `<button class="btn sm" data-vds="cover" title="This clip runs over ${esc(nx.id)}'s place too and ${esc(nx.id)} is not used">Cover ${esc(nx.id)}</button>` : ''}
        ${covers.length ? `<button class="btn sm" data-vds="giveback" title="Bring back the clips this one covers">Bring back ${covers.map(esc).join(', ')}</button>` : ''}
        ${isEdited(s.id) ? `<button class="btn sm" data-vds="reset" title="This clip's in point, speed and start as Claude made them">${icon('eraser')}Reset</button>` : ''}</div>
      <p class="vds-hint">${e.track === 'broll' ? 'On the b-roll track, over the main video: the main track runs on under it and comes back when it ends.' : "Or drag the clip's right edge on the timeline: the cut moves, and past the next clip it covers it."}</p></section>` : '';
  const notes = `<section class="vds-sec vds-notes"><h4>Notes for Claude <span class="muted">${ns.length || ''}</span></h4>
      ${ns.map(n => `<div class="vds-note${n.status === 'done' ? ' done' : ''}"><p>${esc(n.text)}</p><div class="vds-nm"><span>${n.t !== null && n.t !== undefined ? `at ${clock(n.t)}${n.tc !== null && n.tc !== undefined ? ` · ${(+n.tc).toFixed(2)} s into the clip` : ''}` : ''}${n.status === 'done' ? ' · done' : ''}${n.answer ? ` · Claude: ${esc(n.answer)}` : ''}</span><span class="grow"></span>
        <button class="ibtn sm" data-vdndone="${esc(n.id)}" title="${n.status === 'done' ? 'Open again' : 'Mark as done'}">${icon(n.status === 'done' ? 'arrow-counter-clockwise' : 'check')}</button><button class="ibtn sm" data-vdndel="${esc(n.id)}" title="Remove the note">${icon('x')}</button></div></div>`).join('')}
      <textarea class="vds-ta" rows="3" placeholder="What should change in ${esc(s.id)}? Enter saves · Shift+Enter: new line">${esc(V.noteFor === s.id ? V.noteDraft : '')}</textarea>
      <div class="vds-row"><span class="vds-at muted"></span><span class="grow"></span><button class="btn primary sm" data-vds="note">Save note</button></div></section>`;
  const fr = (lbl, p) => p ? `<figure data-vdsview="${esc(p.src)}" data-vdslbl="${esc(lbl)}" title="Click: see it large"><img src="${esc(p.thumb)}" alt="" loading="lazy"><figcaption>${esc(lbl)}</figcaption></figure>` : '';
  const frames = (s.frame || s.end) ? `<section class="vds-sec"><h4>Frames</h4><div class="vds-frames">${fr('Start frame', s.frame)}${fr('End frame', s.end)}</div></section>` : '';
  const takes = s.video && (s.video.all || []).length ? `<section class="vds-sec"><h4>Video takes <span class="muted">${s.video.all.length}</span></h4><div class="vds-takes">${s.video.all.map((t, k) => `<figure class="${t.picked ? 'on' : ''}" data-vdstake="${esc(t.src)}" title="${t.picked ? 'The take in the edit' : 'Look at this take in the clip view'}"><img src="${esc(t.thumb)}" alt="" loading="lazy"><figcaption>Take ${k + 1}${t.picked ? ' · in the edit' : ''}</figcaption></figure>`).join('')}</div></section>` : '';
  const pr = s.prompts || {};
  const prompts = (pr.frame || pr.video) ? `<section class="vds-sec"><h4>Prompts</h4>${pr.frame ? `<p class="vds-pl">Start frame</p><p class="vds-p">${esc(pr.frame)}</p>` : ''}${pr.video ? `<p class="vds-pl">Video</p><p class="vds-p">${esc(pr.video)}</p>` : ''}</section>` : '';
  E.side.innerHTML = `<header class="vds-h"><b>${esc(s.id)}</b><span class="vd-chip st-${s.state}">${STATE[s.state]}</span>${s.change ? `<span class="vd-tag">${icon('frame-corners')}Start → end</span>` : ''}<span class="grow"></span>
      <button class="ibtn sm" data-vds="prev" title="The clip before">${icon('caret-left')}</button><button class="ibtn sm" data-vds="next" title="The next clip">${icon('caret-right')}</button></header>
    <div class="vds-body">
      ${ln ? `<p class="vds-line"><span class="vd-ln">${ln.n}</span><span>${mark}</span></p>` : ''}
      ${s.idea ? `<p class="vds-idea">${esc(ideaOf(s))}</p>` : ''}
      ${used}${speed}${place}${notes}${frames}${takes}${prompts}
      <p class="vds-ids">${s.video ? `video ${esc(s.video.mid.slice(0, 8))}` : ''}${s.frame ? ` · start frame ${esc(s.frame.mid.slice(0, 8))}` : ''}${s.end ? ` · end frame ${esc(s.end.mid.slice(0, 8))}` : ''}</p>
    </div>`;
  wireSource(s, e);
  updateNoteAt();
}
function wireSource(s, e) {
  E.sv = null;
  const v = E.side.querySelector('.vds-v'); if (!v || !e) return;
  E.sv = v;
  const bar = E.side.querySelector('[data-vdsbar]'), win = E.side.querySelector('[data-vdswin]'), ph = E.side.querySelector('.vds-ph'), io = E.side.querySelector('.vds-io');
  const L = () => (isFinite(v.duration) && v.duration > 0 ? v.duration : e.len);
  const paint = () => {
    const en = SEQ_BY.get(s.id) || e, len = L(), w = Math.min(len, (en.t1 - en.t0) * en.speed);
    win.style.left = `${(en.srcIn / len) * 100}%`; win.style.width = `${(w / len) * 100}%`;
    win.querySelector('span').textContent = `${en.srcIn.toFixed(2)} – ${(en.srcIn + w).toFixed(2)} s`;
    ph.style.left = `${((v.currentTime || 0) / len) * 100}%`;
    io.textContent = `${(v.currentTime || 0).toFixed(2)} / ${len.toFixed(2)} s`;
  };
  v.addEventListener('loadedmetadata', () => {
    if (isFinite(v.duration) && s.video) { const was = LEN.get(s.video.mid); LEN.set(s.video.mid, v.duration); if (!was || Math.abs(was - v.duration) > 0.01) { recompute(); } }
    const en = SEQ_BY.get(s.id) || e; try { v.currentTime = en.srcIn; } catch (er) { /* fine */ } paint();
  });
  v.addEventListener('timeupdate', () => { paint(); if (P.partEnd !== undefined && v.currentTime >= P.partEnd) { v.pause(); P.partEnd = undefined; } });
  v.addEventListener('seeked', paint);
  v.addEventListener('click', () => { if (v.paused) v.play().catch(() => {}); else v.pause(); });
  paint();
  bar.addEventListener('pointerdown', ev => {
    const r = bar.getBoundingClientRect(), len = L();
    if (ev.target.closest('[data-vdswin]')) {                 // slip: another part of the clip, same place on the timeline
      ev.preventDefault();
      const before = snapshot(), x0 = ev.clientX, in0 = (SEQ_BY.get(s.id) || e).srcIn;
      bar.setPointerCapture(ev.pointerId);
      win.classList.add('drag');
      const move = m => {
        const en = SEQ_BY.get(s.id) || e;
        const nin = Math.max(0, Math.min(en.maxIn, in0 + (m.clientX - x0) / r.width * len));
        ED.clips[s.id] = {...(ED.clips[s.id] || {}), src_in: +nin.toFixed(3)};
        recompute(); paint();
        try { v.currentTime = nin; } catch (er) { /* fine */ }
        if (P.mode === 'edit') showAt(now(), false, true);
      };
      const up = () => {
        bar.removeEventListener('pointermove', move); bar.removeEventListener('pointerup', up); win.classList.remove('drag');
        if (snapshot() !== before) commit(`${s.id}: shows ${(SEQ_BY.get(s.id) || e).srcIn.toFixed(2)} s on`, before);
      };
      bar.addEventListener('pointermove', move); bar.addEventListener('pointerup', up);
      return;
    }
    try { v.currentTime = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width)) * len; } catch (er) { /* fine */ }
  });
}
function updateNoteAt() {
  const el = E && E.side.querySelector('.vds-at'); if (!el) return;
  const e = SEQ_BY.get(V.cur), t = now();
  el.textContent = e && t >= e.t0 && t < e.t1 ? `saved with ${clock(t)} · ${expected(e, t).toFixed(2)} s into the clip` : '';
}
function setSpeed(id, x) {
  const [lo, hi] = range();
  if (!SEQ_BY.get(id)) return;
  x = Math.max(lo, Math.min(hi, Math.round(x * 100) / 100));
  const before = snapshot();
  const c = {...(ED.clips[id] || {})};
  if (Math.abs(x - baseSpeed()) < 0.001) delete c.speed; else c.speed = x;
  if (Object.keys(c).length) ED.clips[id] = c; else delete ED.clips[id];
  if (snapshot() !== before) commit(`${id}: speed ${fx(x)}`, before);
}
function cover(id) {
  const e = SEQ_BY.get(id), nx = e && e.i >= 0 && SEQ[e.i + 1]; if (!nx) return;
  const end = SEQ[e.i + 2] ? SEQ[e.i + 2].t0 : dur();
  if (e.s.video && (end - e.t0) * e.speed > e.len + 0.02) {
    const fit = Math.ceil(((end - e.t0) / e.len) * 100) / 100;
    UI.toast(`${id} is ${e.len.toFixed(2)} s long: over ${nx.id}'s place too it needs ${((end - e.t0) * e.speed).toFixed(2)} s at ${fx(e.speed)}. Speed it up to ${fx(Math.max(fit, e.speed))} first, or keep ${nx.id}.`, 'warn');
    return;
  }
  const before = snapshot();
  ED.removed = [...new Set([...(ED.removed || []), nx.id])];
  delete ED.starts[nx.id];
  commit(`${id} now covers ${nx.id}`, before);
}
function giveBack(id) {
  const before = snapshot();
  const back = [...COVER].filter(([, by]) => by === id).map(([k]) => k);
  ED.removed = (ED.removed || []).filter(x => !back.includes(x));
  if (snapshot() !== before) commit(`${back.join(', ')} back in the edit`, before);
}
function bringBack(id) {
  const before = snapshot();
  ED.removed = (ED.removed || []).filter(x => x !== id);
  if (snapshot() !== before) commit(`${id} back in the edit`, before);
}
function resetClip(id) {
  const before = snapshot();
  delete ED.clips[id]; delete ED.starts[id];
  if (snapshot() !== before) commit(`${id} as Claude made it`, before);
}
async function saveNote() {
  const ta = E.side.querySelector('.vds-ta'); if (!ta) return;
  const text = ta.value.trim(); if (!text) { ta.focus(); return; }
  const e = SEQ_BY.get(V.cur), t = now();
  const inClip = e && t >= e.t0 && t < e.t1;
  const done = await noteAction({action: 'add', clip: V.cur, text, t: inClip ? +t.toFixed(3) : (e ? +e.t0.toFixed(3) : null), tc: inClip ? +expected(e, t).toFixed(3) : null});
  if (done !== false) { V.noteDraft = ''; V.noteFor = null; UI.toast(`Note saved for ${V.cur}.`, 'ok'); }
}
function onSideClick(ev) {
  const b = ev.target.closest('[data-vds]');
  if (b) {
    const a = b.dataset.vds, id = V.cur, e = SEQ_BY.get(id), v = E.sv;
    if (a === 'prev' || a === 'next') { const i = V.rowsOf.indexOf(id); const nid = V.rowsOf[Math.max(0, Math.min(V.rowsOf.length - 1, i + (a === 'next' ? 1 : -1)))]; if (nid) { setCur(nid, {reveal: true}); seekShot(nid, false); } }
    else if (a === 'playpart' && v && e) { v.playbackRate = e.speed; try { v.currentTime = e.srcIn; } catch (er) { /* fine */ } P.partEnd = e.srcIn + (e.t1 - e.t0) * e.speed; v.play().catch(() => {}); }
    else if (a === 'playall' && v) { P.partEnd = undefined; v.playbackRate = 1; if (v.currentTime >= (v.duration || 4) - 0.05) v.currentTime = 0; if (v.paused) v.play().catch(() => {}); else v.pause(); }
    else if ((a === 'inhere' || a === 'instart' || a === 'inend') && e) {
      const before = snapshot();
      const nin = a === 'instart' ? 0 : a === 'inend' ? e.maxIn : Math.min(e.maxIn, Math.max(0, (v && v.currentTime) || 0));
      ED.clips[id] = {...(ED.clips[id] || {}), src_in: +nin.toFixed(3)};
      if (snapshot() !== before) commit(`${id}: shows ${nin.toFixed(2)} s on`, before);
    }
    else if (a === 'slower' || a === 'faster') setSpeed(id, (e ? e.speed : baseSpeed()) + (a === 'faster' ? 1 : -1) * (ev.shiftKey ? 0.1 : 0.01));
    else if (a === 'cover') cover(id);
    else if (a === 'giveback') giveBack(id);
    else if (a === 'reset') resetClip(id);
    else if (a === 'note') saveNote();
    return;
  }
  const sp = ev.target.closest('[data-vdsspeed]'); if (sp) { setSpeed(V.cur, Number(sp.dataset.vdsspeed)); return; }
  const bk = ev.target.closest('[data-vdback]'); if (bk) { bringBack(bk.dataset.vdback); return; }
  const dn = ev.target.closest('[data-vdndone]'); if (dn) { const n = (V.data.notes || []).find(x => x.id === dn.dataset.vdndone); noteAction({action: 'done', id: dn.dataset.vdndone, done: !(n && n.status === 'done'), clip: n && n.clip}); return; }
  const dl = ev.target.closest('[data-vdndel]'); if (dl) { const n = (V.data.notes || []).find(x => x.id === dl.dataset.vdndel); noteAction({action: 'remove', id: dl.dataset.vdndel, clip: n && n.clip}); return; }
  const tk = ev.target.closest('[data-vdstake]'); if (tk && E.sv) { E.sv.src = tk.dataset.vdstake; E.sv.play().catch(() => {}); E.side.querySelectorAll('.vds-takes figure').forEach(f => f.classList.toggle('look', f === tk)); return; }
  const fv = ev.target.closest('[data-vdsview]');
  if (fv) { const figs = [...E.side.querySelectorAll('[data-vdsview]')]; VW.open(figs.map(f => ({src: f.dataset.vdsview, title: `${V.cur} · ${f.dataset.vdslbl}`, sub: ''})), figs.indexOf(fv)); }
}
function onSideInput(ev) { if (ev.target.classList.contains('vds-ta')) { V.noteDraft = ev.target.value; V.noteFor = V.cur; } }
function onSideKey(ev) {
  if (!ev.target.classList.contains('vds-ta')) return;
  ev.stopPropagation();
  if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); saveNote(); }
  if (ev.key === 'Escape') ev.target.blur();
}

// ---------------------------------------------------------------- the timeline
const MAX_PPS = 260;
function fitPps() { return dur() ? Math.max(1, (E.scroll.clientWidth - 2) / dur()) : 1; }
function pps() { if (!E || !E.scroll.clientWidth) return 40; if (!P.zf) P.zf = Math.max(1, 46 / fitPps()); return fitPps() * P.zf; }
function tlBuild() {
  if (!E || !V.data) return;
  const d = V.data, D = d.duration || 1, words = V.tl === 'words';
  E.clips.innerHTML = SEQ.map((e, i) => { const s = e.s, c = (ED.clips || {})[e.id] || {};
    const sp = c.speed && Math.abs(c.speed - baseSpeed()) > 0.001 ? `<span class="vcs">${fx(c.speed)}</span>` : '';
    return `<div class="vc st-${s.state}${s.change ? ' chg' : ''}${s.split ? ` sp-${s.split}` : ''}${i % 2 ? ' odd' : ''}${passes(s) ? '' : ' dim'}${isEdited(e.id) ? ' ed' : ''}${e.short ? ' short' : ''}${words ? ' txt' : ''}" data-vcid="${esc(e.id)}" style="left:${(e.t0 / D * 100).toFixed(4)}%;width:${((e.t1 - e.t0) / D * 100).toFixed(4)}%" title="${esc(`${e.id} · ${clock(e.t0)} – ${clock(e.t1)} · ${STATE[s.state]} · ${fx(e.speed)}\n“${s.words}”`)}"><span class="vcn">${esc(e.id)}</span>${sp}${words ? `<span class="vcw">${esc(s.words || '')}</span>` : ''}${s.change ? `<span class="vce">${icon('frame-corners')}</span>` : ''}${blankMarks(e)}${i + 1 < SEQ.length ? `<i class="vh" data-vh="${esc(e.id)}" title="Drag: move the cut after ${esc(e.id)}"></i>` : ''}</div>`; }).join('');
  E.vcs = [...E.clips.children];
  const has = OVER.length > 0;
  E.dock.classList.toggle('has-brolls', has);
  E.lbC.textContent = has ? 'Main' : 'Clips';
  E.brolls.innerHTML = OVER.map((o, i) => { const s = o.s;
    return `<div class="vc vb st-${s.state}${i % 2 ? ' odd' : ''}${passes(s) ? '' : ' dim'}${isEdited(o.id) ? ' ed' : ''}${o.short ? ' short' : ''}${words ? ' txt' : ''}" data-vcid="${esc(o.id)}" style="left:${(o.t0 / D * 100).toFixed(4)}%;width:${((o.t1 - o.t0) / D * 100).toFixed(4)}%" title="${esc(`${o.id} · b-roll · ${clock(o.t0)} – ${clock(o.t1)} · ${fx(o.speed)}\n“${s.words}”`)}"><span class="vcn">${esc(o.id)}</span>${words ? `<span class="vcw">${esc(s.words || '')}</span>` : ''}</div>`; }).join('');
  E.vbs = [...E.brolls.children];
  E.script.innerHTML = d.sections.map((x, i) => `<div class="vs${i % 2 ? ' odd' : ''}" style="left:${(x.t0 / D * 100).toFixed(4)}%;width:${((x.t1 - x.t0) / D * 100).toFixed(4)}%" title="${esc(x.label)}"><span>${esc(x.label)}</span></div>`).join('')
    + (d.lines || []).filter(l => l.t0 !== undefined).map(l => `<i class="vl" style="left:${(l.t0 / D * 100).toFixed(4)}%" title="Line ${l.n}: ${esc(l.text)}" data-vdln="${l.n}"></i>`).join('');
  const v = d.voice || {};
  E.info.textContent = `${SEQ.length} clips${OVER.length ? ` + ${OVER.length} b-rolls` : ''} · ${clock(D, 1)}${d.timing === 'vo' ? ` · voice-over: ${v.name ? v.name.split(' - ')[0] : 'yes'} · clips at ${fx(baseSpeed())}` : ' · planned seconds, no voice-over yet'}`;
  P.peaks = null;
  if (d.peaks && d.peaks.b64) { const bin = atob(d.peaks.b64); const a = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) a[i] = bin.charCodeAt(i); P.peaks = {rate: d.peaks.rate || 100, a}; }
  E.wavebox.classList.toggle('none', !P.peaks);
  E.dock.querySelectorAll('[data-vdtl]').forEach(b => b.classList.toggle('on', b.dataset.vdtl === V.tl));
  E.dock.querySelector('[data-vdi="undo"]').disabled = !UNDO.length; E.dock.querySelector('[data-vdi="redo"]').disabled = !REDO.length;
  tlPins(); tlZoom(); tlCur();
}
function tlPins() {
  if (!E || !V.data) return;
  const D = dur() || 1;
  E.pins.innerHTML = (V.data.notes || []).map(n => { const s = shot(n.clip); const t = n.t !== null && n.t !== undefined ? n.t : (SEQ_BY.get(n.clip) || s || {}).t0; return t === undefined ? '' : `<button class="vpin${n.status === 'done' ? ' done' : ''}" data-vpin="${esc(n.clip)}" style="left:${(t / D * 100).toFixed(4)}%" title="${esc(`${n.clip} · ${n.text}`)}">${icon('chat-circle-text-fill')}</button>`; }).join('');
}
function tlZoom() {
  if (!E || !V.data || !E.scroll.clientWidth) return;
  const maxZ = Math.max(1, MAX_PPS / fitPps());
  if (!P.zf) P.zf = 46 / fitPps();
  P.zf = Math.max(1, Math.min(maxZ, P.zf));
  const w = Math.max(E.scroll.clientWidth - 2, Math.round(dur() * pps()));
  E.content.style.width = `${w}px`;
  tlWindow(true);
  tick();
}
function zoomTo(zf, anchorX) {
  if (!E || !V.data) return;
  const sc = E.scroll, w0 = E.content.offsetWidth || 1, D = dur() || 1;
  const x = anchorX !== undefined ? anchorX : (now() / D) * w0 - sc.scrollLeft;
  const t = ((sc.scrollLeft + x) / w0) * D;
  P.zf = zf; tlZoom(); LS.set('kit:vd.zoom', P.zf);
  sc.scrollLeft = (t / D) * (E.content.offsetWidth || 1) - x;
  tlWindow(true);
}
function onWheel(e) {
  if (!V.data) return;
  e.preventDefault();
  if (e.ctrlKey || e.metaKey) { const r = E.scroll.getBoundingClientRect(); zoomTo(P.zf * (e.deltaY < 0 ? 1.25 : 0.8), e.clientX - r.left); return; }
  E.scroll.scrollLeft += (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY);
  P.userScroll = Date.now();
}
let winRaf = 0;
function tlWindow(nowFlag) {
  if (!nowFlag) { if (!winRaf) winRaf = requestAnimationFrame(() => { winRaf = 0; tlWindow(true); }); return; }
  if (!E || !V.data) return;
  const d = V.data, p = pps(), sl = E.scroll.scrollLeft, vw = E.scroll.clientWidth, D = d.duration || 1;
  const t0 = Math.max(0, (sl - vw) / p), t1 = Math.min(D, (sl + 2 * vw) / p);
  const step = [0.5, 1, 2, 5, 10, 15, 30, 60].find(s => s * p >= 70) || 120;
  const minor = step / 5 * p >= 10 ? step / 5 : null;
  let rh = '';
  for (let x = Math.floor(t0 / step) * step; x <= t1; x += step) rh += `<span class="tk" style="left:${(x * p).toFixed(1)}px">${clock(x, step < 1 ? 1 : 0)}</span>`;
  if (minor) for (let x = Math.floor(t0 / minor) * minor; x <= t1; x += minor) if (Math.abs(x / step - Math.round(x / step)) > 1e-6) rh += `<i class="tm" style="left:${(x * p).toFixed(1)}px"></i>`;
  E.ruler.innerHTML = rh;
  let wh = '';
  if (p >= 14) for (const w of d.words) {
    if (w.t1 < t0) continue;
    if (w.t0 > t1) break;
    const L = w.t0 * p, W = Math.max(2, (w.t1 - w.t0) * p - 1);
    wh += `<span class="tw${W >= 24 ? ' txt' : ''}" style="left:${L.toFixed(1)}px;width:${W.toFixed(1)}px">${W >= 24 ? esc(w.w) : ''}</span>`;
  }
  E.words.innerHTML = wh;
  const pics = V.tl !== 'words';
  (E.vcs || []).forEach((el, i) => {
    const e = SEQ[i]; if (!e) return;
    const wpx = (e.t1 - e.t0) * p;
    el.classList.toggle('w', wpx >= 34);
    const src = e.s.video ? e.s.video.thumb : e.s.frame ? e.s.frame.thumb : '';
    if (pics && src && wpx >= 14 && e.t1 >= t0 && e.t0 <= t1 && !el.dataset.bg) { el.style.backgroundImage = `url("${src}")`; el.dataset.bg = '1'; }
  });
  (E.vbs || []).forEach((el, i) => {
    const o = OVER[i]; if (!o) return;
    const wpx = (o.t1 - o.t0) * p;
    el.classList.toggle('w', wpx >= 34);
    const src = o.s.video ? o.s.video.thumb : o.s.frame ? o.s.frame.thumb : '';
    if (pics && src && wpx >= 14 && o.t1 >= t0 && o.t0 <= t1 && !el.dataset.bg) { el.style.backgroundImage = `url("${src}")`; el.dataset.bg = '1'; }
  });
  drawWave(sl, vw, p);
}
function drawWave(sl, vw, p) {
  const c = E.wave; if (!P.peaks || !c) return;
  const box = E.wavebox, h = box.clientHeight || 40, dpr = devicePixelRatio || 1;
  c.style.left = `${sl}px`; c.style.width = `${vw}px`; c.style.height = `${h}px`;
  if (c.width !== Math.round(vw * dpr) || c.height !== Math.round(h * dpr)) { c.width = Math.round(vw * dpr); c.height = Math.round(h * dpr); }
  const g = c.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, vw, h);
  const a = P.peaks.a, rate = P.peaks.rate, mid = h / 2, tNow = now();
  for (let x = 0; x < vw; x++) {
    const ta = (sl + x) / p, tb = (sl + x + 1) / p;
    const i0 = Math.floor(ta * rate), i1 = Math.max(i0 + 1, Math.ceil(tb * rate));
    if (i0 >= a.length) break;
    let m = 0; for (let i = i0; i < i1 && i < a.length; i++) if (a[i] > m) m = a[i];
    const y = Math.max(0.5, (m / 255) * (mid - 2));
    g.fillStyle = ta <= tNow ? 'rgba(244,243,238,.85)' : 'rgba(194,191,182,.45)';
    g.fillRect(x, mid - y, 1, y * 2);
  }
}
function tlCur() {
  if (!E || !E.vcs) return;
  E.dock.querySelectorAll('.vc.cur').forEach(x => x.classList.remove('cur'));
  E.dock.querySelectorAll('.vc.sel').forEach(x => x.classList.remove('sel'));
  const a = P.shot && E.dock.querySelector(`.vc[data-vcid="${CSS.escape(P.shot)}"]`); if (a) a.classList.add('cur');
  const b = V.cur && V.cur !== P.shot && E.dock.querySelector(`.vc[data-vcid="${CSS.escape(V.cur)}"]`); if (b) b.classList.add('sel');
}
function autoScroll(t) {
  if (!E || !isPlaying() || P.scrub || P.drag || Date.now() - P.userScroll < 2500) return;
  const x = t * pps(), sc = E.scroll;
  if (x < sc.scrollLeft + 20 || x > sc.scrollLeft + sc.clientWidth - 60) sc.scrollLeft = Math.max(0, x - sc.clientWidth * 0.25);
  if (P.peaks) drawWave(sc.scrollLeft, sc.clientWidth, pps());
}
function timeAtX(clientX) { const r = E.content.getBoundingClientRect(); return Math.max(0, Math.min(1, (clientX - r.left) / r.width)) * dur(); }
function onScrubStart(e) {
  if (!V.data || e.button !== 0 || e.target.closest('button')) return;
  const h = e.target.closest('[data-vh]');
  if (h) { onEdgeDrag(e, h.dataset.vh); return; }
  e.preventDefault();
  const was = isPlaying();
  const c = clock_(); if (c) c.pause(); else P.playing = false;
  P.scrub = {was, moved: false, x: e.clientX};
  E.content.setPointerCapture(e.pointerId);
  const at = ev => { seek(timeAtX(ev.clientX), false); if (P.peaks) drawWave(E.scroll.scrollLeft, E.scroll.clientWidth, pps()); };
  at(e);
  const vc = e.target.closest('.vc');
  const move = ev => { if (Math.abs(ev.clientX - P.scrub.x) > 3) P.scrub.moved = true; at(ev); };
  const up = () => {
    E.content.removeEventListener('pointermove', move); E.content.removeEventListener('pointerup', up); E.content.removeEventListener('pointercancel', up);
    const s = P.scrub; P.scrub = null;
    if (!s.moved && vc) setCur(vc.dataset.vcid, {reveal: true});
    if (s.was) { const c2 = clock_(); if (c2) c2.play().catch(() => {}); else togglePlay(); }
  };
  E.content.addEventListener('pointermove', move); E.content.addEventListener('pointerup', up); E.content.addEventListener('pointercancel', up);
}
// the cut after a clip, moved: a roll edit (the next clip keeps showing the same frames at the same moments, it only
// starts later or earlier); dragged past the next clip's end the next clip is covered and leaves the edit
function onEdgeDrag(ev, id) {
  ev.preventDefault(); ev.stopPropagation();
  const before = snapshot();
  if (!SEQ_BY.get(id)) return;
  const c = clock_(); if (c) c.pause(); else P.playing = false;
  const orig = JSON.parse(before);
  const base = SEQ.map(x => ({id: x.id, t0: x.t0, t1: x.t1, speed: x.speed, srcIn: x.srcIn, len: x.len, video: !!x.s.video}));
  const i0 = base.findIndex(x => x.id === id), A = base[i0];
  const maxEnd = A.video ? A.t0 + (A.len - A.srcIn) / A.speed : dur();       // where A's file runs out
  P.drag = {id};
  E.content.setPointerCapture(ev.pointerId);
  E.ghost.hidden = false;
  const apply = clientX => {
    let x = timeAtX(clientX);
    x = Math.max(A.t0 + 0.2, Math.min(x, maxEnd, dur() - 0.2));
    const B = base[i0 + 1];
    if (B && x < B.t0 && B.video) x = Math.max(x, B.t0 - B.srcIn / B.speed);   // B cannot start before its own first frame
    ED = normEdits(orig);
    const gone = [];
    let k = i0 + 1;
    while (k < base.length - 1 && x >= base[k].t1 - 0.05) { gone.push(base[k].id); k++; }
    if (gone.length) ED.removed = [...new Set([...(ED.removed || []), ...gone])];
    const nx = base[k];
    if (nx && nx.id !== id) {
      ED.starts[nx.id] = +x.toFixed(3);
      if (nx.video) ED.clips[nx.id] = {...(ED.clips[nx.id] || {}), src_in: +Math.max(0, nx.srcIn + (x - nx.t0) * nx.speed).toFixed(3)};
    }
    recompute(); tlBuild();
    E.ghost.style.left = `${(x * pps()).toFixed(1)}px`;
    E.ghost.querySelector('span').textContent = `${clock(x)}${gone.length ? ` · covers ${gone.join(', ')}` : ''}${x >= maxEnd - 0.01 && A.video ? ` · ${id}'s clip ends here` : ''}`;
  };
  apply(ev.clientX);
  const move = m => apply(m.clientX);
  const up = () => {
    E.content.removeEventListener('pointermove', move); E.content.removeEventListener('pointerup', up); E.content.removeEventListener('pointercancel', up);
    E.ghost.hidden = true; P.drag = null;
    if (snapshot() !== before) commit(`The cut after ${id} moved`, before); else { recompute(); tlBuild(); }
  };
  E.content.addEventListener('pointermove', move); E.content.addEventListener('pointerup', up); E.content.addEventListener('pointercancel', up);
}
function onGrip(e) {
  e.preventDefault();
  const y0 = e.clientY, h0 = E.dock.offsetHeight;
  E.grip.setPointerCapture(e.pointerId);
  E.dock.classList.add('resizing');
  const move = ev => { const h = Math.round(Math.max(170, Math.min(innerHeight * 0.62, h0 + (y0 - ev.clientY)))); P.h = h; E.dock.style.height = `${h}px`; sizeView(); };
  const up = () => { E.grip.removeEventListener('pointermove', move); E.grip.removeEventListener('pointerup', up); E.dock.classList.remove('resizing'); LS.set('kit:vd.tlh', P.h); tlWindow(true); };
  E.grip.addEventListener('pointermove', move); E.grip.addEventListener('pointerup', up);
}
function onCtl(e) {
  const md = e.target.closest('[data-vdmode]'); if (md) { setMode(md.dataset.vdmode); return; }
  const tl = e.target.closest('[data-vdtl]'); if (tl) { V.tl = tl.dataset.vdtl; LS.set('kit:vd.tl', V.tl); tlBuild(); return; }
  const pin = e.target.closest('[data-vpin]'); if (pin) { openNote(pin.dataset.vpin); return; }
  const b = e.target.closest('[data-vdi]'); if (!b) return;
  const a = b.dataset.vdi;
  if (a === 'play') togglePlay();
  else if (a === 'prev') stepShot(-1);
  else if (a === 'next') stepShot(1);
  else if (a === 'zin') zoomTo(P.zf * 1.5);
  else if (a === 'zout') zoomTo(P.zf / 1.5);
  else if (a === 'fit') zoomTo(1);
  else if (a === 'undo') undo(false);
  else if (a === 'redo') undo(true);
  else if (a === 'mute') setMute(!P.muted);
  else if (a === 'full') { const st = E.stage; if (document.fullscreenElement) document.exitFullscreen(); else st.requestFullscreen().catch(() => {}); }
  else if (a === 'speed') { const R = [0.5, 0.75, 1, 1.25, 1.5, 2]; const c = clock_() || E.cut; const i = R.indexOf(c.playbackRate); const r = R[(i + 1) % R.length]; c.playbackRate = r; E.speed.textContent = `${r}x`; }
}

// ---------------------------------------------------------------- the clip chosen (list, timeline, player)
function setCur(sid, opts = {}) {
  if (!sid || !V.byId.has(sid)) return;
  const old = V.cur; V.cur = sid;
  if (old !== sid && UI.list) {
    for (const id of [old, sid]) { const el = id && UI.list.el(`vd:s:${id}`); const c = el && el.querySelector('.vd-shot'); if (c) c.classList.toggle('cur', id === sid); }
  }
  if (opts.reveal && UI.list && V.rowsOf.includes(sid)) UI.list.reveal(`vd:s:${sid}`, !!opts.quiet);
  tlCur();
  if (old !== sid) { if (!(document.activeElement && document.activeElement.classList.contains('vds-ta'))) renderSide(); }
  else updateNoteAt();
  if (!opts.quiet) UI.hash();
}
function openNote(sid) {
  setCur(sid, {reveal: false});
  if (!E) return;
  if (document.activeElement && document.activeElement.classList.contains('vds-ta')) document.activeElement.blur();
  renderSide();
  const ta = E.side.querySelector('.vds-ta');
  if (ta) { ta.scrollIntoView({block: 'center'}); ta.focus(); }
}

// ---------------------------------------------------------------- hover preview in the list
function previewer() { if (!HV.v) { HV.v = document.createElement('video'); HV.v.muted = true; HV.v.loop = true; HV.v.playsInline = true; HV.v.className = 'vd-hv'; } return HV.v; }
function onOver(e) {
  if (!V.hover) return;
  const pic = e.target.closest('[data-vdpic]'); if (!pic || HV.id === pic.dataset.vdpic) return;
  const s = shot(pic.dataset.vdpic); if (!s || !s.video) return;
  clearTimeout(HV.timer);
  HV.timer = setTimeout(() => { const v = previewer(); HV.id = s.id; v.src = s.video.src; v.playbackRate = (SEQ_BY.get(s.id) || {}).speed || baseSpeed(); pic.appendChild(v); v.play().catch(() => {}); }, 300);
}
function onOut(e) {
  const pic = e.target.closest && e.target.closest('[data-vdpic]'); if (!pic && e.target !== HV.v) return;
  if (pic && e.relatedTarget && pic.contains(e.relatedTarget)) return;
  clearTimeout(HV.timer);
  if (HV.v && HV.v.parentNode) { HV.v.pause(); HV.v.removeAttribute('src'); HV.v.load(); HV.v.remove(); }
  HV.id = null;
}

// ---------------------------------------------------------------- the app's hooks
export function init() {
  const vl = $('#vlist');
  vl.addEventListener('mouseover', e => { if (isOn()) onOver(e); });
  vl.addEventListener('mouseout', e => { if (isOn()) onOut(e); });
  $('#scroller').addEventListener('wheel', () => { if (isOn()) P.userScroll = Date.now(); }, {passive: true});
  document.addEventListener('click', e => {
    if (!isOn()) return;
    const f = e.target.closest('[data-vdf]'); if (f) { V.filter = f.dataset.vdf; LS.set('kit:vd.filter', V.filter); renderBar(); UI.relayout(); if (E) tlBuild(); return; }
    const tg = e.target.closest('[data-vdtog]'); if (tg) { const k = tg.dataset.vdtog; V[k] = !V[k]; LS.set(`kit:vd.${k}`, V[k]); renderBar(); return; }
  });
  setInterval(() => { if (isOn() && E && !isPlaying()) updateNoteAt(); }, 700);
}
let pendingShot = null;
export function enter(sid) { pendingShot = sid || null; }
export async function entered() {
  build(); show(true);
  if (!V.data) await load(true); else { recompute(); setSource(); tlBuild(); renderSide(); }
  if (pendingShot && V.byId.has(pendingShot)) { const sid = pendingShot; pendingShot = null; setCur(sid, {reveal: true}); seekShot(sid, false); }
  else { renderSide(); tick(); }
}
export function leave() {
  if (!E) return;
  const c = clock_(); if (c) c.pause();
  P.playing = false;
  E.cut.pause(); E.a.pause(); for (const b of E.bufs) b.pause(); E.sl.pause(); E.sr.pause();
  if (E.sv) E.sv.pause();
  onOut({target: HV.v || document.body, relatedTarget: null});
  show(false);
}
export const hashPart = () => (V.cur ? [V.cur] : []);
export function onQuery() { UI.relayout(); }
export function onClick(e) {
  const nb = e.target.closest('[data-vdnote]'); if (nb) { openNote(nb.dataset.vdnote); return true; }
  const bk = e.target.closest('[data-vdback]'); if (bk) { bringBack(bk.dataset.vdback); return true; }
  const pic = e.target.closest('[data-vdpic]');
  if (pic) { const sid = pic.dataset.vdpic; setCur(sid, {}); seekShot(sid, true); return true; }
  const ln = e.target.closest('[data-vdline]');
  if (ln) { const l = (V.data.lines || []).find(x => x.n === Number(ln.dataset.vdline)); if (l && l.t0 !== undefined) seek(l.t0 + 0.001, true); return true; }
  const w = e.target.closest('.vd-words .w');
  if (w) { const k = Number(w.dataset.wi); const x = V.data.words[k]; if (x) { const sh = e.target.closest('[data-vdshot]'); if (sh) setCur(sh.dataset.vdshot, {}); seek(x.t0 + 0.001, true); } return true; }
  const card = e.target.closest('[data-vdshot]');
  if (card) { const sid = card.dataset.vdshot; setCur(sid, {}); if (!isPlaying()) seekShot(sid, false); return true; }
  return false;
}
export function onKey(e, c) {
  if (e.target.closest && e.target.closest('input, textarea, [contenteditable]')) return false;
  if (VW.isOpen && VW.isOpen()) return false;
  if (c === 'Ctrl+z') { undo(false); return true; }
  if (c === 'Ctrl+Shift+z' || c === 'Ctrl+y') { undo(true); return true; }
  if (c === ' ' || c === 'Space' || c === 'k') { togglePlay(); return true; }
  if (c === 'n') { const e2 = seqAt(now()); const c2 = clock_(); if (c2) c2.pause(); else P.playing = false; if (e2) openNote(e2.id); return true; }
  if (c === 'j' || c === 'Shift+ArrowLeft') { seek(now() - 1); return true; }
  if (c === 'l' || c === 'Shift+ArrowRight') { seek(now() + 1); return true; }
  if (c === 'ArrowLeft' || c === ',') { const cl = clock_(); if (cl) cl.pause(); else P.playing = false; seek(now() - 1 / 30); return true; }
  if (c === 'ArrowRight' || c === '.') { const cl = clock_(); if (cl) cl.pause(); else P.playing = false; seek(now() + 1 / 30); return true; }
  if (c === 'ArrowUp') { stepShot(-1); return true; }
  if (c === 'ArrowDown') { stepShot(1); return true; }
  if (c === 'Home') { seek(0); return true; }
  if (c === 'End') { seek(dur() - 0.05); return true; }
  if (c === '+' || c === '=' || c === 'Shift+=') { zoomTo(P.zf * 1.5); return true; }
  if (c === '-') { zoomTo(P.zf / 1.5); return true; }
  if (c === '0') { zoomTo(1); return true; }
  if (c === 'm') { setMute(!P.muted); return true; }
  if (c === 'w') { V.tl = V.tl === 'words' ? 'pics' : 'words'; LS.set('kit:vd.tl', V.tl); tlBuild(); return true; }
  if (c === 'f') { const st = E && E.stage; if (st) { if (document.fullscreenElement) document.exitFullscreen(); else st.requestFullscreen().catch(() => {}); } return true; }
  if (c === 'Escape') { const cl = clock_(); if (cl) cl.pause(); else P.playing = false; return true; }
  return false;
}
export function tabCount(s) { return V.data ? V.data.counts.shots : s.count || 0; }
export function onResize() { if (isOn()) { UI.relayout(); if (E) { tlZoom(); sizeView(); } } }
