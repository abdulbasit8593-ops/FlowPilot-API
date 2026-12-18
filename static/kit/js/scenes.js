// The Scenes section: the kit's reference videos as SceneScope shows them (2026-10-27), and Claude's b-roll reference
// frames. Revision 2 (the user, 2026-10-27): the whole video plays in the viewer on the right, with an editor's timeline
// at its foot (scrolls sideways, zooms, the drag line above it changes its height), a screenshot button and key (S) that
// cuts the frame on screen from the source video at full resolution, filters (avatar, b-roll, hooks, product, with refs,
// with screenshots), and the b-roll refs (reference/broll_refs.json) as a gallery, marked on the scenes they came from.
// The frames given to the AI are gone from the rows: the user's screenshots take their place.
//   rows (list column, one card per row): the scene's poster (hover: a silent preview; click: plays in the viewer), its
//   number, times, kind, refs, the timed captions (the spoken word lights up while the viewer plays it), the screenshots
//   and the description. Or, in the refs view, one card per ref grouped by family (or in our script's order).
// Data: /api/kits/<slug>/scenes/<vid> (app/services/kit_scenes.py), /brollrefs, POST /scenes/<vid>/shots.
import {S, UI, section} from './store.js';
import {$, api, esc, icon, store as LS} from './util.js';
import * as VW from './viewer.js';

const HOVER_MS = 350;
const SLUG = () => encodeURIComponent(S.slug);
const SS = {
  vid: null, data: null, cache: new Map(), loading: new Set(), list: [], index: new Map(),
  cur: null, geo: null, geoSig: '', polling: false,
  view: LS.get('kit:ss.view', 'scenes'),                      // scenes | refs
  filter: 'all', refFilter: 'all', refSort: LS.get('kit:ss.refSort', 'family'),
  hover: LS.get('kit:ss.hover', true), follow: LS.get('kit:ss.follow', true),
  refs: null, refsLoading: false, refIndex: new Map(), refsByScene: new Map(), refRows: [], refCur: null,
  script: null, scriptLoading: false,
};
const P = {v: null, n: null, hoverTimer: 0, hoverN: null, token: 0};              // the rows' hover preview
const IP = {v: null, vid: null, d: null, url: '', offset: 0, clipN: null, scene: null, wi: -1, rvfc: 0, raf: 0,
            zf: LS.get('kit:ss.zoom', 12), h: LS.get('kit:ss.tlh', 176), sig: '', userScroll: 0, shooting: false, scrub: null};
let IE = null;                                                                     // the viewer's elements

// ---------------------------------------------------------------- small helpers
export const isOn = () => { const s = section(); return !!(s && s.view === 'scenes'); };
const videos = () => (section() || {}).videos || [];
const rowId = n => `s:${SS.vid}:${n}`;
const base = vid => `/api/kits/${SLUG()}/scenes/${encodeURIComponent(vid)}`;
const fileUrl = (rel, d = SS.data) => rel && d ? `${base(d.vid)}/f/${rel.split('/').map(encodeURIComponent).join('/')}?v=${encodeURIComponent(d.frev || d.rev || '')}` : '';   // frev: scenes.json only (a screenshot never changes it)
const shotUrl = (s, d = SS.data, thumb = false) => thumb
  ? `/api/kits/${SLUG()}/kfile/reference/screenshots/${encodeURIComponent(d.vid)}/${encodeURIComponent(s.file)}?thumb=1`
  : `${base(d.vid)}/shot/${encodeURIComponent(s.file)}`;
const byN = (n, d = SS.data) => { if (!d) return null; if (d === SS.data) { const i = SS.index.get(n); return i === undefined ? null : d.scenes[i]; } return d.scenes.find(s => s.n === n) || null; };
export function clock(sec, digits = 2) {
  const s = Math.max(0, Math.round((sec || 0) * 10 ** digits) / 10 ** digits);
  const m = Math.floor(s / 60), r = s - m * 60;
  return `${m}:${r.toFixed(digits).padStart(digits ? digits + 3 : 2, '0')}`;
}
const dur = s => s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`;
const KIND = {Start: 'k-start', Cut: 'k-cut', 'Jump cut': 'k-jump', Transition: 'k-trans'};
const sceneWords = (sc, d = SS.data) => (sc.words || []).map(i => d.words[i]).filter(Boolean);
function wordAt(words, t) {
  let lo = 0, hi = words.length - 1, best = -1;
  while (lo <= hi) { const m = (lo + hi) >> 1; if (words[m].start <= t) { best = m; lo = m + 1; } else hi = m - 1; }
  if (best >= 0 && t > words[best].end + 0.25) return -1;
  return best;
}
function sceneAt(d, t) {
  const sc = d.scenes;
  let lo = 0, hi = sc.length - 1;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (sc[m].start <= t + 1e-4) lo = m; else hi = m - 1; }
  return sc[lo];
}
const parseTime = s => { const m = String(s || '').match(/^(?:(\d+):)?(\d+(?:\.\d+)?)$/); return m ? (Number(m[1] || 0) * 60 + Number(m[2])) : null; };

// ---------------------------------------------------------------- what a scene is (the filters)
export const typeOf = sc => /^\s*talking head/i.test(sc.description || '') ? 'avatar' : /^\s*b-?roll/i.test(sc.description || '') ? 'broll' : '';
const PRODUCT_RE = /dropper|collagen bottle|amber (?:collagen |dropper )?bottle|\bthe bottle\b|liquid collagen|product box|order completed|\bthe product\b/i;
const refsOf = (sc, vid = SS.vid) => SS.refsByScene.get(`${vid}:${sc.n}`) || [];
const shotsOf = (sc, d = SS.data) => (d && d.shots || []).filter(s => s.scene === sc.n);
const hookEnds = new Map();
function hookEnd(d) {
  if (hookEnds.has(d.vid + d.rev)) return hookEnds.get(d.vid + d.rev);
  const w = (d.words || []).find(x => /[.!?]["”’]?$/.test(x.w || ''));
  const t = w ? w.end : 0;
  hookEnds.set(d.vid + d.rev, t);
  return t;
}
const isHook = (sc, d = SS.data) => sc.start < hookEnd(d) - 0.05 || refsOf(sc, d.vid).some(r => r.hook_idea || /^hook/i.test(r.family || ''));
const isProduct = (sc, d = SS.data) => PRODUCT_RE.test(sc.description || '') || refsOf(sc, d.vid).some(r => /product/i.test(r.family || ''));
const FILTERS = [
  {id: 'all', label: 'All', test: () => true},
  {id: 'avatar', label: 'Avatar', title: 'The talking head (descriptions that start with "Talking head")', test: sc => typeOf(sc) === 'avatar'},
  {id: 'broll', label: 'B-roll', title: 'B-roll scenes (descriptions that start with "B-roll")', test: sc => typeOf(sc) === 'broll'},
  {id: 'hook', label: 'Hooks', title: 'The opening line, and the scenes Claude marked as hook ideas', test: sc => isHook(sc)},
  {id: 'product', label: 'Product', title: 'The product on screen (the bottle, the dropper)', test: sc => isProduct(sc)},
  {id: 'refs', label: 'With refs', title: "Scenes Claude took b-roll reference frames from", test: sc => refsOf(sc).length > 0},
  {id: 'shots', label: 'Screenshots', title: 'Scenes with your screenshots', test: sc => shotsOf(sc).length > 0},
];
const passes = sc => (FILTERS.find(f => f.id === SS.filter) || FILTERS[0]).test(sc);
function matchesQ(sc, q) {
  if (!q) return true;
  const n = q.replace(/^#/, '');
  const text = (sc.text || '').toLowerCase();
  if (/^\d+$/.test(n)) return String(sc.n) === n || text.includes(q);
  return text.includes(q) || (sc.description || '').toLowerCase().includes(q) || refsOf(sc).some(r => r.id.toLowerCase() === n);
}

// ---------------------------------------------------------------- geometry: the poster as large as a row allows
function geometry() {
  const src = (SS.data && SS.data.source) || {};
  const aspect = (src.width || 9) / Math.max(1, src.height || 16);
  const listW = Math.max(480, ($('#vlist') || {}).clientWidth || 1000);
  const H = innerHeight;
  const cl = (x, a, b) => Math.round(Math.min(b, Math.max(a, x)));
  let vw, vh;
  if (aspect < 0.95) { vh = cl(H * 0.36, 250, 400); vw = Math.round(vh * aspect); }
  else if (aspect > 1.05) { vw = cl(listW * 0.32, 260, 520); vh = Math.round(vw / aspect); }
  else { vw = vh = cl(H * 0.32, 230, 360); }
  const inner = Math.max(vh, 250);
  const detailW = listW - 30 - vw - 18;
  const wide = detailW >= 600;
  return {aspect, vw, vh, inner, h: inner + 26 + 14, wide, framesW: wide ? Math.round(detailW * 0.46) - 12 : detailW,
          thumbMax: inner - 34 - 26, narrowTh: aspect < 1 ? 96 : 64};
}
function fitThumbs(n, g) {
  let best = {h: 40, perRow: n};
  for (let rows = 1; rows <= Math.min(3, n); rows++) {
    const perRow = Math.ceil(n / rows);
    const h = Math.floor(Math.min((g.thumbMax - (rows - 1) * 8) / rows, (g.framesW - (perRow - 1) * 8) / (perRow * g.aspect)));
    if (h > best.h) best = {h, perRow};
  }
  best.h = Math.min(best.h, g.thumbMax);
  return best;
}
function refGeo() {
  const H = innerHeight;
  const ph = Math.round(Math.min(320, Math.max(220, H * 0.3)));
  return {ph, pw: Math.round(ph * 9 / 16), h: ph + 26 + 14};
}

// ---------------------------------------------------------------- the list's rows
export function rows() {
  if (!SS.vid) pickVideo();
  if (!SS.refs && !SS.refsLoading) loadRefs();
  if (SS.view === 'refs') return refRows();
  if (!videos().length) return [{id: 'ssnote:empty', kind: 'ssnote', h: 140}];
  const v = videos().find(x => x.id === SS.vid);
  if (!SS.data || SS.data.vid !== SS.vid) { load(SS.vid); return [{id: `ssnote:${SS.vid}:load`, kind: 'ssnote', h: 120}]; }
  if (SS.data.status !== 'ready' || (v && v.status !== 'ready')) return [{id: `ssnote:${SS.vid}:${SS.data.status}`, kind: 'ssnote', h: 140}];
  const q = S.query.trim().toLowerCase();
  SS.list = SS.data.scenes.filter(sc => passes(sc) && matchesQ(sc, q));
  const g = geometry();
  const sig = `${g.vw}x${g.vh}x${g.h}x${g.wide}x${g.framesW}`;
  if (sig !== SS.geoSig && SS.geoSig && UI.list) {          // new sizes (the window changed): redraw, and stay on the scene
    stopPreview(); for (const el of UI.list.mounted.values()) el.remove(); UI.list.mounted.clear(); UI.list.pinned.clear(); UI.list.deferred.clear();
    const n = SS.cur;
    if (n !== null) queueMicrotask(() => { if (isOn() && SS.view === 'scenes' && UI.list.index.has(rowId(n))) focusScene(n, {instant: true, top: true}); });
  }
  SS.geo = g; SS.geoSig = sig;
  tlMarks();
  if (!SS.list.length) return [{id: `ssnote:${SS.vid}:none`, kind: 'ssnote', h: 110}];
  return SS.list.map(sc => ({id: rowId(sc.n), kind: 'scene', n: sc.n, h: g.h}));
}

export function render(r) {
  if (r.kind === 'scene') return rowHtml(r.n);
  if (r.kind === 'ssref') return refHtml(r.ref);
  if (r.kind === 'ssgroup') return groupHtml(r);
  return noteHtml(r);
}

function noteHtml(r) {
  const v = videos().find(x => x.id === SS.vid) || {};
  if (r.id === 'ssnote:empty') { const err = (section() || {}).error; return `<div class="ss-note">${icon(err ? 'warning' : 'info', err ? 'c-bad' : '')} <div>${err ? esc(err) : 'No reference video (SceneScope package) is linked to this kit yet. <span class="muted">Link one in <b>reference\\videos.json</b> or switch to <b>B-roll refs</b> above.</span>'}</div></div>`; }
  if (r.id === 'ssnote:refs:load') return '<div class="ss-note muted">Opening the b-roll reference frames…</div>';
  if (r.id === 'ssnote:refs:none') return `<div class="ss-note">${SS.refs && SS.refs.exists ? 'No ref matches this filter or search.' : 'Claude has not collected b-roll reference frames for this kit yet (<b>reference\\broll_refs.json</b>).'}</div>`;
  if (r.id.endsWith(':load')) return `<div class="ss-note muted">Opening the scenes of ${esc(v.title || 'the video')}…</div>`;
  if (r.id.endsWith(':none')) return `<div class="ss-note">No scene matches${S.query ? ` “${esc(S.query)}”` : ''}${SS.filter !== 'all' ? ` in ${esc((FILTERS.find(f => f.id === SS.filter) || {}).label)}` : ''}. <span class="muted">${SS.data ? SS.data.scenes.length : ''} scenes in all.</span></div>`;
  if (r.id.endsWith(':missing')) return `<div class="ss-note">${icon('warning', 'c-bad')} The SceneScope package of “${esc(v.title)}” is not where <b>reference\\videos.json</b> says: <span class="muted">${esc(v.package || '')}</span></div>`;
  return `<div class="ss-note">${icon('hourglass-medium', 'c-warn')} SceneScope is still analysing “${esc(v.title || '')}”. <span class="muted">Its scenes appear here by themselves when the package is finished (when its AGENT_BRIEF.md is written).</span></div>`;
}

function refChips(sc) {
  const rs = refsOf(sc);
  return rs.length ? `<span class="ss-refs">${rs.map(r => `<button class="rchip${r.hook_idea ? ' hk' : ''}" data-gotoref="${esc(r.id)}" title="${esc(`${r.id}: ${r.shows || ''}${r.hook_idea ? ` · hook idea: ${r.hook_idea}` : ''} · click to see the ref`)}">${esc(r.id)}</button>`).join('')}</span>` : '';
}

function rowHtml(n) {
  const sc = byN(n);
  if (!sc) return '';
  const g = SS.geo;
  const kc = KIND[sc.kind] || 'k-cut';
  const words = sceneWords(sc);
  const live = IP.vid === SS.vid && IP.scene === n;
  const shots = shotsOf(sc);
  const fit = g.wide ? fitThumbs(Math.max(1, shots.length), g) : {h: g.narrowTh, perRow: shots.length};
  const th = Math.min(fit.h, 200), tw = Math.round(th * g.aspect);
  const poster = fileUrl(g.vh >= 300 ? (sc.poster || sc.poster_thumb) : (sc.poster_thumb || sc.poster)) || (sc.frames && sc.frames[0] ? fileUrl(sc.frames[0].thumb) : '');
  const conf = sc.kind === 'Start' ? 'First scene' : `Found by ${(sc.found_by || []).join(' + ') || 'the detectors'}, confidence ${Math.round((sc.confidence || 0) * 100)}%`;
  const ty = typeOf(sc);
  const strip = shots.map(s => `<div class="ss-f ss-shot" data-shot="${esc(s.id)}" style="width:${tw}px;height:${th}px" title="Your screenshot at ${clock(s.t)} (frame ${s.frame}${s.size ? `, ${s.size[0]}×${s.size[1]}` : ''}) · click to enlarge">
      <img src="${shotUrl(s, SS.data, tw <= 220)}" alt="" decoding="async" draggable="false"><span class="ss-fcap">${clock(s.t, 2)}</span>
      <button class="ss-fx" data-shotrm="${esc(s.id)}" title="Take this screenshot off the page (the file moves to _removed)">${icon('x')}</button></div>`).join('');
  return `<article class="card ss-row${SS.cur === n ? ' is-cur' : ''}${live ? ' vlive' : ''}${g.wide ? ' wide' : ''}" data-ssn="${n}" style="--ssh:${g.inner}px">
    <div class="ss-v ${kc}" data-ssv="${n}" style="width:${g.vw}px;height:${g.vh}px">
      ${poster ? `<img class="ss-poster" src="${poster}" alt="" decoding="async" draggable="false">` : '<div class="ss-poster none"></div>'}
      <span class="ss-num">${n}</span><span class="ss-kind">${esc(sc.kind === 'Start' ? 'Start' : sc.kind)}</span>
      <div class="ss-foot"><span>${clock(sc.start)}</span><span>${sc.duration.toFixed(2)} s</span></div>
      <button class="ss-play" data-ssplay="${n}" title="Play from scene ${n} in the viewer">${icon('play-fill')}</button>
    </div>
    <div class="ss-d">
      <div class="ss-head"><span class="ss-title">Scene ${n}</span><span class="ss-time">${clock(sc.start)} → ${clock(sc.end)}</span><span class="muted">${sc.duration.toFixed(2)} s</span>
        <span class="ss-kchip ${kc}" title="${esc(conf)}"><i></i>${esc(sc.label || sc.kind)}${sc.kind === 'Start' ? '' : `<span class="ss-conf">${Math.round((sc.confidence || 0) * 100)}%</span>`}</span>
        ${ty ? `<span class="tag2 ty-${ty}">${ty === 'avatar' ? `${icon('microphone')}Talking head` : `${icon('film-strip')}B-roll`}</span>` : ''}
        ${refChips(sc)}<span class="grow"></span>${live ? `<span class="ss-livetag">${icon('play-fill')}in the viewer</span>` : ''}</div>
      <div class="ss-caps"><div class="ss-lab">Captions <span class="muted">· ${words.length ? `${words.length} words` : 'no speech'}</span></div>
        <div class="ss-words${live ? ' speak' : ''}">${words.length ? words.map((w, i) => `<span class="w" data-wi="${i}" title="${clock(w.start, 3)} – ${clock(w.end, 3)} · click to play from here">${esc(w.w)}</span>`).join(' ') : '<span class="muted nosp">Nothing is said in this scene.</span>'}</div></div>
      <div class="ss-frames"><div class="ss-lab">Screenshots <span class="muted">· ${shots.length ? shots.length : 'none yet: play it in the viewer, then S'}</span></div>
        <div class="ss-strip" ${g.wide && shots.length ? `style="width:${fit.perRow * (tw + 8) - 8}px"` : ''}>${strip}</div></div>
      <div class="ss-desc"><div class="ss-lab">Description</div>${sc.description ? `<p class="ss-text" title="${esc(sc.description)}">${esc(sc.description)}</p>` : '<p class="ss-text muted">Not described yet. Claude writes the descriptions with <i>scenescope describe</i>; they show here as soon as they exist.</p>'}</div>
    </div>
  </article>`;
}

// ---------------------------------------------------------------- the b-roll refs: one card per ref, grouped
function refPass(r) {
  const f = SS.refFilter;
  if (f === 'hooks' && !(r.hook_idea || /^hook/i.test(r.family || ''))) return false;
  if (f === 'clean' && !(r.clean || []).length) return false;
  if (f.startsWith('fam:') && (r.family || 'other') !== f.slice(4)) return false;
  const q = S.query.trim().toLowerCase();
  if (!q) return true;
  const hay = `${r.id} ${r.words || ''} ${r.shows || ''} ${r.why || ''} ${r.for_our_line || ''} ${r.family || ''} ${r.hook_idea || ''} ${r.dog || ''}`.toLowerCase();
  return q.split(/\s+/).every(w => hay.includes(w));
}
const lineSection = r => { const m = String(r.for_our_line || '').match(/^([^:"“]{1,40}):/); return m ? m[1].trim() : 'Other'; };
const normQ = s => String(s || '').toLowerCase().replace(/[‘’`]/g, "'").replace(/[“”]/g, '"').replace(/\s+/g, ' ');
function scriptPos(r) {
  if (!SS.script) return 1e9;
  const m = String(r.for_our_line || '').match(/["“]([^"”]{4,})["”]/);
  if (!m) return 1e9;
  const i = SS.script.indexOf(normQ(m[1]).trim());
  return i < 0 ? 1e9 : i;
}
async function loadScript() {
  if (SS.script !== null || SS.scriptLoading) return;
  SS.scriptLoading = true;
  try { const d = await api(`/api/kits/${SLUG()}/document`); SS.script = normQ(d.script || ''); } catch (e) { SS.script = ''; }
  SS.scriptLoading = false;
  if (isOn() && SS.view === 'refs') UI.relayout();
}
function refRows() {
  if (!SS.refs) return [{id: 'ssnote:refs:load', kind: 'ssnote', h: 120}];
  const g = refGeo();
  SS.rgeo = g;
  let list = SS.refs.refs.filter(refPass);
  const groups = new Map();
  if (SS.refSort === 'script') {
    if (SS.script === null) loadScript();
    list = list.slice().sort((a, b) => scriptPos(a) - scriptPos(b) || a.id.localeCompare(b.id, undefined, {numeric: true}));
    for (const r of list) { const k = lineSection(r); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(r); }
  } else {
    for (const f of SS.refs.families) groups.set(f, []);
    for (const r of list) { const k = r.family || 'other'; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(r); }
  }
  const out = [];
  SS.refRows = [];
  let gi = 0;
  for (const [k, rs] of groups) {
    if (!rs.length) continue;
    gi++;
    out.push({id: `ssg:${k}`, kind: 'ssgroup', label: k, n: gi, refs: rs, h: 64});
    for (const r of rs) { out.push({id: `ssr:${r.id}`, kind: 'ssref', ref: r, h: g.h}); SS.refRows.push(r); }
  }
  if (!out.length) return [{id: 'ssnote:refs:none', kind: 'ssnote', h: 110}];
  return out;
}
function groupHtml(r) {
  const hooks = r.refs.filter(x => x.hook_idea).length;
  const strip = r.refs.slice(0, 40).map(x => `<img src="${esc(x.thumb || x.src || '')}" alt="" title="${esc(x.id)}" data-gotoref="${esc(x.id)}" decoding="async" loading="lazy">`).join('');
  return `<div class="grp ssg"><div class="gl"><span class="gid">${r.n}</span><span class="gname">${esc(r.label)}</span><span class="gn">${r.refs.length} ref${r.refs.length === 1 ? '' : 's'}${hooks ? ` · ${hooks} hook idea${hooks === 1 ? '' : 's'}` : ''}</span><span class="ssg-strip">${strip}</span></div></div>`;
}
function refHtml(r) {
  const g = SS.rgeo || refGeo();
  const pics = [{src: r.thumb || r.src, label: 'Reference frame'}, ...(r.clean || []).slice(0, 2).map((c, i, a) => ({src: c.thumb || c.src, label: a.length > 1 ? `Clean copy ${i + 1}` : 'Clean copy'}))];
  const v = videos().find(x => x.id === r.vid);
  const where = `${esc(r.vlabel || r.video || '')}${r.scene ? ` · scene ${esc(r.scene)}` : ''}${r.time ? ` · ${esc(r.time)}` : ''}`;
  const dd = (t, x) => x ? `<dt>${t}</dt><dd>${esc(x)}</dd>` : '';
  return `<article class="card ss-ref${SS.refCur === r.id ? ' is-cur' : ''}" data-ref="${esc(r.id)}" style="--rph:${g.ph}px;--rpw:${g.pw}px">
    <div class="sr-pics">${pics.map((p, i) => `<figure class="sr-pic${i ? ' clean' : ''}" data-rpic="${i}" title="${esc(p.label)} · click to enlarge">${p.src ? `<img src="${esc(p.src)}" alt="" decoding="async" draggable="false">` : ''}<figcaption>${esc(p.label)}</figcaption></figure>`).join('')}
      ${!(r.clean || []).length ? `<figure class="sr-pic none"><span>Clean copy<br><span class="muted">not made yet</span></span></figure>` : ''}</div>
    <div class="sr-d">
      <div class="ss-head"><span class="ss-title">${esc(r.id)}</span><span class="tag2">${esc(r.family || '')}</span>${r.hook_idea ? `<span class="hk-badge" title="${esc(r.hook_idea)}">${icon('sparkle-fill')}${esc(r.hook_idea)}</span>` : ''}
        <span class="muted sr-where">${where}</span><span class="grow"></span>
        ${r.vid && r.scene ? `<button class="btn sm" data-goscene="${esc(r.vid)}:${esc(r.scene)}" title="Open scene ${esc(r.scene)} of ${esc(v ? v.title : r.vid)}">Scene ${esc(r.scene)} ${icon('caret-right')}</button>` : ''}</div>
      ${r.words ? `<p class="sr-words">“${esc(r.words)}”</p>` : ''}
      <dl class="sr-dl">${dd('Shows', r.shows)}${dd('For our line', r.for_our_line)}${dd('Why', r.why)}${dd('Dog', r.dog)}${dd('People', r.people)}${dd('Caption box', r.caption_box)}</dl>
    </div></article>`;
}

// ---------------------------------------------------------------- the header and the bar (in the filter row)
export function headHtml() {
  if (SS.view === 'refs') {
    const n = SS.refs ? SS.refs.refs.length : 0;
    const clean = SS.refs ? SS.refs.refs.filter(r => (r.clean || []).length).length : 0;
    return `<div class="sechead ss-sechead"><h2>${icon('images')}B-roll refs</h2><p>${n} reference frames Claude picked from the reference videos for our b-rolls${n ? `, ${clean} with a clean copy (captions removed on Flow)` : ''}. One card per ref, grouped by family${SS.refSort === 'script' ? ' (here: in our script\'s order)' : ''}.</p></div>
      <p class="ss-keys muted small">Click a ref: it plays from that moment in the viewer. Its pictures enlarge on click. B goes back to the scenes · ↑ ↓ refs · / search</p>`;
  }
  const v = videos().find(x => x.id === SS.vid) || {};
  const d = SS.data && SS.data.vid === SS.vid ? SS.data : null;
  const st = d && d.stats ? d.stats : {};
  const bits = d && d.status === 'ready' ? [
    `${dur(d.source.duration || 0)}`, `${d.scenes.length} scenes`,
    [st.cuts ? `${st.cuts} cuts` : '', st.jump_cuts ? `${st.jump_cuts} jump cuts` : '', st.transitions ? `${st.transitions} transition${st.transitions === 1 ? '' : 's'}` : ''].filter(Boolean).join(', '),
    st.words ? `${st.words} words` : 'no speech', `${d.scenes.filter(s => s.description).length} described`,
    `${(d.shots || []).length} screenshot${(d.shots || []).length === 1 ? '' : 's'}`,
  ].filter(Boolean) : [];
  if (!videos().length) {
    return `<div class="sechead ss-sechead"><h2>${icon((section() || {}).icon || 'rows')}${esc((section() || {}).label || 'Scenes')}</h2>
      <p class="muted">No reference video linked to this kit yet.</p></div>`;
  }
  return `<div class="sechead ss-sechead"><h2>${icon((section() || {}).icon || 'rows')}${esc((section() || {}).label || 'Scenes')}</h2>
    <p><b>${esc(v.label || '')}</b> · ${esc(v.title || '')}${bits.length ? ` · ${bits.map(esc).join(' · ')}` : ''}</p></div>
    <p class="ss-keys muted small" title="${esc(v.package || '')}">Click a scene: it plays in the viewer, with the timeline under it. S screenshot · Space play / pause · ← → one frame · ↑ ↓ scenes · J L 1 s · + − zoom the timeline · B the b-roll refs · / search</p>`;
}

export function tabCount(s) {
  const vs = s.videos || [];
  const v = vs.find(x => x.id === SS.vid) || vs.find(x => x.status === 'ready') || vs[0];
  return v && v.scenes ? v.scenes : 0;
}

export function renderBar() {
  const bar = $('#ssbar');
  if (!bar) return;
  if (!isOn()) { bar.hidden = true; return; }
  bar.hidden = false;
  if (!SS.vid) pickVideo();
  const vs = videos();
  const tog = (k, ic, label, title) => `<button class="chip ss-tog${SS[k] ? ' on' : ''}" data-sstog="${k}" aria-pressed="${SS[k]}" title="${esc(title)}">${icon(ic)}${label}</button>`;
  const nref = SS.refs ? SS.refs.refs.length : 0;
  const views = `<div class="ss-views" role="tablist"><button class="chip${SS.view === 'scenes' ? ' on' : ''}" data-ssview="scenes" title="Every scene of the video (B)">${icon('rows')}Scenes</button><button class="chip${SS.view === 'refs' ? ' on' : ''}" data-ssview="refs" title="Claude's b-roll reference frames (B)">${icon('images')}B-roll refs<span class="cn">${nref || ''}</span></button></div>`;
  let top, chips;
  if (SS.view === 'refs') {
    const all = SS.refs ? SS.refs.refs : [];
    const c = (f) => all.filter(f).length;
    const fams = SS.refs ? SS.refs.families : [];
    const chip = (id, label, n, title = '') => `<button class="chip${SS.refFilter === id ? ' on' : ''}" data-ssrf="${esc(id)}" title="${esc(title || label)}">${esc(label)}<span class="cn">${n}</span></button>`;
    chips = `<div class="ss-filters">${chip('all', 'All', all.length)}${chip('hooks', 'Hook ideas', c(r => r.hook_idea || /^hook/i.test(r.family || '')))}${chip('clean', 'With a clean copy', c(r => (r.clean || []).length))}
      ${fams.map(f => chip(`fam:${f}`, f, c(r => (r.family || 'other') === f), `Family: ${f}`)).join('')}</div>`;
    top = `<div class="ss-top">${views}<span class="grow"></span>
      <div class="ss-sort"><button class="chip${SS.refSort === 'family' ? ' on' : ''}" data-sssort="family" title="Grouped by family, in Claude's order">By family</button><button class="chip${SS.refSort === 'script' ? ' on' : ''}" data-sssort="script" title="In the order of our script's lines">Our script order</button></div>
      ${SS.refs && SS.refs.sheet ? `<button class="chip" data-sssheet title="The whole sheet, as Claude showed it in the chat">${icon('image-square')}The sheet</button>` : ''}</div>`;
  } else {
    const sel = vs.length > 1 ? `<div class="ss-sel" role="tablist" aria-label="Video">${vs.map(v => `<button class="chip ss-vid${v.id === SS.vid ? ' on' : ''}" role="tab" aria-selected="${v.id === SS.vid}" data-ssvid="${esc(v.id)}"
        title="${esc(v.title)}${v.scenes ? ` · ${v.scenes} scenes · ${dur(v.duration || 0)}` : ''}${v.status !== 'ready' ? ' · still being analysed' : ''}">${v.status !== 'ready' ? icon('hourglass-medium') : ''}<b>${esc(v.label)}</b><span class="ss-vt">${esc(v.title)}</span></button>`).join('')}</div>`
      : `<div class="ss-sel"><span class="ss-one"><b>${esc((vs[0] || {}).label || '')}</b><span class="ss-vt">${esc((vs[0] || {}).title || '')}</span></span></div>`;
    const d = SS.data && SS.data.vid === SS.vid && SS.data.status === 'ready' ? SS.data : null;
    const count = d ? (SS.list.length === d.scenes.length ? `${d.scenes.length} scenes` : `${SS.list.length} of ${d.scenes.length}`) : '';
    top = `<div class="ss-top">${views}${sel}<span class="grow"></span><span class="ss-count">${count}</span>
      ${tog('follow', 'eye', 'Follow', SS.follow ? 'Follow: on (the list follows the scene playing in the viewer)' : 'Follow: off')}
      ${tog('hover', 'play', 'Hover preview', SS.hover ? 'Preview on hover: on' : 'Preview on hover: off')}</div>`;
    chips = d ? `<div class="ss-filters">${FILTERS.map(f => `<button class="chip${SS.filter === f.id ? ' on' : ''}" data-ssf="${f.id}" title="${esc(f.title || f.label)}">${esc(f.label)}<span class="cn">${d.scenes.filter(f.test).length}</span></button>`).join('')}</div>` : '';
  }
  const html = top + chips;
  if (bar.dataset.h !== html) { bar.dataset.h = html; bar.innerHTML = html; }
}

// ---------------------------------------------------------------- loading and the light poll
function pickVideo() {
  const vs = videos();
  const saved = LS.get(`kit:${S.slug}:ssvid`, null);
  const v = vs.find(x => x.id === saved) || vs.find(x => x.status === 'ready') || vs[0];
  SS.vid = v ? v.id : null;
}

function setData(d) {
  SS.data = d; SS.cache.set(d.vid, d);
  SS.index = new Map(d.scenes.map((sc, i) => [sc.n, i]));
  if (SS.cur === null || !SS.index.has(SS.cur)) SS.cur = d.scenes.length ? d.scenes[0].n : null;
}

let pending = null;
async function fetchPkg(vid) {
  if (SS.cache.has(vid)) return SS.cache.get(vid);
  if (SS.loading.has(vid)) { while (SS.loading.has(vid)) await new Promise(r => setTimeout(r, 60)); return SS.cache.get(vid) || null; }
  SS.loading.add(vid);
  try { const d = await api(`${base(vid)}`); SS.cache.set(vid, d); return d; }
  catch (err) { UI.toast(`Scenes not loaded: ${err.message}`, 'bad'); return null; }
  finally { SS.loading.delete(vid); }
}
async function load(vid) {
  if (!vid) return;
  const d = await fetchPkg(vid);
  if (!d || SS.vid !== vid) return;
  setData(d);
  if (!isOn()) return;
  UI.renderChrome(); UI.renderAbove(); UI.relayout();
  if (SS.revealOnLoad) entered();
  if (SS.view === 'scenes' && d.status === 'ready' && IP.vid !== vid) ipLoad(vid, (byN(SS.cur) || {start: 0}).start, false);
  UI.hash();
}
async function loadRefs() {
  if (SS.refsLoading) return;
  SS.refsLoading = true;
  try { setRefs(await api(`/api/kits/${SLUG()}/brollrefs`)); }
  catch (e) { SS.refs = {refs: [], families: [], exists: false, rev: 'none'}; }
  finally { SS.refsLoading = false; }
  if (isOn()) { UI.renderChrome(); UI.renderAbove(); UI.relayout(); if (SS.view === 'refs' && SS.revealOnLoad) entered(); }
}
function setRefs(d) {
  SS.refs = d;
  SS.refIndex = new Map(d.refs.map(r => [r.id, r]));
  SS.refsByScene = new Map();
  for (const r of d.refs) { if (!r.vid || !r.scene) continue; const k = `${r.vid}:${r.scene}`; if (!SS.refsByScene.has(k)) SS.refsByScene.set(k, []); SS.refsByScene.get(k).push(r); }
}

export async function poll() {
  if (!isOn() || SS.polling) return;
  SS.polling = true;
  try {
    if (SS.data && SS.data.vid === SS.vid) {
      const d = await api(`${base(SS.vid)}?since=${encodeURIComponent(SS.data.rev)}`);
      if (!d.same && d.vid === SS.vid) {
        const wasReady = SS.data.status === 'ready';
        stopPreview();
        SS.cache.set(d.vid, d); setData(d);
        if (IP.vid === d.vid) { IP.d = d; tlBuild(true); }
        if (SS.view === 'scenes') { UI.renderAbove(); UI.relayout(); if (wasReady && UI.list) UI.list.refreshAll(); }
        renderBar();
      }
    }
    if (SS.refs) {
      const r = await api(`/api/kits/${SLUG()}/brollrefs?since=${encodeURIComponent(SS.refs.rev)}`);
      if (!r.same) { setRefs(r); tlMarks(); renderBar(); if (SS.view === 'refs') UI.relayout(); if (UI.list) UI.list.refreshAll(); }
    }
  } catch (e) { /* the next poll tries again */ } finally { SS.polling = false; }
}

// ---------------------------------------------------------------- entering, leaving, choosing a video or a view
let pendingScene = null, pendingRef = null;
export function enter(vid, n) {
  if (vid === 'refs') { SS.view = 'refs'; pendingRef = n || null; return; }
  if (vid && videos().some(v => v.id === vid)) {
    SS.view = 'scenes';
    if (vid !== SS.vid) { stopPreview(); SS.vid = vid; SS.data = SS.cache.get(vid) || null; if (SS.data) setData(SS.data); }
  }
  if (!SS.vid) pickVideo();
  pendingScene = n && /^\d+$/.test(String(n)) ? Number(n) : null;
}
export function entered() {
  showInspector(true);
  if (SS.view === 'refs') {
    if (!SS.refs) { SS.revealOnLoad = true; return; }
    SS.revealOnLoad = false;
    const id = pendingRef || SS.refCur; pendingRef = null;
    if (id && SS.refIndex.has(id) && UI.list && UI.list.index.has(`ssr:${id}`)) { focusRef(id, {top: true}); playRef(SS.refIndex.get(id), false); return UI.hash(); }
    if (!IP.vid && SS.vid) { const d = SS.cache.get(SS.vid); if (d && d.status === 'ready') ipLoad(SS.vid, 0, false); else fetchPkg(SS.vid).then(x => { if (x && x.status === 'ready' && !IP.vid) ipLoad(SS.vid, 0, false); }); }
    UI.hash();
    return;
  }
  if (!SS.vid) { UI.hash(); return; }
  if (!SS.data || SS.data.vid !== SS.vid || SS.data.status !== 'ready') { SS.revealOnLoad = true; return; }
  SS.revealOnLoad = false;
  const n = pendingScene !== null && SS.index.has(pendingScene) ? pendingScene : SS.cur;
  pendingScene = null;
  if (n !== null && UI.list && UI.list.index.has(rowId(n))) focusScene(n, {instant: true, top: n !== (SS.list[0] || {}).n});
  else if (UI.list && SS.list[0]) focusScene(SS.list[0].n, {instant: true});
  if (IP.vid !== SS.vid) ipLoad(SS.vid, (byN(SS.cur) || {start: 0}).start, false);
  else tlBuild();
  UI.hash();
}

export function leave() {
  stopPreview();
  if (P.v) { P.v.pause(); P.v.removeAttribute('src'); delete P.v.dataset.src; P.v.load(); }   // frees the decoder
  if (IP.v) { IP.v.pause(); IP.v.removeAttribute('src'); IP.url = ''; IP.v.load(); }
  IP.vid = null; IP.d = null; IP.sig = '';
  cancelTick();
  VW.close();
  showInspector(false);
}

export function chooseVideo(vid) {
  if (vid === SS.vid || !videos().some(v => v.id === vid)) return;
  stopPreview();
  SS.vid = vid; LS.set(`kit:${S.slug}:ssvid`, vid);
  SS.data = SS.cache.get(vid) || null; SS.cur = null;
  if (SS.data) setData(SS.data);
  UI.renderChrome(); UI.renderAbove(); UI.relayout();
  if (UI.list) UI.list.sc.scrollTo({top: Math.max(0, UI.list.listTop - 10), behavior: 'auto'});
  if (SS.data && SS.data.status === 'ready') ipLoad(vid, 0, false);
  UI.hash();
}
function setView(v) {
  if (v === SS.view) return;
  stopPreview();
  SS.view = v; LS.set('kit:ss.view', v);
  UI.renderChrome(); UI.renderAbove(); UI.relayout();
  if (UI.list) UI.list.sc.scrollTo({top: Math.max(0, UI.list.listTop - 10), behavior: 'auto'});
  if (v === 'scenes') { if (SS.vid && IP.vid !== SS.vid && SS.data && SS.data.status === 'ready') ipLoad(SS.vid, (byN(SS.cur) || {start: 0}).start, false); if (SS.cur !== null) focusScene(SS.cur, {instant: true}); }
  else if (SS.refCur) focusRef(SS.refCur, {instant: true});
  UI.hash();
}
export const hashPart = () => SS.view === 'refs' ? ['refs', SS.refCur].filter(Boolean) : [SS.vid, SS.cur].filter(x => x !== null && x !== undefined);

// ---------------------------------------------------------------- the cursor scene / ref
function setCur(n) {
  if (SS.cur === n) return;
  const old = SS.cur; SS.cur = n;
  for (const [m, on] of [[old, false], [n, true]]) { const el = UI.list && UI.list.el(rowId(m)); const c = el && el.querySelector('.ss-row'); if (c) c.classList.toggle('is-cur', on); }
  tlCur();
  UI.hash();
}
function focusScene(n, opts = {}) {
  setCur(n);
  if (!UI.list) return;
  const id = rowId(n);
  if (opts.top) { const i = UI.list.index.get(id); if (i !== undefined) UI.list.sc.scrollTo({top: UI.list.listTop + UI.list.tops[i] - 8, behavior: 'auto'}); }
  else UI.list.reveal(id, !!opts.instant);
  if (opts.top || opts.instant) UI.list.update();
  if (opts.flash) setTimeout(() => { const el = UI.list.el(id); const c = el && el.querySelector('.ss-row'); if (c) { c.classList.remove('flash'); void c.offsetWidth; c.classList.add('flash'); } }, opts.instant ? 0 : 380);
}
function move(d, held) {
  if (SS.view === 'refs') {
    const rs = SS.refRows; if (!rs.length) return;
    let i = rs.findIndex(r => r.id === SS.refCur); i = i < 0 ? 0 : i + d;
    if (i < 0 || i >= rs.length) return;
    focusRef(rs[i].id, {instant: !!held}); playRef(rs[i], false);
    return;
  }
  if (!SS.list.length) return;
  let i = SS.list.findIndex(sc => sc.n === SS.cur);
  if (i < 0) i = 0; else i += d;
  if (i < 0 || i >= SS.list.length) return;
  const n = SS.list[i].n;
  focusScene(n, {instant: !!held});
  ipSeekScene(n, IP.v && !IP.v.paused);
}
export function jumpTo(n) {
  if (!SS.index.has(n)) return;
  if (!SS.list.some(sc => sc.n === n)) { S.query = ''; $('#q').value = ''; SS.filter = 'all'; UI.relayout(); renderBar(); }
  focusScene(n, {flash: true, top: true});
}
function setRefCur(id) {
  if (SS.refCur === id) return;
  const old = SS.refCur; SS.refCur = id;
  for (const [m, on] of [[old, false], [id, true]]) { const el = UI.list && UI.list.el(`ssr:${m}`); const c = el && el.querySelector('.ss-ref'); if (c) c.classList.toggle('is-cur', on); }
  UI.hash();
}
function focusRef(id, opts = {}) {
  setRefCur(id);
  if (!UI.list) return;
  const rid = `ssr:${id}`;
  if (!UI.list.index.has(rid)) { SS.refFilter = 'all'; S.query = ''; $('#q').value = ''; UI.relayout(); renderBar(); }
  if (opts.top) { const i = UI.list.index.get(rid); if (i !== undefined) UI.list.sc.scrollTo({top: UI.list.listTop + UI.list.tops[i] - 8, behavior: 'auto'}); UI.list.update(); }
  else UI.list.reveal(rid, !!opts.instant);
  if (opts.flash) setTimeout(() => { const el = UI.list.el(rid); const c = el && el.querySelector('.ss-ref'); if (c) { c.classList.remove('flash'); void c.offsetWidth; c.classList.add('flash'); } }, 300);
}
function gotoRef(id) {
  if (!SS.refIndex.has(id)) return;
  if (SS.view !== 'refs') setView('refs');
  focusRef(id, {top: true, flash: true});
  playRef(SS.refIndex.get(id), false);
}
async function gotoScene(vid, n) {
  if (SS.view !== 'scenes') { SS.view = 'scenes'; LS.set('kit:ss.view', 'scenes'); }
  if (vid !== SS.vid) { SS.vid = vid; LS.set(`kit:${S.slug}:ssvid`, vid); SS.data = SS.cache.get(vid) || null; if (SS.data) setData(SS.data); }
  UI.renderChrome(); UI.renderAbove(); UI.relayout();
  const d = await fetchPkg(vid);
  if (!d) return;
  if (SS.data !== d) { setData(d); UI.renderChrome(); UI.renderAbove(); UI.relayout(); }
  jumpTo(n);
  ipLoad(vid, (byN(n) || {start: 0}).start, false);
}
function playRef(r, play) {
  if (!r || !r.vid) return;
  const t = parseTime(r.time);
  fetchPkg(r.vid).then(d => {
    if (!d || d.status !== 'ready') return;
    const sc = d.scenes.find(s => String(s.n) === String(r.scene));
    ipLoad(r.vid, t !== null ? t : (sc ? sc.start : 0), play);
  });
}

// ---------------------------------------------------------------- the rows' hover preview (silent; ONE shared <video>)
function previewer() {
  if (P.v) return P.v;
  const v = document.createElement('video');
  v.className = 'ss-pv'; v.playsInline = true; v.preload = 'auto'; v.disablePictureInPicture = true; v.muted = true;
  v.addEventListener('playing', () => v.classList.add('shown'));
  v.addEventListener('ended', () => { const sc = byN(P.n); if (sc) { try { v.currentTime = sc.clip ? 0 : sc.start; } catch (e) { /* fine */ } v.play().catch(() => {}); } });
  v.addEventListener('timeupdate', () => { const sc = byN(P.n); if (sc && !sc.clip && v.currentTime >= sc.end - 0.03) { v.currentTime = sc.start; } });
  P.v = v;
  return v;
}
function preview(n) {
  const sc = byN(n); if (!sc) return;
  const url = sc.clip ? fileUrl(sc.clip) : SS.data.sourceExists ? `${base(SS.vid)}/source` : '';
  const el = UI.list && UI.list.el(rowId(n)); const box = el && el.querySelector('.ss-v');
  if (!url || !box) return;
  stopPreview();
  const v = previewer();
  P.n = n;
  if (v.dataset.src !== url) { v.dataset.src = url; v.src = url; }
  v.classList.remove('shown');
  box.appendChild(v); box.classList.add('previewing');
  const token = ++P.token;
  const go = () => { if (token !== P.token) return; try { v.currentTime = sc.clip ? 0 : sc.start; } catch (e) { /* not ready */ } v.play().catch(() => {}); };
  if (v.readyState >= 1) go(); else v.addEventListener('loadedmetadata', go, {once: true});
}
function stopPreview() {
  clearTimeout(P.hoverTimer); P.hoverN = null;
  const v = P.v; if (!v || P.n === null) return;
  P.token++;
  v.pause(); v.classList.remove('shown');
  const box = v.parentElement; if (box) { box.classList.remove('previewing'); box.removeChild(v); }
  P.n = null;
}
function onOver(e) {
  if (!isOn() || !SS.hover || SS.view !== 'scenes') return;
  const box = e.target.closest && e.target.closest('.ss-v[data-ssv]'); if (!box) return;
  const n = Number(box.dataset.ssv);
  if (P.hoverN === n) return;
  P.hoverN = n;
  clearTimeout(P.hoverTimer);
  P.hoverTimer = setTimeout(() => { if (P.hoverN === n) preview(n); }, HOVER_MS);
}
function onOut(e) {
  const box = e.target.closest && e.target.closest('.ss-v[data-ssv]'); if (!box) return;
  if (e.relatedTarget && box.contains(e.relatedTarget)) return;
  const n = Number(box.dataset.ssv);
  if (P.hoverN === n) { P.hoverN = null; clearTimeout(P.hoverTimer); }
  if (P.n === n) stopPreview();
}

// ---------------------------------------------------------------- the viewer: the whole video, the controls, the timeline
function buildInspector() {
  const box = document.createElement('div');
  box.id = 'ssinsp'; box.className = 'ssi'; box.hidden = true;
  box.innerHTML = `<div class="ssi-stage"><video class="ssi-v" playsinline preload="auto" disablepictureinpicture></video><div class="ssi-empty">Pick a scene: the whole video plays here.</div><div class="ssi-flash"></div><span class="ssi-badge" hidden></span></div>
    <div class="ssi-ctl">
      <button class="ibtn" data-ssi="play" title="Play / pause (Space)">${icon('play-fill')}</button>
      <span class="ssi-time"><b>0:00.00</b><span class="muted"> / 0:00.00</span></span>
      <span class="ssi-scene muted"></span><span class="grow"></span>
      <button class="ibtn" data-ssi="fprev" title="One frame back (←)">${icon('caret-left')}</button><button class="ibtn" data-ssi="fnext" title="One frame forward (→)">${icon('caret-right')}</button>
      <button class="chip ssi-speed" data-ssi="speed" title="Speed (0.25-2x)">1x</button>
      <button class="btn sm ssi-shot" data-ssi="shot" title="Screenshot: the frame on screen, cut from the source video at full resolution (S)">${icon('camera')}Screenshot <kbd>S</kbd></button>
    </div>
    <div class="ssi-tl">
      <div class="ssi-grip" title="Drag to make the timeline taller or shorter"></div>
      <div class="ssi-tlbar"><span class="muted small ssi-tlinfo"></span><span class="grow"></span>
        <button class="ibtn sm" data-ssi="zout" title="Zoom out (−)">−</button><button class="chip" data-ssi="fit" title="The whole video (0)">Fit</button><button class="ibtn sm" data-ssi="zin" title="Zoom in (+)">+</button></div>
      <div class="ssi-scroll"><div class="ssi-content">
        <div class="ssi-ruler"></div><div class="ssi-scenes"></div><div class="ssi-words"></div><div class="ssi-marks"></div>
        <div class="ssi-head"><i></i></div>
      </div></div>
    </div>`;
  $('#insp').appendChild(box);
  // the timeline goes across the whole window under both columns, like an editor's (the user, 2026-10-27: "full wide")
  const dock = $('#ssdock');
  dock.appendChild(box.querySelector('.ssi-tl'));
  const q = sel => box.querySelector(sel) || dock.querySelector(sel);
  IE = {box, dock, stage: q('.ssi-stage'), v: q('.ssi-v'), empty: q('.ssi-empty'), flash: q('.ssi-flash'),
        badge: q('.ssi-badge'), play: q('[data-ssi="play"]'), time: q('.ssi-time b'), total: q('.ssi-time .muted'),
        scene: q('.ssi-scene'), speed: q('.ssi-speed'), shot: q('.ssi-shot'), tl: q('.ssi-tl'),
        grip: q('.ssi-grip'), info: q('.ssi-tlinfo'), scroll: q('.ssi-scroll'), content: q('.ssi-content'),
        ruler: q('.ssi-ruler'), scenes: q('.ssi-scenes'), words: q('.ssi-words'), marks: q('.ssi-marks'),
        head: q('.ssi-head')};
  IP.v = IE.v;
  IE.tl.style.height = `${IP.h}px`;
  const v = IE.v;
  v.addEventListener('play', () => { IE.play.innerHTML = icon('pause'); if (SS.filter !== 'all') IP.scene = null; startTick(); });   // a filtered scene is skipped at once
  v.addEventListener('pause', () => { IE.play.innerHTML = icon('play-fill'); tick(); cancelTick(); });
  v.addEventListener('seeked', () => tick());
  v.addEventListener('timeupdate', () => tick());
  v.addEventListener('loadeddata', () => { IE.empty.hidden = true; tick(); });
  v.addEventListener('ended', () => { if (IP.clipN !== null && IP.d) { const i = IP.d.scenes.findIndex(s => s.n === IP.clipN); const nx = IP.d.scenes[i + 1]; if (nx) ipSeek(nx.start, true); } });
  v.addEventListener('ratechange', () => { IE.speed.textContent = `${v.playbackRate}x`; });
  v.addEventListener('error', () => { if (IP.url) UI.toast('The video could not be played in the viewer.', 'bad'); });
  v.addEventListener('click', () => togglePlay());
  box.addEventListener('click', onInspClick);
  dock.addEventListener('click', onInspClick);
  IE.scroll.addEventListener('scroll', () => { tlWindow(); }, {passive: true});
  IE.scroll.addEventListener('wheel', onWheel, {passive: false});
  IE.content.addEventListener('pointerdown', onScrubStart);
  IE.grip.addEventListener('pointerdown', onGrip);
  new ResizeObserver(() => { if (IE.tl.offsetParent) tlZoom(); }).observe(IE.scroll);
}
function showInspector(on) {
  if (!IE) return;
  IE.box.hidden = !on; IE.dock.hidden = !on;
  document.documentElement.classList.toggle('ss-mode', on);
  if (on) requestAnimationFrame(() => tlZoom());
}

function srcFor(t) {
  const d = IP.d;
  if (d.sourceExists) return {url: `${base(d.vid)}/source`, offset: 0, clipN: null};
  const sc = sceneAt(d, t);
  return sc && sc.clip ? {url: fileUrl(sc.clip, d), offset: sc.start, clipN: sc.n} : {url: '', offset: 0, clipN: null};
}
async function ipLoad(vid, t = 0, play = false) {
  const d = await fetchPkg(vid);
  if (!d || d.status !== 'ready' || !IE) return;
  if (IP.vid !== vid || IP.d !== d) { IP.vid = vid; IP.d = d; IP.scene = null; IP.wi = -1; tlBuild(true); }
  ipSeek(t, play);
}
function ipSeek(t, play) {
  const d = IP.d; if (!d || !IE) return;
  const dd = d.source.duration || 0;
  t = Math.max(0, Math.min(t, Math.max(0, dd - 0.02)));
  const s = srcFor(t);
  if (!s.url) { IE.empty.hidden = false; IE.empty.textContent = 'This video cannot play: no preview clips and the source video is not on disk.'; return; }
  const v = IP.v;
  const wasPlaying = play === undefined ? !v.paused : play;
  IP.offset = s.offset; IP.clipN = s.clipN;
  const go = () => { try { v.currentTime = Math.max(0, t - IP.offset); } catch (e) { /* not ready */ } if (wasPlaying) v.play().catch(() => {}); tick(); };
  if (IP.url !== s.url) { IP.url = s.url; v.src = s.url; v.addEventListener('loadedmetadata', go, {once: true}); }
  else if (v.readyState >= 1) go(); else v.addEventListener('loadedmetadata', go, {once: true});
  IE.empty.hidden = v.readyState >= 2;
}
function ipSeekScene(n, play) { const d = IP.vid === SS.vid ? IP.d : null; const sc = byN(n); if (!sc) return; if (!d) { ipLoad(SS.vid, sc.start, play); return; } ipSeek(sc.start + 0.001, play); }
const ipTime = () => IP.v ? IP.v.currentTime + IP.offset : 0;
const fps = () => (IP.d && IP.d.source && IP.d.source.fps) || 30;
function togglePlay() { const v = IP.v; if (!v || !IP.d) { if (SS.cur !== null) ipSeekScene(SS.cur, true); return; } if (v.paused) v.play().catch(() => {}); else v.pause(); }
function stepFrame(d) {
  const v = IP.v; if (!v || !IP.d) return;
  v.pause();
  const f = fps(), k = Math.floor(ipTime() * f + 1e-3) + d;
  ipSeek(Math.max(0, k / f + 0.0015), false);
}
function seekBy(s) { if (IP.d) ipSeek(ipTime() + s); }

function startTick() {
  cancelTick();
  const v = IP.v;
  const step = () => { tick(); IP.rvfc = 'requestVideoFrameCallback' in v ? v.requestVideoFrameCallback(step) : 0; if (!IP.rvfc) IP.raf = requestAnimationFrame(step); };
  step();
}
function cancelTick() { const v = IP.v; if (v && IP.rvfc && v.cancelVideoFrameCallback) v.cancelVideoFrameCallback(IP.rvfc); if (IP.raf) cancelAnimationFrame(IP.raf); IP.rvfc = 0; IP.raf = 0; }
function tick() {
  const d = IP.d; if (!d || !IE) return;
  const t = ipTime();
  IE.time.textContent = clock(t);
  const dd = d.source.duration || 0;
  IE.total.textContent = ` / ${clock(dd)}`;
  if (dd) { IE.head.style.left = `${(t / dd) * 100}%`; autoScroll(t); }
  const sc = sceneAt(d, t);
  // a filter on (B-roll only, Avatar only ...): playing skips the scenes it hides, like an editor playing a selection
  if (sc && sc.n !== IP.scene && !IP.v.paused && !IP.scrub && IP.vid === SS.vid && SS.view === 'scenes' && SS.filter !== 'all' && !passes(sc)) {
    const nx = d.scenes.find(x => x.start > sc.start && passes(x));
    if (nx) { ipSeek(nx.start + 0.001, true); return; }
    IP.v.pause();
  }
  if (sc && sc.n !== IP.scene) {
    const old = IP.scene; IP.scene = sc.n; IP.wi = -1;
    const ty = typeOf(sc);
    IE.scene.textContent = `Scene ${sc.n}${ty ? ` · ${ty === 'avatar' ? 'Talking head' : 'B-roll'}` : ''}`;
    if (IP.vid === SS.vid && SS.view === 'scenes') {
      for (const [m, on] of [[old, false], [sc.n, true]]) {
        const el = UI.list && UI.list.el(rowId(m)); const c = el && el.querySelector('.ss-row');
        if (c) { c.classList.toggle('vlive', on); const ws = c.querySelector('.ss-words'); if (ws) ws.classList.toggle('speak', on); if (!on) c.querySelectorAll('.w.cur, .w.past').forEach(w => w.classList.remove('cur', 'past')); }
      }
      if (SS.follow && !IP.v.paused && Date.now() - IP.userScroll > 2500 && SS.list.some(x => x.n === sc.n)) { setCur(sc.n); UI.list.reveal(rowId(sc.n), false); }
      else if (IP.v.paused) setCur(sc.n);
    }
    tlCur();
  }
  if (sc && IP.vid === SS.vid && SS.view === 'scenes') karaoke(sc, t);
}
function karaoke(sc, t) {
  const words = sceneWords(sc);
  const i = wordAt(words, t);
  if (i === IP.wi) return;
  IP.wi = i;
  const el = UI.list && UI.list.el(rowId(sc.n)); if (!el) return;
  const box = el.querySelector('.ss-words'); if (!box) return;
  box.classList.add('speak');
  box.querySelectorAll('.w').forEach(w => { const k = Number(w.dataset.wi); w.classList.toggle('cur', k === i); w.classList.toggle('past', i >= 0 && k < i); });
  const cur = i >= 0 ? box.querySelector(`.w[data-wi="${i}"]`) : null;
  if (cur) { const top = cur.offsetTop - box.offsetTop; if (top < box.scrollTop || top + cur.offsetHeight > box.scrollTop + box.clientHeight) box.scrollTop = top - box.clientHeight / 3; }
}

// screenshots: the frame on screen, cut on the server from the source video at full resolution
async function takeShot() {
  if (!IP.d || !IP.vid) { UI.toast('Play a scene in the viewer first.', 'warn'); return; }
  if (IP.shooting) return;
  IP.shooting = true; IE.shot.disabled = true;
  const t = ipTime(), vid = IP.vid;
  IE.flash.classList.remove('on'); void IE.flash.offsetWidth; IE.flash.classList.add('on');
  try {
    const r = await api(`${base(vid)}/shots`, {method: 'POST', body: {t}});
    const d = SS.cache.get(vid);
    if (d) d.shots = r.shots;                 // the poll brings the new revision
    const s = r.shot;
    UI.toast(`${s.new ? 'Screenshot saved' : 'Already saved'}: scene ${s.scene} at ${clock(s.t)}${s.size ? `, ${s.size[0]}×${s.size[1]}` : ''} (reference\\screenshots\\${vid})`, 'ok');
    tlMarks();
    if (vid === SS.vid && UI.list) { const id = rowId(s.scene); if (SS.view === 'scenes' && SS.filter === 'shots') UI.relayout(); else UI.list.refresh(id); }
    renderBar(); UI.renderAbove();
  } catch (e) { UI.toast(`No screenshot: ${e.message}`, 'bad'); }
  finally { IP.shooting = false; IE.shot.disabled = false; }
}
async function removeShot(id) {
  const vid = SS.vid;
  try {
    const r = await api(`${base(vid)}/shots`, {method: 'POST', body: {action: 'remove', id}});
    const d = SS.cache.get(vid);
    const was = d && (d.shots || []).find(s => s.id === id);
    if (d) d.shots = r.shots;
    UI.toast('Screenshot taken off the page (its file is in the _removed folder).');
    tlMarks();
    if (was && UI.list) UI.list.refresh(rowId(was.scene));
    renderBar(); UI.renderAbove();
  } catch (e) { UI.toast(`Not removed: ${e.message}`, 'bad'); }
}
function openShots(vid, id) {
  const d = SS.cache.get(vid); if (!d || !(d.shots || []).length) return;
  const list = d.shots.map(s => ({src: shotUrl(s, d), title: `Scene ${s.scene} · ${clock(s.t)} · frame ${s.frame}`, sub: `${s.size ? `${s.size[0]}×${s.size[1]} · ` : ''}reference\\screenshots\\${d.vid}\\${s.file}`}));
  VW.open(list, Math.max(0, d.shots.findIndex(s => s.id === id)));
}
function openRefPics(r, i) {
  const list = [{src: r.src, title: `${r.id} · reference frame`, sub: r.shows || ''}, ...(r.clean || []).map((c, k) => ({src: c.src, title: `${r.id} · clean copy ${k + 1}`, sub: 'Captions removed on Flow (CLEAN)'}))].filter(x => x.src);
  VW.open(list, i);
}

// ---------------------------------------------------------------- the timeline (an editor's: ruler, scenes, words, marks)
const TL_MAX_PPS = 400;
function fitPps() { const d = IP.d; return d && d.source.duration ? Math.max(1, (IE.scroll.clientWidth - 2) / d.source.duration) : 1; }
const pps = () => fitPps() * IP.zf;
function tlBuild(force) {
  const d = IP.d; if (!d || !IE) return;
  const sig = `${d.vid}|${d.rev}`;
  if (!force && sig === IP.sig) { tlMarks(); tlCur(); return; }
  IP.sig = sig;
  const dd = d.source.duration || 1;
  IE.scenes.innerHTML = d.scenes.map((sc, i) => `<div class="sg ${KIND[sc.kind] || ''} ty-${typeOf(sc) || 'none'}${i % 2 ? ' odd' : ''}" data-sgn="${sc.n}" style="left:${(sc.start / dd * 100).toFixed(4)}%;width:${(sc.duration / dd * 100).toFixed(4)}%"><span class="sgn">${sc.n}</span></div>`).join('');
  IE.segs = [...IE.scenes.children];
  IE.info.textContent = `${d.label || ''} · ${d.scenes.length} scenes · ${clock(dd)}`;
  IE.empty.hidden = true;
  tlZoom(); tlMarks(); tlCur();
}
function tlZoom() {
  const d = IP.d; if (!d || !IE || !IE.scroll.clientWidth) return;
  const maxZ = Math.max(1, TL_MAX_PPS / fitPps());
  IP.zf = Math.max(1, Math.min(maxZ, IP.zf));
  const w = Math.max(IE.scroll.clientWidth - 2, Math.round((d.source.duration || 1) * pps()));
  IE.content.style.width = `${w}px`;
  tlWindow(true);
}
function zoomTo(zf, anchorX) {
  const d = IP.d; if (!d || !IE) return;
  const sc = IE.scroll, w0 = IE.content.offsetWidth || 1;
  const x = anchorX !== undefined ? anchorX : (((ipTime() / (d.source.duration || 1)) * w0) - sc.scrollLeft);
  const t = ((sc.scrollLeft + x) / w0) * (d.source.duration || 1);
  IP.zf = zf; tlZoom();
  LS.set('kit:ss.zoom', IP.zf);
  const w1 = IE.content.offsetWidth || 1;
  sc.scrollLeft = (t / (d.source.duration || 1)) * w1 - x;
  tlWindow(true);
}
function onWheel(e) {
  if (!IP.d) return;
  e.preventDefault();
  if (e.ctrlKey || e.metaKey) { const r = IE.scroll.getBoundingClientRect(); zoomTo(IP.zf * (e.deltaY < 0 ? 1.25 : 0.8), e.clientX - r.left); return; }
  IE.scroll.scrollLeft += (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY);
  IP.userScroll = Date.now();
}
let winRaf = 0;
function tlWindow(now) {
  if (!now) { if (!winRaf) winRaf = requestAnimationFrame(() => { winRaf = 0; tlWindow(true); }); return; }
  const d = IP.d; if (!d || !IE) return;
  const p = pps(), sl = IE.scroll.scrollLeft, vw = IE.scroll.clientWidth, dd = d.source.duration || 1;
  const t0 = Math.max(0, (sl - vw) / p), t1 = Math.min(dd, (sl + 2 * vw) / p);
  // ruler: a label every step seconds, at least 64 px apart
  const step = [0.5, 1, 2, 5, 10, 15, 30, 60, 120].find(s => s * p >= 64) || 300;
  const minor = step / 5 * p >= 9 ? step / 5 : null;
  let rh = '';
  for (let x = Math.floor(t0 / step) * step; x <= t1; x += step) rh += `<span class="tk" style="left:${(x * p).toFixed(1)}px">${clock(x, step < 1 ? 1 : 0)}</span>`;
  if (minor) for (let x = Math.floor(t0 / minor) * minor; x <= t1; x += minor) if (Math.abs(x / step - Math.round(x / step)) > 1e-6) rh += `<i class="tm" style="left:${(x * p).toFixed(1)}px"></i>`;
  IE.ruler.innerHTML = rh;
  // words in view (their text once a word has room)
  let wh = '';
  if (p >= 8) for (const w of d.words) {                     // zoomed far out the words are a grey band: not drawn
    if (w.end < t0) continue;
    if (w.start > t1) break;
    const L = w.start * p, W = Math.max(2, (w.end - w.start) * p - 1);
    wh += `<span class="tw${W >= 26 ? ' txt' : ''}" style="left:${L.toFixed(1)}px;width:${W.toFixed(1)}px" title="${esc(w.w)} · ${clock(w.start)}">${W >= 26 ? esc(w.w) : ''}</span>`;
  }
  IE.words.innerHTML = wh;
  // the scenes' posters as a film strip, only for the segments in view and wide enough
  const segs = IE.segs || [];
  d.scenes.forEach((sc, i) => {
    const el = segs[i]; if (!el) return;
    const wide = sc.duration * p >= 18;
    el.classList.toggle('w', sc.duration * p >= 26);
    if (wide && sc.end >= t0 && sc.start <= t1 && !el.dataset.bg) { const th = sc.poster_thumb || sc.poster; if (th) { el.style.backgroundImage = `url("${fileUrl(th, d)}")`; el.dataset.bg = '1'; } }
    el.classList.toggle('img', wide && !!el.dataset.bg);
  });
}
function tlMarks() {
  const d = IP.d; if (!d || !IE) return;
  const dd = d.source.duration || 1;
  const shots = (d.shots || []).map(s => `<button class="mk-shot" data-tlshot="${esc(s.id)}" style="left:${(s.t / dd * 100).toFixed(4)}%" title="Your screenshot: scene ${s.scene}, ${clock(s.t)}">${icon('camera')}</button>`).join('');
  const refs = (SS.refs ? SS.refs.refs : []).filter(r => r.vid === d.vid).map(r => { const t = parseTime(r.time); return t === null ? '' : `<button class="mk-ref${r.hook_idea ? ' hk' : ''}" data-gotoref="${esc(r.id)}" style="left:${(t / dd * 100).toFixed(4)}%" title="${esc(`${r.id}: ${r.shows || ''}`)}">${esc(r.id)}</button>`; }).join('');
  IE.marks.innerHTML = refs + shots;
  const segs = IE.segs || [];
  d.scenes.forEach((sc, i) => { const el = segs[i]; if (el) el.classList.toggle('dim', IP.vid === SS.vid && SS.filter !== 'all' && !passes(sc)); });
}
function tlCur() {
  if (!IE || !IE.segs) return;
  const old = IE.scenes.querySelector('.sg.cur'); if (old) old.classList.remove('cur');
  const n = IP.vid === SS.vid ? SS.cur : IP.scene;
  const el = IE.scenes.querySelector(`.sg[data-sgn="${n}"]`); if (el) el.classList.add('cur');
}
function autoScroll(t) {
  if (!IP.v || IP.v.paused || IP.scrub || Date.now() - IP.userScroll < 2500) return;
  const p = pps(), x = t * p, sc = IE.scroll;
  if (x < sc.scrollLeft + 20 || x > sc.scrollLeft + sc.clientWidth - 40) sc.scrollLeft = Math.max(0, x - sc.clientWidth * 0.25);
}
function timeAtX(clientX) { const r = IE.content.getBoundingClientRect(); return Math.max(0, Math.min(1, (clientX - r.left) / r.width)) * ((IP.d && IP.d.source.duration) || 0); }
function onScrubStart(e) {
  if (!IP.d || e.button !== 0 || e.target.closest('button')) return;
  e.preventDefault();
  const v = IP.v, wasPlaying = !v.paused;
  v.pause();
  IP.scrub = {wasPlaying, moved: false, x: e.clientX};
  IE.content.setPointerCapture(e.pointerId);
  const at = ev => { const t = timeAtX(ev.clientX); ipSeek(t, false); return t; };
  const t0 = at(e);
  const sg = e.target.closest('.sg');
  const move = ev => { if (Math.abs(ev.clientX - IP.scrub.x) > 3) IP.scrub.moved = true; at(ev); };
  const up = ev => {
    IE.content.removeEventListener('pointermove', move); IE.content.removeEventListener('pointerup', up); IE.content.removeEventListener('pointercancel', up);
    const s = IP.scrub; IP.scrub = null;
    if (!s.moved && sg && IP.vid === SS.vid && SS.view === 'scenes') { const n = Number(sg.dataset.sgn); if (SS.list.some(x => x.n === n)) focusScene(n, {}); }
    if (s.wasPlaying) v.play().catch(() => {});
    void t0; void ev;
  };
  IE.content.addEventListener('pointermove', move); IE.content.addEventListener('pointerup', up); IE.content.addEventListener('pointercancel', up);
}
function onGrip(e) {
  e.preventDefault();
  const y0 = e.clientY, h0 = IE.tl.offsetHeight;
  IE.grip.setPointerCapture(e.pointerId);
  IE.tl.classList.add('resizing');
  const move = ev => { const h = Math.round(Math.max(118, Math.min(innerHeight * 0.6, h0 + (y0 - ev.clientY)))); IP.h = h; IE.tl.style.height = `${h}px`; };
  const up = () => { IE.grip.removeEventListener('pointermove', move); IE.grip.removeEventListener('pointerup', up); IE.tl.classList.remove('resizing'); LS.set('kit:ss.tlh', IP.h); tlWindow(true); };
  IE.grip.addEventListener('pointermove', move); IE.grip.addEventListener('pointerup', up);
}
function onInspClick(e) {
  const b = e.target.closest('[data-ssi]');
  if (b) {
    const a = b.dataset.ssi;
    if (a === 'play') togglePlay();
    else if (a === 'fprev') stepFrame(-1);
    else if (a === 'fnext') stepFrame(1);
    else if (a === 'shot') takeShot();
    else if (a === 'zin') zoomTo(IP.zf * 1.5);
    else if (a === 'zout') zoomTo(IP.zf / 1.5);
    else if (a === 'fit') zoomTo(1);
    else if (a === 'speed') { const R = [0.25, 0.5, 1, 1.5, 2]; const i = R.indexOf(IP.v.playbackRate); IP.v.playbackRate = R[(i + 1) % R.length]; }
    return;
  }
  const sh = e.target.closest('[data-tlshot]'); if (sh) { openShots(IP.vid, sh.dataset.tlshot); return; }
  const rf = e.target.closest('[data-gotoref]'); if (rf) { gotoRef(rf.dataset.gotoref); return; }
}

// ---------------------------------------------------------------- mouse in the list and the bar
export function onClick(e) {
  const vb = e.target.closest('[data-ssvid]'); if (vb) { chooseVideo(vb.dataset.ssvid); return true; }
  const vw = e.target.closest('[data-ssview]'); if (vw) { setView(vw.dataset.ssview); return true; }
  const tg = e.target.closest('[data-sstog]');
  if (tg) { const k = tg.dataset.sstog; SS[k] = !SS[k]; LS.set(`kit:ss.${k}`, SS[k]); if (k === 'hover' && !SS.hover) stopPreview(); renderBar(); return true; }
  const f = e.target.closest('[data-ssf]'); if (f) { SS.filter = f.dataset.ssf; renderBar(); UI.relayout(); tlMarks(); if (SS.list[0] && !SS.list.some(x => x.n === SS.cur)) focusScene(SS.list[0].n, {instant: true}); else if (SS.cur !== null) focusScene(SS.cur, {instant: true}); return true; }
  const rf = e.target.closest('[data-ssrf]'); if (rf) { SS.refFilter = rf.dataset.ssrf; renderBar(); UI.relayout(); UI.list.sc.scrollTo({top: Math.max(0, UI.list.listTop - 10)}); return true; }
  const so = e.target.closest('[data-sssort]'); if (so) { SS.refSort = so.dataset.sssort; LS.set('kit:ss.refSort', SS.refSort); renderBar(); UI.renderAbove(); UI.relayout(); return true; }
  if (e.target.closest('[data-sssheet]')) { VW.open([{src: SS.refs.sheet, title: 'The b-roll reference frames, as one sheet', sub: 'reference\\broll_refs_sheet.jpg'}], 0); return true; }
  const gr = e.target.closest('[data-gotoref]'); if (gr) { gotoRef(gr.dataset.gotoref); return true; }
  const gs = e.target.closest('[data-goscene]'); if (gs) { const [vid, n] = gs.dataset.goscene.split(':'); gotoScene(vid, Number(n)); return true; }
  const ref = e.target.closest('.ss-ref[data-ref]');
  if (ref) {
    const r = SS.refIndex.get(ref.dataset.ref); if (!r) return true;
    const pic = e.target.closest('[data-rpic]');
    setRefCur(r.id);
    if (pic) openRefPics(r, Number(pic.dataset.rpic));
    playRef(r, false);
    return true;
  }
  const rm = e.target.closest('[data-shotrm]'); if (rm) { removeShot(rm.dataset.shotrm); return true; }
  const row = e.target.closest('.ss-row[data-ssn]'); if (!row) return false;
  const n = Number(row.dataset.ssn);
  const sh = e.target.closest('[data-shot]'); if (sh) { setCur(n); openShots(SS.vid, sh.dataset.shot); return true; }
  const w = e.target.closest('.w[data-wi]');
  if (w) { const words = sceneWords(byN(n)); const x = words[Number(w.dataset.wi)]; setCur(n); if (x) { if (IP.vid !== SS.vid) ipLoad(SS.vid, x.start, true); else ipSeek(x.start, true); } return true; }
  if (e.target.closest('.ss-v')) { stopPreview(); setCur(n); if (IP.vid !== SS.vid) ipLoad(SS.vid, byN(n).start, true); else ipSeekScene(n, true); return true; }
  setCur(n);
  if (IP.vid !== SS.vid) ipLoad(SS.vid, byN(n).start, false); else ipSeekScene(n, IP.v && !IP.v.paused);
  return true;
}

// ---------------------------------------------------------------- keys (keys.js asks first while the Scenes tab is on)
export const lightboxOpen = () => VW.isOpen();
export function onKey(e, c) {
  if (VW.isOpen()) return VW.onKey(c);
  if (!isOn()) return false;
  switch (c) {
    case 'ArrowDown': move(1, e.repeat); return true;
    case 'ArrowUp': move(-1, e.repeat); return true;
    case 'ArrowRight': case '.': stepFrame(1); return true;
    case 'ArrowLeft': case ',': stepFrame(-1); return true;
    case 'Shift+ArrowRight': seekBy(1); return true;
    case 'Shift+ArrowLeft': seekBy(-1); return true;
    case 'Ctrl+Home': case 'Home': if (SS.view === 'scenes' && SS.list[0]) { focusScene(SS.list[0].n, {top: true}); ipSeekScene(SS.list[0].n); } return true;
    case 'Ctrl+End': case 'End': if (SS.view === 'scenes' && SS.list.length) { const n = SS.list[SS.list.length - 1].n; focusScene(n, {instant: true}); ipSeekScene(n); } return true;
    case ' ': case 'k': togglePlay(); return true;
    case 's': takeShot(); return true;
    case 'b': setView(SS.view === 'refs' ? 'scenes' : 'refs'); return true;
    case 'Enter': {
      if (SS.view === 'refs') { const r = SS.refIndex.get(SS.refCur); if (r) openRefPics(r, 0); return true; }
      const sc = byN(SS.cur); const sh = sc ? shotsOf(sc) : []; if (sh.length) openShots(SS.vid, sh[0].id); else UI.toast('No screenshot of this scene yet: S takes one.'); return true;
    }
    case 'Escape': if (IP.v && !IP.v.paused) { IP.v.pause(); return true; } return false;
    case 'j': seekBy(-1); return true;
    case 'l': seekBy(1); return true;
    case '=': case '+': case 'Shift++': zoomTo(IP.zf * 1.5); return true;
    case '-': zoomTo(IP.zf / 1.5); return true;
    case '0': zoomTo(1); return true;
    case 'm': if (IP.v) { IP.v.muted = !IP.v.muted; UI.toast(IP.v.muted ? 'Muted' : 'Sound on'); } return true;
    case 'f': if (IE && IE.stage.requestFullscreen) IE.stage.requestFullscreen().catch(() => {}); return true;
    case '/': { const q = $('#q'); if (q) { q.focus(); q.select(); } return true; }
    default: return false;
  }
}

// ---------------------------------------------------------------- boot
export function init() {
  const host = $('#vlist');
  host.addEventListener('mouseover', onOver);
  host.addEventListener('mouseout', onOut);
  $('#ssbar').addEventListener('click', e => { onClick(e); });
  $('#scroller').addEventListener('wheel', () => { if (isOn()) IP.userScroll = Date.now(); }, {passive: true});
  buildInspector();
}
