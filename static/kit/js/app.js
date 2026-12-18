// The kit app: /kits/ (every kit) and /kits/<slug> (one kit). Boots the store, the list, the viewer and the keys,
// and keeps the page in step with the server through one light poll (docs/UI_ARCHITECTURE.md).
import {S, UI, item, part, section, viewKeys, bumpView, applyModel, counts, FILTERS, REDO_KINDS, takeId} from './store.js';
import {$, api, esc, icon, ago, store as LS} from './util.js';
import {VList} from './list.js';
import {itemCard, groupRow, endRow, tileId, stripClass, activePart} from './card.js';
import {keyHint} from './keymap.js';
import * as A from './actions.js';
import * as INS from './inspector.js';
import {initKeys, escape} from './keys.js';
import {loadAnalysis, analysisHtml, toggleAnalysis} from './analysis.js';
import * as NOTES from './notes.js';
import * as SCN from './scenes.js';
import * as DOC from './document.js';
import * as TL from './timeline.js';
import * as UP4 from './up4k.js';
import * as AUD from './audio.js';
import * as VD from './video.js';

const root = document.documentElement;
const POLL_MS = 3000;
let list = null, lastKeys = '', polling = false, pollTimer = 0, scenesOn = false, docOn = false, tlOn = false, vdOn = false;

// ---------------------------------------------------------------- sizes: big takes, scaled to the window height
const RATIO = {'9:16': 9 / 16, '16:9': 16 / 9, '1:1': 1, '4:5': 4 / 5, '3:4': 3 / 4};
let TH = 216;
function sizeTakes() {
  const r = RATIO[(S.kit && S.kit.aspect) || '9:16'] || 9 / 16;
  let th = Math.round(Math.min(280, Math.max(176, innerHeight * 0.235)));
  if (r > 1) th = Math.round(th * 0.62);
  else if (r >= 0.99) th = Math.round(th * 0.8);
  TH = th;
  const v = $('#vlist');
  v.style.setProperty('--th', `${th}px`);
  v.style.setProperty('--tw', `${Math.round(th * r)}px`);
}
// padding 24 + border 2 + header 30 + gap 10 + media panel (label 18 + gap 6 + caption 18 + gap 6) + takes + 10 (room for the
// panels' scrollbar) + row gap 14. The panels have no box since 2026-10-27 (was TH + 147 with the boxes' padding and border).
const rowHeight = () => TH + 138;

// ---------------------------------------------------------------- rows of the list
function buildRows() {
  const sec = section();
  const rows = [];
  const onScenes = !!(sec && sec.view === 'scenes');
  const onDoc = !!(sec && sec.view === 'document');
  const onTl = !!(sec && sec.view === 'timeline');
  const onVd = !!(sec && sec.view === 'video');
  if (scenesOn && !onScenes) SCN.leave();              // the viewer's player stops and lets go of its video
  if (docOn && !onDoc) DOC.leave();
  if (tlOn && !onTl) TL.leave();
  if (vdOn && !onVd) VD.leave();
  const enteringVd = onVd && !vdOn; vdOn = onVd;
  if (onVd) {                                          // the Video tab: the script, clip by clip, on the voice-over
    lastKeys = '';
    list.setRows(VD.rows());
    VD.renderBar();
    if (enteringVd) VD.entered();
    return;
  }
  const enteringTl = onTl && !tlOn; tlOn = onTl;
  if (onTl) {                                          // the Timeline tab: the cut, its revisions and the notes
    lastKeys = '';
    list.setRows([]);
    if (enteringTl) TL.entered(); else TL.onQuery();
    return;
  }
  const entering = onScenes && !scenesOn, enteringDoc = onDoc && !docOn;
  scenesOn = onScenes; docOn = onDoc;
  if (onDoc) {                                         // the Document tab: the script canvas instead of the list
    lastKeys = '';
    list.setRows([]);
    if (enteringDoc) DOC.entered(); else DOC.onQuery();
    return;
  }
  if (onScenes) {                                      // the Scenes section: one row per scene of the chosen video
    lastKeys = '';
    list.setRows(SCN.rows());
    SCN.renderBar();
    if (entering) SCN.entered();
    return;
  }
  if (sec) {
    const keys = viewKeys();
    const groups = new Map((sec.groups || []).map(g => [g.id, g]));
    const per = new Map();
    for (const k of keys) { const g = item(k).group; if (!per.has(g)) per.set(g, []); per.get(g).push(k); }
    let last = null;
    const h = rowHeight();
    for (const k of keys) {
      const it = item(k);
      if (it.group !== last) {
        last = it.group;
        const g = groups.get(it.group) || {id: it.group, label: it.group};
        if (g.id || g.label) rows.push({id: `g:${g.id}`, kind: 'group', g, keys: per.get(it.group) || [], h: g.note ? 80 : 60});
      }
      rows.push({id: k, key: k, kind: 'item', h});
    }
    if (!keys.length) rows.push({id: '__empty', kind: 'empty', h: 160});
    else rows.push({id: '__end', kind: 'end', h: 132});
  }
  lastKeys = viewKeys().join('\n');
  list.setRows(rows);
  renderStrip();
}

function renderRow(r) {
  if (r.kind === 'scene' || r.kind.startsWith('ss')) return SCN.render(r);
  if (r.kind.startsWith('vd')) return VD.render(r);
  if (r.kind === 'item') return itemCard(r.key);
  if (r.kind === 'group') return groupRow(r.g, r.keys.length, r.keys);
  if (r.kind === 'end') return endRow(A.endInfo());
  const f = FILTERS.find(f => f.id === S.filter);
  const rk = S.filter === 'redo' && S.redoKind !== 'all' ? REDO_KINDS.find(r => r.id === S.redoKind) : null;
  return `<div class="emptyv">${S.query ? `Nothing matches “${esc(S.query)}”.` : `Nothing in ${esc(f ? f.label : S.filter)}${rk ? ` (${esc(rk.label.toLowerCase())})` : ''}${section() ? ` in ${esc(section().label)}` : ''}.`} <span class="muted">G A shows all.</span></div>`;
}

UI.relayout = () => { if (list) buildRows(); };
UI.refresh = keys => {
  if (!list) return;
  for (const k of keys) list.refresh(k);
  // a group's strip shows its items' states: redraw the groups of the changed items
  const sec = section();
  if (sec) for (const g of new Set(keys.map(k => (item(k) || {}).group).filter(x => x !== undefined))) list.refresh(`g:${g}`);
  if (keys.includes('__end') || S.cursor.key === '__end') list.refresh('__end');
  UI.syncActive();
};
UI.syncActive = () => {
  const c = S.cursor;
  let id = '';
  if (c.key === '__end') id = 't-end';
  else if (c.key) { const p = part(c.key, c.pi); const t = p && (p.takes || []).find(t => takeId(t) === c.mid); if (t) id = tileId(c.key, c.pi, t); }
  const host = $('#vlist');
  if (id && document.getElementById(id)) host.setAttribute('aria-activedescendant', id); else host.removeAttribute('aria-activedescendant');
  markStrip();
};
UI.bump = () => { const el = list && S.cursor.key ? list.el(S.cursor.key) : null; if (!el) return; el.classList.remove('bump'); void el.offsetWidth; el.classList.add('bump'); };
UI.setCursor = A.setCursor; UI.setSection = A.setSection; UI.setFilter = A.setFilter;
UI.escape = escape;
UI.inspector = INS;
UI.notes = NOTES;

let hashTimer = 0;
UI.hash = () => {
  clearTimeout(hashTimer);
  hashTimer = setTimeout(() => {
    if (!S.slug) return;
    if (SCN.isOn() || DOC.isOn() || TL.isOn() || VD.isOn()) { try { history.replaceState(null, '', '#' + [S.section, ...(SCN.isOn() ? SCN.hashPart() : TL.isOn() ? TL.hashPart() : VD.isOn() ? VD.hashPart() : DOC.hashPart())].map(x => encodeURIComponent(x)).join('/')); } catch (e) { /* fine */ } return; }
    const c = S.cursor, p = part(c.key, c.pi), it = item(c.key);
    const t = p && (p.takes || []).find(t => takeId(t) === c.mid);
    const h = '#' + [S.section, it ? it.id : null, p ? p.kind : null, t ? t.n : null].filter(x => x !== null && x !== undefined && x !== '').map(encodeURIComponent).join('/');
    try { history.replaceState(null, '', h); } catch (e) { /* the page works without it */ }
  }, 250);
};

// ---------------------------------------------------------------- the status strip: every item of the view, by state
let stripKeys = [];
function renderStrip() {
  const keys = viewKeys();
  stripKeys = keys;
  $('#strip').innerHTML = keys.map(k => { const it = item(k); return `<i class="${stripClass(it)}${k === S.cursor.key ? ' cur' : ''}"></i>`; }).join('');
  $('#strip').title = `${keys.length} items in view: green approved, orange to review, red-orange redo, grey in progress. Click to jump.`;
}
function markStrip() {
  const el = $('#strip'); if (!el) return;
  const old = el.querySelector('i.cur'); if (old) old.classList.remove('cur');
  const i = stripKeys.indexOf(S.cursor.key);
  if (i >= 0 && el.children[i]) el.children[i].classList.add('cur');
}

// ---------------------------------------------------------------- the bars: one slim header and the filter row, in the list column
const FILTER_ICON = {all: 'squares-four', review: 'eye', redo: 'arrow-counter-clockwise', approved: 'check-circle', progress: 'hourglass-medium', saved: 'bookmark-simple'};
// under Redo: All, Images (start / end frames), Videos, with their counts (2026-10-29)
const REDO_KEY = {image: 'go.redoImages', video: 'go.redoVideos', all: 'go.redo'};
function redoKindsHtml(c) {
  return `<span class="rkinds" role="group" aria-label="Redo of">${REDO_KINDS.map(r => `<button class="rk${S.redoKind === r.id ? ' on' : ''}" data-redokind="${r.id}" aria-pressed="${S.redoKind === r.id}" title="${esc(keyHint(REDO_KEY[r.id]))}">${esc(r.label)}<span class="cn">${c[r.count] || 0}</span></button>`).join('')}</span>`;
}

function renderChrome() {
  if (!S.slug) return;
  const k = S.kit || {};
  $('#ktitle').textContent = k.title || S.slug;
  $('#ktitle').title = k.title || S.slug;
  document.title = `${k.title || S.slug} · Review`;
  $('#kcat').textContent = k.categoryLabel || '';
  $('#kcat').hidden = !k.categoryLabel;
  const tabs = S.sections.map((s, i) => { const c = counts(s.id); const n = c.review + c.redo;
    if (s.view === 'scenes') { const m = SCN.tabCount(s); const nv = (s.videos || []).length;
      return `<button class="tab${s.id === S.section ? ' on' : ''}" role="tab" aria-selected="${s.id === S.section}" data-sec="${esc(s.id)}" title="${esc(s.label)}: every scene of ${nv === 1 ? 'the reference video' : `the ${nv} reference videos`}, as SceneScope shows it, and Claude's b-roll refs (G ${i + 1})">${icon(s.icon || 'rows')}<span class="tlabel">${esc(s.label)}</span><span class="tc">${m || ''}</span></button>`; }
    if (s.view === 'timeline') { const tc = TL.counts() || {all: s.count || 0, open: s.open || 0};
      return `<button class="tab${s.id === S.section ? ' on' : ''}" role="tab" aria-selected="${s.id === S.section}" data-sec="${esc(s.id)}" title="Timeline: the cut with every revision on it - what was there, what replaced it, what is done and what is left (G ${i + 1})">${icon(s.icon || 'film-strip')}<span class="tlabel">${esc(s.label)}</span><span class="tc">${tc.all || ''}</span>${tc.open ? `<span class="tw" title="${tc.open} revision${tc.open === 1 ? '' : 's'} still to do">${tc.open}</span>` : ''}</button>`; }
    if (s.view === 'video') { const vc = VD.counts(); const all = vc ? vc.shots : s.count || 0; const todo = vc ? vc.frame + vc.planned : (s.count || 0) - (s.made || 0); const notHere = !!(s.notCompletedHere && !s.hasCut);
      return `<button class="tab${s.id === S.section ? ' on' : ''}" role="tab" aria-selected="${s.id === S.section}" data-sec="${esc(s.id)}" title="Final edit: ${notHere ? esc(s.statusNote || 'Not completed here.') : `the whole ad on its voice-over, clip by clip, in script order; notes and edits per clip${todo ? ` (${todo} clip${todo === 1 ? '' : 's'} not made yet)` : ''}`} (G ${i + 1})">${icon(s.icon || 'film-strip')}<span class="tlabel">Final edit</span><span class="tc">${all || ''}</span>${todo ? `<span class="tw" title="${todo} clip${todo === 1 ? '' : 's'} not made yet">${todo}</span>` : notHere ? `<span class="tw" title="Final edit not completed here">!</span>` : ''}</button>`; }
    if (s.view === 'document') { const dc = DOC.counts(); const sp = dc.spans || s.count || 0;
      return `<button class="tab${s.id === S.section ? ' on' : ''}" role="tab" aria-selected="${s.id === S.section}" data-sec="${esc(s.id)}" title="Document: our script with Claude's b-roll plan, your b-roll requests and the instructions (G ${i + 1})">${icon(s.icon || 'note-pencil')}<span class="tlabel">${esc(s.label)}</span><span class="tc">${sp || ''}</span>${dc.requests ? `<span class="tw" title="${dc.requests} b-roll request${dc.requests === 1 ? '' : 's'} of yours waiting for Claude">${dc.requests}</span>` : ''}</button>`; }
    return `<button class="tab${s.id === S.section ? ' on' : ''}" role="tab" aria-selected="${s.id === S.section}" data-sec="${esc(s.id)}" title="${esc(s.label)}: ${c.all} items (G ${i + 1})">${icon(s.icon || 'squares-four')}<span class="tlabel">${esc(s.label)}</span><span class="tc">${c.all}</span>${n ? `<span class="tw" title="${c.review} to review, ${c.redo} redo">${n}</span>` : ''}</button>`; }).join('');
  if ($('#tabs').dataset.h !== tabs) { $('#tabs').innerHTML = tabs; $('#tabs').dataset.h = tabs; }
  const c = counts();
  const chips = FILTERS.map(f => `<button class="chip${S.filter === f.id ? ' on' : ''} f-${f.id}" data-filter="${f.id}" aria-pressed="${S.filter === f.id}" title="${esc(f.label)} (${esc(keyHint('go.' + f.id).replace(/^.*\(/, '').replace(/\)$/, ''))})">${icon(FILTER_ICON[f.id])}<span class="flabel">${esc(f.label)}</span><span class="cn">${c[f.id] || 0}</span></button>${f.id === 'redo' && S.filter === 'redo' ? redoKindsHtml(c) : ''}`).join('');
  if ($('#filters').dataset.h !== chips) { $('#filters').innerHTML = chips; $('#filters').dataset.h = chips; }
  $('#fbar').hidden = !S.sections.length;
  const ss = SCN.isOn(), dd = DOC.isOn(), tt = TL.isOn(), vv = VD.isOn();
  $('#fbar').classList.toggle('ss', ss || dd || tt || vv);
  $('#q').placeholder = ss ? 'Search words or #' : dd ? 'Search the script' : tt ? 'Search the revisions' : vv ? 'Search words or a clip id' : 'Search';
  $('#q').closest('.search').title = ss ? 'Search the words said, a scene number or a ref (R15)' : dd ? 'Find words in the script' : 'Search by id or words';
  SCN.renderBar(); DOC.renderBar(); TL.renderBar(); VD.renderBar();
  const sel = A.selSummary();
  const sb = $('#selbar');
  if (sel.takes) {
    const b = (id, ic, label) => `<button class="btn sm" data-run="${id}" title="${esc(keyHint(id))}">${icon(ic)}${label}</button>`;
    sb.innerHTML = `<span><b>${sel.takes}</b> take${sel.takes === 1 ? '' : 's'} in <b>${sel.items}</b> item${sel.items === 1 ? '' : 's'}</span>${b('rev.approve', 'check', 'Approve <kbd>A</kbd>')}${b('rev.redoNote', 'arrow-counter-clockwise', 'Redo <kbd>R</kbd>')}${b('rev.redoPlain', 'arrow-clockwise', 'Same prompt <kbd>⇧R</kbd>')}${b('lib.save', 'bookmark-simple', 'Save <kbd>S</kbd>')}${b('gen.videos', 'film-slate', 'Videos <kbd>⇧V</kbd>')}${b('esc', 'x', 'Clear <kbd>Esc</kbd>')}`;
    sb.hidden = false;
  } else sb.hidden = true;
  const req = k.requestsPending ? `<span class="req" title="Requests in the kit's requests folder, waiting for Claude">${icon('paper-plane-tilt')}${k.requestsPending}</span>` : '';
  $('#kextra').innerHTML = req + (k.classicUrl ? `<a class="old" href="${esc(k.classicUrl)}${S.section === 'brolls' ? '#brolls' : ''}" title="The previous page, kept for a while">Old page</a>` : '');
  root.classList.toggle('no-insp', tt || (!(ss || dd || vv) && (!S.view.inspector || !S.sections.length)));   // Timeline: its own player   // Scenes, Document: the viewer is theirs
  if (k.error) $('#kerr').textContent = `kit.py: ${k.error}`; else $('#kerr').textContent = '';
}
UI.renderChrome = () => { renderChrome(); renderStrip(); };

function renderAbove() {
  const sec = section();
  if (sec && (sec.view === 'document' || sec.view === 'timeline')) { $('#above').innerHTML = ''; if (list) { list.measure(); list.schedule(); } return; }
  let h = analysisHtml();
  if (sec && sec.view === 'scenes') h += SCN.headHtml();
  else if (sec && sec.view === 'video') h = VD.headHtml();
  else if (sec) {
    h += `<div class="sechead"><h2>${icon(sec.icon || 'squares-four')}${esc(sec.label)}</h2>${sec.sub ? `<p>${esc(sec.sub)}</p>` : ''}</div>`;
    if (sec.id === 'lines') h += AUD.modelBar(sec);              // the Audio track: one model for every line
    const it = sec.intro;
    if (it && (it.text || (it.refs || []).length)) {
      const open = LS.get(`kit:${S.slug}:intro`, false);
      h += `<details class="intro" ${open ? 'open' : ''} data-intro><summary>${esc(it.title || 'Direction')}${(it.refs || []).length ? `, and ${esc((it.refsTitle || 'reference pictures').toLowerCase())} (${it.refs.length})` : ''}</summary>
        ${it.text ? `<div class="dir">${it.text.split(/\n+/).map(p => `<p>${esc(p)}</p>`).join('')}</div>` : ''}
        ${(it.refs || []).length ? `<div class="refs">${it.refs.map(r => `<figure><img src="/api/kits/${encodeURIComponent(S.slug)}/thumbf/ref/${encodeURIComponent(r.key)}" alt="" loading="lazy" decoding="async"><figcaption title="${esc(r.name || r.key)}">${esc(r.name || r.key)}<span class="${r.inFlow ? 'c-ok' : 'muted'}">${r.inFlow ? 'in Flow' : 'not uploaded'}</span></figcaption></figure>`).join('')}</div>` : ''}
      </details>`;
    }
  } else if (S.kit && !S.sections.length) {
    h += `<div class="sechead"><p class="muted">${S.kit.hasFlow ? 'Nothing to review in this kit yet.' : 'No Flow project yet: this kit holds the analysis only. Sections appear here as soon as frames and videos are made.'}</p></div>`;
  }
  $('#above').innerHTML = h;
  if (list) { list.measure(); list.schedule(); }
}

// ---------------------------------------------------------------- toasts
UI.renderAbove = renderAbove;
UI.toast = (msg, tone = '', opts = {}) => {
  const box = $('#toasts');
  const t = document.createElement('div');
  t.className = `toast ${tone ? 't-' + tone : ''}`;
  t.innerHTML = `<span>${esc(msg)}</span>${opts.undo ? '<button class="btn sm" data-undo>Undo <kbd>Z</kbd></button>' : ''}${opts.cancel ? '<button class="btn sm" data-cancel>Cancel <kbd>Esc</kbd></button>' : ''}${opts.countdown ? `<i class="bar" style="animation-duration:${opts.countdown}ms"></i>` : ''}`;
  t.addEventListener('click', e => { if (e.target.closest('[data-undo]')) { A.undo(); t.remove(); } if (e.target.closest('[data-cancel]')) { opts.cancel(); t.remove(); } });
  box.appendChild(t);
  while (box.children.length > 3) box.firstChild.remove();
  setTimeout(() => t.remove(), opts.countdown ? opts.countdown + 300 : 4500);
};

// ---------------------------------------------------------------- sync with the server: one light poll
async function poll(force) {
  if (!S.slug || polling || (document.hidden && !force)) return;
  polling = true;
  try {
    const d = await api(`/api/kits/${encodeURIComponent(S.slug)}/model${S.rev !== null ? `?since=${S.rev}` : ''}`);
    $('#live').className = 'live on'; $('#live').title = `Up to date ${new Date().toLocaleTimeString()}`;
    if (!d.same) {
      const {changed, structural, analysisChanged} = applyModel(d);
      fixCursor();
      if (analysisChanged) { await loadAnalysis(); renderAbove(); }
      if (structural || viewKeys().join('\n') !== lastKeys) { renderChrome(); buildRows(); }
      else { list.refresh('__end'); UI.refresh(changed); renderChrome(); renderStrip(); }
      if (changed.includes(S.cursor.key)) INS.show({keepMedia: true});
      UI.syncActive();
    }
    if (SCN.isOn()) await SCN.poll();               // a package finished, or Claude wrote descriptions
    if (DOC.isOn()) await DOC.poll();               // Claude updated document.json, or the script or the instructions
    if (TL.isOn()) await TL.poll();                 // Claude updated revisions.json
    if (VD.isOn()) await VD.poll();                 // Claude re-cut the video or new clips landed
  } catch (err) {
    $('#live').className = 'live off'; $('#live').title = `Offline: ${err.message}`;
  } finally { polling = false; }
}
UI.poll = poll;

function fixCursor() {
  // the poll never moves the cursor, except when its take or item is gone (KEYBOARD.md "Live updates")
  const c = S.cursor;
  if (!c.key || c.key === '__end') return;
  const it = item(c.key);
  if (!it) { const k = viewKeys()[0]; S.cursor = k ? {key: k, pi: 0, mid: null} : {key: null, pi: 0, mid: null}; return; }
  const p = it.parts[c.pi] || it.parts[0];
  if (!p) return;
  if (c.mid && !(p.takes || []).some(t => takeId(t) === c.mid)) { const t = (p.takes || [])[p.takes.length - 1]; S.cursor = {key: c.key, pi: it.parts.indexOf(p), mid: t ? takeId(t) : null}; }
}

function schedulePoll() { clearTimeout(pollTimer); pollTimer = setTimeout(async () => { await poll(); schedulePoll(); }, POLL_MS); }
document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });

// ---------------------------------------------------------------- mouse
function landOn(key, pi) {
  const it = item(key); if (!it) return;
  const p = it.parts[pi]; if (!p) return;
  const t = (p.takes || []).find(t => t.approved) || (p.takes || []).find(t => takeId(t) === p.shown) || (p.takes || [])[0];
  A.setCursor(key, pi, t ? takeId(t) : null, {reveal: false});
}
function wireMouse() {
  $('#vlist').addEventListener('click', e => {
    if (SCN.isOn()) { SCN.onClick(e); return; }
    if (VD.isOn()) { VD.onClick(e); return; }
    if (e.target.closest('#notebox') || e.target.closest('.pedit')) return;
    const sb = e.target.closest('[data-secs]');                 // the Audio track: a line's clip length
    if (sb) { AUD.cycleSeconds(sb.dataset.secs); return; }
    const lb = e.target.closest('[data-lead]');                 // ... and its lead-in words
    if (lb) { AUD.cycleLead(lb.dataset.lead); return; }
    const act = e.target.closest('[data-act]');
    if (act) {                                    // a card's action: on that card's part in use
      const key = act.dataset.key;
      if (key !== S.cursor.key) landOn(key, activePart(item(key)));
      A.run(act.dataset.act);
      return;
    }
    const pt = e.target.closest('[data-ppart]');
    if (pt) { landOn(pt.dataset.key, Number(pt.dataset.ppart)); return; }
    const pn = e.target.closest('[data-pnote]');
    if (pn) { const key = pn.dataset.key, pi = Number(pn.dataset.pi); if (key !== S.cursor.key || pi !== S.cursor.pi) landOn(key, pi); NOTES.openPromptNote(key, pi); return; }
    const tile = e.target.closest('.tile[data-key]');
    if (tile) {
      const key = tile.dataset.key, pi = Number(tile.dataset.pi), ti = Number(tile.dataset.ti);
      if (ti < 0) { A.setCursor(key, pi, null, {reveal: false}); return; }          // a part not made yet: its planned prompt
      const t = (part(key, pi) || {takes: []}).takes[ti]; if (!t) return;
      const mid = takeId(t);
      if (e.ctrlKey || e.metaKey) A.toggleSel(key, pi, mid);
      else if (e.shiftKey) A.rangeClick(key, pi, mid);
      else A.setCursor(key, pi, mid, {reveal: false});
      $('#vlist').focus({preventScroll: true});
      return;
    }
    if (e.target.closest('.endc')) { A.endEnter(); return; }
    const card = e.target.closest('.card[data-key]');
    if (card && card.dataset.key !== S.cursor.key) {
      const it = item(card.dataset.key);
      const pi = Math.max(0, it.parts.findIndex(p => p.kind === (part(S.cursor.key, S.cursor.pi) || {}).kind));
      landOn(card.dataset.key, pi);
    }
  });
  $('#vlist').addEventListener('dblclick', e => {
    if (SCN.isOn()) return;
    const pe = e.target.closest('[data-pedit]');
    if (pe) { e.preventDefault(); const sel = getSelection(); if (sel) sel.removeAllRanges(); NOTES.startInlineEdit(pe.dataset.key, Number(pe.dataset.pedit)); return; }
    if (e.target.closest('.tile[data-key]')) INS.toggleOverlay(true);
  });
  $('#strip').addEventListener('click', e => {
    const r = $('#strip').getBoundingClientRect();
    const i = Math.min(stripKeys.length - 1, Math.max(0, Math.floor((e.clientX - r.left) / r.width * stripKeys.length)));
    const k = stripKeys[i]; if (!k) return;
    const it = item(k); const pi = Math.max(0, it.parts.findIndex(p => p.state === 'review'));
    const p = it.parts[pi]; const t = p && ((p.takes || []).find(t => t.approved) || (p.takes || []).find(t => takeId(t) === p.shown) || (p.takes || [])[0]);
    A.setCursor(k, pi, t ? takeId(t) : null, {instant: true});
  });
  document.addEventListener('click', e => {
    const b = e.target.closest('[data-run]');
    if (b) { A.run(b.dataset.run); return; }
    const rk = e.target.closest('[data-redokind]'); if (rk) { A.setFilter('redo', rk.dataset.redokind); return; }
    const f = e.target.closest('[data-filter]'); if (f) { A.setFilter(f.dataset.filter); return; }
    const s = e.target.closest('[data-sec]'); if (s) { A.setSection(s.dataset.sec); return; }
    if (e.target.closest('[data-an-toggle]')) { toggleAnalysis(); renderAbove(); return; }
    if (e.target.closest('[data-close-overlay]')) { INS.toggleOverlay(false); }
    const lm = e.target.closest('[data-lmodel]'); if (lm) { AUD.setModel(lm.dataset.lmodel); return; }
    if (e.target.closest('[data-save-leads]')) { AUD.saveLeads(); }
  });
  document.addEventListener('toggle', e => { if (e.target.matches && e.target.matches('details[data-intro]')) LS.set(`kit:${S.slug}:intro`, e.target.open); }, true);
  let qt = 0;
  $('#q').addEventListener('input', e => { clearTimeout(qt); qt = setTimeout(() => A.setQuery(e.target.value), 120); });
  let rt = 0;
  addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(() => { const old = TH; sizeTakes(); if (TH !== old || SCN.isOn() || VD.isOn()) buildRows(); }, 150); });
}

// ---------------------------------------------------------------- /kits/: every kit
async function kitList() {
  root.classList.add('listing');
  $('#live').hidden = true;
  $('.back').hidden = true;
  document.title = 'Kits · FlowPilot';
  $('#ktitle').textContent = 'FlowPilot kits';
  let kits = [];
  try { kits = (await api('/api/kits/index')).kits; } catch (e) { $('#above').innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  $('#above').innerHTML = `<section class="klist"><header><h1 class="an-title">Kits</h1><p class="an-take">Every ad we study or make lives in a kit: the analysis on top, then its sections to review. ${kits.length} kits, newest first.</p></header>
    <table class="tbl"><thead><tr><th>Kit</th><th>Category</th><th>Where it stands</th><th class="n">Updated</th></tr></thead><tbody>
    ${kits.map(k => { const tags = [
      k.hasAnalysis ? '<span class="tag">analysis</span>' : '',
      k.hasDocument ? `<span class="tag">doc${k.spanCount ? ` ${k.spanCount}` : ''}</span>` : '',
      k.hasFinalEdit ? '<span class="tag">final edit</span>' : '<span class="tag" title="Final edit was not completed here">no final edit</span>',
      k.hasRevisions ? `<span class="tag">revisions ${k.revisionCount || ''}</span>` : '',
      k.hasScenes ? `<span class="tag">scenes${k.sceneVideos ? ` ${k.sceneVideos}` : ''}</span>` : '',
      k.isPractice ? '<span class="tag">practice/test</span>' : '',
    ].filter(Boolean).join(' '); return `<tr><td><a href="/kits/${encodeURIComponent(k.slug)}">${esc(k.title)}</a><div class="muted small">${esc(k.slug)}</div></td><td>${esc(k.categoryLabel)}</td>
      <td>${k.status ? esc(k.status) : k.hasFlow ? `Flow project ${esc((k.project || '').slice(0, 8))}${k.brolls ? ', with b-rolls' : ''}` : '<span class="muted">local kit</span>'} ${tags}</td>
      <td class="n">${esc(ago(k.updated))}</td></tr>`; }).join('')}</tbody></table></section>`;
}

// the hash names the section and the cursor take (#brolls/LIV-30/video/2): a reload or a shared link lands there
function fromHash(first) {
  const [h0, hItem, hPart, hTake] = decodeURIComponent(location.hash.slice(1)).split('/');
  const cur = section() ? section().id : null;
  if (h0 && S.sections.some(s => s.id === h0)) S.section = h0;
  else if (h0 === 'avatar' && S.sections.some(s => s.id === 'lines')) S.section = 'lines';   // the old page's #avatar tab
  if (!first && S.section === cur && hItem && item(S.cursor.key) && item(S.cursor.key).id === hItem) return;
  if (section() && section().view === 'scenes') SCN.enter(hItem || null, hPart || null);   // #scenescope/<video>/<scene>, #scenescope/refs/<R15>
  if (section() && section().view === 'document') DOC.enter(hItem || null, hPart || null);   // #document/script/<span>
  if (section() && section().view === 'timeline') TL.enter(hItem || null);                     // #timeline/<revision>
  if (section() && section().view === 'video') VD.enter(hItem || null);                        // #video/<shot>
  bumpView();
  renderChrome();
  renderAbove();
  buildRows();
  if (SCN.isOn()) { S.cursor = {key: null, pi: 0, mid: null}; INS.show({}); SCN.entered(); return; }
  if (DOC.isOn()) { S.cursor = {key: null, pi: 0, mid: null}; INS.show({}); if (!first) DOC.entered(); return; }
  if (TL.isOn()) { S.cursor = {key: null, pi: 0, mid: null}; INS.show({}); return; }
  if (VD.isOn()) { S.cursor = {key: null, pi: 0, mid: null}; INS.show({}); return; }
  // the cursor: from the hash, else the first item to review, else the first
  let key = null;
  const sec = section();
  if (sec && hItem) key = sec.items.find(k => item(k).id === hItem) || null;
  if (key && !viewKeys().includes(key)) { S.filter = 'all'; bumpView(); renderChrome(); buildRows(); }
  if (!key) key = viewKeys().find(k => item(k).status === 'review') || viewKeys()[0];
  if (key) {
    const it = item(key);
    let pi = hPart ? it.parts.findIndex(p => p.kind === hPart) : it.parts.findIndex(p => p.state === 'review');
    if (pi < 0) pi = 0;
    const p = it.parts[pi];
    const t = p && ((hTake && (p.takes || [])[Number(hTake) - 1]) || (p.takes || []).find(t => t.approved) || (p.takes || []).find(t => takeId(t) === p.shown) || (p.takes || [])[0]);
    A.setCursor(key, pi, t ? takeId(t) : null, {instant: true, play: !first, reveal: !!hItem});   // no item in the hash: the analysis stays on top
  } else INS.show({});
}

// ---------------------------------------------------------------- boot
async function boot() {
  INS.initInspector();
  initKeys();
  if (!S.slug) { await kitList(); return; }
  list = new VList($('#scroller'), $('#vlist'), {render: renderRow});
  UI.list = list;
  wireMouse();
  SCN.init();
  DOC.init();
  TL.init();
  VD.init();
  UI.run = A.run;
  try {
    const d = await api(`/api/kits/${encodeURIComponent(S.slug)}/model`);
    applyModel(d);
  } catch (err) {
    $('#above').innerHTML = `<div class="err">${icon('warning')} ${esc(err.message)}</div>`;
    return;
  }
  sizeTakes();
  const an = S.kit.hasAnalysis ? loadAnalysis() : null;
  NOTES.initInstructions();
  if (an) await an;
  fromHash(true);
  UP4.load();                                     // the 4K versions already saved for this kit's pictures
  window.addEventListener('hashchange', () => fromHash(false));
  $('#vlist').focus({preventScroll: true});
  $('#live').className = 'live on';
  schedulePoll();
  window.__kit = {S, list, poll};                 // for measuring from the console / tests
}

boot();
