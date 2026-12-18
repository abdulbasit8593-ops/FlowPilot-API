// The Timeline tab = the revision review, side by side (the user, 2026-12-07, replacing the 2026-12-01 card list):
// "I want you to play the revised video and the current video side by side", with real player controls (volume and the
// rest), the notes "that belong to the entire video" at the top, the notes that affect a part of the video as marks on the
// timeline, and NO clips inside the note boxes ("i cant even see them plus i have no idea whats even going on").
//
//   top      the client's notes for the whole video (speed, captions ...): the note, what was done, its status
//   middle   BEFORE (the version the client reviewed) | AFTER (the revised one) | the notes on the timeline, the one
//            playing open; the two videos play together, kept on the same moment (version.sync anchors, words heard in
//            both - tools/timeline_compare.py), so a faster or shorter new cut still lines up
//   bottom   one control bar for both (play, frame and 2 s steps, previous / next note, speed, which side you hear, volume,
//            full screen) and the After video's timeline with every note on it as a numbered block
// Claude writes revisions.json, the page writes revisions_user.json (status, notes, the user's own new notes) and polls
// every 3 s (docs/TIMELINE_TAB.md). Revision times (t, changes[].t0/t1) are on data.times_on (else the newest version).
import {S, UI, section} from './store.js';
import {$, api, esc, icon, store as LS, ago} from './util.js';

const A = p => `/api/kits/${encodeURIComponent(S.slug)}/${p}`;
const D = {data: null, loading: false, polling: false, cur: null, left: null, right: null, hear: 'right', vol: 1, muted: false,
           rate: 1, drafts: {}, composing: false, sig: '', raf: 0, lastHit: null, follow: true, pending: null, ar: {}, ro: null};
// the videos are sized to their own shape (9:16 ads: no black bars beside them); the width left over goes to the notes
const PAD = 10, GAP = 10, HEAD = 26, SIDE_MIN = 340, LANE = 18, LANES_SHOWN = 5;
const ST = {todo: 'To do', doing: 'In progress', done: 'Done', wont: 'Not doing'};
const BY = {client: 'Client', you: 'You', claude: 'Claude'};
const FRAME = 1 / 30;
const SPK = on => `<svg class="ic" viewBox="0 0 256 256" aria-hidden="true"><path d="M155.5 24.8a8 8 0 0 0-8.4.9L77.3 80H32a16 16 0 0 0-16 16v64a16 16 0 0 0 16 16h45.3l69.8 54.3A8 8 0 0 0 160 224V32a8 8 0 0 0-4.5-7.2Z"/>${on
  ? '<path d="M192 96a40 40 0 0 1 0 64M216 72a72 72 0 0 1 0 112" fill="none" stroke="currentColor" stroke-width="16" stroke-linecap="round"/>'
  : '<path d="m184 104 48 48m0-48-48 48" fill="none" stroke="currentColor" stroke-width="16" stroke-linecap="round"/>'}</svg>`;

export const isOn = () => (section() || {}).view === 'timeline';
const revs = () => (D.data ? D.data.revisions : []);
const byId = id => revs().find(r => r.id === id) || null;
const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
const fmt = t => { t = Math.max(0, Number(t) || 0); const m = Math.floor(t / 60); return `${m}:${String(Math.floor(t - m * 60)).padStart(2, '0')}`; };
const fmt1 = t => { t = Math.max(0, Number(t) || 0); const m = Math.floor(t / 60), s = t - m * 60; return `${m}:${s.toFixed(1).padStart(4, '0')}`; };
const fileUrl = p => A(`file?path=${encodeURIComponent(p)}`);

// ---------------------------------------------------------------- versions and keeping the two in step
const versions = () => (D.data ? D.data.versions || [] : []);
const vById = id => versions().find(v => v.id === id) || null;
const reviewed = () => versions().find(v => v.role === 'reviewed') || null;
const newest = () => { const vs = versions().filter(v => v.role !== 'reviewed'); return vs[vs.length - 1] || versions()[versions().length - 1] || null; };
const base = () => vById(D.data && D.data.times_on) || newest();          // the version the revision times are on
const durOf = v => (v && v.duration) || 1;
const vname = v => !v ? '' : v.role === 'reviewed' ? (v.label || 'What the client reviewed') : (v.label || v.id);
function anchors(v) {                                                       // [[t_reviewed, t_v]]
  const r = reviewed();
  if (!v || !r || v.id === r.id) return null;                               // identity
  const an = v.sync && v.sync.to === r.id ? v.sync.anchors : null;
  if (an && an.length >= 2) return an;
  return Math.abs(durOf(v) - durOf(r)) < 0.5 ? null : [[0, 0], [durOf(r), durOf(v)]];   // same length: same timing
}
function interp(pairs, x, i, j) {                                           // straight lines between anchors, slope 1 past the ends
  if (!pairs) return x;
  if (x <= pairs[0][i]) return Math.max(0, pairs[0][j] + (x - pairs[0][i]));
  const last = pairs[pairs.length - 1];
  if (x >= last[i]) return last[j] + (x - last[i]);
  let lo = 0, hi = pairs.length - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (pairs[m][i] <= x) lo = m; else hi = m; }
  const a = pairs[lo], b = pairs[hi];
  return a[j] + (x - a[i]) * (b[j] - a[j]) / ((b[i] - a[i]) || 1);
}
const toRef = (v, t) => interp(anchors(v), t, 1, 0);
const fromRef = (v, t) => interp(anchors(v), t, 0, 1);
const mapT = (vFrom, t, vTo) => (!vFrom || !vTo || vFrom.id === vTo.id) ? t : fromRef(vTo, toRef(vFrom, t));

// where a note sits: every place it changed, [[version its times are on, t0, t1], ...] (a note like "the belly looks
// pregnant again at 0:11, 0:13, 0:35 ..." is several places, each its own block on the line - not one bar across them)
function spans(r) {
  if (r.mine) { const v = vById(r.version) || base(); return [[v, r.t, r.end || r.t + 2]]; }
  const ch = (r.changes || []).filter(c => c.t0 != null).sort((a, b) => a.t0 - b.t0);
  if (ch.length) return ch.map(c => [base(), c.t0, c.t1 != null ? c.t1 : c.t0 + 2]);
  return [[base(), r.t, r.end || r.t + 2]];
}
const span = r => spans(r)[0];
function rangesOn(r, v) { return spans(r).map(([bv, a, b]) => { const x = mapT(bv, a, v), y = mapT(bv, b, v); return [x, Math.max(y, x + 0.6)]; }); }
const rangeOn = (r, v) => rangesOn(r, v)[0];
function clientTime(r) {                                                    // the client's own time (their Frame.io note)
  const m = /(\d{1,2}:\d{2}(?:\.\d+)?)/.exec(r.label || '');
  if (m && !r.mine) return m[1].replace(/^0(\d:)/, '$1');
  const [bv, a] = span(r); return reviewed() ? fmt(toRef(bv, a)) : null;
}
const whole = () => revs().filter(r => r.scope === 'whole');
const parts = () => { const vr = vById(D.right); return revs().filter(r => r.scope !== 'whole').sort((a, b) => rangeOn(a, vr)[0] - rangeOn(b, vr)[0]); };

// ---------------------------------------------------------------- data
function pickSides() {
  const vs = versions(); if (!vs.length) return;
  const keep = id => id && vs.some(v => v.id === id);
  if (!keep(D.left)) D.left = LS.get(`kit:${S.slug}:cmp.left`, null);
  if (!keep(D.right)) D.right = LS.get(`kit:${S.slug}:cmp.right`, null);
  if (!keep(D.left)) D.left = (reviewed() || vs[0]).id;
  if (!keep(D.right)) D.right = (newest() || vs[vs.length - 1]).id;
}
async function load() {
  if (D.loading) return;
  D.loading = true;
  try { D.data = await api(A('timeline')); pickSides(); }
  catch (e) { UI.toast(`Timeline not loaded: ${e.message}`, 'bad'); }
  finally { D.loading = false; }
  if (isOn()) renderAll();
}
export async function poll() {
  if (!isOn() || D.polling || !D.data) return;
  D.polling = true;
  try {
    const d = await api(A(`timeline?since=${encodeURIComponent(D.data.rev)}`));
    if (!d.same) { D.data = d; pickSides(); renderNotes(); renderBar(); UI.renderChrome(); }
  } catch (e) { /* the next poll tries again */ }
  finally { D.polling = false; }
}
async function post(body, okMsg) {
  try { await api(A('timeline'), {method: 'POST', body}); if (okMsg) UI.toast(okMsg, 'ok'); D.data = await api(A('timeline')); renderNotes(); renderBar(); UI.renderChrome(); return true; }
  catch (e) { UI.toast(e.message, 'bad'); return false; }
}

export const counts = () => (D.data ? D.data.counts : null);
export function enter(id) { if (id) D.cur = id; }
export function entered() {
  document.documentElement.classList.add('tl-mode');
  $('#tl').hidden = false;
  if (!D.data) { $('#tl').innerHTML = '<div class="ss-note muted">Opening the revisions…</div>'; load(); return; }
  renderAll();
}
export function leave() {
  document.documentElement.classList.remove('tl-mode');
  pause();
  if (D.ro) { D.ro.disconnect(); D.ro = null; }
  $('#tl').hidden = true;
}
export const hashPart = () => [D.cur].filter(Boolean);
export function onQuery() { if (isOn()) renderNotes(); }

// ---------------------------------------------------------------- how many are done (top of the notes panel; it is also the
// colour key of the line). The kit's own bar above the page stays hidden on this tab: its height goes to the videos.
export function renderBar() {
  const bar = $('#tlbar'); if (bar) bar.hidden = true;
  const h = $('#cmphead'); if (!h || !D.data) return;
  const c = D.data.counts;
  const html = `<span class="cmp-count"><b>${c.all}</b> client note${c.all === 1 ? '' : 's'}</span>
    <span class="cmp-key"><i class="cmp-dot st-done"></i>${c.done} done</span><span class="cmp-key"><i class="cmp-dot st-todo"></i>${c.open} to do</span>${c.wont ? `<span class="cmp-key"><i class="cmp-dot st-wont"></i>${c.wont} not doing</span>` : ''}
    <span class="grow"></span><button class="btn sm" id="cmpadd" title="Put your own note on the After video at this moment (N)">${icon('chat-circle-text')}Add a note <kbd>N</kbd></button>`;
  if (h.dataset.h !== html) { h.dataset.h = html; h.innerHTML = html; }
}

// ---------------------------------------------------------------- the page
function verOptions(sel) {
  return versions().map(v => `<option value="${esc(v.id)}"${v.id === sel ? ' selected' : ''}>${esc(vname(v))}${v.date ? ' · ' + esc(v.date) : ''}</option>`).join('');
}
function pane(side) {
  const v = vById(side === 'left' ? D.left : D.right);
  const tag = side === 'left' ? 'Before' : 'After';
  const src = v && v.video ? fileUrl(v.video) : '';
  return `<div class="cmp-pane cmp-${side}" data-side="${side}">
    <div class="cmp-ph"><b class="cmp-tag">${tag}</b>${versions().length > 2 ? `<select class="cmp-ver" data-side="${side}" title="Which version plays here">${verOptions(v && v.id)}</select>` : `<span class="cmp-vname" title="${esc(vname(v))}">${esc(vname(v))}</span>`}</div>
    <div class="cmp-vid">${src ? `<video id="cmpv-${side}" playsinline preload="auto" src="${esc(src)}"></video>` : `<div class="cmp-empty">No video for this version yet.</div>`}
      <button class="cmp-hear${D.hear === side ? ' on' : ''}" data-hear="${side}" title="${D.hear === side ? 'You hear this side' : 'Hear this side instead (H)'}">${SPK(D.hear === side)}</button></div>
  </div>`;
}
function renderAll() {
  if (!D.data) return;
  D.sig = '';
  if (!versions().length && !revs().length) {
    if (D.ro) { D.ro.disconnect(); D.ro = null; }
    $('#tl').innerHTML = `<div class="ss-note" style="padding:28px 24px">${icon('info')} <div><b>Timeline / Revisions</b> — ${esc(D.data.statusNote || 'No revision comparison was completed here for this project.')}</div></div>`;
    return;
  }
  $('#tl').innerHTML = `<div class="rvw" id="rvw">
    <div class="rvw-main" id="rvwmain">
      <div class="cmp-stage" id="cmpstage">${pane('left')}${pane('right')}</div>
      <aside class="cmp-side" id="cmpside"><div class="cmp-head" id="cmphead"></div><section class="cmp-whole" id="cmpwhole" hidden></section><div id="cmplist"></div></aside>
    </div>
    <div class="cmp-ctl" id="cmpctl">
      <div class="cmp-btns">
        <button class="ibtn" data-act="prev" title="Previous note (K)">${icon('caret-left')}${icon('caret-left')}</button>
        <button class="ibtn" data-act="back" title="Back 2 s (←)">${icon('arrow-counter-clockwise')}</button>
        <button class="ibtn" data-act="fback" title="One frame back (,)">${icon('caret-left')}</button>
        <button class="ibtn cmp-play" data-act="play" id="cmpplay" title="Play / pause both (Space)">${icon('play-fill')}</button>
        <button class="ibtn" data-act="ffwd" title="One frame on (.)">${icon('caret-right')}</button>
        <button class="ibtn" data-act="fwd" title="On 2 s (→)">${icon('arrow-clockwise')}</button>
        <button class="ibtn" data-act="next" title="Next note (J)">${icon('caret-right')}${icon('caret-right')}</button>
      </div>
      <span class="cmp-time"><span title="Where the Before video is (the client's own time when Before is the version they reviewed)"><span class="faint">Before</span> <b id="cmptl">0:00.0</b></span>
        <span title="Where the After video is"><span class="faint">After</span> <b id="cmptime">0:00.0</b><span class="faint"> / ${fmt(durOf(vById(D.right)))}</span></span></span>
      <span class="grow"></span>
      <label class="cmp-rate" title="Playback speed"><span class="faint">Speed</span> <select id="cmprate">${[0.5, 0.75, 1, 1.25, 1.5, 2].map(r => `<option value="${r}"${r === D.rate ? ' selected' : ''}>${r}x</option>`).join('')}</select></label>
      <span class="cmp-vol" title="Volume. Click the speaker on a video to hear that side (H): one side at a time, so the two sounds do not mix.">
        <button class="ibtn" data-act="mute" id="cmpmute" title="Mute (M)">${SPK(!D.muted)}</button>
        <input type="range" id="cmpvol" min="0" max="1" step="0.02" value="${D.muted ? 0 : D.vol}"></span>
      <button class="ibtn" data-act="full" title="Full screen (F)">${icon('arrows-out')}</button>
    </div>
    <div class="cmp-track" id="cmptrack" title="The After video's line: every place a note changed. Click a block, or anywhere, to go there."></div>
  </div>`;
  if (D.ro) D.ro.disconnect();
  D.ro = new ResizeObserver(() => { fit(); renderTrack(); });
  D.ro.observe($('#rvwmain'));
  fit();
  wire();
  renderNotes();
  renderBar();
  if (D.cur) setTimeout(() => select(D.cur, {seek: true, scroll: true}), 80);
}
// both videos as big as the height allows, in their own shape; the notes panel gets the rest (at least SIDE_MIN px)
function fit() {
  const m = $('#rvwmain'); if (!m) return;
  const H = Math.max(120, m.clientHeight - PAD * 2 - HEAD);
  const sides = ['left', 'right'], a = sides.map(s => D.ar[s] || 9 / 16);
  const room = m.clientWidth - SIDE_MIN - PAD * 2 - GAP;
  const k = clamp(room / ((a[0] + a[1]) * H), 0.15, 1);
  sides.forEach((s, i) => {
    const p = m.querySelector(`.cmp-pane[data-side="${s}"]`); if (!p) return;
    const w = Math.floor(a[i] * H * k);
    p.style.width = `${w}px`;
    p.querySelector('.cmp-vid').style.height = `${Math.floor(w / a[i])}px`;
  });
}

// ---------------------------------------------------------------- the notes: whole video on top, the rest beside and on the track
function statusSel(r) {
  return `<label class="cmp-st st-${r.status}" title="${r.status_by === 'you' ? 'Set by you' : 'Status'}"><select data-status="${esc(r.id)}">${Object.entries(ST).map(([k, l]) => `<option value="${k}"${k === r.status ? ' selected' : ''}>${l}</option>`).join('')}</select></label>`;
}
function notesHtml(r) {
  const ns = (r.notes || []).map(n => `<div class="cmp-note by-${esc(n.by)}"><b>${esc(BY[n.by] || n.by)}</b> <span class="faint">${esc(n.at ? ago(n.at) : '')}</span>${n.mine ? ` <button class="linkish" data-unnote="${esc(n.id)}" data-rid="${esc(r.id)}">remove</button>` : ''}<p>${esc(n.text)}</p></div>`).join('');
  return `<div class="cmp-notes">${ns}<div class="cmp-nadd"><textarea rows="1" data-draft="${esc(r.id)}" placeholder="Write a note about this…">${esc(D.drafts[r.id] || '')}</textarea><button class="btn sm" data-addnote="${esc(r.id)}">Add</button>${r.mine ? `<button class="btn sm" data-withdraw="${esc(r.id)}">Take off</button>` : ''}</div></div>`;
}
function wholeHtml() {
  const ws = whole();
  if (!ws.length) return '';
  return `<div class="cmp-h">For the whole video <span class="faint">${ws.length}</span></div><div class="cmp-wlist">${ws.map(r => `<div class="cmp-wn st-${r.status}" data-rid="${esc(r.id)}">
      <span class="cmp-num">${esc(r.n || '')}</span>
      <div class="cmp-wtext"><p class="cmp-said">${esc(r.text || '')}</p>${r.did ? `<p class="cmp-did"><span>What we changed:</span> ${esc(r.did)}</p>` : ''}
        ${(r.notes || []).length ? `<details><summary>${r.notes.length} note${r.notes.length === 1 ? '' : 's'}</summary>${notesHtml(r)}</details>` : ''}</div>
      ${statusSel(r)}</div>`).join('')}</div>`;
}
function rowHtml(r) {
  const [a] = rangeOn(r, vById(D.right));
  const ct = clientTime(r);
  return `<div class="cmp-row st-${r.status}${r.id === D.cur ? ' on' : ''}" data-rid="${esc(r.id)}">
    <button class="cmp-rhead" data-pick="${esc(r.id)}">
      <span class="cmp-num">${esc(r.n || (r.mine ? 'You' : ''))}</span>
      <span class="cmp-when">${ct ? `<span title="The client's time, on the video they reviewed">${esc(ct)}</span><span class="faint"> → </span>` : ''}<b title="The same moment in the After video">${fmt(a)}</b></span>
      <span class="cmp-sum">${esc(r.text || '')}</span>
      <span class="cmp-dot st-${r.status}" title="${ST[r.status] || ''}"></span>
    </button>
    <div class="cmp-body">
      <div class="cmp-lab">${r.mine ? 'Your note' : 'The client said'}</div>
      <p class="cmp-said">${esc(r.text || '')}</p>
      ${r.did ? `<div class="cmp-lab">What we changed</div><p class="cmp-did">${esc(r.did)}</p>` : ''}
      ${rangesOn(r, vById(D.right)).length > 1 ? `<div class="cmp-lab">The places in the After video</div><div class="cmp-places">${rangesOn(r, vById(D.right)).map(([x]) => `<button class="cmp-place" data-at="${x.toFixed(2)}">${fmt(x)}</button>`).join('')}</div>` : ''}
      <div class="cmp-brow">${statusSel(r)}<button class="linkish" data-replay="${esc(r.id)}">Play this part again</button></div>
      ${notesHtml(r)}
    </div>
  </div>`;
}
function renderNotes() {
  if (!D.data || !$('#cmplist')) return;
  const focus = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.draft : null;
  const sig = `${D.data.rev}|${D.cur}|${D.right}|${D.left}|${S.query || ''}`;
  if (sig !== D.sig) {
    D.sig = sig;
    const w = $('#cmpwhole'); const wh = wholeHtml(); w.innerHTML = wh; w.hidden = !wh;
    const q = (S.query || '').trim().toLowerCase();
    const ps = parts().filter(r => !q || [r.text, r.did, ...(r.notes || []).map(n => n.text)].join(' ').toLowerCase().includes(q));
    const side = $('#cmpside'); const top = side.scrollTop;
    const noteBanner = D.data.statusNote ? `<p class="muted small" style="margin:6px 0 10px">${esc(D.data.statusNote)}</p>` : '';
    $('#cmplist').innerHTML = `${noteBanner}<div class="cmp-h">On the timeline <span class="faint">${ps.length}</span></div>${ps.length
      ? `<div class="cmp-cols"><span></span><span>Client → After</span><span>The note</span></div>${ps.map(rowHtml).join('')}` : '<p class="muted small">No note here.</p>'}`;
    side.scrollTop = top;
    if (focus) { const ta = document.querySelector(`textarea[data-draft="${CSS.escape(focus)}"]`); if (ta) { ta.focus(); ta.selectionStart = ta.selectionEnd = ta.value.length; } }
    D.lastHit = null;
  }
  renderTrack();
}
function renderTrack() {
  const box = $('#cmptrack'); const vr = vById(D.right); if (!box || !vr) return;
  const dur = durOf(vr);
  const pc = t => `${clamp(t / dur * 100, 0, 100)}%`;
  const stepT = dur > 240 ? 30 : dur > 90 ? 10 : 5;
  let ruler = ''; for (let t = 0; t <= dur + 0.01; t += stepT) ruler += `<span class="cmp-tick" style="left:${pc(t)}">${fmt(t)}</span>`;
  // one block per place a note changed, wide enough for its number; blocks that would touch go to the next row
  const tw = Math.max(300, box.clientWidth - 24);
  const minW = r => dur * (10 + 6.6 * String(r.n || '•').length) / tw;   // wide enough for its number ("#2", "H2 #18")
  const all = parts().flatMap(r => rangesOn(r, vr).map(([a, b]) => ({r, a, b}))).sort((x, y) => x.a - y.a);
  const lanes = []; const blocks = all.map(({r, a, b}) => {
    const w = Math.max(b - a, minW(r)); let lane = 0; while (lanes[lane] != null && a < lanes[lane] + dur * 3 / tw) lane++; lanes[lane] = a + w;
    return `<button class="cmp-blk st-${r.status}${r.id === D.cur ? ' on' : ''}" data-rid="${esc(r.id)}" data-at="${a.toFixed(2)}" style="left:${pc(a)};width:${(w / dur * 100).toFixed(3)}%;top:${lane * LANE}px" title="${esc(`${r.n ? r.n + ' · ' : ''}${fmt(a)} · ${ST[r.status] || ''}\n${r.text || ''}`)}">${esc(r.n || '•')}</button>`;
  }).join('');
  const n = Math.max(1, lanes.length);
  box.innerHTML = `<div class="cmp-tin" id="cmptin"><div class="cmp-ruler">${ruler}</div><div class="cmp-lanes" style="height:${Math.min(n, LANES_SHOWN) * LANE}px"><div style="position:relative;height:${n * LANE}px">${blocks}</div></div><div class="cmp-line" id="cmpph"></div><div class="cmp-hover" id="cmphover" hidden></div></div>`;
  D.lastHit = null;
  paint();
}

// ---------------------------------------------------------------- the two players
const vid = side => $(`#cmpv-${side}`);
const master = () => (D.hear === 'left' && vid('left') ? 'left' : 'right');
const other = s => (s === 'left' ? 'right' : 'left');
const vOf = side => vById(side === 'left' ? D.left : D.right);
function rightTime() {                                     // the After time (the track and the notes use it)
  const m = master(), el = vid(m); if (!el) return 0;
  return m === 'right' ? el.currentTime : mapT(vOf('left'), el.currentTime, vOf('right'));
}
function wire() {
  for (const side of ['left', 'right']) {
    const el = vid(side); if (!el) continue;
    el.addEventListener('click', togglePlay);
    el.addEventListener('loadedmetadata', () => {
      if (el.videoWidth && el.videoHeight) { const ar = el.videoWidth / el.videoHeight; if (Math.abs(ar - (D.ar[side] || 0)) > 0.01) { D.ar[side] = ar; fit(); } }
      if (side === 'right' && D.pending != null) { const t = D.pending; D.pending = null; seekRight(t); }
      else align(true);
      paint();
    });
    el.addEventListener('ended', () => { if (side === master()) pause(); });
  }
  applySound();
  $('#cmprate').addEventListener('change', e => { D.rate = Number(e.target.value); const m = vid(master()); if (m) m.playbackRate = D.rate; });
  $('#cmpvol').addEventListener('input', e => { D.vol = Number(e.target.value); D.muted = D.vol === 0; applySound(); });
  const track = $('#cmptrack');
  track.addEventListener('pointerdown', e => {
    if (e.target.closest('.cmp-blk') || !e.target.closest('#cmptin')) return;
    const box = $('#cmptin').getBoundingClientRect();
    const go = ev => seekRight(clamp((ev.clientX - box.left) / box.width, 0, 1) * durOf(vById(D.right)));
    go(e);
    const mv = ev => go(ev), up = () => { removeEventListener('pointermove', mv); removeEventListener('pointerup', up); };
    addEventListener('pointermove', mv); addEventListener('pointerup', up);
  });
  track.addEventListener('mousemove', e => {
    const h = $('#cmphover'), box = $('#cmptin'); if (!h || !box) return;
    const b = box.getBoundingClientRect(); const x = clamp((e.clientX - b.left) / b.width, 0, 1);
    h.style.left = `${x * 100}%`; h.textContent = fmt1(x * durOf(vById(D.right))); h.hidden = false;
  });
  track.addEventListener('mouseleave', () => { const h = $('#cmphover'); if (h) h.hidden = true; });
}
function applySound() {
  for (const side of ['left', 'right']) {
    const el = vid(side); if (!el) continue;
    const heard = side === master();
    el.muted = !heard || D.muted; el.volume = clamp(D.vol, 0, 1);
    if (heard) el.playbackRate = D.rate;
  }
  for (const b of document.querySelectorAll('.cmp-sound [data-hear]')) b.classList.toggle('on', b.dataset.hear === D.hear);
  for (const b of document.querySelectorAll('.cmp-hear')) { b.classList.toggle('on', b.dataset.hear === D.hear); b.innerHTML = SPK(b.dataset.hear === D.hear); }
  const mb = $('#cmpmute'); if (mb) mb.innerHTML = SPK(!D.muted);
  const vol = $('#cmpvol'); if (vol) vol.value = D.muted ? 0 : D.vol;
}
function playing() { const m = vid(master()); return !!(m && !m.paused); }
function togglePlay() { if (playing()) pause(); else play(); }
function play() {
  const m = vid(master()); if (!m) return;
  align(true);
  m.playbackRate = D.rate;
  m.play().catch(() => {});
  const f = vid(other(master())); if (f && !f.classList.contains('over')) f.play().catch(() => {});
  const b = $('#cmpplay'); if (b) b.innerHTML = icon('pause');
  if (!D.raf) D.raf = requestAnimationFrame(tick);
}
function pause() {
  for (const s of ['left', 'right']) { const el = vid(s); if (el) el.pause(); }
  cancelAnimationFrame(D.raf); D.raf = 0;
  align(true);
  const b = $('#cmpplay'); if (b) b.innerHTML = icon('play-fill');
  paint();
}
function align(hard) {                                     // the follower on the master's moment
  const ms = master(), fs = other(ms), m = vid(ms), f = vid(fs); if (!m || !f) return;
  const t = mapT(vOf(ms), m.currentTime, vOf(fs));
  const end = f.duration || durOf(vOf(fs));
  if (t >= end - 0.04) { if (!f.paused) f.pause(); if (hard) f.currentTime = Math.max(0, end - 0.04); f.classList.add('over'); return; }
  f.classList.remove('over');
  if (hard || Math.abs(f.currentTime - t) > 0.25) f.currentTime = Math.max(0, t);
  if (!m.paused) {
    const slope = clamp((mapT(vOf(ms), m.currentTime + 0.5, vOf(fs)) - t) / 0.5, 0.25, 4);
    const want = clamp(m.playbackRate * slope * (1 + clamp(t - f.currentTime, -0.2, 0.2)), 0.25, 4);
    if (Math.abs(f.playbackRate - want) > 0.01) f.playbackRate = want;
    if (f.paused) f.play().catch(() => {});
  }
}
function tick() {
  D.raf = 0;
  align(false);
  paint();
  if (playing()) D.raf = requestAnimationFrame(tick); else { const b = $('#cmpplay'); if (b) b.innerHTML = icon('play-fill'); }
}
function seekRight(t) {                                    // go to an After moment (both sides)
  const r = vid('right'); if (!r) return;
  if (r.readyState < 1) { D.pending = t; return; }
  t = clamp(t, 0, (r.duration || durOf(vById(D.right))) - 0.03);
  if (master() === 'right') r.currentTime = t;
  else { const l = vid('left'); if (l) l.currentTime = Math.max(0, mapT(vOf('right'), t, vOf('left'))); }
  align(true); paint();
}
function nudge(dt) { const was = playing(); const small = Math.abs(dt) < 0.1; if (small) pause(); seekRight(rightTime() + dt); if (was && !small) play(); }
function paint() {
  const vr = vById(D.right), vl = vById(D.left); if (!vr) return;
  const tr = rightTime(), tl = vl ? mapT(vr, tr, vl) : 0;
  const t = $('#cmptime'); if (t) t.textContent = fmt1(vid('right') ? vid('right').currentTime : tr);
  const cl = $('#cmptl'); if (cl) cl.textContent = fmt1(vid('left') ? vid('left').currentTime : tl);
  const ph = $('#cmpph'); if (ph) ph.style.left = `${clamp(tr / durOf(vr) * 100, 0, 100)}%`;
  // the note playing now: marked on the track and in the list; while it plays the list opens it and follows
  const hit = parts().find(r => rangesOn(r, vr).some(([a, b]) => tr >= a - 0.05 && tr < b));
  const id = hit ? hit.id : null;
  if (id !== D.lastHit) {
    D.lastHit = id;
    for (const b of document.querySelectorAll('.cmp-blk.now, .cmp-row.now')) b.classList.remove('now');
    if (id) {
      for (const b of document.querySelectorAll(`[data-rid="${CSS.escape(id)}"]`)) if (b.matches('.cmp-blk, .cmp-row')) b.classList.add('now');
      if (playing() && D.follow && id !== D.cur) select(id, {scroll: true, quiet: true});
    }
  }
}

// ---------------------------------------------------------------- picking a note, adding notes
function select(id, opts = {}) {
  const r = byId(id); if (!r) return;
  D.cur = id;
  for (const el of document.querySelectorAll('.cmp-row.on, .cmp-blk.on')) el.classList.remove('on');
  for (const el of document.querySelectorAll(`[data-rid="${CSS.escape(id)}"]`)) if (el.matches('.cmp-row, .cmp-blk')) el.classList.add('on');
  if (D.data) D.sig = `${D.data.rev}|${D.cur}|${D.right}|${D.left}|${S.query || ''}`;
  if (opts.scroll) { const row = document.querySelector(`.cmp-row[data-rid="${CSS.escape(id)}"]`); const side = $('#cmpside');
    if (row && side) { const b = side.getBoundingClientRect(), rr = row.getBoundingClientRect(); if (rr.top < b.top || rr.bottom > b.bottom) side.scrollTo({top: side.scrollTop + rr.top - b.top - 30, behavior: 'smooth'}); } }
  if (opts.seek && r.scope !== 'whole') { const [a] = rangeOn(r, vById(D.right)); seekRight(Math.max(0, a - 0.4)); if (opts.play) play(); }
  if (!opts.quiet && UI.hash) UI.hash();
}
function step(dir) {
  const ps = parts(); if (!ps.length) return;
  const vr = vById(D.right), t = rightTime();
  const starts = ps.map(r => rangeOn(r, vr)[0]);
  let i = dir > 0 ? starts.findIndex(a => a > t + 0.5) : starts.map((a, k) => [a, k]).filter(([a]) => a < t - 1).map(([, k]) => k).pop();
  if (i == null || i < 0) i = dir > 0 ? ps.length - 1 : 0;
  select(ps[i].id, {seek: true, scroll: true});
}
function switchSide(side, id) {
  const oldR = vById(D.right), t = rightTime(), was = playing();
  pause();
  if (side === 'left') D.left = id; else D.right = id;
  LS.set(`kit:${S.slug}:cmp.${side}`, id);
  const nt = side === 'right' ? mapT(oldR, t, vById(id)) : t;
  renderAll();
  D.pending = nt;                                          // used when the After video has loaded
  setTimeout(() => { const r = vid('right'); if (r && r.readyState >= 1 && D.pending != null) { D.pending = null; seekRight(nt); } if (was) play(); }, 200);
}
function openCompose() {
  pause();
  const t = rightTime();
  const side = $('#cmpside'), head = $('#cmphead'); if (!side || !head) return;
  D.composing = true; D.composeT = t;
  const old = $('#cmpcompose'); if (old) old.remove();
  const box = document.createElement('div');
  box.className = 'cmp-compose'; box.id = 'cmpcompose';
  box.innerHTML = `<div class="cmp-lab">Your note at ${fmt1(t)} of the After video</div><textarea id="cmpcta" rows="3" placeholder="What should change here?"></textarea>
    <div class="cmp-brow"><button class="btn primary sm" id="cmpcsave">Put it on the timeline <kbd>Enter</kbd></button><button class="btn sm" id="cmpcclose">Cancel <kbd>Esc</kbd></button></div>`;
  head.after(box); side.scrollTop = 0;
  const ta = $('#cmpcta'); ta.focus();
  $('#cmpcsave').addEventListener('click', saveCompose);
  $('#cmpcclose').addEventListener('click', closeCompose);
  ta.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); saveCompose(); } else if (e.key === 'Escape') { e.preventDefault(); closeCompose(); } e.stopPropagation(); });
}
function closeCompose() { D.composing = false; const b = $('#cmpcompose'); if (b) b.remove(); }
async function saveCompose() {
  const text = ($('#cmpcta') || {}).value || '';
  if (!text.trim()) { UI.toast('Write what should change first.', 'bad'); return; }
  const t = D.composeT; closeCompose();
  if (!(await post({action: 'add', t, text, version: D.right}, 'Your note is on the timeline.'))) openCompose();
}
async function addNote(id) {
  const ta = document.querySelector(`textarea[data-draft="${CSS.escape(id)}"]`);
  const text = ta ? ta.value : '';
  if (!text.trim()) { UI.toast('Write the note first.', 'bad'); return; }
  delete D.drafts[id];
  if (!(await post({action: 'note', id, text}, 'Note added.'))) D.drafts[id] = text;
}
function fullscreen() {
  const el = $('#rvw'); if (!el) return;
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {}); else el.requestFullscreen().catch(() => {});
}

// ---------------------------------------------------------------- keys (when not typing)
export function onKey(e, c) {
  if (!isOn()) return false;
  const tg = e.target || {};
  const typing = tg.tagName === 'TEXTAREA' || (tg.tagName === 'INPUT' && tg.type !== 'range') || tg.tagName === 'SELECT';
  if (typing) return false;
  const k = (c || '').replace('Shift+', '').toLowerCase();
  if (c === ' ' || c === 'Space') { togglePlay(); return true; }
  if (c === 'Shift+ArrowLeft' || k === ',') { nudge(-FRAME); return true; }
  if (c === 'Shift+ArrowRight' || k === '.') { nudge(FRAME); return true; }
  if (c === 'ArrowLeft') { nudge(-2); return true; }
  if (c === 'ArrowRight') { nudge(2); return true; }
  if (k === 'j' || c === 'ArrowDown') { step(1); return true; }
  if (k === 'k' || c === 'ArrowUp') { step(-1); return true; }
  if (k === 'n') { openCompose(); return true; }
  if (k === 'm') { D.muted = !D.muted; applySound(); return true; }
  if (k === 'h') { const was = playing(); if (was) pause(); D.hear = other(D.hear); applySound(); if (was) play(); return true; }
  if (k === 'f') { fullscreen(); return true; }
  return false;
}

export function init() {
  document.addEventListener('click', e => {
    if (!isOn()) return;
    const act = e.target.closest('[data-act]');
    if (act) { const a = act.dataset.act;
      if (a === 'play') togglePlay(); else if (a === 'back') nudge(-2); else if (a === 'fwd') nudge(2);
      else if (a === 'fback') nudge(-FRAME); else if (a === 'ffwd') nudge(FRAME); else if (a === 'prev') step(-1); else if (a === 'next') step(1);
      else if (a === 'mute') { D.muted = !D.muted; if (!D.muted && D.vol === 0) D.vol = 1; applySound(); } else if (a === 'full') fullscreen();
      return; }
    const hr = e.target.closest('[data-hear]'); if (hr) { const was = playing(); if (was) pause(); D.hear = hr.dataset.hear; applySound(); if (was) play(); return; }
    if (e.target.closest('#cmpadd')) { openCompose(); return; }
    const blk = e.target.closest('.cmp-blk, .cmp-place');
    if (blk) { const id = blk.dataset.rid || (blk.closest('[data-rid]') || {}).dataset.rid;   // that very place, then play
      if (id && id !== D.cur) { select(id, {scroll: true}); D.sig = ''; renderNotes(); }
      seekRight(Math.max(0, Number(blk.dataset.at) - 0.4)); play(); return; }
    const pk = e.target.closest('[data-pick]');
    if (pk) { const id = pk.dataset.pick;
      if (D.cur === id) { D.cur = null; D.sig = ''; renderNotes(); return; }   // click the open one again: it closes
      select(id, {seek: true}); D.sig = ''; renderNotes(); return; }
    const rp = e.target.closest('[data-replay]'); if (rp) { select(rp.dataset.replay, {seek: true, play: true}); return; }
    const an = e.target.closest('[data-addnote]'); if (an) { addNote(an.dataset.addnote); return; }
    const un = e.target.closest('[data-unnote]'); if (un) { post({action: 'unnote', id: un.dataset.rid, note: un.dataset.unnote}, 'Note removed.'); return; }
    const wd = e.target.closest('[data-withdraw]'); if (wd) { if (confirm('Take your note off the timeline?')) post({action: 'withdraw', id: wd.dataset.withdraw}, 'Taken off.'); return; }
  });
  document.addEventListener('change', e => {
    if (!isOn()) return;
    const s = e.target.closest('select[data-status]'); if (s) { post({action: 'status', id: s.dataset.status, status: s.value}, `Marked ${ST[s.value].toLowerCase()}.`); return; }
    const vs = e.target.closest('select.cmp-ver'); if (vs) switchSide(vs.dataset.side, vs.value);
  });
  document.addEventListener('input', e => {
    const ta = e.target.closest && e.target.closest('textarea[data-draft]'); if (ta) { D.drafts[ta.dataset.draft] = ta.value; ta.style.height = 'auto'; ta.style.height = `${Math.min(160, ta.scrollHeight)}px`; }
  });
  document.addEventListener('keydown', e => {
    const ta = e.target.closest && e.target.closest('textarea[data-draft]');
    if (ta && e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); e.stopPropagation(); addNote(ta.dataset.draft); }
  }, true);
}
