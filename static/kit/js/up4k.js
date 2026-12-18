// 4K versions of image takes (the user, 2026-10-27: "add another button here for me to get the 4k version of the image
// because something in bad quality can end up being really good quality in 4k as well so i do want to give that a try
// before giving this another generation"). The 4K button (Q) on a card or in the viewer asks the server, which asks
// Google Flow for its upscale (free; app/services/kit_4k.py) and keeps the file in <kit>/4k/. The viewer then shows the
// original and the 4K side by side, zoomed and moved together. Flow often refuses upscales for a while (code 49,
// "unusual activity"): the take says so and the button asks again later.
import {S, UI, item, part} from './store.js';
import {$, api, esc, icon, store as LS} from './util.js';

export const UP = new Map();                 // media id -> {state: done|running|failed, src, size, phase, error}
const A = p => `/api/kits/${encodeURIComponent(S.slug)}/${p}`;
const MID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
let timer = 0;
let Z = {s: 1, x: 0, y: 0};
let mode = LS.get('kit:4k.mode', 'split');
let shownMid = null;

export async function load() {
  if (!S.slug) return;
  try { apply((await api(A('upscales'))).upscales || {}); } catch (e) { schedule(); }
}
function keysOf(mids) {
  const out = new Set();
  for (const [k, it] of S.items) for (const p of it.parts || []) for (const t of p.takes || []) if (t.mid && mids.has(t.mid)) out.add(k);
  return [...out];
}
function apply(map) {
  const changed = new Set();
  for (const [mid, rec] of Object.entries(map)) { const old = UP.get(mid); if (!old || JSON.stringify(old) !== JSON.stringify(rec)) { UP.set(mid, rec); changed.add(mid); } }
  for (const mid of [...UP.keys()]) if (!(mid in map) && UP.get(mid).state !== 'running') { UP.delete(mid); changed.add(mid); }
  for (const mid of changed) { const r = UP.get(mid); if (r && r.state === 'done' && wasRunning.has(mid)) UI.toast(`4K version ready (${(r.size || []).join('×') || 'saved'}): kept in the kit's 4k folder`, 'ok'); if (r && r.state === 'failed' && wasRunning.has(mid)) UI.toast(`No 4K: ${errText(r)}`, 'bad'); }
  wasRunning.clear();
  for (const [mid, r] of UP) if (r.state === 'running') wasRunning.add(mid);
  if (changed.size) { const keys = keysOf(changed); if (keys.length) UI.refresh(keys); if (S.cursor.mid && changed.has(S.cursor.mid)) UI.inspector.show({keepMedia: true}); }
  schedule();
}
const wasRunning = new Set();
function schedule() {
  clearTimeout(timer);
  if ([...UP.values()].some(r => r.state === 'running')) timer = setTimeout(load, 3000);
}
export function errText(r) {
  const e = (r && r.error) || {};
  if (e.flowText) return `Google Flow said: “${e.flowText}”`;                // Flow's own words, as Flow showed them
  return e.text || e.msg || 'Flow did not deliver the 4K picture.';
}

// targets: [{key, pi, mid}] - the cursor take or the selection
export async function request(targets) {
  const ok = targets.filter(t => { const p = part(t.key, t.pi); return p && p.media === 'image' && MID.test(t.mid || ''); });
  if (!ok.length) { UI.toast('The 4K version is for pictures: put the cursor on an image take.', 'warn'); return; }
  let asked = 0, have = 0, refused = 0;
  for (const t of ok) {
    const cur = UP.get(t.mid);
    if (cur && cur.state === 'done') { have++; continue; }
    if (cur && cur.state === 'running') continue;
    const it = item(t.key), p = part(t.key, t.pi), tk = (p.takes || []).find(x => x.mid === t.mid) || {};
    UP.set(t.mid, {state: 'running', phase: 'Asking Google Flow for the 4K upscale'});
    wasRunning.add(t.mid);
    UI.refresh([t.key]);
    try {
      const r = await api(A('upscale'), {method: 'POST', body: {mid: t.mid, item: it.id, part: p.kind, take: tk.n}});
      UP.set(t.mid, r.upscale);
      if (r.upscale.state === 'done') { wasRunning.delete(t.mid); have++; }
      else if (r.upscale.state === 'failed') { wasRunning.delete(t.mid); if (!refused++) UI.toast(`No 4K: ${errText(r.upscale)}`, 'bad'); }   // Flow's cool-down: nothing sent
      else asked++;
    } catch (e) { UP.set(t.mid, {state: 'failed', error: {msg: e.message}}); wasRunning.delete(t.mid); UI.toast(`No 4K: ${e.message}`, 'bad'); }
    UI.refresh([t.key]);
  }
  if (S.cursor.mid && ok.some(t => t.mid === S.cursor.mid)) UI.inspector.show({keepMedia: true});
  if (asked) UI.toast(`${asked === 1 ? 'Asked Google Flow for the 4K version' : `Asked Google Flow for ${asked} 4K versions`} (free; about a minute). It shows next to the original when it is ready.`, 'ok');
  else if (have) UI.toast(`The 4K version${have > 1 ? 's were' : ' was'} already on disk (kept in the kit's 4k folder): it shows next to the original.`, 'ok');
  schedule();
}

// ---------------------------------------------------------------- what the cards and the caption show
export function badge(t) {
  const r = t && t.mid && UP.get(t.mid); if (!r) return '';
  if (r.state === 'done') return `<span class="b b-4k" title="4K version saved${r.size ? ` (${r.size[0]}×${r.size[1]})` : ''}">4K</span>`;
  if (r.state === 'running') return `<span class="b b-4k run" title="${esc(r.phase || 'Making the 4K version')}">4K…</span>`;
  return `<span class="b b-4k bad" title="${esc(errText(r))}">4K ✕</span>`;
}
export function buttonHtml(mid, cls = 'btn sm') {
  const r = mid && UP.get(mid);
  const st = !r ? '' : r.state;
  const label = st === 'done' ? `4K ${icon('check')}` : st === 'running' ? '4K…' : st === 'failed' ? '4K again' : '4K';
  const title = st === 'done' ? 'The 4K version is saved: it shows next to the original' : st === 'running' ? (r.phase || 'Google Flow is making the 4K version') : st === 'failed' ? `${errText(r)} Click to ask again (Q).` : 'Get the 4K version of this picture from Google Flow (free) (Q)';
  return `<button class="${cls} k4btn${st ? ` k4-${st}` : ''}" data-run="gen.upscale" title="${esc(title)}">${label}</button>`;
}

// ---------------------------------------------------------------- the viewer: the original and the 4K side by side
function box() {
  let el = $('#k4');
  if (el) return el;
  el = document.createElement('div');
  el.id = 'k4'; el.className = 'k4v'; el.hidden = true;
  el.innerHTML = `<div class="k4-bar"><div class="k4-modes"><button class="chip" data-k4m="split">Side by side</button><button class="chip" data-k4m="4k">4K</button><button class="chip" data-k4m="orig">Original</button></div><span class="grow"></span><span class="muted small">Scroll zooms both · drag moves both · double-click resets</span></div>
    <div class="k4-panes"><div class="k4-pane" data-k4p="orig"><img alt="" draggable="false" decoding="async"><span class="k4-lab"></span></div><div class="k4-pane" data-k4p="4k"><img alt="" draggable="false" decoding="async"><span class="k4-lab"></span></div></div>
    <div class="k4-note" hidden></div>`;
  $('#stage').appendChild(el);
  el.addEventListener('click', e => {
    const m = e.target.closest('[data-k4m]'); if (m) { mode = m.dataset.k4m; LS.set('kit:4k.mode', mode); paintMode(); return; }
    if (e.target.closest('[data-k4retry]')) UI.run('gen.upscale');
  });
  const panes = el.querySelector('.k4-panes');
  panes.addEventListener('wheel', e => {
    e.preventDefault();
    const pane = e.target.closest('.k4-pane'); if (!pane) return;
    const r = pane.getBoundingClientRect(), cx = e.clientX - r.left, cy = e.clientY - r.top;
    const f = e.deltaY < 0 ? 1.2 : 1 / 1.2, s = Math.max(1, Math.min(12, Z.s * f)), k = s / Z.s;
    Z = {s, x: cx - (cx - Z.x) * k, y: cy - (cy - Z.y) * k};
    if (s === 1) Z = {s: 1, x: 0, y: 0};
    paintZoom();
  }, {passive: false});
  panes.addEventListener('pointerdown', e => {
    if (e.button !== 0 || Z.s === 1) return;
    e.preventDefault();
    const x0 = e.clientX, y0 = e.clientY, z0 = {...Z};
    panes.setPointerCapture(e.pointerId);
    const mv = ev => { Z = {...z0, x: z0.x + ev.clientX - x0, y: z0.y + ev.clientY - y0}; paintZoom(); };
    const up = () => { panes.removeEventListener('pointermove', mv); panes.removeEventListener('pointerup', up); };
    panes.addEventListener('pointermove', mv); panes.addEventListener('pointerup', up);
  });
  panes.addEventListener('dblclick', () => { Z = {s: 1, x: 0, y: 0}; paintZoom(); });
  for (const img of el.querySelectorAll('img')) img.addEventListener('load', labels);
  return el;
}
function paintZoom() { for (const img of $('#k4').querySelectorAll('img')) img.style.transform = `translate(${Z.x}px, ${Z.y}px) scale(${Z.s})`; $('#k4').classList.toggle('zoomed', Z.s > 1); }
function paintMode() {
  const el = $('#k4'); if (!el) return;
  el.dataset.mode = mode;
  for (const b of el.querySelectorAll('[data-k4m]')) b.classList.toggle('on', b.dataset.k4m === mode);
}
function labels() {
  const el = $('#k4'); if (!el) return;
  const r = UP.get(shownMid) || {};
  const [o, k] = el.querySelectorAll('.k4-pane');
  const oi = o.querySelector('img'), ki = k.querySelector('img');
  if (oi.naturalWidth) el.classList.toggle('wide', oi.naturalWidth > oi.naturalHeight * 1.1);   // a wide picture: one above the other
  o.querySelector('.k4-lab').textContent = `Original${oi.naturalWidth ? ` · ${oi.naturalWidth}×${oi.naturalHeight}` : ''}`;
  k.querySelector('.k4-lab').textContent = `4K${ki.naturalWidth ? ` · ${ki.naturalWidth}×${ki.naturalHeight}` : r.size ? ` · ${r.size[0]}×${r.size[1]}` : ''}${ki.complete && ki.naturalWidth ? '' : ' · loading…'}`;
}

// c: the cursor take ({p, t}) when it is a picture, else null
export function decorate(c, origSrc) {
  const r = c && c.t && c.t.mid && c.p.media === 'image' ? UP.get(c.t.mid) : null;
  const el = r ? box() : $('#k4');
  if (!el) return;
  if (!r) { el.hidden = true; shownMid = null; return; }
  el.hidden = false;
  const note = el.querySelector('.k4-note');
  if (r.state === 'done') {
    el.classList.remove('only-note');
    const [oi, ki] = el.querySelectorAll('.k4-pane img');
    if (oi.dataset.src !== origSrc || ki.dataset.src !== r.src) {   // another take, or this one's 4K just arrived
      Z = {s: 1, x: 0, y: 0};
      oi.dataset.src = oi.src = origSrc; ki.dataset.src = ki.src = r.src;
      paintZoom();
    }
    note.hidden = true;
    paintMode(); labels();
  } else {
    el.classList.add('only-note');
    note.hidden = false;
    note.className = `k4-note${r.state === 'failed' ? ' bad' : ''}`;
    note.innerHTML = r.state === 'running'
      ? `<span class="k4-spin"></span><span><b>Making the 4K version.</b> ${esc(r.phase || 'Google Flow is upscaling')}. You can keep reviewing.</span>`
      : `${icon('warning')}<span><b>No 4K yet.</b> ${esc(errText(r))}${(r.error || {}).shot ? ` <a href="${esc(r.error.shot)}" target="_blank" rel="noopener">What Flow showed</a>` : ''}</span><button class="btn sm" data-k4retry>Try again <kbd>Q</kbd></button>`;
  }
  shownMid = c.t.mid;
}
